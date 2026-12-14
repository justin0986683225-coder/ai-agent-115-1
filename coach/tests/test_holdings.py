import json

import pytest

import holdings


@pytest.fixture(autouse=True)
def tmp_holdings(tmp_path, monkeypatch):
    monkeypatch.setattr(holdings, "HOLDINGS_PATH", tmp_path / "h.json")


def test_new_average():
    assert holdings.new_average(100, 90.0, 100, 100.0) == (200, 95.0)
    total, avg = holdings.new_average(30, 96.0, 10, 92.0)
    assert total == 40 and avg == pytest.approx(95.0)


def test_buy_fee_has_minimum():
    assert holdings.buy_fee(1, 96.0) == 1                  # 96 × 0.0855% = 0.08 → 不足 1 元收 1 元
    assert holdings.buy_fee(36, 91.45) == 2                # 3292.2 × 0.0855% = 2.81 → 捨去成 2
    assert holdings.buy_fee(1000, 96.0) == 82              # 96000 × 0.0855% = 82.08
    assert holdings.buy_fee(1000, 96.0, discount=1.0) == 136  # 不打折 0.1425%


def test_set_buy_and_whatif_do_not_mix():
    holdings.cmd_set("0050", "30", "96")
    w = holdings.cmd_whatif("0050", "10", "92")
    assert w["after"] == {"shares": 40, "avg": 95.0, "avg_change_pct": pytest.approx(-1.04),
                          "avg_if_fee_included": pytest.approx(95.025)}
    assert holdings.load()["0050"]["shares"] == 30  # 試算不存檔
    b = holdings.cmd_buy("0050", "10", "92")
    assert b["after"] == {"shares": 40, "avg": 95.0}
    assert json.loads(holdings.HOLDINGS_PATH.read_text(encoding="utf-8"))["0050"]["shares"] == 40


def test_missing_holding_is_clear_error():
    assert "error" in json.loads(json.dumps({"error": "x"}))
    with pytest.raises(ValueError, match="set"):
        holdings.cmd_buy("0050", "1", "90")
    assert holdings.main(["buy", "0050", "1", "90"]) == 2


def test_position():
    closes = [(f"d{i}", float(p)) for i, p in enumerate(range(80, 101))]  # 80..100
    p = holdings.position(closes, 90.0)
    assert p["high_6m"] == 100 and p["low_6m"] == 80
    assert p["range_position_pct"] == 50.0
    assert p["from_high_pct"] == -10.0
    assert p["ma60"] == 90.0


def test_status_offline(monkeypatch):
    holdings.cmd_set("0050", "40", "95")
    monkeypatch.setattr(holdings.tools, "fetch_twse", lambda: {"0050": {"name": "元大台灣50", "price": 96.0, "time": "t"}})
    monkeypatch.setattr(holdings.tools, "fetch_closes", lambda c: [(f"d{i}", float(p)) for i, p in enumerate(range(80, 101))])
    monkeypatch.setattr(holdings, "flows_summary", lambda c: {"foreign_sum": -100, "trust_sum": 20, "foreign_streak": -2})
    s = holdings.cmd_status("0050")["holdings"][0]
    assert s["flows_5d"]["foreign_sum"] == -100
    assert s["vs_avg_pct"] == pytest.approx(1.05)
    assert s["unrealized"] == 40
    assert s["position"]["range_position_pct"] == 80.0


def test_tick_and_floor():
    assert holdings.tick(49.9) == 0.01 and holdings.tick(87) == 0.05
    assert holdings.floor_tick(86.93) == 86.9
    assert holdings.floor_tick(86.95) == 86.95


def test_quantile():
    assert holdings.quantile([1, 2, 3, 4, 5], 0.5) == 3
    assert holdings.quantile([0, 10], 0.25) == 2.5


def test_daily_returns_filters_split():
    closes = [("a", 100.0), ("b", 101.0), ("c", 25.25), ("d", 25.5)]  # 1 拆 4
    rs = holdings.daily_returns(closes)
    assert len(rs) == 2 and all(abs(r) < 0.02 for r in rs)


