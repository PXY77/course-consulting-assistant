# -*- coding: utf-8 -*-
"""
阶段三 · 意图识别模块

把用户提问分成 4 类，供上层路由选择工具：
    web   —— 需要实时联网信息（新闻、价格、天气、版本更新、赛事…）
    file  —— 针对本会话刚上传文件的内容提问
    chat  —— 寒暄/闲聊/功能介绍，不需要检索任何工具
    rag   —— 默认：课程与项目知识问题，走本地知识库检索

实现方式是「规则打分」：每一类维护一组带权关键词/正则，命中即累加得分，
取最高分作为意图；同时输出置信度与命中依据，便于演示和调试。
规则法不依赖生成模型，响应稳定、可解释，也不受本地模型是否启动影响。
"""

import re
import unicodedata
from typing import Dict, List, Tuple

INTENTS = ("web", "file", "chat", "rag")

# ---------------------------------------------------------------- 归一化
_FW = {ord(c): ord(c) - 0xFEE0 for c in "０１２３４５６７８９ａｂｃｄｅｆｇｈｉｊｋｌｍｎｏｐｑｒｓｔｕｖｗｘｙｚＡＢＣＤＥＦＧＨＩＪＫＬＭＮＯＰＱＲＳＴＵＶＷＸＹＺ"}


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text or "").translate(_FW)
    text = text.lower()
    text = re.sub(r"\s+", " ", text).strip()
    return text


# ---------------------------------------------------------------- 词表
# (正则, 权重, 说明)
WEB_RULES = [
    (r"(搜一下|搜一搜|搜索|查一下|查查|帮我查|查询一下|上网|联网|网上搜|google|百度一下|bing)", 2.6, "搜索动作"),
    (r"(今天|今日|现在|目前|当前|最新|最近|近期|实时|刚刚|本周|这周|本月|今年|昨天|昨晚|明天|刚才|今夜)", 1.1, "时间敏感词"),
    (r"(新闻|快讯|头条|热搜|动态|发布会|官宣|公告|政策|法规|新规|补贴|降价|涨价)", 2.2, "时效信息"),
    (r"(天气|气温|下雨|台风|空气质量|温度)", 1.6, "天气"),
    (r"(汇率|股价|股票|基金|大盘|指数|金价|油价|比特币|btc|纳指|标普|涨了|跌了|行情|市值|财报|开盘|收盘|走势|涨停|跌停|成交额|销量|销售额|gmv)", 2.0, "行情"),
    (r"(运势|星座|星盘|黄历|老黄历|吉日|八字|风水|宜忌|抽签|塔罗|择日|择吉|适合.{0,4}(搬家|入宅|动土|开业|嫁娶|领证|签约|签合同|出行|面试|办酒))", 1.8, "运势/黄历"),
    (r"(比分|赛果|赛况|联赛|欧冠|世界杯|nba|中超|季后赛|夺冠|谁赢了)", 1.8, "赛事"),
    (r"(上映|票房|档期|开播|定档|新剧|新番)", 1.6, "影讯"),
    (r"(多少钱|售价|价格是多少|单价|报价)", 1.2, "价格询问"),
    (r"(热不热|冷不冷|多少度|几度|下不下雨)", 1.6, "天气体感"),
    (r"(招聘|岗位|职位|招聘信息|面试题)", 1.4, "招聘"),
    (r"(版本号|新版本|更新到|发布了吗|上线了吗|出了吗|发版|v\d+\.\d+)", 1.6, "版本动态"),
    (r"(arxiv|论文|paper|期刊|会议录用)", 1.1, "学术动态"),
    (r"(https?://|www\.|\.com|\.cn|\.ai)", 1.4, "网址"),
    (r"(openai|anthropic|google|微软|阿里|字节|deepseek|meta|英伟达|nvidia)\s*(发布|推出|官宣|融资|裁员|股价)", 1.8, "公司动态"),
    (r"(几点了|现在几点|现在几号|今天几号|今天几月几号|现在几月|今天星期几|现在是几月)", 2.2, "实时时间"),
    (r"(票价|机票|车票|高铁票|门票|几点开始|营业时间)", 2.2, "出行/票价"),
    (r"(谁|哪一年|多少人|什么时候|在哪|哪个国家|排名第几|第几名)", 0.9, "外部事实疑问"),
    (r"(天气|股价|汇率|新闻).*(吗|呢|怎么样|\?)", 0.8, "外部事实追问"),
]

FILE_RULES = [
    (r"(上传|传上来|传过|传了).{0,3}(文件|文档|附件|表格|ppt|pdf|word|docx|excel|csv|笔记|资料|材料|简历)", 3.4, "引用上传文件"),
    (r"(上传|传的|传上来)\s*(的)?\s*(文件|文档|附件|表格|ppt|pdf|word|docx|excel|csv|笔记|资料|材料|简历)", 2.0, "指向上传文件"),
    (r"(这份|这个)\s*(word|docx|pdf|文档|文件|表格|ppt|excel|csv|笔记|资料|材料|附件|简历)", 2.4, "指向文件内容"),
    (r"(文件|文档|附件|表格|ppt|pdf|word|docx|excel|csv|笔记|资料|材料)\s*(里|中|里面|当中)", 2.4, "指向文件内容"),
    (r"(我传的|我上传的|已上传|刚传的)", 2.4, "指向上传文件"),
]

