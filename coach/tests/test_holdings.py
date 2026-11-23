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
    assert holdings.buy_fee(1, 96.0) == 1
    assert holdings.buy_fee(1000, 96.0) == round(96000 * 0.001425)


def test_set_buy_and_whatif_do_not_mix():
    holdings.cmd_set("0050", "30", "96")
    w = holdings.cmd_whatif("0050", "10", "92")
    assert w["after"] == {"shares": 40, "avg": 95.0, "avg_change_pct": pytest.approx(-1.04)}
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
    s = holdings.cmd_status("0050")["holdings"][0]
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
