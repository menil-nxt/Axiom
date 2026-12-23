/* Axiom · Intelligent Personal OS — Frontend Controller */

const AGENTS = [
  { name: "Reminder Agent", icon: "⏰" },
  { name: "Task Agent", icon: "✅" },
  { name: "Habit Agent", icon: "🔥" },
  { name: "Focus Agent", icon: "◎" },
  { name: "Expense Agent", icon: "💳" },
  { name: "Memory Agent", icon: "🧠" },
  { name: "Information Agent", icon: "💡" },
  { name: "AI Agent", icon: "✨" },
];

const VIEW_META = {
  overview: { title: "Overview", sub: "Your intelligent command center" },
  chat: { title: "Axiom Chat", sub: "Multi-agent conversational studio" },
  agenda: { title: "Daily Agenda", sub: "Time-blocking & daily schedule" },
  tasks: { title: "Tasks & Projects", sub: "Prioritize, organize, and ship" },
  reminders: { title: "Reminders", sub: "Time-aware alerts & recurrence" },
  focus: { title: "Focus Studio", sub: "Pomodoro & deep work timer" },
  habits: { title: "Habit Streaks", sub: "Daily consistency & momentum" },
  goals: { title: "Goals & OKRs", sub: "Long-term milestones & progress" },
  notes: { title: "Notes & Memory", sub: "Pinned knowledge & quick capture" },
  vault: { title: "Doc & Vault", sub: "Document analyzer, flashcards & links" },
  expenses: { title: "Expenses", sub: "Spending tracker & category insights" },
  automations: { title: "Automations", sub: "Smart trigger-action workflows" },
  analytics: { title: "Analytics", sub: "Agent telemetry & productivity score" },
};

const state = {
  view: "overview",
  data: null,
  chat: JSON.parse(localStorage.getItem("nova_chat_v2") || "[]"),
  isSending: false,
  taskViewMode: "list",
  taskFilter: "all",
  projectFilter: "all",
  noteSearch: "",
  noteTagFilter: "All",
  briefingText: "",
  notifiedReminders: new Set(),
  focus: {
    mode: "focus",
    durationSec: 25 * 60,
    remainingSec: 25 * 60,
    running: false,
    taskTitle: "Deep Focus",
    intervalId: null,
  },
  recorder: null,
  recording: false,
};

const $ = (sel) => document.querySelector(sel);

