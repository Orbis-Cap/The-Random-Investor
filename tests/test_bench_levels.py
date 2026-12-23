"""Benchmarks keep their dividends: the total-return level is built from raw closes and the dividend paid on the
ex-date, so an ex-date is not a price drop, and days already stored never change."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "jobs"))
import prices


def day(d, close, div=0, split=1):
    return {"date": d + "T00:00:00.000Z", "close": close, "divCash": div, "splitFactor": split, "adjClose": 999}


def test_ex_date_keeps_the_dividend():
    rows = prices.bench_levels([], [day("2027-03-18", 600.0), day("2027-03-19", 598.0, div=2.0), day("2027-03-22", 598.0)])
    assert rows[0]["tr"] == 600.0
    assert abs(rows[1]["tr"] - 600.0) < 1e-9          # price fell by exactly the dividend: no loss
    assert abs(rows[2]["tr"] - 600.0) < 1e-9


def test_append_only_and_restartable(tmp_path):
    p = str(tmp_path / "SPY.csv")
    first = prices.bench_levels([], [day("2027-03-18", 600.0), day("2027-03-19", 606.0)])
    prices.write_bench(p, first)
    again = prices.bench_levels(prices.bench_rows(p), [day("2027-03-19", 1.0), day("2027-03-22", 612.0, div=3.0)])
    assert [r["date"] for r in again] == ["2027-03-18", "2027-03-19", "2027-03-22"]
    assert abs(again[1]["tr"] - 606.0) < 1e-6           # a stored day is never rewritten
    assert abs(again[2]["tr"] - 606.0 * 615.0 / 606.0) < 1e-6


def test_split_is_not_a_loss():
    rows = prices.bench_levels([], [day("2027-01-04", 400.0), day("2027-01-05", 200.0, split=2.0)])
    assert abs(rows[1]["tr"] - 400.0) < 1e-9


def test_old_adjusted_file_is_rebuilt(tmp_path):
    p = tmp_path / "RSP.csv"
    p.write_text("date,tr_level\n2026-12-11,190.1\n")
    assert prices.bench_rows(str(p)) == []


def test_missing_market_cap_pays_the_costliest_spread():
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
    import engine
    params = {"spread_tiers": [{"min_cap": 10e9, "half_spread": 0.0002}, {"min_cap": 0, "half_spread": 0.005}]}
    assert engine.half_spread(params, None) == 0.005
    assert engine.half_spread(params, 50e9) == 0.0002


def test_the_page_gets_the_index_prices_of_the_close_it_names(tmp_path, monkeypatch):
    import tri
    (tmp_path / "data" / "prices").mkdir(parents=True)
    for t, close in (("SPY", 728.7), ("RSP", 214.52)):
        (tmp_path / "data" / "prices" / f"{t}.csv").write_text(f"date,tr_level,close,div,split\n2026-12-21,1,1,0,1\n2026-12-22,2,{close},0,1\n")
    monkeypatch.setattr(tri, "ROOT", str(tmp_path))
    assert tri.bench_close(False, "2026-12-25") == {"SPY": 728.7, "RSP": 214.52}
    (tmp_path / "data" / "prices" / "RSP.csv").write_text("date,tr_level,close,div,split\n2026-12-21,1,1,0,1\n")
    assert tri.bench_close(False, "2026-12-25") == {"SPY": 728.7, "RSP": None}   # a day behind: never moved from the wrong close
