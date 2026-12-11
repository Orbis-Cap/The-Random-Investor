#!/usr/bin/env python3
"""TRI command-line tool (standard library only).

  python3 tools/tri.py verify [--sample] [--base OLD_FILE NEW_FILE]
  python3 tools/tri.py add TYPE '{"date": "...", ...}' [--sample]
  python3 tools/tri.py build [--sample] [--as-of YYYY-MM-DD]
  python3 tools/tri.py inbox            (append entries saved by the admin page)

The build reads events/ + data/ and writes everything the site needs to
site/data/ (site.js for file:// viewing, site.json, ledger.jsonl, CSVs).
Without real events (events/YYYY.jsonl) the build falls back to the sample.
"""
import argparse, csv, datetime as dt, glob, io, json, os, shutil, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import ledger, engine  # noqa: E402

TEST_KEYS = ["understand", "moat", "economics", "management", "balance", "predict", "valuation"]


def use_sample(args):
    return args.sample or not ledger.files(ROOT)


def cmd_verify(args):
    if args.base:
        old, new = (open(f, encoding="utf-8").read() if os.path.exists(f) else "" for f in args.base)
        if not ledger.append_only(old, new):
            sys.exit(f"FAIL: {args.base[1]} changes or deletes existing lines. The log is append-only; use a correction event.")
        print("append-only: ok")
    evs = ledger.load(ROOT, use_sample(args))
    ok, probs, head = ledger.verify(evs)
    print(f"{len(evs)} events, head {head}")
    if not ok:
        print("\n".join(probs))
        sys.exit(1)
    print("chain: ok")


def cmd_add(args):
    ev = json.loads(args.json)
    ev["type"] = args.type
    ev.setdefault("date", dt.date.today().isoformat())
    new = ledger.append(ROOT, ev, sample=args.sample)
    print(json.dumps(new, indent=1, ensure_ascii=False))


def load_data(sample):
    base = os.path.join(ROOT, "data", "sample" if sample else "")
    pdir = os.path.join(base, "prices")
    prices = {os.path.basename(f)[:-4]: engine.Series.csv(f, interpolate=sample) for f in glob.glob(os.path.join(pdir, "*.csv"))}
    return dict(prices=prices, SPY=prices.pop("SPY", engine.Series([])), RSP=prices.pop("RSP", engine.Series([])),
                TBILL=engine.Series.csv(os.path.join(base, "rates", "tbill.csv"), interpolate=False))


def to_site(res, evs, sample, as_of, head, data):
    """Shape the engine output for the front end (company pages, calendar …)."""
    picks = []
    draws = [e for e in evs if e["type"] == "draw"]
    seen = set()
    for e in draws:
        cid = e["id"]
        if cid in seen:
            continue
        seen.add(cid)
        c = res["companies"][cid]
        dec = res["decisions"].get(cid)
        ver = res["verdicts"].get(cid)
        rnd = next((t for t in res["portfolios"]["random"]["trades"] if t["id"] == cid and t["side"] == "buy"), None)
        s = data["prices"].get(cid)
        pts = {str(d): v for d, v in zip(s.d, s.v)} if s else {}
        crit = {k: [ver["tests"][k]["result"], ver["tests"][k].get("one_liner", "")] for k in TEST_KEYS if ver and k in ver["tests"]}
        wc_exit = next((p["exit"] for p in res["portfolios"]["wc"]["positions"] if p["id"] == cid and p["exit"]), None)
        revs = [dict(date=r["date"], type=("Annual review (10-K)" if r["kind"] == "annual" else "Event review (8-K)" if r["kind"] == "event" else r["kind"].capitalize() + " review"),
                     result=r["result"], rule=r.get("rule"), note=r.get("note", "")) for r in res["reviews"].get(cid, [])]
        corp = [dict(date=x["date"], type=x["action"].replace("_", " ").capitalize(), rule={"cash_takeover": "RW2", "stock_merger": "RW3", "delisting": "RW4", "bankruptcy": "RW4"}.get(x["action"], ""),
                     price=x.get("price"), exit=x["action"] != "spinoff", note=x.get("note", "")) for x in res["corporate"].get(cid, [])]
        picks.append(dict(id=cid, date=e["date"], ticker=c.get("ticker"), name=c.get("name"), sector=c.get("sector"), exchange=c.get("exchange"),
                          cik=c.get("cik"), market_cap=c.get("market_cap"), seed=e.get("seed"),
                          entry=dict(price=rnd["price"] if rnd else pts.get(e["date"]), asOf=(rnd["date"] if rnd else e["date"]) + " close", source="Sample" if sample else "Daily close file"),
                          decision=dec["decision"] if dec else "pending", override=(dec and not dec.get("accepts_ai")) and dec.get("reason"),
                          ai=dict(model=ver.get("model"), protocol=ver.get("protocol"), result=ver.get("result")) if ver else None,
                          criteria=crit, prices=pts, reviews=revs, corporate=corp, exit=wc_exit,
                          randomReviews=res["random_reviews"].get(cid, []), dividends=res["dividends"].get(cid, []),
                          history=sorted(res["history"].get(cid, []), key=lambda h: h["date"])))
    spy = data["SPY"]
    return dict(meta=dict(sample=sample, asOf=as_of, built=dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%MZ"),
                          events=len(evs), head=head, note="Fictional example companies and sample prices for layout and testing only." if sample else ""),
                benchmark=dict(name="S&P 500 (SPY, dividends included)", levels={str(d): v for d, v in zip(spy.d, spy.v)}),
                picks=picks, portfolios=res["portfolios"])


