"""持股均價與目前位置（給 Claude skill 呼叫的命令列工具）。

持股存在使用者自己電腦的 ~/.etf-coach/holdings.json，不進 GitHub。
輸出一律是 JSON，數字由程式計算，Claude 只負責解讀。僅供學習，非投資建議。

用法：
  python coach/holdings.py status [代號]           目前持股、現價、跟均價差多少、近半年位置
  python coach/holdings.py set 代號 股數 均價       第一次設定（照券商 App 庫存頁的數字）
  python coach/holdings.py buy 代號 股數 成交價 [手續費]  買完之後記一筆；給手續費（看成交回報）就算進均價
  python coach/holdings.py whatif 代號 股數 價格    試算：用這個價格買 N 股後新均價是多少（不存檔）
  python coach/holdings.py plan 代號 預算 [分批數]   明天的價格範圍、不追高參考、分批掛單示範（不存檔）
  python coach/holdings.py flows 代號 [天數]         最近幾個交易日外資、投信、自營商的買賣超（張）
  python coach/holdings.py check 代號 [價格]         想買時：這個價格算不算追高、哪些價位可以考慮進場（不存檔）
  python coach/holdings.py alert 代號 跌幅%          跌超過設定的幅度（例如 3）就回報 triggered: true
  python coach/holdings.py backtest 代號 [月數]      回測：過去幾個月照規則買 vs 每天買 vs 每月買一次，平均成本差多少
"""
import json
import os
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import tools  # noqa: E402

HOLDINGS_PATH = Path(os.environ.get("ETF_COACH_HOLDINGS", Path.home() / ".etf-coach" / "holdings.json"))
MA_DAYS = 60
LIMITS = [
    "均價是照你給的數字和成交價加權平均；記買進時有給手續費才會算進去。如果跟券商 App 的均價對不上，可能是 App 有把手續費算進去。",
    "近半年高低點和 60 日均價用的是證交所收盤價，沒有還原配息。",
    "這些數字只說明「現在在什麼位置」，不能預測之後會漲還是跌。",
]


def load():
    if HOLDINGS_PATH.exists():
        return json.loads(HOLDINGS_PATH.read_text(encoding="utf-8"))
    return {}


def save(data):
    HOLDINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    HOLDINGS_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def new_average(shares, avg, buy_shares, buy_price):
    """加權平均：買進之後的股數和均價。"""
    total = shares + buy_shares
    return total, (shares * avg + buy_shares * buy_price) / total


def pct(a, b):
    return round((a - b) / b * 100, 2)


FEE_DISCOUNT = 0.6  # 元大電子交易六折：0.1425% × 0.6 = 0.0855%（使用者 12/7 提供）
MIN_FEE = 1         # 零股每筆成交計算，不足 1 元以 1 元計


def buy_fee(shares, price, discount=FEE_DISCOUNT, min_fee=MIN_FEE):
    """每筆成交的手續費：金額 × 0.1425% × 折扣，不足 1 元收 1 元。
    小數點以下假設無條件捨去（台灣券商常見做法），第一次對照成交回報時要確認。"""
    return max(int(shares * price * tools.FEE_RATE * discount), min_fee)


def position(closes, price):
    """現價在近半年的位置：60 日均價、高低點、離高點幾 %、在區間的百分位。"""
    values = [c for _, c in closes]
    high, low = max(values), min(values)
    ma = statistics.mean(values[-MA_DAYS:])
    return {
        "period": f"{closes[0][0]}～{closes[-1][0]}（{len(values)} 個交易日）",
        "ma60": round(ma, 2),
        "vs_ma60_pct": pct(price, ma),
        "high_6m": high,
        "low_6m": low,
        "from_high_pct": pct(price, high),
        "range_position_pct": round((price - low) / (high - low) * 100, 1) if high > low else None,
        "range_position_meaning": "0% 代表在近半年最低點，100% 代表在最高點",
    }


def _need(data, code):
    if code not in data:
        raise ValueError(f"還沒有 {code} 的持股資料，請先用 set 設定股數和均價（看券商 App 的庫存頁）")
    return data[code]


