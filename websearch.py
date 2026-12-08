# -*- coding: utf-8 -*-
"""
阶段三 · 网络搜索模块

对外只暴露两个函数：
    search(query, top_k=5)        —— 返回最相关的实时网页结果
    build_context(results, limit) —— 把结果拼成可注入 prompt 的资料块

搜索后端按优先级自动选择，任何一个挂了会自动降级到下一个：
    1. Tavily（配置了 TAVILY_API_KEY 时优先，结果质量最好）
    2. Bing 网页搜索（解析 HTML，国内网络可直接访问）
    3. 百度网页搜索（兜底）

返回结构统一为：
    {"title":..., "url":..., "snippet":..., "source":"tavily|bing|baidu", "score": 0.0~1.0}
"""

import html
import json
import math
import os
import re
import time
from typing import Dict, List

import requests

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36")

TAVILY_URL = "https://api.tavily.com/search"
_CACHE: Dict[str, tuple] = {}
CACHE_TTL = 300  # 秒，避免同一问题反复打网络


# ---------------------------------------------------------------- 工具
def _clean(s: str) -> str:
    s = re.sub(r"<[^>]+>", "", s or "")
    s = html.unescape(s)
    s = s.replace("\u200b", "").replace("\xa0", " ")
    return re.sub(r"\s+", " ", s).strip()


def _strip_bing_noise(snippet: str) -> str:
    # 去掉「5 天之前 ·」「2026年8月13日 ·」这类前缀和「阅读更多」尾巴
    snippet = re.sub(r"^(\d+\s*(天|小时|分钟)之前|\d{4}年\d{1,2}月\d{1,2}日)\s*·\s*", "", snippet)
    return re.sub(r"\s*阅读更多$", "", snippet).strip()


def _terms(text: str) -> set:
    text = re.sub(r"[^\w\u4e00-\u9fa5]+", " ", (text or "").lower())
    toks = set()
    for w in text.split():
        if len(w) >= 2 or re.match(r"[\u4e00-\u9fa5]", w):
            toks.add(w)
    # 中文按 2-gram 粗切，便于做相关性打分
    for w in text.split():
        if len(w) >= 3 and re.match(r"^[\u4e00-\u9fa5]+$", w):
            toks |= {w[i:i + 2] for i in range(len(w) - 1)}
    return toks


def _rank(query: str, items: List[Dict]) -> List[Dict]:
    """按「稀有词命中」给结果打分排序。

    纯字面重合会让「今天…天气」这类问题被「张家港今天天气」抢走（它也有今天/天气），
    所以用 IDF 加权：越少结果包含的词（城市名、产品名）权重越高，
    这样「成都」「比特币」这类实体词才是决定排名的关键。
    """
    q = _terms(query)
    if not items or not q:
        return items

    n = len(items)
    df = {}
    for it in items:
        doc_terms = _terms(it["title"]) | _terms(it.get("snippet", ""))
        for t in q & doc_terms:
            df[t] = df.get(t, 0) + 1

    weights = {t: 1.0 + math.log(1 + n / max(1, df.get(t, 0))) for t in q}
    denom = sum(weights.values()) or 1.0

    for it in items:
        t_terms = _terms(it["title"])
        s_terms = _terms(it.get("snippet", ""))
        hit = 0.0
        for t, w in weights.items():
            if t in t_terms:
                hit += w * 2.0
            elif t in s_terms:
                hit += w
        it["score"] = round(min(1.0, hit / (denom * 2.0)), 3)
    items.sort(key=lambda x: x["score"], reverse=True)
    return items


