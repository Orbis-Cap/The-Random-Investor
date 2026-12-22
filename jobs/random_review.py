"""Weekdays after prices: the Random Portfolio's yearly review.
Each holding is reviewed on the anniversary of the day it was opened (the next trading day if
the market is shut or the job missed a day). A holding sold and bought again starts a new date;
shares received in a merger or spin-off keep the parent's date (common.holdings). digest = SHA-256(drand randomness | "TRI|random-review" | id | date);
last hex digit odd = Sell at that day's close, even = Hold. Nothing else tilts it.

A review whose close or random number arrives late joins the record on the day it is found and counts from its own
date (ledger.place), so an outage never changes an outcome and never stops the record."""
import datetime as dt, os, sys
from common import ROOT, add, closes, happened, today, holdings, drand_at, sha


def anniversary(first_buy, year):
    f = dt.date.fromisoformat(first_buy)
    return dt.date(year, f.month, min(f.day, 28 if f.month == 2 else f.day))


def last_anniversary(first_buy, d):
    """The most recent anniversary of the first buy on or before d (None in the first year)."""
    f, d = dt.date.fromisoformat(first_buy), dt.date.fromisoformat(d)
    a = anniversary(first_buy, d.year)
    if a > d:
        a = anniversary(first_buy, d.year - 1)
    return a if a.year > f.year else None


def due(first_buy, d, last_review=None):
    """Due from the anniversary until a review on or after it exists. A weekend, market holiday or
    missed job run moves the review to the next trading day; it is never skipped (even across New Year)."""
    a = last_anniversary(first_buy, d)
    return a is not None and (last_review is None or dt.date.fromisoformat(last_review) < a)


def decide(randomness, cid, d):
    digest = sha(f"{randomness}|TRI|random-review|{cid}|{d}")
    return digest, ("sell" if int(digest[-1], 16) % 2 else "hold")


def first_close_on_or_after(cid, day):
    """(date, close) of the first stored close on or after a day, or (None, None)."""
    return next(((d, v) for d, v in closes(os.path.join(ROOT, "data", "prices", cid + ".csv")) if d >= day), (None, None))


def due_now(evs, d):
    """[(id, anniversary)] for the Random holdings whose yearly review is due on day d. evs: the record as things
    happened (common.happened)."""
    first, line = holdings(evs, "random", lineage=True)
    out = []
    for cid in sorted(first):
        # reviews of this holding, or of the parent it came from in a merger or spin-off (up to that day), since it opened
        last = max((e["date"] for e in evs if e["type"] == "random_review" and e["date"] >= first[cid] and
                    any(e["id"] == i and (u is None or e["date"] <= u) for i, u in line[cid])), default=None)
        if due(first[cid], d, last):
            out.append((cid, last_anniversary(first[cid], d)))
    return out


def main():
    """The review date is the first trading day on or after the anniversary, whenever this job runs,
    so a late price or a missed run never changes the date, the beacon or the outcome."""
    d, failed = today(), 0
    evs = happened()
    for cid, ann in due_now(evs, d):
        rd, price = first_close_on_or_after(cid, ann.isoformat())
        if rd is None or rd > d:
            print("no close yet for", cid, "after its anniversary"); continue
        try:
            beacon = drand_at(dt.datetime.combine(dt.date.fromisoformat(rd), dt.time(20, 0), dt.timezone.utc))
        except (OSError, ValueError) as ex:   # the next run asks for the same round, so nothing changes but the wait
            print(f"{cid}: drand did not answer ({ex}); reviewed on the next run"); failed += 1; continue
        digest, result = decide(beacon["randomness"], cid, rd)
        add(dict(type="random_review", date=rd, id=cid, seed=f"{beacon['randomness']}|TRI|random-review|{cid}|{rd}",
                 digest=digest, result=result, price=price, source=f"drand round {beacon['round']}"))
    if failed:
        sys.exit(f"{failed} yearly review(s) are waiting for drand")


if __name__ == "__main__":
    main()
