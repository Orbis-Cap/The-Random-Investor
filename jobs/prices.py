"""Weekdays after the close: daily closes, dividends, splits, T-bill rate,
and the Random Portfolio's buy at the next close after each draw.

Provider: Tiingo end-of-day (free key, TIINGO_API_KEY). Raw closes go to
data/prices/<id>.csv. SPY and RSP become total-return levels built here, one day at a
time, from the raw close and the dividend paid that day (bench_levels): Tiingo's adjusted closes
are re-based at every ex-date, so stored adjusted levels would silently drop each dividend. Dividends and splits become ledger events.
T-bill: FRED DTB3 (3-month, secondary market), no key needed.

The night, step by step (main):
  benchmarks()    SPY and RSP total-return levels
  waiting_buys()  what still has to be bought: draws for Random, Pass decisions for Warren-Charlie
  tiingo_latest() tonight's close, dividend and split for every company, in one request per 100
  read_company()  one company's new closes, and the entries they call for
  from_backups()  the same from a backup source, for a company Tiingo had nothing for by the next day
  record()        those entries, on time or as late ones
  *_check()       alerts for the owner; tbill() the cash rate

Every step can be run again: it looks at the record first and adds only what is missing. One company's failure never
stops the others, and a failure is reported at the end, after everything that did work has been recorded."""
import csv, datetime as dt, io, json, os, sys, time
import pricesources
from common import (ROOT, get, add, add_all, closes, events, today, held, company, buy_session, trading_day, issue_once, ledger,
                    load_json, save_text)

KEY = os.environ.get("TIINGO_API_KEY") or os.environ.get("PRICE_API_KEY", "")   # PRICE_API_KEY: the old name, still read
PDIR = os.path.join(ROOT, "data", "prices")


def tiingo(ticker, start):
    """Tiingo's daily rows for a ticker from a date on: close, divCash and splitFactor for each trading day."""
    t = ticker.replace(".", "-")
    rows = get(f"https://api.tiingo.com/tiingo/daily/{t}/prices?startDate={start}&token={KEY}")
    return [r for r in rows if trading_day(r["date"][:10])]


BATCH = 100   # tickers in one request


def tiingo_latest(tickers):
    """{ticker: its newest daily row}, the same row tiingo() ends with, for many tickers in one request. Tiingo's
    documentation doesn't describe this form of the request, so it may change: whatever it leaves out, or everything if
    it fails, is read one company at a time as before."""
    out = {}
    if not KEY:
        return out
    for i in range(0, len(tickers), BATCH):
        name = {t.replace(".", "-").upper(): t for t in tickers[i:i + BATCH]}
        try:
            rows = get(f"https://api.tiingo.com/tiingo/daily/prices?tickers={','.join(name)}&token={KEY}")
        except (OSError, ValueError) as ex:
            print(f"latest closes in one request: no answer ({type(ex).__name__})")
            continue
        for r in rows if isinstance(rows, list) else []:   # a refusal comes as {"detail": ...}
            t = name.get(str(r.get("ticker", "")).upper())
            if t and r.get("close") and str(r.get("date", ""))[:1].isdigit() and trading_day(r["date"][:10]):
                out[t] = r
    return out


def merge_csv(path, rows, header):
    """Add {date: value} to a stored daily file. A day read again takes the newer value; other days stay as they are."""
    old = {}
    if os.path.exists(path):
        with open(path) as fh:
            old = {r[0]: r[1] for r in csv.reader(fh) if r and r[0][:1].isdigit()}
    old.update(rows)
    save_text(path, header + "\n" + "".join(f"{d},{v}\n" for d, v in sorted(old.items())))


LOOKBACK = 14   # days before the last stored close that are read again, for dividends and splits the feed reported late


def look_back(last, floor):
    """The day to read from: LOOKBACK days before the last stored close, but never before floor."""
    return max((dt.date.fromisoformat(last) - dt.timedelta(days=LOOKBACK)).isoformat(), floor)


