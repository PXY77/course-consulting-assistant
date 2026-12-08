const state = {
  username: "",
  sessionId: null,
  busy: false,
};

const $ = (id) => document.getElementById(id);

/* ---------------- 通用请求 ---------------- */
async function api(path, options = {}) {
  const opts = { headers: { "Content-Type": "application/json" }, credentials: "same-origin", ...options };
  const res = await fetch(path, opts);
  let data = {};
  try { data = await res.json(); } catch (e) {}
  if (!res.ok) throw new Error(data.error || `请求失败（${res.status}）`);
  return data;
}

function toast(text, ms = 2200) {
  const el = $("toast");
  el.textContent = text;
  el.classList.add("show");
  clearTimeout(el._t);
  el._t = setTimeout(() => el.classList.remove("show"), ms);
}

/* ---------------- 登录 / 退出 ---------------- */
$("login-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const username = $("username").value.trim();
  if (!username) { $("login-error").textContent = "请输入用户名"; return; }
  $("login-error").textContent = "";
  try {
    await api("/api/login", { method: "POST", body: JSON.stringify({ username }) });
    state.username = username;
    enterApp();
  } catch (err) {
    $("login-error").textContent = err.message;
  }
});

$("logout-btn").addEventListener("click", async () => {
  try { await api("/api/logout", { method: "POST", body: "{}" }); } catch (e) {}
  state.sessionId = null;
  $("app-view").classList.add("hidden");
  $("login-view").classList.remove("hidden");
  $("messages").innerHTML = "";
  $("empty-state").classList.remove("hidden");
});

function enterApp() {
  $("cur-user").textContent = state.username;
  $("login-view").classList.add("hidden");
  $("app-view").classList.remove("hidden");
  renderEmpty();
  loadSessions();
  loadKb();
}

/* ---------------- 会话列表 ---------------- */
async function loadSessions() {
  const data = await api("/api/sessions");
  const box = $("session-groups");
  box.innerHTML = "";
  data.groups.forEach((g) => {
    const label = document.createElement("div");
    label.className = "group-label";
    label.textContent = g.label;
    box.appendChild(label);

    if (!g.items.length) {
      const empty = document.createElement("div");
      empty.className = "group-empty";
      empty.textContent = "暂无记录";
      box.appendChild(empty);
      return;
    }
    g.items.forEach((s) => {
      const item = document.createElement("div");
      item.className = "session-item" + (s.id === state.sessionId ? " active" : "");
      item.dataset.id = s.id;
      item.innerHTML =
        `<span class="dot"></span><span class="session-title">${escapeHtml(s.title)}</span>` +
        `<button class="session-del" title="删除会话" aria-label="删除会话">` +
        `<svg viewBox="0 0 24 24" width="14" height="14"><path d="M6 6l12 12M18 6L6 18" ` +
        `fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg></button>`;
      item.addEventListener("click", () => openSession(s.id));
      item.querySelector(".session-del").addEventListener("click", (e) => {
        e.stopPropagation();
        deleteSession(s.id, s.title);
      });
      box.appendChild(item);
    });
  });
}

async function openSession(id) {
  state.sessionId = id;
  document.querySelectorAll(".session-item").forEach((el) => {
    el.classList.toggle("active", Number(el.dataset.id) === id);
  });
  const data = await api(`/api/sessions/${id}/messages`);
  const box = $("messages");
  box.innerHTML = "";
  if (!data.messages.length) { renderEmpty(); return; }
  $("empty-state").classList.add("hidden");
  data.messages.forEach((m) => appendMessage(m.role, m.content, m.sources || [], false, m));
  scrollBottom();
}

async function deleteSession(id, title) {
  if (!confirm(`确定删除「${title}」吗？该会话的聊天记录与已上传文件记录会一并删除。`)) return;
  try {
    await api(`/api/sessions/${id}`, { method: "DELETE" });
    if (state.sessionId === id) {
      state.sessionId = null;
      $("messages").innerHTML = "";
      renderEmpty();
    }
    await loadSessions();
    toast(`已删除「${title}」`);
  } catch (err) {
    toast(err.message);
  }
}

$("new-session-btn").addEventListener("click", async () => {
  try {
    const data = await api("/api/sessions", { method: "POST", body: "{}" });
    state.sessionId = data.session.id;
    $("messages").innerHTML = "";
    renderEmpty();
    await loadSessions();
    $("msg-input").focus();
    toast(`已新建 ${data.session.title}`);
  } catch (err) { toast(err.message); }
});

/* ---------------- 消息渲染 ---------------- */
function renderEmpty() {
  $("empty-state").classList.remove("hidden");
  $("messages").innerHTML = "";
}

