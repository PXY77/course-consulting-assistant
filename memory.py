# -*- coding: utf-8 -*-
"""
阶段四 · 模块1：对话历史管理与上下文记忆

解决的问题：用户连续提问时，系统不能每次都像第一次见到用户。
本模块分三层：

1. 短时记忆（working memory）——最近若干轮原文对话，由 app 传入 llm；
2. 会话记忆（session memory）——把本会话讨论过的主题压成一句摘要 + 主题词，
   存入 session_memory，超长会话不必每次塞满上下文；
3. 长期记忆（long-term memory）——从用户自述里抽取稳定事实（姓名/城市/目标/进度/偏好），
   存入 user_memory，跨会话可用。

另外提供指代消解：用户说「它 / 这个 / 上面那个 / 第一个」时，用记忆里的主题词把句子补全，
避免检索 query 里只有一个代词。

全部为规则实现，不依赖生成模型，可离线运行、可解释。
"""

import re
from datetime import datetime

SCHEMA = """
CREATE TABLE IF NOT EXISTS session_memory (
    session_id INTEGER PRIMARY KEY,
    summary TEXT,
    topics TEXT,
    msg_count INTEGER DEFAULT 0,
    updated_at TEXT
);
CREATE TABLE IF NOT EXISTS user_memory (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    key TEXT NOT NULL,
    value TEXT NOT NULL,
    source TEXT,
    updated_at TEXT,
    UNIQUE(user_id, key)
);
"""

FACT_LABEL = {
    "name": "称呼",
    "city": "所在城市",
    "goal": "学习/职业目标",
    "stage": "学习进度",
    "background": "背景",
    "preference": "偏好",
}

# 从用户自述里抽取稳定事实；只用保守的模式，宁可少记也不要记错
FACT_RULES = [
    ("name", r"我(?:叫|是)\s*([\u4e00-\u9fa5A-Za-z]{2,8})(?=[，。,.！!？?\s]|$)"),
    ("city", r"我(?:在|住在|人在|来自)\s*([\u4e00-\u9fa5]{2,6}?)(?:上班|工作|读书|学习|生活|做|是|这边|$|[，。,.！!？?])"),
    ("stage", r"阶段\s*([一二三四五1-5])\s*(?:的)?(?:任务|作业|进度|学完|做完|在学)?"),
    ("goal", r"(?:我)?(?:想|打算|准备|计划)\s*(?:要|做|转|学)?\s*([^，。,.！!？?\n]{2,18})"),
    ("background", r"我(?:是|做过|干了?)\s*([^，。,.！!？?\n]{1,10}?)(?:工程师|开发|程序员|学生|老师|运营|产品经理|数据分析)"),
    ("preference", r"我(?:比较|更|特别)?(?:喜欢|偏好|习惯|希望)\s*([^，。,.！!？?\n]{2,18})"),
]

# 主题词表：命中即认为本会话讨论过该主题（够用且稳定，不做通用分词）
TOPIC_LEXICON = [
    "RAG", "检索增强", "向量", "embedding", "切片", "索引", "召回", "重排",
    "Agent", "智能体", "工具调用", "ReAct", "记忆", "多智能体", "规划",
    "意图识别", "网络搜索", "知识库", "框架", "LangChain", "LlamaIndex", "Dify",
    "微调", "LoRA", "SFT", "量化", "部署", "vLLM", "llama.cpp", "prompt", "提示词",
    "上下文", "评测", "准确率", "客服", "电商", "课程", "阶段", "项目", "验收",
    "文件", "文档", "天气", "股价", "行情", "运势", "新闻",
]

REF_PATTERN = r"(它|他|她|这个|那个|这份|那份|该|上面|刚才|前面|第一个|上一个|这个文件|这个文档)"


def init_schema(conn):
    conn.executescript(SCHEMA)


def _now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


# ---------------------------------------------------------------- 长期记忆
def capture_facts(conn, uid, text):
    """从一句话里抽取稳定事实并写库，返回本次新增/更新的条目（用于前端提示）"""
    found = []
    for key, pattern in FACT_RULES:
        m = re.search(pattern, text)
        if not m:
            continue
        value = m.group(1).strip(" 　")
        if not value or len(value) < 2:
            continue
        if key == "stage":
            value = f"阶段{value}"
        value = re.sub(r"^(做|转|学|从事)", "", value).strip() or value
        row = conn.execute(
            "SELECT id, value FROM user_memory WHERE user_id=? AND key=?", (uid, key)
        ).fetchone()
        if row and row["value"] == value:
            continue
        if row:
            conn.execute(
                "UPDATE user_memory SET value=?, source=?, updated_at=? WHERE id=?",
                (value, text[:80], _now(), row["id"]),
            )
        else:
            conn.execute(
                "INSERT INTO user_memory (user_id, key, value, source, updated_at) VALUES (?,?,?,?,?)",
                (uid, key, value, text[:80], _now()),
            )
        found.append({"key": key, "label": FACT_LABEL.get(key, key), "value": value})
    return found