def late_entry(evs, e):
    """The correction entry for a dividend or split found after its ex-date, or None if neither portfolio held the
    shares at the close before that date (nothing to pay or adjust). It carries the record's newest date, so no
    earlier entry changes. The engine pays a late dividend on that date, and counts a late split from its ex-date."""
    before = [x for x in ledger.effective(evs) if x["date"] < e["date"]]
    if e["id"] not in held(before, "random") | held(before, "wc"):
        return None
    after = max((x["seq"] for x in evs if x["date"] <= e["date"]), default=0)
    name = company(evs, e["id"]).get("ticker", e["id"])
    fix = dict(type="correction", adds=e["type"], date=max(x["date"] for x in evs), id=e["id"], ex_date=e["date"],
               source=e["source"], target_seq=after)
    if e["type"] == "dividend":
        return dict(fix, amount=e["amount"], reason=
                    f"{name} paid a dividend of ${e['amount']:g} a share with the ex-dividend date {e['date']}, and it reached "
                    f"the record late. It belongs after entry {after}. It is paid into Cash on this entry's date, for the shares "
                    "held at the close before the ex-dividend date. No earlier entry or value changes.")
    return dict(fix, ratio=e["ratio"], reason=
                f"{name} had a stock split on {e['date']} (each share became {e['ratio']:g}), and it reached the record late. It "
                f"belongs after entry {after}. The share count is corrected from that date, so the values worked out for the days "
                "since then are corrected too. No earlier entry changes.")


def same_split(evs, cid, d, ratio, days=7):
    """True if this split is on the record already: that day, or the same ratio within a week of it (sources can
    date one split a day or two apart, and counting it twice would double the shares)."""
    for e in evs + ledger.effective(evs):   # as written and as corrected: either way it is known
        x = ledger.ex_date(e, "split") if e.get("id") == cid else None
        if x and (x == d or (abs((dt.date.fromisoformat(x) - dt.date.fromisoformat(d)).days) <= days and abs(e["ratio"] / ratio - 1) < 0.01)):
            return True
    return False


def same_dividend(evs, cid, d, amount, days=3):
    """True if this dividend is on the record already: that day, or the same amount within 3 days of it (a backup source
    can date one a day apart from Tiingo, and paying it twice would be wrong; weekly payers are 7 days apart)."""
    for e in evs + ledger.effective(evs):
        x = ledger.ex_date(e, "dividend") if e.get("id") == cid else None
        if x and (x == d or (abs((dt.date.fromisoformat(x) - dt.date.fromisoformat(d)).days) <= days and abs(e["amount"] / amount - 1) < 0.01)):
            return True
    return False


BENCH_HEAD = "date,tr_level,close,div,split"


def bench_rows(path):
    """Stored benchmark rows; an older form of the file (adjusted levels, no close column) counts as empty and is rebuilt."""
    if not os.path.exists(path):
        return []
    rows = [r for r in csv.reader(open(path)) if r and r[0][:1].isdigit()]
    if not rows or len(rows[0]) < 3:
        return []
    return [dict(date=r[0], tr=float(r[1]), close=float(r[2]), div=float(r[3] or 0), split=float(r[4] or 1)) for r in rows]


def bench_levels(old, data):
    """Append new days to the total-return series: level_t = level_(t-1) x (close_t x split_t + dividend_t) / close_(t-1).
    The first day's level is its close. Days already stored never change, so the series is reproducible."""
    rows = list(old)
    # A benchmark dividend the feed reported only after its day was stored: added to the next new day, with the stored
    # days unchanged, the same treatment a holding's late dividend gets. The first day's dividend never counts (its
    # level is its own close). Comparing totals means one already added this way isn't added again.
    late = 0.0
    if rows and data:
        a, b = max(min(r["date"][:10] for r in data), rows[0]["date"]), rows[-1]["date"]
        span = lambda d: a <= d <= b and d > rows[0]["date"]
        late = sum(float(r.get("divCash") or 0) for r in data if span(r["date"][:10])) - sum(r["div"] for r in rows if span(r["date"]))
        late = round(late, 6) if late > 1e-6 else 0.0
    for r in sorted(data, key=lambda r: r["date"]):
        d = r["date"][:10]
        if rows and d <= rows[-1]["date"]:
            continue
        close, div, split = float(r["close"]), float(r.get("divCash") or 0) + late, float(r.get("splitFactor") or 1)
        late = 0.0
        tr = close if not rows else rows[-1]["tr"] * (close * split + div) / rows[-1]["close"]
        rows.append(dict(date=d, tr=tr, close=close, div=div, split=split))
    return rows


