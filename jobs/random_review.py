"""Weekdays after prices: the Random Portfolio's yearly review.
Each holding is reviewed on the anniversary of its first buy (next weekday if
it falls on a weekend). digest = SHA-256(drand randomness | "TRI|random-review" | id | date);
last hex digit odd = Sell at that day's close, even = Hold. Nothing else tilts it."""
import csv, datetime as dt, os
from common import ROOT, add, events, today, held, drand_at, sha


def due(first_buy, d):
    f, d = dt.date.fromisoformat(first_buy), dt.date.fromisoformat(d)
    years = d.year - f.year
    if years < 1:
        return False
    a = dt.date(d.year, f.month, min(f.day, 28 if f.month == 2 else f.day))
    while a.weekday() >= 5:
        a += dt.timedelta(days=1)
    return a == d


def decide(randomness, cid, d):
    digest = sha(f"{randomness}|TRI|random-review|{cid}|{d}")
    return digest, ("sell" if int(digest[-1], 16) % 2 else "hold")


def close_on(cid, d):
    path = os.path.join(ROOT, "data", "prices", cid + ".csv")
    for r in csv.reader(open(path)):
        if r and r[0] == d:
            return float(r[1])
    return None


def main():
    d = today()
    evs = events()
    first = {}
    for e in evs:
        if e["type"] == "buy" and e["portfolio"] == "random":
            first.setdefault(e["id"], e["date"])
    for cid in sorted(held(evs, "random")):
        if not due(first[cid], d) or any(e["type"] == "random_review" and e["id"] == cid and e["date"] == d for e in evs):
            continue
        beacon = drand_at(dt.datetime.combine(dt.date.fromisoformat(d), dt.time(20, 0), dt.timezone.utc))
        digest, result = decide(beacon["randomness"], cid, d)
        price = close_on(cid, d)
        if price is None:
            print("no close yet for", cid, d); continue
        add(dict(type="random_review", date=d, id=cid, seed=f"{beacon['randomness']}|TRI|random-review|{cid}|{d}",
                 digest=digest, result=result, price=price, source=f"drand round {beacon['round']}"))


if __name__ == "__main__":
    main()
