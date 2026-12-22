"""Tonight's closes in one request (prices.tiingo_latest): every holding gets its close whatever the one-by-one budget,
the record comes out the same as reading each company alone, and nothing is lost when the request fails or a day is missing."""
import json, os, sys, urllib.error
import pytest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "jobs"))
import common, ledger, prices

DAYS = ["2026-03-02", "2026-03-03", "2026-03-04", "2026-03-05", "2026-03-06", "2026-03-09", "2026-03-10"]
N = 130          # more than one batch, and three times the one-by-one budget
IDS = [f"C{i:03d}" for i in range(N)]


def row(t, d):
    i = int(t[1:]) if t[1:].isdigit() else 500
    r = dict(date=d + "T00:00:00.000Z", close=100.0 + i, divCash=0.0, splitFactor=1.0)
    if t == "T007" and d == "2026-03-09":
        r["divCash"] = 0.5
    if t == "T120" and d == "2026-03-10":
        r.update(splitFactor=2.0, close=(100.0 + i) / 2)
    return r


@pytest.fixture
def world(tmp_path, monkeypatch):
    def build(name):
        root = tmp_path / name
        for d in ("config", "events", "data/prices", "data/rates"):
            os.makedirs(root / d)
        (root / "config" / "mode.json").write_text('{"mode": "live"}')
        for m in (common, prices):
            monkeypatch.setattr(m, "ROOT", str(root))
        monkeypatch.setattr(prices, "PDIR", str(root / "data" / "prices"))
        for i, c in enumerate(IDS):
            ledger.append(str(root), dict(type="draw", date=DAYS[0], id=c, ticker=f"T{i:03d}", name=c, seed="x"))
        for i, c in enumerate(IDS):
            ledger.append(str(root), dict(type="buy", date=DAYS[1], portfolio="random", id=c, price=100.0 + i))
            (root / "data" / "prices" / f"{c}.csv").write_text("date,close\n" + "".join(f"{d},{100.0 + i}\n" for d in DAYS[1:5]))
        return root
    monkeypatch.setattr(prices, "tbill", lambda: None)
    monkeypatch.setattr(ledger, "today_utc", lambda: "2026-12-22")
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.setattr(prices, "KEY", "k")
    return build


def night(monkeypatch, day, batch=True, alone=lambda t: None, budget="45"):
    """One run on the evening of `day`. Returns the tickers read one by one and the number of batch requests."""
    one, many = [], []
    seen = [d for d in DAYS if d <= day]

    def tiingo(t, start):
        one.append(t); alone(t)
        return [row(t, d) for d in seen if d >= start]

    def get(url, **k):
        assert "/tiingo/daily/prices?tickers=" in url
        many.append(url)
        if not batch:
            return {"detail": "Please upgrade"}
        return [dict(row(t, day), ticker=t.lower()) for t in url.split("tickers=")[1].split("&")[0].split(",")]
    monkeypatch.setattr(prices, "tiingo", tiingo)
    monkeypatch.setattr(prices, "get", get)
    monkeypatch.setattr(prices, "today", lambda: day)
    monkeypatch.setenv("TRI_TIINGO_BUDGET", budget)
    prices.main()
    return [t for t in one if t not in ("SPY", "RSP")], len(many)


def record(root):
    return [{k: v for k, v in e.items() if not k.startswith("_") and k not in ("seq", "prev", "hash", "ts", "at")} for e in ledger.load(str(root))]


def lasts(root):
    return {(root / "data" / "prices" / f"{c}.csv").read_text().strip().split("\n")[-1][:10] for c in IDS}


def test_every_holding_in_one_pass_within_the_budget(world, monkeypatch):
    root = world("a")
    one, many = night(monkeypatch, "2026-03-09")
    assert lasts(root) == {"2026-03-09"} and many == 2 and 2 + many + len(one) <= 45
    again, _ = night(monkeypatch, "2026-03-09")
    assert not set(one) & set(again)                  # the longer readings take turns


def test_same_record_as_reading_each_company_alone(world, monkeypatch):
    root = world("batch")
    for d in DAYS[5:]:
        night(monkeypatch, d)
    a, files = record(root), {c: (root / "data" / "prices" / f"{c}.csv").read_text() for c in IDS}
    root = world("alone")
    for d in DAYS[5:]:
        night(monkeypatch, d, batch=False, budget="500")
    assert {c: (root / "data" / "prices" / f"{c}.csv").read_text() for c in IDS} == files
    key = lambda e: json.dumps(e, sort_keys=True)
    assert sorted(map(key, a)) == sorted(map(key, record(root)))
    assert [(e["id"], e["date"]) for e in a if e["type"] in ("dividend", "split")] == [("C007", "2026-03-09"), ("C120", "2026-03-10")]


def test_a_missed_night_is_filled_day_by_day(world, monkeypatch):
    """With 9 March missing, the row for the 10th alone would leave a hole, so those companies are read one by one."""
    root = world("a")
    one, _ = night(monkeypatch, "2026-03-10")
    assert len(one) == 41                             # 45 less SPY, RSP and two batches
    for t in one:
        days = [r[:10] for r in (root / "data" / "prices" / f"C{t[1:]}.csv").read_text().split("\n")[1:] if r]
        assert days == DAYS[1:]
    assert lasts(root) == {"2026-03-06", "2026-03-10"}


def test_the_old_way_still_works_when_the_batch_is_refused(world, monkeypatch):
    root = world("a")
    one, _ = night(monkeypatch, "2026-03-09", batch=False)
    assert len(one) == 41 and lasts(root) == {"2026-03-06", "2026-03-09"}


def test_tonights_close_counts_when_the_longer_reading_fails(world, monkeypatch):
    root = world("a")
    def down(t):
        if t not in ("SPY", "RSP"):
            raise urllib.error.URLError("down")
    night(monkeypatch, "2026-03-09", alone=down)
    assert lasts(root) == {"2026-03-09"}
    assert json.loads((root / "data" / "price-reads.json").read_text()) == {}