def write_bench(path, rows):
    save_text(path, BENCH_HEAD + "\n" + "".join(f"{r['date']},{r['tr']:.6f},{r['close']:.4f},{r['div']:g},{r['split']:g}\n" for r in rows))


def last_date(path, default):
    """The date of the last stored row, or default when nothing is stored."""
    rows = closes(path)
    return rows[-1][0] if rows else default


def first_seen(evs, cid, default):
    """The first day the company could be held: its first draw, or the day its shares arrived in a merger or spin-off."""
    ds = [e["date"] for e in ledger.effective(evs) if (e["type"] == "draw" and e.get("id") == cid) or (e["type"] == "corporate" and e.get("new_id") == cid)]
    return min(ds) if ds else default


READS = os.path.join("data", "price-reads.json")   # {company: the day its last LOOKBACK days were last read one by one}
ALERTS = os.path.join("data", "alerts.json")   # alerts already sent, {key: day}: each is sent once


def alert(sent, key, day, title, body):
    """Tell the owner once. An alert GitHub didn't take isn't marked as sent, so the next run tries again."""
    if key not in sent and issue_once(title, body):
        sent[key] = day


def jump_check(evs, ids, sent, factor=2.5):
    """A held company whose close moved more than 2.5x (up or down) from one day to the next with no split on record
    is usually a split the price feed didn't report (a reverse split most often), which would make the holding's value
    wrong by the split ratio. One issue each, so the owner can record the split or confirm the move is real."""
    splits = {(e["id"], ledger.ex_date(e, "split")) for e in evs if ledger.ex_date(e, "split")}
    opened = {}
    for e in ledger.effective(evs):
        if e["type"] == "buy" and e["id"] in ids:
            opened[e["id"]] = min(opened.get(e["id"], e["date"]), e["date"])
    recent = (dt.date.fromisoformat(today()) - dt.timedelta(days=14)).isoformat()   # new closes only, not old history
    for cid in sorted(ids):
        rows = [r for r in closes(os.path.join(PDIR, cid + ".csv")) if r[0] >= max(opened.get(cid, "9"), recent)]
        for (d0, x), (d1, y) in zip(rows, rows[1:]):
            if x > 0 and y > 0 and max(y / x, x / y) > factor and (cid, d1) not in splits:
                c = company(evs, cid)
                alert(sent, f"jump|{cid}|{d1}", d1, f"Price jump for {c.get('ticker', cid)} on {d1} with no split on record",
                      f"{c.get('name', cid)} closed at {x:g} on {d0} and {y:g} on {d1} ({y / x:.2f}x), and the record has no split "
                      "that day. If it was a split or reverse split, record it (the holding's value is off by that ratio until then); "
                      "if the move was real, close this issue.")


