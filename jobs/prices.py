"""Weekdays after the close: daily closes, dividends, splits, T-bill rate,
and the Random Portfolio's buy at the next close after each draw.

Provider: Tiingo end-of-day (free key, PRICE_API_KEY). Raw closes go to
data/prices/<id>.csv; SPY and RSP use adjusted closes (dividends included)
as total-return levels. Dividends and splits become ledger events.
T-bill: FRED DTB3 (3-month, secondary market), no key needed."""
import csv, io, os
from common import ROOT, get, add, events, today, held, company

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


def last_date(path, default):
    if not os.path.exists(path):
        return default
    rows = [r for r in csv.reader(open(path)) if r and r[0][:1].isdigit()]
    return rows[-1][0] if rows else default


def main():
    os.makedirs(PDIR, exist_ok=True)
    evs = events()
    start0 = min((e["date"] for e in evs if e["type"] == "draw"), default=today())
    # Benchmarks (total-return levels from adjusted closes)
    for b in ("SPY", "RSP"):
        path = os.path.join(PDIR, b + ".csv")
        data = tiingo(b, last_date(path, start0))
        merge_csv(path, {r["date"][:10]: round(r["adjClose"], 4) for r in data}, "date,tr_level")
    # Every company drawn and still held in either portfolio, plus any drawn but not yet bought
    ids = held(evs, "random") | held(evs, "wc")
    bought = {e["id"] for e in evs if e["type"] == "buy" and e["portfolio"] == "random"}
    pending = [e for e in evs if e["type"] == "draw" and (e["id"] not in bought or e.get("redraw")) and
               not any(b["type"] == "buy" and b["portfolio"] == "random" and b["id"] == e["id"] and b["date"] > e["date"] for b in evs)]
    ids |= {e["id"] for e in pending}
    seen_div = {(e["id"], e["date"]) for e in evs if e["type"] == "dividend"}
    seen_split = {(e["id"], e["date"]) for e in evs if e["type"] == "split"}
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
    for cid in sorted(order[:budget]):
        c = company(evs, cid)
        path = os.path.join(PDIR, cid + ".csv")
        data = tiingo(c["ticker"], last_date(path, start0))
        merge_csv(path, {r["date"][:10]: r["close"] for r in data}, "date,close")
        for r in data:
            d = r["date"][:10]
            if r.get("divCash") and (cid, d) not in seen_div:
                new_events.append(dict(type="dividend", date=d, id=cid, amount=r["divCash"], source="Tiingo divCash (ex-date)"))
            if r.get("splitFactor", 1) not in (1, 1.0) and (cid, d) not in seen_split:
                new_events.append(dict(type="split", date=d, id=cid, ratio=r["splitFactor"], source="Tiingo splitFactor"))
        for e in pending:
            if e["id"] == cid:
                nxt = next((r for r in data if r["date"][:10] > e["date"]), None)
                if nxt:
                    new_events.append(dict(type="buy", date=nxt["date"][:10], portfolio="random", id=cid, price=nxt["close"],
                                           kind="redraw" if e.get("redraw") else "entry", source="Tiingo close, next trading day after the draw"))
    for e in sorted(new_events, key=lambda e: e["date"]):
        add(e)
    # 3-month T-bill
    txt = get("https://fred.stlouisfed.org/graph/fredgraph.csv?id=DTB3", raw=True).decode()
    rows = {r[0]: r[1] for r in csv.reader(io.StringIO(txt)) if r and r[0][:1].isdigit() and r[1] not in (".", "")}
    os.makedirs(os.path.join(ROOT, "data", "rates"), exist_ok=True)
    merge_csv(os.path.join(ROOT, "data", "rates", "tbill.csv"), {d: v for d, v in rows.items() if d >= "2025-01-01"}, "date,yield_pct")


if __name__ == "__main__":
    main()