# ---------------------------------------------------------------- Tavily
def _tavily(query: str, top_k: int) -> List[Dict]:
    key = os.environ.get("TAVILY_API_KEY", "").strip()
    if not key:
        return []
    payload = {
        "api_key": key,
        "query": query,
        "search_depth": "advanced",
        "max_results": max(top_k, 5),
        "include_answer": False,
        "include_raw_content": False,
    }
    r = requests.post(TAVILY_URL, json=payload, timeout=20)
    if r.status_code != 200:
        return []
    data = r.json()
    out = []
    for item in data.get("results", [])[:top_k]:
        out.append({
            "title": _clean(item.get("title", "")),
            "url": item.get("url", ""),
            "snippet": _clean(item.get("content", ""))[:400],
            "source": "tavily",
        })
    return out


# ---------------------------------------------------------------- Bing
def _bing(query: str, top_k: int) -> List[Dict]:
    r = requests.get(
        "https://www.bing.com/search",
        params={"q": query, "count": max(top_k, 8), "setlang": "zh-CN", "cc": "CN"},
        headers={"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9"},
        timeout=15,
    )
    if r.status_code != 200:
        return []
    blocks = re.findall(r'<li class="b_algo".*?</li>', r.text, re.S)
    out = []
    for b in blocks:
        t = re.search(r'<h2[^>]*>\s*<a[^>]*href="([^"]+)"[^>]*>(.*?)</a>', b, re.S)
        if not t:
            continue
        p = re.search(r'<p[^>]*>(.*?)</p>', b, re.S)
        url = html.unescape(t.group(1))
        if url.startswith("/") or "bing.com" in url:
            continue
        out.append({
            "title": _clean(t.group(2)),
            "url": url,
            "snippet": _strip_bing_noise(_clean(p.group(1)))[:400] if p else "",
            "source": "bing",
        })
        if len(out) >= top_k * 2:
            break
    return out


# ---------------------------------------------------------------- 百度
def _baidu(query: str, top_k: int) -> List[Dict]:
    r = requests.get(
        "https://www.baidu.com/s",
        params={"wd": query, "rn": max(top_k, 8)},
        headers={"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9"},
        timeout=15,
    )
    if r.status_code != 200:
        return []
    blocks = re.findall(r'<div class="result[^"]*"[^>]*>.*?<div class="c-container.*?</div>\s*</div>', r.text, re.S)
    if not blocks:
        blocks = re.findall(r'<div class="c-container[^"]*"[^>]*>.*?</div>', r.text, re.S)
    out = []
    for b in blocks:
        t = re.search(r'<h3[^>]*>.*?<a[^>]*href="([^"]+)"[^>]*>(.*?)</a>', b, re.S)
        if not t:
            continue
        p = re.search(r'(?:class="[^"]*(?:content-right_|c-abstract|abstract)[^"]*"[^>]*>)(.*?)</div>', b, re.S)
        out.append({
            "title": _clean(t.group(2)),
            "url": html.unescape(t.group(1)),
            "snippet": _clean(p.group(1))[:400] if p else _clean(b)[:200],
            "source": "baidu",
        })
        if len(out) >= top_k * 2:
            break
    return out


# ---------------------------------------------------------------- 对外
STOP_TOKENS = {
    "今天", "今日", "现在", "目前", "当前", "最新", "最近", "近期", "实时", "刚刚",
    "本周", "这周", "本月", "今年", "昨天", "明天", "刚才", "有什么", "什么", "多少",
    "怎么样", "如何", "是不是", "有没有", "一下", "帮我", "请问", "的", "了", "吗", "呢",
}


def _entities(query: str) -> set:
    """从问题里挑出「实体词」：去掉时间词/语气词后长度 ≥2 的词"""
    return {t for t in _terms(query) if len(t) >= 2 and t not in STOP_TOKENS}


def _coverage(query: str, items: List[Dict]) -> float:
    """实体词在候选结果标题/摘要中的覆盖率，用来判断这版 query 搜得准不准"""
    ents = _entities(query)
    if not ents:
        return 1.0
    pool = set()
    for it in items[:3]:
        pool |= _terms(it["title"]) | _terms(it.get("snippet", ""))
    return len(ents & pool) / len(ents)