def stale_check(evs, ids, waiting, sent, days=7):
    """A holding with no close for a week while SPY has one: renamed, delisted or taken over? One issue each.
    waiting: {id: the day its buy became due}, companies drawn or decided on but not bought, for which a week without
    a single close means the buy is stuck."""
    spy = last_date(os.path.join(PDIR, "SPY.csv"), None)
    if not spy:
        return
    for cid in sorted(set(ids) | set(waiting)):
        last = last_date(os.path.join(PDIR, cid + ".csv"), None)
        since = max(last or "", waiting.get(cid, "")) or first_seen(evs, cid, spy)
        if (dt.date.fromisoformat(spy) - dt.date.fromisoformat(since)).days < days:
            continue
        c = company(evs, cid)
        stuck = f" Its buy has been waiting since {waiting[cid]}." if cid in waiting else ""
        alert(sent, f"stale|{cid}|{since}", spy, f"No prices for {c.get('ticker', cid)} since {since}",
              f"{c.get('name', cid)} has no close since {since}, while SPY has one on {spy}.{stuck} The ticker may have changed, "
              "or the shares were delisted or taken over. Check EDGAR, then record a ticker change or a corporate event on the owner desk.")


def benchmarks(start0):
    """SPY and RSP: total-return levels, built here from raw closes and dividends (append-only)."""
    for b in ("SPY", "RSP"):
        path = os.path.join(PDIR, b + ".csv")
        old = bench_rows(path)
        if old and old[0]["date"] > (dt.date.fromisoformat(start0) + dt.timedelta(days=7)).isoformat():   # the record now starts earlier (test entries dated in the past): rebuild
            old = []
        data = tiingo(b, look_back(old[-1]["date"], old[0]["date"]) if old else start0)
        write_bench(path, bench_levels(old, data))


NOTES = os.path.join("data", "price-notes.csv")   # every stored close that didn't come from Tiingo: where from, and what it was checked against
BACKUP_SECONDS = 900   # how long a run may spend on the backups; the rest waits for the next run


def note_source(cid, rows, supplier, checker):
    path = os.path.join(ROOT, NOTES)
    old = open(path, encoding="utf-8").read() if os.path.exists(path) else "date,id,close,source,checked_against\n"
    have = {tuple(line.split(",")[:2]) for line in old.splitlines()}
    save_text(path, old + "".join(f"{r['date']},{cid},{r['close']:g},{supplier},{checker or 'stored close only'}\n" for r in rows if (r["date"], cid) not in have))


def from_backups(start0, tried):
    """Fill what Tiingo left out, from the backup sources (pricesources.backup), and record what it calls for.
    Only for days before today in UTC: until then Tiingo may still be on its way (it publishes and corrects closes up to
    8 PM New York time). Returns the benchmarks no source had, as text; a holding without prices is stale_check's job."""
    day = dt.date.fromisoformat(today()) - dt.timedelta(days=1)
    while not trading_day(day.isoformat()):
        day -= dt.timedelta(days=1)
    target, left = day.isoformat(), []

    def ask(cid, ticker, last, close, start, end):
        rows, supplier, checker, trouble = pricesources.backup(ticker, last, close, start, end)
        if trouble:
            issue_once(f"Price sources disagree on {ticker} ({end})", f"Tiingo has no price for {ticker}, and the backups don't agree: {trouble}. "
                       "Nothing was recorded. It is tried again on every run, and Tiingo's own price is used as soon as it comes.")
        rows = [r for r in rows or [] if r["date"] > (last or "")]
        if rows:
            note_source(cid, rows, pricesources.label(supplier), checker and pricesources.label(checker))
            print(f"{ticker}: {len(rows)} day(s) from {pricesources.label(supplier)}, checked against {pricesources.label(checker) if checker else 'the stored close'}")
        return rows, supplier

    for b in ("SPY", "RSP"):                       # first, since SPY's days say which days the market was open
        path = os.path.join(PDIR, b + ".csv")
        old = bench_rows(path)
        if not old or old[-1]["date"] < target:
            rows, _ = ask(b, b, old[-1]["date"] if old else None, old[-1]["close"] if old else None, start0, target)
            if rows:
                write_bench(path, bench_levels(old, rows))
            elif not old:
                left.append(b)
    sessions = [d for d, _ in closes(os.path.join(PDIR, "SPY.csv")) if d <= target]
    if not sessions:
        return " and ".join(left)
    evs = events()
    draws, passes = waiting_buys(evs)
    gaps = []
    for cid in tried:
        last = last_date(os.path.join(PDIR, cid + ".csv"), None)
        since = first_seen(evs, cid, start0)
        if (last or "") < sessions[-1] and since <= sessions[-1]:
            gaps.append((last or since, cid, last, since))
    stop = time.monotonic() + BACKUP_SECONDS
    for _, cid, last, since in sorted(gaps, reverse=True):   # the shortest gaps first: a long one is usually a halted or delisted share
        if time.monotonic() > stop:
            print("time for the backups is up; the rest wait for the next run")
            break
        close = closes(os.path.join(PDIR, cid + ".csv"))[-1][1] if last else None
        rows, supplier = ask(cid, company(evs, cid).get("ticker") or "", last, close, since, sessions[-1])
        if rows:
            record(read_company(evs, cid, start0, draws, passes, rows, source=pricesources.label(supplier)))
    return " and ".join(left)


