# -*- coding: utf-8 -*-
"""
AI Engineer Mentor —— 阶段三：意图识别 + 网络搜索 + RAG 知识库问答
仅使用 Python 标准库（http.server + sqlite3）+ python-docx（.docx 解析）。

启动：  python app.py
访问：  http://127.0.0.1:8848
"""

import base64
import json
import os
import re
import sqlite3
import threading
import uuid
from datetime import datetime, timedelta
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import unquote, urlparse

import llm
import rag
import intent
import websearch
import memory
import router
import recommend

BASE = Path(__file__).resolve().parent
STATIC = BASE / "static"
DATA = BASE / "data"
UPLOAD_DIR = DATA / "uploads"
DB_PATH = DATA / "app.db"

MAX_UPLOAD = 32 * 1024 * 1024  # 32MB
ALLOWED_EXT = {".pdf", ".docx", ".txt", ".pptx", ".html", ".ipynb",
               ".md", ".markdown", ".csv", ".json"}

DATA.mkdir(exist_ok=True)
UPLOAD_DIR.mkdir(exist_ok=True)

_db_lock = threading.Lock()
_tokens = {}  # token -> username

# 知识库为全站共用：所有账号共用同一份文档与切片，
# 统一挂在虚拟 user_id=0 名下，避免各账号各传一份。
KB_SHARED_UID = 0

# 管理员账号：只有名单内的账号可以删除知识库文档，
# 其他账号只能查看和使用。新增管理员只需在这里加用户名。
ADMIN_USERNAMES = {"1"}


def is_admin(user):
    return (user or "") in ADMIN_USERNAMES


