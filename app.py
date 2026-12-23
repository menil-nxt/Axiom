"""Axiom · Smart Personal Assistant — Starlette + Uvicorn Web Application."""
import base64
import json
from datetime import date, datetime, timedelta
from pathlib import Path

import uvicorn
from starlette.applications import Starlette
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from agents import Coordinator, Database, ask_gemini, run_automations

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"

db = Database(str(BASE_DIR / "assistant.db"))
bot = Coordinator(db)


def compute_habit_stats(habit_id):
    """Compute current streak, best streak, today status, and 7-day history."""
    rows = db.run(
        "SELECT logged_date FROM habit_logs WHERE habit_id=? ORDER BY logged_date DESC",
        (habit_id,),
    )
    logged = {r[0] for r in rows}
    today = date.today()
    week = [(today - timedelta(days=offset)).isoformat() in logged for offset in range(6, -1, -1)]

    streak = 0
    cursor = today if today.isoformat() in logged else today - timedelta(days=1)
    while cursor.isoformat() in logged:
        streak += 1
        cursor -= timedelta(days=1)

    best = 0
    run = 0
    prev = None
    for d_str in sorted(logged):
        d = date.fromisoformat(d_str)
        run = run + 1 if prev and (d - prev).days == 1 else 1
        best = max(best, run)
        prev = d

    return {
        "done_today": today.isoformat() in logged,
        "streak": streak,
        "best_streak": best,
        "week": week,
        "total_checkins": len(logged),
    }


def get_bootstrap_data():
    """Gather all workspace state for the frontend in one payload."""
    name_row = db.run("SELECT value FROM memory WHERE key='name'")
    profile_name = name_row[0][0] if name_row else ""

    projects = db.run_dicts("SELECT id, name, color, status, created_at FROM projects ORDER BY id DESC")
    tasks = db.run_dicts(
        "SELECT id, title, done, COALESCE(priority, 'medium') AS priority, "
        "COALESCE(category, 'General') AS category, due_date, project_id, "
        "COALESCE(recurrence, 'none') AS recurrence, created_at "
        "FROM tasks ORDER BY done ASC, "
        "CASE COALESCE(priority, 'medium') WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END, id DESC"
    )
    for p in projects:
        p_tasks = [t for t in tasks if t["project_id"] == p["id"]]
        p["total_tasks"] = len(p_tasks)
        p["done_tasks"] = sum(1 for t in p_tasks if t["done"])

    reminders = db.run_dicts(
        "SELECT id, title, due, done, COALESCE(priority, 'medium') AS priority, "
        "COALESCE(recurrence, 'none') AS recurrence "
        "FROM reminders WHERE done=0 ORDER BY due ASC"
    )
    now_iso = datetime.now().isoformat()
    due_reminders = [r for r in reminders if r["due"] <= now_iso]

    time_blocks = db.run_dicts(
        "SELECT id, title, start_time, end_time, block_date, category "
        "FROM time_blocks ORDER BY block_date ASC, start_time ASC"
    )

    notes = db.run_dicts(
        "SELECT key, value, COALESCE(tag, 'General') AS tag, COALESCE(pinned, 0) AS pinned, "
        "COALESCE(updated_at, '') AS updated_at "
        "FROM memory WHERE key LIKE 'note%' ORDER BY pinned DESC, updated_at DESC, key DESC"
    )

    habit_rows = db.run_dicts("SELECT id, name, icon, color, created_at FROM habits ORDER BY id ASC")
    habits = [{**h, **compute_habit_stats(h["id"])} for h in habit_rows]

    today_prefix = date.today().isoformat()
    focus_sessions = db.run_dicts(
        "SELECT id, task_title, duration_minutes, mode, completed_at "
        "FROM focus_sessions ORDER BY id DESC LIMIT 20"
    )
    total_focus_mins = db.run("SELECT COALESCE(SUM(duration_minutes), 0) FROM focus_sessions")[0][0]
    today_focus_mins = db.run(
        "SELECT COALESCE(SUM(duration_minutes), 0) FROM focus_sessions WHERE completed_at LIKE ?",
        (f"{today_prefix}%",),
    )[0][0]

    goals = db.run_dicts(
        "SELECT id, title, target_value, current_value, unit, deadline, created_at FROM goals ORDER BY id DESC"
    )

    expenses = db.run_dicts(
        "SELECT id, title, amount, category, spent_at FROM expenses ORDER BY id DESC LIMIT 50"
    )
    month_prefix = date.today().strftime("%Y-%m")
    month_spent = db.run(
        "SELECT COALESCE(SUM(amount), 0) FROM expenses WHERE spent_at LIKE ?",
        (f"{month_prefix}%",),
    )[0][0]
    expense_by_cat = db.run_dicts(
        "SELECT category, SUM(amount) AS total FROM expenses GROUP BY category ORDER BY total DESC"
    )

    vault = db.run_dicts(
        "SELECT id, title, url, content, kind, tag, created_at FROM vault ORDER BY id DESC"
    )

    automations = db.run_dicts(
        "SELECT id, name, trigger_type, action_type, action_param, enabled, created_at "
        "FROM automations ORDER BY id DESC"
    )

    agent_counts = db.run_dicts(
        "SELECT agent_name AS agent, COUNT(*) AS count FROM agent_logs GROUP BY agent_name ORDER BY count DESC"
    )
    recent_logs = db.run_dicts(
        "SELECT agent_name AS agent, prompt, created_at FROM agent_logs ORDER BY id DESC LIMIT 8"
    )

    done_tasks = sum(1 for t in tasks if t["done"])
    total_tasks = len(tasks)
    habits_done_today = sum(1 for h in habits if h["done_today"])
    total_habits = len(habits)

    task_score = (done_tasks / total_tasks * 45) if total_tasks else 20
    habit_score = (habits_done_today / total_habits * 35) if total_habits else 15
    focus_score = min(20, today_focus_mins / 25 * 10)
    productivity_score = min(100, round(task_score + habit_score + focus_score))

    return {
        "profile": {"name": profile_name},
        "projects": projects,
        "tasks": tasks,
        "reminders": reminders,
        "due_reminders": due_reminders,
        "time_blocks": time_blocks,
        "notes": notes,
        "habits": habits,
        "focus": {
            "sessions": focus_sessions,
            "total_minutes": total_focus_mins,
            "today_minutes": today_focus_mins,
        },
        "goals": goals,
        "expenses": {
            "items": expenses,
            "month_total": round(month_spent, 2),
            "by_category": expense_by_cat,
        },
        "vault": vault,
        "automations": automations,
        "analytics": {
            "agent_counts": agent_counts,
            "recent_logs": recent_logs,
            "productivity_score": productivity_score,
        },
    }