/* ---------- Utilities ---------- */
function esc(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function renderMarkdown(text) {
  const safe = esc(text);
  const lines = safe.split("\n");
  let html = "";
  let inList = false;
  for (const line of lines) {
    const trimmed = line.trim();
    if (trimmed.startsWith("- ")) {
      if (!inList) { html += "<ul>"; inList = true; }
      html += `<li>${inlineFmt(trimmed.slice(2))}</li>`;
    } else {
      if (inList) { html += "</ul>"; inList = false; }
      if (trimmed) html += `<p>${inlineFmt(trimmed)}</p>`;
    }
  }
  if (inList) html += "</ul>";
  return html || `<p>${safe}</p>`;
}

function inlineFmt(s) {
  return s
    .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
    .replace(/`([^`]+)`/g, "<code>$1</code>");
}

function toast(msg) {
  const el = document.createElement("div");
  el.className = "toast";
  el.textContent = msg;
  $("#toast-stack").appendChild(el);
  setTimeout(() => el.remove(), 3200);
}

async function api(url, opts = {}) {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json" },
    ...opts,
  });
  const json = await res.json();
  if (!res.ok) throw new Error(json.error || "Request failed");
  if (json.bootstrap) {
    state.data = json.bootstrap;
    syncChrome();
  }
  return json;
}

/* ---------- Confetti Celebration ---------- */
function burstConfetti() {
  const canvas = $("#confetti-canvas");
  const ctx = canvas.getContext("2d");
  canvas.width = window.innerWidth;
  canvas.height = window.innerHeight;
  const colors = ["#8b5cf6", "#06b6d4", "#10b981", "#f59e0b", "#ec4899"];
  const pieces = Array.from({ length: 65 }, () => ({
    x: canvas.width * (0.3 + Math.random() * 0.4),
    y: canvas.height * 0.45,
    vx: (Math.random() - 0.5) * 14,
    vy: -Math.random() * 12 - 4,
    size: 5 + Math.random() * 6,
    color: colors[Math.floor(Math.random() * colors.length)],
    life: 1,
  }));
  function tick() {
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    let alive = false;
    for (const p of pieces) {
      p.x += p.vx;
      p.y += p.vy;
      p.vy += 0.38;
      p.life -= 0.018;
      if (p.life > 0) {
        alive = true;
        ctx.globalAlpha = p.life;
        ctx.fillStyle = p.color;
        ctx.fillRect(p.x, p.y, p.size, p.size * 0.7);
      }
    }
    ctx.globalAlpha = 1;
    if (alive) requestAnimationFrame(tick);
    else ctx.clearRect(0, 0, canvas.width, canvas.height);
  }
  requestAnimationFrame(tick);
}

function playChime() {
  try {
    const ctx = new (window.AudioContext || window.webkitAudioContext)();
    [523.25, 659.25, 783.99].forEach((freq, idx) => {
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = "sine";
      osc.frequency.value = freq;
      gain.gain.setValueAtTime(0.08, ctx.currentTime + idx * 0.14);
      gain.gain.exponentialRampToValueAtTime(0.0001, ctx.currentTime + idx * 0.14 + 0.7);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start(ctx.currentTime + idx * 0.14);
      osc.stop(ctx.currentTime + idx * 0.14 + 0.75);
    });
  } catch {}
}

/* ---------- Chrome & Navigation ---------- */
function renderAgentConstellation(activeAgent = null) {
  $("#agent-constellation").innerHTML = AGENTS.map((a) => `
    <div class="agent-mini ${activeAgent === a.name ? "pulsing" : ""}">
      <span>${a.icon} ${a.name.replace(" Agent", "")}</span>
      <span class="agent-dot"></span>
    </div>
  `).join("");
}

function syncChrome() {
  if (!state.data) return;
  const { profile, tasks, reminders, due_reminders, analytics } = state.data;
  const name = profile.name || "Guest User";
  $("#profile-name-label").textContent = name;
  $("#profile-avatar").textContent = name[0].toUpperCase();

  const openTasks = tasks.filter((t) => !t.done).length;
  $("#nav-tasks-count").textContent = openTasks;
  $("#nav-reminders-count").textContent = reminders.length;
  $("#topbar-score").textContent = analytics.productivity_score;

  const badge = $("#bell-badge");
  if (due_reminders.length) {
    badge.textContent = due_reminders.length;
    badge.classList.remove("hidden");
    due_reminders.forEach((r) => {
      if (!state.notifiedReminders.has(r.id)) {
        state.notifiedReminders.add(r.id);
        sendDesktopNotification("Axiom Reminder Due", r.title);
      }
    });
  } else {
    badge.classList.add("hidden");
  }

  $("#due-banner-stack").innerHTML = due_reminders.map((r) => `
    <div class="due-banner">
      <div><strong>⏰ Reminder Due:</strong> ${esc(r.title)}</div>
      <div style="display:flex;gap:8px;">
        <button class="btn btn-sm" onclick="snoozeReminder(${r.id}, 10)">Snooze 10m</button>
        <button class="btn btn-sm btn-primary" onclick="dismissReminder(${r.id})">Dismiss</button>
      </div>
    </div>
  `).join("");
}

function navigate(view) {
  state.view = view;
  document.querySelectorAll(".nav-item").forEach((el) => {
    el.classList.toggle("active", el.dataset.view === view);
  });
  const meta = VIEW_META[view] || VIEW_META.overview;
  $("#topbar-title").textContent = meta.title;
  $("#topbar-sub").textContent = meta.sub;
  $("#sidebar").classList.remove("open");
  renderView();
}

function renderView() {
  const container = $("#view-container");
  container.classList.remove("view-enter");
  void container.offsetWidth;
  container.classList.add("view-enter");

  if (!state.data) {
    container.innerHTML = `<div class="glass-card">Loading Axiom Personal OS...</div>`;
    return;
  }

  switch (state.view) {
    case "overview": renderOverview(container); break;
    case "chat": renderChat(container); break;
    case "agenda": renderAgenda(container); break;
    case "tasks": renderTasks(container); break;
    case "reminders": renderReminders(container); break;
    case "focus": renderFocus(container); break;
    case "habits": renderHabits(container); break;
    case "goals": renderGoals(container); break;
    case "notes": renderNotes(container); break;
    case "vault": renderVault(container); break;
    case "expenses": renderExpenses(container); break;
    case "automations": renderAutomations(container); break;
    case "analytics": renderAnalytics(container); break;
  }
}

/* ---------- 1. Overview ---------- */
function renderOverview(el) {
  const { profile, tasks, reminders, habits, focus, analytics } = state.data;
  const hour = new Date().getHours();
  const greet = hour < 12 ? "Good morning" : hour < 17 ? "Good afternoon" : "Good evening";
  const who = profile.name ? `, ${esc(profile.name)}` : "";
  const openTasks = tasks.filter((t) => !t.done);
  const doneHabits = habits.filter((h) => h.done_today).length;

  el.innerHTML = `
    <div class="hero-banner stagger-item" style="--i:0">
      <div style="display:flex;justify-content:space-between;align-items:start;gap:12px;flex-wrap:wrap;">
        <div>
          <h1>${greet}${who} 👋</h1>
          <p>Your intelligent agents are online and ready to orchestrate your day.</p>
        </div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          <button class="btn btn-sm" onclick="generateBriefing()">✨ Daily Briefing</button>
          <button class="btn btn-sm" onclick="requestDesktopNotifs()">🔔 Desktop Alerts</button>
          <a class="btn btn-sm" href="/api/export" download="axiom-backup.json" style="text-decoration:none;">⬇ Backup JSON</a>
        </div>
      </div>
      <form class="quick-ask-bar" id="hero-ask-form">
        <input type="text" id="hero-ask-input" placeholder="Ask Axiom anything or type a command (e.g. 'Make a new AI assignment reminder for me')..." />
        <button type="submit" class="btn btn-primary">Ask Axiom ✦</button>
      </form>
      ${state.briefingText ? `
        <div class="glass-card" style="margin-top:16px;background:rgba(255,255,255,0.06);">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;">
            <strong>✨ Axiom Daily Briefing</strong>
            <button class="btn btn-sm btn-ghost" onclick="state.briefingText='';renderView();">✕</button>
          </div>
          <div style="font-size:0.9rem;line-height:1.5;">${renderMarkdown(state.briefingText)}</div>
        </div>
      ` : ""}
    </div>

    <div class="bento-4">
      <div class="glass-card kpi-card stagger-item" style="--i:1">
        <span class="kpi-label">Productivity Score</span>
        <span class="kpi-value">${analytics.productivity_score}<span style="font-size:1rem;opacity:.6">/100</span></span>
        <span class="kpi-foot">Live daily momentum</span>
      </div>
      <div class="glass-card kpi-card stagger-item" style="--i:2">
        <span class="kpi-label">Open Tasks</span>
        <span class="kpi-value">${openTasks.length}</span>
        <span class="kpi-foot">${tasks.length - openTasks.length} completed</span>
      </div>
      <div class="glass-card kpi-card stagger-item" style="--i:3">
        <span class="kpi-label">Habits Today</span>
        <span class="kpi-value">${doneHabits}/${habits.length}</span>
        <span class="kpi-foot">Daily check-ins</span>
      </div>
      <div class="glass-card kpi-card stagger-item" style="--i:4">
        <span class="kpi-label">Focus Today</span>
        <span class="kpi-value">${focus.today_minutes}<span style="font-size:1rem;opacity:.6">m</span></span>
        <span class="kpi-foot">${focus.total_minutes}m all-time</span>
      </div>
    </div>

    <div class="bento-2">
      <div class="glass-card stagger-item" style="--i:5">
        <div class="toolbar" style="margin-bottom:12px;">
          <strong>⚡ Priority Tasks</strong>
          <button class="btn btn-sm" onclick="navigate('tasks')">View all</button>
        </div>
        ${openTasks.slice(0, 4).map((t) => `
          <div class="task-row" style="padding:10px 14px;">
            <div class="task-check" onclick="toggleTask(${t.id}, true)"></div>
            <div style="flex:1;">
              <div class="task-title">${esc(t.title)}</div>
              <div class="muted" style="font-size:0.75rem;">${esc(t.category)}</div>
            </div>
            <span class="badge prio-${t.priority}">${t.priority}</span>
          </div>
        `).join("") || `<p class="muted">No open tasks. Enjoy your clear slate!</p>`}
      </div>

      <div class="glass-card stagger-item" style="--i:6">
        <div class="toolbar" style="margin-bottom:12px;">
          <strong>⏰ Upcoming Reminders</strong>
          <button class="btn btn-sm" onclick="navigate('reminders')">Manage</button>
        </div>
        ${reminders.slice(0, 4).map((r) => `
          <div class="task-row" style="padding:10px 14px;">
            <span style="font-size:1.1rem;">⏰</span>
            <div style="flex:1;">
              <div class="task-title">${esc(r.title)}</div>
              <div class="muted" style="font-size:0.75rem;">${new Date(r.due).toLocaleString()}</div>
            </div>
            <button class="btn btn-sm" onclick="dismissReminder(${r.id})">Done</button>
          </div>
        `).join("") || `<p class="muted">No upcoming reminders.</p>`}
      </div>
    </div>

    <div class="glass-card stagger-item" style="--i:7">
      <div class="toolbar" style="margin-bottom:12px;">
        <strong>🔥 Quick Habit Check-In</strong>
        <button class="btn btn-sm" onclick="navigate('habits')">Open Habits</button>
      </div>
      <div style="display:flex;flex-wrap:wrap;gap:10px;">
        ${habits.map((h) => `
          <button class="btn ${h.done_today ? "btn-primary" : ""}" onclick="toggleHabit(${h.id})">
            <span>${esc(h.icon)}</span>
            <span>${esc(h.name)}</span>
            <span class="badge">${h.streak}d</span>
          </button>
        `).join("") || `<p class="muted">No habits yet. Create one in Habit Streaks!</p>`}
      </div>
    </div>
  `;

  $("#hero-ask-form").onsubmit = async (e) => {
    e.preventDefault();
    const val = $("#hero-ask-input").value.trim();
    if (!val) return;
    navigate("chat");
    await sendChatMessage(val);
  };
}

/* ---------- 2. Nova Chat ---------- */
function renderChat(el) {
  const ideas = [
    ["📋 Show my tasks", "show tasks"],
    ["⏰ Set reminder", "remind me to stretch in 15 minutes"],
    ["🔥 My habits", "show habits"],
    ["◎ Focus stats", "focus stats"],
    ["🧮 Quick math", "calculate (12+8)*3"],
    ["❓ Capabilities", "help"],
  ];

  el.innerHTML = `
    <div class="chat-layout">
      <div class="chat-header-bar">
        <div class="agent-pipeline">
          <span class="pipeline-dot ${state.isSending ? "routing" : ""}" id="pipeline-dot"></span>
          <span id="pipeline-status">${state.isSending ? "Coordinator → routing to best agent..." : "7 Intelligent Agents Ready"}</span>
        </div>
        <div style="display:flex;gap:8px;">
          <button class="btn btn-sm" onclick="exportChat()" ${state.chat.length ? "" : "disabled"}>⬇ Export</button>
          <button class="btn btn-sm btn-danger" onclick="clearChat()" ${state.chat.length ? "" : "disabled"}>🗑 Clear</button>
        </div>
      </div>

      <div class="chat-messages" id="chat-messages">
        ${state.chat.length ? state.chat.map((m) => renderChatBubble(m)).join("") : `
          <div class="chat-empty">
            <div class="brand-orb brand-logo-wrap" style="margin:0 auto;width:62px;height:62px;">
              <img src="/static/axiom-logo.jpg" alt="Axiom Logo" class="brand-logo-img" />
            </div>
            <h2>Ask Axiom Anything</h2>
            <p class="muted">Axiom's Coordinator routes your message to specialized agents for Tasks, Reminders, Habits, Focus, Memory, Math, or Gemini AI.</p>
            <div class="idea-grid">
              ${ideas.map(([label, cmd]) => `
                <button class="idea-chip" onclick="sendChatMessage('${esc(cmd)}')">${label}</button>
              `).join("")}
            </div>
          </div>
        `}
        ${state.isSending ? `
          <div class="msg-row">
            <div class="msg-avatar">✦</div>
            <div class="msg-bubble"><div class="typing-dots"><span></span><span></span><span></span></div></div>
          </div>
        ` : ""}
      </div>

      <form class="chat-composer" id="chat-form">
        <button type="button" class="icon-btn mic-btn ${state.recording ? "recording" : ""}" id="mic-btn" title="Voice input">🎙️</button>
        <input type="text" id="chat-input" placeholder="Message Axiom... (try 'Make a new AI assignment reminder for me')" autocomplete="off" />
        <button type="submit" class="btn btn-primary" ${state.isSending ? "disabled" : ""}>Send ↑</button>
      </form>
    </div>
  `;

  const box = $("#chat-messages");
  box.scrollTop = box.scrollHeight;

  $("#chat-form").onsubmit = async (e) => {
    e.preventDefault();
    const val = $("#chat-input").value.trim();
    if (!val || state.isSending) return;
    $("#chat-input").value = "";
    await sendChatMessage(val);
  };

  $("#mic-btn").onclick = toggleVoiceRecording;
}

function renderChatBubble(m) {
  if (m.role === "user") {
    return `
      <div class="msg-row user">
        <div class="msg-avatar">You</div>
        <div class="msg-bubble">${esc(m.text)}</div>
      </div>
    `;
  }
  const agentObj = AGENTS.find((a) => a.name === m.agent) || { icon: "🤖" };
  const actionsHtml = (m.actions_taken && m.actions_taken.length)
    ? `<div style="display:flex;flex-wrap:wrap;gap:6px;margin-top:10px;">
        ${m.actions_taken.map((a) => `
          <button class="btn btn-sm" style="background:rgba(16,185,129,0.14);border-color:rgba(16,185,129,0.35);color:#34d399;" onclick="navigate('${esc(a.section)}')">
            <span>✓ ${esc(a.icon)} ${esc(a.text)}</span>
            <span style="opacity:0.8;">→</span>
          </button>
        `).join("")}
      </div>`
    : "";
  return `
    <div class="msg-row">
      <div class="msg-avatar">${agentObj.icon}</div>
      <div class="msg-bubble">
        <div style="margin-bottom:6px;"><span class="badge">${agentObj.icon} ${esc(m.agent)}</span></div>
        ${renderMarkdown(m.text)}
        ${actionsHtml}
      </div>
    </div>
  `;
}

async function sendChatMessage(text) {
  state.chat.push({ role: "user", text });
  state.isSending = true;
  if (state.view === "chat") renderView();

  const history = [];
  for (let i = 1; i < state.chat.length; i++) {
    if (state.chat[i].role === "assistant" && state.chat[i].agent === "AI Agent") {
      history.push({ user: state.chat[i - 1].text, assistant: state.chat[i].text });
    }
  }

  try {
    const res = await api("/api/chat", {
      method: "POST",
      body: JSON.stringify({ text, history }),
    });
    state.chat.push({
      role: "assistant",
      agent: res.agent,
      text: res.reply,
      actions_taken: res.actions_taken || [],
    });
    localStorage.setItem("nova_chat_v2", JSON.stringify(state.chat));
    renderAgentConstellation(res.agent);
    setTimeout(() => renderAgentConstellation(null), 2200);

    if (res.actions_taken && res.actions_taken.length) {
      burstConfetti();
      toast(`Executed: ${res.actions_taken.map((a) => a.text).join(", ")}`);
    }
    for (const ca of res.client_actions || []) {
      if (ca.type === "start_focus") {
        startFocusFromAction(ca.duration_minutes, ca.task_title, ca.mode);
      }
    }
  } catch (err) {
    state.chat.push({ role: "assistant", agent: "Information Agent", text: `Error: ${err.message}` });
  } finally {
    state.isSending = false;
    if (state.view === "chat") renderView();
  }
}

function clearChat() {
  state.chat = [];
  localStorage.removeItem("nova_chat_v2");
  renderView();
}

function exportChat() {
  const content = state.chat.map((m) => `${m.role === "user" ? "You" : m.agent}: ${m.text}`).join("\n\n");
  const blob = new Blob([content], { type: "text/plain" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = "axiom-chat.txt";
  a.click();
}

async function toggleVoiceRecording() {
  if (state.recording && state.recorder) {
    state.recorder.stop();
    state.recording = false;
    renderView();
    return;
  }
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    const chunks = [];
    const recorder = new MediaRecorder(stream);
    recorder.ondataavailable = (e) => chunks.push(e.data);
    recorder.onstop = async () => {
      stream.getTracks().forEach((t) => t.stop());
      const blob = new Blob(chunks, { type: recorder.mimeType || "audio/webm" });
      const reader = new FileReader();
      reader.onloadend = async () => {
        const b64 = reader.result.split(",")[1];
        toast("Transcribing voice...");
        try {
          const res = await api("/api/transcribe", {
            method: "POST",
            body: JSON.stringify({ audio_base64: b64, mime_type: blob.type || "audio/webm" }),
          });
          if (res.ok && res.text) {
            await sendChatMessage(res.text);
          } else {
            toast(res.text || "Could not transcribe audio.");
          }
        } catch (err) {
          toast(err.message);
        }
      };
      reader.readAsDataURL(blob);
    };
    state.recorder = recorder;
    state.recording = true;
    recorder.start();
    toast("Listening... click mic again to send.");
    renderView();
  } catch {
    toast("Microphone access denied or unavailable.");
  }
}

/* ---------- 3. Tasks ---------- */
function renderTasks(el) {
  const all = state.data.tasks;
  const projects = state.data.projects || [];
  const doneCount = all.filter((t) => t.done).length;
  const pct = all.length ? Math.round((doneCount / all.length) * 100) : 0;

  const filtered = all.filter((t) => {
    if (state.projectFilter !== "all" && String(t.project_id) !== String(state.projectFilter)) return false;
    if (state.taskFilter === "open") return !t.done;
    if (state.taskFilter === "done") return t.done;
    if (state.taskFilter === "high") return t.priority === "high" && !t.done;
    return true;
  });

  el.innerHTML = `
    <div class="glass-card stagger-item" style="--i:0; margin-bottom:16px;">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:12px;">
        <strong>📁 Projects</strong>
        <form id="project-form" style="display:flex;gap:8px;">
          <input class="input" id="project-name" placeholder="New project name..." style="max-width:200px;padding:6px 10px;" required />
          <button type="submit" class="btn btn-sm">+ Project</button>
        </form>
      </div>
      <div style="display:flex;gap:8px;flex-wrap:wrap;">
        <button class="pill-tab ${state.projectFilter === "all" ? "active" : ""}" onclick="state.projectFilter='all';renderView();">All (${all.length})</button>
        ${projects.map((p) => `
          <div style="display:inline-flex;align-items:center;gap:4px;">
            <button class="pill-tab ${String(state.projectFilter) === String(p.id) ? "active" : ""}" onclick="state.projectFilter='${p.id}';renderView();">
              ${esc(p.name)} (${p.done_tasks}/${p.total_tasks})
            </button>
            <button class="btn btn-sm btn-ghost" style="padding:2px 6px;" onclick="deleteProject(${p.id})" title="Delete project">✕</button>
          </div>
        `).join("")}
      </div>
    </div>

    <div class="glass-card stagger-item" style="--i:1; margin-bottom:18px;">
      <form id="task-form" style="display:grid;grid-template-columns:2fr 1fr 1fr 1fr 1fr auto;gap:10px;align-items:center;">
        <input class="input" id="task-title" placeholder="Add a new task..." required />
        <select class="select" id="task-prio">
          <option value="high">🔴 High</option>
          <option value="medium" selected>🟡 Medium</option>
          <option value="low">🟢 Low</option>
        </select>
        <select class="select" id="task-cat">
          <option value="General">General</option>
          <option value="Work">Work</option>
          <option value="Study">Study</option>
          <option value="Personal">Personal</option>
          <option value="Health">Health</option>
        </select>
        <select class="select" id="task-proj">
          <option value="">No Project</option>
          ${projects.map((p) => `<option value="${p.id}">${esc(p.name)}</option>`).join("")}
        </select>
        <select class="select" id="task-rec">
          <option value="none">One-time</option>
          <option value="daily">Daily</option>
          <option value="weekly">Weekly</option>
          <option value="monthly">Monthly</option>
        </select>
        <button type="submit" class="btn btn-primary">+ Add</button>
      </form>
      <div class="progress-track"><div class="progress-fill" style="width:${pct}%"></div></div>
      <div class="muted" style="font-size:0.82rem;">${doneCount} of ${all.length} tasks completed (${pct}%)</div>
    </div>

    <div class="toolbar">
      <div class="pill-tabs">
        ${["all", "open", "high", "done"].map((f) => `
          <button class="pill-tab ${state.taskFilter === f ? "active" : ""}" onclick="setTaskFilter('${f}')">${f.toUpperCase()}</button>
        `).join("")}
      </div>
      <div class="pill-tabs">
        <button class="pill-tab ${state.taskViewMode === "list" ? "active" : ""}" onclick="setTaskViewMode('list')">List</button>
        <button class="pill-tab ${state.taskViewMode === "board" ? "active" : ""}" onclick="setTaskViewMode('board')">Priority Board</button>
      </div>
    </div>

    ${state.taskViewMode === "list" ? `
      <div>
        ${filtered.map((t, idx) => {
          const proj = projects.find((p) => p.id === t.project_id);
          return `
          <div class="task-row ${t.done ? "done" : ""} stagger-item" style="--i:${idx}">
            <div class="task-check ${t.done ? "checked" : ""}" onclick="toggleTask(${t.id}, ${!t.done})">${t.done ? "✓" : ""}</div>
            <div style="flex:1;">
              <div class="task-title">${esc(t.title)}</div>
              <div class="muted" style="font-size:0.76rem;">#${t.id} · ${esc(t.category)}${proj ? ` · 📁 ${esc(proj.name)}` : ""}${t.recurrence && t.recurrence !== "none" ? ` · 🔁 ${t.recurrence}` : ""}</div>
            </div>
            <span class="badge prio-${t.priority}">${t.priority}</span>
            <button class="btn btn-sm btn-danger" onclick="deleteTask(${t.id})">✕</button>
          </div>`;
        }).join("") || `<div class="glass-card muted">No tasks match this filter.</div>`}
      </div>
    ` : `
      <div class="kanban-grid">
        ${["high", "medium", "low"].map((prio) => {
          const items = filtered.filter((t) => t.priority === prio);
          return `
            <div class="kanban-col">
              <div class="kanban-head">
                <span>${prio.toUpperCase()} PRIORITY</span>
                <span class="badge prio-${prio}">${items.length}</span>
              </div>
              ${items.map((t) => `
                <div class="task-row ${t.done ? "done" : ""}" style="padding:12px;">
                  <div class="task-check ${t.done ? "checked" : ""}" onclick="toggleTask(${t.id}, ${!t.done})">${t.done ? "✓" : ""}</div>
                  <div style="flex:1;min-width:0;">
                    <div class="task-title" style="font-size:0.88rem;">${esc(t.title)}</div>
                    <div class="muted" style="font-size:0.72rem;">${esc(t.category)}</div>
                  </div>
                  <button class="btn btn-sm btn-danger" onclick="deleteTask(${t.id})">✕</button>
                </div>
              `).join("") || `<div class="muted" style="font-size:0.82rem;">Empty</div>`}
            </div>
          `;
        }).join("")}
      </div>
    `}
  `;

  $("#project-form").onsubmit = async (e) => {
    e.preventDefault();
    await api("/api/projects", { method: "POST", body: JSON.stringify({ name: $("#project-name").value.trim() }) });
    toast("Project created!");
    renderView();
  };

  $("#task-form").onsubmit = async (e) => {
    e.preventDefault();
    await api("/api/tasks", {
      method: "POST",
      body: JSON.stringify({
        title: $("#task-title").value.trim(),
        priority: $("#task-prio").value,
        category: $("#task-cat").value,
        project_id: $("#task-proj").value || null,
        recurrence: $("#task-rec").value,
      }),
    });
    toast("Task added!");
    renderView();
  };
}

async function deleteProject(id) {
  await api(`/api/projects/${id}`, { method: "DELETE" });
  if (String(state.projectFilter) === String(id)) state.projectFilter = "all";
  renderView();
}

function setTaskFilter(f) { state.taskFilter = f; renderView(); }
function setTaskViewMode(m) { state.taskViewMode = m; renderView(); }

async function toggleTask(id, done) {
  await api(`/api/tasks/${id}`, { method: "PATCH", body: JSON.stringify({ done }) });
  if (done) burstConfetti();
  renderView();
}

async function deleteTask(id) {
  await api(`/api/tasks/${id}`, { method: "DELETE" });
  renderView();
}

/* ---------- 4. Reminders ---------- */
function renderReminders(el) {
  const soon = new Date(Date.now() + 60 * 60 * 1000);
  const defaultLocal = new Date(soon.getTime() - soon.getTimezoneOffset() * 60000).toISOString().slice(0, 16);

  el.innerHTML = `
    <div class="glass-card stagger-item" style="--i:0; margin-bottom:18px;">
      <form id="rem-form" style="display:grid;grid-template-columns:2fr 1.2fr 1fr auto;gap:10px;align-items:center;">
        <input class="input" id="rem-title" placeholder="Remind me to..." required />
        <input class="input" id="rem-due" type="datetime-local" value="${defaultLocal}" required />
        <select class="select" id="rem-rec">
          <option value="none">One-time</option>
          <option value="daily">Daily</option>
          <option value="weekly">Weekly</option>
          <option value="monthly">Monthly</option>
        </select>
        <button type="submit" class="btn btn-primary">⏰ Set Reminder</button>
      </form>
      <div style="display:flex;gap:8px;margin-top:12px;flex-wrap:wrap;">
        <span class="muted" style="font-size:0.8rem;align-self:center;">Quick presets:</span>
        <button class="btn btn-sm" onclick="quickReminder(15)">In 15 mins</button>
        <button class="btn btn-sm" onclick="quickReminder(60)">In 1 hour</button>
        <button class="btn btn-sm" onclick="quickReminder(180)">In 3 hours</button>
      </div>
    </div>

    ${state.data.reminders.map((r, i) => `
      <div class="task-row stagger-item" style="--i:${i}">
        <span style="font-size:1.3rem;">⏰</span>
        <div style="flex:1;">
          <div class="task-title">${esc(r.title)}</div>
          <div class="muted" style="font-size:0.78rem;">${new Date(r.due).toLocaleString()}${r.recurrence && r.recurrence !== "none" ? ` · 🔁 ${r.recurrence}` : ""}</div>
        </div>
        <button class="btn btn-sm" onclick="snoozeReminder(${r.id}, 15)">+15m</button>
        <button class="btn btn-sm btn-primary" onclick="dismissReminder(${r.id})">Done</button>
        <button class="btn btn-sm btn-danger" onclick="deleteReminder(${r.id})">✕</button>
      </div>
    `).join("") || `<div class="glass-card muted">No upcoming reminders.</div>`}
  `;

  $("#rem-form").onsubmit = async (e) => {
    e.preventDefault();
    try {
      await api("/api/reminders", {
        method: "POST",
        body: JSON.stringify({
          title: $("#rem-title").value.trim(),
          due: $("#rem-due").value,
          recurrence: $("#rem-rec").value,
        }),
      });
      toast("Reminder scheduled!");
      renderView();
    } catch (err) {
      toast(err.message);
    }
  };
}

async function quickReminder(mins) {
  const title = $("#rem-title").value.trim() || "Quick Reminder";
  const due = new Date(Date.now() + mins * 60000);
  const localIso = new Date(due.getTime() - due.getTimezoneOffset() * 60000).toISOString().slice(0, 19);
  await api("/api/reminders", { method: "POST", body: JSON.stringify({ title, due: localIso }) });
  toast(`Reminder set for ${mins}m from now`);
  renderView();
}

async function dismissReminder(id) {
  await api(`/api/reminders/${id}/dismiss`, { method: "POST" });
  renderView();
}

async function snoozeReminder(id, minutes) {
  await api(`/api/reminders/${id}/snooze`, { method: "POST", body: JSON.stringify({ minutes }) });
  toast(`Snoozed for ${minutes} minutes`);
  renderView();
}

async function deleteReminder(id) {
  await api(`/api/reminders/${id}`, { method: "DELETE" });
  renderView();
}

/* ---------- 5. Focus Studio ---------- */
function renderFocus(el) {
  const f = state.focus;
  const r = 112;
  const circ = 2 * Math.PI * r;
  const pct = f.durationSec ? f.remainingSec / f.durationSec : 0;
  const offset = circ * (1 - pct);
  const mm = String(Math.floor(f.remainingSec / 60)).padStart(2, "0");
  const ss = String(f.remainingSec % 60).padStart(2, "0");
  const openTasks = state.data.tasks.filter((t) => !t.done);

  el.innerHTML = `
    <div class="focus-grid">
      <div class="glass-card stagger-item" style="--i:0; text-align:center;">
        <div class="pill-tabs" style="margin-bottom:10px;">
          <button class="pill-tab ${f.mode === "focus" ? "active" : ""}" onclick="setFocusMode('focus', 25)">Focus 25m</button>
          <button class="pill-tab ${f.mode === "deep" ? "active" : ""}" onclick="setFocusMode('deep', 50)">Deep 50m</button>
          <button class="pill-tab ${f.mode === "short" ? "active" : ""}" onclick="setFocusMode('short', 5)">Break 5m</button>
        </div>

        <div class="focus-ring-wrap">
          <svg class="focus-svg" viewBox="0 0 260 260">
            <defs>
              <linearGradient id="focusGrad" x1="0%" y1="0%" x2="100%" y2="100%">
                <stop offset="0%" stop-color="#6366f1" />
                <stop offset="50%" stop-color="#8b5cf6" />
                <stop offset="100%" stop-color="#06b6d4" />
              </linearGradient>
            </defs>
            <circle class="focus-bg-ring" cx="130" cy="130" r="${r}" />
            <circle class="focus-progress-ring" cx="130" cy="130" r="${r}"
              stroke-dasharray="${circ}" stroke-dashoffset="${offset}" />
          </svg>
          <div class="focus-time-center">
            <div class="focus-digits" id="focus-digits">${mm}:${ss}</div>
            <div class="muted" style="font-size:0.8rem;">${esc(f.taskTitle)}</div>
          </div>
        </div>

        <div style="max-width:340px;margin:0 auto 16px;">
          <select class="select" onchange="state.focus.taskTitle = this.value; renderView();">
            <option value="Deep Focus">General Deep Focus</option>
            ${openTasks.map((t) => `<option value="${esc(t.title)}" ${f.taskTitle === t.title ? "selected" : ""}>Task: ${esc(t.title)}</option>`).join("")}
          </select>
        </div>

        <div style="display:flex;justify-content:center;gap:10px;">
          <button class="btn btn-primary" onclick="toggleFocusTimer()">${f.running ? "⏸ Pause" : "▶ Start Focus"}</button>
          <button class="btn" onclick="resetFocusTimer()">↺ Reset</button>
          <button class="btn" onclick="completeFocusNow()">✓ Log Session</button>
        </div>
      </div>

      <div class="glass-card stagger-item" style="--i:1;">
        <h3 style="margin-top:0;font-family:var(--font-display);">Recent Focus Sessions</h3>
        <div class="muted" style="margin-bottom:14px;">Today: <strong>${state.data.focus.today_minutes} min</strong> · All-time: <strong>${state.data.focus.total_minutes} min</strong></div>
        ${state.data.focus.sessions.map((s) => `
          <div class="task-row" style="padding:10px 14px;">
            <span>◎</span>
            <div style="flex:1;">
              <div class="task-title" style="font-size:0.88rem;">${esc(s.task_title)}</div>
              <div class="muted" style="font-size:0.74rem;">${new Date(s.completed_at).toLocaleString()}</div>
            </div>
            <span class="badge">${s.duration_minutes}m</span>
          </div>
        `).join("") || `<p class="muted">Complete a session to build your deep-work log.</p>`}
      </div>
    </div>
  `;
}

function setFocusMode(mode, mins) {
  clearInterval(state.focus.intervalId);
  state.focus.running = false;
  state.focus.mode = mode;
  state.focus.durationSec = mins * 60;
  state.focus.remainingSec = mins * 60;
  $("#nav-focus-live").classList.add("hidden");
  renderView();
}

function startFocusFromAction(mins, taskTitle, mode = "focus") {
  setFocusMode(mode, mins);
  state.focus.taskTitle = taskTitle || "Deep Focus";
  toggleFocusTimer();
}

function toggleFocusTimer() {
  const f = state.focus;
  if (f.running) {
    clearInterval(f.intervalId);
    f.running = false;
    $("#nav-focus-live").classList.add("hidden");
    renderView();
    return;
  }
  f.running = true;
  $("#nav-focus-live").classList.remove("hidden");
  f.intervalId = setInterval(async () => {
    f.remainingSec -= 1;
    if (f.remainingSec <= 0) {
      clearInterval(f.intervalId);
      f.running = false;
      $("#nav-focus-live").classList.add("hidden");
      await completeFocusNow();
      return;
    }
    if (state.view === "focus") {
      const digits = $("#focus-digits");
      if (digits) {
        const mm = String(Math.floor(f.remainingSec / 60)).padStart(2, "0");
        const ss = String(f.remainingSec % 60).padStart(2, "0");
        digits.textContent = `${mm}:${ss}`;
        const ring = document.querySelector(".focus-progress-ring");
        if (ring) {
          const circ = 2 * Math.PI * 112;
          ring.style.strokeDashoffset = circ * (1 - f.remainingSec / f.durationSec);
        }
      }
    }
  }, 1000);
  renderView();
}

function resetFocusTimer() {
  clearInterval(state.focus.intervalId);
  state.focus.running = false;
  state.focus.remainingSec = state.focus.durationSec;
  $("#nav-focus-live").classList.add("hidden");
  renderView();
}

async function completeFocusNow() {
  const mins = Math.max(1, Math.round(state.focus.durationSec / 60));
  await api("/api/focus", {
    method: "POST",
    body: JSON.stringify({
      task_title: state.focus.taskTitle,
      duration_minutes: mins,
      mode: state.focus.mode,
    }),
  });
  playChime();
  burstConfetti();
  sendDesktopNotification("Focus Session Complete", `Logged ${mins} minutes on ${state.focus.taskTitle}`);
  toast(`Logged ${mins}-minute focus session!`);
  resetFocusTimer();
}

/* ---------- 6. Habits ---------- */
function renderHabits(el) {
  el.innerHTML = `
    <div class="glass-card stagger-item" style="--i:0; margin-bottom:18px;">
      <form id="habit-form" style="display:grid;grid-template-columns:80px 1fr auto;gap:10px;">
        <input class="input" id="habit-icon" value="🔥" maxlength="4" style="text-align:center;" />
        <input class="input" id="habit-name" placeholder="New daily habit (e.g. Read 20 mins, Hydrate, Meditate)..." required />
        <button type="submit" class="btn btn-primary">+ Create Habit</button>
      </form>
    </div>

    <div class="bento-3">
      ${state.data.habits.map((h, i) => `
        <div class="glass-card stagger-item" style="--i:${i}">
          <div style="display:flex;justify-content:space-between;align-items:start;">
            <div style="display:flex;gap:10px;align-items:center;">
              <span style="font-size:1.6rem;">${esc(h.icon)}</span>
              <div>
                <div style="font-weight:700;">${esc(h.name)}</div>
                <div class="muted" style="font-size:0.78rem;">Streak: <strong>${h.streak}d</strong> · Best: ${h.best_streak}d</div>
              </div>
            </div>
            <button class="btn btn-sm btn-danger" onclick="deleteHabit(${h.id})">✕</button>
          </div>
          <div class="habit-dots" title="Last 7 days">
            ${h.week.map((done) => `<div class="habit-dot ${done ? "filled" : ""}">${done ? "✓" : "·"}</div>`).join("")}
          </div>
          <button class="btn ${h.done_today ? "btn-primary" : ""}" style="width:100%;margin-top:14px;" onclick="toggleHabit(${h.id})">
            ${h.done_today ? "✅ Completed Today" : "Mark Done Today"}
          </button>
        </div>
      `).join("") || `<div class="glass-card muted">No habits yet. Start building your first streak!</div>`}
    </div>
  `;

  $("#habit-form").onsubmit = async (e) => {
    e.preventDefault();
    await api("/api/habits", {
      method: "POST",
      body: JSON.stringify({
        icon: $("#habit-icon").value.trim() || "✨",
        name: $("#habit-name").value.trim(),
      }),
    });
    toast("Habit created!");
    renderView();
  };
}

async function toggleHabit(id) {
  await api(`/api/habits/${id}/toggle`, { method: "POST", body: "{}" });
  const h = state.data.habits.find((x) => x.id === id);
  if (h && h.done_today) burstConfetti();
  renderView();
}

async function deleteHabit(id) {
  await api(`/api/habits/${id}`, { method: "DELETE" });
  renderView();
}

/* ---------- 7. Notes & Memory ---------- */
function renderNotes(el) {
  const notes = state.data.notes.filter((n) => {
    const matchText = n.value.toLowerCase().includes(state.noteSearch.toLowerCase());
    const matchTag = state.noteTagFilter === "All" || n.tag === state.noteTagFilter;
    return matchText && matchTag;
  });

  el.innerHTML = `
    <div class="glass-card stagger-item" style="--i:0; margin-bottom:18px;">
      <form id="note-form">
        <textarea class="textarea" id="note-val" rows="3" placeholder="Save a thought, study note, or memory..." required></textarea>
        <div style="display:flex;justify-content:space-between;align-items:center;margin-top:10px;gap:10px;">
          <select class="select" id="note-tag" style="max-width:180px;">
            <option value="General">General</option>
            <option value="Idea">Idea</option>
            <option value="Study">Study</option>
            <option value="Meeting">Meeting</option>
            <option value="Personal">Personal</option>
          </select>
          <button type="submit" class="btn btn-primary">💾 Save Note</button>
        </div>
      </form>
    </div>

    <div class="toolbar">
      <input class="input" id="note-search" style="max-width:300px;" placeholder="🔍 Search notes..." value="${esc(state.noteSearch)}" />
      <div class="pill-tabs">
        ${["All", "General", "Idea", "Study", "Meeting", "Personal"].map((tag) => `
          <button class="pill-tab ${state.noteTagFilter === tag ? "active" : ""}" onclick="state.noteTagFilter='${tag}';renderView();">${tag}</button>
        `).join("")}
      </div>
    </div>

    <div class="bento-3">
      ${notes.map((n, i) => `
        <div class="glass-card stagger-item" style="--i:${i}; display:flex;flex-direction:column;justify-content:space-between;gap:12px;">
          <div>
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;">
              <span class="badge">${esc(n.tag)}</span>
              <div style="display:flex;gap:6px;">
                <button class="btn btn-sm" onclick="togglePinNote('${esc(n.key)}', ${!n.pinned})" title="Pin">${n.pinned ? "📌" : "📍"}</button>
                <button class="btn btn-sm btn-danger" onclick="deleteNote('${esc(n.key)}')">✕</button>
              </div>
            </div>
            <div style="white-space:pre-wrap;line-height:1.5;">${esc(n.value)}</div>
          </div>
          <div class="muted" style="font-size:0.72rem;">${n.updated_at ? new Date(n.updated_at).toLocaleString() : "Saved memory"}</div>
        </div>
      `).join("") || `<div class="glass-card muted">No notes found.</div>`}
    </div>
  `;

  $("#note-form").onsubmit = async (e) => {
    e.preventDefault();
    await api("/api/notes", {
      method: "POST",
      body: JSON.stringify({ value: $("#note-val").value.trim(), tag: $("#note-tag").value }),
    });
    toast("Note saved!");
    renderView();
  };

  $("#note-search").oninput = (e) => {
    state.noteSearch = e.target.value;
    renderView();
    const inp = $("#note-search");
    inp.focus();
    inp.setSelectionRange(inp.value.length, inp.value.length);
  };
}

async function togglePinNote(key, pinned) {
  await api(`/api/notes/${encodeURIComponent(key)}`, { method: "PATCH", body: JSON.stringify({ pinned }) });
  renderView();
}

async function deleteNote(key) {
  await api(`/api/notes/${encodeURIComponent(key)}`, { method: "DELETE" });
  renderView();
}

/* ---------- 8. Analytics ---------- */
function renderAnalytics(el) {
  const { analytics, tasks, habits, focus } = state.data;
  const maxAgent = Math.max(1, ...analytics.agent_counts.map((a) => a.count));

  el.innerHTML = `
    <div class="bento-2">
      <div class="glass-card stagger-item" style="--i:0">
        <h3 style="margin-top:0;font-family:var(--font-display);">Agent Routing Distribution</h3>
        ${analytics.agent_counts.length ? analytics.agent_counts.map((a) => `
          <div class="bar-row">
            <span class="bar-label">${esc(a.agent)}</span>
            <div class="bar-track"><div class="bar-fill" style="width:${(a.count / maxAgent) * 100}%"></div></div>
            <span class="bar-val">${a.count}</span>
          </div>
        `).join("") : `<p class="muted">Chat with Nova to generate agent telemetry.</p>`}
      </div>

      <div class="glass-card stagger-item" style="--i:1">
        <h3 style="margin-top:0;font-family:var(--font-display);">Workspace Summary</h3>
        <div class="bento-2" style="margin-bottom:0;">
          <div class="glass-card" style="padding:14px;">
            <div class="kpi-label">Productivity</div>
            <div class="kpi-value">${analytics.productivity_score}%</div>
          </div>
          <div class="glass-card" style="padding:14px;">
            <div class="kpi-label">Total Focus</div>
            <div class="kpi-value">${focus.total_minutes}m</div>
          </div>
          <div class="glass-card" style="padding:14px;">
            <div class="kpi-label">Tasks Done</div>
            <div class="kpi-value">${tasks.filter((t) => t.done).length}</div>
          </div>
          <div class="glass-card" style="padding:14px;">
            <div class="kpi-label">Active Habits</div>
            <div class="kpi-value">${habits.length}</div>
          </div>
        </div>
      </div>
    </div>

    <div class="glass-card stagger-item" style="--i:2">
      <h3 style="margin-top:0;font-family:var(--font-display);">Recent Agent Telemetry</h3>
      ${analytics.recent_logs.map((l) => `
        <div class="task-row" style="padding:10px 14px;">
          <span class="badge">${esc(l.agent)}</span>
          <div style="flex:1;" class="muted">${esc(l.prompt)}</div>
          <span class="muted" style="font-size:0.74rem;">${new Date(l.created_at).toLocaleTimeString()}</span>
        </div>
      `).join("") || `<p class="muted">No agent activity logged yet.</p>`}
    </div>
  `;
}

/* ---------- Command Palette (⌘K) ---------- */
function openCmdPalette() {
  $("#cmd-modal").classList.remove("hidden");
  const inp = $("#cmd-input");
  inp.value = "";
  inp.focus();
  renderCmdResults("");
}

function closeCmdPalette() {
  $("#cmd-modal").classList.add("hidden");
}

function renderCmdResults(q) {
  const items = [
    { label: "Go to Overview", hint: "Page", action: () => navigate("overview") },
    { label: "Open Axiom Chat", hint: "AI & Agents", action: () => navigate("chat") },
    { label: "Open Daily Agenda", hint: "Schedule", action: () => navigate("agenda") },
    { label: "Open Tasks & Projects", hint: "Page", action: () => navigate("tasks") },
    { label: "Open Reminders", hint: "Page", action: () => navigate("reminders") },
    { label: "Open Focus Studio (Pomodoro)", hint: "Timer", action: () => navigate("focus") },
    { label: "Open Habit Streaks", hint: "Page", action: () => navigate("habits") },
    { label: "Open Goals & OKRs", hint: "Page", action: () => navigate("goals") },
    { label: "Open Notes & Memory", hint: "Page", action: () => navigate("notes") },
    { label: "Open Doc & Vault", hint: "Analyzer", action: () => navigate("vault") },
    { label: "Open Expenses", hint: "Finance", action: () => navigate("expenses") },
    { label: "Open Automations", hint: "Rules", action: () => navigate("automations") },
    { label: "Open Analytics", hint: "Page", action: () => navigate("analytics") },
    { label: "Generate AI Daily Briefing", hint: "AI", action: () => { navigate("overview"); generateBriefing(); } },
    { label: "Toggle Dark / Light Theme", hint: "Theme", action: toggleTheme },
  ].filter((x) => x.label.toLowerCase().includes(q.toLowerCase()));

  if (q.trim()) {
    items.unshift({
      label: `Ask Axiom: "${q.trim()}"`,
      hint: "Send to Chat",
      action: () => { navigate("chat"); sendChatMessage(q.trim()); },
    });
  }

  $("#cmd-results").innerHTML = items.map((item, idx) => `
    <div class="cmd-item ${idx === 0 ? "selected" : ""}" data-idx="${idx}">
      <span>${esc(item.label)}</span>
      <span class="badge">${esc(item.hint)}</span>
    </div>
  `).join("");

  document.querySelectorAll(".cmd-item").forEach((el, idx) => {
    el.onclick = () => { closeCmdPalette(); items[idx].action(); };
  });
}

/* ---------- Theme & Profile ---------- */
function toggleTheme() {
  const html = document.documentElement;
  const next = html.dataset.theme === "dark" ? "light" : "dark";
  html.dataset.theme = next;
  localStorage.setItem("axiom_theme", next);
  $("#theme-toggle").textContent = next === "dark" ? "🌙" : "☀️";
}

function closeProfileModal() {
  $("#profile-modal").classList.add("hidden");
}

/* ---------- Init ---------- */
async function init() {
  const savedTheme = localStorage.getItem("axiom_theme") || "dark";
  document.documentElement.dataset.theme = savedTheme;
  $("#theme-toggle").textContent = savedTheme === "dark" ? "🌙" : "☀️";

  renderAgentConstellation();

  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.onclick = () => navigate(btn.dataset.view);
  });

  $("#mobile-menu-btn").onclick = () => $("#sidebar").classList.add("open");
  $("#mobile-close").onclick = () => $("#sidebar").classList.remove("open");
  $("#theme-toggle").onclick = toggleTheme;
  $("#cmd-trigger").onclick = openCmdPalette;
  $("#cmd-modal").onclick = (e) => { if (e.target.id === "cmd-modal") closeCmdPalette(); };
  $("#cmd-input").oninput = (e) => renderCmdResults(e.target.value);

  $("#profile-btn").onclick = () => {
    $("#profile-input").value = state.data?.profile?.name || "";
    $("#profile-modal").classList.remove("hidden");
  };
  $("#profile-form").onsubmit = async (e) => {
    e.preventDefault();
    await api("/api/profile", { method: "POST", body: JSON.stringify({ name: $("#profile-input").value }) });
    closeProfileModal();
    toast("Profile updated!");
    renderView();
  };

  document.addEventListener("keydown", (e) => {
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
      e.preventDefault();
      openCmdPalette();
    } else if (e.key === "Escape") {
      closeCmdPalette();
      closeProfileModal();
    }
  });

  const updateClock = () => {
    $("#live-clock").textContent = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  };
  updateClock();
  setInterval(updateClock, 1000);

  state.data = await api("/api/bootstrap");
  syncChrome();
  renderView();

  // Poll reminders every 15s
  setInterval(async () => {
    try {
      state.data = await api("/api/bootstrap");
      syncChrome();
    } catch {}
  }, 15000);
}

init();

/* ---------- Desktop Notifications & AI Briefing ---------- */
function requestDesktopNotifs() {
  if (!("Notification" in window)) {
    toast("Browser notifications not supported.");
    return;
  }
  Notification.requestPermission().then((perm) => {
    toast(perm === "granted" ? "Desktop alerts enabled!" : "Notification permission: " + perm);
  });
}

function sendDesktopNotification(title, body) {
  if ("Notification" in window && Notification.permission === "granted") {
    new Notification(title, { body, icon: "/static/axiom-logo.jpg" });
  }
}

async function generateBriefing() {
  toast("Generating Axiom Daily Briefing...");
  try {
    const res = await api("/api/briefing", { method: "POST", body: "{}" });
    state.briefingText = res.briefing;
    renderView();
  } catch (err) {
    toast(err.message);
  }
}

/* ---------- Daily Agenda & Time-Blocking ---------- */
function renderAgenda(el) {
  const todayStr = new Date().toISOString().slice(0, 10);
  const blocks = state.data.time_blocks || [];
  const todayReminders = (state.data.reminders || []).filter((r) => r.due.startsWith(todayStr));

  el.innerHTML = `
    <div class="glass-card stagger-item" style="--i:0; margin-bottom:18px;">
      <form id="agenda-form" style="display:grid;grid-template-columns:2fr 1fr 1fr 1fr 1fr auto;gap:10px;align-items:center;">
        <input class="input" id="ag-title" placeholder="Time block title (e.g. AI Assignment Deep Work)" required />
        <input class="input" id="ag-date" type="date" value="${todayStr}" required />
        <input class="input" id="ag-start" type="time" value="14:00" required />
        <input class="input" id="ag-end" type="time" value="15:30" required />
        <select class="select" id="ag-cat">
          <option value="Deep Work">Deep Work</option>
          <option value="Study">Study</option>
          <option value="Meeting">Meeting</option>
          <option value="Break">Break</option>
        </select>
        <button type="submit" class="btn btn-primary">+ Schedule</button>
      </form>
    </div>

    <div class="bento-2">
      <div class="glass-card stagger-item" style="--i:1">
        <h3 style="margin-top:0;font-family:var(--font-display);">📅 Time Blocks</h3>
        ${blocks.map((b) => `
          <div class="task-row" style="padding:12px 14px;">
            <span class="badge">${esc(b.start_time)} – ${esc(b.end_time)}</span>
            <div style="flex:1;">
              <div class="task-title">${esc(b.title)}</div>
              <div class="muted" style="font-size:0.75rem;">${esc(b.block_date)} · ${esc(b.category)}</div>
            </div>
            <button class="btn btn-sm btn-danger" onclick="deleteAgenda(${b.id})">✕</button>
          </div>
        `).join("") || `<p class="muted">No time blocks scheduled yet.</p>`}
      </div>

      <div class="glass-card stagger-item" style="--i:2">
        <h3 style="margin-top:0;font-family:var(--font-display);">⏰ Today's Reminders</h3>
        ${todayReminders.map((r) => `
          <div class="task-row" style="padding:12px 14px;">
            <span>⏰</span>
            <div style="flex:1;">
              <div class="task-title">${esc(r.title)}</div>
              <div class="muted" style="font-size:0.75rem;">${new Date(r.due).toLocaleTimeString([], {hour:'2-digit', minute:'2-digit'})}</div>
            </div>
            <button class="btn btn-sm" onclick="dismissReminder(${r.id})">Done</button>
          </div>
        `).join("") || `<p class="muted">No reminders due today.</p>`}
      </div>
    </div>
  `;

  $("#agenda-form").onsubmit = async (e) => {
    e.preventDefault();
    await api("/api/agenda", {
      method: "POST",
      body: JSON.stringify({
        title: $("#ag-title").value.trim(),
        block_date: $("#ag-date").value,
        start_time: $("#ag-start").value,
        end_time: $("#ag-end").value,
        category: $("#ag-cat").value,
      }),
    });
    toast("Time block scheduled!");
    renderView();
  };
}

async function deleteAgenda(id) {
  await api(`/api/agenda/${id}`, { method: "DELETE" });
  renderView();
}

/* ---------- Goals & OKRs ---------- */
function renderGoals(el) {
  const goals = state.data.goals || [];
  el.innerHTML = `
    <div class="glass-card stagger-item" style="--i:0; margin-bottom:18px;">
      <form id="goal-form" style="display:grid;grid-template-columns:2fr 1fr 1fr auto;gap:10px;align-items:center;">
        <input class="input" id="goal-title" placeholder="New Goal (e.g. Complete AI Course Modules)" required />
        <input class="input" id="goal-target" type="number" value="100" min="1" placeholder="Target" required />
        <input class="input" id="goal-unit" value="%" placeholder="Unit (%, hrs, pages)" />
        <button type="submit" class="btn btn-primary">+ Add Goal</button>
      </form>
    </div>

    <div class="bento-2">
      ${goals.map((g, i) => {
        const pct = Math.min(100, Math.round((g.current_value / g.target_value) * 100));
        return `
        <div class="glass-card stagger-item" style="--i:${i}">
          <div style="display:flex;justify-content:space-between;align-items:center;">
            <strong>🎯 ${esc(g.title)}</strong>
            <button class="btn btn-sm btn-danger" onclick="deleteGoal(${g.id})">✕</button>
          </div>
          <div class="progress-track"><div class="progress-fill" style="width:${pct}%"></div></div>
          <div style="display:flex;justify-content:space-between;align-items:center;">
            <span class="muted">${g.current_value} / ${g.target_value} ${esc(g.unit)} (${pct}%)</span>
            <div style="display:flex;gap:6px;">
              <button class="btn btn-sm" onclick="stepGoal(${g.id}, ${g.current_value + Math.max(1, Math.round(g.target_value * 0.1))})">+10%</button>
              <button class="btn btn-sm btn-primary" onclick="stepGoal(${g.id}, ${g.target_value})">Complete</button>
            </div>
          </div>
        </div>`;
      }).join("") || `<div class="glass-card muted">No goals yet. Set a target to track your milestones!</div>`}
    </div>
  `;

  $("#goal-form").onsubmit = async (e) => {
    e.preventDefault();
    await api("/api/goals", {
      method: "POST",
      body: JSON.stringify({
        title: $("#goal-title").value.trim(),
        target_value: Number($("#goal-target").value),
        unit: $("#goal-unit").value.trim() || "%",
      }),
    });
    toast("Goal created!");
    renderView();
  };
}

async function stepGoal(id, current_value) {
  await api(`/api/goals/${id}`, { method: "PATCH", body: JSON.stringify({ current_value }) });
  burstConfetti();
  renderView();
}

async function deleteGoal(id) {
  await api(`/api/goals/${id}`, { method: "DELETE" });
  renderView();
}

/* ---------- Doc Analyzer & Vault ---------- */
function renderVault(el) {
  const vault = state.data.vault || [];
  el.innerHTML = `
    <div class="bento-2">
      <div class="glass-card stagger-item" style="--i:0">
        <h3 style="margin-top:0;font-family:var(--font-display);">📄 Document & Study Analyzer</h3>
        <form id="doc-form">
          <input class="input" id="doc-title" placeholder="Document / Topic Title" style="margin-bottom:10px;" required />
          <input type="file" id="doc-file" accept=".txt,.md,.csv,.json" class="input" style="margin-bottom:10px;" />
          <textarea class="textarea" id="doc-text" rows="4" placeholder="Paste lecture notes, article text, or upload a .txt/.md file..." required></textarea>
          <div style="display:flex;justify-content:space-between;align-items:center;margin-top:10px;">
            <label style="font-size:0.84rem;display:flex;align-items:center;gap:6px;">
              <input type="checkbox" id="doc-tasks" checked /> Auto-create Study Tasks
            </label>
            <button type="submit" class="btn btn-primary">✨ Analyze & Create Flashcards</button>
          </div>
        </form>
      </div>

      <div class="glass-card stagger-item" style="--i:1">
        <h3 style="margin-top:0;font-family:var(--font-display);">🗂️ Save Link or Code Snippet</h3>
        <form id="vault-form">
          <input class="input" id="v-title" placeholder="Resource title" style="margin-bottom:10px;" required />
          <input class="input" id="v-url" placeholder="https://... (optional)" style="margin-bottom:10px;" />
          <textarea class="textarea" id="v-content" rows="3" placeholder="Snippet, prompt template, or notes..."></textarea>
          <div style="display:flex;justify-content:space-between;align-items:center;margin-top:10px;gap:10px;">
            <input class="input" id="v-tag" placeholder="Tag (e.g. AI, Docs)" value="General" style="max-width:180px;" />
            <button type="submit" class="btn btn-primary">+ Save to Vault</button>
          </div>
        </form>
      </div>
    </div>

    <div class="bento-3">
      ${vault.map((v, i) => {
        let extraHtml = `<div style="white-space:pre-wrap;font-size:0.86rem;" class="muted">${esc(v.content || "")}</div>`;
        if (v.kind === "flashcard") {
          try {
            const parsed = JSON.parse(v.content);
            extraHtml = `
              <div style="font-size:0.85rem;margin-bottom:8px;">${renderMarkdown(parsed.summary || "")}</div>
              ${(parsed.flashcards || []).map((fc) => `
                <details style="margin-top:6px;padding:6px 10px;border-radius:10px;background:var(--bg-input);">
                  <summary style="cursor:pointer;font-weight:600;font-size:0.82rem;">❓ ${esc(fc.q)}</summary>
                  <div style="margin-top:4px;font-size:0.82rem;" class="muted">${esc(fc.a)}</div>
                </details>
              `).join("")}
            `;
          } catch {}
        }
        return `
          <div class="glass-card stagger-item" style="--i:${i}">
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
              <span class="badge">${esc(v.kind)} · ${esc(v.tag)}</span>
              <button class="btn btn-sm btn-danger" onclick="deleteVault(${v.id})">✕</button>
            </div>
            <div style="font-weight:700;margin-bottom:6px;">${esc(v.title)}</div>
            ${v.url ? `<a href="${esc(v.url)}" target="_blank" style="color:var(--text-primary);font-size:0.82rem;word-break:break-all;">${esc(v.url)} ↗</a>` : ""}
            ${extraHtml}
          </div>
        `;
      }).join("") || `<div class="glass-card muted">Your Doc & Resource Vault is empty.</div>`}
    </div>
  `;

  $("#doc-file").onchange = async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    if (!$("#doc-title").value) $("#doc-title").value = file.name;
    $("#doc-text").value = await file.text();
  };

  $("#doc-form").onsubmit = async (e) => {
    e.preventDefault();
    toast("Analyzing document...");
    await api("/api/analyze-doc", {
      method: "POST",
      body: JSON.stringify({
        title: $("#doc-title").value.trim(),
        text: $("#doc-text").value.trim(),
        create_tasks: $("#doc-tasks").checked,
      }),
    });
    burstConfetti();
    toast("Document analyzed & flashcards saved!");
    renderView();
  };

  $("#vault-form").onsubmit = async (e) => {
    e.preventDefault();
    await api("/api/vault", {
      method: "POST",
      body: JSON.stringify({
        title: $("#v-title").value.trim(),
        url: $("#v-url").value.trim(),
        content: $("#v-content").value.trim(),
        tag: $("#v-tag").value.trim() || "General",
      }),
    });
    toast("Saved to Vault!");
    renderView();
  };
}

async function deleteVault(id) {
  await api(`/api/vault/${id}`, { method: "DELETE" });
  renderView();
}

/* ---------- Expenses ---------- */
function renderExpenses(el) {
  const exp = state.data.expenses || { items: [], month_total: 0, by_category: [] };
  const maxCat = Math.max(1, ...(exp.by_category || []).map((c) => c.total));

  el.innerHTML = `
    <div class="glass-card stagger-item" style="--i:0; margin-bottom:18px;">
      <form id="exp-form" style="display:grid;grid-template-columns:2fr 1fr 1fr auto;gap:10px;align-items:center;">
        <input class="input" id="exp-title" placeholder="Expense description (e.g. Coffee, Books)" required />
        <input class="input" id="exp-amt" type="number" step="0.01" min="0.01" placeholder="Amount" required />
        <select class="select" id="exp-cat">
          <option value="Food">Food</option>
          <option value="Study">Study</option>
          <option value="Travel">Travel</option>
          <option value="Bills">Bills</option>
          <option value="General">General</option>
        </select>
        <button type="submit" class="btn btn-primary">+ Log Expense</button>
      </form>
    </div>

    <div class="bento-2">
      <div class="glass-card stagger-item" style="--i:1">
        <div class="kpi-label">This Month's Spending</div>
        <div class="kpi-value" style="margin:8px 0 18px;">${exp.month_total.toFixed(2)}</div>
        ${(exp.by_category || []).map((c) => `
          <div class="bar-row">
            <span class="bar-label">${esc(c.category)}</span>
            <div class="bar-track"><div class="bar-fill" style="width:${(c.total / maxCat) * 100}%"></div></div>
            <span class="bar-val">${Number(c.total).toFixed(0)}</span>
          </div>
        `).join("") || `<p class="muted">No category data yet.</p>`}
      </div>

      <div class="glass-card stagger-item" style="--i:2">
        <h3 style="margin-top:0;font-family:var(--font-display);">Recent Transactions</h3>
        ${(exp.items || []).map((x) => `
          <div class="task-row" style="padding:10px 14px;">
            <span>💳</span>
            <div style="flex:1;">
              <div class="task-title">${esc(x.title)}</div>
              <div class="muted" style="font-size:0.74rem;">${esc(x.category)} · ${new Date(x.spent_at).toLocaleDateString()}</div>
            </div>
            <strong>${Number(x.amount).toFixed(2)}</strong>
            <button class="btn btn-sm btn-danger" onclick="deleteExpense(${x.id})">✕</button>
          </div>
        `).join("") || `<p class="muted">No expenses logged yet.</p>`}
      </div>
    </div>
  `;

  $("#exp-form").onsubmit = async (e) => {
    e.preventDefault();
    await api("/api/expenses", {
      method: "POST",
      body: JSON.stringify({
        title: $("#exp-title").value.trim(),
        amount: Number($("#exp-amt").value),
        category: $("#exp-cat").value,
      }),
    });
    toast("Expense logged!");
    renderView();
  };
}

async function deleteExpense(id) {
  await api(`/api/expenses/${id}`, { method: "DELETE" });
  renderView();
}

/* ---------- Automations ---------- */
function renderAutomations(el) {
  const rules = state.data.automations || [];
  el.innerHTML = `
    <div class="glass-card stagger-item" style="--i:0; margin-bottom:18px;">
      <h3 style="margin-top:0;font-family:var(--font-display);">⚡ Create Smart Workflow Rule</h3>
      <form id="auto-form" style="display:grid;grid-template-columns:1.5fr 1fr 1fr 1.2fr auto;gap:10px;align-items:center;">
        <input class="input" id="auto-name" placeholder="Rule name (e.g. Focus -> Study Habit)" required />
        <select class="select" id="auto-trig">
          <option value="focus_completed">When Focus Completes</option>
          <option value="task_completed">When Task Completes</option>
        </select>
        <select class="select" id="auto-act">
          <option value="checkin_habit">Check-in Habit</option>
          <option value="increment_goal">Increment Goal (+10)</option>
          <option value="create_note">Save Auto-Note</option>
        </select>
        <input class="input" id="auto-param" placeholder="Habit/Goal name or note text" />
        <button type="submit" class="btn btn-primary">+ Create Rule</button>
      </form>
    </div>

    ${rules.map((r, i) => `
      <div class="task-row stagger-item" style="--i:${i}">
        <span>⚡</span>
        <div style="flex:1;">
          <div class="task-title">${esc(r.name)}</div>
          <div class="muted" style="font-size:0.78rem;">Trigger: <code>${esc(r.trigger_type)}</code> → Action: <code>${esc(r.action_type)}</code> (${esc(r.action_param || "auto")})</div>
        </div>
        <button class="btn btn-sm ${r.enabled ? "btn-primary" : ""}" onclick="toggleAutomation(${r.id})">${r.enabled ? "Active" : "Paused"}</button>
        <button class="btn btn-sm btn-danger" onclick="deleteAutomation(${r.id})">✕</button>
      </div>
    `).join("") || `<div class="glass-card muted">No automation rules yet. Create one to connect your workflows!</div>`}
  `;

  $("#auto-form").onsubmit = async (e) => {
    e.preventDefault();
    await api("/api/automations", {
      method: "POST",
      body: JSON.stringify({
        name: $("#auto-name").value.trim(),
        trigger_type: $("#auto-trig").value,
        action_type: $("#auto-act").value,
        action_param: $("#auto-param").value.trim(),
      }),
    });
    toast("Automation rule created!");
    renderView();
  };
}

async function toggleAutomation(id) {
  await api(`/api/automations/${id}`, { method: "PATCH", body: "{}" });
  renderView();
}

async function deleteAutomation(id) {
  await api(`/api/automations/${id}`, { method: "DELETE" });
  renderView();
}
