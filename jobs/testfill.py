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
import datetime as dt, hashlib, json, os, secrets, sys, time, urllib.request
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


# ---------------------------------------------------------------------------------------------------------------------
# Owner's request (18 Dec 2026): "have simulated data for 10 years ... including buy/sell ... at least 500 companies,
# ensure everything is simulated using real data", "go back datewise and do draws and make it happen as though it
# actually happened", "use the existing mechanisms". Card answer: change only the test tool. With TEST_YEARS > 0 this
# tool fills the test record TEST_YEARS back with TEST_COUNT companies, the same entries as above, plus every yearly
# review that has come up since. Prices come from Yahoo's free daily chart (Tiingo's free plan allows 500 symbols a
# month, which the daily job needs), turned back into the raw closes, dividends and splits Tiingo gives.
DECADE_NOTE = ("Test entry (owner's request, 18 Dec 2026): part of a simulated 10-year test record on real prices, to try the site "
               "with a long record. The draw date and the owner's decision are made up; it is not a judgement of the company, "
               "and the whole test record is set aside at Go live.")
QUICKNET_START = dt.date(2023, 8, 24)   # drand's quicknet chain (the one the reviews use) began on 23 Aug 2023
_yahoo = {}


def yahoo(sym, start):
    """Tiingo-shaped rows (date, close, divCash, splitFactor) from Yahoo's chart API. Yahoo's closes and dividends are
    adjusted for later splits; multiplying by the splits after each day gives back the raw figures."""
    if sym in _yahoo:
        return _yahoo[sym]
    p1 = int(dt.datetime.combine(start, dt.time(), dt.timezone.utc).timestamp())
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{sym.replace('.', '-')}?period1={p1}&period2={int(time.time())}"
           "&interval=1d&events=div%2Csplit&includeAdjustedClose=false")
    for i in range(4):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) TRI-test-record"})
            with urllib.request.urlopen(req, timeout=30) as r:
                j = json.loads(r.read())["chart"]["result"][0]
            break
        except Exception as ex:
            if i == 3 or "404" in str(ex):
                raise
            time.sleep(3 * (i + 1))
    off = j["meta"].get("gmtoffset", -18000)
    day = lambda ts: dt.datetime.fromtimestamp(ts + off, dt.timezone.utc).date().isoformat()
    ev = j.get("events", {})
    splits = {day(int(k)): v["numerator"] / v["denominator"] for k, v in ev.get("splits", {}).items() if v.get("denominator")}
    divs = {day(int(k)): v["amount"] for k, v in ev.get("dividends", {}).items()}
    rows = []
    for ts, c in zip(j.get("timestamp", []), j["indicators"]["quote"][0].get("close", [])):
        if c is not None:
            rows.append(dict(date=day(ts), close=c))
    for r in rows:
        f = 1.0
        for sd, ratio in splits.items():
            if sd > r["date"]:
                f *= ratio
        r["close"] = float(f"{r['close'] * f:.6g}")          # 6 significant digits: sub-penny closes keep their precision
        r["divCash"] = round(divs[r["date"]] * f, 6) if r["date"] in divs else 0.0
        r["splitFactor"] = splits.get(r["date"], 1.0)
    _yahoo[sym] = rows
    return rows


def coin(cid, rd):
    """The Random yearly review for one holding on day rd, as jobs/random_review.py works it out."""
    if dt.date.fromisoformat(rd) >= QUICKNET_START:
        b = drand_at(dt.datetime.combine(dt.date.fromisoformat(rd), dt.time(20, 0), dt.timezone.utc))
        digest, result = random_review.decide(b["randomness"], cid, rd)
        return dict(seed=f"{b['randomness']}|TRI|random-review|{cid}|{rd}", digest=digest, result=result, source=f"drand round {b['round']}")
    rnd = secrets.token_hex(32)                               # before drand's quicknet chain existed: a test coin
    digest, result = random_review.decide(rnd, cid, rd)
    return dict(seed=f"{rnd}|TRI|random-review|{cid}|{rd}", digest=digest, result=result,
                source="test coin (Python's secrets): drand's quicknet chain only began in August 2023")


