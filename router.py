# -*- coding: utf-8 -*-
"""
阶段四 · 模块2：意图引导与多轮任务路由

一条消息进来，先做预处理，再判断它属于哪种处理方式：

    answer  —— 单一意图、信息完整，直接进对应链路（阶段三的四条链路不变）
    plan    —— 一句话里包含多件事（「查一下阶段三要求，再帮我查最新的 Agent 框架新闻」）
               先拆成步骤、每步标注工具，再逐条执行、最后合并成一份回答
    clarify —— 意图不明或缺少关键信息（只说「帮我查一下」），先反问把话问清楚，不瞎猜

多轮方面：clauses 会带上会话记忆里的主题词做补全，「继续 / 然后呢 / 详细说说」这类追问
沿用上一轮的任务与链路，不会重新起一个新任务。

规则实现，不依赖模型。
"""

import re
import intent

# 分句：只切明确的连接词，避免把「再细一点」这种追问切坏
SPLIT_RE = r"(?:[，,；;。]|然后再|再帮我看|再帮我查|再查一下|再搜一下|然后|接着|另外|顺便|同时|并且|还有|之后再|再帮我)"

# 「继续上一轮任务」的追问
CONTINUE_RE = r"(继续|接着|然后呢|还有呢|下一步|下一步呢|展开|详细说说|详细讲|再详细)"

# 空槽：只有动作没有对象
ONLY_VERB_RE = r"^(?:帮我|请|麻烦)?\s*(?:查一下|查询一下|搜一下|搜一搜|搜索一下|查查|上网查|帮我查|看看)\s*(?:吧|呢|吗|一下)?\s*[？?]?$"

TOOL_NAME = {
    "rag": "知识库检索",
    "web": "联网搜索",
    "file": "读取上传文件",
    "chat": "直接回答",
}

STEP_PURPOSE = {
    "rag": "从课程知识库找依据",
    "web": "联网取实时信息",
    "file": "读本次上传的文件",
    "chat": "直接回应",
}


def split_clauses(text):
    """预处理：把一句话拆成若干子任务（至少保留原句一条）"""
    parts = [p.strip(" ，,。；;！!？?") for p in re.split(SPLIT_RE, text)]
    parts = [re.sub(r"^(?:帮我|请|麻烦|先|再)?(?:看下|看看|查一下|查查|搜一下|搜一搜|说说|讲讲|讲下|下)", "", p).strip() for p in parts]
    parts = [p for p in parts if len(p) >= 2]
    if not parts:
        parts = [text.strip()]
    # 「先做 A，再做 B，最后 C」按顺序词再切一次
    if len(parts) == 1:
        sub = re.split(r"(?:先|首先|第一步|再|第二步|然后|最后)", parts[0])
        sub = [s.strip(" ，,。") for s in sub if len(s.strip(" ，,。")) >= 3]
        if len(sub) >= 2:
            parts = sub
    return parts


def analyze(query, history=None):
    """预处理 + 复杂度判断。返回 dict(clauses, intents, level, reasons)"""
    clauses = split_clauses(query)
    infos = [intent.classify(c, None) for c in clauses]
    intents_ = [i["intent"] for i in infos]
    tooling = [i for i in intents_ if i != "chat"]
    reasons = [f"拆句得到 {len(clauses)} 段"]

    level = "simple"
    if len(clauses) >= 2 and len(set(tooling)) >= 2:
        level = "complex"
        reasons.append("多段且涉及不同工具：" + "、".join(sorted(set(tooling))))
    elif len(clauses) >= 3 and len(tooling) >= 2:
        level = "complex"
        reasons.append(f"{len(clauses)} 段任务，需要分步处理")

    return {
        "clauses": clauses,
        "intents": intents_,
        "infos": infos,
        "level": level,
        "reasons": reasons,
    }


