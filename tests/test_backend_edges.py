"""Edge cases of the backend: entries that arrive late, broken or in the future must never stop the record, and
arriving late must give the same result as arriving on time."""
import json, os, re, sys, urllib.error
import pytest
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
sys.path[:0] = [os.path.join(ROOT, "tools"), os.path.join(ROOT, "jobs")]
import common, deadlines, edgar, engine, ledger, prices, random_review, tri, watchdog

S = lambda *p: engine.Series(p)
PARAMS = dict(stake=1000, entry_funding="cash_first", benchmark_half_spread=0.0, spread_tiers=[dict(min_cap=0, half_spread=0.0)],
              sec_fee_per_million=0.0, taf_per_share=0.0, taf_max=0.0)
DRAW = dict(type="draw", date="2026-03-02", id="A", ticker="AAA", name="A Co", seed="x")
BUY = dict(type="buy", date="2026-03-03", portfolio="random", id="A", price=10.0)
NOTE = dict(type="note", date="2026-03-09", text="a later entry")
TAKEOVER = dict(type="corporate", date="2026-03-05", id="A", action="cash_takeover", price=20.0)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    for d in ("config", "events", "inbox", "data/prices", "data/rates"):
        os.makedirs(tmp_path / d)
    (tmp_path / "config" / "mode.json").write_text('{"mode": "live"}')
    (tmp_path / "config" / "params.json").write_text(json.dumps(PARAMS))
    for m in (common, prices, tri, random_review, deadlines):
        monkeypatch.setattr(m, "ROOT", str(tmp_path))
    monkeypatch.setattr(prices, "PDIR", str(tmp_path / "data" / "prices"))
    monkeypatch.setattr(common, "REVIEWS_DUE", str(tmp_path / "data" / "reviews-due.json"))
    monkeypatch.setattr(prices, "tbill", lambda: None)
    monkeypatch.setattr(ledger, "today_utc", lambda: "2026-12-22")
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    return tmp_path


def start(root, *evs):
    for e in evs:
        ledger.append(str(root), e)


def log(root):
    evs = ledger.load(str(root))
    ok, probs, _ = ledger.verify(evs)
    assert ok, probs
    return [{k: v for k, v in e.items() if not k.startswith("_")} for e in evs]


# ---------------------------------------------------------------- the record's door
def test_nothing_that_would_stop_the_record_gets_in(repo):
    start(repo, DRAW, BUY, NOTE)
    before = open(repo / "events" / "2026.jsonl").read()
    for bad in (TAKEOVER, {**NOTE, "date": "2099-01-01"}, {**NOTE, "date": "2026-13-45"}, {**NOTE, "date": "2026-03-10\n"},
                {**BUY, "date": "2026-03-10", "price": 0}, {**BUY, "date": "2026-03-10", "price": float("nan")},
                dict(type="split", date="2026-03-10", id="A", ratio=0), {**TAKEOVER, "date": "2026-03-10", "id": "NOPE"},
                {**NOTE, "date": "2026-03-10", "counts_from": "2026-03-04"}, {**TAKEOVER, "date": "2026-03-10", "counts_from": "2026-03-11"}):
        with pytest.raises(ValueError):
            ledger.append(str(repo), bad)
    assert open(repo / "events" / "2026.jsonl").read() == before


def test_append_many_writes_all_or_nothing(repo):
    start(repo, DRAW)
    with pytest.raises(ValueError):
        ledger.append_many(str(repo), [BUY, TAKEOVER, {**NOTE, "text": ""}])
    assert len(log(repo)) == 1
    ledger.append_many(str(repo), [BUY, TAKEOVER, NOTE])
    assert [e["seq"] for e in log(repo)] == [0, 1, 2, 3]


def test_a_lost_line_break_is_mended(repo):
    start(repo, DRAW)
    p = repo / "events" / "2026.jsonl"
    p.write_text(p.read_text().rstrip("\n"))
    start(repo, BUY)
    assert len(log(repo)) == 2


# ---------------------------------------------------------------- late is the same as on time
def series():
    days = [("2026-03-02", 10.0), ("2026-03-03", 10.0), ("2026-03-04", 11.0), ("2026-03-05", 12.0), ("2026-03-09", 13.0)]
    flat = S(*[(d, 100.0 + i) for i, (d, _) in enumerate(days)])
    return dict(prices={"A": S(*days), "B": S(*days)}, SPY=flat, RSP=flat, TBILL=S(("2026-03-01", 3.0)))


