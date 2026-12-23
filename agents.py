"""Intelligent agents for Axiom · Personal OS.

Each agent: perceives (reads the message), decides (can_handle) and acts (handle).
AIAgent supports structured JSON tool-calling so natural-language orders execute
real actions across Projects, Tasks, Agenda, Reminders, Habits, Focus, Goals,
Expenses, Vault, Notes, Automations, and Profile.
"""
import ast
import base64
import json
import operator
import os
import re
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path

import requests

MODEL = "gemini-3.5-flash-lite"

DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


class Database:
    """SQLite persistence with automatic non-destructive schema migrations."""

    def __init__(self, path="assistant.db"):
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript("""
            CREATE TABLE IF NOT EXISTS projects(
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                color TEXT DEFAULT '#ffffff',
                status TEXT DEFAULT 'active',
                created_at TEXT
            );
            CREATE TABLE IF NOT EXISTS tasks(
                id INTEGER PRIMARY KEY,
                title TEXT,
                done INTEGER DEFAULT 0,
                priority TEXT DEFAULT 'medium',
                category TEXT DEFAULT 'General',
                due_date TEXT,
                project_id INTEGER,
                recurrence TEXT DEFAULT 'none',
                created_at TEXT
            );
            CREATE TABLE IF NOT EXISTS reminders(
                id INTEGER PRIMARY KEY,
                title TEXT,
                due TEXT,
                done INTEGER DEFAULT 0,
                priority TEXT DEFAULT 'medium',
                recurrence TEXT DEFAULT 'none',
                created_at TEXT
            );
            CREATE TABLE IF NOT EXISTS time_blocks(
                id INTEGER PRIMARY KEY,
                title TEXT NOT NULL,
                start_time TEXT NOT NULL,
                end_time TEXT NOT NULL,
                block_date TEXT NOT NULL,
                category TEXT DEFAULT 'Deep Work',
                created_at TEXT
            );
            CREATE TABLE IF NOT EXISTS memory(
                key TEXT PRIMARY KEY,
                value TEXT,
                tag TEXT DEFAULT 'General',
                pinned INTEGER DEFAULT 0,
                updated_at TEXT
            );
            CREATE TABLE IF NOT EXISTS habits(
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                icon TEXT DEFAULT '✨',
                color TEXT DEFAULT '#ffffff',
                created_at TEXT
            );
            CREATE TABLE IF NOT EXISTS habit_logs(
                id INTEGER PRIMARY KEY,
                habit_id INTEGER NOT NULL,
                logged_date TEXT NOT NULL,
                UNIQUE(habit_id, logged_date)
            );
            CREATE TABLE IF NOT EXISTS focus_sessions(
                id INTEGER PRIMARY KEY,
                task_title TEXT,
                duration_minutes INTEGER NOT NULL,
                mode TEXT DEFAULT 'focus',
                completed_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS goals(
                id INTEGER PRIMARY KEY,
                title TEXT NOT NULL,
                target_value INTEGER DEFAULT 100,
                current_value INTEGER DEFAULT 0,
                unit TEXT DEFAULT '%',
                deadline TEXT,
                created_at TEXT
            );
            CREATE TABLE IF NOT EXISTS expenses(
                id INTEGER PRIMARY KEY,
                title TEXT NOT NULL,
                amount REAL NOT NULL,
                category TEXT DEFAULT 'General',
                spent_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS vault(
                id INTEGER PRIMARY KEY,
                title TEXT NOT NULL,
                url TEXT,
                content TEXT,
                kind TEXT DEFAULT 'link',
                tag TEXT DEFAULT 'General',
                created_at TEXT
            );
            CREATE TABLE IF NOT EXISTS automations(
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                trigger_type TEXT NOT NULL,
                action_type TEXT NOT NULL,
                action_param TEXT,
                enabled INTEGER DEFAULT 1,
                created_at TEXT
            );
            CREATE TABLE IF NOT EXISTS agent_logs(
                id INTEGER PRIMARY KEY,
                agent_name TEXT NOT NULL,
                prompt TEXT,
                created_at TEXT NOT NULL
            );
        """)
        self._migrate()

    def _migrate(self):
        """Add new columns to existing tables if upgrading from an older DB."""
        migrations = {
            "tasks": [
                ("priority", "TEXT DEFAULT 'medium'"),
                ("category", "TEXT DEFAULT 'General'"),
                ("due_date", "TEXT"),
                ("project_id", "INTEGER"),
                ("recurrence", "TEXT DEFAULT 'none'"),
                ("created_at", "TEXT"),
            ],
            "reminders": [
                ("priority", "TEXT DEFAULT 'medium'"),
                ("recurrence", "TEXT DEFAULT 'none'"),
                ("created_at", "TEXT"),
            ],
            "memory": [
                ("tag", "TEXT DEFAULT 'General'"),
                ("pinned", "INTEGER DEFAULT 0"),
                ("updated_at", "TEXT"),
            ],
        }
        for table, cols in migrations.items():
            existing = {r[1] for r in self.conn.execute(f"PRAGMA table_info({table})").fetchall()}
            for col, col_def in cols:
                if col not in existing:
                    self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {col_def}")
        self.conn.commit()

    def run(self, sql, args=()):
        with self.conn:
            return self.conn.execute(sql, args).fetchall()

    def run_dicts(self, sql, args=()):
        with self.conn:
            rows = self.conn.execute(sql, args).fetchall()
            return [dict(r) for r in rows]


