"""Temporary: what SimFin's free key gives for prices. Prints agreement and dates, not price lists."""
import sys, os, json, time, urllib.parse, urllib.request
sys.path.insert(0, "jobs")
import prices
B = "https://backend.simfin.com/api/v3/companies/prices/compact?"
def ask(**q):
    r = urllib.request.Request(B + urllib.parse.urlencode(q), headers={"Authorization": "api-key " + os.environ["SIMFIN_API_KEY"], "Accept": "application/json", "User-Agent": "TRI research cross-check"})
    time.sleep(1)
    try:
        with urllib.request.urlopen(r, timeout=60) as f: h = dict(f.headers); return json.loads(f.read()), {k: v for k, v in h.items() if "imit" in k or "redit" in k}
    except urllib.error.HTTPError as e: return [], (e.code, e.read()[:300])
site = json.load(open("site/data/site.json"))
held = sorted({p["ticker"] for f in site["portfolios"].values() for p in f["positions"] if not p.get("exit") and p.get("ticker")})
for q in ({}, {"asreported": "true"}):
    j, h = ask(ticker="NVDA", start="2024-06-03", end="2024-06-13", **q)
    print("NVDA split 10:1 on 2024-06-10", q, h, [c for x in j for c in x["columns"]])
    for x in j:
        for r in x["data"]: print("  ", r[:4], r[-6:])
j, h = ask(ticker="AAPL", start="2015-01-01", end="2026-12-31"); print("AAPL span", h, [(x["data"][0][0], x["data"][-1][0], len(x["data"])) for x in j if x["data"]])
if j:
    c = j[0]["columns"]; print([(r[0], r[c.index("Dividend Paid")]) for r in j[0]["data"] if "Dividend Paid" in c and r[c.index("Dividend Paid")]][-6:])
got = {}
for i in range(0, len(held), 20):
    j, h = ask(ticker=",".join(held[i:i+20]), start="2026-11-20", end="2026-12-31")
    if not j: print(h)
    for x in j:
        if x.get("data"): got[x["ticker"]] = (x["columns"], x["data"])
print("holdings", len(held), "answered", len(got), "missing", sorted(set(held) - set(got)))
from collections import Counter
print("last day", Counter(d[-1][0] for _, d in got.values()).most_common(6), h)
for t in ["KO", "AAPL", "JCI", "OLB", "RNST"]:
    j, h = ask(ticker=t, start="2026-08-01", end="2026-12-31")
    T = {r["date"][:10]: r for r in prices.tiingo(t, "2026-08-01")}
    if not j or not j[0].get("data"): print(t, "none", h); continue
    c, d = j[0]["columns"], j[0]["data"]; C, D = c.index("Last Closing Price"), c.index("Dividend Paid")
    bad = [r[0] for r in d if r[0] in T and abs(r[C] - T[r[0]]["close"]) > .005 * T[r[0]]["close"]]
    print(t, len(d), "days", d[0][0], d[-1][0], "closes that differ", bad[:5], "| SimFin divs", [(r[0], r[D]) for r in d if r[D]], "| Tiingo divs", [(k, r["divCash"]) for k, r in T.items() if r["divCash"]])