function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function appendMessage(role, content, sources = [], scroll = true, meta = null) {
  const row = document.createElement("div");
  row.className = "msg-row " + (role === "user" ? "user" : "assistant");
  const bubble = document.createElement("div");
  bubble.className = "bubble " + (role === "user" ? "user" : "assistant");
  bubble.textContent = content;
  row.appendChild(bubble);
  $("messages").appendChild(row);

  if (role === "assistant" && meta && meta.intent) {
    const tag = document.createElement("div");
    tag.className = "intent-tag intent-" + meta.intent;
    const pct = meta.confidence != null ? ` · ${(meta.confidence * 100).toFixed(0)}%` : "";
    const tool = meta.intent === "web" ? (meta.provider ? ` · ${meta.provider}` : "") : "";
    tag.textContent = `意图：${meta.intent_label || meta.intent}${pct}${tool}`;
    tag.title = (meta.reasons || []).join(" / ") || "";
    $("messages").appendChild(tag);
  }

  if (role === "assistant" && sources && sources.length) {
    const chips = document.createElement("div");
    chips.className = "source-chips";
    sources.forEach((s) => {
      if (s.type === "web") {
        const a = document.createElement("a");
        a.className = "source-chip web";
        a.href = s.url;
        a.target = "_blank";
        a.rel = "noopener noreferrer";
        a.textContent = `网页：${(s.title || s.url).slice(0, 36)}`;
        a.title = [s.snippet || "", s.url].filter(Boolean).join("\n");
        chips.appendChild(a);
        return;
      }
      const chip = document.createElement("span");
      chip.className = "source-chip";
      chip.textContent = `资料：${s.filename} · 第${(s.seq || 0) + 1}段 · ${(s.score * 100).toFixed(0)}%`;
      chip.title = (s.snippet || "").slice(0, 120);
      chips.appendChild(chip);
    });
    $("messages").appendChild(chips);
  }

  // 阶段四：多步任务计划（复杂问题被拆成了几步、每步用什么工具）
  if (role === "assistant" && meta && meta.plan && meta.plan.length) {
    const box = document.createElement("div");
    box.className = "plan-box";
    const head = document.createElement("div");
    head.className = "plan-head";
    head.textContent = `任务规划 · 共 ${meta.plan.length} 步`;
    box.appendChild(head);
    meta.plan.forEach((s) => {
      const line = document.createElement("div");
      line.className = "plan-step";
      line.textContent = `${s.n}. ${s.query}  →  ${s.tool}`;
      line.title = s.purpose || "";
      box.appendChild(line);
    });
    $("messages").appendChild(box);
  }

  // 阶段四：长期记忆命中提示（只提示这次新记住的事实）
  const newFacts = meta && meta.memory && meta.memory.new_facts;
  if (role === "assistant" && newFacts && newFacts.length) {
    const note = document.createElement("div");
    note.className = "memory-note";
    note.textContent = "已记入长期记忆：" + newFacts.map((f) => `${f.label}=${f.value}`).join("、");
    $("messages").appendChild(note);
  }

  // 阶段四：后续问题推荐（点一下直接接着问）
  if (role === "assistant" && meta && meta.suggestions && meta.suggestions.length) {
    const row = document.createElement("div");
    row.className = "suggest-row";
    meta.suggestions.forEach((q) => {
      const chip = document.createElement("button");
      chip.type = "button";
      chip.className = "suggest-chip";
      chip.textContent = q;
      chip.addEventListener("click", () => {
        $("msg-input").value = q;
        sendMessage();
      });
      row.appendChild(chip);
    });
    $("messages").appendChild(row);
  }
  if (scroll) scrollBottom();
}

function appendFileChip(name, size) {
  const chip = document.createElement("div");
  chip.className = "file-chip";
  chip.textContent = `已上传：${name}（${formatSize(size)}）`;
  $("messages").appendChild(chip);
  scrollBottom();
}

function formatSize(n) {
  if (n < 1024) return n + " B";
  if (n < 1024 * 1024) return (n / 1024).toFixed(1) + " KB";
  return (n / 1024 / 1024).toFixed(2) + " MB";
}

function scrollBottom() {
  const box = $("chat-scroll");
  requestAnimationFrame(() => { box.scrollTop = box.scrollHeight; });
}

/* ---------------- 发送消息 ---------------- */
async function sendMessage() {
  const input = $("msg-input");
  const text = input.value.trim();
  if (!text || state.busy) return;
  if (!state.sessionId) {
    try {
      const data = await api("/api/sessions", { method: "POST", body: "{}" });
      state.sessionId = data.session.id;
      renderEmpty();
      await loadSessions();
    } catch (err) { toast(err.message); return; }
  }
  state.busy = true;
  $("empty-state").classList.add("hidden");
  appendMessage("user", text);
  input.value = "";
  try {
    const data = await api(`/api/sessions/${state.sessionId}/messages`, {
      method: "POST",
      body: JSON.stringify({ content: text }),
    });
    appendMessage("assistant", data.reply, data.sources || [], true, data);
  } catch (err) {
    toast(err.message);
  } finally {
    state.busy = false;
  }
}

