"""A wrong figure on the record is put right by a new entry, and every value since then comes out exactly as if the right
figure had been there from the start. The wrong entry itself is never touched."""
import json, os, random, sys
import pytest
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
sys.path[:0] = [os.path.join(ROOT, "tools"), os.path.join(ROOT, "jobs"), HERE]
import common, engine, ledger, prices, tri
from test_desk_writing import repo as _repo, told

PARAMS = json.load(open(os.path.join(ROOT, "config", "params.json")))
A, B, N = "CIK0000000001", "CIK0000000002", "CIK0000000003"
END = "2026-12-22"
WHY = "I misread the company's announcement of 1 June."


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    monkeypatch.setattr(ledger, "today_utc", lambda: END)


def walk(seed, start):
    import datetime as dt
    r, d, v, out = random.Random(seed), dt.date(2026, 1, 2), start, []
    while str(d) <= END:
        if d.weekday() < 5:
            v = round(v * (1 + r.uniform(-0.02, 0.021)), 2); out.append((str(d), v))
        d += dt.timedelta(days=1)
    return engine.Series(out)


DATA = dict(prices={A: walk(1, 40), B: walk(2, 90), N: walk(3, 20)}, SPY=walk(4, 500), RSP=walk(5, 150), TBILL=engine.Series([("2026-01-02", 4.0)]))
draw = lambda c, d: dict(type="draw", date=d, id=c, ticker="T" + c[-1], name=c, seed="x")
passed = lambda c, d: dict(type="owner_decision", date=d, id=c, decision="pass", accepts_ai=False, reason="All seven tests pass here.")
buy = lambda c, d, pf, p: dict(type="buy", date=d, portfolio=pf, id=c, price=p)
START = [draw(A, "2026-02-02"), buy(A, "2026-02-03", "random", 41.0), passed(A, "2026-02-03"), buy(A, "2026-02-04", "wc", 41.5)]
AFTER = [draw(B, "2026-08-03"), buy(B, "2026-08-04", "random", 95.0), passed(B, "2026-08-04"), buy(B, "2026-08-05", "wc", 96.0),   # paid from Cash
         dict(type="review", date="2026-09-01", portfolio="wc", id=B, kind="annual", result="hold", test7="pass", margin_of_safety=0.3, price=97.0)]
DEAL = dict(type="corporate", date="2026-06-02", id=A)
MERGER = dict(DEAL, action="stock_merger", new_id=N, new_ticker="NNN", new_name="N Co", ratio=0.5, cash_per_share=3.0, new_price=21.0)
CASES = {
    "takeover price": (dict(DEAL, action="cash_takeover", price=54.2), dict(price=45.2)),
    "takeover day, later": (dict(DEAL, action="cash_takeover", price=54.2), dict(date="2026-06-10")),
    "takeover day, earlier": (dict(DEAL, action="cash_takeover", price=54.2), dict(date="2026-05-20", price=54.0)),
    "takeover day, after other news": (dict(DEAL, action="cash_takeover", price=54.2), dict(date="2026-08-20")),
    "merger ratio": (MERGER, dict(ratio=1.5)),
    "merger cash and buyer's price": (MERGER, dict(cash_per_share=4.5, new_price=20.0)),
    "spin-off ratio and cost share": (dict(DEAL, action="spinoff", new_id=N, new_ticker="NNN", new_name="N Co", ratio=0.2, cost_share=0.1), dict(ratio=0.25, cost_share=0.18)),
    "delisting at nothing": (dict(DEAL, action="delisting", price=2.0), dict(price=0)),
    "bankruptcy day": (dict(DEAL, action="bankruptcy"), dict(date="2026-07-01")),
    "dividend": (dict(type="dividend", date="2026-06-02", id=A, amount=5.0), dict(amount=0.5)),
    "split": (dict(type="split", date="2026-06-02", id=A, ratio=20), dict(ratio=2)),
    "late dividend": (dict(type="correction", adds="dividend", date="2026-07-01", id=A, ex_date="2026-06-02", amount=5.0, target_seq=1, reason="late"), dict(amount=0.5)),
    "late split": (dict(type="correction", adds="split", date="2026-07-01", id=A, ex_date="2026-06-02", ratio=20, target_seq=1, reason="late"), dict(ratio=2)),
    "sale price": (dict(type="review", date="2026-06-02", portfolio="wc", id=A, kind="event", result="exit", rule="X2", price=44.0), dict(price=40.0)),
    "sale without a price": (dict(type="review", date="2026-06-02", portfolio="wc", id=A, kind="event", result="exit", rule="X2"), dict(price=40.0)),
    "exit price": (dict(type="exit", date="2026-06-02", portfolio="random", id=A, rule="RW1", price=44.0), dict(price=40.0)),
    "random sale price": (dict(type="random_review", date="2026-06-02", id=A, seed="s", digest="d", result="sell", price=44.0), dict(price=40.0)),
}