def next_occurrence(dt, recurrence):
    """Return the next datetime/date for daily, weekly, or monthly recurrence."""
    rec = (recurrence or "none").lower()
    if rec == "daily":
        return dt + timedelta(days=1)
    if rec == "weekly":
        return dt + timedelta(days=7)
    if rec == "monthly":
        return dt + timedelta(days=30)
    return None


def run_automations(db, trigger_type):
    """Execute enabled automation rules matching trigger_type. Returns list of triggered descriptions."""
    rules = db.run_dicts(
        "SELECT * FROM automations WHERE enabled=1 AND trigger_type=?",
        (trigger_type,),
    )
    executed = []
    today = date.today().isoformat()
    now_iso = datetime.now().isoformat()
    for rule in rules:
        act = rule["action_type"]
        param = (rule.get("action_param") or "").strip()
        if act == "checkin_habit" and param:
            habits = db.run("SELECT id, name FROM habits")
            match = next((h for h in habits if param.lower() in h[1].lower()), None)
            if match:
                db.run("INSERT OR IGNORE INTO habit_logs(habit_id, logged_date) VALUES(?, ?)", (match[0], today))
                executed.append(f"Automation '{rule['name']}': checked in {match[1]}")
        elif act == "increment_goal" and param:
            goals = db.run("SELECT id, title, current_value, target_value FROM goals")
            match = next((g for g in goals if param.lower() in g[1].lower()), None)
            if match:
                new_val = min(match[3], match[2] + 10)
                db.run("UPDATE goals SET current_value=? WHERE id=?", (new_val, match[0]))
                executed.append(f"Automation '{rule['name']}': +10 progress on {match[1]}")
        elif act == "create_note":
            msg = param or f"Auto-log: {trigger_type} at {datetime.now():%I:%M %p}"
            db.run(
                "INSERT INTO memory(key, value, tag, pinned, updated_at) VALUES(?, ?, 'Automation', 0, ?)",
                (f"note-{now_iso}", msg, now_iso),
            )
            executed.append(f"Automation '{rule['name']}': saved note")
    return executed


