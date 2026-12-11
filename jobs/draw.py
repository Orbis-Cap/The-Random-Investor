"""Draw one company from the latest frozen universe.

When: whenever the owner asks (the desk's "Draw now" or the Weekly workflow, step draw), at most one
a day, and at least one a week: the Monday job draws by itself if the past 7 days had none.

Nobody can peek. A draw is asked for first, and the request goes into the record (and is pushed)
naming a drand round about a minute in the FUTURE. Only then is that round fetched. If a run dies in
between, the next run completes the same request with the same round; it never asks afresh.

seed = SHA-256(drand randomness | "TRI|draw" | date | universe sha256)
index = seed (as an integer) mod N. Anyone can re-run it from the ledger.

  python3 jobs/draw.py request [owner|weekly]   record the request (or report the open one)
  python3 jobs/draw.py                          complete the open request
"""
import datetime as dt, os, sys, time
from common import ROOT, get, add, events, today, drand_at, sha, staging

LEAD = 60          # seconds between asking and the drand round used: the round can't be known when asked
DRAND = "52db9ba70e0cc0f6eaf7803dd07447a1f5477735fd3f661792ba94600c84e971"


def round_at(when_utc):
    info = get(f"https://api.drand.sh/{DRAND}/info")
    return max(1, int((when_utc.timestamp() - info["genesis_time"]) // info["period"]) + 1), info


def open_request(evs):
    """The latest draw_request with no draw after it, or None."""
    req = None
    for e in evs:
        if e["type"] == "draw_request":
            req = e
        elif e["type"] == "draw" and req and e["seq"] > req["seq"]:
            req = None
    return req


def request(kind="owner"):
    evs = events()
    d = today()
    r = open_request(evs)
    if r:
        print(f"a request is already open (round {r['round']}, asked {r['requested_at']}); completing it"); return r
    if any(e["type"] == "draw" and e["date"] == d for e in evs) and os.environ.get("TRI_FORCE") != "1":
        print("already drawn today; nothing to do"); return None
    if kind == "weekly":
        week_ago = (dt.date.fromisoformat(d) - dt.timedelta(days=7)).isoformat()
        if any(e["type"] == "draw" and e["date"] > week_ago for e in evs):
            print("a draw already happened in the past 7 days; the weekly minimum is met"); return None
    now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    rnd, _ = round_at(now + dt.timedelta(seconds=LEAD))
    return add(dict(type="draw_request", date=d, requested_at=now.isoformat().replace("+00:00", "Z"), round=rnd, kind=kind,
                    note=f"drand round {rnd} is about {LEAD} seconds after this request, so its value was unknown when asked"))


def pick(randomness, date, usha, symbols):
    digest = sha(f"{randomness}|TRI|draw|{date}|{usha}")
    return digest, symbols[int(digest, 16) % len(symbols)]


def main():
    evs = events()
    if not any(e["type"] == "universe" for e in evs):   # e.g. right after a reset or go-live
        import universe
        universe.main()
        evs = events()
    u = [e for e in evs if e["type"] == "universe"][-1]
    lines = open(os.path.join(ROOT, u["file"])).read().splitlines()
    symbols = [l.split("|", 1) for l in lines]
    req = open_request(evs)
    if not req:
        print("no open draw request; nothing to do"); return
    d = req["date"]
    _, info = round_at(dt.datetime.now(dt.timezone.utc))
    due = info["genesis_time"] + (req["round"] - 1) * info["period"]
    if due > time.time():                                    # wait for the round to be published
        time.sleep(min(LEAD + 10, due - time.time() + 3))
    r = get(f"https://api.drand.sh/{DRAND}/public/{req['round']}")
    beacon = dict(chain=DRAND, round=r["round"], randomness=r["randomness"])
    digest, (ticker, name) = pick(beacon["randomness"], d, u["file_sha256"], symbols)
    # SEC CIK is the permanent id; tickers change, CIKs don't.
    tickers = get("https://www.sec.gov/files/company_tickers.json")
    cik = next((str(v["cik_str"]).zfill(10) for v in tickers.values() if v["ticker"].upper() == ticker.replace(".", "-")), None)
    cid = f"CIK{cik}" if cik else f"TICKER-{ticker}"
    prof = {}
    if os.environ.get("FINNHUB_API_KEY"):
        try:
            prof = get(f"https://finnhub.io/api/v1/stock/profile2?symbol={ticker}&token={os.environ['FINNHUB_API_KEY']}")
        except Exception as e:
            print("profile lookup failed:", e)
    redraw = any(e["type"] == "draw" and e["id"] == cid for e in evs)
    add(dict(type="draw", date=d, id=cid, cik=cik, ticker=ticker, name=name, redraw=redraw, request_seq=req["seq"], kind=req["kind"],
             sector=prof.get("finnhubIndustry"), exchange=prof.get("exchange"),
             market_cap=(prof.get("marketCapitalization") or 0) * 1e6 or None,
             seed=dict(method="drand", **beacon, universe_seq=u["seq"], digest=digest, index=int(digest, 16) % len(symbols), n=len(symbols))))
    out = os.environ.get("GITHUB_OUTPUT")
    if out:   # tells the workflow that this run added a draw (research starts only then)
        open(out, "a").write(f"drawn={cid}\n")



if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "request":
        request(sys.argv[2] if len(sys.argv) > 2 else "owner")
    else:
        main()