async def index(request):
    return FileResponse(STATIC_DIR / "index.html")


async def api_bootstrap(request):
    return JSONResponse(get_bootstrap_data())


async def api_chat(request):
    data = await request.json()
    text = (data.get("text") or "").strip()
    if not text:
        return JSONResponse({"error": "Message cannot be empty."}, status_code=400)
    history = data.get("history") or []
    bot.agents[-1].history = [
        (h["user"], h["assistant"]) for h in history[-4:] if h.get("user") and h.get("assistant")
    ]
    agent, reply, actions_taken, client_actions = bot.route_with_actions(text)
    return JSONResponse({
        "agent": agent,
        "reply": reply,
        "actions_taken": actions_taken,
        "client_actions": client_actions,
        "bootstrap": get_bootstrap_data(),
    })


async def api_transcribe(request):
    data = await request.json()
    audio_b64 = data.get("audio_base64") or ""
    mime_type = data.get("mime_type") or "audio/webm"
    if not audio_b64:
        return JSONResponse({"ok": False, "text": "No audio provided."}, status_code=400)
    try:
        raw = base64.b64decode(audio_b64)
        encoded = base64.b64encode(raw).decode()
    except Exception:
        return JSONResponse({"ok": False, "text": "Invalid audio payload."}, status_code=400)
    contents = [{"parts": [
        {"inlineData": {"mimeType": mime_type, "data": encoded}},
        {"text": "Write down exactly what is said."},
    ]}]
    ok, words = ask_gemini(contents, "Reply with only the spoken words in English letters, with no quotes.")
    return JSONResponse({"ok": ok, "text": words})


