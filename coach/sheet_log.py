"""把每一輪對話寫進 Google Sheet（透過 Apps Script 網頁應用程式，見 sheet_logger.gs）。

沒設定 SHEET_WEBHOOK_URL 就不記錄。記錄失敗不影響聊天。不記錄任何 API key。
"""
import json
import os
import threading
import urllib.request

from tools import now_tw

MAX_TEXT = 2000  # Google Sheet 一格放太長不好讀


def _short(value, limit=MAX_TEXT):
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return text if len(text) <= limit else text[:limit] + "…"


def build_record(session_id, question, answer, trace, model, own_key):
    """整理成一列：時間、對話編號、模型、問題、回答、工具、護欄、錯誤、token、秒數、是否自備金鑰。"""
    tools = [{"name": s["name"], "args": s["args"], "blocked": s.get("blocked", False)}
             for s in trace if s["type"] == "tool"]
    errors = [s["result"]["error"] for s in trace if s["type"] == "tool" and "error" in s["result"]]
    return {
        "time": now_tw().strftime("%Y-%m-%d %H:%M:%S"),
        "session": session_id,
        "model": model,
        "question": _short(question),
        "answer": _short(answer),
        "tools": _short(tools),
        "blocked": any(t["blocked"] for t in tools),
        "errors": _short(errors) if errors else "",
        "tokens": sum((s.get("tokens") or {}).get("total", 0) for s in trace),
        "seconds": round(sum(s["seconds"] for s in trace), 2),
        "own_key": bool(own_key),
    }


def send(record, timeout=8):
    """送出一列；成功回傳 True。Apps Script 會檢查 token，避免別人亂寫你的 Sheet。"""
    url = os.environ.get("SHEET_WEBHOOK_URL")
    if not url:
        return False
    body = json.dumps({"token": os.environ.get("SHEET_TOKEN", ""), **record}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8") or "{}").get("ok") is True
    except Exception:  # 網路、權限、格式錯誤都不能讓聊天壞掉
        return False


def send_async(record):
    """在背景送出，使用者不用等 Sheet 寫完。"""
    threading.Thread(target=send, args=(record,), daemon=True).start()
