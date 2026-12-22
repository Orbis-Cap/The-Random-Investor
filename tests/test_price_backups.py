"""Backup price sources and the full recheck: each source takes over when the ones above it are off, nothing is used that
two sources disagree on or that the owner may not show, and a recheck adds what the record missed, and puts right a stored close both sources prove wrong, keeping the old one."""
import json, os, urllib.error
import pytest
import common, ledger, prices, pricesources, recheck

READY = pricesources.ready            # the real one: conftest switches it off for every test
DAYS = ["2026-03-02", "2026-03-03", "2026-03-04", "2026-03-05", "2026-03-06", "2026-03-09", "2026-03-10"]
ORDER = ["alpaca", "massive", "fmp", "alphavantage", "twelvedata", "yahoo"]   # the config's order; SimFin has its own tests
T0 = {d: int(__import__("calendar").timegm((*map(int, d.split("-")), 14, 30, 0))) for d in DAYS}


def close(d):
    return 20.0 if d < "2026-03-09" else 10.0                    # 2 for 1 on 9 March; dividend of 0.5 on 6 March


def service(url, headers=None, **k):
    """Answers in the shape each service really sends."""
    days = [d for d in DAYS]
    if "alpaca" in url:
        if "corporate-actions" in url:
            return dict(corporate_actions=dict(cash_dividends=[dict(symbol="AAA", rate=0.5, ex_date="2026-03-06")], forward_splits=[dict(symbol="AAA", new_rate=2, old_rate=1, ex_date="2026-03-09")]), next_page_token=None)
        if "page_token" not in url:                               # two pages, as a long answer comes
            return dict(bars=dict(AAA=[dict(t=d + "T05:00:00Z", c=close(d)) for d in days[:3]]), next_page_token="p2")
        return dict(bars=dict(AAA=[dict(t=d + "T05:00:00Z", c=close(d)) for d in days[3:]]), next_page_token=None)
    if "massive" in url:
        if "/grouped/" in url:
            d = url.split("stocks/")[1][:10]
            return dict(results=[dict(T="ZZZ", c=1.0), dict(T="AAA", c=close(d))] if d in days else None)
        if "/range/" in url:
            return dict(results=[dict(t=T0[d] * 1000, c=close(d)) for d in days])
        return dict(results=[dict(ticker="AAA", ex_dividend_date="2026-03-06", cash_amount=0.5)] if "dividends" in url else [dict(ticker="AAA", execution_date="2026-03-09", split_from=1, split_to=2)])
    if "yahoo" in url:                                            # adjusted for the split
        return dict(chart=dict(result=[dict(meta=dict(gmtoffset=-18000), timestamp=[T0[d] for d in days], indicators=dict(quote=[dict(close=[10.0] * len(days))]),
                    events=dict(dividends={"1": dict(date=T0["2026-03-06"], amount=0.25)}, splits={"2": dict(date=T0["2026-03-09"], numerator=2, denominator=1)}))]))
    if "financialmodelingprep" in url:
        return [dict(date="2026-03-06", dividend=0.5)] if "dividends" in url else [dict(date="2026-03-09", numerator=2, denominator=1)] if "splits" in url else [dict(date=d, adjClose=close(d)) for d in reversed(days)]
    if "alphavantage" in url:
        return {"Time Series (Daily)": {d: {"4. close": str(close(d))} for d in reversed(days)}} if "TIME_SERIES" in url else dict(data=[dict(ex_dividend_date="2026-03-06", amount="0.5")] if "DIVIDENDS" in url else [dict(effective_date="2026-03-09", split_factor="2.0000")])
    if "simfin" in url:                                           # adjusted for the split, which it doesn't mention
        cols = ["Date", "Dividend Paid", "Common Shares Outstanding", "Last Closing Price", "Adjusted Closing Price"]
        return [dict(ticker="AAA", columns=cols, data=[[d, 0.25 if d == "2026-03-06" else None, 1, 10.0, 9.9] for d in days])]
    if "twelvedata" in url:
        return dict(values=[dict(datetime=d, close=str(close(d))) for d in reversed(days)])
    raise urllib.error.URLError("unknown")