@pytest.mark.parametrize("late", [BUY, TAKEOVER, dict(type="random_review", date="2026-03-05", id="A", result="sell", seed="s", digest="1", price=12.0),
                                  dict(type="corporate", date="2026-03-05", id="A", action="stock_merger", new_id="B", new_ticker="B", ratio=1.0)])
def test_a_late_entry_gives_the_same_result_as_one_on_time(repo, late):
    div = dict(type="dividend", date="2026-03-06", id="A", amount=0.5)
    rest = [e for e in (DRAW, BUY, div, NOTE) if e is not late]
    on_time = sorted(rest + [late], key=lambda e: e["date"])
    start(repo, *rest)
    common.add(late)
    got = log(repo)
    assert (got[-1]["date"], got[-1]["counts_from"]) == ("2026-03-09", late["date"])
    a = engine.run([dict(e, seq=n) for n, e in enumerate(on_time)], series(), PARAMS, "2026-03-09")
    b = engine.run(ledger.effective(got), series(), PARAMS, "2026-03-09")
    assert a["portfolios"] == b["portfolios"]
    assert common.holdings(on_time, "random") == common.holdings(got, "random") == {p["id"]: p["opened"] for p in b["portfolios"]["random"]["positions"] if not p["exit"]}


def test_judgements_never_count_from_an_earlier_day(repo):
    start(repo, DRAW, BUY, NOTE)
    common.add(dict(type="review", date="2026-03-04", portfolio="wc", id="A", kind="event", result="hold"))
    e = log(repo)[-1]
    assert e["date"] == "2026-03-09" and "counts_from" not in e


def test_the_record_as_written_is_untouched_when_nothing_is_late(repo):
    start(repo, DRAW, BUY, NOTE)
    evs = common.events()
    assert ledger.effective(evs) is evs


# ---------------------------------------------------------------- the owner's inbox
def drop(repo, name, items):
    (repo / "inbox" / name).write_text(items if isinstance(items, str) else json.dumps(items))


def test_a_refused_desk_entry_steps_aside_for_the_rest(repo, monkeypatch):
    told = []
    monkeypatch.setattr(common, "issue_once", lambda t, b, **k: told.append(t) or True)
    start(repo, DRAW, BUY, NOTE)
    drop(repo, "1.json", "{not json")
    drop(repo, "2.json", {**TAKEOVER, "date": "2099-01-01"})
    drop(repo, "3.json", {"type": "seal", "year": 2026, "head": "x"})
    drop(repo, "4.json", {"no": "type"})
    drop(repo, "5.json", TAKEOVER)                                  # last week's takeover, typed in today
    tri.cmd_inbox(None)
    assert log(repo)[-1]["counts_from"] == "2026-03-05"
    assert sorted(os.listdir(repo / "inbox")) == ["rejected"] and len(told) == 4
    kept = json.load(open(repo / "inbox" / "rejected" / "2.json"))
    assert "future" in kept["refused"] and kept["entries"][0]["price"] == 20.0


def test_inbox_waits_when_the_record_itself_is_broken(repo):
    start(repo, DRAW)
    p = repo / "events" / "2026.jsonl"
    p.write_text(p.read_text().replace("A Co", "B Co"))
    drop(repo, "1.json", NOTE)
    with pytest.raises(SystemExit):
        tri.cmd_inbox(None)
    assert os.listdir(repo / "inbox") == ["1.json"]


# ---------------------------------------------------------------- the nightly job
def feed(monkeypatch, fail=()):
    days = ["2026-03-02", "2026-03-03", "2026-03-04", "2026-03-05", "2026-03-06", "2026-03-09"]

    def tiingo(ticker, since):
        if ticker in fail:
            raise urllib.error.URLError("down")
        return [dict(date=d, close=10.0, divCash=0.5 if ticker == "AAA" and d == "2026-03-05" else 0, splitFactor=1) for d in days if d >= since]
    monkeypatch.setattr(prices, "tiingo", tiingo)
    monkeypatch.setattr(prices, "today", lambda: "2026-03-09")


def test_a_price_that_comes_days_late_still_buys_and_pays(repo, monkeypatch):
    """A buy written with its own date, behind a newer entry, would stop the record."""
    start(repo, DRAW, NOTE)
    feed(monkeypatch)
    prices.main(); prices.main()
    evs = log(repo)
    buys, fixes = ([e for e in evs if e["type"] == t] for t in ("buy", "correction"))
    assert [(b["date"], b["counts_from"]) for b in buys] == [("2026-03-09", "2026-03-03")]
    assert [(f["adds"], f["ex_date"]) for f in fixes] == [("dividend", "2026-03-05")]
    out = engine.run(ledger.effective(evs), series(), PARAMS, "2026-03-09")["portfolios"]["random"]
    assert out["totals"]["dividends"] == 50.0


