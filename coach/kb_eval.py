"""知識檢索準確度測試：每題有「答案一定會出現的關鍵字」，看前 1、前 3 段有沒有找到。

用法：python coach/kb_eval.py
題目在 coach/kb/eval_questions.json：[{"q": "問題", "must": ["關鍵字", ...]}, ...]
一段裡出現所有 must 關鍵字才算找到。
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import kb  # noqa: E402

QUESTIONS = kb.KB_DIR / "eval_questions.json"


def hit(passage, must):
    return all(m.replace(" ", "") in passage for m in must)


def evaluate(questions, docs=None):
    rows = []
    for item in questions:
        hits = kb.search(item["q"], 3, docs)
        rank = next((i + 1 for i, h in enumerate(hits) if hit(h["text"], item["must"])), None)
        rows.append({"q": item["q"], "rank": rank, "top_page": hits[0]["page"] if hits else None})
    n = len(rows)
    return {"questions": n,
            "hit_at_1": round(sum(r["rank"] == 1 for r in rows) / n * 100, 1),
            "hit_at_3": round(sum(r["rank"] is not None for r in rows) / n * 100, 1),
            "misses": [r["q"] for r in rows if r["rank"] is None], "rows": rows}


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    qs = json.loads(QUESTIONS.read_text(encoding="utf-8"))
    print(json.dumps(evaluate(qs), ensure_ascii=False, indent=2))
