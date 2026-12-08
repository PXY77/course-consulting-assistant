# -*- coding: utf-8 -*-
"""
阶段四 · 完整集成测试

覆盖阶段一到阶段四的全部功能，输出一张 PASS/FAIL 表，并落盘 JSON 供报告引用。

用法：
    python test_integration.py           # 打表输出
    python test_integration.py --json    # 只输出 JSON

前提：先在另一个终端 `python app.py`（127.0.0.1:8848）。
"""

import argparse
import base64
import json
import sys
import time
import urllib.request
import http.cookiejar

BASE = "http://127.0.0.1:8848"
results = []


def record(section, name, ok, detail=""):
    results.append({"section": section, "case": name, "ok": bool(ok), "detail": detail})
    return ok


class Client:
    def __init__(self):
        self.cj = http.cookiejar.CookieJar()
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.cj))

    def post(self, path, payload=None, timeout=120):
        req = urllib.request.Request(
            BASE + path, data=json.dumps(payload or {}).encode(),
            headers={"Content-Type": "application/json"},
        )
        r = self.op.open(req, timeout=timeout)
        return json.loads(r.read().decode())

    def get(self, path, timeout=60):
        return json.loads(self.op.open(BASE + path, timeout=timeout).read().decode())

    def delete(self, path, timeout=30):
        req = urllib.request.Request(BASE + path, method="DELETE")
        return json.loads(self.op.open(req, timeout=timeout).read().decode())

    def login(self, name):
        return self.post("/api/login", {"username": name})


def section_0_health(c):
    record("阶段一 基础", "服务健康检查", c.get("/api/health").get("ok"), "GET /api/health")
    me = c.get("/api/me")
    record("阶段一 基础", "登录态识别", me.get("ok"), f"当前账号 {me.get('username')}")
    sid = c.post("/api/sessions").get("session", {}).get("id")
    record("阶段一 基础", "新建会话", bool(sid), f"session_id={sid}")
    kb = c.get("/api/kb")
    record("阶段一 基础", "知识库可见", kb.get("ok") and len(kb.get("docs", [])) >= 1,
           f"{len(kb.get('docs', []))} 篇文档 / {kb.get('chunk_total')} 段")
    return sid


def section_1_memory(c, sid):
    r = c.post(f"/api/sessions/{sid}/messages", {"content": "我叫小林，我在成都做运营，想转做 AI 应用开发"})
    facts = r.get("memory", {}).get("facts") or []
    keys = {f["key"] for f in facts}
    record("阶段四 M1 记忆", "从自述抽取长期事实", {"name", "city", "goal"} <= keys,
           "抽到：" + "、".join(f"{f['label']}={f['value']}" for f in facts))

    mem = c.get(f"/api/sessions/{sid}/memory")
    record("阶段四 M1 记忆", "会话记忆与主题词", bool(mem.get("session", {}).get("summary")),
           f"摘要：{mem.get('session', {}).get('summary', '')[:40]}… 主题：{mem.get('session', {}).get('topics')}")

    r2 = c.post(f"/api/sessions/{sid}/messages", {"content": "它适合我们这种小团队吗"})
    ref = (r2.get("memory") or {}).get("ref_note")
    record("阶段四 M1 记忆", "指代消解（它 → 主题词）", bool(ref), ref or "未触发消解")

    # 换一个会话：长期记忆应该还能用（跨会话）
    sid2 = c.post("/api/sessions").get("session", {}).get("id")
    mem2 = c.get(f"/api/sessions/{sid2}/memory")
    record("阶段四 M1 记忆", "长期记忆跨会话可见", len(mem2.get("facts") or []) >= 2,
           "新会话读到 " + "、".join(f["value"] for f in mem2.get("facts", [])))
    return sid2


def section_2_router(c, sid):
    rt = c.post("/api/route", {"query": "先说说 RAG 的切片怎么定，再帮我看下今天的成都天气"})
    record("阶段四 M2 路由", "复杂问题识别", rt.get("action") == "plan" and len(rt.get("plan", [])) >= 2,
           "级别=" + str(rt.get("level")) + "，步骤=" + str(len(rt.get("plan", []))))

    rt2 = c.post("/api/route", {"query": "主流 Agent 开发框架怎么对比"})
    record("阶段四 M2 路由", "简单问题直接处理", rt2.get("action") == "answer", f"action={rt2.get('action')}")

    rt3 = c.post("/api/route", {"query": "帮我查一下"})
    record("阶段四 M2 路由", "缺信息时反问（意图引导）", rt3.get("action") == "clarify",
           (rt3.get("question") or "")[:36])

    r = c.post(f"/api/sessions/{sid}/messages", {"content": "先说说 RAG 的切片怎么定，再帮我看下今天的成都天气"})
    plan = r.get("plan") or []
    kinds = {s.get("intent") for s in plan}
    record("阶段四 M2 路由", "多步执行并合并回答", len(plan) >= 2 and {"rag", "web"} <= kinds,
           f"{len(plan)} 步，来源 {len(r.get('sources') or [])} 条，引擎 {r.get('engine')}")

    # 追问：沿用上一轮任务，不重新拆解
    r2 = c.post(f"/api/sessions/{sid}/messages", {"content": "继续，说细一点"})
    record("阶段四 M2 路由", "追问沿用上一轮任务", bool(r2.get("route", {}).get("mode") in ("direct", "followup")),
           f"intent={r2.get('intent')} engine={r2.get('engine')}")


