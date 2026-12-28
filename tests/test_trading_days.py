"""A row a price source sends for a day the exchange was shut is never stored, whichever source sends it."""
import datetime as dt, os, sys
import pytest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "jobs"))
import common, prices, pricesources

SHUT = {  # the exchange's own calendars, as in tests/market_hours.mjs
    2018: "01-01 01-15 02-19 03-30 05-28 07-04 09-03 11-22 12-05 12-25",
    2021: "01-01 01-18 02-15 04-02 05-31 07-05 09-06 11-25 12-24",
    2024: "01-01 01-15 02-19 03-29 05-27 06-19 07-04 09-02 11-28 12-25",
    2025: "01-01 01-09 01-20 02-17 04-18 05-26 06-19 07-04 09-01 11-27 12-25",
    2026: "01-01 01-19 02-16 04-03 05-25 06-19 07-03 09-07 11-26 12-25",
    2027: "01-01 01-18 02-15 03-26 05-31 06-18 07-05 09-06 11-25 12-24",
    2028: "01-17 02-21 04-14 05-29 06-19 07-04 09-04 11-23 12-25",
}


@pytest.mark.parametrize("year", SHUT)
def test_the_exchange_calendar(year):
    days = [dt.date(year, 1, 1) + dt.timedelta(days=i) for i in range(366)]
    got = [d.isoformat()[5:] for d in days if d.year == year and d.weekday() < 5 and not common.trading_day(d.isoformat())]
    assert " ".join(got) == SHUT[year]


def test_weekends_are_shut():
    assert [common.trading_day(f"2026-12-{n}") for n in range(24, 29)] == [True, False, False, False, True]


def row(d):
    return dict(date=d + "T00:00:00.000Z", close=10.0, divCash=0.0, splitFactor=1.0)


def test_a_holiday_row_is_dropped_from_every_source(monkeypatch):
    days = ["2026-12-24", "2026-12-25", "2026-12-28"]
    monkeypatch.setattr(prices, "KEY", "k")
    monkeypatch.setattr(prices, "get", lambda url, **k: [row(d) for d in days])
    assert [r["date"][:10] for r in prices.tiingo("KO", days[0])] == [days[0], days[2]]
    monkeypatch.setattr(prices, "get", lambda url, **k: [dict(row(days[1]), ticker="ko"), dict(row(days[2]), ticker="pep")])
    assert list(prices.tiingo_latest(["KO", "PEP"])) == ["PEP"]
    monkeypatch.setitem(pricesources.SOURCES, "yahoo", ("Yahoo Finance", (), True, lambda t, a, b: [dict(row(d), date=d) for d in days]))
    assert [r["date"] for r in pricesources.fetch("yahoo", "KO", days[0], days[2])] == [days[0], days[2]]


def test_christmas_night_stores_nothing(tmp_path, monkeypatch):
    """Both index funds and a holding, on the evening of a holiday whose row repeats the last close."""
    monkeypatch.setattr(prices, "PDIR", str(tmp_path))
    monkeypatch.setattr(prices, "KEY", "k")
    monkeypatch.setattr(prices, "get", lambda url, **k: [row("2026-12-23"), row("2026-12-24"), row("2026-12-25")])
    prices.benchmarks("2026-12-23")
    for b in ("SPY", "RSP"):
        assert [r["date"] for r in prices.bench_rows(str(tmp_path / f"{b}.csv"))] == ["2026-12-23", "2026-12-24"]