class ActionExecutor:
    """Executes real mutations in SQLite and returns UI-sync metadata."""

    def __init__(self, db):
        self.db = db

    def execute_all(self, actions):
        taken = []
        client_actions = []
        for act in actions or []:
            if not isinstance(act, dict):
                continue
            kind = (act.get("type") or "").strip().lower()
            res = self._execute_one(kind, act)
            if res:
                label, c_act = res
                if label:
                    taken.append(label)
                if c_act:
                    client_actions.append(c_act)
        return taken, client_actions

    def _resolve_project_id(self, project_name):
        if not project_name:
            return None
        row = self.db.run("SELECT id FROM projects WHERE LOWER(name)=LOWER(?)", (project_name.strip(),))
        if row:
            return row[0][0]
        self.db.run(
            "INSERT INTO projects(name, created_at) VALUES(?, ?)",
            (project_name.strip(), datetime.now().isoformat()),
        )
        return self.db.run("SELECT last_insert_rowid()")[0][0]

    def _execute_one(self, kind, act):
        now = datetime.now()
        if kind == "create_project":
            name = (act.get("name") or act.get("title") or "").strip()
            if not name:
                return None
            self._resolve_project_id(name)
            return {"icon": "📁", "section": "tasks", "text": f"Project: {name}"}, None

        if kind == "create_reminder":
            title = (act.get("title") or "Reminder").strip()
            priority = (act.get("priority") or "medium").lower()
            if priority not in ("high", "medium", "low"):
                priority = "medium"
            recurrence = (act.get("recurrence") or "none").lower()
            if recurrence not in ("none", "daily", "weekly", "monthly"):
                recurrence = "none"
            due_dt = None
            if act.get("due_iso"):
                try:
                    due_dt = datetime.fromisoformat(act["due_iso"])
                except ValueError:
                    due_dt = None
            if due_dt is None:
                mins = int(act.get("minutes_from_now") or 60)
                due_dt = now + timedelta(minutes=max(1, mins))
            if due_dt <= now:
                due_dt = now + timedelta(hours=1)
            self.db.run(
                "INSERT INTO reminders(title, due, done, priority, recurrence, created_at) VALUES(?, ?, 0, ?, ?, ?)",
                (title, due_dt.isoformat(), priority, recurrence, now.isoformat()),
            )
            return (
                {"icon": "⏰", "section": "reminders", "text": f"Reminder: {title} ({due_dt:%b %d, %I:%M %p})"},
                None,
            )

        if kind == "dismiss_reminder":
            target = str(act.get("title") or act.get("id") or "").strip().lower()
            rows = self.db.run("SELECT id, title FROM reminders WHERE done=0")
            match = next((r for r in rows if str(r[0]) == target or (target and target in r[1].lower())), None)
            if match:
                self.db.run("UPDATE reminders SET done=1 WHERE id=?", (match[0],))
                return {"icon": "⏰", "section": "reminders", "text": f"Dismissed reminder: {match[1]}"}, None

        if kind == "create_task":
            title = (act.get("title") or "").strip()
            if not title:
                return None
            priority = (act.get("priority") or "medium").lower()
            if priority not in ("high", "medium", "low"):
                priority = "medium"
            category = (act.get("category") or "General").strip().title() or "General"
            recurrence = (act.get("recurrence") or "none").lower()
            if recurrence not in ("none", "daily", "weekly", "monthly"):
                recurrence = "none"
            project_id = self._resolve_project_id(act.get("project"))
            self.db.run(
                "INSERT INTO tasks(title, done, priority, category, due_date, project_id, recurrence, created_at) "
                "VALUES(?, 0, ?, ?, ?, ?, ?, ?)",
                (title, priority, category, act.get("due_date"), project_id, recurrence, now.isoformat()),
            )
            return {"icon": "✅", "section": "tasks", "text": f"Task: {title} [{priority.upper()}]"}, None

        if kind == "complete_task":
            target = str(act.get("title") or act.get("id") or "").strip().lower()
            rows = self.db.run("SELECT id, title, priority, category, project_id, recurrence FROM tasks WHERE done=0")
            match = next((r for r in rows if str(r[0]) == target or (target and target in r[1].lower())), None)
            if match:
                self.db.run("UPDATE tasks SET done=1 WHERE id=?", (match[0],))
                if match[5] and match[5] != "none":
                    self.db.run(
                        "INSERT INTO tasks(title, done, priority, category, project_id, recurrence, created_at) "
                        "VALUES(?, 0, ?, ?, ?, ?, ?)",
                        (match[1], match[2], match[3], match[4], match[5], now.isoformat()),
                    )
                run_automations(self.db, "task_completed")
                return {"icon": "✅", "section": "tasks", "text": f"Completed task: {match[1]}"}, None

        if kind == "create_time_block":
            title = (act.get("title") or "Focus Block").strip()
            start_time = (act.get("start_time") or "15:00").strip()
            end_time = (act.get("end_time") or "16:00").strip()
            block_date = (act.get("block_date") or date.today().isoformat()).strip()
            category = (act.get("category") or "Deep Work").strip()
            self.db.run(
                "INSERT INTO time_blocks(title, start_time, end_time, block_date, category, created_at) "
                "VALUES(?, ?, ?, ?, ?, ?)",
                (title, start_time, end_time, block_date, category, now.isoformat()),
            )
            return {"icon": "📅", "section": "agenda", "text": f"Scheduled: {title} ({start_time}-{end_time})"}, None

        if kind == "create_habit":
            name = (act.get("name") or act.get("title") or "").strip()
            if not name:
                return None
            icon = (act.get("icon") or "🔥").strip() or "🔥"
            self.db.run(
                "INSERT INTO habits(name, icon, created_at) VALUES(?, ?, ?)",
                (name, icon, now.isoformat()),
            )
            return {"icon": icon, "section": "habits", "text": f"Habit: {name}"}, None

        if kind == "checkin_habit":
            target = (act.get("name") or act.get("title") or "").strip().lower()
            rows = self.db.run("SELECT id, name, icon FROM habits")
            match = next((r for r in rows if target and target in r[1].lower()), None)
            if match:
                today = date.today().isoformat()
                self.db.run("INSERT OR IGNORE INTO habit_logs(habit_id, logged_date) VALUES(?, ?)", (match[0], today))
                return {"icon": match[2], "section": "habits", "text": f"Checked in: {match[1]}"}, None

        if kind == "create_goal":
            title = (act.get("title") or "").strip()
            if not title:
                return None
            target = max(1, int(act.get("target_value") or 100))
            unit = (act.get("unit") or "%").strip()
            self.db.run(
                "INSERT INTO goals(title, target_value, current_value, unit, deadline, created_at) "
                "VALUES(?, ?, 0, ?, ?, ?)",
                (title, target, unit, act.get("deadline"), now.isoformat()),
            )
            return {"icon": "🎯", "section": "goals", "text": f"Goal: {title}"}, None

        if kind == "log_expense":
            title = (act.get("title") or "Expense").strip()
            amount = float(act.get("amount") or 0)
            if amount <= 0:
                return None
            category = (act.get("category") or "General").strip().title() or "General"
            self.db.run(
                "INSERT INTO expenses(title, amount, category, spent_at) VALUES(?, ?, ?, ?)",
                (title, amount, category, now.isoformat()),
            )
            return {"icon": "💳", "section": "expenses", "text": f"Expense: {title} ({amount:.2f})"}, None

        if kind == "save_vault":
            title = (act.get("title") or "Saved Resource").strip()
            url = (act.get("url") or "").strip()
            content = (act.get("content") or "").strip()
            kind_v = (act.get("kind") or ("link" if url else "snippet")).strip()
            tag = (act.get("tag") or "General").strip().title()
            self.db.run(
                "INSERT INTO vault(title, url, content, kind, tag, created_at) VALUES(?, ?, ?, ?, ?, ?)",
                (title, url, content, kind_v, tag, now.isoformat()),
            )
            return {"icon": "🗂️", "section": "vault", "text": f"Vault: {title}"}, None

        if kind == "create_note":
            value = (act.get("value") or act.get("content") or act.get("title") or "").strip()
            if not value:
                return None
            tag = (act.get("tag") or "General").strip().title() or "General"
            pinned = int(bool(act.get("pinned", False)))
            self.db.run(
                "INSERT INTO memory(key, value, tag, pinned, updated_at) VALUES(?, ?, ?, ?, ?)",
                (f"note-{now.isoformat()}", value, tag, pinned, now.isoformat()),
            )
            return {"icon": "🧠", "section": "notes", "text": f"Saved Note ({tag})"}, None

        if kind == "start_focus":
            mins = max(1, min(180, int(act.get("duration_minutes") or 25)))
            task_title = (act.get("task_title") or "Deep Focus").strip()
            mode = "deep" if mins >= 45 else "short" if mins <= 10 else "focus"
            return (
                {"icon": "◎", "section": "focus", "text": f"Started {mins}m Focus: {task_title}"},
                {"type": "start_focus", "duration_minutes": mins, "task_title": task_title, "mode": mode},
            )

        if kind == "log_focus":
            mins = max(1, min(180, int(act.get("duration_minutes") or 25)))
            task_title = (act.get("task_title") or "Deep Focus").strip()
            self.db.run(
                "INSERT INTO focus_sessions(task_title, duration_minutes, mode, completed_at) VALUES(?, ?, 'focus', ?)",
                (task_title, mins, now.isoformat()),
            )
            run_automations(self.db, "focus_completed")
            return {"icon": "◎", "section": "focus", "text": f"Logged {mins}m Focus: {task_title}"}, None

        if kind == "create_automation":
            name = (act.get("name") or "Smart Rule").strip()
            trigger_type = (act.get("trigger_type") or "focus_completed").strip()
            action_type = (act.get("action_type") or "create_note").strip()
            action_param = (act.get("action_param") or "").strip()
            self.db.run(
                "INSERT INTO automations(name, trigger_type, action_type, action_param, enabled, created_at) "
                "VALUES(?, ?, ?, ?, 1, ?)",
                (name, trigger_type, action_type, action_param, now.isoformat()),
            )
            return {"icon": "⚡", "section": "automations", "text": f"Automation: {name}"}, None

        if kind == "set_profile_name":
            name = (act.get("name") or "").strip().title()
            if name:
                self.db.run(
                    "REPLACE INTO memory(key, value, tag, pinned, updated_at) VALUES('name', ?, 'Profile', 0, ?)",
                    (name, now.isoformat()),
                )
                return {"icon": "👤", "section": "overview", "text": f"Profile Name: {name}"}, None
        return None