def test_build_plan():
    returns = [(-5 + i * 0.1) / 100 for i in range(101)]  # -5% .. +5%
    p = holdings.build_plan(100.0, returns, 10000, 3, {"shares": 100, "avg": 105.0})
    assert p["ranges"]["p50"]["price"] == 100.0
    assert p["ranges"]["p10"]["price"] == 96.0
    prices = [o["price"] for o in p["orders_example"]]
    assert prices == sorted(prices, reverse=True) and max(prices) <= 100.0
    assert p["orders_total"]["amount"] <= 10000
    assert p["if_all_filled"]["avg"] < 105.0
    assert p["no_chase_reference"]["p95_price"] == 104.5


def test_plan_bad_input():
    with pytest.raises(ValueError):
        holdings.cmd_plan("0050", "0")
    with pytest.raises(ValueError):
        holdings.cmd_plan("0050", "10000", "9")


def test_parse_t86_row():
    row = ['0050', '元大台灣50', '31,598,760', '20,114,749', '11,484,011', '0', '0', '0', '2,150,000', '0',
           '2,150,000', '-2,763,984', '7,891,013', '572,000', '7,319,013', '10,433,798', '20,516,795', '-10,082,997',
           '10,870,027']
    assert holdings.parse_t86_row(row) == {"foreign": 11484, "trust": 2150, "dealer": -2764, "total": 10870}


def test_streak():
    assert holdings.streak([5, -1, -2, -3]) == -3
    assert holdings.streak([-1, 2, 4]) == 2
    assert holdings.streak([3, 0]) == 0


def test_flows_offline(monkeypatch):
    row = ['0050', 'x'] + ['0'] * 2 + ['-2,000'] + ['0'] * 13 + ['-2,000']
    monkeypatch.setattr(holdings.tools, "_get_json", lambda url: {"stat": "OK", "data": [row]})
    monkeypatch.setattr(holdings.tools.time, "sleep", lambda s: None)
    f = holdings.cmd_flows("0050", "3")
    assert len(f["days"]) == 3 and f["sum"]["foreign"] == -6 and f["foreign_streak"] == -3


def test_status_survives_flows_error(monkeypatch):
    holdings.cmd_set("0050", "40", "95")
    monkeypatch.setattr(holdings.tools, "fetch_twse", lambda: {"0050": {"name": "元大台灣50", "price": 96.0, "time": "t"}})
    monkeypatch.setattr(holdings.tools, "fetch_closes", lambda c: [(f"d{i}", float(p)) for i, p in enumerate(range(80, 101))])

    def boom(c):
        raise TimeoutError("timed out")
    monkeypatch.setattr(holdings, "flows_summary", boom)
    s = holdings.cmd_status("0050")["holdings"][0]
    assert "flows_error" in s and s["unrealized"] == 40


def test_flows_summary(monkeypatch):
    row = ['0050', 'x'] + ['0'] * 2 + ['3,000'] + ['0'] * 5 + ['1,000'] + ['0'] * 7 + ['4,000']
    monkeypatch.setattr(holdings.tools, "_get_json", lambda url: {"stat": "OK", "data": [row]})
    monkeypatch.setattr(holdings.tools.time, "sleep", lambda s: None)
    f = holdings.flows_summary("0050", 2)
    assert f["days"] == 2 and f["foreign_sum"] == 6 and f["trust_sum"] == 2 and f["foreign_streak"] == 2


def test_buy_with_fee_goes_into_average():
    holdings.cmd_set("0050", "100", "100")
    r = holdings.cmd_buy("0050", "100", "90", "13")
    assert r["after"]["shares"] == 200
    assert r["after"]["avg"] == pytest.approx((10000 + 9000 + 13) / 200)
    assert holdings.load()["0050"]["fee_included"] is True