def section_3_recommend(c, sid):
    r = c.post(f"/api/sessions/{sid}/messages", {"content": "RAG 的召回率怎么提升"})
    sug = r.get("suggestions") or []
    record("阶段四 M3 推荐", "回答附带后续问题", len(sug) >= 2, "推荐：" + " / ".join(sug[:2]))
    # 追问里再次出现，说明推荐可用
    r2 = c.post(f"/api/sessions/{sid}/messages", {"content": "阶段三的验收要求是什么"})
    record("阶段四 M3 推荐", "不同主题给出不同推荐", (r2.get("suggestions") or []) != sug,
           (r2.get("suggestions") or [""])[0])


def section_4_regression(c, sid):
    cases = [
        ("你好", "chat"), ("今天成都天气怎么样", "web"),
        ("主流 Agent 开发框架怎么对比", "rag"), ("谢谢", "chat"),
    ]
    for q, want in cases:
        r = c.post(f"/api/sessions/{sid}/messages", {"content": q})
        record("阶段三回归", f"意图路由：{q[:12]}", r.get("intent") == want,
               f"得到 {r.get('intent')}（期望 {want}），来源 {len(r.get('sources') or [])} 条")

    # 就业/薪资类问题必须走联网，不能去知识库捞课程笔记里的代码
    r = c.post(f"/api/sessions/{sid}/messages", {"content": "现在ai大模型工程师就业环境怎么样"})
    ok = r.get("intent") == "web" and "知识库检索到的资料" not in (r.get("reply") or "")
    record("阶段四 路由修正", "就业类问题走联网而不是知识库", ok,
           f"intent={r.get('intent')} engine={r.get('engine')}")

    # 推荐词本身不能自相矛盾：「最近还有什么新变化」是联网问题，推出来点进去也得是联网
    r = c.post(f"/api/sessions/{sid}/messages", {"content": "RAG最近还有什么新变化?"})
    sug = [x for x in (r.get("suggestions") or []) if "新变化" in x and "RAG" in x]
    ok = r.get("intent") == "web" and not sug
    record("阶段四 路由修正", "「最近有什么新变化」走联网，推荐也不再推回自己", ok,
           f"intent={r.get('intent')} engine={r.get('engine')} 推荐={r.get('suggestions')}")

    r = c.post(f"/api/sessions/{sid}/messages", {"content": "这份文件讲了什么"})
    ok = "还没有可读" in (r.get("reply") or "")
    record("阶段三回归", "未上传文件时给出上传引导", ok, "file 链路降级提示正常")

    r = c.post("/api/intent", {"query": "今天成都天气怎么样"})
    record("阶段三回归", "意图调试接口", r.get("ok") and r.get("intent") == "web", f"{r.get('intent')} / {r.get('confidence')}")

    w = c.post("/api/web/search", {"query": "AI 新闻", "top_k": 3})
    record("阶段三回归", "联网搜索接口", w.get("ok") and len(w.get("results") or []) >= 1,
           f"{len(w.get('results') or [])} 条，后端 {w.get('provider')}")


def section_5_kb_permission(c):
    kb = c.get("/api/kb")
    record("阶段二 知识库", "普通账号不可删除", kb.get("can_manage") is False, "can_manage=false")
    c2 = Client()
    c2.login("1")
    kb2 = c2.get("/api/kb")
    record("阶段二 知识库", "管理员可删除", kb2.get("can_manage") is True, "账号 1 的 can_manage=true")


def section_6_upload(c, sid):
    text = "阶段四集成测试用的临时文件。\n第二行：这份文件用来验证上传解析与 file 链路。"
    b64 = base64.b64encode(text.encode()).decode()
    up = c.post(f"/api/sessions/{sid}/upload", {"filename": "阶段四联调.txt", "data": b64})
    record("阶段二 上传解析", "上传并解析文件", up.get("ok") and up.get("chars", 0) > 0,
           f"{up.get('chars')} 字，parse_error={up.get('parse_error')}")
    r = c.post(f"/api/sessions/{sid}/messages", {"content": "这份文件讲了什么"})
    record("阶段三回归", "file 链路读取上传文件", r.get("intent") == "file" and bool(r.get("reply")),
           f"intent={r.get('intent')} engine={r.get('engine')}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    t0 = time.time()
    c = Client()
    c.login("integration_test")
    sid = section_0_health(c)
    sid2 = section_1_memory(c, sid)
    section_2_router(c, sid2)
    section_3_recommend(c, sid2)
    section_4_regression(c, sid2)
    section_5_kb_permission(c)
    section_6_upload(c, sid2)
    # 清理本轮创建的会话
    for s in (sid, sid2):
        try:
            c.delete(f"/api/sessions/{s}")
        except Exception:
            pass

    total = len(results)
    passed = sum(1 for r in results if r["ok"])
    payload = {
        "total": total, "passed": passed, "failed": total - passed,
        "rate": round(passed / total, 4) if total else 0,
        "elapsed": round(time.time() - t0, 2),
        "results": results,
    }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        cur = None
        for r in results:
            if r["section"] != cur:
                cur = r["section"]
                print(f"\n[{cur}]")
            print(("  PASS  " if r["ok"] else "  FAIL  ") + r["case"] + (f" —— {r['detail']}" if r["detail"] else ""))
        print(f"\n合计 {passed}/{total} 通过，用时 {payload['elapsed']}s")
    sys.exit(0 if passed == total else 1)


if __name__ == "__main__":
    main()