def missing_slot(query, main_intent, has_file=False):
    """判断是否缺关键信息，缺则返回反问文本（意图引导）"""
    q = (query or "").strip()
    if main_intent == "web" and re.search(ONLY_VERB_RE, q):
        return ("想让我联网查什么？给我个具体对象更准，比如「今天成都天气」「最近 AI 新闻」"
                "「茅台股价」，我就直接去查。")
    if main_intent == "file" and not has_file:
        return ("这个问题看起来是针对上传文件的，但当前会话还没有可读的文件。"
                "先在输入框左侧点「上传」添加 pdf/docx/txt 等文件，再问我文件里的内容。")
    if len(q) <= 4 and re.search(r"(这个|那个|它|这样|那样)", q):
        return ("你指的是哪一件事？可以说一下具体主题（比如「RAG 的切片怎么定」），"
                "或者先告诉我想解决什么问题，我再往下走。")
    return None


def build_plan(clauses, intents_):
    """把子任务排成执行计划"""
    plan = []
    for idx, (c, it) in enumerate(zip(clauses, intents_), start=1):
        plan.append({
            "n": idx,
            "query": c,
            "intent": it,
            "tool": TOOL_NAME.get(it, it),
            "purpose": STEP_PURPOSE.get(it, ""),
            "status": "pending",
        })
    return plan


def route(query, history=None, has_file=False, smem=None):
    """主入口：返回 action / plan / question / intent 等"""
    a = analyze(query, history)

    # 追问：沿用上一轮任务，不当作新任务拆解
    if re.search(CONTINUE_RE, query) and len(a["clauses"]) <= 1:
        topic = (smem or {}).get("topics") or []
        return {
            "action": "answer",
            "mode": "followup",
            "level": "simple",
            "clauses": [query],
            "intent": intent.classify(query, history)["intent"],
            "reasons": ["识别为追问，沿用上一轮链路" + (f"（主题：{topic[0]}）" if topic else "")],
            "question": None,
            "plan": [],
        }

    if a["level"] == "complex":
        main = next((i for i in a["intents"] if i != "chat"), "rag")
        plan = build_plan(a["clauses"], a["intents"])
        return {
            "action": "plan",
            "mode": "multi_step",
            "level": "complex",
            "clauses": a["clauses"],
            "intent": main,
            "reasons": a["reasons"],
            "question": None,
            "plan": plan,
        }

    intr = intent.classify(query, history)
    q = missing_slot(query, intr["intent"], has_file)
    if q:
        return {
            "action": "clarify",
            "mode": "clarify",
            "level": "simple",
            "clauses": [query],
            "intent": intr["intent"],
            "confidence": intr["confidence"],
            "reasons": intr["reasons"] + ["信息不足，先反问"],
            "question": q,
            "plan": [],
        }

    # 低置信度 + 很短的句子，也先反问一句，避免乱猜
    if intr["confidence"] < 0.5 and len(query.strip()) <= 6:
        return {
            "action": "clarify",
            "mode": "clarify",
            "level": "simple",
            "clauses": [query],
            "intent": intr["intent"],
            "confidence": intr["confidence"],
            "reasons": intr["reasons"] + ["置信度过低，先反问"],
            "question": "你具体想问哪一块？可以说得再具体一点（比如课程安排、RAG 原理、某份文件的内容）。",
            "plan": [],
        }

    return {
        "action": "answer",
        "mode": "direct",
        "level": "simple",
        "clauses": [query],
        "intent": intr["intent"],
        "confidence": intr["confidence"],
        "reasons": intr["reasons"],
        "question": None,
        "plan": [],
    }


def merge_answer(question, steps):
    """没有生成模型时，把多步结果合并成一份可读回答"""
    if not steps:
        return "这次没能在任何工具里找到可用信息。"
    lines = [f"这个问题拆成 {len(steps)} 步处理，结果如下："]
    for s in steps:
        title = f"{s['n']}. {s['query']}（{s['tool']}）"
        lines.append(title)
        body = (s.get("answer") or "").strip()
        if body:
            lines.append("   " + body.replace("\n", "\n   ")[:600])
        if s.get("note"):
            lines.append("   " + s["note"])
    lines.append("（当前未连接生成模型，以上为分步结果摘要；启动模型后会自动融成一段完整回答。）")
    return "\n".join(lines)
