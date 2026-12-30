"""Draw one company from the live list of U.S.-listed stocks, fetched when the draw is asked for.

When: whenever the owner asks (the desk's "Draw now" or the Weekly workflow, step draw), at most one
a day, and at least one a week: a daily job draws by itself once the past 7 days had none.

Nobody can peek. A draw is asked for first, and the request goes into the record (and is pushed)
naming a drand round about five minutes in the FUTURE. Before that round is used, GitHub's own
server-side push log must show the request reached the record BEFORE the round was published. If
it didn't (a slow or failed push, a cancelled run), the request is voided in public (a draw_void
entry) and a fresh one is needed, so a re-roll can never happen quietly. If a run dies after the
request landed in time, the next run completes the same request with the same round.

The list: fetched live when the draw is asked for (universe.freeze(live=True)), saved, hashed and put on
the record in the same push as the request, so it is fixed before the random number exists. If no list
can be fetched, no request is made (the run fails in public); an old list is never used instead.

The random number: drand (the League of Entropy: independent operators, a threshold signature, so no
single one can know or bend it in advance). Its BLS signature is checked against the network's public
key before use (tools/drand_verify.mjs), and the signature is kept in the record.

seed = SHA-256(drand randomness | "TRI|draw" | date | universe sha256)
index = seed (as an integer) mod N, over the list sorted by symbol. Anyone can re-run it from the ledger.

  python3 jobs/draw.py request [owner|weekly]   record the request (or report the open one)
  python3 jobs/draw.py                          complete the open request
"""
import datetime as dt, hashlib, json, os, subprocess, sys, time, urllib.request
from common import ROOT, DRAND, DRAND_KEY, get, add, drand, events, happened, today, sha, staging, held

LEAD = 300         # seconds between asking and the drand round used: the round can't be known when asked,
                   # and the request has time to reach the record before it is published


