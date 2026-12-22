"""Full recheck of a holding's stored prices: every close, dividend and split since its first buy, against Tiingo as it
is today AND a second source. The nightly job only looks back 14 days, and the weekly cross-check only compares two days.

When: after anything that changes how old prices read (a split, a merger, a spin-off, a ticker change, a special
dividend, a close that came from a backup source), and otherwise every EVERY days. At most MAX holdings a run, because
each one spends a request of Tiingo's hourly allowance.

What it does, only where BOTH sources agree with each other:
  a dividend or split missing from the record    adds it, as a dated correction (prices.late_entry)
  a buy recorded at a wrong price                opens an issue and adds a dated correction with the right price, which counts
                                                 from the day of the buy (once per buy; after that, only the issue)
  a stored close that is wrong or missing        puts it right in data/prices/<id>.csv, keeps the old value in
                                                 data/price-corrections.csv, and opens an issue that says so
Where the two sources disagree, it opens an issue and changes nothing. It never rewrites an entry. A stored close is a
reading of the market, not a judgement, so a reading both sources prove wrong is corrected: the holding's value on
the days between is then shown as it really was, and the old figure stays on file beside the new one.

  python3 jobs/recheck.py [--dry] [--max N] [ID ...]     --dry: print what it would do; IDs: check these now"""
import csv, datetime as dt, json, os, sys
import prices, pricesources
from common import closes, company, events, holdings, issue_once, ledger, load_json, save_text, today
from pricesources import close_enough, label

STATE = os.path.join("data", "price-rechecks.json")   # {id: {day: last full recheck, seq: newest entry it had seen}}
EVERY, MAX = 90, 3
SPECIAL = 0.05    # a dividend above 5% of the price is treated as an event
NEAR = 4          # days two sources may date the same dividend or split apart


def days_apart(a, b):
    return abs((dt.date.fromisoformat(a) - dt.date.fromisoformat(b)).days)


def opened_on(evs):
    out = {}
    for pf in ("random", "wc"):
        for cid, d in holdings(evs, pf).items():
            out[cid] = min(d, out.get(cid, d))
    return out


def last_event(evs, cid, price):
    """seq of the newest entry that calls for a recheck of this holding, or -1."""
    seq = -1
    for e in evs:
        about = e.get("id") == cid or (e["type"] == "corporate" and e.get("new_id") == cid)
        special = ledger.ex_date(e, "dividend") and price and e.get("amount", 0) > SPECIAL * price
        if about and (e["type"] in ("corporate", "ticker_change") or ledger.ex_date(e, "split") or special):
            seq = e["seq"]
    return seq


def from_a_backup(root):
    """{id: the newest day whose close came from a backup source}"""
    out, path = {}, os.path.join(root, prices.NOTES)
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            for r in csv.DictReader(fh):
                out[r["id"]] = max(r["date"], out.get(r["id"], ""))
    return out


def due(evs, opened, state, day):
    """The holdings to recheck, most urgent first: after an event, then the longest unchecked."""
    urgent, routine, filled = [], [], from_a_backup(prices.ROOT)
    for cid, start in opened.items():
        rows = closes(os.path.join(prices.PDIR, cid + ".csv"))
        if not rows or rows[-1][0] <= start:
            continue
        seen = state.get(cid, {})
        checked = seen.get("day") or start
        if last_event(evs, cid, rows[-1][1]) > seen.get("seq", -1) or filled.get(cid, "") >= checked:
            urgent.append((checked, cid))
        elif days_apart(checked, day) >= EVERY:
            routine.append((checked, cid))
    return [c for _, c in sorted(urgent)] + [c for _, c in sorted(routine)]


def found(rows, field, none, start, end):
    return [(r["date"], r[field]) for r in rows if r[field] != none and start < r["date"] <= end]


CORRECTIONS = os.path.join("data", "price-corrections.csv")   # every stored close put right: the old and the new value