def test_buy_without_fee_shows_both_averages():
    holdings.cmd_set("0050", "100", "100")
    r = holdings.cmd_buy("0050", "100", "90")
    assert r["after"]["avg"] == 95.0
    assert r["avg_if_fee_included"] == pytest.approx((10000 + 9000 + r["estimated_fee"]) / 200, abs=1e-4)
    assert r["avg_if_fee_included"] > r["after"]["avg"]


def test_buy_negative_fee_rejected():
    holdings.cmd_set("0050", "100", "100")
    with pytest.raises(ValueError):
        holdings.cmd_buy("0050", "10", "90", "-1")


def test_whatif_shows_fee_average():
    holdings.cmd_set("0050", "100", "100")
    r = holdings.cmd_whatif("0050", "100", "90")
    assert r["after"]["avg_if_fee_included"] > r["after"]["avg"]
    assert holdings.load()["0050"]["avg"] == 100  # 試算不存檔


def _fake_returns():
    # 100 個單日漲跌：-5%..+4.9%，每 0.1% 一個，分位數容易算
    return [(-50 + i) / 1000 for i in range(100)]


def test_zone_of():
    ranges = {"p10": {"return_pct": -4.0}, "p25": {"return_pct": -2.5}, "p90": {"return_pct": 4.0},
              "p95": {"return_pct": 4.5}}
    assert holdings.zone_of(-4.5, ranges)["name"] == "大跌區"
    assert holdings.zone_of(-3.0, ranges)["name"] == "進場參考區"
    assert holdings.zone_of(0.0, ranges)["name"] == "一般"
    assert holdings.zone_of(4.2, ranges)["name"] == "偏高"
    assert holdings.zone_of(4.8, ranges)["name"] == "追高區"


def test_build_check_chasing_and_entry_lines():
    closes = [(f"d{i}", 100.0) for i in range(60)]
    c = holdings.build_check(104.8, ("d59", 100.0), _fake_returns(), closes, {"shares": 10, "avg": 110.0})
    assert c["change_pct"] == 4.8
    assert c["zone"]["name"] == "追高區"
    assert c["rank_pct"] == 99.0
    assert c["no_chase_lines"]["p90"] < 104.8
    prices = [e["price"] for e in c["entry_reference"]]
    assert prices == sorted(prices, reverse=True) and all(p < 100 for p in prices[1:])
    assert c["vs_your_avg_pct"] == pytest.approx(-4.73)


def test_build_check_dip_zone():
    closes = [(f"d{i}", 100.0) for i in range(60)]
    c = holdings.build_check(96.8, ("d59", 100.0), _fake_returns(), closes)
    assert c["zone"]["name"] == "進場參考區" and "vs_your_avg_pct" not in c


def test_reference_close(monkeypatch):
    monkeypatch.setattr(holdings, "roc_today", lambda: "115/12/07")
    closes = [("115/12/04", 96.4), ("115/12/07", 91.65)]
    assert holdings.reference_close(closes, market_open=True) == ("115/12/04", 96.4)
    assert holdings.reference_close(closes, market_open=False) == ("115/12/07", 91.65)
    assert holdings.reference_close(closes[:1], market_open=True) == ("115/12/04", 96.4)


def _offline_market(monkeypatch, price, last_date="115/12/07"):
    monkeypatch.setattr(holdings, "roc_today", lambda: "115/12/07")
    monkeypatch.setattr(holdings.tools, "fetch_twse", lambda: {"0050": {"price": price, "time": "t"}})
    rets = _fake_returns()
    closes, p = [("d0", 100.0)], 100.0
    for r in rets:
        p = p * (1 + r)
        closes.append(("d", p))
    closes[-1] = (last_date, 100.0)
    closes[-2] = ("115/12/04", 104.0)
    monkeypatch.setattr(holdings.tools, "fetch_closes", lambda c: closes)


def test_alert_triggers_on_todays_drop(monkeypatch):
    _offline_market(monkeypatch, 100.0)
    monkeypatch.setattr(holdings.tools, "market_note", lambda: "收盤")
    a = holdings.cmd_alert("0050", "3")
    assert a["reference_close"]["date"] == "115/12/04"
    assert a["change_pct"] == pytest.approx(-3.85) and a["triggered"] is True
    assert holdings.cmd_alert("0050", "5")["triggered"] is False