$("send-btn").addEventListener("click", sendMessage);
$("msg-input").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); sendMessage(); }
});

/* ---------------- 上传文件 ---------------- */
const ALLOWED = [".pdf", ".docx", ".txt", ".pptx", ".html", ".ipynb", ".md", ".markdown", ".csv", ".json"];
const MAX_SIZE = 32 * 1024 * 1024;

$("upload-btn").addEventListener("click", () => $("file-input").click());

$("file-input").addEventListener("change", async (e) => {
  const file = e.target.files[0];
  e.target.value = "";
  if (!file) return;
  const ext = "." + file.name.split(".").pop().toLowerCase();
  if (!ALLOWED.includes(ext)) { toast(`不支持的文件类型：${ext}`); return; }
  if (file.size > MAX_SIZE) { toast("文件超过 32MB 限制"); return; }
  if (!state.sessionId) {
    try {
      const data = await api("/api/sessions", { method: "POST", body: "{}" });
      state.sessionId = data.session.id;
      renderEmpty();
      await loadSessions();
    } catch (err) { toast(err.message); return; }
  }
  const reader = new FileReader();
  reader.onload = async () => {
    try {
      const base64 = String(reader.result).split(",")[1] || "";
      const data = await api(`/api/sessions/${state.sessionId}/upload`, {
        method: "POST",
        body: JSON.stringify({ filename: file.name, data: base64 }),
      });
      $("empty-state").classList.add("hidden");
      appendFileChip(data.filename, data.size);
      if (data.parse_error) {
        toast(`已上传，但解析失败：${data.parse_error}`, 3200);
      } else {
        toast(`已上传并解析 ${data.chars} 字，提问时自动带入`, 2600);
      }
    } catch (err) {
      toast(err.message);
    }
  };
  reader.onerror = () => toast("读取文件失败");
  reader.readAsDataURL(file);
});

/* ---------------- 知识库 ---------------- */
async function loadKb() {
  try {
    const data = await api("/api/kb");
    const box = $("kb-docs");
    box.innerHTML = "";
    if (!data.docs.length) {
      const empty = document.createElement("div");
      empty.className = "group-empty";
      empty.textContent = "尚未上传资料";
      box.appendChild(empty);
    }
    data.docs.forEach((d) => {
      const row = document.createElement("div");
      row.className = "kb-doc";
      row.innerHTML =
        `<span class="name" title="${escapeHtml(d.filename)}">${escapeHtml(d.filename)}</span>` +
        `<span class="chunks">${d.chunk_count} 段</span>` +
        (data.can_manage
          ? `<button class="kb-del" title="移除该资料"><svg viewBox="0 0 24 24" width="12" height="12">` +
            `<path d="M6 6l12 12M18 6L6 18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg></button>`
          : "");
      const delBtn = row.querySelector(".kb-del");
      if (delBtn) delBtn.addEventListener("click", () => deleteKbDoc(d.id, d.filename));
      box.appendChild(row);
    });
    $("kb-tip").innerHTML = data.llm_ready
      ? `共 ${data.chunk_total} 个片段，生成模型已连接`
      : `共 ${data.chunk_total} 个片段，<span class="warn">未连接生成模型，当前返回检索摘要</span>`;
  } catch (err) {
    $("kb-tip").textContent = err.message;
  }
}

async function deleteKbDoc(id, name) {
  if (!confirm(`确定从知识库移除「${name}」吗？`)) return;
  try {
    await api(`/api/kb/docs/${id}`, { method: "DELETE" });
    await loadKb();
    toast(`已移除「${name}」`);
  } catch (err) { toast(err.message); }
}

$("kb-upload-btn").addEventListener("click", () => $("kb-file-input").click());

$("kb-file-input").addEventListener("change", async (e) => {
  const file = e.target.files[0];
  e.target.value = "";
  if (!file) return;
  const ext = "." + file.name.split(".").pop().toLowerCase();
  if (!ALLOWED.includes(ext)) { toast(`不支持的文件类型：${ext}`); return; }
  if (file.size > MAX_SIZE) { toast("文件超过 32MB 限制"); return; }
  const reader = new FileReader();
  reader.onload = async () => {
    const base64 = String(reader.result).split(",")[1] || "";
    try {
      const data = await api("/api/kb/upload", {
        method: "POST",
        body: JSON.stringify({ filename: file.name, data: base64 }),
      });
      toast(`已入库：${data.doc.filename}（${data.doc.chars} 字 / ${data.doc.chunk_count} 段）`, 3200);
      await loadKb();
    } catch (err) {
      toast(err.message, 3200);
    }
  };
  reader.onerror = () => toast("读取文件失败");
  reader.readAsDataURL(file);
});

/* ---------------- 启动 ---------------- */
(async function boot() {
  try {
    const me = await api("/api/me");
    if (me.ok) { state.username = me.username; enterApp(); }
  } catch (e) {
    /* 未登录，停留在登录页 */
  }
})();