async def api_profile(request):
    data = await request.json()
    name = (data.get("name") or "").strip().title()
    if name:
        db.run(
            "REPLACE INTO memory(key, value, tag, pinned, updated_at) VALUES('name', ?, 'Profile', 0, ?)",
            (name, datetime.now().isoformat()),
        )
    else:
        db.run("DELETE FROM memory WHERE key='name'")
    return JSONResponse({"ok": True, "bootstrap": get_bootstrap_data()})


async def api_create_project(request):
    data = await request.json()
    name = (data.get("name") or "").strip()
    if not name:
        return JSONResponse({"error": "Project name is required."}, status_code=400)
    db.run("INSERT INTO projects(name, created_at) VALUES(?, ?)", (name, datetime.now().isoformat()))
    return JSONResponse({"ok": True, "bootstrap": get_bootstrap_data()})


async def api_delete_project(request):
    pid = int(request.path_params["id"])
    db.run("UPDATE tasks SET project_id=NULL WHERE project_id=?", (pid,))
    db.run("DELETE FROM projects WHERE id=?", (pid,))
    return JSONResponse({"ok": True, "bootstrap": get_bootstrap_data()})


async def api_create_task(request):
    data = await request.json()
    title = (data.get("title") or "").strip()
    if not title:
        return JSONResponse({"error": "Task title is required."}, status_code=400)
    priority = (data.get("priority") or "medium").lower()
    if priority not in ("high", "medium", "low"):
        priority = "medium"
    category = (data.get("category") or "General").strip() or "General"
    due_date = data.get("due_date") or None
    project_id = int(data["project_id"]) if data.get("project_id") else None
    recurrence = (data.get("recurrence") or "none").lower()
    db.run(
        "INSERT INTO tasks(title, done, priority, category, due_date, project_id, recurrence, created_at) "
        "VALUES(?, 0, ?, ?, ?, ?, ?, ?)",
        (title, priority, category, due_date, project_id, recurrence, datetime.now().isoformat()),
    )
    return JSONResponse({"ok": True, "bootstrap": get_bootstrap_data()})


async def api_update_task(request):
    tid = int(request.path_params["id"])
    data = await request.json()
    existing = db.run_dicts("SELECT * FROM tasks WHERE id=?", (tid,))
    if not existing:
        return JSONResponse({"error": "Task not found."}, status_code=404)
    cur = existing[0]
    title = (data["title"].strip() if "title" in data and data["title"].strip() else cur["title"])
    done = int(bool(data["done"])) if "done" in data else cur["done"]
    priority = data.get("priority", cur["priority"])
    category = data.get("category", cur["category"])
    due_date = data.get("due_date", cur["due_date"])
    project_id = data.get("project_id", cur.get("project_id"))
    recurrence = data.get("recurrence", cur.get("recurrence") or "none")
    db.run(
        "UPDATE tasks SET title=?, done=?, priority=?, category=?, due_date=?, project_id=?, recurrence=? WHERE id=?",
        (title, done, priority, category, due_date, project_id, recurrence, tid),
    )
    if done and not cur["done"]:
        if recurrence and recurrence != "none":
            db.run(
                "INSERT INTO tasks(title, done, priority, category, project_id, recurrence, created_at) "
                "VALUES(?, 0, ?, ?, ?, ?, ?)",
                (title, priority, category, project_id, recurrence, datetime.now().isoformat()),
            )
        run_automations(db, "task_completed")
    return JSONResponse({"ok": True, "bootstrap": get_bootstrap_data()})


async def api_delete_task(request):
    tid = int(request.path_params["id"])
    db.run("DELETE FROM tasks WHERE id=?", (tid,))
    return JSONResponse({"ok": True, "bootstrap": get_bootstrap_data()})


async def api_create_reminder(request):
    data = await request.json()
    title = (data.get("title") or "").strip()
    due_str = (data.get("due") or "").strip()
    priority = (data.get("priority") or "medium").lower()
    recurrence = (data.get("recurrence") or "none").lower()
    if not title or not due_str:
        return JSONResponse({"error": "Title and due date/time are required."}, status_code=400)
    try:
        due_dt = datetime.fromisoformat(due_str)
    except ValueError:
        return JSONResponse({"error": "Invalid date/time format."}, status_code=400)
    if due_dt <= datetime.now():
        return JSONResponse({"error": "Please pick a time in the future."}, status_code=400)
    db.run(
        "INSERT INTO reminders(title, due, done, priority, recurrence, created_at) VALUES(?, ?, 0, ?, ?, ?)",
        (title, due_dt.isoformat(), priority, recurrence, datetime.now().isoformat()),
    )
    return JSONResponse({"ok": True, "bootstrap": get_bootstrap_data()})


