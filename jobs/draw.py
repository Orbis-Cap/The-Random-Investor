"""Monday: draw one company from the latest frozen universe.
seed = SHA-256(drand randomness | "TRI|draw" | date | universe sha256)
index = seed (as an integer) mod N. Anyone can re-run it from the ledger."""
import datetime as dt, os
from common import ROOT, get, add, events, today, drand_at, sha, staging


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
    d = today()
    if any(e["type"] == "draw" and e["date"] == d for e in evs) and os.environ.get("TRI_FORCE") != "1":
        print("already drawn today; nothing to do"); return
    now = dt.datetime.now(dt.timezone.utc)
    when = now.replace(hour=14, minute=0, second=0, microsecond=0)
    if when > now:
        if not staging():
            raise SystemExit("The draw uses the drand round for 14:00 UTC, which hasn't happened yet. Run it after 14:00 UTC.")
        when = now.replace(second=0, microsecond=0)   # test record only: a dry run uses the latest round (named in the seed)
        print("test record: drawing with the drand round for", when.isoformat())
    beacon = drand_at(when)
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
    add(dict(type="draw", date=d, id=cid, cik=cik, ticker=ticker, name=name, redraw=redraw,
             sector=prof.get("finnhubIndustry"), exchange=prof.get("exchange"),
             market_cap=(prof.get("marketCapitalization") or 0) * 1e6 or None,
             seed=dict(method="drand", **beacon, universe_seq=u["seq"], digest=digest, index=int(digest, 16) % len(symbols), n=len(symbols))))
    out = os.environ.get("GITHUB_OUTPUT")
    if out:   # tells the workflow that this run added a draw (research starts only then)
        open(out, "a").write(f"drawn={cid}\n")



if __name__ == "__main__":
    main()