def waiting_buys(evs):
    """(draws the Random Portfolio still has to buy, Pass decisions the Warren–Charlie Portfolio still has to act on)."""
    bought, draws = {}, []
    for e in evs:                                  # every draw is one buy, so a company's buys use up its draws in order
        if e["type"] == "buy" and e["portfolio"] == "random":
            bought[e["id"]] = bought.get(e["id"], 0) + 1
    for e in evs:
        if e["type"] == "draw":
            bought[e["id"]] = bought.get(e["id"], 0) - 1
            if bought[e["id"]] < 0:
                draws.append(e)
    # The owner's Pass buys at the first close after it is recorded (buy_session), once Test 7 is re-run by the script
    # at that price (M2). A Test 7 fail at that close means no buy, noted.
    # Order on the record, not the date, says what a buy or note answered: a Pass recorded the same day a price
    # recheck turned down an earlier one is a new decision, and waits for its own close.
    done = lambda e: (e["type"] == "buy" and e["portfolio"] == "wc") or (e["type"] == "note" and e.get("topic") == "test7_recheck"
                                                                          and not e.get("review_seq"))
    wc_held, last_done, latest = held(evs, "wc"), {}, {}
    for i, e in enumerate(evs):
        if done(e):
            last_done[e["id"]] = e.get("seq", i)
        elif e["type"] == "owner_decision":
            latest[e["id"]] = (e, e.get("seq", i))   # only the owner's newest word on a company counts
    passes = [e for cid, (e, at) in latest.items() if e["decision"] == "pass" and cid not in wc_held and last_done.get(cid, -1) < at]
    return draws, passes


def wc_entry(evs, dcs, row, source="Tiingo", new=()):
    """The Warren–Charlie entry for a Pass decision at this close: the buy, or a note saying why there is none.
    new: entries this pass is adding (a split found in the same run counts too)."""
    import evidence
    cid, d7, close = dcs["id"], row["date"][:10], row["close"]
    av = [e for e in evs if e["type"] == "ai_verdict" and e["id"] == cid and e["date"] <= dcs["date"]]
    stored = av[-1].get("test7") if av else None
    note = dict(type="note", date=d7, id=cid, topic="test7_recheck")
    if not (stored and stored.get("conservative_value_per_share")):
        return dict(note, text="No Warren–Charlie buy: there are no stored Test 7 figures from the script's evidence pack to re-run at the decision-day close. Run the research workflow (or its pack-only step) first.")
    since = stored.get("as_of") or av[-1]["date"]
    split, seen = 1.0, set()
    for e in list(evs) + list(new):
        x = ledger.ex_date(e, "split") if e.get("id") == cid else None
        if x and since < x <= d7 and (x, e.get("ratio")) not in seen:
            seen.add((x, e.get("ratio")))
            split *= e.get("ratio") or 1.0
    t7 = evidence.retest7(stored, close, split)
    if t7["result"] == "pass":
        return dict(type="buy", date=d7, portfolio="wc", id=cid, price=close, kind="entry", test7="pass",
                    margin_of_safety=t7["margin_of_safety"], source=f"{source} close, the first close after the decision; Test 7 re-run at that price")
    return dict(note, text=f"No Warren–Charlie buy: at the decision-day close of {close} Test 7 no longer passes "
                           f"(value per share {t7['conservative_value_per_share']}, multiple {t7['price_multiple']} vs {t7['peer_multiple_p25']}).", test7=t7)