class Agent:
    name = "Agent"

    def __init__(self, db):
        self.db = db
        self.executor = ActionExecutor(db)

    def can_handle(self, text):
        raise NotImplementedError

    def handle(self, text):
        raise NotImplementedError

    def handle_with_actions(self, text):
        return self.handle(text), [], []


def parse_time(text, now):
    """Return (due datetime or None, text with the time words removed)."""
    m = re.search(r"\bin (\d{1,4}) (minute|min|hour|day)s?\b", text, re.I)
    if m:
        unit = {"minute": "minutes", "min": "minutes", "hour": "hours", "day": "days"}[m[2].lower()]
        return now + timedelta(**{unit: int(m[1])}), text[:m.start()] + text[m.end():]

    day, clock, rest = None, None, text
    m = re.search(r"\b(?:on |next )?(today|tomorrow|" + "|".join(DAYS) + r")\b", rest, re.I)
    if m:
        word = m[1].lower()
        if word == "today":
            day = now.date()
        elif word == "tomorrow":
            day = now.date() + timedelta(days=1)
        else:
            ahead = (DAYS.index(word) - now.weekday()) % 7 or 7
            day = now.date() + timedelta(days=ahead)
        rest = rest[:m.start()] + rest[m.end():]

    m = re.search(r"\bat (\d{1,2})(?::(\d{2}))?\s*(am|pm)?(?!\w)", rest, re.I)
    if m:
        hour, minute, half = int(m[1]), int(m[2] or 0), (m[3] or "").lower()
        if half:
            if not 1 <= hour <= 12:
                return None, text
            hour = hour % 12 + (12 if half == "pm" else 0)
        if hour > 23 or minute > 59:
            return None, text
        clock = (hour, minute)
        rest = rest[:m.start()] + rest[m.end():]

    if day is None and clock is None:
        return None, text
    hour, minute = clock or (9, 0)
    due = datetime.combine(day or now.date(), datetime.min.time()).replace(hour=hour, minute=minute)
    if day is None and due <= now:
        due += timedelta(days=1)
    return due, rest


class ReminderAgent(Agent):
    name = "Reminder Agent"

    def can_handle(self, text):
        if re.search(r"\band\b.*\b(task|habit|note|focus|expense|goal|block)\b", text, re.I):
            return False
        return bool(re.search(
            r"\bremind me\b|^\s*remind\b|\b(show|list|my)\b.*\breminders?\b",
            text, re.I
        ))

    def handle_with_actions(self, text):
        if re.search(r"\b(show|list|my)\b.*\breminders\b", text, re.I):
            rows = self.db.run("SELECT title, due FROM reminders WHERE done=0 ORDER BY due")
            if not rows:
                return "You have no upcoming reminders.", [], []
            reply = "Your reminders:\n" + "\n".join(
                f"- {t} ({datetime.fromisoformat(d):%a %d %b, %I:%M %p})" for t, d in rows)
            return reply, [], []

        now = datetime.now()
        due, rest = parse_time(text, now)
        if due is None:
            due = now + timedelta(hours=1)
        elif due <= now:
            return "That time has already passed. Please give a future time.", [], []

        recurrence = "daily" if re.search(r"\bevery day|daily\b", text, re.I) else "weekly" if re.search(r"\bevery week|weekly\b", text, re.I) else "none"
        title = re.sub(r"^.*?\bremind(er)?( me)?( to| about)?\b", "", rest, flags=re.I).strip(" .") or "Reminder"
        taken, client_actions = self.executor.execute_all([{
            "type": "create_reminder",
            "title": title,
            "due_iso": due.isoformat(),
            "recurrence": recurrence,
        }])
        return f"Reminder set: **{title}**, on {due:%a %d %b at %I:%M %p}.", taken, client_actions

    def handle(self, text):
        return self.handle_with_actions(text)[0]


