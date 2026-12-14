"""公開說明書知識庫：把 coach/kb/ 裡的 PDF 切成段落，用中文雙字詞比對找出最相關的段落和頁碼。

不用向量資料庫：文件只有幾份、幾十頁，雙字詞＋BM25 就夠用，而且結果可以重現、可以測。
回傳的是原文段落和頁碼，Claude 只能根據這些段落回答並註明出處。

用法：
  python coach/kb.py build              讀 coach/kb/*.pdf，存成 coach/kb/index.json
  python coach/kb.py search "問題" [k]   回傳最相關的 k 段（預設 3）
"""
import json
import math
import re
import sys
from collections import Counter
from pathlib import Path

KB_DIR = Path(__file__).parent / "kb"
INDEX = KB_DIR / "index.json"
CHUNK = 220          # 每段大約幾個字
OVERLAP = 60         # 段落之間重疊，避免答案剛好被切斷
K1, B = 1.5, 0.75
STOP = set("的了是在和與或及之其於為以等者也而")


def clean(text):
    return re.sub(r"\s+", "", text)


def bigrams(text):
    t = [c for c in clean(text) if c not in STOP]
    grams = ["".join(t[i:i + 2]) for i in range(len(t) - 1)]
    words = re.findall(r"[A-Za-z]+|\d+(?:[.,]\d+)*%?", text)  # 英文和數字整個當一個詞
    return grams + [w.lower() for w in words]


def chunks(text, size=CHUNK, overlap=OVERLAP):
    t = clean(text)
    step = size - overlap
    return [t[i:i + size] for i in range(0, max(len(t) - overlap, 1), step)]


def build():
    import pymupdf  # 只有建索引時需要
    docs = []
    for pdf in sorted(KB_DIR.glob("*.pdf")):
        with pymupdf.open(pdf) as d:
            for page_no, page in enumerate(d, start=1):
                for c in chunks(page.get_text()):
                    if len(c) > 20:
                        docs.append({"doc": pdf.stem, "page": page_no, "text": c})
    INDEX.write_text(json.dumps(docs, ensure_ascii=False), encoding="utf-8")
    return {"built": True, "chunks": len(docs), "files": sorted({d["doc"] for d in docs})}


def load_index():
    if not INDEX.exists():
        raise ValueError("還沒有知識庫索引，請先執行 python coach/kb.py build")
    return json.loads(INDEX.read_text(encoding="utf-8"))


def search(query, k=3, docs=None):
    docs = docs if docs is not None else load_index()
    toks = [Counter(bigrams(d["text"])) for d in docs]
    n = len(docs)
    avg = sum(sum(t.values()) for t in toks) / max(n, 1)
    df = Counter(g for t in toks for g in t)
    q = set(bigrams(query))
    scored = []
    for d, t in zip(docs, toks):
        length = sum(t.values())
        s = 0.0
        for g in q:
            if g in t:
                idf = math.log(1 + (n - df[g] + 0.5) / (df[g] + 0.5))
                s += idf * t[g] * (K1 + 1) / (t[g] + K1 * (1 - B + B * length / avg))
        if s > 0:
            scored.append((s, d))
    scored.sort(key=lambda x: -x[0])
    return [{"score": round(s, 2), "doc": d["doc"], "page": d["page"], "text": d["text"]} for s, d in scored[:int(k)]]


def main(argv):
    try:
        if argv[:1] == ["build"]:
            out = build()
        elif argv[:1] == ["search"] and len(argv) >= 2:
            hits = search(argv[1], argv[2] if len(argv) > 2 else 3)
            out = {"query": argv[1], "hits": hits,
                   "rule": "只能根據 hits 的原文回答，並註明文件名和頁碼；hits 沒有答案就說公開說明書裡沒找到"}
        else:
            print(__doc__)
            return 1
    except ValueError as e:
        out = {"error": str(e)}
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if "error" not in out else 2


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main(sys.argv[1:]))
