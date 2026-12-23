"""Dividends count from the ex-dividend date for the shares held at the close before it. A dividend or split that arrives late
is added as a new dated correction, with every earlier entry unchanged."""
import json, os, sys
import pytest
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, "..", "tools"), os.path.join(HERE, "..", "jobs")]
import engine, ledger, prices

PARAMS = dict(stake=1000, entry_funding="cash_first", benchmark_half_spread=0.0, spread_tiers=[dict(min_cap=0, half_spread=0.0)],
              sec_fee_per_million=0.0, taf_per_share=0.0, taf_max=0.0)
S = lambda *p: engine.Series(p)
DATA = dict(prices={"A": S(("2027-03-01", 10.0))}, SPY=S(("2027-03-01", 100.0)), RSP=S(("2027-03-01", 100.0)), TBILL=S(("2027-03-01", 0.0)))
DRAW = dict(type="draw", date="2027-03-01", id="A", ticker="AAA", name="A Co", seed="x")
BUY = dict(type="buy", date="2027-03-02", portfolio="random", id="A", price=10.0)          # 100 shares


def div(d, amount=0.5):
    return dict(type="dividend", date=d, id="A", amount=amount)


def late(d, ex, amount=0.5):
    return dict(type="correction", adds="dividend", date=d, id="A", ex_date=ex, amount=amount, target_seq=1, reason="late")


def run(*evs, as_of="2027-03-12"):
    return engine.run([DRAW, *evs], DATA, PARAMS, as_of)["portfolios"]["random"]


def test_ex_date_decides_who_is_paid():
    sell = dict(type="random_review", date="2027-03-05", id="A", result="sell", seed="s", digest="d", price=10.0)
    assert run(BUY, div("2027-03-05"))["totals"]["dividends"] == 50.0
    assert run(BUY, div("2027-03-02"))["totals"]["dividends"] == 0            # bought at the ex-date's close: too late
    assert run(div("2027-03-02"), BUY)["totals"]["dividends"] == 0            # whichever was written first
    out = run(BUY, sell, div("2027-03-05"))                                   # sold at the ex-date's close: still paid
    assert out["totals"]["dividends"] == 50.0 and out["positions"][0]["dividends"] == 50.0


def test_late_dividend_pays_on_its_own_date_and_leaves_the_past_alone():
    note = dict(type="note", date="2027-03-09", text="n")
    without, with_ = run(BUY, note), run(BUY, note, late("2027-03-09", "2027-03-04"))
    before = lambda o: [r for r in o["rows"] if r["d"] < "2027-03-09"]
    assert before(without) == before(with_) and before(with_)
    assert with_["cash"] - without["cash"] == 50.0 and with_["positions"][0]["dividends"] == 50.0


def test_late_dividend_uses_the_shares_held_before_the_ex_date():
    split = dict(type="split", date="2027-03-08", id="A", ratio=2)
    sell = dict(type="random_review", date="2027-03-08", id="A", result="sell", seed="s", digest="d", price=10.0)
    assert run(BUY, split, late("2027-03-09", "2027-03-04"))["totals"]["dividends"] == 50.0      # not 200 shares
    assert run(BUY, sell, late("2027-03-09", "2027-03-04"))["totals"]["dividends"] == 50.0       # sold since: still owed
    assert run(BUY, late("2027-03-09", "2027-03-02"))["totals"]["dividends"] == 0


def test_ledger_checks_late_dividends():
    assert ledger.validate(late("2027-03-09", "2027-03-04")) == []
    for bad in (dict(id=""), dict(amount=0), dict(ex_date="4 March"), dict(ex_date="2027-03-10"), dict(adds="buyback"), dict(adds="split")):
        assert ledger.validate({**late("2027-03-09", "2027-03-04"), **bad}), bad
    for seen in (div("2027-03-04"), late("2027-03-08", "2027-03-04")):
        assert ledger.context_errors([seen], late("2027-03-09", "2027-03-04"))
    assert ledger.validate(dict(type="correction", date="2027-03-09", target_seq=0, reason="a plain one")) == []