def record(*evs):
    out = []
    for e in evs:
        e = ledger.place(out, e)
        errs = ledger.new_entry_errors(out, e)
        assert not errs, errs
        out.append(ledger.make_event(out, e))
    return out


def outcome(chain):
    """Everything the pages show that is a number, plus who holds what for the jobs."""
    evs = ledger.effective(chain)
    pf = engine.run(evs, DATA, PARAMS, END)["portfolios"]
    return {k: {f: pf[k][f] for f in ("rows", "trades", "positions")} for k in pf}, [common.holdings(chain, k, lineage=True) for k in ("random", "wc")]


def fix(chain, **kw):
    return dict(type="correction", date=END, target_seq=4, id=A, reason=WHY, **kw)


@pytest.mark.parametrize("name", CASES)
def test_same_as_right_from_the_start(name):
    wrong, right = CASES[name]
    bad = record(*START, wrong, *AFTER)
    text = json.dumps(bad)
    done = record(*[{k: v for k, v in e.items() if k not in ("seq", "prev", "hash", "v")} for e in bad], fix(bad, replaces=right))
    assert json.dumps(done[:-1]) == text and ledger.verify(done)[0]          # nothing already written changed
    good = sorted([*START, {**wrong, **right}, *AFTER], key=lambda e: e["date"])   # as it would have been written on the day
    assert outcome(done) == outcome(record(*good)) and outcome(done) != outcome(bad)
    twice = ledger.effective(ledger.effective(done))
    assert twice == ledger.effective(done)                                   # the jobs may apply it to a list that has it already


@pytest.mark.parametrize("name", ["takeover price", "merger ratio", "spin-off ratio and cost share", "dividend", "split", "late dividend", "late split"])
def test_cancelled_means_it_never_happened(name):
    bad = record(*START, CASES[name][0], *AFTER)
    plain = lambda es: [{k: v for k, v in e.items() if k not in ("seq", "prev", "hash", "v")} for e in es]
    done = record(*plain(bad), fix(bad, cancels=True))
    assert ledger.verify(done)[0] and outcome(done) == outcome(record(*START, *AFTER))
    with pytest.raises(AssertionError, match="already cancelled"):
        record(*plain(done), fix(done, replaces=dict(price=3.0)))


def test_the_newest_correction_counts():
    bad = record(*START, CASES["takeover price"][0])
    plain = [{k: v for k, v in e.items() if k not in ("seq", "prev", "hash", "v")} for e in bad]
    done = record(*plain, fix(bad, replaces=dict(price=45.0)), fix(bad, replaces=dict(price=46.0)))
    assert ledger.effective(done)[4]["price"] == 46.0
    with pytest.raises(AssertionError, match="already counts"):
        record(*plain, fix(bad, replaces=dict(price=45.0)), fix(bad, replaces=dict(price=45.0)))


@pytest.mark.parametrize("target,change", [
    (4, dict(replaces=dict(price=0))), (4, dict(replaces=dict(price=True))), (4, dict(replaces=dict(price="45"))), (4, dict(replaces=dict(price=float("nan")))),
    (4, dict(replaces=dict(ratio=2))), (4, dict(replaces=dict(date="2026-02-30"))), (4, dict(replaces=dict(date="2027-01-04"))), (4, dict(replaces=dict(date="2026-02-02"))), (4, dict(replaces=dict(note="x"))),
    (4, dict(replaces={})), (4, dict(replaces=dict(price=1.0), cancels=True)), (4, dict(cancels=False)),
    (2, dict(replaces=dict(decision="fail"))), (2, dict(cancels=True)), (1, dict(cancels=True)), (0, dict(replaces=dict(date="2026-01-05"))), (99, dict(cancels=True))])