def cmd_set(code, shares, avg):
    data = load()
    data[code] = {"shares": int(shares), "avg": float(avg), "updated": tools.now_tw().strftime("%Y-%m-%d %H:%M")}
    save(data)
    return {"saved": True, "code": code, **data[code], "file": str(HOLDINGS_PATH)}


def average_with_fee(shares, avg, buy_shares, buy_price, fee):
    """手續費算進成本：新均價 =（舊成本 + 這次成交金額 + 手續費）÷ 總股數。"""
    total = shares + buy_shares
    return total, (shares * avg + buy_shares * buy_price + fee) / total


def cmd_buy(code, shares, price, fee=None):
    data = load()
    h = _need(data, code)
    old = dict(h)
    shares, price = int(shares), float(price)
    estimated = buy_fee(shares, price)
    if fee is None:
        h["shares"], h["avg"] = new_average(h["shares"], h["avg"], shares, price)
        _, avg_fee = average_with_fee(old["shares"], old["avg"], shares, price, estimated)
    else:
        fee = float(fee)
        if fee < 0:
            raise ValueError("手續費不能是負的")
        h["shares"], h["avg"] = average_with_fee(h["shares"], h["avg"], shares, price, fee)
        h["fee_included"] = True
    h["avg"] = round(h["avg"], 4)
    h["updated"] = tools.now_tw().strftime("%Y-%m-%d %H:%M")
    save(data)
    out = {"saved": True, "code": code, "before": {"shares": old["shares"], "avg": old["avg"]},
           "after": {"shares": h["shares"], "avg": h["avg"]}, "limits": LIMITS[:1]}
    if fee is None:
        out["estimated_fee"] = estimated
        out["avg_if_fee_included"] = round(avg_fee, 4)
        out["fee_note"] = ("沒有給手續費，均價沒有算進去。手續費用 0.1425% × 六折（0.0855%）、不足 1 元收 1 元估算；"
                           "如果元大 App 的均價接近 avg_if_fee_included，代表 App 有算手續費，下次記帳請把成交回報的手續費一起給")
    else:
        out["fee"] = fee
        out["fee_note"] = "手續費已算進均價（照你給的金額）"
    return out


def cmd_whatif(code, shares, price):
    h = _need(load(), code)
    total, avg = new_average(h["shares"], h["avg"], int(shares), float(price))
    return {"saved": False, "code": code, "now": {"shares": h["shares"], "avg": h["avg"]},
            "if_buy": {"shares": int(shares), "price": float(price), "cost": round(int(shares) * float(price)),
                       "estimated_fee": buy_fee(int(shares), float(price))},
            "after": {"shares": total, "avg": round(avg, 4), "avg_change_pct": pct(avg, h["avg"]),
                      "avg_if_fee_included": round(average_with_fee(h["shares"], h["avg"], int(shares), float(price),
                                                                    buy_fee(int(shares), float(price)))[1], 4)},
            "limits": LIMITS[:1]}


def cmd_status(code=None):
    data = load()
    codes = [code] if code else list(data)
    if not codes:
        raise ValueError("還沒有任何持股資料，請先用 set 設定（看券商 App 的庫存頁）")
    quotes = tools.fetch_twse()
    out = []
    for c in codes:
        h = _need(data, c)
        q = quotes.get(c) or {}
        price = q.get("price")
        if not price:
            out.append({"code": c, **h, "error": "查不到現價"})
            continue
        item = {"code": c, "name": q.get("name"), "shares": h["shares"], "avg": h["avg"],
                "price": price, "data_time": q.get("time"), "market_note": tools.market_note(),
                "vs_avg_pct": pct(price, h["avg"]),
                "unrealized": round((price - h["avg"]) * h["shares"]),
                "market_value": round(price * h["shares"])}
        try:
            item["position"] = position(tools.fetch_closes(c), price)
        except Exception as e:  # 歷史資料抓不到不影響均價那部分
            item["position_error"] = f"歷史股價抓不到：{e}"
        try:
            item["flows_5d"] = flows_summary(c)
        except Exception as e:  # 法人資料抓不到也不影響其他部分
            item["flows_error"] = f"三大法人買賣超抓不到：{e}"
        out.append(item)
    return {"holdings": out, "limits": LIMITS, "updated": {c: data[c].get("updated") for c in codes}}


