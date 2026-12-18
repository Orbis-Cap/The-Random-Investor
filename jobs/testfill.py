"""TEST RECORD ONLY. Adds backdated test companies to the resettable test record, so the charts, folding lists,
the record and the portfolio math can be seen working on months of real prices before Go live.

Owner's request (18 Dec 2026): "Add 5 more companies randomly from several months back random dates, ensure at
least 2-3 companies selected also pass the WC portfolio, I want to test it for data visualization and record keeping".

What it writes, every entry marked test_fixture=true:
  - a draw on a random weekday between FROM and TO, of a stock picked at random (Python's secrets module, not drand)
    from the saved 11 Dec list, filtered by today's rules. These draws are not drand draws, so the draw view and
    the checking page leave them out;
  - the Random Portfolio's buy at the next close after that date (Tiingo), as the daily job would have done;
  - an owner decision a few days later: Pass for PASSES of them, Fail for the rest. The reason says plainly that
    it is a test entry and not a judgement. A Pass is followed by the Warren–Charlie buy at that day's close;
  - every dividend and split Tiingo reports since the buy.

Owner's request (18 Dec 2026): "do one test where stock has been held for 1 year and review comes up ... Test one of
sale and test one continued to hold due to hold drawing". With TEST_HELD_A_YEAR=2 it also adds two companies drawn
13 to 15 months back, so their first yearly review (rule RW1) has already come up. Each review is worked out exactly as
jobs/random_review.py does it: the first close on or after the anniversary, the drand round at 20:00 UTC that day,
SHA-256(randomness | "TRI|random-review" | id | date), odd last digit = Sell at that close, even = Hold. To show one of
each, a test draw date is tried again until its review gives the outcome still missing; that choosing is for the test
only and is said so on every entry. Both get a test Fail decision, so they sit in the Random Portfolio only.
Refuses to run once the site is live. Go live sets the whole test record aside."""
import datetime as dt, json, os, secrets, sys
sys.path.insert(0, os.path.dirname(__file__))
from common import ROOT, get, add, events, staging, buy_session, drand_at
import ledger, universe, prices, random_review

FROM, TO = dt.date(2026, 5, 4), dt.date(2026, 10, 30)
TESTS = ["understand", "moat", "economics", "management", "balance", "predict", "valuation"]
NOTE = ("Test entry (owner's request, 18 Dec 2026): added to try the charts, the record and the portfolio math on months "
        "of real prices. It is not a judgement of the company, and the whole test record is set aside at Go live.")
rng = secrets.SystemRandom()


def weekday_between(a, b):
    while True:
        d = a + dt.timedelta(days=rng.randrange((b - a).days + 1))
        if d.weekday() < 5:
            return d


YEAR_FROM, YEAR_TO = dt.date(2025, 9, 1), dt.date(2025, 11, 20)
YEAR_NOTE = ("Test entry (owner's request, 18 Dec 2026): added to show the Random Portfolio's first yearly review (RW1). The review "
             "itself follows the real rule on a real drand round; only the test draw date was tried again until one review "
             "sold and one held. It is not a judgement of the company, and the whole test record is set aside at Go live.")