@pytest.fixture
def net(tmp_path, monkeypatch):
    """Every backup has its key; `off` switches sources off, `signed` says which may supply."""
    state = dict(off=set(), signed=set(ORDER))
    for _, keys, _, _ in pricesources.SOURCES.values():
        for k in keys:
            monkeypatch.setenv(k, "k")
    host = dict(alpaca="alpaca.markets", massive="massive.com", yahoo="yahoo.com", fmp="financialmodelingprep", alphavantage="alphavantage", twelvedata="twelvedata", simfin="simfin.com")
    def get(url, headers=None, **k):
        if any(host[n] in url for n in state["off"]):
            raise urllib.error.URLError("down")
        return service(url, headers)
    monkeypatch.setattr(pricesources, "get", get)
    monkeypatch.setattr(pricesources, "paced", lambda *a: None)
    monkeypatch.setattr(pricesources, "_market", {})
    monkeypatch.setattr(pricesources, "ready", READY)
    monkeypatch.setattr(pricesources, "signed_off", lambda: state["signed"])
    return state


def test_every_source_gives_the_same_rows(net):
    want = None
    for n in ORDER:
        rows = pricesources.fetch(n, "AAA", DAYS[0], DAYS[-1])
        assert [r["date"] for r in rows] == DAYS and [r["close"] for r in rows] == [close(d) for d in DAYS], n
        if pricesources.gives_events(n):
            want = want or rows
            assert rows == want, n
    assert [(r["date"], r["divCash"]) for r in want if r["divCash"]] == [("2026-03-06", 0.5)]
    assert [(r["date"], r["splitFactor"]) for r in want if r["splitFactor"] != 1] == [("2026-03-09", 2.0)]
    assert pricesources.fetch("massive", "AAA", DAYS[4], DAYS[-1]) == want[4:]       # a few days: read market-wide


def test_each_backup_takes_over_when_those_above_it_are_off(net):
    for i, n in enumerate(ORDER):
        if n == "twelvedata":                                     # closes only: may check, never supply
            continue
        net["off"] = set(ORDER[:i]); pricesources._market.clear()
        rows, supplier, checker, trouble = pricesources.backup("AAA", "2026-03-06", 20.0, DAYS[0], DAYS[-1])
        assert (supplier, trouble) == (n, None) and checker == (ORDER + [None])[i + 1]
        assert rows[-1]["close"] == 10.0
    net["off"] = set(ORDER) - {"twelvedata"}
    assert pricesources.backup("AAA", "2026-03-06", 20.0, DAYS[0], DAYS[-1])[0] is None


def test_what_a_backup_may_not_do(net):
    ask = lambda last="2026-03-06", c=20.0: pricesources.backup("AAA", last, c, DAYS[0], DAYS[-1])
    net["signed"] = {"tiingo", "finnhub"}
    assert ask() == (None, None, None, None)                      # no permission to show any of them
    net["signed"] = {"yahoo"}
    assert ask()[1:3] == ("yahoo", "alpaca")                      # the others still check it
    assert "stored close is 33" in ask(c=33.0)[3]                 # another company's ticker, or a wrong close
    net["off"] = set(ORDER) - {"yahoo"}; pricesources._market.clear()
    assert ask()[1:] == ("yahoo", None, None)                     # alone, it must match the stored close
    assert ask(last=None, c=None)[0] is None                      # nothing stored to match: wait for a second source


def test_two_sources_that_disagree_stop_it(net, monkeypatch):
    real = pricesources.SOURCES["massive"]
    bad = lambda t, a, b: [dict(r, close=r["close"] * (1.02 if r["date"] == DAYS[-1] else 1)) for r in real[3](t, a, b)]
    monkeypatch.setitem(pricesources.SOURCES, "massive", (*real[:3], bad))
    ask = lambda: pricesources.backup("AAA", "2026-03-06", 20.0, DAYS[0], DAYS[-1])
    net["off"] = set(ORDER) - {"alpaca", "massive"}
    rows, _, _, trouble = ask()
    assert rows is None and trouble == "Alpaca and Massive disagree on the close on 2026-03-10: 10 against 10.2"
    net["off"] = set()                                            # a third source outvotes the one that is wrong
    assert ask()[1:] == ("alpaca", "fmp", None)


