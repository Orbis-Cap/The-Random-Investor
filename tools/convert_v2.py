"""One-off: turn the v2 sample ledger (embedded JSON) into a hash-chained
sample event log plus sample price files. Kept for the record."""
import datetime as dt, hashlib, json, os, re, sys
sys.path.insert(0, os.path.dirname(__file__))
import ledger
from engine import Series

src, root = sys.argv[1], sys.argv[2]
L = json.loads(re.search(r'<script type="application/json" id="ledger">(.*?)</script>', open(src).read(), re.S).group(1))
params = json.load(open(os.path.join(root, "config", "params.json")))
CAPS = {"EXNM": 1.1e9, "EXPF": 4.5e8, "EXMT": 8.2e9, "EXVS": 2.5e10, "EXHR": 3.4e10, "EXQB": 2.2e8, "EXCM": 5.5e9, "EXSF": 1.6e9, "EXLW": 1.2e10}
DIVS = {"EXNM": 0.25, "EXMT": 0.30, "EXHR": 0.40, "EXCM": 0.20}
TESTS = ["understand", "moat", "economics", "management", "balance", "predict", "valuation"]
D = dt.date.fromisoformat
nextday = lambda d: d + dt.timedelta(days={4: 3, 5: 2}.get(d.weekday(), 1))
weekday = lambda d: d if d.weekday() < 5 else d + dt.timedelta(days=7 - d.weekday())
evs = []
def add(**e): evs.append(e)

pdir = os.path.join(root, "data", "sample", "prices"); os.makedirs(pdir, exist_ok=True)
add(type="config_change", date="2025-01-02", params=params, note="Sample ledger: fictional companies and prices for layout and testing.")
add(type="universe", date="2025-01-03", file_sha256=hashlib.sha256(b"sample").hexdigest(), count=40, source="Built-in sample list (not the real U.S. universe)")
series = {}
for p in sorted(L["picks"], key=lambda p: p["date"]):
    cid, t = "SAMPLE-" + p["id"], p["ticker"]
    pts = {p["date"]: p["entry"]["price"], **p["prices"]}
    for c in p.get("corporate", []):
        pts[c["date"]] = c["price"]
    s = series[cid] = Series(pts.items(), interpolate=True)
    with open(os.path.join(pdir, cid + ".csv"), "w") as fh:
        fh.write("date,close\n" + "".join(f"{d},{v}\n" for d, v in sorted(pts.items())))
    d0 = D(p["date"])
    add(type="draw", date=p["date"], id=cid, cik=None, ticker=t, name=p["name"], sector=p["sector"], exchange=p["exchange"],
        market_cap=CAPS.get(t), seed={"method": "sample", "value": f"TRI|draw|{p['date']}"})
    bd = nextday(d0)
    if bd <= D(L["meta"]["asOf"]) and bd <= s.d[-1]:
        add(type="buy", date=str(bd), portfolio="random", id=cid, price=round(s.at(bd), 2), kind="entry", source="sample next close")
    hd = next((h["date"] for h in p.get("history", []) if "Research published" in h["event"]), p["date"])
    tests = {k: {"result": v[0], "one_liner": v[1]} for k, v in p["criteria"].items()}
    add(type="ai_verdict", date=hd, id=cid, model="sample", protocol="1.3", result=p["decision"], tests=tests, runs=3)
    add(type="owner_decision", date=hd, id=cid, decision=p["decision"], accepts_ai=True, reason="Agree with the verdict and every test.")
    if p["decision"] == "pass":
        add(type="buy", date=hd, portfolio="wc", id=cid, price=round(s.at(hd), 2), kind="entry", source="sample decision-day close", test7="pass")
    if t in DIVS:
        q = D(p["date"])
        for y in (2025, 2026):
            for m in (3, 6, 9, 12):
                dd = weekday(dt.date(y, m, 15))
                if bd < dd <= D(L["meta"]["asOf"]):
                    add(type="dividend", date=str(dd), id=cid, amount=DIVS[t])
    for r in p.get("reviews", []):
        kind = "annual" if "Annual" in r["type"] else "event"
        e = dict(type="review", date=r["date"], portfolio="wc", id=cid, kind=kind, result=r["result"], note=r["note"])
        if r["result"] == "exit": e["rule"] = r["rule"]; e["price"] = p["exit"]["price"]
        else: e.update(test7="pass", margin_of_safety=0.25)
        add(**e)
    for c in p.get("corporate", []):
        add(type="corporate", date=c["date"], id=cid, action="cash_takeover", price=c["price"], note=c["note"])
    # Random yearly reviews (sample seeds use the v2 SHA-256 rule; live ones add drand randomness)
    k = 1
    while True:
        rd = weekday(dt.date(bd.year + k, bd.month, min(bd.day, 28)))
        if rd > D(L["meta"]["asOf"]) or any(D(c["date"]) <= rd for c in p.get("corporate", [])): break
        seed = f"TRI|random-review|{t}|{rd}"; dig = hashlib.sha256(seed.encode()).hexdigest()
        res = "sell" if int(dig[-1], 16) % 2 else "hold"
        add(type="random_review", date=str(rd), id=cid, seed=seed, digest=dig, result=res, price=round(s.at(rd), 2), source="sample")
        if res == "sell": break
        k += 1
evs.sort(key=lambda e: (e["date"], ["config_change","universe","draw","ai_verdict","owner_decision","buy","dividend","corporate","review","random_review"].index(e["type"])))
path = os.path.join(root, "events", "sample.jsonl")
out = []
for e in evs:
    out.append(ledger.make_event(out, e))
open(path, "w").write("".join(ledger.canon(e) + "\n" for e in out))
lv = L["benchmark"]["levels"]
open(os.path.join(pdir, "SPY.csv"), "w").write("date,tr_level\n" + "".join(f"{d},{v}\n" for d, v in sorted(lv.items())))
wig = [0, -1.2, 1.5, -0.8, 1.9, -2.4, -0.6, -1.1, -1.9, -2.0]
open(os.path.join(pdir, "RSP.csv"), "w").write("date,tr_level\n" + "".join(f"{d},{round(v + wig[i], 1)}\n" for i, (d, v) in enumerate(sorted(lv.items()))))
open(os.path.join(root, "data", "sample", "rates", "tbill.csv"), "w").write("date,yield_pct\n2025-01-02,4.30\n2025-07-01,4.25\n2025-10-01,3.95\n2026-01-02,3.80\n2026-07-01,3.70\n")
json.dump({"asOf": L["meta"]["asOf"], "sample": True, "note": L["meta"]["note"]}, open(os.path.join(root, "data", "sample", "meta.json"), "w"), indent=1)
print(len(out), "events")