async def api_dismiss_reminder(request):
    rid = int(request.path_params["id"])
    bot.dismiss(rid)
    return JSONResponse({"ok": True, "bootstrap": get_bootstrap_data()})


async def api_snooze_reminder(request):
    rid = int(request.path_params["id"])
    data = await request.json()
    minutes = max(1, min(1440, int(data.get("minutes", 10))))
    new_due = (datetime.now() + timedelta(minutes=minutes)).isoformat()
    db.run("UPDATE reminders SET due=?, done=0 WHERE id=?", (new_due, rid))
    return JSONResponse({"ok": True, "bootstrap": get_bootstrap_data()})


async def api_delete_reminder(request):
    rid = int(request.path_params["id"])
    db.run("DELETE FROM reminders WHERE id=?", (rid,))
    return JSONResponse({"ok": True, "bootstrap": get_bootstrap_data()})


async def api_create_agenda(request):
    data = await request.json()
    title = (data.get("title") or "").strip()
    start_time = (data.get("start_time") or "").strip()
    end_time = (data.get("end_time") or "").strip()
    block_date = (data.get("block_date") or date.today().isoformat()).strip()
    category = (data.get("category") or "Deep Work").strip()
    if not title or not start_time or not end_time:
        return JSONResponse({"error": "Title, start time, and end time are required."}, status_code=400)
    db.run(
        "INSERT INTO time_blocks(title, start_time, end_time, block_date, category, created_at) VALUES(?, ?, ?, ?, ?, ?)",
        (title, start_time, end_time, block_date, category, datetime.now().isoformat()),
    )
    return JSONResponse({"ok": True, "bootstrap": get_bootstrap_data()})


async def api_delete_agenda(request):
    bid = int(request.path_params["id"])
    db.run("DELETE FROM time_blocks WHERE id=?", (bid,))
    return JSONResponse({"ok": True, "bootstrap": get_bootstrap_data()})


async def api_create_note(request):
    data = await request.json()
    value = (data.get("value") or "").strip()
    if not value:
        return JSONResponse({"error": "Note content cannot be empty."}, status_code=400)
    tag = (data.get("tag") or "General").strip() or "General"
    pinned = int(bool(data.get("pinned", False)))
    now = datetime.now().isoformat()
    db.run(
        "INSERT INTO memory(key, value, tag, pinned, updated_at) VALUES(?, ?, ?, ?, ?)",
        (f"note-{now}", value, tag, pinned, now),
    )
    return JSONResponse({"ok": True, "bootstrap": get_bootstrap_data()})


async def api_update_note(request):
    key = request.path_params["key"]
    data = await request.json()
    existing = db.run_dicts("SELECT * FROM memory WHERE key=?", (key,))
    if not existing:
        return JSONResponse({"error": "Note not found."}, status_code=404)
    cur = existing[0]
    value = data["value"].strip() if "value" in data and data["value"].strip() else cur["value"]
    tag = data.get("tag", cur["tag"])
    pinned = int(bool(data["pinned"])) if "pinned" in data else cur["pinned"]
    db.run(
        "UPDATE memory SET value=?, tag=?, pinned=?, updated_at=? WHERE key=?",
        (value, tag, pinned, datetime.now().isoformat(), key),
    )
    return JSONResponse({"ok": True, "bootstrap": get_bootstrap_data()})


async def api_delete_note(request):
    key = request.path_params["key"]
    db.run("DELETE FROM memory WHERE key=?", (key,))
    return JSONResponse({"ok": True, "bootstrap": get_bootstrap_data()})


async def api_create_habit(request):
    data = await request.json()
    name = (data.get("name") or "").strip()
    if not name:
        return JSONResponse({"error": "Habit name is required."}, status_code=400)
    icon = (data.get("icon") or "🔥").strip() or "🔥"
    db.run(
        "INSERT INTO habits(name, icon, created_at) VALUES(?, ?, ?)",
        (name, icon, datetime.now().isoformat()),
    )
    return JSONResponse({"ok": True, "bootstrap": get_bootstrap_data()})