# 「文件名词 + 内容诉求」组合再补分，覆盖「这份 Word 文档的结构」这类说法
FILE_NOUN = r"(文件|文档|附件|表格|ppt|pdf|word|docx|excel|csv|笔记|资料|材料|简历|报告)"
FILE_ASK = r"(总结|概括|提炼|讲了什么|说了什么|说的什么|提到|包括|重点|要点|主要观点|主要观点|结构|字段|几列|几行|知识点|讲了几个|内容是什么|说明什么|结论|核心内容|主要内容|最后一行|最后一段|几页|多少页|多少行|总共多少)"
FILE_STRUCT = r"(第.{1,3}(部分|章|节|页)|目录|章节|页数)"

CHAT_RULES = [
    (r"^(你好|您好|hi|hello|哈喽|在吗|在不在|早上好|晚上好|早安|晚安|早|嗨)", 2.6, "寒暄"),
    (r"(谢谢|感谢|多谢|thanks|thank you|辛苦了)", 2.2, "致谢"),
    (r"^(再见|拜拜|bye|下次聊|晚安)$", 2.2, "告别"),
    (r"(你是谁|你叫什么|你是什么|你能做什么|你会什么|有什么功能|功能有哪些|有哪些功能|怎么用|使用说明|帮助|help|你能帮我什么)", 2.2, "身份/能力"),
    (r"(哈哈|嘿嘿|呵呵|笑死|太棒了|厉害|真棒|牛|赞)", 1.8, "闲聊情绪"),
    (r"(陪我聊|聊两句|聊一会|聊聊天|无聊|在干嘛|讲个笑话|说个笑话)", 2.0, "闲聊"),
    (r"(测试|测一下|试试看|能不能用|好用吗)", 1.8, "测试"),
    (r"^(好的|收到|明白了|明白|了解|ok|嗯|哦|行)([，,。!！~ ]|$)", 1.6, "确认"),
]

RAG_RULES = [
    (r"(课程|阶段|第.阶段|任务|作业|项目|验收|考核|要求|规划|路线|大纲|课时|上课|报名|学费|讲师|作业提交)", 2.2, "课程相关"),
    (r"(pbl|ai engineer mentor|学习|知识点|教程|笔记|教材|资料|文档里|课件)", 1.6, "学习资料"),
    (r"(rag|检索增强|向量|embedding|切片|chunk|索引|召回|rerank|重排|知识库)", 2.0, "RAG 技术"),
    (r"(agent|智能体|工具调用|tool|规划|plan|react|反思|reflection|记忆|memory|多智能体)", 1.7, "Agent 技术"),
    (r"(langchain|llama\s?index|autogen|crewai|dify|lazyllm|langgraph|框架|组件)", 1.8, "框架"),
    (r"(prompt|提示词|微调|lora|sft|finetune|量化|部署|推理|vllm|llama\.cpp|transformer|token|上下文窗口)", 1.8, "大模型技术"),
    (r"(意图识别|网络搜索|搜索模块|api|接口|函数|代码|报错|bug|调试|实现|原理|区别|对比|怎么做|为什么|如何)", 1.3, "技术问题"),
    (r"(客服|电商|咨询|问答|业务|场景|案例|指标|准确率|评测|评估)", 1.2, "业务场景"),
]

RAG_BASE = 1.0  # 没有明显特征时的默认倾向

# 「接着说」类短句：不算闲聊，要沿用上一轮链路（继续/详细说说/再展开）
CONTINUE_WORDS = r"(继续|接着|再讲|再说|往下|然后呢|还有呢|详细|细一点|展开|多说)"


def _score(text: str, rules) -> Tuple[float, List[str]]:
    total, hits = 0.0, []
    for pattern, weight, label in rules:
        if re.search(pattern, text):
            total += weight
            hits.append(label)
    return total, hits


