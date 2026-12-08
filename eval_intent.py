# -*- coding: utf-8 -*-
"""
阶段三 · 意图识别离线评测

跑法：
    python eval_intent.py            # 打印准确率、各类指标、错例
    python eval_intent.py --json     # 输出机器可读结果（供文档/CI 使用）

数据集的口径（也是产品口径）：
    rag  —— 课程/项目/知识库内的知识问题（答案应该来自本地资料）
    web  —— 需要外部世界的实时事实（天气、行情、新闻、版本、比分…）
    file —— 针对本次会话刚上传文件的内容提问
    chat —— 寒暄、致谢、功能介绍、闲聊等不需要任何检索的输入
"""

import argparse
import json
import sys
from collections import Counter, defaultdict

import intent

DATASET = [
    # ---------------- chat ----------------
    ("你好", "chat"),
    ("您好呀", "chat"),
    ("hi", "chat"),
    ("hello", "chat"),
    ("在吗", "chat"),
    ("早上好", "chat"),
    ("晚上好", "chat"),
    ("谢谢", "chat"),
    ("多谢啦", "chat"),
    ("感谢你的帮助", "chat"),
    ("再见", "chat"),
    ("拜拜", "chat"),
    ("你是谁", "chat"),
    ("你叫什么名字", "chat"),
    ("你能做什么", "chat"),
    ("你有什么功能", "chat"),
    ("这个系统怎么用", "chat"),
    ("使用说明", "chat"),
    ("你能帮我什么", "chat"),
    ("哈哈", "chat"),
    ("太棒了", "chat"),
    ("陪我聊聊天", "chat"),
    ("讲个笑话", "chat"),
    ("测试一下", "chat"),
    ("好的", "chat"),
    # ---------------- web ----------------
    ("今天天气怎么样", "web"),
    ("成都今天下雨吗", "web"),
    ("明天北京气温多少", "web"),
    ("现在美元兑人民币汇率是多少", "web"),
    ("今天金价多少", "web"),
    ("比特币现在多少钱", "web"),
    ("今天 A 股大盘怎么样", "web"),
    ("英伟达股价最近跌了吗", "web"),
    ("昨晚欧冠比分是多少", "web"),
    ("世界杯什么时候开始", "web"),
    ("最近有什么 AI 新闻", "web"),
    ("帮我搜一下 2026 年 AI 行业动态", "web"),
    ("DeepSeek 最新模型发布了吗", "web"),
    ("OpenAI 最近有新版本吗", "web"),
    ("今天微博热搜", "web"),
    ("今年春节档电影票房", "web"),
    ("最近有什么新政策", "web"),
    ("今年新能源汽车补贴多少", "web"),
    ("百度一下 RAG 最新论文", "web"),
    ("上网查一下 LangChain 的新版本", "web"),
    ("现在几点了", "web"),
    ("今天星期几", "web"),
    ("上海到杭州高铁票价多少", "web"),
    ("最近招聘 AI 工程师的岗位多吗", "web"),
    ("今天茅台股价涨了还是跌了", "web"),
    # ---------------- file ----------------
    ("这份上传的文件讲了什么", "file"),
    ("帮我总结一下刚上传的文档", "file"),
    ("文件里的第三章说了什么", "file"),
    ("这个 PDF 的重点是什么", "file"),
    ("我上传的表格里有几列", "file"),
    ("附件中提到的指标是什么", "file"),
    ("文档中提到的方法有哪些", "file"),
    ("这份 Word 文档的结构", "file"),
    ("表格里面的数据怎么理解", "file"),
    ("刚传的 CSV 有多少行", "file"),
    ("帮我提炼一下这份 PPT 的要点", "file"),
    ("这个文件里的流程是什么", "file"),
    ("上传的 PDF 里有没有提到 RAG", "file"),
    ("文档里面的结论是什么", "file"),
    ("这份材料的主要观点", "file"),
    ("我刚才上传的文件你都读了吗", "file"),
    ("简历附件里有哪些技能", "file"),
    ("这个表格的字段含义", "file"),
    ("文件当中关于成本的描述", "file"),
    ("刚上传的笔记里有哪些知识点", "file"),
    ("这份文档讲了几个模块", "file"),
    ("附件里的图说明什么", "file"),
    ("表格里第二列是什么", "file"),
    ("上传的文件和课程有什么关系", "file"),
    ("这个文件总结了哪些内容", "file"),
    # ---------------- 闲聊/日常问候（曾误判成 rag，翻出一堆代码片段） ----------------
    ("今天逗逗怎么样", "chat"),
    ("最近还好吗", "chat"),
    ("今天好累", "chat"),
    ("周末过得怎么样", "chat"),
    # ---------------- 时效型常识（运势/行情，曾误判成闲聊） ----------------
    ("今天处女座星币运势怎么样", "web"),
    ("今天股票怎么样", "web"),
    ("最近黄金价格怎么样", "web"),
    ("明天适合搬家吗", "web"),
    # ---------------- rag ----------------
    ("什么是 Agent", "rag"),
    ("RAG 的流程是什么", "rag"),
    ("向量检索和关键词检索的区别", "rag"),
    ("LangChain 有哪些核心组件", "rag"),
    ("主流 Agent 开发框架怎么对比", "rag"),
    ("意图识别有哪些方法", "rag"),
    ("什么是 ReAct", "rag"),
    ("多智能体协同有哪些模式", "rag"),
    ("上下文窗口溢出怎么解决", "rag"),
    ("如何做文档切片", "rag"),
    ("LoRA 微调的原理", "rag"),
    ("vLLM 部署要注意什么", "rag"),
    ("Prompt 怎么写更稳定", "rag"),
    ("项目二的验收标准是什么", "rag"),
    ("阶段三的任务要求", "rag"),
    ("这门课程的路线图", "rag"),
    ("课程作业什么时候交", "rag"),
    ("学费多少", "rag"),
    ("知识库里有没有讲 embedding", "rag"),
    ("怎么评估 RAG 的效果", "rag"),
    ("检索召回率怎么提升", "rag"),
    ("Agent 的记忆模块怎么做", "rag"),
    ("function calling 是什么", "rag"),
    ("大模型量化有哪几种方式", "rag"),
    ("训练集和验证集怎么划分", "rag"),
    ("客服场景的意图分类怎么做", "rag"),
    ("RAG 和微调怎么选", "rag"),
    ("多轮对话怎么保持上下文", "rag"),
    ("文档解析模块负责什么", "rag"),
]