class TaskAgent(Agent):
    name = "Task Agent"

    def can_handle(self, text):
        if re.search(r"\band\b.*\b(reminder|habit|note|focus|expense|goal)\b", text, re.I):
            return False
        return bool(re.search(
            r"^\s*add (?:a )?(?:(high|medium|low) priority )?task\b"
            r"|^\s*(show|list)\b.*\b(tasks?|to-?dos?)\b"
            r"|\b(my|pending) (tasks|to-?dos?)\b"
            r"|\b(complete|finish|done)\b.*\btask \d+",
            text, re.I
        ))

    def open_tasks(self):
        return self.db.run("SELECT id, title, priority, category FROM tasks WHERE done=0 ORDER BY id")

    def handle_with_actions(self, text):
        m = re.match(r"\s*add (?:a )?(?:(high|medium|low) priority )?task:? (.+)", text, re.I)
        if m:
            priority = (m[1] or "medium").lower()
            raw_title = m[2].strip()
            category = "General"
            tag_match = re.search(r"#([A-Za-z0-9_-]+)", raw_title)
            if tag_match:
                category = tag_match[1].title()
                raw_title = (raw_title[:tag_match.start()] + raw_title[tag_match.end():]).strip()
            taken, client_actions = self.executor.execute_all([{
                "type": "create_task",
                "title": raw_title,
                "priority": priority,
                "category": category,
            }])
            return f"Added {priority}-priority task: **{raw_title}** ({category}).", taken, client_actions

        m = re.search(r"\b(?:done|complete|finish)\b.*?(\d{1,9})", text, re.I)
        if m:
            found = self.db.run("SELECT title FROM tasks WHERE id=? AND done=0", (int(m[1]),))
            if not found:
                return f"No open task with number {m[1]}.", [], []
            taken, client_actions = self.executor.execute_all([{"type": "complete_task", "id": int(m[1])}])
            return f"Completed: **{found[0][0]}**", taken, client_actions

        if re.search(r"\b(show|list|my|pending)\b", text, re.I):
            rows = self.open_tasks()
            if not rows:
                return "No pending tasks. You are all caught up!", [], []
            reply = "Your open tasks:\n" + "\n".join(
                f"- #{i} **{t}** [{p.upper()} · {c}]" for i, t, p, c in rows
            )
            return reply, [], []

        return "Try: 'add task finish report', 'add high priority task study #Study', 'show tasks' or 'complete task 1'.", [], []

    def handle(self, text):
        return self.handle_with_actions(text)[0]


class HabitAgent(Agent):
    name = "Habit Agent"

    def can_handle(self, text):
        if re.search(r"\band\b.*\b(reminder|task|note|focus|expense)\b", text, re.I):
            return False
        return bool(re.search(
            r"^\s*(add|create|new|show|list|my|check ?in|log)\b.*\bhabits?\b|^\s*habit\b",
            text, re.I
        ))

    def handle_with_actions(self, text):
        today = date.today().isoformat()
        if re.search(r"\b(show|list|my)\b.*\bhabits?\b", text, re.I):
            rows = self.db.run("SELECT id, name, icon FROM habits ORDER BY id")
            if not rows:
                return "You have no habits yet. Try: 'add habit read 20 mins'.", [], []
            lines = []
            for hid, name, icon in rows:
                done_today = self.db.run(
                    "SELECT 1 FROM habit_logs WHERE habit_id=? AND logged_date=?", (hid, today)
                )
                status = "✅ Done today" if done_today else "⏳ Pending today"
                lines.append(f"- {icon} **{name}** — {status}")
            return "Your daily habits:\n" + "\n".join(lines), [], []

        m = re.search(r"\b(?:add|create|new) habit:? (.+)", text, re.I)
        if m:
            name = m[1].strip()
            taken, client_actions = self.executor.execute_all([{"type": "create_habit", "name": name}])
            return f"Habit created: **{name}**. Keep the streak alive!", taken, client_actions

        m = re.search(r"\b(?:check ?in|log|complete|done)(?: habit)?:? (.+)", text, re.I)
        if m:
            taken, client_actions = self.executor.execute_all([{"type": "checkin_habit", "name": m[1].strip()}])
            if not taken:
                return f"Could not find a habit matching '{m[1].strip()}'.", [], []
            return f"Checked in **{m[1].strip()}** for today!", taken, client_actions

        return "Try: 'add habit meditate', 'check in habit meditate', or 'show habits'.", [], []

    def handle(self, text):
        return self.handle_with_actions(text)[0]


class FocusAgent(Agent):
    name = "Focus Agent"

    def can_handle(self, text):
        return bool(re.search(
            r"^\s*(start|begin|open|focus stats)\b.*\b(pomodoro|focus|deep work)\b|\bfocus stats\b",
            text, re.I
        ))

    def handle_with_actions(self, text):
        if re.search(r"\bstats?\b", text, re.I):
            row = self.db.run("SELECT COUNT(*), COALESCE(SUM(duration_minutes), 0) FROM focus_sessions")[0]
            return f"You have completed **{row[0]}** focus sessions totaling **{row[1]} minutes**.", [], []
        m = re.search(r"\b(\d{1,3})\s*(?:min|minute)s?\b", text, re.I)
        mins = int(m[1]) if m else 25
        taken, client_actions = self.executor.execute_all([{
            "type": "start_focus",
            "duration_minutes": mins,
            "task_title": "Deep Focus",
        }])
        return f"Started a **{mins}-minute** deep focus session in **Focus Studio**!", taken, client_actions

    def handle(self, text):
        return self.handle_with_actions(text)[0]


