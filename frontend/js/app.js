/**
 * app.js — MCP App Frontend
 *
 * Flow:
 *   1. On load → GET /api/tools  → build tools panel
 *   2. On load → GET /api/mcp/resources → build resources panel
 *   3. On send → POST /api/chat (SSE stream)
 *   4. On each event:
 *        TOOLS      → update tool panel labels
 *        TOOL_CALL  → light up tool card, insert event card in chat
 *        TOOL_RESULT → mark done, show result
 *        TOKEN       → stream into bot bubble
 *        DONE        → finish
 */

const API = "http://localhost:8000";

const TOOL_META = {
  calculate:    { icon: "🧮", label: "Calculator"   },
  get_weather:  { icon: "🌤",  label: "Weather"      },
  get_time:     { icon: "🕐",  label: "Clock"        },
  convert_units:{ icon: "📏",  label: "Unit Converter"},
  add_note:     { icon: "📝",  label: "Add Note"     },
  delete_note:  { icon: "🗑",  label: "Delete Note"  },
};

const state = {
  history:   [],
  streaming: false,
  callCount: 0,
};

const dom = {
  messages:   document.getElementById("messages"),
  input:      document.getElementById("q-input"),
  sendBtn:    document.getElementById("send-btn"),
  clearBtn:   document.getElementById("clear-btn"),
  toolList:   document.getElementById("tool-list"),
  totalCalls: document.getElementById("total-calls"),
  statusDot:  document.getElementById("status-dot"),
  statusLbl:  document.getElementById("status-lbl"),
  resList:    document.getElementById("res-list"),
  welcome:    document.getElementById("welcome"),
};

// ─── Init ──────────────────────────────────────────────────────────────────

window.addEventListener("DOMContentLoaded", async () => {
  dom.input.addEventListener("keydown", onKey);
  dom.sendBtn.addEventListener("click", send);
  dom.clearBtn.addEventListener("click", clearChat);
  await checkServer();
});

async function checkServer() {
  try {
    const res = await fetch(`${API}/api/tools`);
    const data = await res.json();
    setOnline(true);
    buildToolsPanel(data.tools || []);
    await loadResources();
  } catch {
    setOnline(false);
    dom.toolList.innerHTML = `<div style="color:var(--text-dim);font-size:12px;padding:8px">
      ⚠️ Backend offline.<br>Start both servers first.</div>`;
  }
}

function setOnline(online) {
  dom.statusDot.className = "status-dot" + (online ? " online" : "");
  dom.statusLbl.textContent = online ? "MCP Server online" : "Offline";
}

// ─── Tools Panel ──────────────────────────────────────────────────────────

function buildToolsPanel(toolNames) {
  dom.toolList.innerHTML = "";
  const names = toolNames.length ? toolNames : Object.keys(TOOL_META);
  for (const name of names) {
    const meta = TOOL_META[name] || { icon: "🔧", label: name };
    const card = document.createElement("div");
    card.className = "tool-card";
    card.id        = `tc-${name}`;
    card.innerHTML = `
      <div class="tool-emoji">${meta.icon}</div>
      <div class="tool-info">
        <div class="tool-name">${meta.label}</div>
        <div class="tool-hint" id="th-${name}">Ready</div>
      </div>
      <div class="tool-dot"></div>`;
    dom.toolList.appendChild(card);
  }
}

function activateTool(name, args) {
  const card = document.getElementById(`tc-${name}`);
  const hint = document.getElementById(`th-${name}`);
  if (!card) return;
  card.classList.remove("done");
  card.classList.add("active");
  if (hint) hint.textContent = Object.values(args)[0]?.toString().slice(0, 25) || "calling…";
}

function doneTool(name, result) {
  const card = document.getElementById(`tc-${name}`);
  const hint = document.getElementById(`th-${name}`);
  if (!card) return;
  card.classList.remove("active");
  card.classList.add("done");
  if (hint) hint.textContent = result.slice(0, 30);
  state.callCount++;
  dom.totalCalls.textContent = state.callCount;
}

function resetTools() {
  document.querySelectorAll(".tool-card").forEach(c => {
    c.classList.remove("active", "done");
    const h = c.querySelector(".tool-hint");
    if (h) h.textContent = "Ready";
  });
}

// ─── Resources Panel ──────────────────────────────────────────────────────

async function loadResources() {
  try {
    const res  = await fetch(`${API}/api/mcp/resources`);
    const data = await res.json();
    const list = data.resources || [];
    dom.resList.innerHTML = "";
    for (const r of list) {
      const item = document.createElement("div");
      item.className = "res-item";
      item.innerHTML = `<span>📁</span><span class="res-uri">${r.uri}</span>`;
      item.onclick   = () => askSuggestion(`Read the resource: ${r.uri}`);
      dom.resList.appendChild(item);
    }
  } catch { /* ignore */ }
}

// ─── Keyboard ──────────────────────────────────────────────────────────────

function onKey(e) {
  if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); }
  setTimeout(() => {
    dom.input.style.height = "auto";
    dom.input.style.height = dom.input.scrollHeight + "px";
  }, 0);
}