def test_alert_bad_threshold(monkeypatch):
    with pytest.raises(ValueError):
        holdings.cmd_alert("0050", "0")


def test_check_uses_given_price(monkeypatch):
    _offline_market(monkeypatch, 100.0)
    monkeypatch.setattr(holdings.tools, "market_note", lambda: None)
    c = holdings.cmd_check("0050", "105")
    assert c["price"] == 105.0 and c["reference_close"]["date"] == "115/12/04"
    assert "limits" in c and c["zone"]["name"]


# ---- 12/12 回測（老師 12/8 問：是否有覆盤、績效回測） ----

def test_harmonic_cost_equal_amount():
    # 每次投入同樣金額：100 元和 50 元各買一次，平均成本是 66.67 而不是 75
    assert holdings.harmonic_cost([100, 50]) == pytest.approx(200 / 3)
    assert holdings.harmonic_cost([]) is None


def _series(n, start=100.0):
    import math
    out, p = [], start
    for i in range(n):
        p *= 1 + 0.02 * math.sin(i * 1.3)  # 有漲有跌的固定序列
        out.append((f"115/{i // 20 + 1:02d}/{i % 20 + 1:02d}", round(p, 2)))
    return out


def test_backtest_rules_and_no_lookahead():
    closes = _series(200)
    bt = holdings.build_backtest(closes, window=60)
    names = [r["rule"] for r in bt["results"]]
    assert names[0] == "每天買一樣的金額" and bt["results"][0]["vs_every_day_pct"] == 0.0
    entry = next(r for r in bt["results"] if r["rule"].startswith("只在進場"))
    assert 0 < entry["buy_days"] < bt["results"][0]["buy_days"]
    # 改動最後一天的價格，不能影響前面每一天的分區（不偷看未來）
    changed = closes[:-1] + [(closes[-1][0], closes[-1][1] * 1.05)]
    a = holdings.build_backtest(closes[:-1], window=60)
    b = holdings.build_backtest(changed[:-1], window=60)
    assert a == b


def test_backtest_monthly_first_day():
    closes = _series(200)
    bt = holdings.build_backtest(closes, window=60)
    monthly = next(r for r in bt["results"] if r["rule"].startswith("每月"))
    months = {d for d, _ in closes[61:]}
    assert monthly["buy_days"] == len({d[:6] for d in months})


def test_backtest_skips_split_jump():
    closes = _series(150)
    closes[120] = (closes[120][0], closes[120][1] / 4)  # 假裝分割
    closes[121:] = [(d, c / 4) for d, c in closes[121:]]
    bt = holdings.build_backtest(closes, window=60)
    assert bt["results"][0]["buy_days"] == 150 - 61 - 1


def test_backtest_needs_enough_data_and_valid_months():
    with pytest.raises(ValueError):
        holdings.build_backtest(_series(50), window=60)
    with pytest.raises(ValueError):
        holdings.cmd_backtest("0050", "24")


def test_get_json_retries_then_succeeds(monkeypatch):
    import tools
    calls = []

    class Resp:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return b'{"ok": 1}'

    def flaky(req, timeout, context):
        calls.append(1)
        if len(calls) < 3:
            raise OSError("timed out")
        return Resp()
    monkeypatch.setattr(tools.urllib.request, "urlopen", flaky)
    monkeypatch.setattr(tools.time, "sleep", lambda s: None)
    assert tools._get_json("https://example.invalid") == {"ok": 1} and len(calls) == 3


def test_get_json_gives_up_after_retries(monkeypatch):
    import tools
    monkeypatch.setattr(tools.urllib.request, "urlopen", lambda req, timeout, context: (_ for _ in ()).throw(OSError("x")))
    monkeypatch.setattr(tools.time, "sleep", lambda s: None)
    with pytest.raises(OSError):
        tools._get_json("https://example.invalid")