class ExpenseAgent(Agent):
    name = "Expense Agent"

    def can_handle(self, text):
        return bool(re.search(
            r"^\s*(spent|log expense|add expense|show expenses|my expenses)\b",
            text, re.I
        ))

    def handle_with_actions(self, text):
        if re.search(r"\b(show|my)\b.*\bexpenses\b", text, re.I):
            rows = self.db.run("SELECT title, amount, category FROM expenses ORDER BY id DESC LIMIT 10")
            if not rows:
                return "No expenses logged yet. Try: `spent 250 on coffee #Food`.", [], []
            total = sum(r[1] for r in rows)
            lines = [f"- **{t}** — {a:.2f} ({c})" for t, a, c in rows]
            return f"Recent expenses (Total: **{total:.2f}**):\n" + "\n".join(lines), [], []

        m = re.search(r"(\d+(?:\.\d{1,2})?)", text)
        if not m:
            return "Include an amount, e.g. `spent 150 on lunch #Food`.", [], []
        amount = float(m[1])
        category = "General"
        tag_m = re.search(r"#([A-Za-z0-9_-]+)", text)
        if tag_m:
            category = tag_m[1].title()
        title = re.sub(r"^\s*(spent|log expense|add expense)\b|\b(on|for)\b|#[A-Za-z0-9_-]+|\d+(?:\.\d{1,2})?", " ", text, flags=re.I)
        title = re.sub(r"\s+", " ", title).strip(" .,:;-") or category
        taken, client_actions = self.executor.execute_all([{
            "type": "log_expense",
            "title": title,
            "amount": amount,
            "category": category,
        }])
        return f"Logged expense: **{title}** ({amount:.2f} · {category}).", taken, client_actions

    def handle(self, text):
        return self.handle_with_actions(text)[0]


class MemoryAgent(Agent):
    name = "Memory Agent"

    def can_handle(self, text):
        return bool(re.search(
            r"\bmy name is\b|\bwhat('s| is) my name\b|^\s*remember\b|\bwhat do you remember\b",
            text, re.I
        ))

    def handle_with_actions(self, text):
        m = re.search(r"\bmy name is ([A-Za-z ]+)", text, re.I)
        if m:
            name = m[1].strip().title()
            taken, client_actions = self.executor.execute_all([{"type": "set_profile_name", "name": name}])
            return f"Nice to meet you, **{name}**.", taken, client_actions
        if re.search(r"what.*my name", text, re.I):
            row = self.db.run("SELECT value FROM memory WHERE key='name'")
            return (f"Your name is **{row[0][0]}**." if row else "You have not told me your name yet."), [], []
        if re.search(r"what.*remember", text, re.I):
            rows = self.db.run("SELECT value FROM memory WHERE key LIKE 'note%' ORDER BY updated_at DESC")
            return ("I remember:\n" + "\n".join(f"- {v}" for (v,) in rows) if rows else "No notes yet."), [], []
        m = re.match(r"\s*remember (?:that )?(.+)", text, re.I)
        if m:
            taken, client_actions = self.executor.execute_all([{"type": "create_note", "value": m[1].strip()}])
            return "Saved to your **Notes & Memory**.", taken, client_actions
        return "Try: 'remember that my exam is in room 5'.", [], []

    def handle(self, text):
        return self.handle_with_actions(text)[0]


class InfoAgent(Agent):
    name = "Information Agent"
    OPS = {
        ast.Add: operator.add,
        ast.Sub: operator.sub,
        ast.Mult: operator.mul,
        ast.Div: operator.truediv,
        ast.USub: operator.neg,
    }

    def can_handle(self, text):
        return bool(re.search(
            r"^\s*calculate\b|^\s*(hi|hello|hey|help)\W*$"
            r"|^\s*(what('s| is) )?(the |today's )?(current )?(time|date)( now| today)?\W*$"
            r"|^\s*what (time|date|day) is (it|today)( now| today)?\W*$",
            text, re.I
        ))

    def calculate(self, node):
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return node.value
        if isinstance(node, ast.BinOp):
            return self.OPS[type(node.op)](self.calculate(node.left), self.calculate(node.right))
        if isinstance(node, ast.UnaryOp):
            return self.OPS[type(node.op)](self.calculate(node.operand))
        raise ValueError("unsupported")

    def handle(self, text):
        low = text.lower()
        if "calculate" in low:
            try:
                expr = low.split("calculate", 1)[1].strip(" ?=")
                return f"`{expr}` = **{self.calculate(ast.parse(expr, mode='eval').body)}**"
            except Exception:
                return "I can calculate with `+ - * /` and brackets, e.g. `calculate (12+8)*3`"
        if re.search(r"\btime\b", low):
            return f"It is **{datetime.now():%I:%M %p}**."
        if re.search(r"\b(date|day|today)\b", low):
            return f"Today is **{datetime.now():%A, %d %B %Y}**."
        return (
            "Axiom can handle your entire workflow in one place:\n"
            "- **Reminders & Agenda**: `Make a new AI assignment reminder`, `Schedule deep work from 3pm to 5pm`\n"
            "- **Tasks & Projects**: `Create a high priority task for project AI Course`\n"
            "- **Habits & Goals**: `Start a habit to meditate`, `Create a goal to finish 10 modules`\n"
            "- **Expenses**: `Spent 250 on coffee #Food`\n"
            "- **Focus, Notes & Vault**: `Start 25m focus session`, `Save a note ...`, or ask any AI question!"
        )


def api_key():
    """Read the key from the GEMINI_API_KEY variable or from api_key.txt."""
    file = Path(__file__).with_name("api_key.txt")
    return os.environ.get("GEMINI_API_KEY") or (file.read_text().strip() if file.exists() else "")


