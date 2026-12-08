# -*- coding: utf-8 -*-
"""
RAG 模块：文档解析 → 文本切片 → 建立索引（TF-IDF + 字符二元组）→ 相似度检索
全部使用 Python 标准库 + python-docx，不依赖向量数据库与 embedding 服务。
"""

import json
import math
import re
import sqlite3
from collections import Counter

# ---------------------------------------------------------------- 文件解析
TEXT_EXT = {".txt", ".md", ".markdown", ".csv", ".json", ".log", ".py", ".html"}


def parse_txt(path):
    for enc in ("utf-8", "utf-8-sig", "gbk", "gb18030", "latin-1"):
        try:
            return open(path, "r", encoding=enc).read()
        except (UnicodeDecodeError, LookupError):
            continue
    return ""


def parse_docx(path):
    try:
        from docx import Document
    except ImportError:
        raise RuntimeError("解析 .docx 需要 python-docx：pip install python-docx")
    d = Document(path)
    parts = [p.text for p in d.paragraphs if p.text.strip()]
    for table in d.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells if c.text.strip()]
            if cells:
                parts.append(" | ".join(cells))
    return "\n".join(parts)


def parse_html(path):
    raw = parse_txt(path)
    raw = re.sub(r"(?is)<(script|style).*?</\1>", " ", raw)
    raw = re.sub(r"(?s)<[^>]+>", " ", raw)
    raw = re.sub(r"&nbsp;?", " ", raw)
    return re.sub(r"[ \t]+", " ", raw)


def parse_ipynb(path):
    data = json.loads(parse_txt(path))
    out = []
    for cell in data.get("cells", []):
        src = cell.get("source", [])
        text = "".join(src) if isinstance(src, list) else str(src)
        if text.strip():
            out.append(text)
    return "\n".join(out)


def parse_csv(path):
    import csv
    rows = []
    with open(path, "r", encoding="utf-8-sig", errors="replace") as f:
        for row in csv.reader(f):
            rows.append(" | ".join(row))
    return "\n".join(rows)


def extract_text(path):
    """按扩展名解析出纯文本；不支持的格式给出明确提示"""
    import os
    ext = os.path.splitext(path)[1].lower()
    if ext in (".txt", ".log", ".py", ".md", ".markdown"):
        return parse_txt(path)
    if ext == ".docx":
        return parse_docx(path)
    if ext in (".html", ".htm"):
        return parse_html(path)
    if ext == ".ipynb":
        return parse_ipynb(path)
    if ext == ".csv":
        return parse_csv(path)
    if ext == ".json":
        return parse_txt(path)
    if ext == ".pdf":
        raise RuntimeError("PDF 解析需要 pypdf：pip install pypdf（或用 Word 另存为 docx 后上传）")
    if ext in (".pptx", ".xlsx", ".xls"):
        raise RuntimeError(f"{ext} 解析需要 python-pptx / openpyxl，建议先另存为 docx 或 csv")
    return parse_txt(path)