def test_one_failure_never_costs_the_rest(repo, monkeypatch):
    start(repo, DRAW, {**DRAW, "id": "B", "ticker": "BBB"})
    feed(monkeypatch, fail=("SPY", "BBB"))
    with pytest.raises(SystemExit):                                # reported, after everything else was recorded
        prices.main()
    assert [e["id"] for e in log(repo) if e["type"] == "buy"] == ["A"]


def test_a_refused_entry_does_not_hold_back_the_night(repo, monkeypatch):
    told = []
    monkeypatch.setattr(prices, "issue_once", lambda t, b, **k: told.append(t) or True)
    start(repo, DRAW)
    prices.record([{**BUY, "price": 0}, dict(type="dividend", date="2026-03-05", id="A", amount=0.5)])
    assert [e["type"] for e in log(repo)] == ["draw", "dividend"] and len(told) == 1


def test_every_draw_is_one_buy():
    d = lambda seq, **k: dict(DRAW, seq=seq, **k)
    b = lambda seq: dict(BUY, seq=seq)
    left = lambda *evs: [e["seq"] for e in prices.waiting_buys(list(evs))[0]]
    assert left(d(0)) == [0] and left(d(0), b(1)) == []
    assert left(d(0), b(1), d(2, redraw=True)) == [2]
    assert left(d(0), d(1, redraw=True), b(2)) == [1]              # the first draw's buy came after the second draw


def test_only_the_newest_decision_buys():
    dec = lambda seq, r, date: dict(type="owner_decision", seq=seq, id="A", decision=r, date=date)
    assert [e["seq"] for e in prices.waiting_buys([dec(1, "pass", "2026-03-03")])[1]] == [1]
    assert prices.waiting_buys([dec(1, "pass", "2026-03-03"), dec(2, "fail", "2026-03-04")])[1] == []


def test_a_pass_recorded_the_day_a_recheck_said_no_still_buys():
    dec = lambda seq, date: dict(type="owner_decision", seq=seq, id="A", decision="pass", date=date)
    no = dict(type="note", seq=2, id="A", topic="test7_recheck", date="2026-03-04")
    assert prices.waiting_buys([dec(1, "2026-03-03"), no])[1] == []
    assert [e["seq"] for e in prices.waiting_buys([dec(1, "2026-03-03"), no, dec(3, "2026-03-04")])[1]] == [3]


def test_a_buy_that_never_finds_a_price_is_reported(repo, monkeypatch):
    told = []
    monkeypatch.setattr(prices, "issue_once", lambda t, b, **k: told.append(b) or True)
    (repo / "data" / "prices" / "SPY.csv").write_text("date,close\n2026-03-16,100\n")
    sent = {}
    prices.stale_check([DRAW], set(), {"A": "2026-03-03"}, sent)
    prices.stale_check([DRAW], set(), {"A": "2026-03-03"}, sent)
    assert len(told) == 1 and "waiting since 2026-03-03" in told[0]


def test_a_late_review_keeps_its_date_and_outcome(repo, monkeypatch):
    start(repo, {**DRAW, "date": "2025-03-03"}, {**BUY, "date": "2025-03-04"}, NOTE)
    (repo / "data" / "prices" / "A.csv").write_text("date,close\n2026-03-04,12\n2026-03-05,13\n")
    monkeypatch.setattr(random_review, "today", lambda: "2026-03-09")
    down = lambda t: (_ for _ in ()).throw(urllib.error.URLError("down"))
    monkeypatch.setattr(random_review, "drand_at", down)
    with pytest.raises(SystemExit):
        random_review.main()
    monkeypatch.setattr(random_review, "drand_at", lambda t: dict(round=7, randomness="ab"))
    random_review.main(); random_review.main()
    r = [e for e in log(repo) if e["type"] == "random_review"]
    assert len(r) == 1 and (r[0]["counts_from"], r[0]["price"]) == ("2026-03-04", 12)
    assert r[0]["digest"] == common.sha("ab|TRI|random-review|A|2026-03-04")