def _query_variants(query: str) -> List[str]:
    """生成多版 query，按「实体优先」排序。

    口语问题里带着「今天/最近」这类时间词时，Bing 会按时间词而不是实体召回
    （「今天成都天气」返回一堆"历史上的今天"）。所以先去掉时间词搜实体，
    再用带时间词的原句兜底。
    """
    base = query.strip()
    q = re.sub(r"^(请问|请|麻烦|帮我|帮忙)", "", base)
    q = re.sub(r"(帮我|帮忙)?(查一下|查询一下|搜一下|搜一搜|搜索一下|百度一下|上网查|查查)", "", q)
    q = re.sub(r"(是涨还是跌|涨了还是跌了|涨还是跌|涨了没有|跌了没有)", "涨跌", q)
    q = re.sub(r"(多少钱|价格是多少|什么价格|售价多少)", "价格", q)
    q = re.sub(r"(怎么样|如何|是多少|怎么办|好不好|行不行)", "", q)
    q = re.sub(r"(吗|呢|呀|啊|？|\?)+$", "", q)
    q = re.sub(r"\s+", " ", q).strip(" ，,。")

    no_time = q
    for w in sorted(STOP_TOKENS, key=len, reverse=True):
        no_time = no_time.replace(w, " ")
    no_time = re.sub(r"\s+", " ", no_time).strip(" ，,。")

    variants = []
    for v in (no_time, q, base):
        v = v.strip()
        if v and v not in variants:
            variants.append(v)
    return variants


# 有些问题必须带上「领域词」才搜得准：只搜实体会掉进百科/无关页。
# (触发正则, 结果标题里必须出现的词)
DOMAIN_HINTS = [
    (r"(运势|星座|星盘|塔罗)", "运势"),
    (r"(黄历|吉日|宜忌|择日|择吉|搬家|嫁娶|入宅|动土|开业|适合)", "黄历"),
    (r"(股价|股票|基金|行情|大盘|汇率|金价|油价|比特币)", None),
]

ZODIAC = r"(白羊|金牛|双子|巨蟹|狮子|处女|天秤|天蝎|射手|摩羯|水瓶|双鱼)座"
DAY_WORDS = ("今天", "今日", "明天", "明日", "后天", "昨天")


def _domain_variant(query: str):
    """星座运势 / 黄历宜忌 / 行情这类问题，换成带领域词的固定写法。返回 (query, 必须命中词) 或 None"""
    must = None
    for pat, m in DOMAIN_HINTS:
        if re.search(pat, query):
            must = m
            break
    if must == "运势" or (must is None and re.search(r"(运势|星座)", query)):
        zm = re.search(ZODIAC, query)
        hv = f"{zm.group(0)} 今日运势" if zm else "今日星座运势"
        return hv, "运势"
    if must == "黄历":
        return "黄历 宜忌 查询", "黄历"
    if re.search(r"(就业|招聘|求职|薪资|薪酬|待遇|岗位|前景|趋势|行业现状)", query):
        ent = re.sub(r"(现在|目前|今年|最近|当前|怎么样|如何|怎样|情况|环境|形势|就业|招聘|求职|薪资|薪酬|待遇|岗位|前景|趋势|行业现状|的|吗|呢|？|\?)", " ", query)
        ent = re.sub(r"\s+", " ", ent).strip(" ，,。")
        return (f"{ent} 就业前景 招聘需求" if ent else "AI大模型工程师 就业前景 招聘需求"), ("就业", "招聘", "薪资")
    if must is None and re.search(r"(股价|股票|基金|行情|大盘|汇率|金价|油价|比特币)", query):
        ent = re.sub(r"(股价|股票|基金|行情|大盘|汇率|金价|油价|比特币|今天|今日|明天|最近|现在|怎么样|如何|多少|是多少|吗|呢|？|\?)", " ", query)
        ent = re.sub(r"\s+", " ", ent).strip(" ，,。")
        return (f"{ent} 今日行情" if ent else "股票 今日行情"), None
    return None