def ask_gemini(contents, instruction, json_mode=False):
    """Send a request to Gemini. Returns (success, text or error message)."""
    key = api_key()
    if not key:
        return False, "I need a Gemini API key. Put it in a file named api_key.txt."
    payload = {
        "systemInstruction": {"parts": [{"text": instruction}]},
        "contents": contents,
    }
    if json_mode:
        payload["generationConfig"] = {"responseMimeType": "application/json"}
    try:
        r = requests.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent",
            headers={"x-goog-api-key": key},
            json=payload,
            timeout=60,
        )
    except requests.RequestException:
        return False, "I could not reach the AI service. Check your internet connection."
    if r.status_code != 200:
        try:
            reason = r.json()["error"]["message"]
        except (ValueError, KeyError, TypeError):
            reason = r.reason
        return False, f"The AI service returned error {r.status_code}: {reason}"
    try:
        parts = r.json()["candidates"][0]["content"]["parts"]
        answer = "".join(p.get("text", "") for p in parts).strip()
    except (ValueError, KeyError, IndexError):
        answer = ""
    return (True, answer) if answer else (False, "The AI gave no answer. Try asking in a different way.")


def transcribe(audio):
    """Turn recorded WAV/WebM bytes into text."""
    data = base64.b64encode(audio).decode()
    contents = [{"parts": [{"inlineData": {"mimeType": "audio/wav", "data": data}},
                           {"text": "Write down exactly what is said."}]}]
    return ask_gemini(contents, "Reply with only the spoken words in English letters, with no quotes.")


def fallback_nl_actions(text, now):
    """Deterministic natural-language fallback when AI is offline or returns plain text."""
    actions = []
    clean = text.strip()

    if re.search(r"\breminder\b", clean, re.I) and re.search(r"\b(make|create|generate|add|set|new|need|want)\b", clean, re.I):
        due, rest = parse_time(clean, now)
        title = re.sub(
            r"\b(please|can you|you have to|i want you to|make|create|generate|add|set|a|an|new|reminder|for me|me|to|about)\b",
            " ", rest, flags=re.I,
        )
        title = re.sub(r"\s+", " ", title).strip(" .,:;-") or "Reminder"
        act = {"type": "create_reminder", "title": title, "priority": "medium"}
        if due and due > now:
            act["due_iso"] = due.isoformat()
        else:
            act["minutes_from_now"] = 60
        actions.append(act)

    if re.search(r"\b(task|to-?do)\b", clean, re.I) and re.search(r"\b(make|create|generate|add|new|need|want)\b", clean, re.I):
        prio = "high" if re.search(r"\bhigh\b", clean, re.I) else "low" if re.search(r"\blow\b", clean, re.I) else "medium"
        title = re.sub(
            r"\b(please|can you|you have to|make|create|generate|add|a|an|new|high|medium|low|priority|task|to-?do|for me|to|about)\b",
            " ", clean, flags=re.I,
        )
        title = re.sub(r"\s+", " ", title).strip(" .,:;-") or "New Task"
        actions.append({"type": "create_task", "title": title, "priority": prio, "category": "General"})

    if re.search(r"\bhabit\b", clean, re.I) and re.search(r"\b(make|create|generate|add|start|track|new)\b", clean, re.I):
        name = re.sub(
            r"\b(please|can you|you have to|make|create|generate|add|start|track|a|an|new|daily|habit|for me|to|of)\b",
            " ", clean, flags=re.I,
        )
        name = re.sub(r"\s+", " ", name).strip(" .,:;-") or "Daily Habit"
        actions.append({"type": "create_habit", "name": name, "icon": "🔥"})

    if re.search(r"\bgoal\b", clean, re.I) and re.search(r"\b(make|create|generate|add|set|new)\b", clean, re.I):
        title = re.sub(
            r"\b(please|can you|you have to|make|create|generate|add|set|a|an|new|goal|for me|to|of)\b",
            " ", clean, flags=re.I,
        )
        title = re.sub(r"\s+", " ", title).strip(" .,:;-") or "New Goal"
        actions.append({"type": "create_goal", "title": title, "target_value": 100, "unit": "%"})

    if re.search(r"\bexpense\b", clean, re.I) or re.search(r"\bspent\b\s*\d+", clean, re.I):
        m = re.search(r"(\d+(?:\.\d{1,2})?)", clean)
        if m:
            actions.append({"type": "log_expense", "title": "Expense", "amount": float(m[1]), "category": "General"})

    if re.search(r"\bnote\b", clean, re.I) and re.search(r"\b(make|create|generate|add|save|write|new)\b", clean, re.I):
        val = re.sub(
            r"\b(please|can you|you have to|make|create|generate|add|save|write|a|an|new|note|for me|about|that)\b",
            " ", clean, flags=re.I,
        )
        val = re.sub(r"\s+", " ", val).strip(" .,:;-") or clean
        actions.append({"type": "create_note", "value": val, "tag": "General"})

    if re.search(r"\b(focus|pomodoro)\b", clean, re.I) and re.search(r"\b(start|begin|generate|create|make|run)\b", clean, re.I):
        m = re.search(r"\b(\d{1,3})\s*(?:min|minute)s?\b", clean, re.I)
        mins = int(m[1]) if m else 25
        actions.append({"type": "start_focus", "duration_minutes": mins, "task_title": "Deep Focus"})

    return actions


