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
got = {}
for i in range(0, len(held), 10):
    j, h = ask(ticker=",".join(held[i:i+10]), start="2026-11-20", end="2026-12-31")
    if not j: print(h)
    for x in j:
        if x.get("data"): got[x["ticker"]] = (x["columns"], x["data"])
print("holdings", len(held), "answered", len(got), "missing", sorted(set(held) - set(got)))
from collections import Counter
print("last day", Counter(d[-1][0] for _, d in got.values()).most_common(6), h)

start = "2026-11-20"; same = off = 0
ck = []
for t, (c, d) in sorted(got.items()):
    f = "site/data/prices/%s.json" % t
    C, D = c.index("Last Closing Price"), c.index("Dividend Paid"); ck.append((t, {r[0]: (r[C], r[D] or 0) for r in d}))
import glob, csv
store = {}
ids = {p["ticker"]: p["id"] for f in site["portfolios"].values() for p in f["positions"] if p.get("ticker")}
for t, i in ids.items():
    try: store[t] = {r["date"]: r for r in csv.DictReader(open(f"data/prices/{i}.csv"))}
    except OSError: pass
bad = []; dv = []
for t, m in ck:
    for day, (cl, dvd) in m.items():
        r = store.get(t, {}).get(day)
        if not r: continue
        if abs(cl - float(r["close"])) <= max(.005 * float(r["close"]), .0051): same += 1
        else: bad.append((t, day, cl, r["close"]))
print("against stored: same", same, "differ", len(bad), bad[:12])
for t in ("BRK.B", "BRK-B", "SPY", "RSP"):
    j, h = ask(ticker=t, start="2026-12-15", end="2026-12-31"); print(t, [(x["ticker"], len(x["data"])) for x in j], h)