# ---------------------------------------------------------------- the engine
def test_a_fee_change_applies_from_its_own_day():
    """A new SEC rate must not re-cost a sale made under the old one."""
    sell = lambda i, d: dict(type="random_review", date=d, id=i, result="sell", seed="s", digest="1", price=10.0)
    evs = [dict(type="config_change", date="2026-03-02", params={**PARAMS, "sec_fee_per_million": 1000.0}), DRAW, {**DRAW, "id": "B"}, BUY, {**BUY, "id": "B"},
           sell("A", "2026-03-04"), dict(type="config_change", date="2026-03-05", params={"sec_fee_per_million": 5000.0}), sell("B", "2026-03-09")]
    pf = engine.run(evs, series(), {**PARAMS, "sec_fee_per_million": 9.0}, "2026-03-09")["portfolios"]["random"]
    assert [t["cost"] for t in pf["trades"] if t["side"] == "sell"] == [1.0, 5.0]
    assert ledger.params_in_force(evs, PARAMS)["sec_fee_per_million"] == 5000.0


def test_exit_entries_and_missing_prices():
    out = engine.run([DRAW, BUY, dict(type="exit", date="2026-03-05", portfolio="random", id="A", rule="RW4", price=0)], series(), PARAMS, "2026-03-09")
    assert out["portfolios"]["random"]["positions"][0]["exit"]["proceeds"] == 0        # sold at a real zero, not at the close
    data = {**series(), "prices": {}}
    sell = dict(type="random_review", date="2026-03-05", id="A", result="sell", seed="s", digest="1")
    assert engine.run([DRAW, BUY, sell], data, PARAMS, "2026-03-09")["portfolios"]["random"]["value"] == pytest.approx(1000, abs=1)   # at cost, plus the cash interest


# ---------------------------------------------------------------- alerts
def test_edgar_remembers_little_and_misses_nothing():
    f = lambda n, d, form="8-K": (form, f"acc-{n}", d, "")
    filings = [f(3, "2026-06-01"), f(2, "2026-05-20"), f(1, "2026-01-05")]
    st = edgar.remember(filings, "2026-01-01")
    assert st == dict(upto="2026-06-01", acc=["acc-2", "acc-3"])
    late = [f(5, "2026-06-20"), f(4, "2026-05-15")] + filings
    assert [x[1] for x in edgar.unseen(late, st, "2026-01-01")] == ["acc-5", "acc-4"]      # one listed late is still found
    assert [x[1] for x in edgar.unseen(late, ["acc-1", "acc-2", "acc-3"], "2026-01-01")] == ["acc-5", "acc-4"]   # the old form
    assert "acc-5" not in edgar.remember(late, "2026-01-01", {"acc-5"})["acc"]               # its alert failed: next run again
    assert edgar.check("40-F", "")[0] == edgar.check("20-F", "")[0] == "annual"


def test_an_issue_is_opened_once_and_never_stops_a_job(monkeypatch):
    calls = []

    def github(path, method="GET", body=None):
        calls.append(method)
        return [dict(title="old")] if method == "GET" else {}
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r"); monkeypatch.setenv("GITHUB_TOKEN", "t")
    monkeypatch.setattr(common, "_titles", {}); monkeypatch.setattr(common, "github", github)
    assert common.issue_once("old", "") and common.issue_once("new", "") and common.issue_once("new", "")
    assert calls == ["GET", "POST"]
    monkeypatch.setattr(common, "_titles", {})
    monkeypatch.setattr(common, "github", lambda *a, **k: (_ for _ in ()).throw(urllib.error.URLError("down")))
    assert common.issue_once("new", "") is False


def test_get_retries_a_dropped_line_but_not_a_refusal(monkeypatch):
    tried = []
    monkeypatch.setattr(common.time, "sleep", lambda s: None)
    err = {}
    monkeypatch.setattr(common.urllib.request, "urlopen", lambda *a, **k: tried.append(1) or (_ for _ in ()).throw(err["e"]))
    for e, n in ((urllib.error.URLError("reset"), 3), (urllib.error.HTTPError("u", 503, "", {}, None), 3), (urllib.error.HTTPError("u", 429, "", {}, None), 1)):
        tried.clear(); err["e"] = e
        with pytest.raises(OSError):
            common.get("https://example.com")
        assert len(tried) == n


def test_drand_tries_the_next_relay():
    asked = []

    def fetch(url):
        asked.append(url)
        if len(asked) == 1:
            raise urllib.error.URLError("down")
        return dict(round=5)
    assert common.drand("public/5", fetch) == dict(round=5)
    assert [u.split("/")[2] for u in asked] == ["api.drand.sh", "api2.drand.sh"]