def classify(query: str, history: List[Dict[str, str]] | None = None) -> Dict:
    """返回 {intent, confidence, scores, reasons, method}"""
    text = normalize(query)
    if not text:
        return {"intent": "rag", "confidence": 0.5, "scores": {}, "reasons": [], "method": "rule"}

    web, web_hits = _score(text, WEB_RULES)
    file, file_hits = _score(text, FILE_RULES)
    if re.search(FILE_NOUN, text) and (re.search(FILE_ASK, text) or re.search(FILE_STRUCT, text)):
        file = max(file + 1.2, 2.6)
        file_hits.append("文件内容诉求")
    # 明确要看「新闻/动态/快讯」时，联网诉求压过技术词（「Agent 框架的新闻」应联网而不是查知识库）
    if re.search(r"(新闻|快讯|动态|头条|热搜|发布会|官宣|公告)", text):
        web += 1.5
        web_hits.append("时效信息诉求")
    # 「最近还有什么新变化 / 最新进展」问的是外部世界的更新，不是课程笔记里的内容
    if re.search(r"(最近|最新|现在|今年).{0,6}(新变化|新进展|有什么新的?|更新|新功能|变化|发展)", text):
        web += 2.2
        web_hits.append("时效信息诉求（问最新变化）")
    # 就业/招聘/薪资/行业现状这类问题，答案在外部世界而不在课程笔记里，必须联网
    # （「现在ai大模型工程师就业环境怎么样」曾被判成 rag，捞回一堆意图识别的代码）
    if re.search(r"(就业|招聘|求职|面试机会|薪资|薪酬|待遇|岗位|行情|前景|趋势|现状|人才缺口|内卷)", text) \
            and not re.search(r"(这份文件|我上传|文档里|资料里)", text):
        web += 2.4
        web_hits.append("外部现实诉求（就业/行情）")
    chat, chat_hits = _score(text, CHAT_RULES)
    rag, rag_hits = _score(text, RAG_RULES)

    # 日常问候式短句：「今天逗逗怎么样」「最近还好吗」——没有技术/文件词、也没有强时效词，
    # 属于闲聊，不该去翻知识库（曾把这类问题判成 rag，答出一堆意图识别的代码片段）
    if (not rag_hits and not file_hits and web < 2.0 and len(text) <= 10
            and re.search(r"(怎么样|咋样|还好吗|好吗|好吃吗|好看吗)(吗|呢|啊)?[？?！!。]*$", text)):
        chat = max(chat + 0.8, 2.4)
        chat_hits.append("日常问候")

    # 上下文：上一轮是联网/文件问答时，本轮的极短追问要跟着走同一条链路
    prev = None
    if history and chat < 1.5:
        last_user = next((m["content"] for m in reversed(history) if m.get("role") == "user"), "")
        if last_user:
            prev = classify(last_user, None)
    if prev and prev["intent"] in ("web", "file") and prev["scores"].get("chat", 0) < 2.0:
        if len(text) <= 6 and not rag_hits and not web_hits and not file_hits:
            return {"intent": prev["intent"], "confidence": 0.7,
                    "scores": {"web": web, "file": file, "chat": chat, "rag": rag},
                    "reasons": [f"沿用上一轮意图（{prev['intent']}）"], "method": "rule+context"}
        # 「那明天呢」「再查一下」这类只带时间/动作词的追问
        if (prev["intent"] == "web" and len(text) <= 10 and web_hits
                and not rag_hits and not file_hits):
            web = max(web, 2.4)
            scores_ctx = {"web": round(web, 2), "file": round(file, 2), "chat": round(chat, 2), "rag": round(rag, 2)}
            return {"intent": "web", "confidence": 0.72, "scores": scores_ctx,
                    "reasons": web_hits + ["沿用上一轮联网追问"], "method": "rule+context"}

    # 疑问句对知识库更友好：以「怎么/为什么/如何/是什么/区别」开头且无时效词 → 偏向 rag
    if re.search(r"(怎么|怎样|如何|为什么|是什么|区别|对比|原理|流程|步骤)", text) and not web_hits:
        rag += 0.6

    rag += RAG_BASE

    # 短句且无任何技术词 → chat 兜底（"今天好累"这类）；但「继续/详细说说」是对上一轮追问，不算闲聊
    if (len(text) <= 8 and not (rag_hits or file_hits) and web < 2.0
            and not re.search(CONTINUE_WORDS, text)):
        chat = max(chat + 0.8, 2.0)

    scores = {"web": round(web, 2), "file": round(file, 2), "chat": round(chat, 2), "rag": round(rag, 2)}

    # 判定顺序：明确的文件/闲聊信号优先，其次是联网，最后默认 rag
    if file >= 2.4 and file >= web:
        intent, margin = "file", file - max(web, chat, rag)
    elif chat >= 2.0 and chat >= rag and chat >= web:
        intent, margin = "chat", chat - max(web, rag)
    elif web >= 2.0 and web > rag:
        intent, margin = "web", web - rag
    else:
        intent, margin = "rag", rag - max(web, chat, file)

    # 置信度：margin 越大越自信，映射到 0.5~0.99
    confidence = 0.55 + min(0.44, margin * 0.16)
    reasons = (web_hits if intent == "web" else file_hits if intent == "file"
               else chat_hits if intent == "chat" else rag_hits) or ["默认知识库问答"]
    return {
        "intent": intent,
        "confidence": round(confidence, 3),
        "scores": scores,
        "reasons": reasons,
        "method": "rule",
    }


INTENT_LABEL = {
    "rag": "知识库问答",
    "web": "网络检索",
    "file": "上传文件问答",
    "chat": "闲聊/无需工具",
}