def held_a_year(pool, sec, wanted=("sell", "hold")):
    """Entries for companies drawn 13 to 15 months back whose first yearly review comes out as each wanted result."""
    import draw as drawjob
    new, tries = [], 0
    for want in wanted:
        while True:
            tries += 1
            if tries > 60:
                sys.exit("couldn't find a year-old test holding for every review result")
            sym, name = pool.pop(rng.randrange(len(pool)))
            cik = sec.get(sym.replace(".", "-"))
            if not cik:
                continue
            cid = f"CIK{cik}"
            try:
                data = prices.tiingo(sym, (YEAR_FROM - dt.timedelta(days=3)).isoformat())
            except Exception as ex:
                print(f"{sym}: no prices ({ex})"); continue
            if len(data) < 300 or data[-1]["date"][:10] < (dt.date.today() - dt.timedelta(days=6)).isoformat():
                continue
            got = None
            for _ in range(8):                                   # a few dates for this stock, each a fresh coin
                d = weekday_between(YEAR_FROM, YEAR_TO)
                start = buy_session(dict(date=d.isoformat()))
                buy = next((x for x in data if x["date"][:10] >= start), None)
                if not buy or buy["date"][:10] > (d + dt.timedelta(days=5)).isoformat():
                    continue
                ann = random_review.anniversary(buy["date"][:10], dt.date.fromisoformat(buy["date"][:10]).year + 1).isoformat()
                rv = next((x for x in data if x["date"][:10] >= ann), None)
                if not rv or rv["date"][:10] >= dt.date.today().isoformat():
                    continue
                rd = rv["date"][:10]
                beacon = drand_at(dt.datetime.combine(dt.date.fromisoformat(rd), dt.time(20, 0), dt.timezone.utc))
                digest, result = random_review.decide(beacon["randomness"], cid, rd)
                print(f"  {sym} drawn {d}: review {rd} says {result}")
                if result == want:
                    got = (d, buy, rd, rv, beacon, digest, result); break
            if got:
                break
        d, buy, rd, rv, beacon, digest, result = got
        prof = {}
        if os.environ.get("FINNHUB_API_KEY"):
            try:
                prof = get(f"https://finnhub.io/api/v1/stock/profile2?symbol={sym}&token={os.environ['FINNHUB_API_KEY']}")
            except Exception as ex:
                print("profile lookup failed:", ex)
        try:
            us = drawjob.us_exchange(sym)
        except Exception:
            us = None
        new.append(dict(type="draw", date=d.isoformat(), id=cid, cik=cik, ticker=sym, name=name, test_fixture=True,
                        sector=prof.get("finnhubIndustry"), exchange=us or prof.get("exchange"),
                        market_cap=(prof.get("marketCapitalization") or 0) * 1e6 or None,
                        seed=dict(method="test-fixture", note="Picked by Python's secrets module for the test record, not by a public random number")))
        new.append(dict(type="buy", date=buy["date"][:10], portfolio="random", id=cid, price=buy["close"], kind="entry", test_fixture=True,
                        source="Tiingo close, the first close after the draw"))
        dd = weekday_between(d + dt.timedelta(days=5), d + dt.timedelta(days=25))
        fails = rng.sample(TESTS, rng.randint(1, 4))
        new.append(dict(type="owner_decision", date=dd.isoformat(), id=cid, decision="fail", accepts_ai=False, test_fixture=True,
                        reason=YEAR_NOTE, tests={k: ("fail" if k in fails else "pass") for k in TESTS}, decided_at=dd.isoformat() + "T15:00:00Z"))
        new.append(dict(type="random_review", date=rd, id=cid, seed=f"{beacon['randomness']}|TRI|random-review|{cid}|{rd}",
                        digest=digest, result=result, price=rv["close"], source=f"drand round {beacon['round']}", test_fixture=True, note=YEAR_NOTE))
        end = rd if result == "sell" else "9999"
        for x in data:
            xd = x["date"][:10]
            if xd < buy["date"][:10] or xd > end:
                continue
            if x.get("divCash"):
                new.append(dict(type="dividend", date=xd, id=cid, amount=x["divCash"], source="Tiingo divCash (ex-date)", test_fixture=True))
            if x.get("splitFactor", 1) not in (1, 1.0):
                new.append(dict(type="split", date=xd, id=cid, ratio=x["splitFactor"], source="Tiingo splitFactor", test_fixture=True))
        prices.merge_csv(os.path.join(prices.PDIR, cid + ".csv"), {x["date"][:10]: x["close"] for x in data}, "date,close")
        print(f"{sym} ({name}) drawn {d}, bought {buy['date'][:10]} at {buy['close']}, yearly review {rd}: {result.upper()} at {rv['close']}")
    return new