def test_merger_and_fee_reminders(repo):
    W = {**BUY, "portfolio": "wc"}
    merger = dict(type="corporate", date="2026-03-05", id="A", action="stock_merger", new_id="B", new_ticker="B", ratio=1.0)
    evs = [DRAW, W, merger]
    assert [(m["id"], m["closes"], m["late"]) for m in deadlines.merger_reviews(evs, "2026-03-09")] == [("B", "2026-04-04", False)]
    assert deadlines.merger_reviews(evs, "2026-04-05")[0]["late"]
    assert not deadlines.merger_reviews([DRAW, BUY, merger], "2026-03-09")                  # only Random held it
    assert not deadlines.merger_reviews(evs + [dict(type="review", portfolio="wc", id="B", date="2026-03-20", result="hold")], "2026-04-05")
    assert [k for k, *_ in deadlines.reminders("2026-04-01", PARAMS)] == ["fees|2026-04"] and not deadlines.reminders("2026-05-01", PARAMS)
    # the NVIDIA key ends on 30 June 2027: nothing before 15 June, then one reminder, the same one every day after
    keys = lambda on: [(k, t) for k, t, _ in deadlines.reminders(on, PARAMS) if k.startswith("key|")]
    one = [("key|NVIDIA_API_KEY|2027-06-30", "Replace the NVIDIA key: it ends on 30 June 2027")]
    assert keys("2027-06-14") == [] and keys("2027-06-15") == keys("2027-06-30") == keys("2027-07-05") == one


# ---------------------------------------------------------------- the workflows
def workflows():
    d = os.path.join(ROOT, ".github", "workflows")
    return {f: open(os.path.join(d, f), encoding="utf-8").read() for f in os.listdir(d)}


def test_watchdog_watches_the_schedule_the_workflows_have():
    """A slot the workflow doesn't have reports a missed run every week."""
    for f, (_, slots) in watchdog.WATCHED.items():
        crons = [c.split() for c in re.findall(r'- cron: "([^"]+)"', workflows()[f])]
        for s in slots:
            if s[0] == "monthly":
                assert [str(s[3]), str(s[2]), str(s[1]), "*", "*"] in crons, f
            else:
                days = "*" if len(s[0]) == 7 else f"{s[0][0] + 1}-{s[0][-1] + 1}" if len(s[0]) > 1 else str((s[0][0] + 1) % 7)
                assert [str(s[2]), str(s[1]), "*", "*", days] in crons, f


def test_every_job_that_writes_the_record_waits_its_turn():
    for f, text in workflows().items():
        if f in ("tests.yml", "go-live-rehearsal.yml"):
            continue
        if re.search(r"tri\.py (inbox|add|go-live|reset-staging)|jobs/(prices|draw|random_review|testfill)\.py", text) and f != "draw-sweep.yml":
            assert "group: ledger, cancel-in-progress: false, queue: max" in text, f
            assert "ref: main" in text or "git reset -q --hard origin/main" in text, f


def test_a_merger_into_a_company_already_held_uses_its_id(repo, monkeypatch):
    start(repo, DRAW, BUY)
    monkeypatch.setattr(tri, "ROOT", str(repo))
    assert tri.held_as("AAA") == "A" and tri.held_as("ZZZ") is None and tri.held_as(None) is None


def test_a_missed_january_seal_is_made_up_for(repo, monkeypatch):
    monkeypatch.setattr(ledger, "today_utc", lambda: "2027-02-01")
    start(repo, {**DRAW, "date": "2026-03-03"}, {**BUY, "date": "2026-03-04"}, {**NOTE, "date": "2027-02-01"})
    head = ledger.load(str(repo))[1]["hash"]
    assert ledger.unsealed_years(str(repo), 2027) == [(2026, head)]
    ledger.append(str(repo), dict(type="seal", date="2027-02-01", year=2026, head=head))
    assert ledger.unsealed_years(str(repo), 2027) == []
    assert [y for y, _ in ledger.unsealed_years(str(repo), 2028)] == [2027]


DEALS = dict(cash_takeover=dict(price=20.0), delisting=dict(price=4.0), bankruptcy={},
             stock_merger=dict(new_id="N", new_ticker="NNN", ratio=0.5),
             mixed=dict(action="stock_merger", new_id="N", new_ticker="NNN", ratio=0.25, cash_per_share=6.0, new_price=30.0),
             spinoff=dict(new_id="N", new_ticker="NNN", ratio=0.25, cost_share=0.2))
WORTH = dict(cash_takeover=2000, delisting=400, bankruptcy=0, stock_merger=100 * .5 * 32, mixed=600 + 100 * .25 * 32, spinoff=100 * 12 + 25 * 32)