def waiting_reviews(evs):
    """Warren–Charlie reviews saved from the desk (decided_at, no price) that still wait for the first close after them:
    a sale, or a hold with a top-up allowed (topup_max above 0). Answered by an entry carrying the review's seq."""
    answered = {e.get("review_seq") for e in evs if e.get("review_seq") is not None}
    wc = held(evs, "wc")
    return [e for e in evs if e["type"] == "review" and e.get("decided_at") and e.get("price") is None and e["seq"] not in answered
            and e["id"] in wc and (e["result"] == "exit" or (e.get("topup_max") or 0) > 0)]


def review_fill(evs, rv, row, source="Tiingo", new=()):
    """What a desk review does at the first close after it was saved: the sale; or the top-up if Test 7, re-run at that
    close on the newest stored figures (splits since included), still passes; or a note saying why there is none."""
    import evidence
    cid, d7, close = rv["id"], row["date"][:10], row["close"]
    tag = dict(review_seq=rv["seq"], source=f"{source} close, the first close after the review")
    if rv["result"] == "exit":
        return dict(type="exit", date=d7, portfolio="wc", id=cid, rule=rv["rule"], price=close, **tag)
    note = dict(type="note", date=d7, id=cid, topic="test7_recheck", review_seq=rv["seq"])
    av = [e for e in evs if e["type"] == "ai_verdict" and e["id"] == cid and e["date"] <= rv["date"] and (e.get("test7") or {}).get("conservative_value_per_share")]
    if not av:
        return dict(note, text="No top-up after the review: there are no stored Test 7 figures to re-run at the first close after it.")
    stored = av[-1]["test7"]
    since = stored.get("as_of") or av[-1]["date"]
    split, seen = 1.0, set()
    for e in list(evs) + list(new):
        x = ledger.ex_date(e, "split") if e.get("id") == cid else None
        if x and since < x <= d7 and (x, e.get("ratio")) not in seen:
            seen.add((x, e.get("ratio")))
            split *= e.get("ratio") or 1.0
    t7 = evidence.retest7(stored, close, split)
    if t7["result"] == "pass":
        return dict(type="buy", date=d7, portfolio="wc", id=cid, price=close, kind="topup", topup_max=rv["topup_max"], test7="pass",
                    margin_of_safety=t7["margin_of_safety"], **tag)
    return dict(note, text=f"No top-up after the review: at the close of {close} the price test no longer passes "
                           f"(value per share {t7['conservative_value_per_share']}, multiple {t7['price_multiple']} vs {t7['peer_multiple_p25']}).", test7=t7)


def follows_on(last, day, sessions):
    """True if a row for `day` leaves no trading day missing after the last stored close (sessions: SPY's days)."""
    return day == last or (last in sessions and day in sessions and sessions.index(day) == sessions.index(last) + 1)