# ---------------------------------------------------------------- 切片
def normalize(text):
    text = text.replace("\u3000", " ")
    text = re.sub(r"\r\n?", "\n", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{2,}", "\n", text)
    return text.strip()


def split_sentences(text):
    parts = re.split(r"(?<=[。！？；!?;\n])", text)
    return [p.strip() for p in parts if p.strip()]


def chunk_text(text, size=420, overlap=60):
    """按句子累积切片，切块之间保留少量重叠，避免答案被切断"""
    text = normalize(text)
    if not text:
        return []
    sents = split_sentences(text)
    chunks, buf, buf_len = [], [], 0
    for s in sents:
        if len(s) > size * 2:  # 超长句子硬切
            for i in range(0, len(s), size):
                chunks.append(s[i:i + size])
            continue
        if buf_len + len(s) > size and buf:
            chunks.append("".join(buf))
            tail = "".join(buf)[-overlap:]
            buf, buf_len = ([tail] if tail else []), len(tail)
        buf.append(s)
        buf_len += len(s)
    if buf:
        chunks.append("".join(buf))
    return [c.strip() for c in chunks if len(c.strip()) > 8]


# ---------------------------------------------------------------- 向量化
STOP = set("的 了 和 是 在 我 有 你 他 她 它 就 都 而 及 与 或 这 那 个 之 也 不 很 上 下 中 为 对 说 要 会 可以 如何 什么 吗 呢 吧 啊".split())


def tokens(text):
    """中文取字符二元组，英文数字取词；去掉停用词与标点"""
    text = text.lower()
    text = re.sub(r"[^\w\u4e00-\u9fa5]+", " ", text)
    out = []
    for piece in text.split():
        if re.match(r"^[a-z0-9_]+$", piece):
            if len(piece) >= 2 and piece not in STOP:
                out.append(piece)
            continue
        zh = "".join(ch if "\u4e00" <= ch <= "\u9fa5" else " " for ch in piece)
        for seg in zh.split():
            for i in range(len(seg) - 1):
                bg = seg[i:i + 2]
                if bg not in STOP:
                    out.append(bg)
            if len(seg) == 1 and seg not in STOP:
                out.append(seg)
    return out


def term_counts(text):
    return dict(Counter(tokens(text)))


def cosine(q, d):
    if not q or not d:
        return 0.0
    dot = sum(w * d.get(t, 0.0) for t, w in q.items())
    nq = math.sqrt(sum(w * w for w in q.values()))
    nd = math.sqrt(sum(w * w for w in d.values()))
    return dot / (nq * nd) if nq and nd else 0.0


# ---------------------------------------------------------------- 索引与检索
def init_kb_schema(conn):
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS kb_docs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            filename TEXT NOT NULL,
            chars INTEGER NOT NULL,
            chunk_count INTEGER NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS kb_chunks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            doc_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            seq INTEGER NOT NULL,
            text TEXT NOT NULL,
            terms TEXT NOT NULL
        );
        """
    )


def index_document(conn, user_id, filename, text, now):
    """切片 + 词频入库，返回 (doc_id, 字符数, 切片数)"""
    chunks = chunk_text(text)
    if not chunks:
        raise RuntimeError("解析结果为空，可能是扫描版文档或加密文件")
    cur = conn.execute(
        "INSERT INTO kb_docs (user_id, filename, chars, chunk_count, created_at) VALUES (?,?,?,?,?)",
        (user_id, filename, len(text), len(chunks), now),
    )
    doc_id = cur.lastrowid
    for i, c in enumerate(chunks):
        conn.execute(
            "INSERT INTO kb_chunks (doc_id, user_id, seq, text, terms) VALUES (?,?,?,?,?)",
            (doc_id, user_id, i, c, json.dumps(term_counts(c), ensure_ascii=False)),
        )
    return doc_id, len(text), len(chunks)


def load_terms(conn, user_id):
    rows = conn.execute(
        "SELECT id, doc_id, seq, text, terms FROM kb_chunks WHERE user_id=?", (user_id,)
    ).fetchall()
    return rows


def search(conn, user_id, query, top_k=5, min_score=0.03):
    """相似度检索：TF-IDF 余弦 + 查询词覆盖率

    只用余弦时，短文档（整篇一片）里的少量命中会被大量无关词稀释，
    所以最终得分取「余弦」与「查询关键词加权覆盖率」各一半。
    """
    rows = load_terms(conn, user_id)
    if not rows:
        return []
    n = len(rows)
    terms_list = [json.loads(r["terms"]) for r in rows]
    df = Counter()
    for tf in terms_list:
        for t in tf:
            df[t] += 1

    def weight(t, c):
        # 加 1 平滑：单文档、全部词都出现时 idf 也不会退化为 0
        return (1 + math.log(c)) * (math.log((n + 1) / (df.get(t, 0) + 1)) + 1)

    q_tf = term_counts(query)
    q_vec = {t: weight(t, c) for t, c in q_tf.items()}
    q_total = sum(q_vec.values()) or 1.0
    scored = []
    for r, tf in zip(rows, terms_list):
        d_vec = {t: weight(t, c) for t, c in tf.items()}
        cos = cosine(q_vec, d_vec)
        hit = sum(w for t, w in q_vec.items() if t in tf)
        s = 0.5 * cos + 0.5 * (hit / q_total)
        if s >= min_score:
            scored.append((s, r))
    scored.sort(key=lambda x: x[0], reverse=True)
    if scored:
        # 相对截断：低于最高分一半的片段视为噪声
        top = scored[0][0]
        scored = [x for x in scored if x[0] >= top * 0.5]
    docs = {}
    for r in conn.execute("SELECT id, filename FROM kb_docs WHERE user_id=?", (user_id,)).fetchall():
        docs[r["id"]] = r["filename"]
    return [
        {
            "score": round(s, 4),
            "doc_id": r["doc_id"],
            "filename": docs.get(r["doc_id"], "未知文档"),
            "seq": r["seq"],
            "text": r["text"],
        }
        for s, r in scored[:top_k]
    ]


def build_context(results, max_chars=1600):
    """把检索片段拼成带编号的资料块，供 prompt 引用"""
    if not results:
        return "", []
    blocks, used = [], 0
    for i, r in enumerate(results, start=1):
        piece = f"[资料{i}]（来源：{r['filename']} 第{r['seq'] + 1}段）\n{r['text']}"
        if used + len(piece) > max_chars:
            break
        blocks.append(piece)
        used += len(piece)
    return "\n\n".join(blocks), blocks