@pytest.fixture
def repo(tmp_path, monkeypatch):
    import common
    for d in ("config", "events", "data/prices", "data/rates"):
        os.makedirs(tmp_path / d)
    (tmp_path / "config" / "mode.json").write_text(json.dumps(dict(mode="live")))
    for m in (common, prices):
        monkeypatch.setattr(m, "ROOT", str(tmp_path))
    monkeypatch.setattr(prices, "PDIR", str(tmp_path / "data" / "prices"))
    monkeypatch.setattr(prices, "tbill", lambda: None)
    monkeypatch.setattr(prices, "jump_check", lambda *a: None)
    monkeypatch.setattr(prices, "stale_check", lambda *a: None)
    issues = []
    monkeypatch.setattr(prices, "issue_once", lambda *a, **k: issues.append(a) or True)
    for e in (DRAW, BUY, dict(type="note", date="2027-03-09", text="a later entry")):
        ledger.append(str(tmp_path), e)
    (tmp_path / "data" / "prices" / "A.csv").write_text("date,close\n2027-03-02,10.0\n2027-03-05,10.0\n2027-03-08,10.0\n")
    return tmp_path, issues


def feed(monkeypatch, **extra):
    days = [dict(date=d, close=10.0, divCash=0, splitFactor=1) for d in ("2027-03-02", "2027-03-05", "2027-03-08", "2027-03-09")]
    for r in days:
        r.update(extra.get("d" + r["date"][-2:], {}))
    monkeypatch.setattr(prices, "tiingo", lambda t, start: [r for r in days if r["date"] >= start] if t == "AAA" else
                        [dict(date=r["date"], close=100.0, divCash=0, splitFactor=1) for r in days if r["date"] >= start])


def test_nightly_job_adds_a_late_dividend_once(repo, monkeypatch):
    root, issues = repo
    old = open(root / "events" / "2027.jsonl").read()
    feed(monkeypatch, d05=dict(divCash=0.24))        # three stored days back, so only the wider read can see it
    prices.main(); prices.main()
    evs = ledger.load(str(root))
    fixes = [e for e in evs if e["type"] == "correction"]
    assert len(fixes) == 1 and ledger.verify(evs)[0] and not issues
    f = fixes[0]
    assert (f["ex_date"], f["date"], f["amount"], f["target_seq"]) == ("2027-03-05", "2027-03-09", 0.24, 1)
    assert open(root / "events" / "2027.jsonl").read().startswith(old)


def test_nightly_job_skips_a_late_dividend_nobody_was_owed(repo, monkeypatch):
    root, _ = repo
    feed(monkeypatch, d02=dict(divCash=0.24))        # the shares were bought at that day's close
    prices.main()
    assert not [e for e in ledger.load(str(root)) if e["type"] == "correction"]


def lsplit(d, ex, ratio=2):
    return dict(type="correction", adds="split", date=d, id="A", ex_date=ex, ratio=ratio, target_seq=1, reason="late")


def test_late_split_gives_the_same_result_as_one_on_time():
    """Only the date it was written differs: values, shares, later sales and dividends all match."""
    sell = dict(type="random_review", date="2027-03-09", id="A", result="sell", seed="s", digest="d", price=5.0)
    more = dict(type="buy", date="2027-03-05", portfolio="wc", id="A", price=5.0)      # bought at the split day's close: new shares already
    data = {**DATA, "prices": {"A": S(("2027-03-01", 10.0), ("2027-03-05", 5.0))}}
    pf = lambda *e: engine.run([DRAW, BUY, *e], data, PARAMS, "2027-03-12")["portfolios"]
    on_time = dict(type="split", date="2027-03-05", id="A", ratio=2)
    for rest in ((), (sell,), (div("2027-03-08"),), (more,)):
        end = max([e["date"] for e in rest], default="2027-03-08")
        a, b = pf(*sorted([on_time, *rest], key=lambda e: e["date"])), pf(*rest, lsplit(end, "2027-03-05"))
        for k in a:
            day = lambda rows: {r["d"]: r for r in rows}
            x, y = day(a[k]["rows"]), day(b[k]["rows"])
            assert all(x[d] == y[d] for d in x if d in y), (k, rest)
            assert a[k]["value"] == b[k]["value"] and [p["shares"] for p in a[k]["positions"]] == [p["shares"] for p in b[k]["positions"]]
    assert pf(more, lsplit("2027-03-08", "2027-03-05"))["wc"]["positions"][0]["shares"] == 200