class AIAgent(Agent):
    """Answers general questions AND executes real app actions via Gemini JSON tool-calling."""

    name = "AI Agent"
    history = ()

    def can_handle(self, text):
        return True

    def handle_with_actions(self, text):
        now = datetime.now()
        contents = []
        for question, answer in self.history[-4:]:
            contents.append({"role": "user", "parts": [{"text": question}]})
            contents.append({"role": "model", "parts": [{"text": answer}]})
        contents.append({"role": "user", "parts": [{"text": text}]})

        open_tasks = self.db.run("SELECT id, title, priority FROM tasks WHERE done=0 LIMIT 8")
        open_rems = self.db.run("SELECT id, title, due FROM reminders WHERE done=0 LIMIT 8")
        habits = self.db.run("SELECT id, name FROM habits LIMIT 8")
        projects = self.db.run("SELECT id, name FROM projects LIMIT 8")

        instruction = (
            f"You are Axiom, an intelligent personal assistant OS. Current local time: {now.isoformat()}.\n"
            f"Projects: {[dict(r) for r in projects]} | Tasks: {[dict(r) for r in open_tasks]}\n"
            f"Reminders: {[dict(r) for r in open_rems]} | Habits: {[dict(r) for r in habits]}\n\n"
            "You MUST ALWAYS respond with a valid JSON object:\n"
            '{"actions": [...], "reply": "friendly concise markdown reply under 100 words"}\n\n'
            "Available actions:\n"
            '- {"type": "create_project", "name": "..."}\n'
            '- {"type": "create_reminder", "title": "...", "due_iso": "YYYY-MM-DDTHH:MM:SS", "minutes_from_now": 60, "priority": "high|medium|low", "recurrence": "none|daily|weekly|monthly"}\n'
            '- {"type": "dismiss_reminder", "title": "..."}\n'
            '- {"type": "create_task", "title": "...", "priority": "high|medium|low", "category": "Work|Study|Personal|Health|General", "project": "optional project name", "recurrence": "none|daily|weekly|monthly"}\n'
            '- {"type": "complete_task", "title": "..."}\n'
            '- {"type": "create_time_block", "title": "...", "start_time": "15:00", "end_time": "16:30", "block_date": "YYYY-MM-DD", "category": "Deep Work"}\n'
            '- {"type": "create_habit", "name": "...", "icon": "🔥"}\n'
            '- {"type": "checkin_habit", "name": "..."}\n'
            '- {"type": "create_goal", "title": "...", "target_value": 100, "unit": "%"}\n'
            '- {"type": "log_expense", "title": "...", "amount": 250, "category": "Food|Travel|Study|Bills|General"}\n'
            '- {"type": "save_vault", "title": "...", "url": "...", "content": "...", "kind": "link|snippet|flashcard", "tag": "General"}\n'
            '- {"type": "create_note", "value": "...", "tag": "General|Idea|Study|Meeting|Personal", "pinned": false}\n'
            '- {"type": "start_focus", "task_title": "...", "duration_minutes": 25}\n'
            '- {"type": "create_automation", "name": "...", "trigger_type": "focus_completed|task_completed", "action_type": "checkin_habit|increment_goal|create_note", "action_param": "..."}\n'
            '- {"type": "set_profile_name", "name": "..."}\n'
        )

        ok, raw = ask_gemini(contents, instruction, json_mode=True)
        if ok:
            try:
                parsed = json.loads(raw)
                actions = parsed.get("actions") or []
                reply = (parsed.get("reply") or "").strip()
                taken, client_actions = self.executor.execute_all(actions)
                if reply:
                    return reply, taken, client_actions
            except (ValueError, TypeError, AttributeError):
                pass

        fb_actions = fallback_nl_actions(text, now)
        if fb_actions:
            taken, client_actions = self.executor.execute_all(fb_actions)
            summary = ", ".join(t["text"] for t in taken)
            return f"Done! I've updated Axiom: **{summary}**.", taken, client_actions

        return raw, [], []

    def handle(self, text):
        return self.handle_with_actions(text)[0]


class Coordinator:
    """Reads each message and delegates it to the right agent."""

    def __init__(self, db):
        self.db = db
        self.agents = [
            ReminderAgent(db),
            TaskAgent(db),
            HabitAgent(db),
            FocusAgent(db),
            ExpenseAgent(db),
            MemoryAgent(db),
            InfoAgent(db),
            AIAgent(db),
        ]

    def route_with_actions(self, text):
        if re.match(r"\s*add (?:a )?(?:(?:high|medium|low) priority )?task\b", text, re.I):
            agent = self.agents[1]
        elif re.match(r"\s*remember\b", text, re.I):
            agent = self.agents[5]
        else:
            agent = next(a for a in self.agents if a.can_handle(text))
        reply, taken, client_actions = agent.handle_with_actions(text)
        self.db.run(
            "INSERT INTO agent_logs(agent_name, prompt, created_at) VALUES(?, ?, ?)",
            (agent.name, text[:200], datetime.now().isoformat()),
        )
        return agent.name, reply, taken, client_actions

    def route(self, text):
        agent_name, reply, _, _ = self.route_with_actions(text)
        return agent_name, reply

    def due_reminders(self):
        now = datetime.now().isoformat()
        return self.db.run("SELECT id, title, due FROM reminders WHERE done=0 AND due<=?", (now,))

    def dismiss(self, reminder_id):
        row = self.db.run("SELECT title, due, priority, recurrence FROM reminders WHERE id=?", (reminder_id,))
        self.db.run("UPDATE reminders SET done=1 WHERE id=?", (reminder_id,))
        if row and row[0][3] and row[0][3] != "none":
            nxt = next_occurrence(datetime.fromisoformat(row[0][1]), row[0][3])
            if nxt:
                self.db.run(
                    "INSERT INTO reminders(title, due, done, priority, recurrence, created_at) VALUES(?, ?, 0, ?, ?, ?)",
                    (row[0][0], nxt.isoformat(), row[0][2], row[0][3], datetime.now().isoformat()),
                )
