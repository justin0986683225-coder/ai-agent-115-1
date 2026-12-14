"""ETF 定期定額行為教練：Streamlit 聊天介面。執行：streamlit run coach/app.py"""
import os
import uuid
from pathlib import Path

import httpx
import streamlit as st
from dotenv import load_dotenv
from google.genai import errors

import agent
import sheet_log
from tools import now_tw

load_dotenv(Path(__file__).parent / ".env")  # 不管從哪個資料夾啟動都讀 coach/.env
SETTINGS = ("GEMINI_API_KEY", "GEMINI_MODEL", "SHEET_WEBHOOK_URL", "SHEET_TOKEN", "SESSION_LIMIT", "DAILY_LIMIT")
try:  # 部署到 Streamlit Community Cloud 時，設定放在 Secrets；本機沒有就跳過
    for name in SETTINGS:
        if name in st.secrets:
            os.environ.setdefault(name, str(st.secrets[name]))
except Exception:
    pass
SESSION_LIMIT = int(os.environ.get("SESSION_LIMIT", 15))  # 每次對話最多幾題
DAILY_LIMIT = int(os.environ.get("DAILY_LIMIT", 200))     # 全部人一天共用的題數，避免免費額度被用光

st.set_page_config(page_title="ETF 行為教練", page_icon="📈")
st.title("ETF 定期定額行為教練")
st.caption("只提醒成本和風險，決定權在你。僅供課程學習，非投資建議。"
           "為了改進教練，你的問題和回答會匿名記錄在 Google Sheet；免費額度的對話也可能被 Google 用來改進產品，"
           "請不要輸入個人資料或帳戶資訊。")
st.info("這是體驗版，只能查折溢價、比較買進管道、融資風險。完整功能（記住持股、明天的分批計畫、追高線、回測）"
        "在 Claude skill 版，安裝方法見 [GitHub](https://github.com/justin0986683225-coder/ai-agent-115-1)。")

with st.sidebar:
    st.markdown("**自備金鑰（選填）**")
    own_key = st.text_input("你自己的 Gemini API key", type="password",
                            help="填了就用你自己的額度，不佔大家共用的每日題數。金鑰只用在這次連線，不會被記錄。")
    st.caption(f"每次對話最多 {SESSION_LIMIT} 題，重新整理頁面會開新對話。")

client = agent.make_client(own_key or None)
if client is None:
    st.warning("找不到 GEMINI_API_KEY。請到 Google AI Studio 申請，再把 coach/.env.example 複製成 coach/.env 填進去，或在左邊填你自己的 key。")
    st.stop()

st.session_state.setdefault("history", [])
st.session_state.setdefault("messages", [])
st.session_state.setdefault("asked", 0)
st.session_state.setdefault("session_id", uuid.uuid4().hex[:8])


@st.cache_resource
def daily_usage():
    """所有使用者共用的今日題數（存在伺服器記憶體，重啟會歸零）。"""
    return {"date": "", "count": 0}


def daily_left():
    usage = daily_usage()
    today = now_tw().date().isoformat()
    if usage["date"] != today:
        usage.update(date=today, count=0)
    return DAILY_LIMIT - usage["count"]


def show_trace(trace):
    """把 agent 每一步做了什麼攤開來看（可觀測性）。"""
    with st.expander("執行紀錄"):
        for step in trace:
            used = step.get("tokens")
            note = f"，輸入 {used['input']}／輸出 {used['output']}／思考 {used['thinking']} token" if used else ""
            if step["type"] == "tool":
                title = "護欄擋下工具" if step.get("blocked") else "呼叫工具"
                st.markdown(f"**{title} `{step['name']}`**（模型思考 {step['seconds']} 秒{note}）")
                st.json({"參數": step["args"], "結果": step["result"]})
            else:
                st.markdown(f"**產生回答**（{step['seconds']} 秒{note}）")
        st.markdown(f"**這輪總共 {sum((s.get('tokens') or {}).get('total', 0) for s in trace)} token**")


def answer(prompt):
    """檢查次數上限後呼叫教練；回傳 (回答, 執行紀錄)。"""
    if st.session_state.asked >= SESSION_LIMIT:
        return f"這次對話已經問了 {SESSION_LIMIT} 題，重新整理頁面可以開新對話。", []
    if not own_key and daily_left() <= 0:
        return "今天大家共用的免費額度用完了，明天再來，或在左邊填你自己的 Gemini key。", []
    st.session_state.asked += 1
    if not own_key:
        daily_usage()["count"] += 1
    try:
        with st.spinner("教練查資料中…"):
            text, trace, st.session_state.history = agent.run_turn(
                client, agent.current_model(), st.session_state.history, prompt)
    except errors.APIError as e:
        text, trace = (f"呼叫 Gemini 失敗（{e.code}）：{e.message}。"
                       "429 代表免費額度用完或太頻繁；503、504 代表 Gemini 太忙。等一下再送一次。"), []
    except httpx.TransportError as e:
        text, trace = f"連線到 Gemini 時中斷或逾時（{type(e).__name__}），這題沒有回答，請再送一次。", []
    sheet_log.send_async(sheet_log.build_record(
        st.session_state.session_id, prompt, text, trace, agent.current_model(), own_key))
    return text, trace


for m in st.session_state.messages:
    with st.chat_message(m["role"]):
        st.markdown(m["content"])
        if m.get("trace"):
            show_trace(m["trace"])

if prompt := st.chat_input("例如：0050 現在有溢價嗎？"):
    st.session_state.messages.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)
    with st.chat_message("assistant"):
        text, trace = answer(prompt)
        st.markdown(text)
        if trace:
            show_trace(trace)
    st.session_state.messages.append({"role": "assistant", "content": text, "trace": trace})