def test_ledger_checks_late_splits():
    ok = lsplit("2027-03-09", "2027-03-04")
    assert ledger.validate(ok) == [] and ledger.validate({**ok, "ratio": 0})
    assert ledger.context_errors([dict(type="split", date="2027-03-04", id="A", ratio=2)], ok)
    assert ledger.context_errors([lsplit("2027-03-08", "2027-03-04")], ok)
    assert not ledger.context_errors([div("2027-03-04")], ok)         # a dividend that day is a different thing


def test_one_split_dated_differently_is_not_counted_twice():
    on = [dict(type="split", date="2027-03-04", id="A", ratio=0.1)]
    assert prices.same_split(on, "A", "2027-03-05", 0.1) and prices.same_split(on, "A", "2027-03-04", 0.2)
    assert not prices.same_split(on, "A", "2027-03-05", 2) and not prices.same_split(on, "B", "2027-03-04", 0.1)
    assert not prices.same_split(on, "A", "2027-03-25", 0.1)


def test_nightly_job_adds_a_late_split_once(repo, monkeypatch):
    root, issues = repo
    old = open(root / "events" / "2027.jsonl").read()
    feed(monkeypatch, d05=dict(splitFactor=2))
    prices.main(); prices.main()
    evs = ledger.load(str(root)); fixes = [e for e in evs if e["type"] == "correction"]
    assert len(fixes) == 1 and ledger.verify(evs)[0] and not issues
    f = fixes[0]
    assert (f["adds"], f["ex_date"], f["date"], f["ratio"]) == ("split", "2027-03-05", "2027-03-09", 2)
    assert open(root / "events" / "2027.jsonl").read().startswith(old)


def test_benchmark_late_dividend_lands_on_the_next_day_once():
    row = lambda d, div=0.0: dict(date=d, close=100.0, divCash=div, splitFactor=1)
    a = prices.bench_levels([], [row("2027-03-04", 9.0), row("2027-03-05"), row("2027-03-08")])
    b = prices.bench_levels(a, [row("2027-03-04", 9.0), row("2027-03-05", 2.0), row("2027-03-08"), row("2027-03-09")])
    assert b[:3] == a and abs(b[3]["tr"] - 102.0) < 1e-9
    c = prices.bench_levels(b, [row("2027-03-05", 2.0), row("2027-03-08"), row("2027-03-09"), row("2027-03-10")])
    assert abs(c[4]["tr"] - 102.0) < 1e-9            # not added a second time
    assert prices.bench_levels(a, [row("2027-03-05", 2.0), row("2027-03-08")]) == a      # waits for a new day


def test_a_split_written_after_a_same_day_purchase_still_counts_first():
    """A split takes effect at the open: a purchase at that day's close, written to the record before the split, must
    not value the split holding at its new price with its old share count (new money would buy units at a false low)."""
    data = {**DATA, "prices": {"A": S(("2027-03-01", 10.0), ("2027-03-05", 5.0)), "B": S(("2027-03-01", 20.0))}}
    draw_b = dict(type="draw", date="2027-03-04", id="B", ticker="BBB", name="B Co", seed="y")
    buy_b = dict(type="buy", date="2027-03-05", portfolio="random", id="B", price=20.0)
    split = dict(type="split", date="2027-03-05", id="A", ratio=2)
    def pf(*evs):
        evs = [dict(e, seq=i) for i, e in enumerate([DRAW, BUY, draw_b, *evs])]
        return engine.run(ledger.effective(evs), data, PARAMS, "2027-03-12")["portfolios"]["random"]
    right, written_late = pf(split, buy_b), pf(buy_b, split)
    assert abs(right["ret"]) < 1e-9 and written_late["ret"] == right["ret"] and written_late["rows"] == right["rows"]
    assert [p["shares"] for p in written_late["positions"]] == [200, 50]
