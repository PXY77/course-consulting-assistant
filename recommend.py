# -*- coding: utf-8 -*-
"""
阶段四 · 模块3：后续问题推荐（非必做，已实现）

回答完之后给 3 条「下一步可以问什么」，点一下就能接着问。
做法是模板 + 抽取问题主体词：不调用模型，不额外花钱，也不会推荐跟本题无关的空话。
"""

import re

STOP = {
    "今天", "今日", "现在", "目前", "最新", "最近", "有什么", "什么", "怎么", "怎么样",
    "如何", "为什么", "多少", "一下", "帮我", "请问", "可以", "能否", "是不是", "有没有",
    "的", "了", "吗", "呢", "啊", "和", "与", "在", "是", "我", "你",
}

TEMPLATES = {
    "rag": [
        "这个知识点在项目里怎么落地？",
        "{e}有没有更容易踩坑的地方？",
        "怎么判断{e}做得好不好？",
        "阶段三/四的任务要求里对{e}是怎么说的？",
    ],
    "web": [
        "{e}最近还有什么新变化？",
        "换个来源再看看{e}？",
        "{e}有官方说明或公告吗？",
    ],
    "file": [
        "这份文件的核心结论帮我总结成三条",
        "文件里有没有提到限制条件或风险？",
        "按这份文件，我下一步应该做什么？",
    ],
    "chat": [
        "阶段四的三个模块分别要做什么？",
        "帮我查一下最近 Agent 框架的动态",
        "知识库里关于 RAG 讲了哪些内容？",
    ],
    "memory": [
        "{e}的学习路线怎么排先后？",
        "怎么把{e}这块做成一个能写进简历的项目？",
        "面试问起{e}，我该怎么讲自己的模块？",
    ],
    "multi": [
        "把第一步的结果再展开讲讲",
        "这些结论能给我出处吗？",
        "还有哪些相关的问题值得一起看？",
    ],
}


ENTITY_LEXICON = [
    "RAG", "Agent", "LangChain", "LlamaIndex", "Dify", "ReAct", "vLLM", "LoRA",
    "向量检索", "切片", "知识库", "微调", "评测", "意图识别", "网络搜索", "提示词",
    "多智能体", "上下文窗口", "向量", "embedding", "Rerank", "重排", "框架",
    "阶段四", "阶段三", "项目验收", "课程", "天气", "股价", "运势",
]


def _entity(query):
    """从问题里挑「主体词」：优先命中领域词典，其次取最长实义片段"""
    text = query or ""
    low = text.lower()
    for w in ENTITY_LEXICON:
        if w.lower() in low:
            return w
    text = re.sub(r"[^\u4e00-\u9fa5A-Za-z0-9 ]", " ", text)
    chunks = re.split(r"\s+", text)
    cand = []
    for c in chunks:
        c = c.strip()
        c = re.split(r"(做|想|要|是|的|，|,)", c)[0]
        for _ in range(4):
            c2 = re.sub(r"^(请问|帮我|麻烦|查一下|搜一下|看看|我在|我想|我|你|在|做|要|想|请|的)", "", c)
            if c2 == c:
                break
            c = c2
        if 2 <= len(c) <= 8 and c not in STOP:
            cand.append(c)
    if not cand:
        return ""
    return max(cand, key=len)


def suggest(query, intent, sources=None, limit=3, hint=""):
    """返回后续问题列表（去重、去空、去和原问题重复的）"""
    e = _entity(query)
    if hint and (not e or len(hint) > len(e)):
        e = hint
    key = "multi" if intent == "multi_step" else (intent if intent in TEMPLATES else "chat")
    out = []
    for tpl in TEMPLATES[key]:
        q = tpl.format(e=e) if "{e}" in tpl else tpl
        if not e and "{e}" in tpl:
            continue
        q = q.strip()
        norm = lambda x: re.sub(r"[\s。，,？！?！、]", "", x or "")
        if not q or norm(q) == norm(query) or norm(q) in [norm(o) for o in out]:
            continue
        out.append(q)
        if len(out) >= limit:
            break
    if len(out) < limit:  # 兜底补通用问题，保证前端总有可点的
        for q in TEMPLATES["chat"]:
            if q not in out:
                out.append(q)
            if len(out) >= limit:
                break
    return out[:limit]
