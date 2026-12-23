"""Portfolio values: a row for every trading day, the largest fall taken from all of them, and a download without other days."""
import datetime as dt
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import engine  # noqa: E402
import tri  # noqa: E402


def test_every_trading_day_counts_and_only_those_are_downloaded():
    days = [dt.date(2027, 3, 1) + dt.timedelta(days=i) for i in range(12)]
    days = [str(d) for d in days if d.weekday() < 5]
    px = dict(zip(days, [100, 100, 50, 100, 100, 100, 100, 100, 100, 100]))      # a one-day fall on a Wednesday
    flat = engine.Series([(d, 1.0) for d in days])
    evs = [dict(type="draw", date=days[0], id="A", ticker="A", name="A", seed={}, seq=0),
           dict(type="buy", date=days[0], id="A", portfolio="random", price=100, kind="entry", seq=1),
           dict(type="note", date="2027-03-06", text="A Saturday", seq=2)]
    data = dict(prices={"A": engine.Series(list(px.items()))}, SPY=flat, RSP=flat, TBILL=engine.Series([]))
    params = dict(stake=1000, commission=0, spread_tiers=[dict(min_cap=0, half_spread=0, label="All")], benchmark_half_spread=0,
                  sec_fee_per_million=0, taf_per_share=0, taf_max=0, entry_funding="cash_first")
    pf = engine.run(evs, data, params, "2027-03-14")["portfolios"]["random"]
    assert abs(pf["mdd"] + 0.5) < 0.001
    assert [r["d"] for r in tri.day_rows(pf["rows"], flat.d)] == days
    assert len(tri.day_rows(pf["rows"], None)) == len(pf["rows"]) > len(days)      # the sample record keeps every row


def test_the_chart_keeps_the_day_each_portfolio_began():
    rows = [dict(d=str(dt.date(2017, 1, 2) + dt.timedelta(days=i)), dep=1) for i in range(3000)]
    kept = {r["d"] for r in tri.chart_rows(rows, {"2017-05-10"})}
    assert "2017-05-10" in kept and "2017-05-11" not in kept