@pytest.mark.parametrize("kind", DEALS)
def test_every_deal_gives_the_hand_worked_value_on_time_and_late(repo, kind):
    """100 shares at $10. The expected values are worked out by hand."""
    deal = dict(dict(type="corporate", date="2026-03-05", id="A", action=kind, note="a source"), **DEALS[kind])
    series = dict(prices={"A": S(("2026-03-03", 10.0), ("2026-03-09", 12.0)), "N": S(("2026-03-05", 30.0), ("2026-03-09", 32.0))},
                  SPY=S(("2026-03-02", 100.0)), RSP=S(("2026-03-02", 100.0)), TBILL=S())
    on_time = [dict(e, seq=n) for n, e in enumerate((DRAW, BUY, deal, NOTE))]
    late = [dict(e, seq=n) for n, e in enumerate((DRAW, BUY, NOTE))]
    late.append(dict(ledger.place(late, deal), seq=3))
    assert late[-1]["counts_from"] == "2026-03-05"
    res = [engine.run(ledger.effective(x), series, PARAMS, "2026-03-10")["portfolios"]["random"] for x in (on_time, late)]
    assert res[0]["value"] == pytest.approx(WORTH[kind], abs=0.01)
    assert {k: v for k, v in res[0].items() if k != "rows"} == {k: v for k, v in res[1].items() if k != "rows"}
    assert tri.received_from(on_time) == ({"N": "A"} if "new_id" in deal else {})


# ---------------------------------------------------------------- a company drawn again (M1)
T7 = {k: {"result": "fail"} for k in ("understand", "moat", "economics", "management", "balance", "predict", "valuation")}
P7 = {k: {"result": "pass"} for k in T7}
VERDICT = dict(type="ai_verdict", id="A", model="m", protocol="4.0", kind="entry")
DECIDE = dict(type="owner_decision", id="A", accepts_ai=True, reason="As the AI found.")


def test_redrawn_company_not_held_gets_a_fresh_entry_review(repo, monkeypatch):
    start(repo, DRAW, BUY, {**VERDICT, "date": "2026-03-04", "result": "fail", "tests": T7},
          {**DECIDE, "date": "2026-03-05", "decision": "fail", "tests": {k: "fail" for k in T7}})
    redraw = {**DRAW, "date": "2026-06-01", "redraw": True}
    start(repo, redraw)
    import research_queue
    evs = log(repo)
    assert [w["id"] for w in research_queue.waiting(evs)] == ["A"]          # the retry job sees it as waiting again
    assert [p["id"] for p in deadlines.pending(evs, "2026-06-02")] == ["A"]   # and the reminders count from the new draw
    assert deadlines.redraw_reviews(evs, "2026-06-02") == []
    res = engine.run(evs, dict(prices={"A": S(("2026-03-02", 10.0))}, SPY=S(("2026-03-02", 1.0)), RSP=S(("2026-03-02", 1.0)), TBILL=S()), PARAMS, "2026-06-02")
    assert "A" not in res["decisions"] and "A" not in res["verdicts"]       # the site and the desk show it as awaiting a decision
    # A new verdict needs no re-run reason: it answers a new draw, not the old one
    start(repo, {**VERDICT, "date": "2026-06-03", "result": "pass", "tests": P7},
          {**DECIDE, "date": "2026-06-04", "decision": "pass", "tests": {k: "pass" for k in T7}, "decided_at": "2026-06-04T15:00:00Z"},
          dict(type="buy", date="2026-06-04", portfolio="wc", id="A", price=11.0, kind="entry"))
    evs = log(repo)
    assert research_queue.waiting(evs) == [] and deadlines.pending(evs, "2026-06-05") == []


def test_redrawn_company_held_by_warren_charlie_is_a_review(repo):
    start(repo, DRAW, BUY, {**VERDICT, "date": "2026-03-04", "result": "pass", "tests": P7},
          {**DECIDE, "date": "2026-03-05", "decision": "pass", "tests": {k: "pass" for k in T7}},
          dict(type="buy", date="2026-03-06", portfolio="wc", id="A", price=10.0, kind="entry"),
          {**DRAW, "date": "2026-06-01", "redraw": True})
    import research_queue
    evs = log(repo)
    assert research_queue.waiting(evs) == [] and deadlines.pending(evs, "2026-06-02") == []   # no new decision is asked for
    assert [r["id"] for r in deadlines.redraw_reviews(evs, "2026-06-02")] == ["A"]            # a review is
    res = engine.run(evs, dict(prices={"A": S(("2026-03-02", 10.0))}, SPY=S(("2026-03-02", 1.0)), RSP=S(("2026-03-02", 1.0)), TBILL=S()), PARAMS, "2026-06-02")
    assert res["decisions"]["A"]["decision"] == "pass"
    start(repo, dict(type="review", date="2026-06-03", portfolio="wc", id="A", kind="redraw", result="hold", note="still good"))
    assert deadlines.redraw_reviews(log(repo), "2026-06-04") == []
    # and a second Warren–Charlie buy is still refused while it is held
    with pytest.raises(ValueError):
        ledger.append(str(repo), {**DECIDE, "date": "2026-06-04", "decision": "pass", "accepts_ai": False, "reason": "x" * 25,
                                  "tests": {k: "pass" for k in T7}})
        ledger.append(str(repo), dict(type="buy", date="2026-06-05", portfolio="wc", id="A", price=11.0, kind="entry"))


