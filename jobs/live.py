"""Every 10 minutes in market hours (GitHub Pages fallback only; on Vercel the
api/live.js function does this on request, with a 10-minute CDN cache).
Writes site/live/snapshot.json. Live prices are display-only: they never enter the ledger."""
import datetime as dt, json, os
from common import ROOT, get, events, held, company


def main():
    key = os.environ["FINNHUB_API_KEY"]
    evs = events()
    quotes = {}
    for cid in sorted(held(evs, "random") | held(evs, "wc")):
        t = company(evs, cid)["ticker"]
        q = get(f"https://finnhub.io/api/v1/quote?symbol={t}&token={key}")
        if q.get("c"):
            quotes[t] = {"p": q["c"], "t": q["t"]}
    out = {"asOf": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "source": "Finnhub (display only)", "quotes": quotes}
    json.dump(out, open(os.path.join(ROOT, "site", "live", "snapshot.json"), "w"))


if __name__ == "__main__":
    main()
