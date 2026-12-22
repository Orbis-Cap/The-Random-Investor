"""Weekdays after the close: daily closes, dividends, splits, T-bill rate,
and the Random Portfolio's buy at the next close after each draw.

Provider: Tiingo end-of-day (free key, PRICE_API_KEY). Raw closes go to
data/prices/<id>.csv. SPY and RSP become total-return levels built here, one day at a
time, from the raw close and the dividend paid that day (bench_levels): Tiingo's adjusted closes
are re-based at every ex-date, so stored adjusted levels would silently drop each dividend. Dividends and splits become ledger events.
T-bill: FRED DTB3 (3-month, secondary market), no key needed."""
import csv, datetime as dt, io, os
from common import ROOT, get, add, events, today, held, company, first_session_after, buy_session, ledger

KEY = os.environ.get("PRICE_API_KEY", "")
PDIR = os.path.join(ROOT, "data", "prices")


def tiingo(ticker, start):
    t = ticker.replace(".", "-")
    return get(f"https://api.tiingo.com/tiingo/daily/{t}/prices?startDate={start}&token={KEY}")


def merge_csv(path, rows, header):
    old = {}
    if os.path.exists(path):
        for r in csv.reader(open(path)):
            if r and r[0][:1].isdigit():
                old[r[0]] = r[1]
    old.update(rows)
    with open(path, "w") as fh:
        fh.write(header + "\n" + "".join(f"{d},{v}\n" for d, v in sorted(old.items())))


LOOKBACK = 14   # days before the last stored close that are read again, for dividends and splits the feed reported late


def look_back(last, floor):
    return max((dt.date.fromisoformat(last) - dt.timedelta(days=LOOKBACK)).isoformat(), floor)


def late_entry(evs, e):
    """The correction entry for a dividend or split found after its ex-date, or None if neither portfolio held the
    shares at the close before that date (nothing to pay or adjust). It carries the record's newest date, so no
    earlier entry changes. The engine pays a late dividend on that date, and counts a late split from its ex-date."""
    before = [x for x in evs if x["date"] < e["date"]]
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
    for e in evs:
        x = ledger.ex_date(e, "split") if e.get("id") == cid else None
        if x and (x == d or (abs((dt.date.fromisoformat(x) - dt.date.fromisoformat(d)).days) <= days and abs(e["ratio"] / ratio - 1) < 0.01)):
            return True
    return False


BENCH_HEAD = "date,tr_level,close,div,split"


def bench_rows(path):
    """Stored benchmark rows; a file from before 18 Dec (adjusted levels, no close column) counts as empty and is rebuilt."""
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
    with open(path, "w") as fh:
        fh.write(BENCH_HEAD + "\n" + "".join(f"{r['date']},{r['tr']:.6f},{r['close']:.4f},{r['div']:g},{r['split']:g}\n" for r in rows))


def last_date(path, default):
    if not os.path.exists(path):
        return default
    rows = [r for r in csv.reader(open(path)) if r and r[0][:1].isdigit()]
    return rows[-1][0] if rows else default


def first_seen(evs, cid, default):
    """The first day the company could be held: its first draw, or the day its shares arrived in a merger or spin-off."""
    ds = [e["date"] for e in evs if (e["type"] == "draw" and e.get("id") == cid) or (e["type"] == "corporate" and e.get("new_id") == cid)]
    return min(ds) if ds else default


def jump_check(evs, ids, factor=2.5):
    """A held company whose close moved more than 2.5x (up or down) from one day to the next with no split on record
    is usually a split the price feed didn't report (a reverse split most often), which would make the holding's value
    wrong by the split ratio. One issue each, so the owner can record the split or confirm the move is real."""
    import json
    path = os.path.join(ROOT, "data", "alerts.json")
    sent = json.load(open(path)) if os.path.exists(path) else {}
    splits = {(e["id"], ledger.ex_date(e, "split")) for e in evs if ledger.ex_date(e, "split")}
    opened = {}
    for e in evs:
        if e["type"] == "buy" and e["id"] in ids:
            opened[e["id"]] = min(opened.get(e["id"], e["date"]), e["date"])
    from edgar import issue
    for cid in sorted(ids):
        f = os.path.join(PDIR, cid + ".csv")
        if not os.path.exists(f):
            continue
        recent = (dt.date.fromisoformat(today()) - dt.timedelta(days=14)).isoformat()   # new closes only, not old history
        rows = [r for r in csv.reader(open(f)) if r and r[0][:1].isdigit() and r[0] >= max(opened.get(cid, "9"), recent)]
        for a, b in zip(rows, rows[1:]):
            x, y = float(a[1]), float(b[1])
            key = f"jump|{cid}|{b[0]}"
            if x > 0 and y > 0 and max(y / x, x / y) > factor and (cid, b[0]) not in splits and key not in sent:
                c = company(evs, cid)
                issue(f"Price jump for {c.get('ticker', cid)} on {b[0]} with no split on record",
                      f"{c.get('name', cid)} closed at {x:g} on {a[0]} and {y:g} on {b[0]} ({y / x:.2f}x), and the record has no split "
                      "that day. If it was a split or reverse split, record it (the holding's value is off by that ratio until then); "
                      "if the move was real, close this issue.")
                sent[key] = b[0]
    json.dump(sent, open(path, "w"), indent=1, sort_keys=True)