async def api_toggle_habit(request):
    hid = int(request.path_params["id"])
    data = await request.json() if await request.body() else {}
    target_date = data.get("date") or date.today().isoformat()
    existing = db.run(
        "SELECT id FROM habit_logs WHERE habit_id=? AND logged_date=?",
        (hid, target_date),
    )
    if existing:
        db.run("DELETE FROM habit_logs WHERE id=?", (existing[0][0],))
    else:
        db.run("INSERT INTO habit_logs(habit_id, logged_date) VALUES(?, ?)", (hid, target_date))
    return JSONResponse({"ok": True, "bootstrap": get_bootstrap_data()})


async def api_delete_habit(request):
    hid = int(request.path_params["id"])
    db.run("DELETE FROM habit_logs WHERE habit_id=?", (hid,))
    db.run("DELETE FROM habits WHERE id=?", (hid,))
    return JSONResponse({"ok": True, "bootstrap": get_bootstrap_data()})


async def api_log_focus(request):
    data = await request.json()
    duration = max(1, min(180, int(data.get("duration_minutes", 25))))
    task_title = (data.get("task_title") or "Deep Focus").strip()
    mode = (data.get("mode") or "focus").strip()
    db.run(
        "INSERT INTO focus_sessions(task_title, duration_minutes, mode, completed_at) VALUES(?, ?, ?, ?)",
        (task_title, duration, mode, datetime.now().isoformat()),
    )
    triggered = run_automations(db, "focus_completed")
    return JSONResponse({"ok": True, "automations_triggered": triggered, "bootstrap": get_bootstrap_data()})


async def api_create_goal(request):
    data = await request.json()
    title = (data.get("title") or "").strip()
    if not title:
        return JSONResponse({"error": "Goal title is required."}, status_code=400)
    target = max(1, int(data.get("target_value") or 100))
    unit = (data.get("unit") or "%").strip() or "%"
    deadline = data.get("deadline") or None
    db.run(
        "INSERT INTO goals(title, target_value, current_value, unit, deadline, created_at) VALUES(?, ?, 0, ?, ?, ?)",
        (title, target, unit, deadline, datetime.now().isoformat()),
    )
    return JSONResponse({"ok": True, "bootstrap": get_bootstrap_data()})


async def api_update_goal(request):
    gid = int(request.path_params["id"])
    data = await request.json()
    row = db.run_dicts("SELECT * FROM goals WHERE id=?", (gid,))
    if not row:
        return JSONResponse({"error": "Goal not found."}, status_code=404)
    cur = row[0]
    val = max(0, min(cur["target_value"], int(data.get("current_value", cur["current_value"]))))
    db.run("UPDATE goals SET current_value=? WHERE id=?", (val, gid))
    return JSONResponse({"ok": True, "bootstrap": get_bootstrap_data()})


async def api_delete_goal(request):
    gid = int(request.path_params["id"])
    db.run("DELETE FROM goals WHERE id=?", (gid,))
    return JSONResponse({"ok": True, "bootstrap": get_bootstrap_data()})


async def api_create_expense(request):
    data = await request.json()
    title = (data.get("title") or "").strip()
    amount = float(data.get("amount") or 0)
    if not title or amount <= 0:
        return JSONResponse({"error": "Title and positive amount are required."}, status_code=400)
    category = (data.get("category") or "General").strip() or "General"
    db.run(
        "INSERT INTO expenses(title, amount, category, spent_at) VALUES(?, ?, ?, ?)",
        (title, amount, category, datetime.now().isoformat()),
    )
    return JSONResponse({"ok": True, "bootstrap": get_bootstrap_data()})


async def api_delete_expense(request):
    eid = int(request.path_params["id"])
    db.run("DELETE FROM expenses WHERE id=?", (eid,))
    return JSONResponse({"ok": True, "bootstrap": get_bootstrap_data()})