def test_what_a_correction_cannot_do(target, change):
    """No judgement, no buy taken back, no figure the entry doesn't have, nothing a new entry of that kind would be refused for."""
    bad = record(*START, CASES["takeover price"][0])
    e = dict(type="correction", date=END, target_seq=target, reason=WHY, **change)
    assert ledger.validate(e) or ledger.new_entry_errors(bad, e)


def test_a_company_can_be_bought_again_after_a_takeover_that_never_happened_is_cancelled():
    """The holding never ended, so a second first purchase is refused."""
    bad = record(*START, CASES["takeover price"][0])
    plain = [{k: v for k, v in e.items() if k not in ("seq", "prev", "hash", "v")} for e in bad]
    again = [draw(A, END), passed(A, END), buy(A, END, "wc", 50.0)]
    record(*plain, *again)
    with pytest.raises(ValueError, match="already held"):
        record(*plain, fix(bad, cancels=True), *again)


def test_the_jobs_do_not_add_it_again():
    """Tiingo still has the right dividend, or the wrong one that was cancelled: neither goes on the record twice."""
    bad = record(*START, CASES["dividend"][0])
    for change in (dict(replaces=dict(amount=0.5)), dict(cancels=True)):
        plain = [{k: v for k, v in e.items() if k not in ("seq", "prev", "hash", "v")} for e in bad]
        done = record(*plain, fix(bad, **change))
        assert prices.same_dividend(done, A, "2026-06-03", 5.0)
    assert prices.same_dividend(record(*plain, fix(bad, replaces=dict(amount=0.5))), A, "2026-06-03", 0.5)


def test_from_the_desk_to_the_page(_repo):
    from test_desk_writing import desk, site
    root = _repo
    log = lambda: ledger.load(str(root))
    desk(root, dict(type="corporate", date="2026-12-01", id=A, action="cash_takeover", price=80.0, note="Bought out."))
    seq, n = log()[-1]["seq"], len(log())
    pos = lambda s: s["portfolios"]["random"]["positions"][0]
    wrong = pos(site(root)[1])["exit"]["proceeds"]
    say = lambda **k: dict(type="correction", date=END, target_seq=seq, reason="The 8-K says sixty dollars, not eighty.", **k)
    desk(root, say(replaces=dict(price=60.0)))
    s, res, _ = site(root)
    e = log()[-1]
    assert e["replaces"] == {"price": 60.0} and e["id"] == A
    assert e["reason"] == "Price per share: $80.00 was wrong, $60.00 is right. The 8-K says sixty dollars, not eighty."
    assert pos(res)["exit"]["proceeds"] == pytest.approx(wrong * 0.75)
    history = [h["event"] for h in s["picks"][0]["history"]]
    assert any("Bought out." in h and "put right on 2026-12-22" in h for h in history) and any("$80.00 was wrong, $60.00 is right" in h for h in history)
    assert log()[seq]["price"] == 80.0
    buy_seq = next(x["seq"] for x in log() if x["type"] == "buy")
    refused = [say(replaces=dict(price=60.0)), say(replaces=dict(date="2024-01-02")), say(replaces={}), {**say(replaces=dict(price=9.0)), "target_seq": buy_seq}]
    desk(root, *refused)
    assert len(told) == 4 and len(log()) == n + 1
    desk(root, say(cancels=True))
    assert not pos(site(root)[1])["exit"] and log()[-1]["reason"].startswith("This never happened")


def test_the_desk_offers_what_the_record_takes():
    import re
    page, api = (open(os.path.join(ROOT, *f), encoding="utf-8").read() for f in (("private", "admin.html"), ("api", "admin.js")))
    figures = set().union(*ledger.REPLACEABLE.values())
    assert set(re.findall(r"(\w+): \[\"", re.search(r"const X_FIG = \{(.*?)\};", page, re.S).group(1))) == figures == set(tri.FIGURE_WORDS)
    assert set(re.findall(r'"(\w+)"', re.search(r"FIGURES = new Set\(\[(.*?)\]", api).group(1))) == figures