def test_simfin_supplies_only_next_to_a_source_that_reports_splits(net):
    ask = lambda last, c, start=DAYS[0]: pricesources.backup("AAA", last, c, start, DAYS[-1])
    net["signed"], net["off"] = {"simfin"}, {"alpaca", "massive"}
    rows, supplier, checker, trouble = ask("2026-03-09", 10.0)
    assert (supplier, checker, trouble) == ("simfin", "fmp", None) and [r["date"] for r in rows] == DAYS[-1:]
    assert ask("2026-03-06", 20.0) == (None, None, None, None)    # a split since the stored close: passed over, no alarm
    net["off"] = set(ORDER) - {"twelvedata"}
    assert ask("2026-03-09", 10.0) == (None, None, None, None)    # Twelve Data can't vouch for splits either
    net["signed"], net["off"] = {"yahoo"}, {"alpaca", "massive"}
    assert ask("2026-03-06", 20.0)[1] == "yahoo"                  # as a checker it never blocks a split night
    assert not pricesources.gives_events("simfin")                # so a full recheck doesn't lean on it


def test_alpacas_after_tax_dividends_are_not_used(net, monkeypatch):
    def foreign(url, headers=None, **k):
        j = service(url, headers)
        for x in (j.get("corporate_actions") or {}).get("cash_dividends", []) if isinstance(j, dict) else []:
            x.update(foreign=True, rate=0.375)
        return j
    monkeypatch.setattr(pricesources, "get", foreign)
    assert pricesources.fetch("alpaca", "AAA", DAYS[0], DAYS[-1]) is None
    assert pricesources.backup("AAA", "2026-03-06", 20.0, DAYS[0], DAYS[-1])[1] == "massive"


def test_simfin_checks_dividends(net):
    rows = pricesources.fetch("simfin", "AAA", DAYS[0], DAYS[-1])
    less = [dict(r, divCash=0.0) for r in rows]
    assert "dividend on 2026-03-06" in pricesources.difference(rows, less, "dividends") and pricesources.difference(rows, rows, "dividends") is None


# ---------------------------------------------------------------- the nightly job with Tiingo down
@pytest.fixture
def repo(tmp_path, monkeypatch):
    for d in ("config", "events", "data/prices", "data/rates"):
        os.makedirs(tmp_path / d)
    (tmp_path / "config" / "mode.json").write_text('{"mode": "live"}')
    for m in (common, prices):
        monkeypatch.setattr(m, "ROOT", str(tmp_path))
    monkeypatch.setattr(prices, "PDIR", str(tmp_path / "data" / "prices"))
    monkeypatch.setattr(prices, "tbill", lambda: None)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    told = []
    for m in (prices, recheck):
        monkeypatch.setattr(m, "issue_once", lambda title, body, **k: told.append((title, body)) or True)
    ledger.append(str(tmp_path), dict(type="draw", date=DAYS[0], id="CIK1", ticker="AAA", name="A Co", seed="x"))
    return tmp_path, told


def down(*a, **k):
    raise urllib.error.URLError("down")


def csv_rows(root, cid):
    return (root / "data" / "prices" / f"{cid}.csv").read_text().split("\n")[1:-1]