async def api_create_vault(request):
    data = await request.json()
    title = (data.get("title") or "").strip()
    if not title:
        return JSONResponse({"error": "Title is required."}, status_code=400)
    url = (data.get("url") or "").strip()
    content = (data.get("content") or "").strip()
    kind = (data.get("kind") or ("link" if url else "snippet")).strip()
    tag = (data.get("tag") or "General").strip() or "General"
    db.run(
        "INSERT INTO vault(title, url, content, kind, tag, created_at) VALUES(?, ?, ?, ?, ?, ?)",
        (title, url, content, kind, tag, datetime.now().isoformat()),
    )
    return JSONResponse({"ok": True, "bootstrap": get_bootstrap_data()})


async def api_delete_vault(request):
    vid = int(request.path_params["id"])
    db.run("DELETE FROM vault WHERE id=?", (vid,))
    return JSONResponse({"ok": True, "bootstrap": get_bootstrap_data()})


async def api_analyze_doc(request):
    data = await request.json()
    title = (data.get("title") or "Document Study").strip()
    text = (data.get("text") or "").strip()
    create_tasks = bool(data.get("create_tasks", False))
    if not text:
        return JSONResponse({"error": "Paste text or upload a file to analyze."}, status_code=400)

    instruction = (
        "Analyze the document and return ONLY valid JSON: "
        '{"summary": "concise 3-bullet summary", "flashcards": [{"q": "...", "a": "..."}], '
        '"tasks": ["action item 1", "action item 2"]}'
    )
    ok, raw = ask_gemini([{"role": "user", "parts": [{"text": text[:12000]}]}], instruction, json_mode=True)
    result = None
    if ok:
        try:
            result = json.loads(raw)
        except ValueError:
            result = None
    if not result:
        sentences = [s.strip() for s in text.replace("\n", " ").split(".") if len(s.strip()) > 15]
        summary = "\n".join(f"- {s}" for s in sentences[:3]) or text[:240]
        result = {
            "summary": summary,
            "flashcards": [{"q": f"Key takeaway from {title}?", "a": sentences[0] if sentences else text[:120]}],
            "tasks": [f"Review {title}"],
        }

    now_iso = datetime.now().isoformat()
    db.run(
        "INSERT INTO vault(title, content, kind, tag, created_at) VALUES(?, ?, 'flashcard', 'Study', ?)",
        (title, json.dumps(result), now_iso),
    )
    if create_tasks:
        for t in (result.get("tasks") or [])[:5]:
            db.run(
                "INSERT INTO tasks(title, done, priority, category, created_at) VALUES(?, 0, 'medium', 'Study', ?)",
                (str(t)[:120], now_iso),
            )
    return JSONResponse({"ok": True, "analysis": result, "bootstrap": get_bootstrap_data()})


async def api_briefing(request):
    boot = get_bootstrap_data()
    open_tasks = [t["title"] for t in boot["tasks"] if not t["done"]][:6]
    rems = [f"{r['title']} ({r['due'][:16]})" for r in boot["reminders"][:5]]
    habits_left = [h["name"] for h in boot["habits"] if not h["done_today"]]
    prompt = (
        f"Open tasks: {open_tasks}\n"
        f"Upcoming reminders: {rems}\n"
        f"Habits pending today: {habits_left}\n"
        f"Focus today: {boot['focus']['today_minutes']} mins\n"
        f"Productivity score: {boot['analytics']['productivity_score']}/100"
    )
    ok, reply = ask_gemini(
        [{"role": "user", "parts": [{"text": prompt}]}],
        "You are Axiom. Give a crisp, motivating 4-bullet daily briefing based on the user's live data.",
    )
    if not ok:
        reply = (
            f"**Axiom Daily Briefing**\n"
            f"- **Tasks**: {len(open_tasks)} open ({', '.join(open_tasks[:3]) or 'All clear!'})\n"
            f"- **Reminders**: {len(rems)} upcoming\n"
            f"- **Habits Pending**: {', '.join(habits_left) or 'All habits completed today!'}\n"
            f"- **Focus Today**: {boot['focus']['today_minutes']} minutes"
        )
    return JSONResponse({"ok": True, "briefing": reply})


async def api_create_automation(request):
    data = await request.json()
    name = (data.get("name") or "").strip()
    trigger_type = (data.get("trigger_type") or "focus_completed").strip()
    action_type = (data.get("action_type") or "create_note").strip()
    action_param = (data.get("action_param") or "").strip()
    if not name:
        return JSONResponse({"error": "Automation name is required."}, status_code=400)
    db.run(
        "INSERT INTO automations(name, trigger_type, action_type, action_param, enabled, created_at) "
        "VALUES(?, ?, ?, ?, 1, ?)",
        (name, trigger_type, action_type, action_param, datetime.now().isoformat()),
    )
    return JSONResponse({"ok": True, "bootstrap": get_bootstrap_data()})