def compare(evs, cid, start, a, b, b_name, b_events=True, closes_out=None):
    """What a full recheck of one holding finds. a: Tiingo's rows, b: the second source's.
    Returns (entries to add, findings in words). Pure: writes nothing. closes_out, if given, receives
    {day: (stored close or None, the close both sources agree on)} for each stored close to put right."""
    stored = {d: v for d, v in closes(os.path.join(prices.PDIR, cid + ".csv")) if d >= start}
    A, B = ({r["date"]: r["close"] for r in rows} for rows in (a, b))
    end, add_these, say = max(stored), [], []
    counted = ledger.effective(evs)   # with corrected figures in place and cancelled entries left out
    wrong = [d for d in sorted(stored) if d in A and d in B and not close_enough(stored[d], A[d]) and close_enough(A[d], B[d])]
    if wrong:
        d = wrong[-1]
        say.append(f"{len(wrong)} stored close(s) between {wrong[0]} and {d} differ from both sources (on {d}: stored {stored[d]:g}, Tiingo {A[d]:g}, {b_name} {B[d]:g})")
    holes = [d for d in sorted(set(A) & set(B)) if start <= d <= end and d not in stored]
    if holes:
        say.append(f"{len(holes)} trading day(s) have no stored close, the first {holes[0]}")
    if closes_out is not None:
        closes_out.update({d: (stored.get(d), A[d]) for d in wrong + holes if close_enough(A[d], B[d])})
    for kind, field, none, src in (("dividend", "divCash", 0, "divCash (ex-date)"), ("split", "splitFactor", 1, "splitFactor")):
        near = 0.02 if kind == "dividend" else 0.01
        same = lambda x, y: days_apart(x[0], y[0]) <= NEAR and abs(x[1] / y[1] - 1) <= near
        mine = [(ledger.ex_date(e, kind), e[ledger.LATE[kind]]) for e in counted if e.get("id") == cid and ledger.ex_date(e, kind)]
        # as first written, too: one whose figure was corrected, or that was cancelled, must not be added a second time
        known = mine + [(ledger.ex_date(e, kind), e[ledger.LATE[kind]]) for e in evs if e.get("id") == cid and ledger.ex_date(e, kind)]
        ta, tb = found(a, field, none, start, end), found(b, field, none, start, end)
        for x in ta:
            if any(same(x, m) for m in known):
                continue
            if not b_events:
                say.append(f"Tiingo has a {kind} of {x[1]:g} on {x[0]} that isn't on the record")
            elif any(same(x, y) for y in tb):
                fix = prices.late_entry(evs, dict(type=kind, date=x[0], id=cid, source=f"Tiingo {src}, and {b_name}, in a full recheck", **{ledger.LATE[kind]: x[1]}))
                if fix:
                    add_these.append(fix)
            else:
                say.append(f"Tiingo has a {kind} of {x[1]:g} on {x[0]} that is neither on the record nor at {b_name}")
        for y in tb:
            if not any(same(y, m) for m in known) and not any(same(y, x) for x in ta):
                say.append(f"{b_name} has a {kind} of {y[1]:g} on {y[0]} that is neither on the record nor at Tiingo")
        for m in mine:
            if start < m[0] <= end and b_events and not any(same(m, x) for x in ta) and not any(same(m, y) for y in tb):
                say.append(f"the record has a {kind} of {m[1]:g} on {m[0]} that neither source has")
    noted = {e["target_seq"] for e in evs if e["type"] == "correction" and e.get("replaces")}
    for e in counted:
        d = e["date"]
        if e["type"] == "buy" and e["id"] == cid and d in A and d in B and not close_enough(e["price"], A[d]) and close_enough(A[d], B[d]):
            say.append(f"entry {e['seq']} bought at {e['price']:g} on {d}, but both sources have a close of {A[d]:g}" + ("" if e["seq"] in noted else ". A dated correction now counts the right price from that day"))
            if e["seq"] not in noted:
                add_these.append(dict(type="correction", date=max(x["date"] for x in evs), target_seq=e["seq"], topic="price_check", id=cid, replaces=dict(price=A[d]), reason=
                                      f"Entry {e['seq']} records a buy at {e['price']:g} on {d}. A full recheck found a close of {A[d]:g} at both Tiingo and {b_name}. "
                                      "The entry stays as it was written. The right price counts from the day of the buy, so every value since then is worked out again."))
    return add_these, say