def read_company(evs, cid, start0, draws, passes, rows=None, source="Tiingo", reviews=None):
    """Store one company's new closes and return the entries they call for (dividends, splits, buys).
    rows: its new daily rows if they were fetched already; otherwise they are read here, with the LOOKBACK days before.
    source: where the rows came from, as it is written on the entries."""
    path = os.path.join(PDIR, cid + ".csv")
    since = first_seen(evs, cid, start0)
    last = last_date(path, since)
    wide = tiingo(company(evs, cid)["ticker"], look_back(last, min(since, last))) if rows is None else rows
    data = [r for r in wide if r["date"][:10] >= last and r.get("close")]   # the days before are read for late dividends and splits only
    merge_csv(path, {r["date"][:10]: r["close"] for r in data}, "date,close")
    new = []
    for r in wide:
        d, ratio = r["date"][:10], r.get("splitFactor") or 1
        if d < since:      # before the company was drawn: no holding could be paid or split, so nothing to record
            continue
        if r.get("divCash") and not same_dividend(evs, cid, d, r["divCash"]):
            new.append(dict(type="dividend", date=d, id=cid, amount=r["divCash"], source=f"{source} divCash (ex-date)"))
        if ratio != 1 and not same_split(evs, cid, d, ratio):
            new.append(dict(type="split", date=d, id=cid, ratio=ratio, source=f"{source} splitFactor"))
    # A buy whose first close was stored on an earlier run (a run stopped in between) is found in the stored file
    first_close = lambda start: next((dict(date=d, close=v) for d, v in closes(path) if d >= start), None)
    for e in draws:
        row = first_close(buy_session(e)) if e["id"] == cid else None
        if row:
            new.append(dict(type="buy", date=row["date"], portfolio="random", id=cid, price=row["close"],
                            kind="redraw" if e.get("redraw") else "entry", source=f"{source} close, the first close after the draw"))
    for e in passes:
        row = first_close(buy_session(e) if e.get("decided_at") else e["date"]) if e["id"] == cid else None
        if row:
            new.append(wc_entry(evs, e, row, source, new))
    for e in (waiting_reviews(evs) if reviews is None else reviews):
        row = first_close(buy_session(e)) if e["id"] == cid else None
        if row:
            new.append(review_fill(evs, e, row, source, new))
    return new


def record(new):
    """Put the night's entries on the record. One whose day has passed on the record (its price or its news came late)
    still joins it: a dividend or split as a dated correction, a buy counting from its own day.
    An entry the record refuses is reported and left out, so it can't hold back the others."""
    newest = max((e["date"] for e in events()), default="")
    late = [e for e in new if e["type"] in ("dividend", "split") and e["date"] < newest]
    on_time = sorted((e for e in new if not any(e is x for x in late)), key=lambda e: e["date"])
    try:
        add_all(on_time)                           # all or nothing, so if one is refused they are tried one by one
    except ValueError:
        for e in on_time:
            add_or_report(e)
    for e in sorted(late, key=lambda e: e["date"]):
        fix = late_entry(events(), e)
        if fix:
            add_or_report(fix)


def add_or_report(e):
    try:
        add(e)
    except ValueError as ex:
        issue_once(f"The record refused an entry: {e['type']} for {e.get('id')} on {e['date']}",
                   f"The nightly job worked out this entry, and the record's own checks refused it: {ex}\n\n```\n{json.dumps(e, indent=1)}\n```\n"
                   "Nothing was written. Fix the cause and the next run adds it.")