PLAN_QUANTILES = {"p05": 0.05, "p10": 0.10, "p25": 0.25, "p50": 0.50, "p75": 0.75, "p90": 0.90, "p95": 0.95}
PLAN_LABELS = {"p05": "大跌日（最差的 5% 天）", "p10": "偏跌日（最差的 10% 天）", "p25": "小跌（最差的 25% 天）",
               "p50": "中間值", "p75": "小漲（最好的 25% 天）", "p90": "偏漲日（最好的 10% 天）",
               "p95": "大漲日（最好的 5% 天）"}
TIER_LEVELS = {1: ["p25"], 2: ["p50", "p10"], 3: ["p50", "p25", "p10"], 4: ["p50", "p25", "p10", "p05"]}
PLAN_LIMITS = [
    "價格範圍是用過去半年的單日漲跌幅換算，只說明「通常會落在哪裡」，不能預測明天。",
    "最近波動比半年平均大時，明天出現兩端價格的機會也比較高。",
    "限價單沒跌到掛價就不會成交；零股成交量比整張少，成交價可能跟整張有差。",
    "收盤價沒有還原配息；均價沒有含手續費。",
]


def tick(price):
    """ETF 升降單位：未滿 50 元 0.01，50 元以上 0.05。"""
    return 0.01 if price < 50 else 0.05


def floor_tick(price):
    t = tick(price)
    return round(int(price / t + 1e-9) * t, 2)


def daily_returns(closes):
    values = [c for _, c in closes]
    return [b / a - 1 for a, b in zip(values, values[1:]) if abs(b / a - 1) <= 0.11]  # 濾掉分割造成的假跳動


def quantile(sorted_values, q):
    """線性內插的分位數。"""
    pos = (len(sorted_values) - 1) * q
    lo = int(pos)
    hi = min(lo + 1, len(sorted_values) - 1)
    return sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * (pos - lo)