def main(count=5, passes=3, year_old=0):
    if not staging():
        sys.exit("The site is live: test companies can't be added to the permanent record.")
    evs = events()
    drawn = {e["ticker"] for e in evs if e["type"] == "draw"}
    rows = [l.split("|", 1) for l in open(os.path.join(ROOT, "data", "universe", "2026-12-11.txt")).read().splitlines() if "|" in l]
    pool = [(s, n) for s, n in rows if universe.SYMBOL.fullmatch(s) and not universe.left_out(n) and s not in drawn]
    sec = {v["ticker"].upper(): str(v["cik_str"]).zfill(10) for v in get("https://www.sec.gov/files/company_tickers.json").values()}
    fh = os.environ.get("FINNHUB_API_KEY")
    import draw as drawjob
    dates = sorted(weekday_between(FROM, TO) for _ in range(count))
    picked, tries = [], 0
    for d in dates:
        while True:
            tries += 1
            if tries > 200:
                sys.exit("couldn't find enough stocks with prices since the test dates")
            sym, name = pool.pop(rng.randrange(len(pool)))
            cik = sec.get(sym.replace(".", "-"))
            if not cik:
                continue
            try:
                data = prices.tiingo(sym, (d - dt.timedelta(days=3)).isoformat())
            except Exception as ex:
                print(f"{sym}: no prices ({ex})"); continue
            after = [r for r in data if r["date"][:10] > d.isoformat()]
            if len(after) < 40 or after[0]["date"][:10] > (d + dt.timedelta(days=5)).isoformat() or after[-1]["date"][:10] < (dt.date.today() - dt.timedelta(days=6)).isoformat():
                continue          # listed later, gaps, or no recent closes: pick again
            picked.append((d, sym, name, cik, data)); break
    order = list(range(count)); rng.shuffle(order)
    passing = set(order[:passes])
    new = []
    for i, (d, sym, name, cik, data) in enumerate(picked):
        cid = f"CIK{cik}"
        prof = {}
        if fh:
            try:
                prof = get(f"https://finnhub.io/api/v1/stock/profile2?symbol={sym}&token={fh}")
            except Exception as ex:
                print("profile lookup failed:", ex)
        try:
            us = drawjob.us_exchange(sym)
        except Exception:
            us = None
        new.append(dict(type="draw", date=d.isoformat(), id=cid, cik=cik, ticker=sym, name=name, test_fixture=True,
                        sector=prof.get("finnhubIndustry"), exchange=us or prof.get("exchange"),
                        market_cap=(prof.get("marketCapitalization") or 0) * 1e6 or None,
                        seed=dict(method="test-fixture", note="Picked by Python's secrets module for the test record, not by a public random number")))
        start = buy_session(dict(date=d.isoformat()))   # the one buy rule; a date with no time counts as after that close
        buy = next(r for r in data if r["date"][:10] >= start)
        new.append(dict(type="buy", date=buy["date"][:10], portfolio="random", id=cid, price=buy["close"], kind="entry", test_fixture=True,
                        source="Tiingo close, the first close after the draw"))
        dd = weekday_between(d + dt.timedelta(days=5), d + dt.timedelta(days=25))
        ok = i in passing
        fails = [] if ok else rng.sample(TESTS, rng.randint(1, 4))
        new.append(dict(type="owner_decision", date=dd.isoformat(), id=cid, decision="pass" if ok else "fail", accepts_ai=False, test_fixture=True,
                        reason=NOTE, tests={k: ("fail" if k in fails else "pass") for k in TESTS}, decided_at=dd.isoformat() + "T15:00:00Z"))
        if ok:
            row = next((r for r in data if r["date"][:10] >= buy_session(dict(date=dd.isoformat(), decided_at=dd.isoformat() + "T15:00:00Z"))), None)
            new.append(dict(type="buy", date=row["date"][:10], portfolio="wc", id=cid, price=row["close"], kind="entry", test7="pass", test_fixture=True,
                            source="Tiingo close, the first close after the decision (test entry: no Test 7 figures to re-run)"))
        for r in data:
            rd = r["date"][:10]
            if rd < buy["date"][:10]:
                continue
            if r.get("divCash"):
                new.append(dict(type="dividend", date=rd, id=cid, amount=r["divCash"], source="Tiingo divCash (ex-date)", test_fixture=True))
            if r.get("splitFactor", 1) not in (1, 1.0):
                new.append(dict(type="split", date=rd, id=cid, ratio=r["splitFactor"], source="Tiingo splitFactor", test_fixture=True))
        prices.merge_csv(os.path.join(prices.PDIR, cid + ".csv"), {r["date"][:10]: r["close"] for r in data}, "date,close")
        print(f"{sym} ({name}) drawn {d}, bought {buy['date'][:10]} at {buy['close']}, {'PASS' if ok else 'fail'} on {dd}")
    # same day: draw, then buy, then decision (the engine reads each day's entries in record order)
    if year_old:
        new += held_a_year(pool, sec, ("sell", "hold")[:year_old])
    rank = lambda e: {"draw": 0, "buy": 3 if e.get("portfolio") == "wc" else 1, "owner_decision": 2, "random_review": 5}.get(e["type"], 4)
    for e in sorted(new, key=lambda e: (e["date"], rank(e))):
        add(e)


if __name__ == "__main__":
    main(int(os.environ.get("TEST_COUNT", "5")), int(os.environ.get("TEST_PASSES", "3")), int(os.environ.get("TEST_HELD_A_YEAR", "0")))