def main():
    os.makedirs(PDIR, exist_ok=True)
    evs, problems = events(), []
    start0 = min((e["date"] for e in evs if e["type"] == "draw"), default=today())
    try:
        benchmarks(start0)
    except (OSError, ValueError, KeyError) as ex:
        problems.append(f"SPY and RSP were not updated ({ex})")
    # Every company held in either portfolio, plus any still to be bought
    draws, passes = waiting_buys(evs)
    pending = {e["id"] for e in draws + passes}
    ids = held(evs, "random") | held(evs, "wc") | pending
    path = lambda cid: os.path.join(PDIR, cid + ".csv")
    ticker = {cid: company(evs, cid).get("ticker") or "" for cid in ids}
    # Tonight's close for every holding, in one request per BATCH. It is enough for a company with no day missing.
    latest = tiingo_latest(sorted({t for t in ticker.values() if t}))
    sessions = [d for d, _ in closes(os.path.join(PDIR, "SPY.csv"))]
    tonight = {cid: latest[t] for cid, t in ticker.items() if t in latest and os.path.exists(path(cid))
               and follows_on(last_date(path(cid), None), latest[t]["date"][:10], sessions)}
    # The rest of the hour's requests read companies one by one: first those with days missing (a new draw has no close
    # yet), buys waiting for a price before the others, then the ones read this way longest ago. That second reading goes
    # LOOKBACK days back, which is how a dividend or split the feed reported late is found, so each company needs one
    # at least every LOOKBACK days; five passes a night give more than that for every holding the plan allows.
    # Tiingo's free plan allows about 50 requests an hour; each run spends at most TRI_TIINGO_BUDGET.
    reads = load_json(os.path.join(ROOT, READS), {})
    budget = int(os.environ.get("TRI_TIINGO_BUDGET", "42")) - 2 - -(-len(ticker) // BATCH)   # SPY, RSP and tonight's closes
    order = sorted(ids, key=lambda c: (c in tonight, c not in pending, reads.get(c, ""), last_date(path(c), "0000"), c))
    one_by_one = set(order[:max(budget, 0)])
    missing = [c for c in ids if c not in one_by_one and c not in tonight]
    if missing:
        print(f"price budget reached: {len(missing)} holding(s) refresh on the next run")
    new = []
    for cid in sorted(one_by_one | set(tonight)):
        # The longer reading where there is one tonight; if it fails, tonight's close still counts
        tries = ([None] if cid in one_by_one else []) + ([[tonight[cid]]] if cid in tonight else [])
        for rows in tries:
            try:
                new += read_company(evs, cid, start0, draws, passes, rows)
                if rows is None:
                    reads[cid] = today()
                break
            except Exception as ex:   # noqa: BLE001 (one bad ticker never stops the others; a long gap opens an issue below)
                print(f"{ticker[cid]}: no prices this run ({type(ex).__name__}: {ex})")
    record(new)
    save_text(os.path.join(ROOT, READS), json.dumps({c: d for c, d in reads.items() if c in ids}, indent=1, sort_keys=True))
    down = not tonight and not any(d == today() for d in reads.values())   # not one answer from Tiingo: ask the backups for everyone
    left = from_backups(start0, ids if down else one_by_one | set(tonight))
    if left:
        problems.append(f"no source had prices for {left}")
    evs = events()   # with tonight's entries: a split just recorded explains its own price jump
    sent, holding = load_json(os.path.join(ROOT, ALERTS), {}), held(evs, "random") | held(evs, "wc")
    draws, passes = waiting_buys(evs)
    due = {}
    for e in draws + passes:
        due[e["id"]] = max(due.get(e["id"], ""), buy_session(e))
    jump_check(evs, holding, sent)
    stale_check(evs, holding, due, sent)
    save_text(os.path.join(ROOT, ALERTS), json.dumps(sent, indent=1, sort_keys=True))
    tbill()
    if problems:
        sys.exit("; ".join(problems))


def tbill():
    """3-month T-bill (FRED DTB3). A refused or failed fetch never stops the nightly record: the engine keeps using
    the last known rate, and an issue opens only if the rate goes 10 days without an update (FRED answered 403
    to GitHub's runners for days at a time, and one refused line must not stop the nightly run)."""
    path = os.path.join(ROOT, "data", "rates", "tbill.csv")
    try:
        txt = get("https://fred.stlouisfed.org/graph/fredgraph.csv?id=DTB3", raw=True).decode()
        rows = {r[0]: r[1] for r in csv.reader(io.StringIO(txt)) if r and r[0][:1].isdigit() and r[1] not in (".", "")}
        merge_csv(path, {d: v for d, v in rows.items() if d >= "2025-01-01"}, "date,yield_pct")
        return
    except Exception as ex:   # noqa: BLE001 (any network or format failure is handled the same way)
        print("T-bill rate not updated tonight:", ex)
    last = last_date(path, None)
    if last and (dt.date.today() - dt.date.fromisoformat(last)).days >= 10:   # one issue for each gap: the title names it
        issue_once(f"T-bill rate not updated since {last}",
                   f"The 3-month T-bill rate (FRED DTB3) last updated on {last}. Cash keeps earning that last rate until "
                   "FRED answers again. Nothing else in the nightly record is held up.")


if __name__ == "__main__":
    main()
