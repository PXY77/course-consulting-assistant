# -*- coding: utf-8 -*-
"""
LLM 调用层：兼容 OpenAI /chat/completions 协议。
优先探测本地 llama.cpp 服务（127.0.0.1:8080），也可用环境变量指定远端。
"""

import json
import os

import requests

BASE_URL = os.environ.get("AEM_LLM_BASE", "").rstrip("/")
MODEL = os.environ.get("AEM_LLM_MODEL", "")
API_KEY = os.environ.get("AEM_LLM_KEY", "sk-local")

CANDIDATES = [
    ("http://127.0.0.1:8080/v1", "Qwen2.5-7B-ecom-v2"),
    ("http://127.0.0.1:8000/v1", "qwen2.5-7b-instruct"),
]

SYSTEM_PROMPT = (
    "你是「近屿智能课程咨询助手」，负责解答学员关于课程安排、学习方法、项目要求的问题。"
    "请严格依据【参考资料】回答：资料中有明确答案时，用简洁中文给出结论并说明依据；"
    "资料中没有相关内容时，直接说明“资料中未找到相关说明”，不要编造。"
    "回答控制在 300 字以内，可分条陈述，不要重复资料原文的括号与编号。"
)


def _probe(base):
    try:
        r = requests.get(base + "/models", timeout=2)
        if r.status_code == 200:
            data = r.json()
            models = [m.get("id") for m in data.get("data", []) if m.get("id")]
            return models[0] if models else None
    except Exception:
        return None
    return None


def resolve_endpoint():
    """返回 (base_url, model_name)；本地与远端都不可用时返回 (None, None)"""
    if BASE_URL:
        model = MODEL or (_probe(BASE_URL) or "qwen2.5-7b-instruct")
        return BASE_URL, model
    for base, default_model in CANDIDATES:
        model = _probe(base)
        if model:
            return base, MODEL or model or default_model
    return None, None


def available():
    base, model = resolve_endpoint()
    return base is not None


def build_prompt(question, context, history=None, file_text="", memory=""):
    """拼装注入 prompt 的资料块：知识库片段 + 当前会话上传的文件内容"""
    parts = []
    if memory:
        parts.append("【记忆】\n" + memory)
    if context:
        parts.append("【知识库资料】\n" + context)
    if file_text:
        parts.append("【本次上传文件内容】\n" + file_text[:1500])
    if history:
        lines = []
        for m in history[-6:]:
            role = "学员" if m["role"] == "user" else "助手"
            lines.append(f"{role}：{m['content']}")
        parts.append("【最近对话】\n" + "\n".join(lines))
    parts.append("【问题】\n" + question)
    return "\n\n".join(parts)


def chat(question, context="", history=None, file_text="", max_tokens=512, temperature=0.3, memory=""):
    """调用模型生成回答；不可用时返回 None，由调用方降级为检索摘要"""
    base, model = resolve_endpoint()
    if not base:
        return None
    prompt = build_prompt(question, context, history, file_text, memory)
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ],
        "max_tokens": max_tokens,
        "temperature": temperature,
        "top_p": 0.8,
        "repeat_penalty": 1.1,
        "stream": False,
    }
    try:
        r = requests.post(
            base + "/chat/completions",
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {API_KEY}"},
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            timeout=90,
        )
        if r.status_code != 200:
            return None
        data = r.json()
        msg = data.get("choices", [{}])[0].get("message", {})
        answer = (msg.get("content") or "").strip()
        return answer or None
    except Exception:
        return None