def test_a_night_without_tiingo_goes_on_the_record(repo, net, monkeypatch):
    root, told = repo
    # SPY and RSP are asked for by the same chain; here every ticker is served AAA's figures
    monkeypatch.setattr(pricesources, "get", lambda url, headers=None, **k: service(url.replace("SPY", "AAA").replace("RSP", "AAA")))
    net["off"] = set(); net["signed"] = {"yahoo", "fmp"}
    monkeypatch.setattr(pricesources, "ready", lambda: ["yahoo", "fmp"])
    monkeypatch.setattr(prices, "tiingo", lambda t, start: [dict(date=d, close=close(d), divCash=0, splitFactor=1) for d in DAYS[:4] if d >= start])
    monkeypatch.setattr(prices, "today", lambda: DAYS[3])
    prices.main()                                                 # Tiingo's last good night: the buy at 3 March's close
    monkeypatch.setattr(prices, "tiingo", down)
    monkeypatch.setattr(prices, "today", lambda: DAYS[-1])        # evening of 10 March: 10 March isn't asked yet
    with pytest.raises(SystemExit):                               # Tiingo's failure is still reported
        prices.main()
    assert [r[:10] for r in csv_rows(root, "CIK1")][-1] == "2026-03-09"
    monkeypatch.setattr(prices, "today", lambda: "2026-03-11")
    with pytest.raises(SystemExit):
        prices.main()
    evs = common.events()
    assert ledger.verify(ledger.load(str(root)))[0] and not told
    assert csv_rows(root, "CIK1")[-3:] == ["2026-03-06,20.0", "2026-03-09,10.0", "2026-03-10,10.0"]
    got = [(e["type"], e["date"], e["source"]) for e in evs if e["type"] in ("dividend", "split")]
    assert got == [("dividend", "2026-03-06", "Yahoo Finance divCash (ex-date)"), ("split", "2026-03-09", "Yahoo Finance splitFactor")]
    notes = (root / "data" / "price-notes.csv").read_text().split("\n")
    assert "2026-03-10,CIK1,10,Yahoo Finance,Financial Modeling Prep" in notes and "2026-03-10,SPY,10,Yahoo Finance,Financial Modeling Prep" in notes
    # Tiingo is back and dates the dividend a day apart: not paid twice, and the backup's closes stay as they are
    monkeypatch.setattr(prices, "tiingo", lambda t, start: [dict(date=d, close=close(d), divCash=0.5 if d == "2026-03-05" else 0, splitFactor=2 if d == "2026-03-09" else 1) for d in DAYS if d >= start])
    prices.main()
    assert [e["type"] for e in common.events()] == [e["type"] for e in evs]


def test_a_disagreement_is_told_and_recorded_nowhere(repo, net, monkeypatch):
    root, told = repo
    test_a = lambda t, start: [dict(date=d, close=close(d), divCash=0, splitFactor=1) for d in DAYS[:4] if d >= start]
    monkeypatch.setattr(prices, "tiingo", test_a); monkeypatch.setattr(prices, "today", lambda: DAYS[3])
    prices.main()
    before = csv_rows(root, "CIK1"), common.events()
    monkeypatch.setattr(prices, "tiingo", down); monkeypatch.setattr(prices, "today", lambda: "2026-03-11")
    monkeypatch.setattr(pricesources, "backup", lambda *a: (None, None, None, "Alpaca and Yahoo Finance disagree on the close"))
    with pytest.raises(SystemExit):
        prices.main()
    assert (csv_rows(root, "CIK1"), common.events()) == before
    assert any("disagree on" in t for t, _ in told)


# ---------------------------------------------------------------- the full recheck
def held(root, monkeypatch, price=20.0, spoil=None):
    ledger.append(str(root), dict(type="buy", date=DAYS[1], portfolio="random", id="CIK1", price=price))
    ledger.append(str(root), dict(type="note", date=DAYS[-1], text="a later entry"))
    stored = {d: close(d) for d in DAYS[1:]}
    stored.update(spoil or {})
    (root / "data" / "prices" / "CIK1.csv").write_text("date,close\n" + "".join(f"{d},{v}\n" for d, v in stored.items() if v))
    rows = pricesources.fetch("yahoo", "AAA", DAYS[0], DAYS[-1])
    monkeypatch.setattr(prices, "tiingo", lambda t, start: [r for r in rows if r["date"] >= start])
    monkeypatch.setattr(recheck, "today", lambda: DAYS[-1])
    monkeypatch.setattr(pricesources, "ready", lambda: ["yahoo"])


def test_a_recheck_adds_what_the_record_missed(repo, net, monkeypatch):
    root, told = repo
    held(root, monkeypatch)
    old = (root / "events" / "2026.jsonl").read_text(), csv_rows(root, "CIK1")
    recheck.main(["--dry", "CIK1"])
    assert (root / "events" / "2026.jsonl").read_text() == old[0]
    recheck.main(["CIK1"]); recheck.main(["CIK1"])
    fixes = [(e["adds"], e["ex_date"], e.get("amount", e.get("ratio"))) for e in common.events() if e["type"] == "correction"]
    assert fixes == [("dividend", "2026-03-06", 0.5), ("split", "2026-03-09", 2.0)] and not told
    assert (root / "events" / "2026.jsonl").read_text().startswith(old[0]) and csv_rows(root, "CIK1") == old[1]