// ─── Send / SSE ────────────────────────────────────────────────────────────

async function send() {
  const text = dom.input.value.trim();
  if (!text || state.streaming) return;

  hideWelcome();
  dom.input.value = "";
  dom.input.style.height = "auto";
  appendUserMsg(text);
  state.history.push({ role: "user", content: text });
  resetTools();
  setDisabled(true);
  state.streaming = true;

  const botBubble = appendBotBubble();
  let fullAnswer  = "";

  try {
    const res = await fetch(`${API}/api/chat`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question: text, history: state.history }),
    });
    if (!res.ok) throw new Error((await res.json()).detail || "Error");

    const reader  = res.body.getReader();
    const decoder = new TextDecoder();
    let   buf     = "";

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buf += decoder.decode(value, { stream: true });
      const lines = buf.split("\n\n");
      buf = lines.pop();

      for (const line of lines) {
        if (!line.startsWith("data:")) continue;
        const raw   = line.slice(5);
        const colon = raw.indexOf(":");
        const type  = raw.slice(0, colon);
        const body  = raw.slice(colon + 1);
        handleEvent(type, body, botBubble, t => { fullAnswer += t; });
      }
    }
    state.history.push({ role: "assistant", content: fullAnswer });
  } catch (e) {
    clearTyping(botBubble);
    appendText(botBubble, `⚠️ ${e.message}`);
  } finally {
    state.streaming = false;
    setDisabled(false);
    dom.input.focus();
    scrollEnd();
    // Refresh resources in case notes changed
    loadResources();
  }
}

function handleEvent(type, body, bubble, onToken) {
  if (type === "TOOLS") return; // already built from /api/tools

  if (type === "TOOL_CALL") {
    const d = JSON.parse(body);
    activateTool(d.name, d.args);
    insertCallCard(d.id, d.name, d.args);
    scrollEnd(); return;
  }
  if (type === "TOOL_RESULT") {
    const d = JSON.parse(body);
    doneTool(d.name, d.result);
    updateResultCard(d.id, d.result);
    scrollEnd(); return;
  }
  if (type === "TOKEN") {
    const tok = body.replace(/\\n/g, "\n");
    clearTyping(bubble);
    appendText(bubble, tok);
    onToken(tok);
    scrollEnd(); return;
  }
  if (type === "DONE") scrollEnd();
}

// ─── DOM Helpers ───────────────────────────────────────────────────────────

function appendUserMsg(text) {
  const m = document.createElement("div");
  m.className = "message user";
  m.innerHTML = `<div class="avatar">👤</div><div class="bubble">${esc(text)}</div>`;
  dom.messages.appendChild(m);
  scrollEnd();
}

function appendBotBubble() {
  const m = document.createElement("div");
  m.className = "message assistant";
  const b = document.createElement("div");
  b.className = "bubble";
  b.innerHTML = `<div class="typing-dots"><span></span><span></span><span></span></div>`;
  m.innerHTML = `<div class="avatar">🤖</div>`;
  m.appendChild(b);
  dom.messages.appendChild(m);
  scrollEnd();
  return b;
}

function clearTyping(b) {
  b.querySelector(".typing-dots")?.remove();
}

function appendText(b, tok) {
  let s = b.querySelector(".bubble-text");
  if (!s) { s = document.createElement("span"); s.className = "bubble-text"; s.style.whiteSpace = "pre-wrap"; b.appendChild(s); }
  s.textContent += tok;
}

function insertCallCard(id, name, args) {
  const meta = TOOL_META[name] || { icon: "🔧", label: name };
  const card = document.createElement("div");
  card.className = "tool-event";
  card.id = `te-${id}`;
  card.innerHTML = `
    <div class="te-icon">${meta.icon}</div>
    <div class="te-body">
      <div class="te-title">${meta.label} <span class="badge badge-call">calling…</span></div>
      <div class="te-args">${esc(JSON.stringify(args))}</div>
    </div>`;
  dom.messages.appendChild(card);
}

function updateResultCard(id, result) {
  const card = document.getElementById(`te-${id}`);
  if (!card) return;
  const badge = card.querySelector(".badge");
  if (badge) { badge.textContent = "done"; badge.className = "badge badge-done"; }
  const body = card.querySelector(".te-body");
  if (body) {
    const r = document.createElement("div");
    r.className   = "te-result";
    r.textContent = result.slice(0, 110) + (result.length > 110 ? "…" : "");
    body.appendChild(r);
  }
}

// ─── Misc ──────────────────────────────────────────────────────────────────

function askSuggestion(t) { dom.input.value = t; send(); }
function hideWelcome()    { dom.welcome && (dom.welcome.style.display = "none"); }
function clearChat()      { state.history = []; dom.messages.innerHTML = ""; if (dom.welcome) { dom.messages.appendChild(dom.welcome); dom.welcome.style.display = ""; } resetTools(); }
function setDisabled(v)   { dom.input.disabled = dom.sendBtn.disabled = v; }
function scrollEnd()      { dom.messages.scrollTop = dom.messages.scrollHeight; }
function esc(s)           { return String(s).replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;"); }