# ---------------------------------------------------------------- reviews due (R1-R3, dividend cuts, going concern)
def held_by_wc(repo):
    start(repo, DRAW, BUY, {**VERDICT, "date": "2026-03-04", "result": "pass", "tests": P7},
          {**DECIDE, "date": "2026-03-05", "decision": "pass", "tests": {k: "pass" for k in T7}},
          dict(type="buy", date="2026-03-06", portfolio="wc", id="A", price=10.0, kind="entry"))


def test_filings_put_reviews_on_the_desk_list(repo, monkeypatch):
    held_by_wc(repo)
    monkeypatch.setattr(common, "REVIEWS_DUE", str(repo / "data" / "reviews-due.json"))
    opened = []
    monkeypatch.setattr(edgar, "issue_once", lambda t, b, *a, **k: opened.append((t, b)) or True)
    c = dict(cik="0000000001", ticker="AAA", name="A Co")
    found = {"hits": {"hits": [{"_id": "0000000001-26-000009:a.htm", "_source": {"adsh": "0000000001-26-000009"}}]}}
    edgar.report(c, "A", ("10-Q", "0000000001-26-000005", "2026-05-01", ""), {"A"}, set(), fetch=lambda u: {"hits": {"hits": []}})
    edgar.report(c, "A", ("10-K", "0000000001-26-000009", "2026-08-01", ""), {"A"}, set(), fetch=lambda u: found)
    edgar.report(c, "A", ("10-K", "0000000001-26-000010", "2026-09-01", ""), {"A"}, set(), fetch=lambda u: (_ for _ in ()).throw(OSError("down")))
    titles = [t for t, _ in opened]
    assert titles == ["Quarterly report to read: AAA (2026-05-01)", "Annual review due: AAA (2026-08-01)", "Annual review due: AAA (2026-09-01)"]
    assert "going-concern" in opened[1][1] and "going-concern" not in opened[2][1]   # a search that can't be asked adds nothing
    due = json.load(open(repo / "data" / "reviews-due.json"))
    assert [(d["kind"], d["date"]) for d in due] == [("quarterly", "2026-05-01"), ("annual", "2026-08-01"), ("annual", "2026-09-01")]
    # a review on or after an item answers it
    start(repo, dict(type="review", date="2026-08-02", portfolio="wc", id="A", kind="annual", result="hold", note="still passes"))
    common.prune_reviews_due(log(repo))
    assert [d["date"] for d in json.load(open(repo / "data" / "reviews-due.json"))] == ["2026-09-01"]


def test_a_dividend_cut_asks_for_a_review(repo, monkeypatch):
    held_by_wc(repo)
    evs = log(repo) + [dict(type="dividend", date=d, id="A", amount=0.5) for d in
                       ("2026-03-10", "2026-06-10", "2026-09-10", "2026-12-10", "2027-03-10", "2027-06-10", "2027-09-10", "2027-12-10")]
    assert deadlines.dividend_cuts(evs, "2028-03-22") == []
    evs.append(dict(type="dividend", date="2028-03-10", id="A", amount=0.1))
    cut = deadlines.dividend_cuts(evs, "2028-03-22")
    assert [(c["id"], c["date"], c["amount"], c["before"]) for c in cut] == [("A", "2028-03-10", 0.1, 0.5)]


def test_an_uneven_payer_is_not_taken_for_a_cut(repo, monkeypatch):
    held_by_wc(repo)
    evs = log(repo)
    for y in (2026, 2027, 2028):     # a large final dividend and a small interim one, every year
        evs += [dict(type="dividend", date=f"{y}-04-10", id="A", amount=0.9), dict(type="dividend", date=f"{y}-10-10", id="A", amount=0.1)]
    assert deadlines.dividend_cuts(evs, "2028-12-22") == []


