"""Weekly cross-check of every holding's price move against a second, independent source (Yahoo Finance).

The record keeps raw closes and share counts, and adjusts the count when a split is recorded. If a split were ever
missed, or a close were wrong, the holding's value would be off. This job compares, for each holding still held,
the move from its first buy to the latest close two ways:
  record:  latest close x every split recorded since the buy / close on the buy day
  Yahoo:   Yahoo's split-adjusted close on the same two days
Dividends are left out of both (the record pays them to Cash), so the two should agree closely. A gap of more than
2% opens one issue for that holding. Nothing is written to the record and nothing is shown on the site: Yahoo is
used only to check, never as a price source.

  python3 jobs/crosscheck.py [--max N]
"""
import csv, datetime as dt, json, os, sys, time, urllib.request
from common import ROOT, events, holdings, company, ledger

TOL = 0.02


def yahoo(ticker, start, end):
    t = ticker.replace(".", "-")
    p1 = int(dt.datetime.fromisoformat(start).replace(tzinfo=dt.timezone.utc).timestamp()) - 86400 * 5
    p2 = int(dt.datetime.fromisoformat(end).replace(tzinfo=dt.timezone.utc).timestamp()) + 86400 * 2
    req = urllib.request.Request(f"https://query1.finance.yahoo.com/v8/finance/chart/{t}?period1={p1}&period2={p2}&interval=1d",
                                 headers={"User-Agent": "Mozilla/5.0"})
    r = json.load(urllib.request.urlopen(req, timeout=30))["chart"]["result"][0]
    closes = r["indicators"]["quote"][0]["close"]
    return {dt.datetime.fromtimestamp(ts, dt.timezone.utc).date().isoformat(): c for ts, c in zip(r["timestamp"], closes) if c}


def record_closes(cid):
    path = os.path.join(ROOT, "data", "prices", cid + ".csv")
    if not os.path.exists(path):
        return {}
    return {r[0]: float(r[1]) for r in csv.reader(open(path)) if r and r[0][:1].isdigit()}


def compare(evs, cid, opened, fetch=yahoo):
    """(record move, Yahoo move, first day, last day) for one holding, or None when it can't be compared."""
    rec = record_closes(cid)
    today = dt.date.today().isoformat()                   # only finished days: a close stored during market hours isn't final
    days = sorted(d for d in rec if opened <= d < today)
    if len(days) < 2:
        return None
    a, b = days[0], days[-1]
    splits = 1.0
    for e in evs:
        if e.get("id") == cid and a < (ledger.ex_date(e, "split") or "") <= b:
            splits *= float(e["ratio"])
    y = fetch(company(evs, cid).get("ticker") or "", a, b)
    if a not in y or b not in y:
        return None
    return rec[b] * splits / rec[a], y[b] / y[a], a, b


def main():
    cap = int(sys.argv[sys.argv.index("--max") + 1]) if "--max" in sys.argv else 400
    evs = events()
    held = {}
    for pf in ("random", "wc"):
        for cid, opened in holdings(evs, pf).items():
            held[cid] = min(opened, held.get(cid, opened))
    from edgar import issue
    open_titles = set()                                     # this job commits nothing, so it asks GitHub what's already open
    repo, tok = os.environ.get("GITHUB_REPOSITORY"), os.environ.get("GITHUB_TOKEN")
    if repo and tok:
        for page in range(1, 6):
            rq = urllib.request.Request(f"https://api.github.com/repos/{repo}/issues?state=open&per_page=100&page={page}",
                                        headers={"Authorization": f"Bearer {tok}", "Accept": "application/vnd.github+json"})
            got = json.load(urllib.request.urlopen(rq, timeout=30))
            open_titles |= {i["title"] for i in got}
            if len(got) < 100:
                break
    bad = checked = 0
    for cid, opened in sorted(held.items())[:cap]:
        try:
            got = compare(evs, cid, opened)
        except Exception as ex:
            print(f"{cid}: not checked ({ex})"); continue
        time.sleep(0.5)
        if not got:
            print(f"{cid}: not checked (no matching days)"); continue
        checked += 1
        r, y, a, b = got
        if abs(r / y - 1) > TOL:
            bad += 1
            c = company(evs, cid)
            title = f"Price check: {c.get('ticker', cid)} differs from a second source"
            print(f"MISMATCH {c.get('ticker')} {a}..{b}: record {r:.4f}x, Yahoo {y:.4f}x")
            if title not in open_titles:
                issue(title,
                      f"From {a} to {b}, {c.get('name', cid)} moved {r:.4f}x on the record (close x recorded splits) but "
                      f"{y:.4f}x on Yahoo's split-adjusted closes. A split may be missing from the record, or a close may be wrong. "
                      "Check the company's filings for a split or reverse split, then record it, or close this issue if the record is right.")
    print(f"checked {checked} holdings, {bad} differ by more than {TOL:.0%}")


if __name__ == "__main__":
    main()