def build_plan(base, returns, budget, tiers, holding=None):
    """把單日漲跌幅分布換算成明天的價格範圍，並把預算平均分給幾檔限價單。"""
    rs = sorted(returns)
    ranges = {k: {"label": PLAN_LABELS[k], "return_pct": round(quantile(rs, q) * 100, 2),
                  "price": round(base * (1 + quantile(rs, q)), 2)} for k, q in PLAN_QUANTILES.items()}
    per = budget / tiers
    orders, spent, shares = [], 0, 0
    for k in TIER_LEVELS[tiers]:
        price = floor_tick(min(ranges[k]["price"], base))
        n = int(per // price)
        orders.append({"level": ranges[k]["label"], "price": price, "shares": n, "amount": round(n * price)})
        spent += n * price
        shares += n
    recent = returns[-20:]
    plan = {
        "base_price": base,
        "ranges": ranges,
        "volatility": {"daily_std_6m_pct": round(statistics.stdev(returns) * 100, 2),
                       "daily_std_20d_pct": round(statistics.stdev(recent) * 100, 2) if len(recent) > 1 else None,
                       "last_5_days_pct": [round(r * 100, 2) for r in returns[-5:]]},
        "no_chase_reference": {"p90_price": ranges["p90"]["price"], "p95_price": ranges["p95"]["price"],
                               "meaning": "超過 p90 是過去半年前 10% 的大漲日，超過 p95 是前 5%；上限設多少由使用者決定"},
        "orders_example": orders,
        "orders_total": {"shares": shares, "amount": round(spent), "left": round(budget - spent)},
        "orders_meaning": "示範：預算平均分給每一檔，價格取自上面的分布，不是建議價",
    }
    if holding and shares:
        total, avg = new_average(holding["shares"], holding["avg"], shares, spent / shares)
        plan["if_all_filled"] = {"shares": total, "avg": round(avg, 4), "avg_change_pct": pct(avg, holding["avg"])}
    return plan


def cmd_plan(code, budget, tiers="3"):
    budget, tiers = float(budget), int(tiers)
    if budget <= 0 or tiers not in TIER_LEVELS:
        raise ValueError("預算要大於 0，分批數要是 1～4")
    q = tools.fetch_twse().get(code) or {}
    base = q.get("price")
    if not base:
        raise ValueError(f"查不到 {code} 的現價")
    closes = tools.fetch_closes(code)
    returns = daily_returns(closes)
    if len(returns) < 60:
        raise ValueError("歷史資料不足 60 天，無法估計漲跌幅分布")
    plan = build_plan(base, returns, budget, tiers, load().get(code))
    return {"code": code, "data_time": q.get("time"), "market_note": tools.market_note(),
            "period": f"{closes[0][0]}～{closes[-1][0]}（{len(returns)} 個單日漲跌）", **plan, "limits": PLAN_LIMITS}


CHECK_LIMITS = [
    "「追高」和「進場參考」都是用過去半年的單日漲跌幅分布畫的線，只說明這個價格在歷史上算常見還是少見，不是買賣建議。",
    "要不要買、買多少由你決定；這些線不能預測之後會漲還是跌。",
    "收盤價沒有還原配息。",
]
ZONES = [  # (上界分位數, 名稱, 說明)；由低到高
    ("p10", "大跌區", "跌幅跟過去半年最差的 10% 天一樣或更深"),
    ("p25", "進場參考區", "跌幅在過去半年最差的 10%～25% 天之間"),
    ("p90", "一般", "漲跌在平常的範圍內"),
    ("p95", "偏高", "漲幅已經是過去半年前 10% 的大漲日"),
    (None, "追高區", "漲幅已經是過去半年前 5% 的大漲日"),
]


def roc_today():
    t = tools.now_tw().date()
    return f"{t.year - 1911}/{t.month:02d}/{t.day:02d}"


def reference_close(closes, market_open):
    """跟哪一天的收盤比：盤中跟昨天收盤比；收盤後或休市，跟最後一個收盤比（等於替下一個交易日做準備）。"""
    if market_open and len(closes) > 1 and closes[-1][0] == roc_today():
        return closes[-2]
    return closes[-1]


def zone_of(change, ranges):
    for key, name, meaning in ZONES:
        if key is None or change <= ranges[key]["return_pct"]:
            return {"name": name, "meaning": meaning}


def build_check(price, ref, returns, closes, holding=None):
    rs = sorted(returns)
    ref_date, ref_price = ref
    ranges = {k: {"return_pct": round(quantile(rs, q) * 100, 2),
                  "price": round(ref_price * (1 + quantile(rs, q)), 2)} for k, q in PLAN_QUANTILES.items()}
    change = pct(price, ref_price)
    rank = round(sum(r * 100 <= change for r in rs) / len(rs) * 100, 1)
    out = {
        "price": price,
        "reference_close": {"date": ref_date, "price": ref_price},
        "change_pct": change,
        "rank_pct": rank,
        "rank_meaning": f"過去半年有 {rank}% 的交易日漲跌幅小於或等於這次",
        "zone": zone_of(change, ranges),
        "no_chase_lines": {"p90": ranges["p90"]["price"], "p95": ranges["p95"]["price"],
                           "meaning": "超過 p90 等於過去半年前 10% 的大漲日，超過 p95 是前 5%"},
        "entry_reference": [{"level": PLAN_LABELS[k], "price": floor_tick(ranges[k]["price"])}
                            for k in ("p50", "p25", "p10", "p05")],
        "entry_meaning": "從昨天收盤（收盤後則是今天收盤）往下，依過去半年跌幅分布畫的價位，不是建議價",
        "position": position(closes, price),
    }
    if holding:
        out["vs_your_avg_pct"] = pct(price, holding["avg"])
    return out


def _check_inputs(code, price=None):
    q = tools.fetch_twse().get(code) or {}
    now_price = q.get("price")
    price = float(price) if price is not None else now_price
    if not price:
        raise ValueError(f"查不到 {code} 的現價，請直接給想買的價格")
    closes = tools.fetch_closes(code)
    returns = daily_returns(closes)
    if len(returns) < 60:
        raise ValueError("歷史資料不足 60 天，無法估計漲跌幅分布")
    note = tools.market_note()
    return q, price, closes, returns, note


def cmd_check(code, price=None):
    q, price, closes, returns, note = _check_inputs(code, price)
    result = build_check(price, reference_close(closes, note is None), returns, closes, load().get(code))
    return {"code": code, "data_time": q.get("time"), "market_note": note, **result, "limits": CHECK_LIMITS}


def cmd_alert(code, drop_pct):
    drop = abs(float(drop_pct))
    if not 0 < drop <= 10:
        raise ValueError("跌幅要介於 0～10（%），例如 3")
    q, price, closes, returns, note = _check_inputs(code)
    ref = reference_close(closes, True)  # 一律算「今天」的跌幅：收盤後也跟前一天收盤比
    change = pct(price, ref[1])
    return {"code": code, "price": price, "data_time": q.get("time"), "market_note": note,
            "reference_close": {"date": ref[0], "price": ref[1]}, "change_pct": change,
            "threshold_pct": -drop, "triggered": change <= -drop,
            "meaning": f"跌幅達 {drop}% 才算觸發；觸發只代表跌到你設的幅度，不代表該買",
            "entry_reference": build_check(price, ref, returns, closes)["entry_reference"],
            "limits": CHECK_LIMITS[1:]}


T86_URL = "https://www.twse.com.tw/rwd/zh/fund/T86?date={d}&selectType=ALLBUT0999&response=json"
FLOW_LIMITS = [
    "三大法人買賣超是證交所盤後統計，當天收盤後才有，單位換算成張（1 張 = 1,000 股）。",
    "外資買賣 0050 可能是避險、套利或資產配置，看得到「誰在買賣」，看不到「為什麼」。",
    "過去的買賣超不能預測之後的價格。",
]


def parse_t86_row(row):
    """證交所 T86 一列 → 各法人買賣超（張）。欄位順序見 T86 的 fields。"""
    lots = lambda x: round(int(str(x).replace(",", "")) / 1000)
    return {"foreign": lots(row[4]) + lots(row[7]), "trust": lots(row[10]), "dealer": lots(row[11]), "total": lots(row[18])}


def streak(values):
    """最近連續同方向的天數：正數 = 連買、負數 = 連賣。"""
    n, sign = 0, 0
    for v in reversed(values):
        s = (v > 0) - (v < 0)
        if s == 0 or (sign and s != sign):
            break
        sign, n = s, n + 1
    return n * sign


def fetch_flows(code, days):
    """往回找 days 個有資料的交易日，回傳由舊到新的各法人買賣超（張）。"""
    rows, day, tries = [], tools.now_tw().date(), 0
    while len(rows) < days and tries < days * 2 + 6:
        tries += 1
        if day.weekday() < 5:
            d = tools._get_json(T86_URL.format(d=day.strftime("%Y%m%d")))
            if d.get("stat") == "OK":
                hit = next((r for r in d.get("data", []) if r[0].strip() == code), None)
                if hit:
                    rows.append({"date": day.isoformat(), **parse_t86_row(hit)})
            tools.time.sleep(2)  # 證交所有頻率限制
        day -= tools.timedelta(days=1)
    if not rows:
        raise ValueError(f"查不到 {code} 的三大法人買賣超")
    rows.reverse()
    return rows


def flows_summary(code, days=5):
    """status 用的一行摘要：近幾日外資、投信合計和外資連續買賣天數。"""
    rows = fetch_flows(code, days)
    return {"days": len(rows), "from": rows[0]["date"], "to": rows[-1]["date"],
            "foreign_sum": sum(r["foreign"] for r in rows), "trust_sum": sum(r["trust"] for r in rows),
            "foreign_streak": streak([r["foreign"] for r in rows]),
            "meaning": "單位是張；正數是買超、負數是賣超；foreign_streak 負數代表外資連續賣超幾天"}


def cmd_flows(code, days="10"):
    days = int(days)
    if not 1 <= days <= 20:
        raise ValueError("天數要是 1～20")
    rows = fetch_flows(code, days)
    total = {k: sum(r[k] for r in rows) for k in ("foreign", "trust", "dealer", "total")}
    return {"code": code, "unit": "張", "days": rows, "sum": total,
            "foreign_streak": streak([r["foreign"] for r in rows]),
            "foreign_streak_meaning": "正數是外資連續買超的天數，負數是連續賣超的天數",
            "limits": FLOW_LIMITS}


WINDOW_DAYS = 120  # 回測時每一天只用「前 120 個交易日」（約半年）畫線，不偷看未來
BACKTEST_LIMITS = [
    "假設每次都用當天收盤價成交、股數可以有小數；實際零股是整股、限價單不一定成交。",
    "沒算手續費（每種買法的筆數不同，筆數多的實際成本會再高一點）。收盤價沒有還原配息。",
    "只是過去這段期間的結果，換一段期間結論可能相反；不能拿來預測之後。",
]


def harmonic_cost(prices):
    """每次投入同樣金額時的平均成本（調和平均）。"""
    return len(prices) / sum(1 / p for p in prices) if prices else None


def build_backtest(closes, window=WINDOW_DAYS):
    """在 closes[window+1:] 這段期間，比較幾種買法的平均成本。每天的分區只用那天以前的資料。"""
    values = [c for _, c in closes]
    if len(values) < window + 20:
        raise ValueError(f"資料不足：至少要 {window + 20} 個交易日")
    days = []
    for i in range(window + 1, len(values)):
        past = sorted(daily_returns(closes[i - window - 1:i]))
        r = values[i] / values[i - 1] - 1
        if abs(r) > 0.11:  # 分割造成的假跳動，不算
            continue
        days.append({"date": closes[i][0], "close": values[i], "ret": r,
                     "entry": r <= quantile(past, 0.25), "chase": r >= quantile(past, 0.90)})
    month_first = []
    for d in days:
        if not month_first or month_first[-1]["date"][:6] != d["date"][:6]:
            month_first.append(d)
    every = harmonic_cost([d["close"] for d in days])
    rules = {
        "每天買一樣的金額": [d["close"] for d in days],
        "每月第一個交易日買": [d["close"] for d in month_first],
        "避開追高（漲幅前 10% 的日子不買）": [d["close"] for d in days if not d["chase"]],
        "只在進場參考區以下買（跌幅最差 25% 的日子）": [d["close"] for d in days if d["entry"]],
    }
    results = []
    for name, prices in rules.items():
        cost = harmonic_cost(prices)
        results.append({"rule": name, "buy_days": len(prices),
                        "avg_cost": round(cost, 2) if cost else None,
                        "vs_every_day_pct": pct(cost, every) if cost else None})
    last = values[-1]
    return {"period": f"{days[0]['date']}～{days[-1]['date']}（{len(days)} 個交易日）",
            "last_close": last, "results": results,
            "meaning": "總金額一樣，平均成本越低越好；vs_every_day_pct 是負的代表比每天買便宜"}


def cmd_backtest(code, months="6"):
    months = int(months)
    if not 3 <= months <= 12:
        raise ValueError("回測月數要在 3～12 之間")
    closes = tools.fetch_closes(code, months + 7)  # 多抓約 6 個月（120 個交易日）給第一天畫線
    return {"code": code, **build_backtest(closes), "limits": BACKTEST_LIMITS}


COMMANDS = {"status": cmd_status, "set": cmd_set, "buy": cmd_buy, "whatif": cmd_whatif, "plan": cmd_plan,
            "flows": cmd_flows, "check": cmd_check, "alert": cmd_alert, "backtest": cmd_backtest}


def main(argv):
    if not argv or argv[0] not in COMMANDS:
        print(__doc__)
        return 1
    try:
        result = COMMANDS[argv[0]](*argv[1:])
    except (ValueError, TypeError) as e:
        result = {"error": str(e)}
    except Exception as e:
        result = {"error": f"連線或資料錯誤：{type(e).__name__}: {e}"}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if "error" not in result else 2


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main(sys.argv[1:]))