async def api_toggle_automation(request):
    aid = int(request.path_params["id"])
    row = db.run("SELECT enabled FROM automations WHERE id=?", (aid,))
    if not row:
        return JSONResponse({"error": "Automation not found."}, status_code=404)
    db.run("UPDATE automations SET enabled=? WHERE id=?", (0 if row[0][0] else 1, aid))
    return JSONResponse({"ok": True, "bootstrap": get_bootstrap_data()})


async def api_delete_automation(request):
    aid = int(request.path_params["id"])
    db.run("DELETE FROM automations WHERE id=?", (aid,))
    return JSONResponse({"ok": True, "bootstrap": get_bootstrap_data()})


async def api_export(request):
    payload = json.dumps(get_bootstrap_data(), indent=2)
    return Response(
        content=payload,
        media_type="application/json",
        headers={"Content-Disposition": 'attachment; filename="axiom-backup.json"'},
    )


routes = [
    Route("/", index),
    Route("/api/bootstrap", api_bootstrap, methods=["GET"]),
    Route("/api/chat", api_chat, methods=["POST"]),
    Route("/api/transcribe", api_transcribe, methods=["POST"]),
    Route("/api/profile", api_profile, methods=["POST"]),
    Route("/api/projects", api_create_project, methods=["POST"]),
    Route("/api/projects/{id:int}", api_delete_project, methods=["DELETE"]),
    Route("/api/tasks", api_create_task, methods=["POST"]),
    Route("/api/tasks/{id:int}", api_update_task, methods=["PATCH"]),
    Route("/api/tasks/{id:int}", api_delete_task, methods=["DELETE"]),
    Route("/api/reminders", api_create_reminder, methods=["POST"]),
    Route("/api/reminders/{id:int}/dismiss", api_dismiss_reminder, methods=["POST"]),
    Route("/api/reminders/{id:int}/snooze", api_snooze_reminder, methods=["POST"]),
    Route("/api/reminders/{id:int}", api_delete_reminder, methods=["DELETE"]),
    Route("/api/agenda", api_create_agenda, methods=["POST"]),
    Route("/api/agenda/{id:int}", api_delete_agenda, methods=["DELETE"]),
    Route("/api/notes", api_create_note, methods=["POST"]),
    Route("/api/notes/{key:path}", api_update_note, methods=["PATCH"]),
    Route("/api/notes/{key:path}", api_delete_note, methods=["DELETE"]),
    Route("/api/habits", api_create_habit, methods=["POST"]),
    Route("/api/habits/{id:int}/toggle", api_toggle_habit, methods=["POST"]),
    Route("/api/habits/{id:int}", api_delete_habit, methods=["DELETE"]),
    Route("/api/focus", api_log_focus, methods=["POST"]),
    Route("/api/goals", api_create_goal, methods=["POST"]),
    Route("/api/goals/{id:int}", api_update_goal, methods=["PATCH"]),
    Route("/api/goals/{id:int}", api_delete_goal, methods=["DELETE"]),
    Route("/api/expenses", api_create_expense, methods=["POST"]),
    Route("/api/expenses/{id:int}", api_delete_expense, methods=["DELETE"]),
    Route("/api/vault", api_create_vault, methods=["POST"]),
    Route("/api/vault/{id:int}", api_delete_vault, methods=["DELETE"]),
    Route("/api/analyze-doc", api_analyze_doc, methods=["POST"]),
    Route("/api/briefing", api_briefing, methods=["POST"]),
    Route("/api/automations", api_create_automation, methods=["POST"]),
    Route("/api/automations/{id:int}", api_toggle_automation, methods=["PATCH"]),
    Route("/api/automations/{id:int}", api_delete_automation, methods=["DELETE"]),
    Route("/api/export", api_export, methods=["GET"]),
    Mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static"),
]

app = Starlette(routes=routes)

if __name__ == "__main__":
    uvicorn.run("app:app", host="127.0.0.1", port=8000, reload=False)