def stale_check(evs, ids, days=7):
    """A holding with no close for a week while SPY has one: renamed, delisted or taken over? One issue each."""
    import datetime as dt, json
    from edgar import issue
    spy = last_date(os.path.join(PDIR, "SPY.csv"), None)
    if not spy:
        return
    path = os.path.join(ROOT, "data", "alerts.json")
    sent = json.load(open(path)) if os.path.exists(path) else {}
    for cid in sorted(ids):
        last = last_date(os.path.join(PDIR, cid + ".csv"), None)
        if not last or (dt.date.fromisoformat(spy) - dt.date.fromisoformat(last)).days < days:
            continue
        key = f"stale|{cid}|{last}"
        if key in sent:
            continue
        c = company(evs, cid)
        issue(f"No prices for {c.get('ticker', cid)} since {last}",
              f"{c.get('name', cid)} has no close since {last}, while SPY has one on {spy}. The ticker may have changed, "
              "or the shares were delisted or taken over. Check EDGAR, then record a ticker change or a corporate event on the owner desk.")
        sent[key] = spy
    json.dump(sent, open(path, "w"), indent=1, sort_keys=True)


def main():
    os.makedirs(PDIR, exist_ok=True)
    evs = events()
    start0 = min((e["date"] for e in evs if e["type"] == "draw"), default=today())
    # Benchmarks: total-return levels, built here from raw closes and dividends (append-only)
    for b in ("SPY", "RSP"):
        path = os.path.join(PDIR, b + ".csv")
        old = bench_rows(path)
        if old and old[0]["date"] > (dt.date.fromisoformat(start0) + dt.timedelta(days=7)).isoformat():   # the record now starts earlier (test entries dated in the past): rebuild
            old = []
        data = tiingo(b, look_back(old[-1]["date"], old[0]["date"]) if old else start0)
        write_bench(path, bench_levels(old, data))
    # Every company drawn and still held in either portfolio, plus any drawn but not yet bought
    ids = held(evs, "random") | held(evs, "wc")
    bought = {e["id"] for e in evs if e["type"] == "buy" and e["portfolio"] == "random"}
    pending = [e for e in evs if e["type"] == "draw" and (e["id"] not in bought or e.get("redraw")) and
               not any(b["type"] == "buy" and b["portfolio"] == "random" and b["id"] == e["id"] and b["seq"] > e["seq"] for b in evs)]
    ids |= {e["id"] for e in pending}
    # Warren–Charlie entries: the owner's Pass decision buys at the first close after it is recorded (buy_session),
    # after Test 7 is re-run by the script at that price (M2). A Test 7 fail at that close means no buy, noted.
    wc_pending = []
    for dcs in [e for e in evs if e["type"] == "owner_decision" and e["decision"] == "pass"]:
        cid = dcs["id"]
        done = any(e.get("id") == cid and e["date"] >= dcs["date"] and (
            (e["type"] == "buy" and e["portfolio"] == "wc") or (e["type"] == "note" and e.get("topic") == "test7_recheck")) for e in evs)
        if not done and cid not in held(evs, "wc"):
            wc_pending.append(dcs)
    ids |= {e["id"] for e in wc_pending}
    seen_div = {(e["id"], ledger.ex_date(e, "dividend")) for e in evs if ledger.ex_date(e, "dividend")}
    new_events = []
    # Tiingo's free plan allows about 50 requests an hour. Each run spends at most TRI_TIINGO_BUDGET
    # requests: Random buys waiting for a close first, then the holdings with the oldest prices.
    # Every fetch fills all missing days since that holding's last close, so nothing is lost; with
    # many holdings a few just refresh on a later run (the daily workflow runs three times a night).
    budget = int(os.environ.get("TRI_TIINGO_BUDGET", "45")) - 2   # SPY and RSP already used two
    pend_ids = {e["id"] for e in pending}
    order = sorted(ids, key=lambda c: (c not in pend_ids, last_date(os.path.join(PDIR, c + ".csv"), "0000")))
    skipped = order[budget:]
    if skipped:
        print(f"price budget reached: {len(skipped)} holding(s) refresh on the next run")
    newest = max((e["date"] for e in evs), default="")
    late = []
    for cid in sorted(order[:budget]):
        c = company(evs, cid)
        path = os.path.join(PDIR, cid + ".csv")
        since = first_seen(evs, cid, start0)
        last = last_date(path, since)
        try:
            wide = tiingo(c["ticker"], look_back(last, min(since, last)))
        except Exception as ex:   # one bad ticker never stops the others; a long gap opens an issue below
            print(f"{c.get('ticker')}: no prices this run ({ex})"); continue
        data = [r for r in wide if r["date"][:10] >= last]   # the days before are read for late dividends and splits only
        merge_csv(path, {r["date"][:10]: r["close"] for r in data}, "date,close")
        for r in wide:
            d = r["date"][:10]
            if d < since:      # before the company was drawn: no holding could be paid or split, so nothing to record
                continue
            if r.get("divCash") and (cid, d) not in seen_div:
                new_events.append(dict(type="dividend", date=d, id=cid, amount=r["divCash"], source="Tiingo divCash (ex-date)"))
            if r.get("splitFactor", 1) not in (1, 1.0) and not same_split(evs, cid, d, r["splitFactor"]):
                new_events.append(dict(type="split", date=d, id=cid, ratio=r["splitFactor"], source="Tiingo splitFactor"))
        for e in pending:
            if e["id"] == cid:
                start = buy_session(e)
                nxt = next((r for r in data if r["date"][:10] >= start), None)
                if nxt:
                    new_events.append(dict(type="buy", date=nxt["date"][:10], portfolio="random", id=cid, price=nxt["close"],
                                           kind="redraw" if e.get("redraw") else "entry", source="Tiingo close, the first close after the draw"))
        for dcs in wc_pending:
            if dcs["id"] != cid:
                continue
            start = buy_session(dcs) if dcs.get("decided_at") else dcs["date"]
            row = next((r for r in data if r["date"][:10] >= start), None)
            if not row:
                continue
            import evidence
            av = [e for e in evs if e["type"] == "ai_verdict" and e["id"] == cid and e["date"] <= dcs["date"]]
            stored = av[-1].get("test7") if av else None
            d7 = row["date"][:10]
            if not (stored and stored.get("conservative_value_per_share")):
                new_events.append(dict(type="note", date=d7, id=cid, topic="test7_recheck",
                                       text="No Warren–Charlie buy: there are no stored Test 7 figures from the script's evidence pack to re-run at the decision-day close. Run the research workflow (or its pack-only step) first."))
                continue
            t7 = evidence.retest7(stored, row["close"])
            if t7["result"] == "pass":
                new_events.append(dict(type="buy", date=d7, portfolio="wc", id=cid, price=row["close"], kind="entry", test7="pass",
                                       margin_of_safety=t7["margin_of_safety"], source="Tiingo close, the first close after the decision; Test 7 re-run at that price"))
            else:
                new_events.append(dict(type="note", date=d7, id=cid, topic="test7_recheck",
                                       text=f"No Warren–Charlie buy: at the decision-day close of {row['close']} Test 7 no longer passes "
                                            f"(value per share {t7['conservative_value_per_share']}, multiple {t7['price_multiple']} vs {t7['peer_multiple_p25']}).", test7=t7))
    for e in sorted(new_events, key=lambda e: e["date"]):
        if e["date"] < newest and e["type"] in ("dividend", "split"):
            late.append(e); continue
        add(e)
    evs = events()
    for e in late:   # a dividend or split that missed its day: a new correction entry, dated now (owner, 22 Dec 2026)
        fix = late_entry(evs, e)
        if fix:
            add(fix)
    evs = events()   # with tonight's entries: a split just recorded explains its own price jump
    jump_check(evs, held(evs, "random") | held(evs, "wc"))
    stale_check(evs, held(evs, "random") | held(evs, "wc"))
    tbill()


