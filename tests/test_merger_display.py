"""A holding that rolls into its acquirer in a stock merger (RW3) shows what it turned into, not a -100% loss."""
import json, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import engine

S = engine.Series
P = json.load(open(os.path.join(os.path.dirname(__file__), "..", "config", "params.json")))


def run(merger):
    evs = [dict(type="draw", date="2025-01-02", id="A", ticker="AAA", seed="x", market_cap=5e10),
           dict(type="buy", date="2025-01-02", portfolio="random", id="A", price=10.0, kind="entry"),
           dict(type="corporate", date="2025-06-02", id="A", action="stock_merger", new_id="B", new_ticker="BBB", **merger)]
    data = dict(prices={"A": S([("2025-01-02", 10), ("2025-05-30", 14)]), "B": S([("2025-06-02", 30), ("2025-12-01", 32)])},
                SPY=S([("2025-01-01", 100)]), RSP=S([("2025-01-01", 100)]), TBILL=S([]))
    return engine.run(evs, data, P, "2025-12-01")["portfolios"]["random"]


def test_stock_only():
    r = run(dict(ratio=0.5))
    a = next(p for p in r["positions"] if p["id"] == "A")
    sh = 1000 / (10 * 1.0002)
    assert a["exit"]["rolled_into"] == "B" and abs(a["value"] - round(sh * 0.5 * 30, 2)) < 0.01 and a["ret"] > 0
    assert abs(r["value"] - sh * 0.5 * 32) < 0.01                    # the portfolio value is unchanged by the display fix


def test_cash_and_stock():
    r = run(dict(ratio=0.25, new_price=30.0, cash_per_share=5.0))
    a = next(p for p in r["positions"] if p["id"] == "A")
    sh = 1000 / (10 * 1.0002)
    assert abs(a["value"] - round(sh * 5 + sh * 0.25 * 30, 2)) < 0.01
    assert abs(r["cash"] - sh * 5) < 0.01
