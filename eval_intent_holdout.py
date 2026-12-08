# -*- coding: utf-8 -*-
"""
阶段三 · 意图识别留出集评测（防过拟合）

这批句子在调规则时**没有参与**任何关键词的增删，用来检验规则是否只能背题。
跑法：  python eval_intent_holdout.py [--json]
"""

import argparse
import json
import sys
from collections import Counter

import intent

HOLDOUT = [
    # chat
    ("嗨", "chat"),
    ("早上好啊", "chat"),
    ("请问你是谁", "chat"),
    ("谢谢你的解答", "chat"),
    ("就聊两句", "chat"),
    ("在干嘛呢", "chat"),
    ("功能有哪些", "chat"),
    ("你好呀小助手", "chat"),
    ("收到，明白了", "chat"),
    ("测试测试", "chat"),
    # web
    ("今天深圳热不热", "web"),
    ("现在几号", "web"),
    ("今年双十一成交额多少", "web"),
    ("特斯拉股价怎么样", "web"),
    ("昨天 NBA 谁赢了", "web"),
    ("最新的 iPhone 发布了吗", "web"),
    ("帮我查一下明天上海的天气", "web"),
    ("现在美股开盘了吗", "web"),
    ("最近黄金价格走势", "web"),
    ("搜一下 2026 年 AI 大会时间", "web"),
    # file
    ("这份报告的结论", "file"),
    ("我刚传的 PDF 有几页", "file"),
    ("上传的 Excel 里有哪些字段", "file"),
    ("文档第三部分讲了什么", "file"),
    ("附件里提到的时间节点", "file"),
    ("这个 PPT 的目录结构", "file"),
    ("材料中的数据来源", "file"),
    ("我上传的文件格式是什么", "file"),
    ("这份笔记的核心内容", "file"),
    ("表格最后一行是什么", "file"),
    # rag
    ("LangGraph 和 LangChain 的关系", "rag"),
    ("为什么需要 Rerank", "rag"),
    ("大模型幻觉怎么缓解", "rag"),
    ("Agent 的工具调用怎么做", "rag"),
    ("课程阶段四会讲什么", "rag"),
    ("项目一的评分细则", "rag"),
    ("切片长度一般取多少", "rag"),
    ("怎么防止提示词注入", "rag"),
    ("知识库更新后要重建索引吗", "rag"),
    ("客服机器人的兜底策略", "rag"),
]


def run(verbose=True):
    hit, wrong, per = 0, [], Counter()
    for q, gold in HOLDOUT:
        r = intent.classify(q)
        per[(gold, r["intent"])] += 1
        if r["intent"] == gold:
            hit += 1
        else:
            wrong.append((q, gold, r))
    total = len(HOLDOUT)
    acc = hit / total
    res = {
        "total": total,
        "correct": hit,
        "accuracy": round(acc, 4),
        "errors": [{"query": q, "gold": g, "pred": r["intent"], "scores": r["scores"]} for q, g, r in wrong],
    }
    if verbose:
        print(f"留出集样本 {total}，命中 {hit}，准确率 {acc:.2%}")
        for q, g, r in wrong:
            print(f"  错例「{q}」 真实={g} 预测={r['intent']} 分数={r['scores']}")
    return res


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--min-acc", type=float, default=0.98)
    args = ap.parse_args()
    r = run(verbose=not args.json)
    if args.json:
        print(json.dumps(r, ensure_ascii=False, indent=2))
    sys.exit(0 if r["accuracy"] >= args.min_acc else 1)