def search(query: str, top_k: int = 5) -> Dict:
    """执行网络检索。返回 {ok, results, provider, elapsed, error, query_used}"""
    query = (query or "").strip()
    if not query:
        return {"ok": False, "results": [], "provider": None, "error": "query 为空", "elapsed": 0}

    key = f"{query}|{top_k}"
    hit = _CACHE.get(key)
    if hit and time.time() - hit[0] < CACHE_TTL:
        return {**hit[1], "cached": True}

    t0 = time.time()
    providers = [("tavily", _tavily), ("bing", _bing), ("baidu", _baidu)]
    results, provider, error, used, best_cov = [], None, None, query, -1.0

    # 0) 先试「实体 + 领域词」的写法（星座运势、黄历宜忌、行情），命中领域词就直接用
    dv = _domain_variant(query)
    if dv:
        hv, must = dv
        for name, fn in providers:
            try:
                items = fn(hv, top_k)
            except Exception as e:
                error = f"{name}: {e}"
                continue
            if not items:
                continue
            ranked = _rank(hv, items)
            keep = []
            if must:
                words = must if isinstance(must, tuple) else (must,)
                keep = [it for it in ranked
                        if any(w in (it["title"] + it.get("snippet", "")) for w in words)]
                if not keep:
                    error = f"{name}: 领域词「{'/'.join(words)}」未命中"
                    continue
                ranked = keep + [it for it in ranked if it not in keep]
            top = ranked[:top_k]
            payload = {"ok": True, "results": top, "provider": name, "query_used": hv,
                       "coverage": round(_coverage(query + " " + hv, top), 2),
                       "elapsed": round(time.time() - t0, 2), "error": None}
            _CACHE[key] = (time.time(), payload)
            return payload

    for variant in _query_variants(query):
        for name, fn in providers:
            try:
                items = fn(variant, top_k)
            except Exception as e:  # 单个后端异常不影响整体
                error = f"{name}: {e}"
                continue
            if not items:
                error = error or f"{name}: 无结果"
                continue
            ranked = _rank(variant, items)
            cov = _coverage(query, ranked)
            if cov > best_cov:
                results, provider, used, best_cov = ranked[:top_k], name, variant, cov
            if cov >= 0.6:  # 实体词基本都命中，够用了
                break
            error = f"{name}: 实体覆盖率 {cov:.0%}，继续换写法"
        if best_cov >= 0.6:
            break

    payload = {
        "ok": bool(results),
        "results": results,
        "provider": provider,
        "query_used": used,
        "coverage": round(best_cov, 2) if best_cov >= 0 else 0,
        "elapsed": round(time.time() - t0, 2),
        "error": None if results else (error or "所有搜索后端均不可用"),
    }
    _CACHE[key] = (time.time(), payload)
    return payload


def build_context(results: List[Dict], limit: int = 5) -> str:
    """把搜索结果拼成注入 prompt 的资料块（带编号，便于模型引用）"""
    parts = []
    for i, r in enumerate(results[:limit], start=1):
        parts.append(f"[{i}] {r['title']}\n{r['snippet']}\n来源：{r['url']}")
    return "\n\n".join(parts)


def provider_status() -> Dict:
    """给设置页/调试接口用：当前会用哪个后端"""
    return {
        "tavily": bool(os.environ.get("TAVILY_API_KEY", "").strip()),
        "bing": True,
        "baidu": True,
        "order": ["tavily" if os.environ.get("TAVILY_API_KEY") else "bing", "baidu"],
    }


if __name__ == "__main__":
    import sys
    q = " ".join(sys.argv[1:]) or "今天的汇率"
    res = search(q, top_k=5)
    print(json.dumps({k: v for k, v in res.items() if k != "results"}, ensure_ascii=False))
    for r in res["results"]:
        print(f"- [{r['score']}] {r['title']}\n  {r['url']}\n  {r['snippet'][:120]}")