def test_a_recheck_puts_stored_closes_right_and_keeps_the_old_ones(repo, net, monkeypatch):
    root, told = repo
    held(root, monkeypatch, price=25.0, spoil={"2026-03-05": 27.0, "2026-03-04": None})
    old = csv_rows(root, "CIK1")
    recheck.main(["--dry", "CIK1"])
    assert csv_rows(root, "CIK1") == old                          # a dry run writes nothing
    recheck.main(["CIK1"]); recheck.main(["CIK1"])
    good = {d: close(d) for d in DAYS[1:]}
    assert csv_rows(root, "CIK1") == [f"{d},{v}" for d, v in sorted(good.items())]   # the wrong close and the missing one
    kept = (root / "data" / "price-corrections.csv").read_text().split("\n")
    assert kept[1:3] == [f"2026-03-04,CIK1,,{good['2026-03-04']:g},Tiingo and Yahoo Finance,{DAYS[-1]}",
                         f"2026-03-05,CIK1,27,{good['2026-03-05']:g},Tiingo and Yahoo Finance,{DAYS[-1]}"] and kept[3] == ""   # once
    assert [e["price"] for e in common.events() if e["type"] == "buy"] == [25.0]
    notes = [e for e in common.events() if e.get("topic") == "price_check"]
    assert len(notes) == 1 and "records a buy at 25" in notes[0]["reason"]
    day = next(e["date"] for e in common.events() if e["type"] == "buy")
    right = next(r["close"] for r in prices.tiingo("AAA", DAYS[0]) if r["date"][:10] == day)
    assert notes[0]["replaces"] == {"price": right} and [e["price"] for e in common.happened() if e["type"] == "buy"] == [right]   # counts from the day of the buy
    body = told[0][1]
    assert "1 stored close(s)" in body and "no stored close, the first 2026-03-04" in body and "bought at 25" in body
    assert "2 stored close(s) on which Tiingo and Yahoo Finance agree were put right" in body


def test_one_source_alone_changes_nothing(repo, net, monkeypatch):
    root, told = repo
    held(root, monkeypatch)
    rows = [dict(r, divCash=0, splitFactor=1) for r in prices.tiingo("AAA", DAYS[0])]
    monkeypatch.setattr(prices, "tiingo", lambda t, start: rows)
    recheck.main(["CIK1"])
    assert not [e for e in common.events() if e["type"] == "correction"]
    assert "Yahoo Finance has a split of 2 on 2026-03-09" in told[0][1] and "Yahoo Finance has a dividend of 0.5 on 2026-03-06" in told[0][1]


def test_one_sources_mistake_is_no_finding(repo, net, monkeypatch):
    root, told = repo
    held(root, monkeypatch)
    real = pricesources.SOURCES["alpaca"]                       
    monkeypatch.setitem(pricesources.SOURCES, "alpaca", (*real[:3], lambda t, a, b: [dict(r, divCash=r["divCash"] * 0.75) for r in real[3](t, a, b)]))
    monkeypatch.setattr(pricesources, "ready", lambda: ["alpaca", "simfin", "yahoo"])
    recheck.main(["CIK1"])
    assert not told and [e.get("amount") for e in common.events() if e.get("adds") == "dividend"] == [0.5]


def test_when_a_recheck_is_due(repo, net, monkeypatch):
    root, _ = repo
    held(root, monkeypatch)
    opened = recheck.opened_on(common.events())
    due = lambda state, day=DAYS[-1]: recheck.due(common.events(), opened, state, day)
    assert due({}) == []                                          # bought days ago and nothing has happened
    assert due({}, "2026-06-05") == ["CIK1"]                      # 90 days on
    recheck.main(["CIK1"])                                        # adds the split it finds, which is no reason to look again
    state = json.loads((root / "data" / "price-rechecks.json").read_text())
    assert due(state) == []
    ledger.append(str(root), dict(type="ticker_change", date=DAYS[-1], id="CIK1", ticker="AAB"))
    assert due(state) == ["CIK1"]                                 # an event
    prices.note_source("CIK1", [dict(date=DAYS[-1], close=10.0)], "Yahoo Finance", None)
    state["CIK1"]["seq"] = 99
    assert due(state) == ["CIK1"]                                 # a close from a backup source