# ------------------------------------------------------------------ 数据库
def db():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with db() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id INTEGER NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS files (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id INTEGER NOT NULL,
                filename TEXT NOT NULL,
                stored_path TEXT NOT NULL,
                size INTEGER NOT NULL,
                created_at TEXT NOT NULL
            );
            """
        )
        rag.init_kb_schema(conn)
        memory.init_schema(conn)
        # 轻量迁移：老库补列
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(messages)")}
        if "meta" not in cols:
            conn.execute("ALTER TABLE messages ADD COLUMN meta TEXT")
        fcols = {r["name"] for r in conn.execute("PRAGMA table_info(files)")}
        if "text" not in fcols:
            conn.execute("ALTER TABLE files ADD COLUMN text TEXT")


def now_str():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def ensure_user(conn, username):
    row = conn.execute("SELECT id, username FROM users WHERE username=?", (username,)).fetchone()
    if row:
        return row["id"]
    cur = conn.execute(
        "INSERT INTO users (username, created_at) VALUES (?, ?)", (username, now_str())
    )
    return cur.lastrowid


def day_group(created_at):
    """按 今天 / 昨天 / 前7天 / 更早 分组"""
    dt = datetime.strptime(created_at, "%Y-%m-%d %H:%M:%S")
    today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    if dt >= today:
        return "今天"
    if dt >= today - timedelta(days=1):
        return "昨天"
    if dt >= today - timedelta(days=7):
        return "前7天"
    return "更早"


GROUP_ORDER = ["今天", "昨天", "前7天", "更早"]


# ------------------------------------------------------------------ 业务
def api_login(handler, payload):
    username = str(payload.get("username", "")).strip()
    if not username:
        return handler.send_json({"ok": False, "error": "请输入用户名"}, 400)
    if len(username) > 32:
        username = username[:32]
    with _db_lock, db() as conn:
        uid = ensure_user(conn, username)
    token = uuid.uuid4().hex
    _tokens[token] = username
    handler.send_json(
        {"ok": True, "username": username},
        extra_headers=[("Set-Cookie", f"sid={token}; Path=/; HttpOnly")],
    )


def api_logout(handler, payload):
    token = handler.cookie("sid")
    _tokens.pop(token, None)
    handler.send_json({"ok": True}, extra_headers=[("Set-Cookie", "sid=; Path=/; Max-Age=0")])


def current_user(handler):
    return _tokens.get(handler.cookie("sid"))


def api_me(handler):
    user = current_user(handler)
    if not user:
        return handler.send_json({"ok": False, "error": "未登录"}, 401)
    handler.send_json({"ok": True, "username": user})


def api_sessions(handler):
    user = current_user(handler)
    if not user:
        return handler.send_json({"ok": False, "error": "未登录"}, 401)
    with _db_lock, db() as conn:
        uid = conn.execute("SELECT id FROM users WHERE username=?", (user,)).fetchone()["id"]
        rows = conn.execute(
            "SELECT id, title, created_at FROM sessions WHERE user_id=? ORDER BY id DESC",
            (uid,),
        ).fetchall()
    groups = {g: [] for g in GROUP_ORDER}
    for r in rows:
        groups[day_group(r["created_at"])].append(
            {"id": r["id"], "title": r["title"], "created_at": r["created_at"]}
        )
    handler.send_json(
        {"ok": True, "groups": [{"label": g, "items": groups[g]} for g in GROUP_ORDER]}
    )


def api_create_session(handler):
    user = current_user(handler)
    if not user:
        return handler.send_json({"ok": False, "error": "未登录"}, 401)
    with _db_lock, db() as conn:
        uid = conn.execute("SELECT id FROM users WHERE username=?", (user,)).fetchone()["id"]
        rows = conn.execute("SELECT id FROM sessions WHERE user_id=?", (uid,)).fetchall()
        title = f"会话{len(rows) + 1}"
        ts = now_str()
        cur = conn.execute(
            "INSERT INTO sessions (user_id, title, created_at, updated_at) VALUES (?,?,?,?)",
            (uid, title, ts, ts),
        )
        sid = cur.lastrowid
    handler.send_json({"ok": True, "session": {"id": sid, "title": title, "created_at": ts}})


def session_belongs_to(conn, sid, user):
    uid = conn.execute("SELECT id FROM users WHERE username=?", (user,)).fetchone()["id"]
    row = conn.execute("SELECT id FROM sessions WHERE id=? AND user_id=?", (sid, uid)).fetchone()
    return row is not None


def api_messages(handler, sid):
    user = current_user(handler)
    if not user:
        return handler.send_json({"ok": False, "error": "未登录"}, 401)
    with _db_lock, db() as conn:
        if not session_belongs_to(conn, sid, user):
            return handler.send_json({"ok": False, "error": "会话不存在"}, 404)
        rows = conn.execute(
            "SELECT id, role, content, created_at, meta FROM messages WHERE session_id=? ORDER BY id",
            (sid,),
        ).fetchall()
    out = []
    for r in rows:
        item = {"id": r["id"], "role": r["role"], "content": r["content"],
                "created_at": r["created_at"], "sources": [], "intent": None,
                "intent_label": None, "confidence": None, "provider": None}
        if r["meta"]:
            try:
                meta = json.loads(r["meta"])
                item["sources"] = meta.get("sources", [])
                item["intent"] = meta.get("intent")
                item["intent_label"] = intent.INTENT_LABEL.get(meta.get("intent") or "", None)
                item["confidence"] = meta.get("confidence")
                item["provider"] = meta.get("provider")
            except Exception:
                pass
        out.append(item)
    handler.send_json({"ok": True, "messages": out})


def _relevance(query, items):
    """粗略相关性：问题里的实义词有多少在结果的标题/摘要里出现（防后端返回通用页时瞎答）"""
    toks = [t for t in re.findall(r"[A-Za-z]{3,}|[\u4e00-\u9fa5]{2,}", query or "")]
    if not toks or not items:
        return 1.0
    blob = " ".join((it.get("title", "") + " " + it.get("snippet", "")) for it in items).lower()
    hit = sum(1 for t in toks if t.lower() in blob)
    return hit / len(toks)


def _retrieve_one(mode, query, file_text):
    """单步取数（阶段四把阶段三的四条链路抽成可复用的执行单元）"""
    out = {"context": "", "sources": [], "raw": [], "note": "", "provider": None, "elapsed": None}
    if mode == "rag":
        with _db_lock, db() as conn:
            results = rag.search(conn, KB_SHARED_UID, query, top_k=5)
        out["context"], _ = rag.build_context(results)
        out["raw"] = results
        out["sources"] = [{"type": "kb", "filename": r["filename"], "seq": r["seq"],
                           "score": r["score"], "snippet": r["text"][:160]} for r in results]
        out["note"] = f"知识库命中 {len(results)} 段" if results else "知识库中没有匹配内容"
    elif mode == "web":
        w = websearch.search(query, top_k=5)
        out["context"] = ("【实时联网搜索结果】\n" + websearch.build_context(w["results"])) if w["results"] else ""
        out["raw"] = w["results"]
        out["sources"] = [{"type": "web", "title": r["title"], "url": r["url"],
                           "snippet": r["snippet"], "score": r["score"]} for r in w["results"]]
        out["note"] = (f"联网命中 {len(w['results'])} 条（{w['provider']}，{w['elapsed']}s）"
                       if w["results"] else "联网没有返回结果")
        out["low"] = bool(w["results"]) and (w.get("coverage") or 0) < 0.2
        if out["low"]:
            # 后端只回了一堆通用页：别把它们当「来源」挂在回答下面，免得误导
            out["sources"], out["raw"], out["context"] = [], [], ""
            out["note"] = "联网结果与本问题不相关（已丢弃）"
        out["provider"], out["elapsed"] = w["provider"], w["elapsed"]
    elif mode == "file":
        if file_text:
            out["context"] = f"【本次上传文件原文】\n{file_text[:2500]}"
            out["note"] = "已读取本次上传的文件"
        else:
            out["note"] = "当前会话还没有可读的已上传文件"
    return out


def _excerpt(text, limit=600):
    """把上下文摘成一段可展示的要点（无模型时用）"""
    if not text:
        return ""
    body = re.sub(r"\s+", " ", text).strip()
    return body[:limit]


def api_send_message(handler, sid, payload):
    """阶段四主流程：记忆 → 预处理 → 路由（直接答 / 分步 / 反问）→ 生成 → 推荐"""
    user = current_user(handler)
    if not user:
        return handler.send_json({"ok": False, "error": "未登录"}, 401)
    content = str(payload.get("content", "")).strip()
    if not content:
        return handler.send_json({"ok": False, "error": "消息不能为空"}, 400)
    ts = now_str()

    with _db_lock, db() as conn:
        if not session_belongs_to(conn, sid, user):
            return handler.send_json({"ok": False, "error": "会话不存在"}, 404)
        uid = conn.execute("SELECT id FROM users WHERE username=?", (user,)).fetchone()["id"]
        conn.execute(
            "INSERT INTO messages (session_id, role, content, created_at) VALUES (?,?,?,?)",
            (sid, "user", content, ts),
        )
        conn.execute("UPDATE sessions SET updated_at=? WHERE id=?", (ts, sid))
        # 本会话已上传文件内容（文件解析模块的注入点）
        file_rows = conn.execute(
            "SELECT filename, text FROM files WHERE session_id=? AND text IS NOT NULL AND text<>'' "
            "ORDER BY id DESC LIMIT 2",
            (sid,),
        ).fetchall()
        file_text = "\n\n".join(f"《{r['filename']}》\n{r['text']}" for r in file_rows)
        # 最近对话（含刚写入的这条，喂意图/路由前剔掉）
        hist = conn.execute(
            "SELECT role, content FROM messages WHERE session_id=? ORDER BY id DESC LIMIT 9",
            (sid,),
        ).fetchall()
        history = [{"role": r["role"], "content": r["content"]} for r in reversed(hist)]
        if history and history[-1]["role"] == "user":
            history = history[:-1]
        # 阶段四 · 模块1：长期记忆抽取 + 会话摘要刷新
        new_facts = memory.capture_facts(conn, uid, content)
        memory.update_summary(conn, sid)
        smem = memory.session_memory(conn, sid)
        facts = memory.user_facts(conn, uid)

    # 指代消解：先用记忆把「它 / 这个 / 上面那个」补全，再去检索
    q_eff, ref_note = memory.resolve_reference(content, history, smem)

    # 阶段四 · 模块2：意图引导与多轮任务路由
    rt = router.route(q_eff, history, has_file=bool(file_text), smem=smem)
    act, mode = rt["action"], rt["intent"]
    plan, clarify = rt.get("plan") or [], rt.get("question")
    mem_block = memory.build_block(facts, smem, ref_note)

    results, web_results, provider, elapsed = [], [], None, None
    steps_out = []

    # 纯自述（在自我介绍、没提问）→ 先确认记住，别拿知识库片段当回答
    asks_question = any(k in content for k in ("怎么", "如何", "为什么", "多少", "帮我", "推荐", "？", "?"))
    answer_ack = None
    if len(new_facts) >= 2 and not asks_question and len(content) <= 60:
        act, mode = "answer", "chat"
        answer_ack = memory.ack_text(new_facts)

    if act == "clarify":
        answer, engine, mode = clarify, "guide", "clarify"

    elif act == "plan":
        for st in plan:
            if st["intent"] == "chat":
                st["answer"] = chat_fallback(st["query"])
                st["status"] = "done"
                steps_out.append(st)
                continue
            got = _retrieve_one(st["intent"], st["query"], file_text)
            st["answer"] = _excerpt(got["context"])
            st["note"] = got["note"]
            st["status"] = "done"
            steps_out.append(st)
            for s in got["sources"]:
                s["step"] = st["n"]
                if s["type"] == "kb":
                    results.append(s)
                else:
                    web_results.append(s)
            if st["intent"] == "web" and got["provider"]:
                provider, elapsed = got["provider"], got["elapsed"]

        blocks = []
        for st in steps_out:
            if st.get("answer"):
                blocks.append(f"【第{st['n']}步：{st['query']}】\n{st['answer']}")
        context = "\n\n".join(blocks)
        answer = llm.chat(content, context=context, history=history,
                          file_text=file_text, memory=mem_block)
        if answer:
            engine = "llm-plan"
        else:
            engine = "plan-summary"
            answer = router.merge_answer(content, steps_out)
        mode = "multi_step"

    else:
        if mode == "chat":
            context = ""
            answer = answer_ack
        else:
            got = _retrieve_one(mode, q_eff, file_text)
            context = got["context"]
            if got["raw"]:
                if mode == "web":
                    web_results = got["raw"]
                else:
                    results = got["raw"]
            provider, elapsed = got["provider"], got["elapsed"]
            answer = llm.chat(content, context=context, history=history,
                              file_text=file_text, memory=mem_block)
        if answer_ack:
            engine = "memory-ack"
        elif answer:
            engine = "llm"
        elif mode == "chat":
            engine, answer = "rule", chat_fallback(content)
        elif mode == "web" and got.get("low"):
            engine = "web-low"
            answer = (f"这次联网没找到跟「{content}」对得上的结果——返回的都是一些泛泛的介绍页，"
                      "我不想拿它们凑答案。\n\n"
                      "可以换个更具体的问法（加上年份、具体产品/机构、或者岗位类型），"
                      "也可以直接告诉我想看哪一面，我按方向再查一次。\n\n"
                      "（提示：当前用的是免费搜索后端，长句和行业类问题召回一般；配置 TAVILY_API_KEY 后会明显好转。）")
        elif mode == "web":
            engine = "web-summary"
            answer = web_fallback(content, web_results, provider, elapsed)
        elif mode == "file":
            engine = "file-excerpt"
            answer = file_fallback(content, file_text)
        else:
            engine = "retrieval"
            answer = fallback_answer(content, results, file_text)

    if mode == "web":
        sources = [{"type": "web", "title": r["title"], "url": r["url"],
                    "snippet": r["snippet"], "score": r["score"]} for r in web_results]
    elif act == "plan":
        sources = results + web_results
    else:
        sources = [
            {"type": "kb", "filename": r["filename"], "seq": r["seq"],
             "score": r["score"], "snippet": (r.get("text") or "")[:160]} for r in results
        ]

    # 阶段四 · 模块3：后续问题推荐
    s_intent = "multi_step" if mode == "multi_step" else mode
    hint_topic = (smem.get("topics") or [""])[0]
    if answer_ack:
        s_intent = "memory"
        hint_topic = next((f["value"] for f in facts if f["key"] == "goal"), "") or hint_topic
    suggestions = recommend.suggest(content, s_intent, sources, hint=hint_topic)

    label = {"multi_step": "多步任务", "clarify": "意图引导"}.get(mode, intent.INTENT_LABEL.get(mode, mode))
    meta = json.dumps({
        "intent": mode, "intent_label": label,
        "confidence": rt.get("confidence", 0.5), "scores": {},
        "reasons": rt.get("reasons", []), "engine": engine, "provider": provider,
        "web_elapsed": elapsed, "sources": sources,
        "plan": plan, "suggestions": suggestions,
        "memory": {"facts": facts, "new_facts": new_facts, "ref_note": ref_note,
                   "session": {"summary": smem.get("summary"), "topics": smem.get("topics")}},
    }, ensure_ascii=False)

    with _db_lock, db() as conn:
        conn.execute(
            "INSERT INTO messages (session_id, role, content, created_at, meta) VALUES (?,?,?,?,?)",
            (sid, "assistant", answer, now_str(), meta),
        )
    handler.send_json({
        "ok": True, "reply": answer, "sources": sources, "engine": engine,
        "intent": mode, "intent_label": label,
        "confidence": rt.get("confidence", 0.5),
        "reasons": rt.get("reasons", []), "provider": provider,
        "plan": plan, "suggestions": suggestions, "clarify": act == "clarify",
        "memory": {"new_facts": new_facts, "facts": facts,
                   "session": {"summary": smem.get("summary"), "topics": smem.get("topics")},
                   "ref_note": ref_note},
        "route": {"action": act, "mode": rt.get("mode"), "level": rt.get("level"),
                  "clauses": rt.get("clauses")},
    })


def file_fallback(question, file_text):
    """没有生成模型时，针对上传文件的降级回答：直接给文件摘录"""
    if not file_text:
        return ("当前会话还没有可读的已上传文件。请先在输入框左侧点「上传」添加文件（支持 "
                "pdf、docx、txt、pptx、html、ipynb、md、csv、json），再问我文件里的内容。")
    excerpt = re.sub(r"\s+", " ", file_text).strip()
    lines = ["你这次上传的文件中，与问题相关的内容在前 400 字里：", excerpt[:400]]
    if len(excerpt) > 400:
        lines.append("……")
    lines.append("（当前未连接生成模型，以上为文件摘录；启动模型后会自动改写为完整回答。）")
    return "\n".join(lines)


def chat_fallback(text):
    """没有生成模型时，闲聊类问题的规则回复（不走检索）"""
    t = text.lower()
    if re.search(r"你好|您好|hi|hello|哈喽|在吗|在不在|早上好|晚上好|嗨", t):
        return ("你好，我是 AI Engineer Mentor 的课程咨询助手。"
                "可以问我课程安排、阶段任务、项目要求，也能让我联网查最新的实时信息。")
    if re.search(r"谢谢|感谢|多谢|辛苦", t):
        return "不客气，还有课程或项目上的问题随时问我。"
    if re.search(r"你是谁|你叫什么|你是什么|你能做什么|你会什么|功能|怎么用|使用说明|帮助|help", t):
        return ("我是这门课的咨询助手，能力有三块：① 基于课程知识库回答问题；"
                "② 联网检索实时信息（天气、行情、版本更新等）；③ 处理你上传的文件内容。")
    if re.search(r"再见|拜拜|下次聊", t):
        return "好的，下次再聊。"
    if re.search(r"(累|困|烦|心情|难受|加班|熬夜)", t):
        return ("听着今天就挺辛苦的，先歇一会儿。等你缓过来，课程进度、项目问题我都能接着帮你看。")
    if re.search(r"(怎么样|咋样|还好吗|好吗|过得|在干嘛)", t):
        return ("我这边正常在线，随时能干活。你要是想聊聊课程进度，或者让我查点实时信息，直接说就行。")
    return "我在。你可以问我课程/项目相关的问题，也可以让我联网查最新信息。"


def web_fallback(question, results, provider=None, elapsed=None):
    """没有生成模型时，联网检索的降级回答：给出真实链接与摘要"""
    if not results:
        return ("暂时没能连上搜索服务（可能是网络波动或搜索接口限流），"
                "请稍后重试，或换一种说法再问一次。")
    head = f"已联网检索到 {len(results)} 条结果"
    if provider:
        head += f"（来源：{provider}"
        head += f"，{elapsed}s）" if elapsed is not None else "）"
    lines = [head + "："]
    for i, r in enumerate(results[:3], start=1):
        snippet = re.sub(r"\s+", " ", r["snippet"]).strip()
        lines.append(f"{i}. {r['title']}\n   {snippet[:160]}\n   来源：{r['url']}")
    lines.append("\n（当前未连接生成模型，以上为实时检索摘要；启动模型后会自动改写为完整回答。）")
    return "\n".join(lines)


def fallback_answer(question, results, file_text=""):
    """没有可用生成模型时的降级回答：直接给出检索到的资料摘要"""
    if not results and not file_text:
        return ("知识库里还没有匹配到相关内容。请先在左侧「知识库」上传课程资料，"
                "或换一种说法提问。")
    lines = []
    if results:
        top = results[0].get("score") or 0
        if len(results) >= 1 and top < 0.06:
            # 命中度太低：与其把不相关的代码段当答案，不如说清「没找到」
            lines.append(f"知识库里没有直接相关的内容（最高相关度 {top * 100:.0f}%），"
                         "下面几条只是词面沾边的资料，参考价值有限：")
        else:
            lines.append("根据知识库检索到的资料：")
        for i, r in enumerate(results[:3], start=1):
            snippet = re.sub(r"\s+", " ", r["text"]).strip()
            lines.append(f"{i}. {snippet[:180]}（{r['filename']} 第{r['seq'] + 1}段）")
    if file_text:
        lines.append("\n你本次上传的文件中相关内容：")
        lines.append(re.sub(r"\s+", " ", file_text)[:300])
    lines.append("\n（当前未连接生成模型，以上为检索摘要；启动本地模型后会自动改写为完整回答。）")
    return "\n".join(lines)


def api_intent(handler, payload):
    """调试/演示接口：只做意图识别，可选顺带预览联网结果"""
    user = current_user(handler)
    if not user:
        return handler.send_json({"ok": False, "error": "未登录"}, 401)
    query = str(payload.get("query", "")).strip()
    if not query:
        return handler.send_json({"ok": False, "error": "query 不能为空"}, 400)
    r = intent.classify(query)
    body = {"ok": True, **r, "intent_label": intent.INTENT_LABEL.get(r["intent"], r["intent"])}
    if payload.get("preview") and r["intent"] == "web":
        wres = websearch.search(query, top_k=3)
        body["web_preview"] = {"provider": wres["provider"], "elapsed": wres["elapsed"],
                               "results": wres["results"]}
    handler.send_json(body)


def api_websearch(handler, payload):
    """调试接口：直接看网络搜索模块返回了什么"""
    user = current_user(handler)
    if not user:
        return handler.send_json({"ok": False, "error": "未登录"}, 401)
    query = str(payload.get("query", "")).strip()
    if not query:
        return handler.send_json({"ok": False, "error": "query 不能为空"}, 400)
    wres = websearch.search(query, top_k=int(payload.get("top_k", 5)))
    handler.send_json({"ok": wres["ok"], **wres})


def api_delete_session(handler, sid):
    user = current_user(handler)
    if not user:
        return handler.send_json({"ok": False, "error": "未登录"}, 401)
    with _db_lock, db() as conn:
        if not session_belongs_to(conn, sid, user):
            return handler.send_json({"ok": False, "error": "会话不存在"}, 404)
        files = conn.execute("SELECT stored_path FROM files WHERE session_id=?", (sid,)).fetchall()
        conn.execute("DELETE FROM messages WHERE session_id=?", (sid,))
        conn.execute("DELETE FROM files WHERE session_id=?", (sid,))
        conn.execute("DELETE FROM sessions WHERE id=?", (sid,))
    for f in files:
        try:
            os.remove(f["stored_path"])
        except OSError:
            pass
    # 删除后重新顺延编号：会话2 → 会话1，会话3 → 会话2 …
    with _db_lock, db() as conn:
        uid = conn.execute("SELECT id FROM users WHERE username=?", (user,)).fetchone()["id"]
        rows = conn.execute("SELECT id FROM sessions WHERE user_id=? ORDER BY id", (uid,)).fetchall()
        for idx, r in enumerate(rows, start=1):
            conn.execute("UPDATE sessions SET title=? WHERE id=?", (f"会话{idx}", r["id"]))
    handler.send_json({"ok": True, "deleted": sid})


def api_memory(handler, sid):
    """阶段四 · 模块1 调试接口：看这个会话/账号记住了什么"""
    user = current_user(handler)
    if not user:
        return handler.send_json({"ok": False, "error": "未登录"}, 401)
    with _db_lock, db() as conn:
        if not session_belongs_to(conn, sid, user):
            return handler.send_json({"ok": False, "error": "会话不存在"}, 404)
        uid = conn.execute("SELECT id FROM users WHERE username=?", (user,)).fetchone()["id"]
        data = memory.describe(conn, uid, sid)
    handler.send_json({"ok": True, **data})


def api_route(handler, payload):
    """阶段四 · 模块2 调试接口：只看预处理/复杂度判断/计划，不执行"""
    user = current_user(handler)
    if not user:
        return handler.send_json({"ok": False, "error": "未登录"}, 401)
    query = str(payload.get("query", "")).strip()
    if not query:
        return handler.send_json({"ok": False, "error": "query 不能为空"}, 400)
    analyze = router.analyze(query)
    rt = router.route(query, None, has_file=bool(payload.get("has_file")))
    handler.send_json({"ok": True, **rt, "analyze": {k: analyze[k] for k in ("clauses", "intents", "level", "reasons")}})


def api_demo_login(handler):
    """演示/截图用：带 ?user= 直接建立会话并跳回首页（等价于免密登录）"""
    from urllib.parse import parse_qs
    qs = parse_qs(urlparse(handler.path).query)
    username = (qs.get("user") or ["demo"])[0].strip() or "demo"
    token = uuid.uuid4().hex
    _tokens[token] = username
    with _db_lock, db() as conn:
        ensure_user(conn, username)
    handler.send_response(302)
    handler.send_header("Location", "/")
    handler.send_header("Set-Cookie", f"sid={token}; Path=/; Max-Age=86400; SameSite=Lax")
    handler.end_headers()


def api_upload(handler, sid, payload):
    user = current_user(handler)
    if not user:
        return handler.send_json({"ok": False, "error": "未登录"}, 401)
    filename = str(payload.get("filename", "")).strip()
    b64 = payload.get("data", "")
    if not filename or not b64:
        return handler.send_json({"ok": False, "error": "缺少文件数据"}, 400)
    ext = os.path.splitext(filename)[1].lower()
    if ext not in ALLOWED_EXT:
        return handler.send_json({"ok": False, "error": f"不支持的文件类型：{ext}"}, 400)
    try:
        raw = base64.b64decode(b64)
    except Exception:
        return handler.send_json({"ok": False, "error": "文件解码失败"}, 400)
    if len(raw) > MAX_UPLOAD:
        return handler.send_json({"ok": False, "error": "文件超过 32MB 限制"}, 400)

    safe_name = re.sub(r"[^\w\u4e00-\u9fa5.\-]+", "_", filename)
    ts = now_str()
    with _db_lock, db() as conn:
        if not session_belongs_to(conn, sid, user):
            return handler.send_json({"ok": False, "error": "会话不存在"}, 404)

    stored = UPLOAD_DIR / f"{datetime.now().strftime('%Y%m%d%H%M%S')}_{safe_name}"
    stored.write_bytes(raw)

    with _db_lock, db() as conn:
        conn.execute(
            "INSERT INTO files (session_id, filename, stored_path, size, created_at) VALUES (?,?,?,?,?)",
            (sid, filename, str(stored), len(raw), ts),
        )

    # 文件解析模块：解析后写入 files.text，发送消息时自动注入 prompt
    parsed, parse_error = None, None
    try:
        parsed = rag.extract_text(str(stored))
    except Exception as e:
        parse_error = str(e)

    with _db_lock, db() as conn:
        conn.execute(
            "UPDATE files SET text=? WHERE stored_path=? AND session_id=?",
            (parsed, str(stored), sid),
        )

    handler.send_json({
        "ok": True,
        "filename": filename,
        "size": len(raw),
        "chars": len(parsed) if parsed else 0,
        "parse_error": parse_error,
    })


# ------------------------------------------------------------------ 知识库
def api_kb_list(handler):
    user = current_user(handler)
    if not user:
        return handler.send_json({"ok": False, "error": "未登录"}, 401)
    with _db_lock, db() as conn:
        docs = conn.execute(
            "SELECT id, filename, chars, chunk_count, created_at FROM kb_docs "
            "WHERE user_id=? ORDER BY id",
            (KB_SHARED_UID,),
        ).fetchall()
        chunks = conn.execute(
            "SELECT COUNT(*) c FROM kb_chunks WHERE user_id=?", (KB_SHARED_UID,)
        ).fetchone()["c"]
    handler.send_json({
        "ok": True,
        "docs": [dict(d) for d in docs],
        "chunk_total": chunks,
        "llm_ready": llm.available(),
        "can_manage": is_admin(user),
    })


def api_kb_upload(handler, payload):
    """知识库上传：解析 → 切片 → 词频入库（RAG 预处理全流程）"""
    user = current_user(handler)
    if not user:
        return handler.send_json({"ok": False, "error": "未登录"}, 401)
    filename = str(payload.get("filename", "")).strip()
    b64 = payload.get("data", "")
    if not filename or not b64:
        return handler.send_json({"ok": False, "error": "缺少文件数据"}, 400)
    ext = os.path.splitext(filename)[1].lower()
    if ext not in ALLOWED_EXT:
        return handler.send_json({"ok": False, "error": f"不支持的文件类型：{ext}"}, 400)
    try:
        raw = base64.b64decode(b64)
    except Exception:
        return handler.send_json({"ok": False, "error": "文件解码失败"}, 400)
    if len(raw) > MAX_UPLOAD:
        return handler.send_json({"ok": False, "error": "文件超过 32MB 限制"}, 400)

    safe_name = re.sub(r"[^\w\u4e00-\u9fa5.\-]+", "_", filename)
    stored = UPLOAD_DIR / f"kb_{datetime.now().strftime('%Y%m%d%H%M%S')}_{safe_name}"
    stored.write_bytes(raw)

    try:
        text = rag.extract_text(str(stored))
    except Exception as e:
        return handler.send_json({"ok": False, "error": f"解析失败：{e}"}, 400)

    with _db_lock, db() as conn:
        uid = conn.execute("SELECT id FROM users WHERE username=?", (user,)).fetchone()["id"]
        try:
            doc_id, chars, chunks = rag.index_document(conn, KB_SHARED_UID, filename, text, now_str())
        except Exception as e:
            return handler.send_json({"ok": False, "error": f"入库失败：{e}"}, 400)
    handler.send_json({
        "ok": True,
        "doc": {"id": doc_id, "filename": filename, "chars": chars, "chunk_count": chunks},
    })


def api_kb_delete(handler, doc_id):
    user = current_user(handler)
    if not user:
        return handler.send_json({"ok": False, "error": "未登录"}, 401)
    if not is_admin(user):
        return handler.send_json({"ok": False, "error": "只有管理员可以移除知识库资料"}, 403)
    with _db_lock, db() as conn:
        uid = conn.execute("SELECT id FROM users WHERE username=?", (user,)).fetchone()["id"]
        row = conn.execute(
            "SELECT id FROM kb_docs WHERE id=? AND user_id=?", (doc_id, KB_SHARED_UID)
        ).fetchone()
        if not row:
            return handler.send_json({"ok": False, "error": "文档不存在"}, 404)
        conn.execute("DELETE FROM kb_chunks WHERE doc_id=?", (doc_id,))
        conn.execute("DELETE FROM kb_docs WHERE id=?", (doc_id,))
    handler.send_json({"ok": True, "deleted": doc_id})


def api_kb_search(handler, payload):
    """供调试/演示：只做相似度检索，不生成"""
    user = current_user(handler)
    if not user:
        return handler.send_json({"ok": False, "error": "未登录"}, 401)
    query = str(payload.get("query", "")).strip()
    if not query:
        return handler.send_json({"ok": False, "error": "query 不能为空"}, 400)
    top_k = int(payload.get("top_k", 5))
    with _db_lock, db() as conn:
        results = rag.search(conn, KB_SHARED_UID, query, top_k=top_k)
    handler.send_json({"ok": True, "results": results})


# ------------------------------------------------------------------ HTTP
class Handler(BaseHTTPRequestHandler):
    server_version = "AIEngineerMentor/1.0"

    def log_message(self, fmt, *args):
        print("[%s] %s" % (datetime.now().strftime("%H:%M:%S"), fmt % args))

    # ---- 工具方法
    def cookie(self, name):
        raw = self.headers.get("Cookie", "")
        for part in raw.split(";"):
            if "=" in part:
                k, v = part.strip().split("=", 1)
                if k == name:
                    return v
        return None

    def send_json(self, obj, status=200, extra_headers=None):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        for k, v in (extra_headers or []):
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def read_json(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except Exception:
            return {}

    def send_static(self, rel):
        path = (STATIC / rel).resolve()
        if not str(path).startswith(str(STATIC.resolve())) or not path.is_file():
            return self.send_error(404)
        ctype = {
            ".html": "text/html; charset=utf-8",
            ".css": "text/css; charset=utf-8",
            ".js": "application/javascript; charset=utf-8",
            ".png": "image/png",
            ".svg": "image/svg+xml",
            ".ico": "image/x-icon",
        }.get(path.suffix.lower(), "application/octet-stream")
        data = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    # ---- 路由
    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/":
            return self.send_static("index.html")
        if path.startswith("/static/"):
            return self.send_static(path[len("/static/"):])
        if path == "/api/me":
            return api_me(self)
        if path == "/api/sessions":
            return api_sessions(self)
        if path == "/api/kb":
            return api_kb_list(self)
        m = re.match(r"^/api/sessions/(\d+)/messages$", path)
        if m:
            return api_messages(self, int(m.group(1)))
        if path == "/api/health":
            return self.send_json({"ok": True, "time": now_str()})
        if path == "/api/demo-login":
            return api_demo_login(self)
        m = re.match(r"^/api/sessions/(\d+)/memory$", path)
        if m:
            return api_memory(self, int(m.group(1)))
        self.send_error(404)

    def do_DELETE(self):
        path = urlparse(self.path).path
        m = re.match(r"^/api/sessions/(\d+)$", path)
        if m:
            return api_delete_session(self, int(m.group(1)))
        m = re.match(r"^/api/kb/docs/(\d+)$", path)
        if m:
            return api_kb_delete(self, int(m.group(1)))
        self.send_error(404)

    def do_POST(self):
        path = urlparse(self.path).path
        payload = self.read_json()
        if path == "/api/login":
            return api_login(self, payload)
        if path == "/api/logout":
            return api_logout(self, payload)
        if path == "/api/sessions":
            return api_create_session(self)
        if path == "/api/kb/upload":
            return api_kb_upload(self, payload)
        if path == "/api/kb/search":
            return api_kb_search(self, payload)
        if path == "/api/intent":
            return api_intent(self, payload)
        if path == "/api/web/search":
            return api_websearch(self, payload)
        if path == "/api/route":
            return api_route(self, payload)
        m = re.match(r"^/api/sessions/(\d+)/messages$", path)
        if m:
            return api_send_message(self, int(m.group(1)), payload)
        m = re.match(r"^/api/sessions/(\d+)/upload$", path)
        if m:
            return api_upload(self, int(m.group(1)), payload)
        self.send_error(404)


def main():
    init_db()
    host, port = "127.0.0.1", 8848
    server = ThreadingHTTPServer((host, port), Handler)
    print(f"AI Engineer Mentor 已启动： http://{host}:{port}")
    print("按 Ctrl+C 停止")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")


if __name__ == "__main__":
    main()