def user_facts(conn, uid):
    rows = conn.execute(
        "SELECT key, value, updated_at FROM user_memory WHERE user_id=? ORDER BY id", (uid,)
    ).fetchall()
    return [{"key": r["key"], "label": FACT_LABEL.get(r["key"], r["key"]),
             "value": r["value"], "updated_at": r["updated_at"]} for r in rows]


# ---------------------------------------------------------------- 会话记忆
def topics_of(texts):
    joined = " ".join(texts).lower()
    hits = []
    for w in TOPIC_LEXICON:
        if w.lower() in joined and w not in hits:
            hits.append(w)
    return hits[:6]


def update_summary(conn, sid, gap=1):
    """每聊 gap 轮刷新一次会话摘要（抽句式，不调用模型）"""
    rows = conn.execute(
        "SELECT role, content FROM messages WHERE session_id=? ORDER BY id DESC LIMIT 24", (sid,)
    ).fetchall()
    msgs = list(reversed(rows))
    users = [m["content"].strip() for m in msgs if m["role"] == "user" and m["content"].strip()]
    if not users:
        return None
    count = conn.execute(
        "SELECT COUNT(*) c FROM messages WHERE session_id=? AND role='user'", (sid,)
    ).fetchone()["c"]
    row = conn.execute("SELECT msg_count FROM session_memory WHERE session_id=?", (sid,)).fetchone()
    if row and count - (row["msg_count"] or 0) < gap:
        return None
    topics = topics_of(users[-6:])
    # 摘要：取最近几条用户提问的首句，压到 160 字内
    picked = []
    for q in users[-4:]:
        head = re.split(r"[，,。？?！!；;]", q)[0].strip()
        if head and head not in picked:
            picked.append(head)
    summary = "、".join(picked)[:160]
    conn.execute(
        "INSERT INTO session_memory (session_id, summary, topics, msg_count, updated_at) "
        "VALUES (?,?,?,?,?) ON CONFLICT(session_id) DO UPDATE SET "
        "summary=excluded.summary, topics=excluded.topics, msg_count=excluded.msg_count, updated_at=excluded.updated_at",
        (sid, summary, ",".join(topics), count, _now()),
    )
    return {"summary": summary, "topics": topics, "turns": count}


def session_memory(conn, sid):
    row = conn.execute(
        "SELECT summary, topics, msg_count, updated_at FROM session_memory WHERE session_id=?", (sid,)
    ).fetchone()
    if not row:
        return {"summary": "", "topics": [], "turns": 0, "updated_at": None}
    return {"summary": row["summary"] or "", "topics": (row["topics"] or "").split(",") if row["topics"] else [],
            "turns": row["msg_count"] or 0, "updated_at": row["updated_at"]}


# ---------------------------------------------------------------- 指代消解
def last_topic(history, smem=None):
    """从最近一轮用户提问里取主题词，用于把「它/这个」补全"""
    if smem and smem.get("topics"):
        return smem["topics"][0]
    for m in reversed(history or []):
        t = topics_of([m["content"]])
        if t:
            return t[0]
    return ""


def resolve_reference(text, history, smem=None):
    """把带指代的短句补成完整 query，返回 (query, 说明)"""
    if not re.search(REF_PATTERN, text):
        return text, None
    topic = last_topic(history, smem)
    if not topic:
        return text, None
    # 「它/这个」-> 主题词；其余指代词直接删掉再补主题
    q = re.sub(REF_PATTERN, topic, text, count=1)
    if topic not in q:
        q = f"{topic} {q}"
    return q, f"指代消解：{text} → {q}"


# ---------------------------------------------------------------- 注入
def build_block(facts, smem, extra=None):
    """把记忆压成一段可注入 prompt 的文字"""
    parts = []
    if facts:
        parts.append("【用户已知信息】" + "；".join(f"{f['label']}：{f['value']}" for f in facts[:6]))
    if smem and smem.get("summary"):
        parts.append(f"【本会话已聊过】{smem['summary']}")
    if extra:
        parts.append(extra)
    return "\n".join(parts)


def describe(conn, uid, sid):
    """给接口/前端用：一次性返回三层记忆"""
    facts = user_facts(conn, uid)
    smem = session_memory(conn, sid)
    recent = conn.execute(
        "SELECT role, content, created_at FROM messages WHERE session_id=? ORDER BY id DESC LIMIT 6", (sid,)
    ).fetchall()
    recent = [dict(r) for r in reversed(recent)]
    return {
        "facts": facts,
        "session": smem,
        "recent": recent,
        "working_turns": min(len(recent), 6),
    }


def ack_text(new_facts):
    """刚记住用户自述时的确认话术（不再去知识库检索一段代码回来）"""
    items = "、".join(f"{f['label']}：{f['value']}" for f in new_facts)
    return (f"好，记下了——{items}。后面回答我会带上这个背景，不用再重复介绍。\n\n"
            "想先从哪儿开始？学习路线（从 RAG 到 Agent 的先后顺序）、项目实践（怎么把课上的东西做成作品），"
            "还是面试准备（怎么讲清楚自己做过的模块）？")