def decade(years, count, pass_pct):
    if not staging():
        sys.exit("The site is live: test companies can't be added to the permanent record.")
    # self-check of the raw-price rebuild on a known case: Apple closed at 499.23 on 28 Aug 2020 before its 4:1 split
    aapl = {r["date"]: r for r in yahoo("AAPL", dt.date(2020, 8, 1))}
    if abs(aapl["2020-08-28"]["close"] - 499.23) > 0.05 or aapl["2020-08-31"]["splitFactor"] != 4 or abs(aapl["2020-08-07"]["divCash"] - 0.82) > 0.001:
        sys.exit(f"Yahoo prices don't rebuild to raw closes as expected: {aapl.get('2020-08-28')} {aapl.get('2020-08-07')}")
    _yahoo.pop("AAPL")
    evs = events()
    drawn = {e["ticker"] for e in evs if e["type"] == "draw"}
    rows = [l.split("|", 1) for l in open(os.path.join(ROOT, "data", "universe", "2026-12-11.txt")).read().splitlines() if "|" in l]
    pool = [(s, n) for s, n in rows if universe.SYMBOL.fullmatch(s) and not universe.left_out(n) and s not in drawn]
    sec = {v["ticker"].upper(): str(v["cik_str"]).zfill(10) for v in get("https://www.sec.gov/files/company_tickers.json").values()}
    fh = os.environ.get("FINNHUB_API_KEY")
    end = dt.date.today() - dt.timedelta(days=3)
    dates = sorted(weekday_between(end - dt.timedelta(days=round(365.25 * years)), end) for _ in range(count))
    today_s = dt.date.today().isoformat()
    new, seen_path = [], os.path.join(ROOT, "data", "edgar-seen.json")
    seen = json.load(open(seen_path)) if os.path.exists(seen_path) else {}
    used = set()
    for n, d in enumerate(dates):
        tries = 0
        while True:
            tries += 1
            if tries > 60 or not pool:
                sys.exit(f"couldn't find a stock listed on {d}")
            sym, name = pool.pop(rng.randrange(len(pool)))
            cik = sec.get(sym.replace(".", "-"))
            if not cik or cik in used:
                continue
            try:
                data = yahoo(sym, d - dt.timedelta(days=5))
            except Exception as ex:
                print(f"{sym}: no prices ({ex})"); continue
            after = [r for r in data if r["date"] > d.isoformat()]
            if not after or after[0]["date"] > (d + dt.timedelta(days=5)).isoformat() or after[-1]["date"] < (dt.date.today() - dt.timedelta(days=6)).isoformat():
                _yahoo.pop(sym, None); continue                   # not listed yet then, gaps, or no recent closes: pick again
            if after[0]["close"] < 0.01:
                _yahoo.pop(sym, None); continue                   # a sub-penny price: too coarse for a fair test buy
            if any(max(b["close"] / a["close"], a["close"] / b["close"]) > 2.5 and b["splitFactor"] == 1
                   for a, b in zip(after, after[1:]) if a["close"] > 0 and b["close"] > 0):
                _yahoo.pop(sym, None); continue                   # a one-day move over 2.5x with no split: likely a split Yahoo missed
            break
        used.add(cik)
        cid = f"CIK{cik}"
        try:
            sub = get(f"https://data.sec.gov/submissions/CIK{cik}.json")
        except Exception:
            sub = {}
        prof = {}
        if fh:
            time.sleep(1.05)                                     # Finnhub's free plan: 60 calls a minute
            try:
                prof = get(f"https://finnhub.io/api/v1/stock/profile2?symbol={sym}&token={fh}")
            except Exception as ex:
                print("profile lookup failed:", ex)
        exch = (sub.get("exchanges") or [None])[0] or prof.get("exchange")
        new.append(dict(type="draw", date=d.isoformat(), id=cid, cik=cik, ticker=sym, name=name, test_fixture=True,
                        sector=prof.get("finnhubIndustry") or sub.get("sicDescription"), exchange=exch,
                        market_cap=(prof.get("marketCapitalization") or 0) * 1e6 or None,
                        seed=dict(method="test-fixture", note="Picked by Python's secrets module for the test record, not by a public random number")))
        buy = next(r for r in data if r["date"] >= buy_session(dict(date=d.isoformat())))
        new.append(dict(type="buy", date=buy["date"], portfolio="random", id=cid, price=buy["close"], kind="entry", test_fixture=True,
                        source="Yahoo close (raw), the first close after the draw"))
        # Random yearly reviews: every anniversary until the draw says Sell
        r_end = "9999"
        y = dt.date.fromisoformat(buy["date"]).year + 1
        while True:
            ann = random_review.anniversary(buy["date"], y).isoformat()
            rv = next((r for r in data if r["date"] >= ann), None)
            if not rv or rv["date"] >= today_s:
                break
            c = coin(cid, rv["date"])
            new.append(dict(type="random_review", date=rv["date"], id=cid, price=rv["close"], test_fixture=True, note=DECADE_NOTE, **c))
            if c["result"] == "sell":
                r_end = rv["date"]; break
            y += 1
        # the owner's decision (made up), and a Pass buys into Warren–Charlie at the first close after it
        dd = weekday_between(d + dt.timedelta(days=5), d + dt.timedelta(days=25))
        ok = rng.random() < pass_pct / 100
        fails = [] if ok else rng.sample(TESTS, rng.randint(1, 4))
        w_end = ""
        if dd.isoformat() < today_s:
            new.append(dict(type="owner_decision", date=dd.isoformat(), id=cid, decision="pass" if ok else "fail", accepts_ai=False, test_fixture=True,
                            reason=DECADE_NOTE, tests={k: ("fail" if k in fails else "pass") for k in TESTS}, decided_at=dd.isoformat() + "T15:00:00Z"))
            wb = next((r for r in data if r["date"] >= buy_session(dict(date=dd.isoformat(), decided_at=dd.isoformat() + "T15:00:00Z"))), None) if ok else None
            if wb:
                new.append(dict(type="buy", date=wb["date"], portfolio="wc", id=cid, price=wb["close"], kind="entry", test7="pass", test_fixture=True,
                                source="Yahoo close (raw), the first close after the decision (test entry: no Test 7 figures to re-run)"))
                w_end = "9999"
                # annual reviews when each new annual report is filed (R1), else on the anniversary
                filed = sorted(f for f, form in zip(sub.get("filings", {}).get("recent", {}).get("filingDate", []),
                                                    sub.get("filings", {}).get("recent", {}).get("form", [])) if form in ("10-K", "20-F", "40-F"))
                y = dt.date.fromisoformat(wb["date"]).year + 1
                while True:
                    ann = random_review.anniversary(wb["date"], y).isoformat()
                    near = [f for f in filed if f > wb["date"] and abs((dt.date.fromisoformat(f) - dt.date.fromisoformat(ann)).days) < 183]
                    rd0 = (dt.date.fromisoformat(near[0]) + dt.timedelta(days=rng.randint(3, 20))).isoformat() if near else ann
                    rv = next((r for r in data if r["date"] >= rd0), None)
                    if not rv or rv["date"] >= today_s:
                        break
                    ev = dict(type="review", date=rv["date"], portfolio="wc", id=cid, kind="annual", price=rv["close"], test_fixture=True, note=DECADE_NOTE)
                    if rng.random() < 0.12:
                        ev.update(result="exit", rule=rng.choice(["X1", "X2", "X3", "X4"]))
                        new.append(ev); w_end = rv["date"]; break
                    t7 = rng.random() < 0.35
                    ev.update(result="hold", test7="pass" if t7 else "fail")
                    if t7:
                        ev.update(margin_of_safety=round(rng.uniform(0.05, 0.45), 2), topup_max=500)
                    new.append(ev)
                    y += 1
        last = max(r_end, w_end)
        for r in data:
            if buy["date"] <= r["date"] <= last:
                if r.get("divCash"):
                    new.append(dict(type="dividend", date=r["date"], id=cid, amount=r["divCash"], source="Yahoo dividend (ex-date, raw)", test_fixture=True))
                if r.get("splitFactor", 1) not in (1, 1.0):
                    new.append(dict(type="split", date=r["date"], id=cid, ratio=r["splitFactor"], source="Yahoo split", test_fixture=True))
        prices.merge_csv(os.path.join(prices.PDIR, cid + ".csv"), {r["date"]: r["close"] for r in data}, "date,close")
        # the EDGAR watcher would have seen these filings as they came; mark them seen so it doesn't open issues for old ones
        seen.setdefault(cid, [])
        seen[cid] += [a for a in sub.get("filings", {}).get("recent", {}).get("accessionNumber", []) if a not in seen[cid]]
        _yahoo.pop(sym, None)
        print(f"[{n + 1}/{count}] {sym} drawn {d}, bought {buy['date']} at {buy['close']}, random until {r_end}, {'PASS' if ok else 'fail'} {w_end}")
    json.dump(seen, open(seen_path, "w"), indent=0)
    rank = lambda e: {"draw": 0, "buy": 3 if e.get("portfolio") == "wc" else 1, "owner_decision": 2, "random_review": 5, "review": 6}.get(e["type"], 4)
    for e in sorted(new, key=lambda e: (e["date"], rank(e))):
        add(e)