def cmd_build(args):
    sample = use_sample(args)
    evs = ledger.load(ROOT, sample)
    ok, probs, head = ledger.verify(evs)
    if not ok:
        sys.exit("Build stopped: the event log fails verification.\n" + "\n".join(probs[:20]))
    evs = [{k: v for k, v in e.items() if not k.startswith("_")} for e in evs]
    params = json.load(open(os.path.join(ROOT, "config", "params.json")))
    data = load_data(sample)
    meta_f = os.path.join(ROOT, "data", "sample", "meta.json")
    as_of = args.as_of or (json.load(open(meta_f))["asOf"] if sample else dt.date.today().isoformat())
    res = engine.run(evs, data, params, as_of)
    site = to_site(res, evs, sample, as_of, head, data)
    out = os.path.join(ROOT, "site", "data")
    os.makedirs(out, exist_ok=True)
    js = json.dumps(site, separators=(",", ":"), ensure_ascii=False)
    open(os.path.join(out, "site.json"), "w", encoding="utf-8").write(js)
    open(os.path.join(out, "site.js"), "w", encoding="utf-8").write("window.TRI_DATA=" + js + ";\n")
    # Downloads: the raw ledger and plain CSVs
    with open(os.path.join(out, "ledger.jsonl"), "w", encoding="utf-8") as fh:
        fh.write("".join(ledger.canon(e) + "\n" for e in evs))
    for k, pf in res["portfolios"].items():
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["date", "side", "company_id", "kind_or_rule", "price", "shares", "amount_usd", "costs_usd"])
        for t in pf["trades"]:
            w.writerow([t["date"], t["side"], t["id"], t["kind"], t["price"], t["shares"], t["amount"], t["cost"]])
        open(os.path.join(out, f"trades-{k}.csv"), "w").write(buf.getvalue())
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["date", "value", "cash", "capital_in", "spy_same_dollars", "rsp_same_dollars"])
        for r in pf["rows"]:
            w.writerow([r["d"], r["v"], r["cash"], r["dep"], r["b"], r["r"]])
        open(os.path.join(out, f"values-{k}.csv"), "w").write(buf.getvalue())
    # RSS feed of record entries (newest 50)
    from xml.sax.saxutils import escape
    items = sorted(((h["date"], pk["ticker"], h["event"], pk["id"]) for pk in site["picks"] for h in pk["history"]), reverse=True)[:50]
    rss = ['<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><title>The Random Investor</title>',
           '<link>/</link><description>Every draw, decision, review and exit, as recorded.</description>']
    for d, t, e, cid in items:
        rss.append(f"<item><title>{escape(t + ': ' + e)}</title><guid isPermaLink=\"false\">{escape(cid + '|' + d + '|' + e)}</guid>"
                   f"<pubDate>{dt.datetime.fromisoformat(d).strftime('%a, %d %b %Y 21:00:00 +0000')}</pubDate></item>")
    open(os.path.join(ROOT, "site", "feed.xml"), "w", encoding="utf-8").write("".join(rss) + "</channel></rss>\n")
    for k in ("random", "wc"):
        p = res["portfolios"][k]
        print(f"{k:6} value {p['value']:>10,.2f}  in {p['deposits']:>9,.2f}  cash {p['cash']:>9,.2f}  ret {p['ret'] or 0:+.2%}  SPY {p['bret'] or 0:+.2%}  costs {p['totals']['fees']:.2f}")
    print(f"built site/data from {len(evs)} {'sample ' if sample else ''}events, as of {as_of}")


def cmd_inbox(args):
    """Append owner entries dropped into inbox/ (from the admin page) and remove them."""
    files = sorted(glob.glob(os.path.join(ROOT, "inbox", "*.json")))
    for f in files:
        items = json.load(open(f, encoding="utf-8"))
        for ev in items if isinstance(items, list) else [items]:
            if ev.get("type") not in ("owner_decision", "review", "buy", "corporate", "note", "correction", "exit"):
                sys.exit(f"{f}: type {ev.get('type')!r} cannot be entered from the inbox")
            print("added", ledger.append(ROOT, ev)["type"])
        os.remove(f)
    print(f"{len(files)} inbox file(s) processed")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("verify"); v.add_argument("--sample", action="store_true"); v.add_argument("--base", nargs=2)
    a = sub.add_parser("add"); a.add_argument("type"); a.add_argument("json"); a.add_argument("--sample", action="store_true")
    b = sub.add_parser("build"); b.add_argument("--sample", action="store_true"); b.add_argument("--as-of")
    sub.add_parser("inbox")
    args = ap.parse_args()
    {"verify": cmd_verify, "add": cmd_add, "build": cmd_build, "inbox": cmd_inbox}[args.cmd](args)


if __name__ == "__main__":
    main()