# 多轮场景：(上一轮用户问题, 本轮问题, 期望意图)
# 这些是真实踩过的坑——上一轮联网查天气，紧接着说「你好」，曾被判成联网并去搜「你好」。
CONTEXT_CASES = [
    ("今天成都天气怎么样", "你好", "chat"),
    ("最近有什么 AI 新闻", "谢谢", "chat"),
    ("今天成都天气怎么样", "在吗", "chat"),
    ("今天成都天气怎么样", "你好呀", "chat"),
    ("今天成都天气怎么样", "那明天呢", "web"),
    ("今天成都天气怎么样", "几点了", "web"),
    ("最近有什么 AI 新闻", "再查一下", "web"),
    ("最近有什么 AI 新闻", "那昨天呢", "web"),
    ("主流 Agent 开发框架怎么对比", "继续", "rag"),
    ("主流 Agent 开发框架怎么对比", "详细说说", "rag"),
    ("上传的文件讲了什么", "再细一点", "file"),
    ("这份文档的重点是什么", "好的", "chat"),
]


def run(verbose=True):
    wrong = []
    labels = sorted({y for _, y in DATASET})
    total = len(DATASET)
    hit = 0
    per = defaultdict(Counter)  # per[真实][预测] += 1
    confs = []
    for q, gold in DATASET:
        r = intent.classify(q)
        pred = r["intent"]
        per[gold][pred] += 1
        confs.append(r["confidence"])
        if pred == gold:
            hit += 1
        else:
            wrong.append((q, gold, pred, r))

    # 多轮场景：上一轮是联网/文件问答，本轮说寒暄或极短追问，容易把链路带偏
    ctx_wrong, ctx_hit = [], 0
    for turns, q, gold in CONTEXT_CASES:
        history = [{"role": "user", "content": turns}, {"role": "assistant", "content": "（上一轮回答）"}]
        r = intent.classify(q, history)
        if r["intent"] == gold:
            ctx_hit += 1
        else:
            ctx_wrong.append((turns, q, gold, r))

    acc = hit / total
    ctx_acc = ctx_hit / len(CONTEXT_CASES) if CONTEXT_CASES else 1.0
    result = {
        "total": total,
        "correct": hit,
        "accuracy": round(acc, 4),
        "avg_confidence": round(sum(confs) / len(confs), 3),
        "context": {
            "total": len(CONTEXT_CASES),
            "correct": ctx_hit,
            "accuracy": round(ctx_acc, 4),
            "errors": [{"prev": t, "query": q, "gold": g, "pred": r["intent"]} for t, q, g, r in ctx_wrong],
        },
        "per_class": {},
        "confusion": {g: dict(per[g]) for g in labels},
        "errors": [{"query": q, "gold": g, "pred": p, "scores": r["scores"]} for q, g, p, r in wrong],
    }
    for g in labels:
        n = sum(per[g].values())
        result["per_class"][g] = {
            "support": n,
            "recall": round(per[g][g] / n, 4) if n else 0,
        }
    if verbose:
        print(f"样本数 {total}，命中 {hit}，准确率 {acc:.2%}，平均置信度 {result['avg_confidence']}")
        for g in labels:
            v = result["per_class"][g]
            print(f"  {g:5s} 样本 {v['support']:3d} 召回 {v['recall']:.2%}")
        print(f"多轮场景 {len(CONTEXT_CASES)} 条，命中 {ctx_hit}，准确率 {ctx_acc:.2%}")
        if wrong:
            print("\n错例：")
            for q, g, p, r in wrong:
                print(f"  「{q}」 真实={g} 预测={p} 分数={r['scores']}")
        if ctx_wrong:
            print("\n多轮错例：")
            for t, q, g, r in ctx_wrong:
                print(f"  上文「{t}」→「{q}」 真实={g} 预测={r['intent']} 分数={r['scores']}")
    return result


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--min-acc", type=float, default=0.98)
    args = ap.parse_args()
    res = run(verbose=not args.json)
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    ok = res["accuracy"] >= args.min_acc and res["context"]["accuracy"] >= args.min_acc
    sys.exit(0 if ok else 1)