def held_windows(evs):
    """Company id -> [(first day, last day)] it was held in either portfolio, from the test record's buys and sales."""
    w = {}
    for e in evs:
        if e["type"] == "buy" and e.get("kind", "entry") == "entry":
            w.setdefault(e["id"], []).append([e["portfolio"], e["date"], "9999"])
    for e in evs:
        if (e["type"] == "random_review" and e["result"] == "sell") or (e["type"] == "review" and e["result"] == "exit"):
            pf = "random" if e["type"] == "random_review" else "wc"
            for x in w.get(e["id"], []):
                if x[0] == pf and x[2] == "9999" and x[1] <= e["date"]:
                    x[2] = e["date"]
    return {k: [(a, b) for _, a, b in v] for k, v in w.items()}


def repair():
    """Owner's long test record, audit of 18 Dec: Yahoo's free feed misses some small companies' reverse splits, so a
    held company's close jumps (DTST 0.20 -> 5.48) with no split on record. For every test company held across a day-move
    above 2.5x with no split, or with a split that doesn't match the move, Tiingo (the daily job's own source) is asked:
    a split Tiingo reports that the record lacks or has at a different ratio is added as a test entry with the missing
    ratio, and the company's closes are replaced with Tiingo's. A move Tiingo shows with no split was real and stays."""
    import csv, io
    if not staging():
        sys.exit("The site is live: the test record can't be changed.")
    evs = events()
    # The T-bill rate the engine pays on cash, back to the test record's first draw (the daily job keeps rows from 2025 on;
    # merge_csv keeps these older rows when it runs)
    first = min(e["date"] for e in evs if e["type"] == "draw")
    txt = get("https://fred.stlouisfed.org/graph/fredgraph.csv?id=DTB3", raw=True).decode()
    old = {r[0]: r[1] for r in csv.reader(io.StringIO(txt)) if r and r[0][:1].isdigit() and r[1] not in (".", "") and r[0] >= first[:4] + "-01-01"}
    prices.merge_csv(os.path.join(ROOT, "data", "rates", "tbill.csv"), old, "date,yield_pct")
    print(f"T-bill rates from {min(old)}: {len(old)} days")
    test = {e["id"] for e in evs if e["type"] == "draw" and e.get("test_fixture")}
    rec = {}
    for e in evs:
        if e["type"] == "split":
            rec[(e["id"], e["date"])] = rec.get((e["id"], e["date"]), 1.0) * e["ratio"]
    tick = {e["id"]: e["ticker"] for e in evs if e["type"] == "draw"}
    new, report = [], []
    for cid, ws in sorted(held_windows(evs).items()):
        path = os.path.join(prices.PDIR, cid + ".csv")
        if cid not in test or not os.path.exists(path):
            continue
        rows = [r for r in csv.reader(open(path)) if r and r[0][:1].isdigit()]
        odd = []
        for a, b in zip(rows, rows[1:]):
            if not any(x < b[0] <= y for x, y in ws):
                continue
            m, s = float(b[1]) / float(a[1]) if float(a[1]) > 0 else 1, rec.get((cid, b[0]))
            if (s and not 0.5 < m * s < 2) or (not s and max(m, 1 / m) > 2.5):
                odd.append(b[0])
        if not odd:
            continue
        start = min(x for x, _ in ws)
        try:
            data = prices.tiingo(tick[cid], (dt.date.fromisoformat(start) - dt.timedelta(days=5)).isoformat())
        except Exception as ex:
            report.append(f"{tick[cid]}: Tiingo has no prices ({ex}); left as it is"); continue
        tsplit = {r["date"][:10]: r["splitFactor"] for r in data if r.get("splitFactor", 1) not in (1, 1.0)}
        for d in sorted(tsplit):                            # a split on record that Tiingo doesn't list is left alone
            if not any(x < d <= y for x, y in ws):
                continue
            want, have = tsplit.get(d, 1.0), rec.get((cid, d), 1.0)
            if abs(want / have - 1) > 0.01:
                new.append(dict(type="split", date=d, id=cid, ratio=round(want / have, 10), test_fixture=True,
                                source=f"Tiingo splitFactor {want:g} (test record repair: Yahoo's feed gave {have:g} for this day)"))
                report.append(f"{tick[cid]} {d}: split {want:g} per Tiingo, record had {have:g}; added {want / have:g}")
        prices.merge_csv(path, {r["date"][:10]: r["close"] for r in data}, "date,close")
        for e in evs:                                       # prices already on record for this company, against Tiingo's close
            if e.get("id") == cid and e.get("price") and e["type"] in ("buy", "random_review", "review"):
                t = next((r["close"] for r in data if r["date"][:10] == e["date"]), None)
                if t and abs(e["price"] / t - 1) > 0.02:
                    report.append(f"{tick[cid]} {e['type']} {e['date']}: record says {e['price']}, Tiingo {t}")
        report.append(f"{tick[cid]}: checked {', '.join(odd)}")
    for e in sorted(new, key=lambda e: e["date"]):
        add(e)
    print("\n".join(report) or "nothing to repair")


if __name__ == "__main__":
    if os.environ.get("TEST_REPAIR") == "1":
        repair(); sys.exit(0)
    if int(os.environ.get("TEST_YEARS", "0")) > 0:
        decade(int(os.environ["TEST_YEARS"]), int(os.environ.get("TEST_COUNT", "520")), float(os.environ.get("TEST_PASS_PCT", "20")))
        sys.exit(0)
    main(int(os.environ.get("TEST_COUNT", "5")), int(os.environ.get("TEST_PASSES", "3")), int(os.environ.get("TEST_HELD_A_YEAR", "0")))