def put_right(cid, fixes, checker, day, root=None):
    """Write the closes both sources agree on into the stored file and keep each old value in CORRECTIONS.
    fixes: {day: (old close or None, new close)}."""
    root = root or prices.ROOT
    prices.merge_csv(os.path.join(prices.PDIR, cid + ".csv"), {d: new for d, (_, new) in fixes.items()}, "date,close")
    path = os.path.join(root, CORRECTIONS)
    old = open(path, encoding="utf-8").read() if os.path.exists(path) else "date,id,old_close,new_close,checked_against,corrected_on\n"
    save_text(path, old + "".join(f"{d},{cid},{'' if o is None else f'{o:g}'},{n:g},Tiingo and {checker},{day}\n" for d, (o, n) in sorted(fixes.items())))


def main(argv):
    dry, only = "--dry" in argv, [a for a in argv if a.startswith("CIK")]
    cap = int(argv[argv.index("--max") + 1]) if "--max" in argv else MAX
    evs, day = events(), today()
    state = load_json(os.path.join(prices.ROOT, STATE), {})
    opened = opened_on(evs)
    for cid in (only or due(evs, opened, state, day))[:len(only) or cap]:
        ticker, start = company(evs, cid).get("ticker") or cid, opened[cid]
        try:
            a = [dict(date=r["date"][:10], close=float(r["close"]), divCash=r.get("divCash") or 0, splitFactor=r.get("splitFactor") or 1)
                 for r in prices.tiingo(ticker, start) if r.get("close")]
        except Exception as ex:   # noqa: BLE001 (tried again on the next run: it stays due)
            print(f"{ticker}: not rechecked, Tiingo has no answer ({type(ex).__name__})")
            continue
        best = None
        for n in pricesources.ready() if a else []:
            b = pricesources.fetch(n, ticker, start, day) if pricesources.gives_events(n) else None
            # A free plan may only reach back part of the way, and a recheck needs the whole holding period
            if b and days_apart(b[0]["date"], start) <= 7:
                fixes = {}
                entries, say = compare(evs, cid, start, a, b, label(n), closes_out=fixes)
                if best is None or len(say) < len(best[2]):
                    best = n, entries, say, fixes
                if not say:
                    break                          # otherwise the next source is asked too: one source's mistake is no finding
        if not best:
            print(f"{ticker}: not rechecked, no second source covers it since {start}")
            continue
        name, entries, say, fixes = best
        print(f"{ticker}: {len(a)} days since {start} against Tiingo and {label(name)}: {len(entries)} correction(s), {len(say)} finding(s)")
        for line in say + [f"adds: {e.get('adds', 'note')} {e.get('ex_date', '')} {e.get('amount', e.get('ratio', ''))}" for e in entries]:
            print("  -", line)
        if dry:
            continue
        for e in entries:
            prices.add_or_report(e)
        if fixes:
            put_right(cid, fixes, label(name), day)
        if say:
            fixed = (f"\n\n{len(fixes)} stored close(s) on which Tiingo and {label(name)} agree were put right; the old values are kept in "
                     f"`{CORRECTIONS}`." if fixes else "")
            issue_once(f"Stored prices of {ticker} need a look", state="open", body=
                       f"A full recheck of {company(evs, cid).get('name', cid)} since {start}, against Tiingo and {label(name)}, found:\n\n" + "\n".join(f"- {s}" for s in say) +
                       fixed + "\n\nNo entry was rewritten. If a dividend or split is missing, check the company's filings and add it on the owner desk (Record company news). For anything else, the desk's Put something right card adds a dated correction.")
        evs = events()
        state[cid] = dict(day=day, seq=evs[-1]["seq"])
    if not dry:
        save_text(os.path.join(prices.ROOT, STATE), json.dumps({c: s for c, s in state.items() if c in opened}, indent=1, sort_keys=True))


if __name__ == "__main__":
    main(sys.argv[1:])