def test_the_watchdog_sees_a_live_site_left_behind(tmp_path, monkeypatch):
    import datetime as dt, json, os, sys
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "jobs"))
    import watchdog
    os.makedirs(tmp_path / "site" / "data")
    json.dump({"meta": {"built": "2027-01-04T22:00Z", "head": "new", "events": 10}}, open(tmp_path / "site" / "data" / "site.json", "w"))
    monkeypatch.setattr(watchdog, "ROOT", str(tmp_path))
    opened = []
    monkeypatch.setattr(watchdog, "issue_once", lambda title, **k: opened.append(title))
    now = dt.datetime(2027, 1, 5, 3, 0, tzinfo=dt.timezone.utc)
    assert watchdog.live_site_behind(now, lambda u: {"meta": {"head": "new"}}) is True
    assert watchdog.live_site_behind(now, lambda u: {"meta": {"head": "old", "built": "2027-01-03T22:00Z", "events": 9}}) is False
    assert opened and opened[0].startswith("The live site is behind the record")
    assert watchdog.live_site_behind(dt.datetime(2027, 1, 4, 23, 0, tzinfo=dt.timezone.utc), lambda u: 1 / 0) is None   # still deploying


# ---------------------------------------------------------------- a review saved from the desk acts at the next close
def test_a_desk_review_sells_and_tops_up_only_at_the_first_close_after_it(repo, monkeypatch):
    stored = dict(conservative_value_per_share=50.0, base_owner_earnings=500.0, diluted_shares=100.0, peer_multiple_p25=20.0, as_of="2026-03-04")
    start(repo, DRAW, BUY, {**VERDICT, "date": "2026-03-04", "result": "pass", "tests": P7, "test7": stored},
          {**DECIDE, "date": "2026-03-05", "decision": "pass", "tests": {k: "pass" for k in T7}},
          dict(type="buy", date="2026-03-06", portfolio="wc", id="A", price=10.0, kind="entry"),
          dict(type="dividend", date="2026-03-10", id="A", amount=5.0))    # $500 of Cash for the top-up
    # saved on a Friday evening: the Friday close is already known, so neither the sale nor the top-up may use it
    keep = dict(type="review", date="2026-03-13", portfolio="wc", id="A", kind="quarterly", result="hold", note="fine",
                decided_at="2026-03-13T23:10:00Z", topup_max=300.0)
    start(repo, keep)
    rv = [e for e in log(repo) if e["type"] == "review"][-1]
    assert prices.waiting_reviews(log(repo)) == [rv] and common.buy_session(rv) == "2026-03-16"
    buy = prices.review_fill(log(repo), rv, dict(date="2026-03-16", close=12.0))
    assert buy["type"] == "buy" and buy["kind"] == "topup" and buy["price"] == 12.0 and buy["review_seq"] == rv["seq"]
    late_fail = prices.review_fill(log(repo), rv, dict(date="2026-03-16", close=80.0))
    assert late_fail["type"] == "note" and "no longer passes" in late_fail["text"]
    start(repo, buy)
    assert prices.waiting_reviews(log(repo)) == []
    sell = dict(type="review", date="2026-03-20", portfolio="wc", id="A", kind="event", result="exit", rule="X2", note="moat gone",
                decided_at="2026-03-20T22:00:00Z")
    start(repo, sell)
    assert "A" in common.held(log(repo), "wc")                       # still held until the next close
    rv2 = [e for e in log(repo) if e["type"] == "review"][-1]
    ex = prices.review_fill(log(repo), rv2, dict(date="2026-03-23", close=8.15))
    assert ex == dict(type="exit", date="2026-03-23", portfolio="wc", id="A", rule="X2", price=8.15, review_seq=rv2["seq"],
                      source="Tiingo close, the first close after the review")
    data = dict(prices={"A": S(("2026-03-02", 10.0), ("2026-03-13", 13.07), ("2026-03-16", 12.0), ("2026-03-20", 13.07), ("2026-03-23", 8.15))},
                SPY=S(("2026-03-02", 100.0)), RSP=S(("2026-03-02", 100.0)), TBILL=S(("2026-03-02", 0.0)))
    before = engine.run(ledger.effective(log(repo)), data, PARAMS, "2026-03-22")["portfolios"]["wc"]
    assert [p["id"] for p in before["positions"] if p.get("exit") is None or not p["exit"]] == ["A"]
    start(repo, ex)
    assert "A" not in common.held(log(repo), "wc") and prices.waiting_reviews(log(repo)) == []
    wc = engine.run(ledger.effective(log(repo)), data, PARAMS, "2026-03-24")["portfolios"]["wc"]
    p = wc["positions"][0]
    assert p["exit"]["price"] == 8.15 and p["exit"]["date"] == "2026-03-23" and abs(p["invested"] - 1300.0) < 0.01   # $300 at $12
    assert abs(p["shares"] - (100 + 300 / 12)) < 1e-6