def tbill():
    """3-month T-bill (FRED DTB3). A refused or failed fetch never stops the nightly record: the engine keeps using
    the last known rate, and an issue opens only if the rate goes 10 days without an update (FRED answered 403
    to GitHub's runners on 18-19 Dec and that one line stopped four nightly runs)."""
    path = os.path.join(ROOT, "data", "rates", "tbill.csv")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    try:
        txt = get("https://fred.stlouisfed.org/graph/fredgraph.csv?id=DTB3", raw=True).decode()
        rows = {r[0]: r[1] for r in csv.reader(io.StringIO(txt)) if r and r[0][:1].isdigit() and r[1] not in (".", "")}
        merge_csv(path, {d: v for d, v in rows.items() if d >= "2025-01-01"}, "date,yield_pct")
        return
    except Exception as ex:   # noqa: BLE001 (any network or format failure is handled the same way)
        print("T-bill rate not updated tonight:", ex)
    last = last_date(path, None)
    if last and (dt.date.today() - dt.date.fromisoformat(last)).days in (10, 20, 30, 60, 90):   # one reminder, not one a night
        from edgar import issue
        issue("T-bill rate not updated for 10 days",
              f"The 3-month T-bill rate (FRED DTB3) last updated on {last}. Cash keeps earning that last rate until "
              "FRED answers again. Nothing else in the nightly record is held up.")


if __name__ == "__main__":
    main()