def round_at(when_utc):
    """(the first drand round after a time, the network's details)."""
    info = drand("info", get)
    return max(1, int((when_utc.timestamp() - info["genesis_time"]) // info["period"]) + 1), info


US_CODES = {"N": "NEW YORK STOCK EXCHANGE", "A": "NYSE AMERICAN", "P": "NYSE ARCA", "Z": "CBOE BZX", "V": "IEX"}
NASDAQ_TIERS = {"Q": "NASDAQ NMS - GLOBAL SELECT MARKET", "G": "NASDAQ NMS - GLOBAL MARKET", "S": "NASDAQ CAPITAL MARKET"}


def us_exchange(ticker):
    """The U.S. exchange the stock is listed on, from the same Nasdaq Trader files as the universe.
    Finnhub gives the HOME exchange, which for a cross-listed company can be Toronto or London."""
    base = "https://www.nasdaqtrader.com/dynamic/SymDir/"
    try:
        for f, sym_col in (("nasdaqlisted.txt", "Symbol"), ("otherlisted.txt", "ACT Symbol")):
            lines = get(base + f, raw=True).decode().splitlines()
            head = lines[0].split("|")
            for l in lines[1:]:
                r = dict(zip(head, l.split("|")))
                if r.get(sym_col) == ticker:
                    return NASDAQ_TIERS.get(r.get("Market Category"), "NASDAQ") if f.startswith("nasdaq") else US_CODES.get(r.get("Exchange"), r.get("Exchange"))
    except Exception as e:
        print("U.S. exchange lookup failed:", e)
    return None


def sec_exchange(ticker):
    """A second source for the U.S. exchange: the SEC's ticker list, which names it ('NYSE', 'Nasdaq', 'CBOE')."""
    try:
        t = get("https://www.sec.gov/files/company_tickers_exchange.json")
        i, x = t["fields"].index("ticker"), t["fields"].index("exchange")
        return next((r[x] for r in t["data"] if (r[i] or "").upper() == ticker.replace(".", "-") and r[x] and r[x] != "OTC"), None)
    except Exception as e:
        print("SEC exchange lookup failed:", e)
    return None


def usd_market_cap(prof, date):
    """Finnhub's market value in U.S. dollars. Finnhub gives it in millions of the profile's currency, which for some
    foreign companies is their home currency; the trading-cost tier needs dollars (an unknown rate leaves it unknown)."""
    cap = (prof.get("marketCapitalization") or 0) * 1e6 or None
    cur = (prof.get("currency") or "USD").upper()
    if cap and cur != "USD":
        import evidence
        rate = evidence.fx_rate(cur, None, date)
        cap = cap * rate if rate else None
    return cap


def _us_name(x):
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    from tri import us_exchange_name
    return us_exchange_name(x)


def open_request(evs):
    """The latest draw_request with no draw or draw_void after it, or None."""
    req = None
    for e in evs:
        if e["type"] == "draw_request":
            req = e
        elif e["type"] in ("draw", "draw_void") and req and e["seq"] > req["seq"]:
            req = None
    return req


def _iso(t):
    return dt.datetime.fromtimestamp(t, dt.timezone.utc).isoformat().replace("+00:00", "Z")


def pushed_at(req, repo=None, token=None):
    """When GitHub's servers received the push that put this request on main (an ISO time), from
    the repository's activity log, which the pusher cannot backdate. None if it can't be shown."""
    repo, token = repo or os.environ.get("GITHUB_REPOSITORY"), token or os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if not repo or not token:
        return None
    git = lambda *a: subprocess.run(["git", "-C", ROOT, *a], capture_output=True, text=True)
    adds = [c for c in git("log", "--format=%H", "-S", req["hash"], "origin/main", "--", "events").stdout.split() if c]
    if not adds:
        return None
    commit = adds[-1]                                        # the oldest commit that holds the request
    acts = []
    for page in range(1, 6):                                 # newest first; stop once past the request time
        rq = urllib.request.Request(f"https://api.github.com/repos/{repo}/activity?ref=refs/heads/main&per_page=100&page={page}",
                                    headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"})
        got = json.load(urllib.request.urlopen(rq, timeout=30))
        acts += got
        if len(got) < 100 or (got and got[-1]["timestamp"] < req["requested_at"]):
            break
    for a in sorted(acts, key=lambda a: a["timestamp"]):
        after, before = a.get("after"), a.get("before")
        if after and git("merge-base", "--is-ancestor", commit, after).returncode == 0 and \
                not (before and before.strip("0") and git("merge-base", "--is-ancestor", commit, before).returncode == 0):
            return a["timestamp"]
    return None


def check_in_time(req, info, pushed):
    """(ok, round_time, reason). The request must have reached the record before its round existed."""
    round_t = info["genesis_time"] + (req["round"] - 1) * info["period"]
    if pushed is None:
        return False, round_t, "GitHub's push log doesn't show when the request reached the record"
    p = dt.datetime.fromisoformat(pushed.replace("Z", "+00:00")).timestamp()
    if p >= round_t:
        return False, round_t, f"the request reached the record at {pushed}, after its round was published ({_iso(round_t)})"
    return True, round_t, ""


def request(kind="owner"):
    """Put a request for a draw on the record, with its list and its future drand round. Returns the request (or the
    one already open), or None when no draw is due."""
    evs = happened()
    d = today()
    r = open_request(evs)
    if r:
        print(f"a request is already open (round {r['round']}, asked {r['requested_at']}); completing it"); return r
    if any(e["type"] == "draw" and e["date"] == d for e in evs) and os.environ.get("TRI_FORCE") != "1":
        print("already drawn today; nothing to do"); return None
    if kind == "weekly":
        if staging():   # a test record gets a new company only when the owner asks for one; the weekly minimum is a rule of the live record
            print("test record: no automatic draw; Draw now on the desk still works"); return None
        week_ago = (dt.date.fromisoformat(d) - dt.timedelta(days=7)).isoformat()
        if any(e["type"] == "draw" and e["date"] > week_ago for e in evs):
            print("a draw already happened in the past 7 days; the weekly minimum is met"); return None
    import universe
    u = universe.freeze(live=True)                           # raises if no live list: no request, no fallback to an old list
    now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    rnd, _ = round_at(now + dt.timedelta(seconds=LEAD))
    return add(dict(type="draw_request", date=d, requested_at=now.isoformat().replace("+00:00", "Z"), round=rnd, kind=kind,
                    universe_seq=u["seq"], universe_sha256=u["file_sha256"], universe_count=u["count"], universe_source=u["source"],
                    note=f"drand round {rnd} is about {LEAD // 60} minutes after this request, so its value was unknown when asked; "
                         f"the list of {u['count']} stocks was fetched and fixed before it"))


def verify_beacon(pk, beacon):
    """'' if the drand signature checks out against the network key, else why not."""
    try:
        r = subprocess.run(["node", os.path.join(ROOT, "tools", "drand_verify.mjs"), pk, str(beacon["round"]), beacon["signature"], beacon["randomness"]],
                           capture_output=True, text=True, timeout=120)
    except Exception as e:
        return f"the checker couldn't run ({e})"
    return "" if r.returncode == 0 and r.stdout.strip() == "ok" else (r.stdout + r.stderr).strip()[:300] or "the checker failed"


def pick(randomness, date, usha, symbols):
    digest = sha(f"{randomness}|TRI|draw|{date}|{usha}")
    return digest, symbols[int(digest, 16) % len(symbols)]


def main():
    """Complete the open request: check it arrived in time, wait for its round, and record the pick."""
    evs = events()
    req = open_request(evs)
    if not req:
        print("no open draw request; nothing to do"); return
    if req.get("universe_seq"):                              # the live list fixed with the request
        u = next(e for e in evs if e["seq"] == req["universe_seq"] and e["type"] == "universe")
    else:                                                    # requests made before live lists: the latest list frozen before the request
        u = [e for e in evs if e["type"] == "universe" and e["seq"] < req["seq"]][-1]
    text = open(os.path.join(ROOT, u["file"])).read()
    if hashlib.sha256(text.encode()).hexdigest() != u["file_sha256"]:
        sys.exit(f"the saved list {u['file']} doesn't match its hash in the record; not drawing")
    symbols = [l.split("|", 1) for l in text.splitlines()]
    d = req["date"]
    _, info = round_at(dt.datetime.now(dt.timezone.utc))
    pushed = pushed_at(req)
    if pushed is None and staging() and not os.environ.get("GITHUB_REPOSITORY"):
        pushed = req["requested_at"]                         # a local dry run on the test record only
    ok, round_t, why = check_in_time(req, info, pushed)
    if not ok:
        add(dict(type="draw_void", date=today(), request_seq=req["seq"], reason=why))
        print("request voided:", why, "- ask again"); return
    if round_t > time.time():                                # wait for the round to be published
        time.sleep(round_t - time.time() + 3)
    r = drand(f"public/{req['round']}", get)
    if r["round"] != req["round"]:
        sys.exit(f"drand answered for round {r['round']}, not {req['round']}; not drawing. The request stays open; the next run tries again.")
    beacon = dict(chain=DRAND, round=r["round"], randomness=r["randomness"], signature=r.get("signature"))
    if info.get("hash") not in (None, DRAND) or info["public_key"] != DRAND_KEY:
        sys.exit("drand answered for a different network; not drawing")
    why = verify_beacon(info["public_key"], beacon)
    if why and (os.environ.get("GITHUB_ACTIONS") or not why.startswith("the checker couldn't run")):
        sys.exit(f"drand round {beacon['round']} failed its signature check: {why}. The request stays open; the next run tries again.")
    beacon.update(public_key=info["public_key"], signature_checked=not why)
    digest, (ticker, name) = pick(beacon["randomness"], d, u["file_sha256"], symbols)
    # SEC CIK is the permanent id; tickers change, CIKs don't.
    tickers = get("https://www.sec.gov/files/company_tickers.json")
    cik = next((str(v["cik_str"]).zfill(10) for v in tickers.values() if v["ticker"].upper() == ticker.replace(".", "-")), None)
    # A company with two or more kinds of listed share (Berkshire's BRK.A and BRK.B, Alphabet's GOOGL and GOOG) gets one
    # id per kind, so each keeps its own price, lots and value per share.
    listed = {s[0] for s in symbols}
    kinds = [v["ticker"] for v in tickers.values() if cik and str(v["cik_str"]).zfill(10) == cik and v["ticker"].replace("-", ".") in listed]
    cid = (f"CIK{cik}-{ticker}" if len(set(kinds)) > 1 else f"CIK{cik}") if cik else f"TICKER-{ticker}"
    prof = {}
    if os.environ.get("FINNHUB_API_KEY"):
        try:
            prof = get(f"https://finnhub.io/api/v1/stock/profile2?symbol={ticker}&token={os.environ['FINNHUB_API_KEY']}")
        except Exception as e:
            print("profile lookup failed:", e)
    us = us_exchange(ticker) or sec_exchange(ticker)
    home = prof.get("exchange")
    if not us and home and _us_name(home):   # Finnhub's home exchange is a U.S. one: that is the U.S. listing
        us, home = home, None
    redraw = any(e["type"] == "draw" and e["id"] == cid for e in evs)
    add(dict(type="draw", date=d, id=cid, cik=cik, ticker=ticker, name=name, redraw=redraw, request_seq=req["seq"], kind=req["kind"],
             timing=dict(requested_at=req["requested_at"], request_on_record_at=pushed, round_published_at=_iso(round_t)),
             sector=prof.get("finnhubIndustry"), exchange=us,
             **({"home_exchange": home} if home and not (us and _us_name(home) == _us_name(us)) else {}),
             market_cap=usd_market_cap(prof, d),
             seed=dict(method="drand", **beacon, universe_seq=u["seq"], digest=digest, index=int(digest, 16) % len(symbols), n=len(symbols))))
    out = os.environ.get("GITHUB_OUTPUT")
    if out:   # tells the workflow that this run added a draw (research starts only then)
        # M1: a company the Warren-Charlie Portfolio already holds is reviewed, not entered again (jobs/deadlines.py reminds)
        open(out, "a").write(f"drawn={cid}\nreview={'1' if redraw and cid in held(evs, 'wc') else ''}\n")


def check():
    """A dry run that writes nothing: fetch the live list, take the latest drand round, check its
    signature and show what it would pick. For testing on GitHub Actions (the container can't reach these)."""
    import universe
    t0 = time.time()
    u, source, files = universe.fetch()
    body = universe.body_of(u)
    print(f"list: {len(u)} stocks from {source} in {time.time() - t0:.1f}s; sha256 {hashlib.sha256(body.encode()).hexdigest()}")
    for name, raw in files.items():
        print(f"  {name}: {len(raw)} bytes, created {universe.created(raw.decode(errors='replace')) if name.endswith('.txt') else '-'}")
    print("cross-check:", universe.cross_check(u, source))
    print("first and last:", list(u)[:3], list(u)[-3:])
    info, r = drand("info", get), drand("public/latest", get)
    beacon = dict(round=r["round"], randomness=r["randomness"], signature=r["signature"])
    why = verify_beacon(info["public_key"], beacon)
    print(f"drand round {r['round']}: signature {'checks out' if not why else 'FAILED: ' + why}")
    bad = dict(beacon, randomness="00" * 32)
    print("a forged value is caught:", bool(verify_beacon(info["public_key"], bad)))
    digest, (ticker, name) = pick(r["randomness"], today(), hashlib.sha256(body.encode()).hexdigest(), [l.split("|", 1) for l in body.splitlines()])
    print(f"would pick: {ticker} ({name}), index {int(digest, 16) % len(u)} of {len(u)}")
    if why:
        sys.exit(1)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "check":
        check()
    elif len(sys.argv) > 1 and sys.argv[1] == "request":
        request(sys.argv[2] if len(sys.argv) > 2 else "owner")
    else:
        main()
