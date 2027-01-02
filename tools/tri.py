#!/usr/bin/env python3
"""TRI command-line tool (standard library only).

  python3 tools/tri.py verify [--sample] [--base OLD_FILE NEW_FILE]
  python3 tools/tri.py add TYPE '{"date": "...", ...}' [--sample]
  python3 tools/tri.py build [--sample] [--as-of YYYY-MM-DD]
  python3 tools/tri.py inbox            (append entries saved by the admin page)
  python3 tools/tri.py reset-staging RESET   (test run only: wipe the test record)
  python3 tools/tri.py go-live "GO LIVE"     (declare the site final; the record becomes permanent)

The build reads events/ + data/ and writes everything the site needs to
site/data/ (site.js for file:// viewing, site.json, ledger.jsonl, CSVs).
Without real events (events/YYYY.jsonl) the build falls back to the sample.

Maintenance notes
- The build only reads the record; add, inbox, reset-staging and go-live are the commands that write.
- Two orders of the same entries: `chain` (as written) for hashes, proofs and downloads, and ledger.effective(chain)
  (as things happened) for values and pages. They differ only when an entry arrived late.
- site/data/ is generated: never edit it by hand, and never commit it to settle a clash (tools/push.sh rebuilds it).
- How the jobs, the desk and the site fit together: docs/BACKEND.md in the private repo.
"""
import argparse, csv, datetime as dt, glob, hashlib, io, json, os, re, shutil, subprocess, sys, urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import company_pages, engine, ledger  # noqa: E402
from engine import REVIEW_WORDS  # noqa: E402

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
    if ledger.mode(ROOT) == "live" and not use_sample(args) and any(e.get("test_fixture") for e in evs):
        ok, probs = False, probs + ["a test entry (test_fixture) is in the permanent record"]
    print(f"{len(evs)} events, head {head}")
    if not ok:
        print("\n".join(probs))
        sys.exit(1)
    print("chain: ok")
    n, bad = ledger.attachments(ROOT, [{k: v for k, v in e.items() if not k.startswith("_")} for e in evs])
    if bad and ledger.mode(ROOT) == "staging" or bad and use_sample(args):
        print("attached files (test record, so a warning only):\n  " + "\n  ".join(bad))
    elif bad:
        print("\n".join(bad))
        sys.exit(1)
    else:
        print(f"attached files: {n} checked, all match")


def cmd_add(args):
    ev = json.loads(args.json)
    ev["type"] = args.type
    ev.setdefault("date", dt.date.today().isoformat())
    ev = ledger.place(ledger.load(ROOT, args.sample), stamp_decision(ev))
    new = ledger.append(ROOT, ev, sample=args.sample)
    print(json.dumps(new, indent=1, ensure_ascii=False))


def load_data(sample):
    base = os.path.join(ROOT, "data", "sample" if sample else "")
    pdir = os.path.join(base, "prices")
    prices = {os.path.basename(f)[:-4]: engine.Series.csv(f, interpolate=sample) for f in glob.glob(os.path.join(pdir, "*.csv"))}
    return dict(prices=prices, SPY=prices.pop("SPY", engine.Series([])), RSP=prices.pop("RSP", engine.Series([])),
                TBILL=engine.Series.csv(os.path.join(base, "rates", "tbill.csv"), interpolate=False))


def deal_name(action):
    return "Spin-off" if action == "spinoff" else action.replace("_", " ").capitalize()


def put_right(x):
    """The note of a company-news entry, saying so if a figure in it was corrected later."""
    return (x.get("note", "") + (f" (A figure here was put right on {x['corrected']}.)" if x.get("corrected") else "")).strip()


def received_from(evs):
    """{id: the drawn company it came from} for shares received in a merger or spin-off. Such a company was never drawn, so
    it has no record page of its own: its story goes on the page of the company the shares came from."""
    drawn, out = {e["id"] for e in evs if e["type"] == "draw"}, {}
    for e in evs:
        if e["type"] == "corporate" and e.get("new_id") and e["new_id"] not in drawn and e["new_id"] not in out:
            out[e["new_id"]] = out.get(e["id"], e["id"])
    return out


def received_story(res, cid, origin):
    """What happened to each company whose shares came from this one: my reviews and the yearly random draws, oldest first."""
    out = []
    for nid in (n for n, o in origin.items() if o == cid):
        c = res["companies"].get(nid, {})
        rows = [dict(date=r["date"], type=f"Warren–Charlie {r['kind']} review", result=r["result"], rule=r.get("rule"), note=r.get("note", "")) for r in res["reviews"].get(nid, [])] + \
               [dict(date=r["date"], type="Random yearly review", result=r["result"], rule="RW1" if r["result"] == "exit" else None,
                     note="The random draw said " + ("Sell." if r["result"] == "exit" else "Hold.")) for r in res["random_reviews"].get(nid, [])] + \
               [dict(date=x["date"], type=deal_name(x["action"]), result="hold" if x["action"] == "spinoff" else "exit", rule=None, note=put_right(x)) for x in res["corporate"].get(nid, [])]
        out.append(dict(id=nid, ticker=c.get("ticker"), name=display_name(c.get("name")), events=sorted(rows, key=lambda r: r["date"])))
    return out


def to_site(res, evs, sample, as_of, head, data):
    """Shape the engine output for the front end (company pages, calendar …)."""
    picks = []
    RESEARCH_OUT.clear()
    draws = [e for e in evs if e["type"] == "draw"]
    seen = set()
    for e in draws:
        cid = e["id"]
        if cid in seen:
            continue
        seen.add(cid)
        c = res["companies"][cid]
        dec = res["decisions"].get(cid)
        ver = current_ai(evs, cid) if res["verdicts"].get(cid) else None
        lots = draw_buys([x for x in draws if x["id"] == cid], res["portfolios"]["random"]["trades"])
        rnd = lots[0][1]
        told = draw_decisions([x for x, _ in lots], evs, dec["decision"] if dec else "pending")
        s = data["prices"].get(cid)
        pts = {str(d): v for d, v in zip(s.d, s.v)} if s else {}
        base = ai_basis(evs, cid, dec) if dec else ver               # the verdict the decision answered
        ai_t = ai_results(base)
        own_t = (dec.get("tests") or {}) if dec else {}
        # The owner's decision is final: each test shows the owner's call where one was recorded, else the AI's.
        one = card_lines(base) if base else {}
        crit = {k: [own_t.get(k, ai_t.get(k)), one.get(k, "")] for k in TEST_KEYS if k in ai_t or k in own_t}
        # the latest Warren–Charlie sale (a company sold, drawn again and bought again can have more than one)
        wc_exit = next((p["exit"] for p in reversed(res["portfolios"]["wc"]["positions"]) if p["id"] == cid and p["exit"]), None)
        revs = [dict(date=r["date"], type=REVIEW_WORDS.get(r["kind"], r["kind"].capitalize() + " review"),
                     result=r["result"], rule=r.get("rule"), note=r.get("note", "")) for r in res["reviews"].get(cid, [])]
        corp = [dict(date=x["date"], type=deal_name(x["action"]), rule={"cash_takeover": "RW2", "stock_merger": "RW3", "delisting": "RW4", "bankruptcy": "RW4"}.get(x["action"], ""),
                     price=x.get("price"), exit=x["action"] != "spinoff", note=put_right(x)) for x in res["corporate"].get(cid, [])]
        old_t = sorted({x["ticker"] for x in evs if x.get("id") == cid and x["type"] in ("draw", "ticker_change")} - {c.get("ticker")})
        held_r = any(x["id"] == cid and not x["exit"] for x in res["portfolios"]["random"]["positions"])
        held_w = any(x["id"] == cid and not x["exit"] for x in res["portfolios"]["wc"]["positions"])
        in_w = any(x["id"] == cid for x in res["portfolios"]["wc"]["positions"])
        picks.append(dict(id=cid, date=e["date"], ticker=c.get("ticker"), old_tickers=old_t, held=dict(random=held_r, wc=held_w), in_wc=in_w, name=display_name(c.get("name")), security=c.get("name"), sector=c.get("sector"), exchange=display_exchange(c.get("exchange"), c.get("home_exchange")),
                          cik=c.get("cik"), market_cap=c.get("market_cap"), seed=e.get("seed"), timing=e.get("timing"),
                          entry=dict(price=rnd["price"] if rnd else pts.get(e["date"]), asOf=(rnd["date"] if rnd else e["date"]) + " close", source="sample price" if sample else price_source(evs, cid, rnd)),
                          **({"first_decision": told[0], "redraws": [dict(date=x["date"], ticker=x.get("ticker"), decision=said, seed=x.get("seed"), timing=x.get("timing"),
                                               entry=dict(price=b["price"], asOf=b["date"] + " close", source="sample price" if sample else price_source(evs, cid, b)) if b else None)
                                          for (x, b), said in zip(lots[1:], told[1:])]} if len(lots) > 1 else {}),
                          decision=dec["decision"] if dec else "pending", override=(dec and not dec.get("accepts_ai")) and dec.get("reason"),
                          ai=dict(model=base.get("model"), protocol=base.get("protocol"), old_rules=old_rules(base.get("protocol")), result=base.get("result"), date=base["date"],
                                  calibrated=base.get("calibrated"), source=base.get("source", "job"), tests=ai_t, bots=bots_answered(base), asked=base.get("asked"), pasted=base.get("pasted"),
                                  rerun_reason=plain_reason(base.get("rerun_reason")), review=base.get("review"), done_by=base.get("done_by"),
                                  revised={k: v["revised_from"] for k, v in base["tests"].items() if isinstance(v, dict) and v.get("revised_from")},
                                  replaced=replaced_verdicts(evs, cid, base),
                                  research=research_detail(cid, base, display_name(c.get("name")))) if base else None,
                          owner=dict(decision=dec["decision"], date=dec["date"], decided_at=dec.get("decided_at"), reason=dec.get("reason", ""),
                                     commentary=dec.get("commentary", ""), test_notes=dec.get("test_notes") or {}, drafted_with_ai=dec.get("drafted_with_ai") or {}, tests=own_t) if dec else None,
                          agreement=agreement(base, dec),
                          ai_review=latest_review(evs, cid, display_name(c.get("name"))),
                          stalemates=[dict(date=s["date"], disputed=s.get("disputed", []), rounds=s.get("rounds"), reviewers=s.get("reviewers", []), done_by=s.get("done_by"),
                                           rerun_reason=plain_reason(s.get("rerun_reason")), set_aside=s.get("supersedes"),
                                           research=research_detail(cid, s, display_name(c.get("name")))) for s in evs if s["type"] == "ai_no_consensus" and s["id"] == cid],
                          criteria=crit, prices=pts, reviews=revs, corporate=corp, exit=wc_exit,
                          randomReviews=res["random_reviews"].get(cid, []), dividends=res["dividends"].get(cid, []),
                          history=sorted(res["history"].get(cid, []), key=lambda h: h["date"]), test_entry=bool(e.get("test_fixture"))))
    origin = received_from(evs)
    for p in picks:
        story = received_story(res, p["id"], origin)
        if story:
            p["received"] = story
    for pf in res["portfolios"].values():
        for x in pf["positions"]:
            if x["id"] in origin:
                x["from"] = origin[x["id"]]
    picks.sort(key=lambda p: p["date"])    # by draw date: test entries are dated in the past but written later
    spy = data["SPY"]
    stats = make_stats(picks, evs, res)
    letters = []
    for f in sorted(glob.glob(os.path.join(ROOT, "letters", "sample" if sample else "", "*.md")), reverse=True):
        txt = open(f, encoding="utf-8").read()
        title = next((l.lstrip("# ").strip() for l in txt.splitlines() if l.startswith("#")), os.path.basename(f))
        ent = next((e for e in evs if e["type"] == "letter" and e.get("file") == os.path.relpath(f, ROOT).replace(os.sep, "/")), None)
        letters.append(dict(year=os.path.basename(f)[:4], title=title, text=txt, draft="DRAFT" in txt[:200],
                            **(dict(date=ent["date"], corrections=corrections_to(evs, ent["seq"])) if ent else {})))
    rq_f = os.path.join(ROOT, "data", "research-queue.json")   # research waiting for the free AIs (jobs/research_queue.py)
    rq = json.load(open(rq_f)) if os.path.exists(rq_f) and not sample else {}
    undecided = {p["id"] for p in picks if not p.get("ai") and not p.get("owner") and not p.get("stalemates")}
    def last_stop(cid):   # why the newest research try for this company stopped (research.yml, tools/research_stop.py)
        f = os.path.join(ROOT, "data", "research-stops", f"{cid}.json")
        try:
            d = json.load(open(f))
            return dict(at=str(d.get("at", ""))[:20], why=str(d.get("why", ""))[:1000])
        except (OSError, ValueError):
            return None
    research_queue = [dict(id=r["id"], ticker=r.get("ticker"), drawn=r.get("drawn"), tries=r.get("tries", []), next_try=r.get("next_try"), stopped=bool(r.get("stopped")),
                           why=stop_words(r.get("why", ""), last_stop(r["id"])), cause=stop_cause(last_stop(r["id"])),
                           last_stop=last_stop(r["id"]), chosen=r.get("chosen"))
                      for r in rq.get("waiting", []) if r.get("id") in undecided]
    # Warren-Charlie reviews waiting (jobs/edgar.py, jobs/deadlines.py), for the owner desk; answered ones are left out
    reviews_due = []
    rd_f = os.path.join(ROOT, "data", "reviews-due.json")
    if os.path.exists(rd_f) and not sample:
        sys.path.insert(0, os.path.join(ROOT, "jobs"))
        import common as _common
        tick = {p["id"]: p.get("ticker") for p in picks}
        for pos in res["portfolios"]["wc"]["positions"]:
            tick.setdefault(pos["id"], pos.get("ticker"))
        reviews_due = [dict(d, ticker=tick.get(d["id"]) or d["id"]) for d in _common.reviews_still_due(evs, json.load(open(rd_f)))]
    starts = {v["rows"][0]["d"] for v in res["portfolios"].values() if v["rows"]}
    return dict(stats=stats, letters=letters, research_queue=research_queue, reviews_due=reviews_due, meta=dict(sample=sample, mode="sample" if sample else ledger.mode(ROOT), asOf=as_of, lastClose=last_close(sample, as_of), benchClose=bench_close(sample, as_of), built=dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%MZ"),
                          events=len(evs), head=head, start=min((e["date"] for e in evs), default=as_of), note="Fictional example companies and sample prices for layout and testing only." if sample else ""),
                benchmark=dict(name="S&P 500 (SPY, dividends included)", levels={str(d): v for d, v in zip(spy.d, spy.v)}),
                picks=picks, portfolios={k: {**v, "rows": chart_rows(v["rows"], starts), "positions": [{**x, "name": display_name(x["name"])} for x in v["positions"]]} for k, v in res["portfolios"].items()})


def day_rows(rows, sessions):
    """The daily values download: one row per trading day, dated by the close it uses. The record's other days (an entry
    made on a weekend, or today before the close) have no close of their own. sessions: SPY's days; None keeps every row."""
    days = None if sessions is None else {str(d) for d in sessions}
    return [r for r in rows if days is None or r["d"] in days]


def draw_buys(draws, trades):
    """[(draw, the Random Portfolio's buy for it or None)], oldest first. Every draw buys its own lot at the first close
    after it, so the lots pair up with the draws in order; the newest draw can still be waiting for its close."""
    buys = [t for t in trades if t["id"] == draws[0]["id"] and t["side"] == "buy" and t.get("kind", "entry") in ("entry", "redraw")]
    out = []
    for e in sorted(draws, key=lambda e: e["date"]):
        b = next((t for t in buys if t["date"] >= e["date"]), None)
        if b:
            buys.remove(b)
        out.append((e, b))
    return out


def draw_decisions(draws, evs, now):
    """My decision on each draw of one company. The newest draw carries the one that stands now. A draw made while the
    Warren–Charlie Portfolio held the company gets a review and no new decision, so it keeps the one before it."""
    mine = [e for e in evs if e["type"] == "owner_decision" and e["id"] == draws[0]["id"]]
    out = []
    for d, nxt in zip(draws, draws[1:]):
        got = [e for e in mine if d["seq"] < e["seq"] < nxt["seq"]]
        out.append(got[-1]["decision"] if got else out[-1] if out else "pending")
    return out + [now]


def ai_basis(evs, cid, dec):
    """The AI verdict an owner decision answered: the latest one for the company dated on or before it.
    None when the latest AI word on the entry was a stalemate (section 4d): no AI verdict stands then."""
    return current_ai(evs, cid, dec["date"])


def old_rules(protocol):
    """A verdict made under an earlier major version of the research rules, whose rules have since changed (protocol
    section 5): the version it used and the one in force now, so the page can say so. None when it used today's rules."""
    sys.path.insert(0, os.path.join(ROOT, "jobs"))
    from common import PROTOCOL_VERSION as now
    try:
        v = tuple(int(x) for x in str(protocol).split(".")[:2])
    except ValueError:
        return None
    if not protocol or v >= RULES_FOR_ALL:
        return None
    return dict(version=str(protocol), now=now)


# The oldest research rules whose tests and steps are still today's for every company (protocol section 5b). 3.2 made every
# heading's checks what they are now; later major versions changed only things that touch some companies (4.0 the owner's
# override, 5.0 foreign filers and receipts, 6.0 companies with more than one kind of share), so a verdict from 3.2 on
# isn't flagged for them. Raise this whenever a new major version changes a test for every company.
RULES_FOR_ALL = (3, 2)


def latest_review(evs, cid, name=None):
    """The newest AI review of a company already decided (protocol section 3), with each bot's calls."""
    v = next((e for e in reversed(evs) if e["type"] == "ai_verdict" and e["id"] == cid and e.get("kind") == "review"), None)
    if not v:
        return None
    return dict(date=v["date"], result=v.get("result"), model=v.get("model"), protocol=v.get("protocol"), old_rules=old_rules(v.get("protocol")), calibrated=v.get("calibrated"),
                tests=ai_results(v), review=v.get("review"), done_by=v.get("done_by"), bots=bots_answered(v), research=research_detail(cid, v, name))


def summary_by_rule(tests, overall, t7=None, kind=None):
    """The overall summary when the write-up's own one is missing: the verdict and each deciding heading's checked plain
    line (the tests that failed, or all of them for a Pass). Made only from text that already passed the write-up checks,
    and the script's own price test."""
    if overall not in ("pass", "fail"):
        return ""
    names = dict(zip(TEST_KEYS, ["Understandable business", "Lasting advantage", "Good economics", "Honest and able management",
                                 "Sound balance sheet", "Predictable future", "Sensible price"]))
    res = {k: t.get("result") for k, t in tests.items()}
    t7 = t7 or {}
    if TEST_KEYS[6] not in res and t7.get("result") in ("pass", "fail"):
        res[TEST_KEYS[6]] = t7["result"]
    keys = [k for k in TEST_KEYS if k in res and (overall == "pass" or res[k] == "fail")]
    if not keys:
        return ""

    def line(k):
        if k not in tests and k == TEST_KEYS[6]:
            if t7.get("price") and t7.get("conservative_value_per_share"):
                return (f"{names[k]}: the share price, {engine.usd(t7['price'])}, was {'at or below' if t7.get('price_at_or_below_value') else 'above'} "
                        f"a conservative value of {engine.usd(t7['conservative_value_per_share'])} a share.")
            return ""
        sents = [x for x in re.split(r"(?<=[.?!])\s+", (tests[k].get("plain") or "").strip()) if x]
        if sents and re.match(r"^\W*(pass|fail)\W*$", sents[0], re.I):
            sents = sents[1:]
        return f"{names[k]}: {sents[0]}" if sents else ""
    points = [x for x in (line(k) for k in keys) if x]
    low = [names[k].lower() for k in keys]
    listing = low[0] if len(low) == 1 else ", ".join(low[:-1]) + " and " + low[-1]
    if kind == "review":
        # A review judges the business only: price is never a reason to sell (protocol section 3), so a review that passes
        # says Keep, and says plainly when the price is too high to buy more today (critic 125)
        t7r = res.get(TEST_KEYS[6])
        biz = [k for k in keys if k != TEST_KEYS[6]]
        head = (f"Sell: it no longer meets {'one' if len(biz) == 1 else len(biz)} of the six tests on the business: "
                f"{_and_words([names[k].lower() for k in biz])}." if overall == "fail" and biz else
                "Keep: it passes the six tests on the business" + (", but the price is too high to buy more today." if t7r == "fail" else
                                                                   ", and the price is at or below a conservative value." if t7r == "pass" else "."))
        return dict(headline=head, points=points[:4], closer="")
    head = (f"Fail, because it did not meet {'one' if len(keys) == 1 else len(keys)} of the seven tests: {listing}." if overall == "fail"
            else "Pass: it met all seven tests.")
    return dict(headline=head, points=points[:4], closer="")


def _and_words(xs):
    return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + " and " + xs[-1]


def ai_results(v):
    """Each test's recorded result. Test 7 (the price) is the script's: a review records it under test7, not tests,
    and the page showed "Not run" for a recorded Fail."""
    if not v:
        return {}
    out = {k: (v.get("tests") or {})[k]["result"] for k in TEST_KEYS if isinstance((v.get("tests") or {}).get(k), dict)}
    t7 = (v.get("test7") or {}).get("result")
    if TEST_KEYS[6] not in out and t7 in ("pass", "fail"):
        out[TEST_KEYS[6]] = t7
    return out


def current_ai(evs, cid, upto=None):
    """The AI verdict that stands for a company now (or on a date). A stalemate on the entry verdict,
    including one on a re-run, leaves no AI verdict standing; the verdict it set aside is kept in the record."""
    vs = [e for e in evs if e["type"] in ("ai_verdict", "ai_no_consensus") and e["id"] == cid and (upto is None or e["date"] <= upto)]
    return vs[-1] if vs and vs[-1]["type"] == "ai_verdict" else None


def agreement(ver, dec):
    """How the owner's (final) decision compares with the AI verdict.
    agreed: same overall result and same call on every test. tests_differ: same overall result,
    one or more tests changed. overridden: a different overall result. awaiting: the AI has
    spoken, the owner has not. owner_only: decided with no AI verdict on record."""
    if not ver and not dec:
        return None
    if not dec:
        return "awaiting"
    if not ver:
        return "owner_only"
    if dec["decision"] != ver["result"]:
        return "overridden"
    mine = dec.get("tests") or {}
    changed = [k for k in TEST_KEYS if k in mine and k in ver["tests"] and mine[k] != ver["tests"][k]["result"]]
    return "tests_differ" if changed or dec.get("tests_overridden") else "agreed"


RESEARCH_OUT = {}   # id -> detail, written to site/data/research/ so the main data file stays small
BOTS = {"buffett": "Warren Bot", "munger": "Munger Bot", "mechanical": "Abacus Bot"}   # protocol section 0e; the reviewer is "Review Bot"


def bots_answered(ver):
    """The bots whose answer is in a verdict, in page order, so the page never credits a bot that gave none (critic 130).
    None when the verdict has no research file to tell (samples, older entries): the page then names no count."""
    f = ver.get("file")
    if not f or not os.path.exists(os.path.join(ROOT, f)):
        return None
    r = json.load(open(os.path.join(ROOT, f)))
    roles = {run.get("role") for run in (r.get("runs") or ([r["run"]] if r.get("run") else [])) if run.get("tests")}
    out = [BOTS[k] for k in BOTS if k in roles]
    return out + (["Review Bot"] if r.get("review") else [])


def research_detail(cid, ver, name=None):
    """The AI's full reasoning and commentary for one verdict, from its research file. Returns the
    file name the page loads on demand, or None when the verdict has no research file (samples)."""
    f = ver.get("file")
    if not f or not os.path.exists(os.path.join(ROOT, f)):
        return None
    r = json.load(open(os.path.join(ROOT, f)))
    runs = r.get("runs") or ([r["run"]] if r.get("run") else [])
    models = r.get("models") or [r.get("model")] * len(runs)
    comb = r.get("combined") or {}
    tests = {}
    for t in comb.get("tests", []):
        k = TEST_KEYS[int(t["id"]) - 1]
        tests[k] = dict(result=t["result"], one_liner=t.get("one_liner", ""), reasoning=t.get("reasoning", ""),
                        votes=t.get("votes", []), missing=t.get("missing", []),
                        **({"revised_from": t["revised_from"]} if t.get("revised_from") else {}),
                        **({"disputed": t["disputed"]} if t.get("disputed") else {}))
    # Section 0e: each run's own call per test, under its bot's name. Only the one-liner is shown:
    # it passed the same checks as every one-liner (plain words, under 20 words, no inside words).
    for n, run in enumerate(runs):
        role = run.get("role")
        if role not in BOTS:
            continue
        for t in run.get("tests", []):
            try:
                k = TEST_KEYS[int(t["id"]) - 1]
            except (TypeError, ValueError, IndexError):
                continue
            if k in tests:
                tests[k].setdefault("bots", []).append(dict(bot=BOTS[role], role=role, result=t.get("result"), one_liner=t.get("one_liner", ""),
                                                            working=t.get("reasoning", ""),
                                                            model=(models[n] if n < len(models) else "") or ""))
    # Valuation is the script's price test (Test 7), and a review never judges it; every bot still gives its reasons there
    # (owner, 30 Dec), written from the script's working, so the heading gets the same full layout as the other six
    try:
        _pk = json.load(open(os.path.join(ROOT, os.path.dirname(f), r.get("pack_file") or ""))) if r.get("pack_file") else {}
    except (OSError, ValueError):
        _pk = {}
    _t7 = ver.get("test7") or _pk.get("test7") or {}
    if _t7.get("result") in ("pass", "fail"):
        v = tests.setdefault(TEST_KEYS[6], dict(result=_t7["result"], one_liner="", reasoning="", votes=[], missing=list(_t7.get("missing") or [])))
        v["by_script"] = True
        have = {b["role"] for b in v.get("bots", [])}
        for n, run in enumerate(runs):
            if run.get("role") in BOTS and run.get("tests") and run["role"] not in have:
                v.setdefault("bots", []).append(dict(bot=BOTS[run["role"]], role=run["role"], result=_t7["result"], one_liner="",
                                                     model=(models[n] if n < len(models) else "") or ""))
    # Each bot's full write-up: the plain
    # short version, the long version, what the filings didn't show and numbered sources, from research/..-plain-<bot>.json
    for k, t in tests.items():
        for b in t.get("bots", []):
            b.update(bot_plain(f, b["role"], k))
            if b.get("long"):            # the plain long version is written: the raw working stays in the downloadable record
                b.pop("working", None)
    rv = r.get("review") or {}
    asses = review_assessments(rv)
    for k in tests:   # the review bot: did it question this test, and how did that end
        tid = TEST_KEYS.index(k) + 1
        asked = sum(len(o["objections"]) for rd in rv.get("rounds", []) if not rd.get("final") for o in rd.get("objections", []) if o.get("id") == tid)
        if rv:
            tests[k]["review_bot"] = dict(questions=asked, disputed=tid in (rv.get("disputed") or []), changed=tid in (rv.get("changed") or []),
                                          model=rv.get("reviewer") or "", **bot_plain(f, "review", k),
                                          exchange=review_exchange(rv, tid), **({"assessment": asses[str(tid)]["assessment"]} if str(tid) in asses else {}))
    if tests.get(TEST_KEYS[6], {}).get("by_script"):   # a bot's view of the price test not written yet says so, never a blank box
        v = tests[TEST_KEYS[6]]
        for b in v.get("bots", []):
            if not b.get("long") and not b.get("working"):
                b["long_pending"] = True
        if v.get("review_bot") and not v["review_bot"].get("plain"):
            v["review_bot"]["assessment_pending"] = True
    pack = {}
    try:
        pack = json.load(open(os.path.join(ROOT, os.path.dirname(f), r.get("pack_file") or ""))) if r.get("pack_file") else {}
    except (OSError, ValueError):
        pass
    for k in tests:   # the numbers behind each heading: the company against its competitors, the same table for every bot
        rows = numbers_table(pack, TEST_KEYS.index(k) + 1)
        if k == TEST_KEYS[6] and not rows:
            rows = price_rows(_t7)
        if rows:
            tests[k]["numbers"] = rows
    if TEST_KEYS[6] in tests and _t7.get("result") in ("pass", "fail"):   # how the script worked out the price test, step by step
        sys.path.insert(0, os.path.join(ROOT, "jobs"))
        import plain as _pw
        tests[TEST_KEYS[6]]["script_working"] = [x for x in _pw.price_working(_t7, ver.get("kind") or r.get("kind")).split("\n")[1:] if x]
    summaries = [dict(model=(models[i] if i < len(models) else "") or "", text=(run.get("overall") or {}).get("summary", ""))
                 for i, run in enumerate(runs) if (run.get("overall") or {}).get("summary")]
    pf = os.path.join(ROOT, re.sub(r"\.json$", "-plain.json", f))
    plain = json.load(open(pf)) if os.path.exists(pf) else {}
    for k, t in tests.items():
        if (plain.get("tests") or {}).get(k):
            t["plain"] = plain["tests"][k]
        if (plain.get("tags") or {}).get(k):
            t["tag"] = plain["tags"][k]
        elif plain and t.get("result") in ("pass", "fail"):     # every heading carries a tag line, the script's price test too
            sys.path.insert(0, os.path.join(ROOT, "jobs"))
            import plain as _pt
            t["tag"] = _pt.FALLBACK_TAGS.get(k, {}).get(t["result"]) or t.get("tag")
        if (plain.get("sources") or {}).get(k):
            t["sources"] = plain["sources"][k]
        if (plain.get("long") or {}).get(k):
            t["long"] = plain["long"][k]
        if (plain.get("gaps") or {}).get(k):
            t["missing"] = plain["gaps"][k]
        else:                                    # the share price is hidden from the AI on purpose; not a gap
            t["missing"] = [m for m in t["missing"] if "withheld" not in m.lower()]
    # one file per verdict, so a same-day re-run never shares a name with the verdict it replaced
    out_name = re.sub(r"[^A-Za-z0-9_-]", "_", cid) + "-" + re.sub(r"[^A-Za-z0-9_-]", "_", os.path.basename(f)[:-5]) + ".js"
    # The format pass, for lay readers: every raw text the page shows (the Review Bot's
    # review, its questions and the answers, a bot's working while its long version is missing) is shown as the AI-formatted
    # lead and bullets from <file>-plain-format.json, or, if none was written, as plain.lay_format's rule-based version.
    sys.path.insert(0, os.path.join(ROOT, "jobs"))
    import plain as _pl
    try:
        _store = json.load(open(_pl.format_file(os.path.join(ROOT, f)))).get("blocks") or {}
    except (OSError, ValueError):
        _store = {}
    # Only the AI format pass's checked text is shown. A raw working is never shown as written or tidied by rule (that left
    # method codes, field names and half-sentences on the page); until its format block is written the page says it is on its way.
    fmt = lambda txt: _store.get(_pl.fmt_key(txt))
    def where(w):   # "Item 1 (Business)" -> "Business" (the name once, never "Business (Business)")
        w = re.sub(r"\bItem (\d+[A-Ca-c]?)\b", lambda m: _pl.ITEM_NAMES.get(m.group(1).lower(), "Item " + m.group(1)), str(w))
        # each place of a list on its own ("Item 1 (Business), Item 7 (MD&A)", VeriSign 31 Dec)
        return re.sub(r"([^,()]+?) \(([^()]+?)\)", lambda m: m.group(1) if m.group(1).strip().lower() == m.group(2).lower() or m.group(2).lower() in m.group(1).lower() else m.group(0), w.strip())
    for t in tests.values():
        t["missing"] = [g for g in (_pl.lay_words(m) for m in t.get("missing") or []) if not RAW_WORDS.search(g)]
        for holder in [t] + t.get("bots", []) + ([t["review_bot"]] if t.get("review_bot") else []):
            if holder.get("missing"):   # a gap still written in data names (rote_10y_median) is left out rather than shown
                holder["missing"] = [g for g in (_pl.lay_words(m) for m in holder["missing"]) if not RAW_WORDS.search(g)]
            for x in holder.get("sources") or []:
                if isinstance(x, dict) and x.get("where"):
                    x["where"] = where(x["where"])
                if isinstance(x, dict) and x.get("label"):   # dates as people write them: "filed February 5, 2026"
                    x["label"] = re.sub(r"\b(\d{4})-(\d{2})-(\d{2})\b", lambda m: long_date(m.group(0)), str(x["label"]))
        for b in t.get("bots", []):
            if b.get("working"):
                w = fmt(b.pop("working"))
                if w:
                    b["working_f"] = w
                else:
                    b["long_pending"] = True
        rb = t.get("review_bot")
        if rb:
            if rb.get("assessment"):
                a_f = fmt(rb.pop("assessment"))
                if a_f:
                    rb["assessment_f"] = a_f
                else:
                    rb["assessment_pending"] = True
            for e in rb.get("exchange") or []:
                qs = [fmt(q) for q in e.pop("questions", None) or []]
                e["questions_f"] = [q for q in qs if q]
                for a in e.get("answers") or []:
                    r_f = fmt(a.pop("reply", ""))
                    if r_f:
                        a["reply_f"] = r_f
                e["answers"] = [a for a in e.get("answers") or [] if a.get("reply_f")]
                if len(e["questions_f"]) < len(qs) or not e["answers"] and qs:
                    e["pending"] = True
    # Nothing that contradicts the figures, the company's own account or another bot reaches the page (plain.fact_check)
    summary_held = hold_back(tests, os.path.join(ROOT, f))
    # The price test is worked out by the script, not the AI: its two numbers are said under the Valuation heading too
    t7 = ver.get("test7") or pack.get("test7") or {}
    if t7.get("price") and t7.get("conservative_value_per_share") and t7.get("result") in ("pass", "fail"):
        line = (f"The share price, {engine.usd(t7['price'])}, was {'at or below' if t7.get('price_at_or_below_value') else 'above'} "
                f"a conservative value of {engine.usd(t7['conservative_value_per_share'])} a share.")
        v = tests.get(TEST_KEYS[6])
        if v is None or not v.get("plain"):
            tests.setdefault(TEST_KEYS[6], dict(result=t7["result"])).update(plain=f"{t7['result'].capitalize()}. {line}", from_rule=True)
        elif v.get("plain") and not any(x in v["plain"] for x in (engine.usd(t7["price"]), f"{t7['price']:,.2f}")):
            first, _, rest = v["plain"].partition(" ")
            v["plain"] = f"{first} {line} {rest}".strip()
    # The overall summary: the write-up's own, else one made by rule. A review's headline always comes from the rule (Keep or
    # Sell, and whether the price allows buying more), since a review judges the business and the AI's headline may say
    # "passes every test" when the price test failed (critic 134); the AI's points and closer stay.
    kind = ver.get("kind") or r.get("kind")
    by_rule = summary_by_rule(tests, ver.get("result") or comb.get("overall"), ver.get("test7") or pack.get("test7"), kind)
    summary = (not summary_held and plain.get("summary")) or by_rule
    if kind == "review" and isinstance(summary, dict) and isinstance(by_rule, dict) and summary is not by_rule:
        summary = {**summary, "headline": by_rule["headline"]}
    # The researcher worked blind; a reader sees the real names, and no markdown
    readable = for_readers(dict(summaries=summaries, tests=tests, disagreements=comb.get("disagreements", []),
                                plain_summary=summary, review=r.get("review")), f, r, pack, name)
    readable = _pl.reader_tidy_all(readable)   # figures rounded the way people say them, terms of art in plain words
    name = out_name
    old = pack.get("figures_run_to") or {}   # told to the bots in the figures; a reader is told the same, at the top
    old_figures = (f"The figures here run only to fiscal {old['year']}, so they are a year or more old: the company's newest "
                   f"annual report ({old['form']} for the year ended {long_date(old['report_date'])}, filed {long_date(old['filed'])}) "
                   "could not be read for figures.") if old.get("year") else None
    RESEARCH_OUT[name] = dict(id=cid, date=ver["date"], file=f, models=[m for m in models if m], calibrated=ver.get("calibrated"),
                              plain_model=plain.get("model", ""), **({"old_figures": old_figures} if old_figures else {}), **readable)
    return name


# Why a verdict was run again, as the record has it, in words a visitor follows: the site's own tools are never named.
REASON_WORDS = [(r"\bthe 40-F reader and the company-website reader existed\b", "the site could read this company's Canadian annual report and its website"),
                (r"\bthe ([\w-]+) reader existed\b", "the site could read that kind of filing"),
                (r"\b(?:a |the )?(?:40-F|20-F|10-K|company-website|website|filing|annual-report) reader\b", "a way to read that kind of filing"),
                (r"\bannual-report text\b", "annual report to read"), (r"\bno annual report text\b", "no annual report to read"),
                (r"\b(?:evidence )?pack\b", "the figures"), (r"\bscripts?\b", "the calculations"), (r"\bprotocol\b", "rules"),
                (r"\bOwner chose\b", "The owner chose")]


def stop_cause(stop):
    """Why the newest research try stopped, as one of a few kinds a visitor can be told truthfully (critic 86): 'ai' (the free
    AI services were out of allowance or busy), 'filings' (the company's documents couldn't be read), 'setup' (something
    on the site's side, such as a choice of AI on the desk), or None when no reason was saved."""
    w = str((stop or {}).get("why", "")).lower()
    if not w:
        return None
    if re.search(r"429|quota|allowance|busy|rate limit|too many requests|out of|no ai answered|every free model|limit for the day|unavailable|timed? ?out", w):
        return "ai"
    if re.search(r"website documents|filing|annual report|evidence|companyfacts|edgar|sec\b|pack", w):
        return "filings"
    return "setup"


def stop_words(queue_why, stop):
    """The desk's line for research that stopped: the saved reason when there is one, never a guess that the AIs ran out."""
    cause = stop_cause(stop)
    if cause and cause != "ai" and "still running" not in queue_why:
        return f"The last try stopped for this reason: {str(stop['why'])[:600]}"
    return queue_why


def long_date(d):
    import datetime as _dt
    try:
        x = _dt.date.fromisoformat(str(d)[:10])
    except ValueError:
        return str(d)
    return f"{x.strftime('%B')} {x.day}, {x.year}"


def plain_reason(t):
    if not t:
        return t
    t = str(t)
    for p, w in REASON_WORDS:
        t = re.sub(p, w, t)
    return t


def hold_back(tests, path):
    """Leave out every statement the last fact check flagged (if its text is unchanged) and every one a rule proves wrong now
    (plain.claim_problems), and mark where something was left out. Returns True when the overall summary was flagged."""
    sys.path.insert(0, os.path.join(ROOT, "jobs"))
    import plain as _pl
    try:
        st = {x["id"]: x["text"] for x in _pl.statements(path)}
    except (OSError, ValueError):
        return False
    facts = _pl.facts_for(path)
    waiting = _pl.unchecked_ids(path) if _pl.check_state(path) == "unchecked" else set()
    if waiting is None:   # not fact-checked yet, and the check can't tell which lines: none of it is shown until it is
        for t in tests.values():
            for holder in [t] + t.get("bots", []) + ([t["review_bot"]] if t.get("review_bot") else []):
                if holder.get("plain") or holder.get("long") or holder.get("working_f"):
                    for x in ("plain", "long", "working_f", "long_pending", "one_liner"):
                        holder.pop(x, None)
                    holder["held"] = "unchecked"
        return True
    # A heading written again whose new lines still wait for their check shows its earlier, checked version meanwhile
    swapped = set()
    for who in ("buffett", "munger", "mechanical", "review"):
        try:
            prev = json.load(open(_pl.bot_file(path, who), encoding="utf-8")).get("previous") or {}
        except (OSError, ValueError):
            continue
        for k, pv in prev.items():
            ids = {i for i in waiting if i.startswith(f"{who}.{k}.")}
            t = tests.get(k)
            holder = t and (t.get("review_bot") if who == "review" else next((b for b in t.get("bots", []) if b.get("role") == who), None))
            if ids and holder is not None:
                ok = lambda x: not _pl.claim_problems(_pl.reader_tidy(f"{x.get('point', '')}: {x.get('detail', '')}"), facts)
                keep_long = [x for x in pv.get("long") or [] if ok(x)]   # a line a rule now proves wrong stays out of the old version too
                holder.update(plain=pv.get("tests") if not _pl.claim_problems(pv.get("tests") or "", facts) else None,
                              long=keep_long, missing=pv.get("gaps") or [])
                if len(keep_long) < len(pv.get("long") or []):
                    holder["held"] = True
                waiting = waiting - {i for i in st if i.startswith(f"{who}.{k}.")}
                swapped.add(f"{who}.{k}.")
    out = {k for k, v in _pl.held_back(path).items() if k in st and v.get("sha") == _pl._sha(st[k])}
    flagged = set(out)
    out |= waiting   # new or changed lines no AI has checked yet wait; what an AI checked is shown
    ai = set(out)
    out |= {k for k, t in st.items() if _pl.claim_problems(t, facts)}
    out = {k for k in out if not any(k.startswith(p) for p in swapped)}   # the new lines aren't shown, so their faults aren't either
    summary = False
    for sid in sorted(out, key=lambda x: -int(x.rsplit(".", 1)[1]) if ".long." in x else 0):
        bits = sid.split(".")
        who, k = bits[0], bits[1]
        if k == "summary":
            summary = True; continue
        t = tests.get(k)
        if not t:
            continue
        holder = t if who == "plain" else t.get("review_bot") if who == "review" else next((b for b in t.get("bots", []) if b.get("role") == who), None)
        if not holder:
            continue
        if bits[2] == "short":
            # A heading never loses its only explanation: first the same text with just the wrong sentences out (a rule
            # names them), else another bot's checked short text that made the same call, else nothing.
            keep = "" if sid in ai else _pl.without_wrong_sentences(holder.get("plain"), facts)
            if not keep and who == "plain":
                keep = next((b["plain"] for b in t.get("bots", []) if b.get("plain") and b.get("result") == t.get("result")
                             and f"{b.get('role')}.{k}.short" not in out), "")
            holder.pop("one_liner", None)   # the research one-liner often says the same thing
            if keep and len(re.split(r"(?<=[.?!])\s+", keep)) > 1:
                holder["plain"] = keep
            else:
                holder.pop("plain", None)
        else:
            i = int(bits[3])
            if 0 <= i < len(holder.get("long") or []):
                holder["long"] = holder["long"][:i] + holder["long"][i + 1:]
        # why it was left out, for the note under it: proven or flagged wrong (True), only waiting for its check, or both
        why = "waiting" if sid in waiting and sid not in flagged and not _pl.claim_problems(st[sid], facts) else True
        was = holder.get("held")
        holder["held"] = why if not was or was == why else "both"
    return summary


RAW_WORDS = re.compile(r"\b[a-z]+_[a-z0-9_]+\b|CIK\d{10}(-[A-Z.]{1,8})?|\.json\b|\.js\b")   # data names and file names: never for readers
LEFT_LABEL = [(r"\b(?:Peer|Competitor) \d+\b", "a competitor"), (r"\bInsider \d+\b", "an insider"),
              (r"\bLarge holder \d+\b", "a large holder")]


def for_readers(o, f, r, pack, name=None):
    """Real names back in every text (jobs/research.unblind) and no markdown. A label that cannot be mapped back
    becomes plain words ("a competitor", "a named term"), so no placeholder ever reaches the page."""
    sys.path.insert(0, os.path.join(ROOT, "jobs"))
    import research as _rs
    blinded = None
    bf = os.path.join(ROOT, os.path.dirname(f), re.sub(r"-pack\.json$", "-pack-blinded.json", r.get("pack_file") or ""))
    if r.get("pack_file") and os.path.exists(bf):
        try:
            blinded = json.load(open(bf))
        except (OSError, ValueError):
            blinded = None
    maps = _rs.unblind_map(pack, blinded, name or company_label(pack)) if pack else []
    maps += [(re.compile(p), w) for p, w in LEFT_LABEL] + [(_rs.PLACEHOLDER, "a named term")]
    return _rs.unblind(o, maps)


def company_label(pack):
    return ((pack or {}).get("company") or {}).get("name")


def bot_plain(f, who, k):
    """One bot's plain write-up of one heading, if written: plain, long, missing (as plain gaps) and sources."""
    pf = os.path.join(ROOT, re.sub(r"\.json$", f"-plain-{who}.json", f))
    if not os.path.exists(pf):
        return {}
    try:
        d = json.load(open(pf, encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out = {}
    prev = (d.get("previous") or {}).get(k)
    if prev and not (d.get("tests") or {}).get(k):   # being written again: the earlier, fact-checked version stays until then,
        sys.path.insert(0, os.path.join(ROOT, "jobs"))   # without any line a rule now proves wrong
        import plain as _pl
        facts = _pl.facts_for(os.path.join(ROOT, f))
        bad = lambda t: _pl.claim_problems(_pl.reader_tidy(t), facts)
        long = [x for x in prev.get("long") or [] if not bad(f"{x.get('point', '')}: {x.get('detail', '')}")]
        d = {**d, "tests": {k: None if bad(prev.get("tests") or "") else prev.get("tests")}, "long": {k: long}, "gaps": {k: prev.get("gaps")}}
        if len(long) < len(prev.get("long") or []):
            out["held"] = True
    for src, dst in (("tests", "plain"), ("long", "long"), ("gaps", "missing"), ("sources", "sources")):
        v = (d.get(src) or {}).get(k)
        if v:
            out[dst] = v
    return out


def review_assessments(rv):
    out = {}
    for rd in (rv or {}).get("rounds") or []:
        out.update(rd.get("assessments") or {})
    return out


def review_exchange(rv, tid):
    """Every question the Review Bot asked on one heading, and the answer it got, round by round."""
    out = []
    for rd in (rv or {}).get("rounds") or []:
        obs = [x for o in rd.get("objections") or [] if o.get("id") == tid for x in o.get("objections") or []]
        if not obs:
            continue
        ans = [a for a in rd.get("answers") or [] if a.get("id") == tid]
        out.append(dict(round=rd.get("round"), final=bool(rd.get("final")),
                        questions=[str(x.get("detail", "")) for x in obs],
                        answers=[dict(accepted=bool(a.get("accept")), reply=str(a.get("reply", ""))) for a in ans]))
    return out


NUMBER_NAMES = {
    "gross_margin_10y_avg": "Gross margin, 10-year average", "gross_margin_fall_from_10y_avg": "Gross margin, latest year against its 10-year average",
    "roe_10y_avg": "Return on equity, 10-year average", "roe_years_below_peer_median": "Years below competitors' median return",
    "owner_earnings_positive_share": "Share of years with positive owner earnings", "net_debt_in_years_of_owner_earnings": "Net debt, in years of owner earnings",
    "interest_cover": "Interest cover (operating profit / interest)", "cash_plus_1y_owner_earnings_covers_debt_due_2y": "Cash plus a year's owner earnings repays debt due in 2 years",
    "diluted_shares_change_3y": "Change in share count over 3 years", "operating_income_profitable_share": "Share of years with an operating profit",
    "worst_revenue_fall_from_peak": "Worst fall in sales from a peak", "turnaround": "A turnaround (recent losses)",
    "survives_severe_recession": "Survives a severe recession", "acquisition_over_10pct_assets_written_down_25pct": "A big acquisition written down",
    "losses_in_latest_5_years": "Loss years in the latest 5",
    "roa_10y_avg": "Return on assets, 10-year average", "roic_10y_median": "Return on invested capital, median year",
    "rote_10y_median": "Return on tangible equity, median year", "years_below_peer_median": "Years below competitors' median return",
    "cash_conversion_5y": "Owner earnings as a share of profit, 5 years", "stock_pay_share_of_owner_earnings_5y": "Stock-based pay against owner earnings",
    "payouts_share_funded_by_debt": "Buybacks and dividends paid with new debt", "ceo_pay_rose_while_returns_fell_by_a_quarter": "CEO pay rose while returns fell",
    "bad_result_years": "Bad years to explain", "insider_selling_while_company_buys_back": "Officers selling while the company buys back",
    "operating_margin_10y_avg": "Operating margin, 10-year average", "operating_income_trend": "Operating profit, latest 3 years against first 3",
    "revenue_growth_10y": "Sales growth a year", "peer_median_operating_income_negative_in_any_year": "Competitors' median ever made a loss",
    "roic_years_at_or_above_peer_median": "Years return on capital beat competitors' median",
    "operating_margin_fall_from_10y_avg": "Operating margin, latest year against its 10-year average",
}
PCT_WORDS = ("margin", "roe", "rote", "roic", "roa", "share", "trend", "growth", "fall", "conversion", "change", "return")


def _plain_metric(m):
    base = m.split(" (")[0]
    if base in NUMBER_NAMES:
        return NUMBER_NAMES[base]
    inner = re.search(r"\(([^)]*)\)", m)
    if inner and not re.search(r"step|section|1c|protocol|context", inner.group(1), re.I):
        t = inner.group(1)
    else:
        t = base.replace("_", " ").replace("10y", "10-year").replace("5y", "5-year").replace("2y", "2-year").replace("24m", "24 months")
    return t[:1].upper() + t[1:]


def _fmt(metric, v):
    if v is None:
        return "can't be worked out"
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, (int, float)):
        if any(w in metric.lower() for w in PCT_WORDS) and not re.search(r"years?_|_years", metric.split(" (")[0]) and abs(v) < 50:
            return f"{v * 100:.1f}%"
        if abs(v) >= 1e6:
            return f"${v / 1e9:.2f} billion" if abs(v) >= 1e9 else f"${v / 1e6:.0f} million"
        return f"{v:,.2f}".rstrip("0").rstrip(".") if isinstance(v, float) else f"{v:,}"
    if isinstance(v, list):
        return "none" if not v else "; ".join(str(x.get("year", "")) + " " + str(x.get("what", "")) if isinstance(x, dict) else str(x) for x in v)[:300]
    return str(v)[:200]


# Measures where a lower figure is the better one: the competitors' best quarter is then their lowest (p25), not p75
LOWER_BETTER = {"gross_margin_fall_from_10y_avg", "operating_margin_fall_from_10y_avg", "net_debt_in_years_of_owner_earnings",
                "worst_revenue_fall_from_peak", "years_below_peer_median", "roe_years_below_peer_median", "diluted_shares_change_3y",
                "stock_pay_share_of_owner_earnings_5y", "payouts_share_funded_by_debt", "losses_in_latest_5_years"}
# Stored as a fall (average minus latest), shown as the change a reader expects: a margin that rose shows a plus
AS_CHANGE = {"gross_margin_fall_from_10y_avg", "operating_margin_fall_from_10y_avg"}


def _points(v):
    return f"{-v * 100:+.1f} points".replace("-", "−")


_CMP = {"<=": "at most", ">=": "at least", "<": "under", ">": "over", "==": "is"}
_PEER = {"peer_p75": "the competitors' top quarter", "peer_median": "the competitors' median", "peer_p25": "the competitors' bottom quarter"}


RULE_SAID = {   # rules whose stored wording names internal steps or file formats
    "bad_result_years": "If there was a bad year, management must name the cause of the worst one",
    "ceo_pay_vs_roe": "Read from the pay table in the yearly proxy statement (the filings' figures start in 2023)",
    "insider_selling_while_company_buys_back": "No heavy selling: officers and directors together selling over 1% of the shares on the "
                                               "open market in 24 months while the company buys back stock",
    "survives_severe_recession": "Yes if net debt is at most 3 years of owner earnings, interest is covered 3 times with operating "
                                 "income halved, and cash plus 2 years of reduced owner earnings repays all debt due within 2 years",
}


def rule_words(metric, rule):
    """The pass mark of one measure in plain words, so a Fail always shows the limit it missed:
    'value <= 0.10 unless an acquisition explains it' -> 'At most 10.0%, unless an acquisition explains it'."""
    r = str(rule or "").strip()
    base = metric.split(" (")[0]
    if not r:
        return None
    if r.lower().startswith("not meaningful"):
        return "Not used for this company: " + r.split(":", 1)[-1].strip().split(";")[0].strip()
    if r.lower().startswith("context"):
        rest = re.sub(r"^context( only| for [^:;]*)?[:;]?\s*", "", r, flags=re.I)
        return "Background, not a pass mark" + (": " + __import__("plain").lay_words(rest) if rest else "")   # "Test 5 (step 4)" never reaches a reader
    if base in AS_CHANGE:
        return "A fall no bigger than the competitors' median fall"
    if base in RULE_SAID:
        return RULE_SAID[base]
    r = re.sub(r"^step \d+:\s*", "", r, flags=re.I)

    def cmp(m):
        op, x = m.group(1), m.group(2)
        if x in _PEER:
            return f"{_CMP[op]} {_PEER[x]}"
        if x in ("true", "false"):
            return "yes" if x == "true" else "no"
        if x == "[]":
            return "none"
        return f"{_CMP[op]} {_fmt(metric, float(x) if '.' in x else int(x))}"
    r = re.sub(r"\bvalue\s*(<=|>=|==|<|>)\s*(peer_p75|peer_median|peer_p25|true|false|\[\]|-?\d+(?:\.\d+)?)", cmp, r)
    r = re.sub(r"\bbelow (peer_p75|peer_median|peer_p25)", lambda m: "below " + _PEER[m.group(1)], r)
    r = r.replace(" AND ", " and ").replace("survives_severe_recession == true", "it survives a severe recession")
    r = re.sub(r"\s*\((owner's rule|TRI working rule|TRI working threshold|step 1 passes on [^)]*)\)", "", r)
    return r[:1].upper() + r[1:]


def price_rows(t7):
    """The price test's own numbers, in the same table as the other headings (it has no competitors' figure rows)."""
    if not t7 or t7.get("result") not in ("pass", "fail"):
        return []
    usd = lambda x: f"${x:,.2f}"
    out = []
    if t7.get("price") and t7.get("conservative_value_per_share"):
        out.append(dict(name="Share price against a conservative value a share", value=usd(t7["price"]), peer_median=None, peer_top=None,
                        rule=f"at or below {usd(t7['conservative_value_per_share'])}", met=bool(t7.get("price_at_or_below_value")), context=False))
    if t7.get("price_multiple"):
        out.append(dict(name="Price as a multiple of a year's owner earnings a share", value=f"{t7['price_multiple']:.1f} times", peer_median=None,
                        peer_top=f"{t7['peer_multiple_p25']:.1f} times" if t7.get("peer_multiple_p25") else None,
                        rule="at or below the cheapest quarter of comparable companies", met=bool(t7.get("multiple_at_or_below_peer_p25")), context=False))
    if t7.get("growth_used") is not None:
        out.append(dict(name="Yearly growth assumed for ten years", value=f"{t7['growth_used'] * 100:.1f}%",
                        peer_median=f"{t7['growth_peer_median'] * 100:.1f}%" if t7.get("growth_peer_median") is not None else None, peer_top=None,
                        rule="the lower of the company's own growth and its competitors' median", met=None, context=True))
    if t7.get("discount_rate"):
        out.append(dict(name="Discount rate (ten-year U.S. Treasury yield)", value=f"{t7['discount_rate'] * 100:.1f}%", peer_median=None, peer_top=None,
                        rule="the yield on the judging date", met=None, context=True))
    return out


def numbers_table(pack, n):
    """The script's figure rows for one test in plain words: the company's value, the competitors' median and best quarter
    (the top quarter where higher is better, the bottom one where lower is better), and whether the rule is met. Rows that
    are context only are shown as context."""
    out = []
    figs = pack.get("figures") or []
    # "10-year" names the longest window; a company with fewer years of figures is averaged over the years it has
    hist = (pack.get("history") or {}).get("revenue") or {}
    yrs = min(10, int(pack.get("years_of_history") or len(hist) or 0))
    # Older packs counted years with no return on invested capital as years compared; with none to compare there is no count
    no_roic = any(str(r.get("metric", "")).startswith("roic_10y_median") and r.get("value") is None for r in figs)
    for r in figs:
        if r.get("test") != n:
            continue
        m = str(r.get("metric", ""))
        base = m.split(" (")[0]
        if base == "roic_years_at_or_above_peer_median" and no_roic:
            r = dict(r, value=None)
        f = (lambda v: _points(v)) if base in AS_CHANGE else (lambda v: _fmt(m, v))
        lower = base in LOWER_BETTER or re.match(r"(net cash, or )?value <=", str(r.get("rule") or ""))
        best = r.get("peer_p25") if lower else r.get("peer_p75")
        out.append(dict(name=_plain_metric(m).replace("10-year", f"{yrs}-year") if 0 < yrs < 10 else _plain_metric(m), value=f(r["value"]) if r.get("value") is not None and base in AS_CHANGE else _fmt(m, r.get("value")),
                        peer_median=f(r["peer_median"]) if r.get("peer_median") is not None else None,
                        peer_top=f(best) if best is not None else None,
                        rule=rule_words(m, r.get("rule")),
                        peers=r.get("peer_n"), met=r.get("met"), context="context" in str(r.get("rule", "")).lower() and r.get("met") is None))
    return out


def signed(x):
    return f"{x:+.1%}".replace("-", "−")   # a real minus sign, as everywhere else on the site


def corrections_to(evs, seq):
    """What I later put right about one entry (owner desk, "Put something right"), oldest first."""
    return [dict(date=e.get("recorded") or e["date"], text=e["reason"]) for e in evs
            if e["type"] == "correction" and e.get("target_seq") == seq and not e.get("adds") and not e.get("topic")]


def mistake_log(evs, res):
    """The Mistakes page: every sale the Warren–Charlie Portfolio chose to make, with my post-mortem once it is written.
    One entry per sale, so a company sold twice is listed twice. A post-mortem names its sale (sale_date); one from
    before that was asked for goes with the latest sale up to its own date."""
    out = []
    first_pick = {}
    for e in evs:   # shares received in a deal have no page of their own: their story is on the first company's page
        if e["type"] == "draw":
            first_pick[e["id"]] = e["id"]
        elif e["type"] == "corporate" and e.get("new_id"):
            first_pick.setdefault(e["new_id"], first_pick.get(e["id"], e["id"]))
    for pos in res["portfolios"]["wc"]["positions"]:
        x = pos["exit"]
        if x and x["rule"] in ("X1", "X2", "X3", "X4"):
            text = f"Sold because {ledger.RULE_WORDS[x['rule']]}."
            if pos["ret"] is not None:
                text += f" It returned {signed(pos['ret'])}" + (f", against {signed(pos['bret'])} for the S&P 500 over the same time." if pos["bret"] is not None else ".")
            out.append(dict(date=x["date"], id=pos["id"], open=first_pick.get(pos["id"], pos["id"]), ticker=pos["ticker"], name=display_name(pos["name"]),
                            bought=pos["date"], kind="exit", text=text, notes=[]))
    for e in evs:
        if e["type"] != "post_mortem":
            continue
        mine = [m for m in out if m["id"] == e["id"] and (m["date"] == e["sale_date"] if e.get("sale_date") else m["date"] <= e["date"])]
        if mine:
            m = max(mine, key=lambda m: m["date"])
        else:
            m = dict(date=e["date"], id=e["id"], open=first_pick.get(e["id"], e["id"]), kind="exit", text="", notes=[], **{
                k: res["companies"].get(e["id"], {}).get(k) or e["id"] for k in ("ticker", "name")})
            out.append(m)
        m["kind"] = "post-mortem"
        m["notes"].append(dict(date=e["date"], seq=e.get("seq"), lesson=e["lesson"], text=e["text"], corrections=corrections_to(evs, e.get("seq")),
                               **({"drafted_with_ai": True} if e.get("drafted_with_ai") else {})))
    return out


def make_stats(picks, evs, res):
    """Pass/Fail by test and sector, owner overrides, AI agreement, mistakes."""
    decided = [p for p in picks if p["decision"] in ("pass", "fail")]
    by_test = {k: {"pass": 0, "fail": 0} for k in TEST_KEYS}
    fatal = {k: 0 for k in TEST_KEYS}   # tests that failed in companies that failed
    for p in decided:
        for k, (r, _) in p["criteria"].items():
            by_test[k][r] = by_test[k].get(r, 0) + 1
            if p["decision"] == "fail" and r == "fail":
                fatal[k] += 1
    alone = {k: 0 for k in TEST_KEYS}   # rejects where this was the one test that failed
    for p in decided:
        failed = [k for k, (r, _) in p["criteria"].items() if r == "fail"]
        if p["decision"] == "fail" and len(failed) == 1:
            alone[failed[0]] += 1
    sectors = {}
    for p in decided:
        s = sectors.setdefault(p.get("sector") or "Unknown", {"pass": 0, "fail": 0})
        s[p["decision"]] += 1
    decisions = [e for e in evs if e["type"] == "owner_decision"]
    verdicts = [e for e in evs if e["type"] == "ai_verdict"]
    agree = {}
    for v in verdicts:
        for k, t in v["tests"].items():
            votes = t.get("votes")
            if votes:
                a = agree.setdefault(k, [0, 0])
                a[0] += len(set(votes)) == 1
                a[1] += 1
    mistakes = mistake_log(evs, res)
    # Rejections that would have beaten the market (the ones that got away), shown honestly
    got_away, rejects = [], dict(beat=0, trailed=0, trailed_10=0)
    for p in decided:
        rpos = next((x for x in res["portfolios"]["random"]["positions"] if x["id"] == p["id"]), None)
        if p["decision"] == "fail" and rpos and rpos["ret"] is not None and rpos["bret"] is not None:
            gap = rpos["ret"] - rpos["bret"]
            rejects["beat"] += gap > 0
            rejects["trailed"] += gap < 0
            rejects["trailed_10"] += gap < -0.10
        if p["decision"] == "fail" and rpos and rpos["ret"] is not None and rpos["bret"] is not None and rpos["ret"] - rpos["bret"] > 0.10:
            got_away.append(dict(id=p["id"], ticker=p["ticker"], ret=rpos["ret"], bret=rpos["bret"],
                                 failed=[k for k, (r, _) in p["criteria"].items() if r == "fail"]))
    override_list = []
    for d in decisions:
        if not d.get("accepts_ai"):
            v = ai_basis(evs, d["id"], d)   # the verdict this decision answered
            if not v:                       # decided with no AI verdict on record: nothing was overridden
                continue
            pk = next((p for p in picks if p["id"] == d["id"]), {})
            rpos = next((x for x in res["portfolios"]["random"]["positions"] if x["id"] == d["id"]), None)
            override_list.append(dict(date=d["date"], id=d["id"], ticker=pk.get("ticker"), ai=v["result"], owner=d["decision"],
                                      tests=d.get("tests_overridden", []), reason=d["reason"], commentary=d.get("commentary", ""), flag=agreement(v, d),
                                      later=(rpos["ret"] - rpos["bret"]) if rpos and rpos["ret"] is not None and rpos["bret"] is not None else None))
    flags = {k: sum(1 for p in picks if p.get("agreement") == k) for k in ("agreed", "tests_differ", "overridden", "awaiting", "owner_only")}
    return dict(flags=flags, override_list=override_list, decided=len(decided), passes=sum(p["decision"] == "pass" for p in decided), by_test=by_test, fatal=fatal, alone=alone,
                sectors=dict(sorted(sectors.items(), key=lambda x: -(x[1]["pass"] + x[1]["fail"]))),
                overrides=len(override_list), with_ai=sum(1 for d in decisions if ai_basis(evs, d["id"], d)), decisions=len(decisions),
                agreement={k: round(a[0] / a[1], 3) for k, a in agree.items() if a[1]},
                mistakes=sorted(mistakes, key=lambda m: m["date"], reverse=True), got_away=got_away, rejects=rejects)


def chart_rows(rows, starts=()):
    """The chart doesn't need every recorded day across decades: the last 120 days in full, then Fridays and days new
    money came in back to two years, then one row per month. The values CSV keeps every row. starts: the day each
    portfolio began, kept in both, so the page can compare them from the same day."""
    if len(rows) < 400:
        return rows
    end = dt.date.fromisoformat(rows[-1]["d"])
    out, prev_dep = [], None
    for i, r in enumerate(rows):
        d = dt.date.fromisoformat(r["d"])
        age = (end - d).days
        month_end = i + 1 == len(rows) or rows[i + 1]["d"][:7] != r["d"][:7]
        keep = (i == 0 or r["d"] in starts or age <= 120 or month_end
                or (age <= 730 and (d.weekday() == 4 or r["dep"] != prev_dep)))
        if keep:
            out.append(r)
        prev_dep = r["dep"]
    return out


def last_close(sample, as_of):
    """The newest market close the values use (SPY's last row on or before as_of), so the site can say which close."""
    f = os.path.join(ROOT, "data", "sample" if sample else "", "prices", "SPY.csv")
    try:
        ds = [l.split(",")[0] for l in open(f).read().split("\n")[1:] if l[:4].isdigit() and l.split(",")[0] <= as_of]
        return ds[-1] if ds else None
    except OSError:
        return None


def bench_close(sample, as_of):
    """SPY's and RSP's own price at that close, so the page can move both indexes by a newer trade, as it does the holdings."""
    day, out = last_close(sample, as_of), {}
    for t in ("SPY", "RSP"):
        try:
            with open(os.path.join(ROOT, "data", "sample" if sample else "", "prices", t + ".csv")) as f:
                out[t] = next((float(r["close"]) for r in csv.DictReader(f) if r["date"] == day and r.get("close")), None)
        except OSError:
            out[t] = None
    return out


def display_name(n):
    """'NioCorp Developments Ltd. - Common Stock' -> 'NioCorp Developments Ltd.' (the record keeps the listed name)."""
    if not n:
        return n
    out = re.sub(r"\s+-\s+(Class\s+\w+\s+)?(Common|Ordinary|Subordinate|American Depositary|Voting|Capital)\b.*$", "", n, flags=re.I).strip()
    # NYSE lists the share type without a dash: 'Hubbell Inc Common Stock', 'Bio-Rad Laboratories, Inc. Class B  Common Stock'
    out = re.sub(r"(?<=[\w.)])\s*(Class\s+[A-Z]\s+)?\b(Common|Ordinary)\s+(Stock|Shares?)(\s+New|\s*\([^)]*\)|,.*)?$", "", out, flags=re.I).strip()
    # foreign companies' receipts and partnerships' units: 'Vodafone Group Plc - American Depositary Shares each representing
    # ten Ordinary Shares', 'Energy Transfer LP Common Units', 'VOC Energy Trust Units of Beneficial Interest'
    out = re.sub(r"(\s+-)?(\s+(Un)?spon\w*)?\s+((American|Global)\s+Deposit[ao]ry\s+(Shares?|Receipts?)|ADSs?\b|ADRs?\b|Sponsored\s+ADR|"
                 r"(Common|Depositary|Limited\s+Partnership|Class\s+[A-Z])\s+Units?\b|(Series\s+\w+\s+)?Operating\s+Partnership\s+Units|Class\s+[A-Z]\s+Depositary\s+Receipts|\(each\s+representing|Units\s+of\s+Beneficial|Beneficial\s+Unit).*$", "", out, flags=re.I).strip()
    return out or n


def price_source(evs, cid, rnd):
    """Who supplied the entry price, from the buy entry itself ('Tiingo close, the first close after the draw' -> 'Tiingo');
    the page shows the close's date beside it."""
    buy = next((x for x in evs if x["type"] == "buy" and x.get("id") == cid and x.get("portfolio") == "random"
                and (not rnd or x["date"] == rnd["date"])), None)
    who = re.split(r"\s+close\b", str((buy or {}).get("source") or ""), maxsplit=1)[0].strip()
    return who or "not recorded"


# Nasdaq's tiers (Global Select, Global, Capital) are one exchange: the page names the exchange, not the tier
US_EXCHANGES = (("GLOBAL SELECT", "Nasdaq"), ("GLOBAL MARKET", "Nasdaq"), ("CAPITAL MARKET", "Nasdaq"),
                ("NYSE AMERICAN", "NYSE American"), ("NYSE MKT", "NYSE American"), ("NYSE ARCA", "NYSE Arca"), ("NASDAQ", "Nasdaq"),
                ("NEW YORK STOCK EXCHANGE", "NYSE"), ("NYSE", "NYSE"), ("CBOE", "Cboe BZX"), ("BATS", "Cboe BZX"), ("IEX", "IEX"),
                ("TXSE", "Texas Stock Exchange"), ("TEXAS STOCK EXCHANGE", "Texas Stock Exchange"))


def us_exchange_name(x):
    """One name for each U.S. exchange, whichever source spelled it ('NASDAQ NMS - GLOBAL MARKET', 'Nasdaq', 'TXSE'); None if x is not a U.S. one."""
    u = (x or "").upper()
    return next((name for key, name in US_EXCHANGES if key in u), None)


def display_exchange(x, home=None):
    """The U.S. exchange in one clean spelling. Every drawn stock is U.S.-listed, so a record that holds only a home
    exchange abroad (Toronto, say) says that it is U.S.-listed and names the home exchange as such."""
    if not x and not home:
        return x
    us = us_exchange_name(x)
    if us:
        return us
    abroad = home or x
    return "U.S.-listed · home exchange " + (abroad.title() if abroad.isupper() else abroad)


DRAND_GENESIS, DRAND_PERIOD = 1692803367, 3   # drand quicknet: round r is published at genesis + (r - 1) * period


def write_ledger_view(evs, out, sample, head, site):
    """site/data/ledger/: each log file as it is (.jsonl, for download and checking) and as a small script
    (.js, so the viewer also works from the offline archive), plus an index. The viewer loads one file at a
    time, so the page stays quick however long the record grows."""
    ldir = os.path.join(out, "ledger")
    shutil.rmtree(ldir, ignore_errors=True)
    os.makedirs(ldir, exist_ok=True)
    srcs = ledger.files(ROOT, sample)
    idx = []
    for f in srcs:
        rows = [json.loads(l) for l in open(f, encoding="utf-8").read().split("\n") if l.strip()]
        name = os.path.basename(f)
        text = "".join(ledger.canon(r) + "\n" for r in rows)
        open(os.path.join(ldir, name), "w", encoding="utf-8").write(text)
        open(os.path.join(ldir, name[:-6] + ".js"), "w", encoding="utf-8").write(
            "(window.TRI_LEDGER=window.TRI_LEDGER||{})[" + json.dumps(name) + "]=" + json.dumps(rows, separators=(",", ":"), ensure_ascii=False) + ";\n")
        k = ledger.log_key(f) or (0, 1)
        types = {}
        for r in rows:
            types[r["type"]] = types.get(r["type"], 0) + 1
        idx.append(dict(file=name, year=k[0], part=k[1], events=len(rows), first_seq=rows[0]["seq"] if rows else None, last_seq=rows[-1]["seq"] if rows else None,
                        first_prev=rows[0]["prev"] if rows else None, head=rows[-1]["hash"] if rows else None, bytes=len(text.encode()),
                        sha256=hashlib.sha256(text.encode()).hexdigest(), types=types))
    names = {p["id"]: dict(ticker=p.get("ticker"), name=p.get("name")) for p in site.get("picks", [])}
    fmt = os.path.join(ROOT, "events", "FORMAT.md")
    fmt_text = open(fmt, encoding="utf-8").read() if os.path.exists(fmt) else ""
    # The whole record as one self-contained page for anyone to download (the master copy stays private).
    # Its lines are the stored lines; they are checked against the chain before the page is written.
    import record_html
    if fmt_text:   # how the record is kept, written up, travels with every copy of the site
        open(os.path.join(ldir, "format.html"), "w", encoding="utf-8").write(record_html.format_page(fmt_text))
    lines = [l for f in srcs for l in open(f, encoding="utf-8").read().split("\n") if l.strip()]
    chk = [json.loads(l) for l in lines]
    if [e["hash"] for e in chk] != [e["hash"] for e in evs] or (lines and ledger.ev_hash(chk[-1]) != head):
        sys.exit("Build stopped: the public record page would not match the ledger.")
    stamp = None
    if not sample:   # the newest stamped head (a Bitcoin-confirmed one if there is one), so a copy can be held against it
        import stamp as _st, base64
        sts = [x for x in _st.status(test=ledger.mode(ROOT) == "staging") if x["seq"] < len(chk)]
        best = ([x for x in sts if x["bitcoin"]] or sts)[-1:]
        for x in best:
            pt, po = os.path.join(ROOT, x["dir"], x["text"]), os.path.join(ROOT, x["dir"], x["proof"])
            if os.path.exists(pt) and os.path.exists(po):
                txt = open(pt, encoding="utf-8").read()
                m = re.search(r"hash ([0-9a-f]{64})", txt)
                if m:
                    stamp = dict(seq=x["seq"], hash=m[1], text=txt, ots_b64=base64.b64encode(open(po, "rb").read()).decode(), bitcoin=x["bitcoin"], file=x["text"], save_as=x["save_as"], block_time=x["block_time"])
                    if chk[x["seq"]]["hash"] != m[1]:
                        sys.exit(f"Build stopped: entry {x['seq']} does not match its Bitcoin stamp.")
    page = record_html.make(lines, head, dt.date.today().isoformat(), "sample" if sample else ledger.mode(ROOT), names, fmt_text, stamp)
    open(os.path.join(ldir, "tri-record.html"), "w", encoding="utf-8").write(page)
    record = dict(file="data/ledger/tri-record.html", sha256=hashlib.sha256(page.encode()).hexdigest(), bytes=len(page.encode()), events=len(lines), head=head,
                  stamped=dict(seq=stamp["seq"], hash=stamp["hash"], bitcoin=stamp["bitcoin"]) if stamp else None)
    view = dict(files=idx, events=len(evs), head=head, mode="sample" if sample else ledger.mode(ROOT), schema=ledger.SCHEMA_VERSION,
                part_bytes=ledger.PART_BYTES, companies=names, record=record)
    open(os.path.join(ldir, "index.json"), "w").write(json.dumps(view, separators=(",", ":"), ensure_ascii=False))
    open(os.path.join(ldir, "index.js"), "w").write("window.TRI_LEDGER_INDEX=" + json.dumps(view, separators=(",", ":"), ensure_ascii=False) + ";\n")


def save_name(what, when, ext):
    """TRI-record_2026-12-22_1427-UTC.html: what the file is and the date and time (UTC) of the version inside."""
    m = re.match(r"(\d{4}-\d\d-\d\d)T(\d\d):(\d\d)", when)
    return f"TRI-{what}_" + (f"{m[1]}_{m[2]}{m[3]}-UTC" if m else re.sub(r"[^0-9A-Za-z-]+", "-", when).strip("-")) + ext


def write_download_names(out):
    """site/data/downloads.js: the name each changing file is saved under (site/js/downloads.js, vercel.json). The time is
    when this exact version was first built: a rebuild that makes the same bytes keeps the time from downloads.json."""
    pf = dict(random="random", wc="warren-charlie")
    what = {"ledger/tri-record.html": "record", "ledger.jsonl": "record-all-entries", "ledger/index.json": "record-file-list", "site.json": "site-data"}
    what.update({f"trades-{k}.csv": f"{n}-portfolio-trades" for k, n in pf.items()})
    what.update({f"values-{k}.csv": f"{n}-portfolio-daily-values" for k, n in pf.items()})
    what.update({"ledger/" + os.path.basename(f): "record-year-" + os.path.basename(f)[:-6] for f in glob.glob(os.path.join(out, "ledger", "*.jsonl"))})
    known = os.path.join(out, "downloads.json")
    try:
        old = json.load(open(known))
    except (OSError, ValueError):
        old = {}
    now, new = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%MZ"), {}
    for f in sorted(what):
        sha = hashlib.sha256(open(os.path.join(out, f), "rb").read()).hexdigest()
        o = old.get(f) or {}
        new[f] = dict(sha256=sha, made=o["made"] if o.get("sha256") == sha else now)
    json.dump(new, open(known, "w"), indent=1)
    names = {"data/" + f: save_name(what[f], x["made"], os.path.splitext(f)[1]) for f, x in new.items()}
    open(os.path.join(out, "downloads.js"), "w").write("window.TRI_DOWNLOADS=" + json.dumps(names, indent=1) + ";\n")


def write_draw(evs, out, sample):
    """site/data/draw.js for the live-draw view: the list the open request (or the latest draw) uses,
    copied to site/data/universe/<sha16>.txt, and what the page needs to show and replay it."""
    udir = os.path.join(out, "universe")
    shutil.rmtree(udir, ignore_errors=True)
    os.makedirs(udir, exist_ok=True)
    unis = {e["seq"]: e for e in evs if e["type"] == "universe"}
    def uview(seq, gz=False):
        """gz: older draws' lists are served gzipped (about a quarter of the size; the page unzips them), so
        every draw stays viewable for decades without the site growing much."""
        u = unis.get(seq)
        if not u:
            return None
        src = os.path.join(ROOT, u.get("file", ""))
        v = dict(seq=seq, count=u["count"], source=u["source"], sha256=u["file_sha256"], fetched_at=u.get("fetched_at"), live=bool(u.get("live")),
                 created={k: x.get("created") for k, x in (u.get("sources") or {}).items() if x.get("created")}, rule=u.get("rule"))
        if u.get("file") and os.path.exists(src):
            name = u["file_sha256"][:16] + ".txt"
            if gz:
                import gzip
                if not os.path.exists(os.path.join(udir, name)):
                    with open(src, "rb") as fi, gzip.GzipFile(os.path.join(udir, name + ".gz"), "wb", mtime=0) as fo:
                        fo.write(fi.read())
                    v["file"], v["gz"] = "data/universe/" + name + ".gz", True
                else:
                    v["file"] = "data/universe/" + name
            else:
                shutil.copy(src, os.path.join(udir, name))
                v["file"] = "data/universe/" + name
        if v.get("file"):
            v["save_as"] = save_name("stock-list", v["fetched_at"] or u["date"], ".txt.gz" if v.get("gz") else ".txt")
        # The exchange's original files the list was built from, served by the site (the repo is private)
        for k, x in (u.get("sources") or {}).items():
            g = os.path.join(ROOT, "data", "universe", "sources", os.path.basename(x.get("kept_as", "")))
            if x.get("kept_as") and os.path.exists(g):
                os.makedirs(os.path.join(udir, "sources"), exist_ok=True)
                shutil.copy(g, os.path.join(udir, "sources", os.path.basename(g)))
                v.setdefault("originals", []).append(dict(name=k, file="data/universe/sources/" + os.path.basename(g), sha256=x["sha256"]))
        return v
    req = None
    for e in evs:
        if e["type"] == "draw_request":
            req = e
        elif e["type"] in ("draw", "draw_void") and req and e["seq"] > req["seq"]:
            req = None
    draws = [e for e in evs if e["type"] == "draw" and (e.get("seed") or {}).get("round")]   # drand draws only; test entries have none
    last = draws[-1] if draws else None
    d = dict(sample=sample, open=None, last=None, unchecked=sum(1 for e in evs if e["type"] == "draw" and not (e.get("seed") or {}).get("round")))
    if req:
        d["open"] = dict(seq=req["seq"], requested_at=req["requested_at"], round=req["round"],
                         round_at=dt.datetime.fromtimestamp(DRAND_GENESIS + (req["round"] - 1) * DRAND_PERIOD, dt.timezone.utc).isoformat().replace("+00:00", "Z"),
                         universe=uview(req.get("universe_seq")) or (uview(max(unis)) if unis else None))
    def dview(e, gz=False):
        sd = e.get("seed") or {}
        return dict(seq=e["seq"], date=e["date"], id=e["id"], ticker=e["ticker"], name=e["name"], request_seq=e.get("request_seq"),
                    index=sd.get("index"), n=sd.get("n"), round=sd.get("round"), randomness=sd.get("randomness"), digest=sd.get("digest"),
                    signature_checked=sd.get("signature_checked"), universe=uview(sd.get("universe_seq"), gz))
    if last:
        d["last"] = dview(last)
    # Every draw on the record, newest first, so any one can be looked up and replayed (by entry, date, ticker or round)
    d["draws"] = [d["last"]] + [dview(e, gz=True) for e in reversed(draws[:-1])] if last else []
    open(os.path.join(out, "draw.js"), "w").write("window.TRI_DRAW=" + json.dumps(d, separators=(",", ":"), ensure_ascii=False) + ";\n")


def replaced_verdicts(evs, cid, base):
    """Every earlier entry verdict this one replaced, oldest first, each with the reason it was replaced (the
    reason given for the run that came after it), so no re-run is shown without its why."""
    # only verdicts on the same draw: one from an earlier draw of a company drawn again answered that draw (M1)
    drawn = max((e["seq"] for e in evs if e["type"] == "draw" and e["id"] == cid and e["seq"] < base.get("seq", -1)), default=-1)
    vs = sorted((v for v in evs if v["type"] == "ai_verdict" and v["id"] == cid and v.get("kind", "entry") == "entry"
                 and drawn < v["seq"] <= base.get("seq", -1)), key=lambda v: v["seq"])
    return [dict(date=v["date"], result=v.get("result"), model=v.get("model"), protocol=v.get("protocol"), why=plain_reason(vs[i + 1].get("rerun_reason")))
            for i, v in enumerate(vs[:-1])]


def card_lines(ver):
    """The line under each test on a company card: the plain-words retelling's first sentence after Pass/Fail.
    The research one-liner is the fallback only when no plain version exists and it has no inside words."""
    sys.path.insert(0, os.path.join(ROOT, "jobs"))
    import plain as _plain
    pf = os.path.join(ROOT, re.sub(r"\.json$", "-plain.json", ver.get("file") or "")) if ver.get("file") else ""
    tests = (json.load(open(pf, encoding="utf-8")).get("tests") or {}) if pf and os.path.exists(pf) else {}
    out = {}
    held = set()
    if pf and os.path.exists(pf):   # a line the fact check flagged, or a rule proves wrong, is not shown here either
        src = os.path.join(ROOT, ver["file"])
        try:
            now = {x["id"]: x["text"] for x in _plain.statements(src)}
            held = {k for k, v in _plain.held_back(src).items() if k in now and v.get("sha") == _plain._sha(now[k])}
            if _plain.check_state(src) == "unchecked":
                waiting = _plain.unchecked_ids(src)
                held |= ({f"plain.{k}.short" for k in TEST_KEYS} | {"unchecked"}) if waiting is None else waiting
        except (OSError, ValueError):
            now = {}
        facts = _plain.facts_for(src)
    for k, t in (ver.get("tests") or {}).items():
        txt = "" if f"plain.{k}.short" in held else (tests.get(k) or "")
        sents = re.split(r"(?<=[.?!])\s+", txt.strip())
        line = next((x for x in sents[1:] if x), "") if sents and re.match(r"^\W*(pass|fail)\b", sents[0], re.I) else (sents[0] if sents else "")
        if pf and os.path.exists(pf) and _plain.claim_problems(txt, facts):   # proven wrong: only its true sentences, never the one-liner
            held.add(f"plain.{k}.short")
            sents = re.split(r"(?<=[.?!])\s+", _plain.without_wrong_sentences(txt, facts))
            line = next((x for x in sents[1:] if x), "") if sents and re.match(r"^\W*(pass|fail)\b", sents[0], re.I) else ""
        if not line and "unchecked" not in held and f"plain.{k}.short" not in held:
            raw = t.get("one_liner", "")
            line = "" if any(re.search(p, raw, re.I) for p in _plain.JARGON + _plain.INTERNALS) or (pf and os.path.exists(pf) and _plain.claim_problems(raw, facts)) else raw
        out[k] = _plain.reader_tidy(line)
    t7 = ver.get("test7") or {}
    if TEST_KEYS[6] not in out and t7.get("result") in ("pass", "fail") and t7.get("price") and t7.get("conservative_value_per_share"):
        out[TEST_KEYS[6]] = (f"The share price, {engine.usd(t7['price'])}, was {'at or below' if t7.get('price_at_or_below_value') else 'above'} "
                             f"a conservative value of {engine.usd(t7['conservative_value_per_share'])} a share.")
    return out


# What a company keeps in the main data file once its year is split off: enough for the calendar, the filters, the
# search and the owner desk. The rest (the seven test lines, the full reasons, the record history, the draw receipt) is
# in its year's file, which the page loads when that year's companies or one company's record are opened.
PICK_HEAVY = ("override", "history", "seed", "timing", "dividends", "security", "criteria", "cik", "market_cap", "prices", "now")


def split_years(site, as_of, before=None):
    """Keeps the main data file small as the record grows, by splitting it by year.
    Drops what the page never shows (each company's daily closes, the benchmark's levels, the trade list: the
    price files and the trades CSVs hold those). Then, for years before last year: companies no longer held
    become short entries, and positions closed in those years (by entry date) move out. Both go to
    site/data/years/YYYY.json, which the page loads when that year or one of its companies is opened.
    Returns {year: {"picks": [...], "positions": {"random": [...], "wc": [...]}}}."""
    cut = int(before or os.environ.get("TRI_SPLIT_BEFORE") or int(as_of[:4]) - 1)
    for p in site["picks"]:
        p.pop("prices", None)
    site.get("benchmark", {}).pop("levels", None)
    for pf in site["portfolios"].values():
        pf.pop("trades", None)
    years = {}
    slot = lambda y: years.setdefault(y, {"picks": [], "positions": {"random": [], "wc": []}})
    for i, p in enumerate(site["picks"]):
        y = p["date"][:4]
        if int(y) >= cut or (p.get("held") or {}).get("random") or (p.get("held") or {}).get("wc"):
            continue
        slot(y)["picks"].append(p)
        short = {k: v for k, v in p.items() if k not in PICK_HEAVY}
        if p.get("owner"):
            short["owner"] = {k: p["owner"][k] for k in ("decision", "date") if k in p["owner"]}
        short["randomReviews"] = [{k: r[k] for k in ("date", "result", "price") if k in r} for r in p.get("randomReviews") or []]
        if p.get("redraws"):   # the calendar shows every draw; the proofs come with the year's file
            short["redraws"] = [{k: r[k] for k in ("date", "ticker", "decision", "entry")} for r in p["redraws"]]
        short["stub"] = True
        site["picks"][i] = short
    for k, pf in site["portfolios"].items():
        keep, older = [], {}
        for x in pf["positions"]:
            y = str(x.get("date", ""))[:4]
            if x.get("exit") and y.isdigit() and int(y) < cut:
                slot(y)["positions"][k].append(x)
                older[y] = older.get(y, 0) + 1
            else:
                keep.append(x)
        pf["positions"], pf["older"] = keep, older
    site["meta"]["years_split"] = sorted(years)
    return years


def cmd_build(args):
    sample = use_sample(args)
    evs = ledger.load(ROOT, sample)
    ok, probs, head = ledger.verify(evs)
    if not ok:
        sys.exit("Build stopped: the event log fails verification.\n" + "\n".join(probs[:20]))
    chain = [{k: v for k, v in e.items() if not k.startswith("_")} for e in evs]   # as written: hashes, proofs, downloads
    evs = ledger.effective(chain)                                                  # as things happened: values and pages
    params = json.load(open(os.path.join(ROOT, "config", "params.json")))
    data = load_data(sample)
    meta_f = os.path.join(ROOT, "data", "sample", "meta.json")
    as_of = args.as_of or (json.load(open(meta_f))["asOf"] if sample else dt.date.today().isoformat())
    res = engine.run(evs, data, params, as_of)
    site = to_site(res, evs, sample, as_of, head, data)
    out = os.path.join(ROOT, "site", "data")
    os.makedirs(out, exist_ok=True)
    base = os.environ.get("SITE_URL", "https://the-random-investor.vercel.app").rstrip("/")
    company_pages.write(site, chain, os.path.join(ROOT, "site", "company"), base, staging=sample or ledger.mode(ROOT) == "staging")
    years = split_years(site, as_of)
    ydir = os.path.join(out, "years")
    shutil.rmtree(ydir, ignore_errors=True)
    if years:
        os.makedirs(ydir)
    for y, d in years.items():   # older years: .json for tools and downloads, .js for the page (works on file:// too)
        yj = json.dumps(d, separators=(",", ":"), ensure_ascii=False)
        open(os.path.join(ydir, f"{y}.json"), "w", encoding="utf-8").write(yj)
        open(os.path.join(ydir, f"{y}.js"), "w", encoding="utf-8").write("(window.TRI_YEARS=window.TRI_YEARS||{})[" + json.dumps(y) + "]=" + yj + ";\n")
    js = json.dumps(site, separators=(",", ":"), ensure_ascii=False)
    open(os.path.join(out, "site.json"), "w", encoding="utf-8").write(js)
    open(os.path.join(out, "site.js"), "w", encoding="utf-8").write("window.TRI_DATA=" + js + ";\n")
    # Downloads: the raw ledger and plain CSVs
    with open(os.path.join(out, "ledger.jsonl"), "w", encoding="utf-8") as fh:
        fh.write("".join(ledger.canon(e) + "\n" for e in chain))
    write_ledger_view(chain, out, sample, head, site)
    for k, pf in res["portfolios"].items():
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["date", "side", "company_id", "kind_or_rule", "price", "shares", "amount_usd", "costs_usd"])
        for t in pf["trades"]:
            w.writerow([t["date"], t["side"], t["id"], t["kind"], t["price"], t["shares"], t["amount"], t["cost"]])
        open(os.path.join(out, f"trades-{k}.csv"), "w").write(buf.getvalue())
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["date", "value", "cash", "capital_in", "spy_same_dollars", "rsp_same_dollars", "value_per_unit", "spy_per_unit", "rsp_per_unit"])
        for r in day_rows(pf["rows"], None if sample else data["SPY"].d):
            w.writerow([r["d"], r["v"], r["cash"], r["dep"], r["b"], r["r"], r.get("u"), r.get("ub"), r.get("ur")])
        open(os.path.join(out, f"values-{k}.csv"), "w").write(buf.getvalue())
    # The AI's reasoning, one small script per verdict, loaded when a company record opens (works on file:// too)
    rdir = os.path.join(out, "research")
    shutil.rmtree(rdir, ignore_errors=True)
    os.makedirs(rdir, exist_ok=True)
    for name, d in RESEARCH_OUT.items():
        open(os.path.join(rdir, name), "w", encoding="utf-8").write(
            "(window.TRI_RESEARCH=window.TRI_RESEARCH||{})[" + json.dumps(name) + "]=" + json.dumps(d, separators=(",", ":"), ensure_ascii=False) + ";\n")
    # Proofs (OpenTimestamps) and the archive list, for the Verify page (and the dated monthly record pages)
    pdir = os.path.join(out, "proofs")
    os.makedirs(pdir, exist_ok=True)
    import stamp as _stamp
    for f in glob.glob(os.path.join(pdir, "*")):
        os.remove(f)
    proofs = [] if sample else _stamp.status(test=ledger.mode(ROOT) == "staging")   # the test record shows its own test stamps
    by_seq, tick = {e["seq"]: e for e in chain}, {pk["id"]: pk.get("ticker") for pk in site["picks"]}
    for pr in proofs:   # what the stamped entry was, for the verify page (date, kind, company)
        e = by_seq.get(pr["seq"])
        if e:
            pr.update(entry_date=e.get("date"), entry_type=e.get("type"), ticker=tick.get(e.get("id")), entry_matches=e.get("hash") == pr.get("hash"))
        for n in (pr["proof"], pr["text"]):
            if os.path.exists(os.path.join(ROOT, pr["dir"], n)):
                shutil.copy(os.path.join(ROOT, pr["dir"], n), pdir)
    arch_f = os.path.join(ROOT, "data", "archives.json")
    archives = json.load(open(arch_f)) if os.path.exists(arch_f) else []
    for a in archives:   # the names they are saved under; a copy never changes, so its time is when it was made
        a["save_as"] = save_name("site", a.get("made") or a["month"], os.path.splitext(a["file"])[1])
        a["record_save_as"] = save_name("record", a.get("made") or a["month"], ".html")
    open(os.path.join(out, "verify.js"), "w").write("window.TRI_VERIFY=" + json.dumps(dict(
        head=head, events=len(evs), proofs=proofs,
        archives=archives, sample=sample,
        record=json.load(open(os.path.join(out, "ledger", "index.json")))["record"])) + ";\n")
    write_draw(evs, out, sample)
    write_download_names(out)
    # RSS feed of record entries (newest 50)
    from xml.sax.saxutils import escape
    items = sorted(((h["date"], pk["ticker"], h["event"], pk["id"], pk.get("page") or "") for pk in site["picks"] for h in pk.get("history", [])), reverse=True)[:50]
    when = lambda d: dt.datetime.fromisoformat(d).strftime('%a, %d %b %Y 21:00:00 +0000')
    rss = ['<?xml version="1.0" encoding="UTF-8"?><rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom"><channel><title>The Random Investor</title>',
           f'<link>{base}/</link><atom:link href="{base}/feed.xml" rel="self" type="application/rss+xml"/>',
           '<description>Every draw, decision, review and exit, as recorded.</description><language>en</language>',
           f'<lastBuildDate>{when(items[0][0]) if items else when(dt.date.today().isoformat())}</lastBuildDate>']
    for d, t, e, cid, page in items:
        link = f"{base}/company/{page}" if page else f"{base}/#co/{urllib.parse.quote(cid)}"
        rss.append(f"<item><title>{escape(t + ': ' + e)}</title><link>{escape(link)}</link><description>{escape(e)}</description>"
                   f"<guid isPermaLink=\"false\">{escape(cid + '|' + d + '|' + e)}</guid><pubDate>{when(d)}</pubDate></item>")
    open(os.path.join(ROOT, "site", "feed.xml"), "w", encoding="utf-8").write("".join(rss) + "</channel></rss>\n")
    for k in ("random", "wc"):
        p = res["portfolios"][k]
        print(f"{k:6} value {p['value']:>10,.2f}  in {p['deposits']:>9,.2f}  cash {p['cash']:>9,.2f}  ret {p['ret'] or 0:+.2%}  SPY {p['bret'] or 0:+.2%}  costs {p['totals']['fees']:.2f}")
    print(f"built site/data from {len(evs)} {'sample ' if sample else ''}events, as of {as_of}")


def cmd_reset_staging(args):
    """Wipe the test record (staging only). The live record can never be reset."""
    if ledger.mode(ROOT) != "staging":
        sys.exit("The site is live: the record is permanent and cannot be reset.")
    if args.confirm != "RESET":
        sys.exit("Type RESET to confirm.")
    for f in glob.glob(os.path.join(ROOT, "events", "staging", "*.jsonl")):
        os.remove(f)
    drop_letters()
    for f in ("data/edgar-seen.json", "data/notified.json"):
        if os.path.exists(os.path.join(ROOT, f)):
            os.remove(os.path.join(ROOT, f))
    # The old test record's stamps no longer match any entry: set them aside (kept, never shown), so the new
    # test record's pages only hold their own stamps and the build's stamp check doesn't trip on old heads.
    tdir = os.path.join(ROOT, "proofs", "test-run")
    old = glob.glob(os.path.join(tdir, "*.ots")) + glob.glob(os.path.join(tdir, "*.txt"))
    if old:
        keep = os.path.join(tdir, "before-reset-" + dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d-%H%M%S"))
        os.makedirs(keep, exist_ok=True)
        for f in old:
            shutil.move(f, os.path.join(keep, os.path.basename(f)))
    print("Test record cleared. Prices, universe files and research memos are kept.")


def drop_letters(root=None):
    """The letters published on the test record go with it."""
    for f in glob.glob(os.path.join(root or ROOT, "letters", "[0-9]*.md")):
        os.remove(f)


def tidy_test_run(root=None):
    """Go live: the test run's own files leave the
    repository's current files. Git history keeps them, as it keeps everything. Kept: SPY/RSP and the T-bill
    rate (the benchmarks and cash interest), the calibration set, the protocol and the sample data the tests use."""
    root = root or ROOT
    gone = []
    rm = lambda p: (shutil.rmtree(p) if os.path.isdir(p) else os.remove(p), gone.append(os.path.relpath(p, root)))
    for f in glob.glob(os.path.join(root, "data", "prices", "*.csv")):
        if os.path.basename(f) not in ("SPY.csv", "RSP.csv"):
            rm(f)
    for pat in ("research/CIK*", "data/universe/*.txt", "data/universe/sources/*", "site/data/universe/*.txt", "site/data/universe/sources/*", "site/data/research/*.js",
                "proofs/test-run", "site/data/proofs/*", "site/archive/TRI-website-v2.html"):
        for f in glob.glob(os.path.join(root, pat)):
            rm(f)
    drop_letters(root)
    arch = os.path.join(root, "data", "archives.json")
    if os.path.exists(arch):   # the v2 preview copy (sample data) was the only entry before the record went live
        a = [x for x in json.load(open(arch)) if "v2" not in str(x.get("month", "")) and "TRI-website-v2" not in str(x.get("file", ""))]
        json.dump(a, open(arch, "w"), indent=1)
    print(f"test run tidied: {len(gone)} files and folders removed from the current files (kept in git history)")
    return gone


def cmd_go_live(args):
    """Declare the site final: the record starts fresh in events/YYYY.jsonl and is permanent from here."""
    if ledger.mode(ROOT) == "live":
        sys.exit("Already live.")
    if args.confirm != "GO LIVE":
        sys.exit("Type GO LIVE to confirm.")
    shutil.rmtree(os.path.join(ROOT, "events", "staging"), ignore_errors=True)
    # Test-run leftovers must not carry into the permanent record: old timestamp proofs move to
    # proofs/test-run/, and the jobs' memory of what they already sent or saw starts fresh.
    pdir = os.path.join(ROOT, "proofs")
    old = glob.glob(os.path.join(pdir, "*.ots")) + glob.glob(os.path.join(pdir, "*.txt"))
    if old:
        os.makedirs(os.path.join(pdir, "test-run"), exist_ok=True)
        for f in old:
            shutil.move(f, os.path.join(pdir, "test-run", os.path.basename(f)))
    for f in ("notified.json", "alerts.json", "edgar-seen.json", "live-failures.txt", "price-reads.json", "price-rechecks.json", "price-notes.csv",
              "research-queue.json", "reviews-due.json", "price-corrections.csv"):
        try:
            os.remove(os.path.join(ROOT, "data", f))
        except FileNotFoundError:
            pass
    # why test-run research stopped, and retry presses not yet used: a company drawn again after Go live starts clean
    for d in (os.path.join(ROOT, "data", "research-stops"), os.path.join(ROOT, "requests", "research"), os.path.join(ROOT, "requests", "plain")):
        shutil.rmtree(d, ignore_errors=True)
    tidy_test_run()
    json.dump({"mode": "live", "since": dt.date.today().isoformat(), "note": "Live. events/YYYY.jsonl is permanent and append-only."},
              open(os.path.join(ROOT, "config", "mode.json"), "w"), indent=1)
    params = json.load(open(os.path.join(ROOT, "config", "params.json")))
    cal = os.path.join(ROOT, "research", "calibration", "cases.json")
    first = ledger.append(ROOT, dict(type="config_change", date=dt.date.today().isoformat(), params=params,
                                     note="The permanent record starts here.",
                                     calibration_sha256=hashlib.sha256(open(cal, "rb").read()).hexdigest() if os.path.exists(cal) else None))
    print("Live from", first["date"], "- genesis hash", first["hash"])


def stamp_decision(ev, not_before=None):
    """P5: a decision's time (an owner decision, or a review saved from the desk) is never earlier than when it reached
    the repo, so a backdated browser clock can't pick a close that was already known."""
    if ev.get("type") not in ("owner_decision", "review") or (ev["type"] == "review" and not ev.get("decided_at")):
        return ev
    now = dt.datetime.now(dt.timezone.utc)
    floor = not_before or now
    given = ev.get("decided_at")
    try:
        g = dt.datetime.fromisoformat(given.replace("Z", "+00:00")) if given else None
    except ValueError:
        g = None
    ev["decided_at"] = max(x for x in (g, floor) if x).astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return ev


def chatbot_verdict(item):
    """Path (b): a verdict pasted from any chatbot becomes an ai_verdict. The chatbot judges
    Tests 1-6 only; Test 7 and every figure come from the script's pack for that company."""
    sys.path.insert(0, os.path.join(ROOT, "jobs"))
    import research
    cid, date = item["id"], item["date"]
    if any(e.get("type") in ("ai_verdict", "ai_no_consensus") and e.get("id") == cid for e in ledger.load(ROOT)):
        sys.exit(f"chatbot verdict refused: {cid} already has an AI verdict or a stalemate, and the first AI word stands (P8).")
    run = item["verdict"] if isinstance(item["verdict"], dict) else research.parse_json(item["verdict"])
    packs = sorted((f for f in glob.glob(os.path.join(ROOT, "research", cid, "*-pack.json"))
                    if os.path.basename(f)[:10] <= date), key=research.pack_order)   # the latest run's pack, -2, -3 included
    if not packs:
        sys.exit(f"chatbot verdict refused: no script pack for {cid}. Run the research workflow with 'pack only' first.")
    pack = json.load(open(packs[-1], encoding="utf-8"))
    if len(run.get("tests", [])) == 6:   # the chatbot never sees the price, so Test 7 may be left to the script
        run["tests"].append(dict(id=7, result=pack["test7"]["result"], one_liner="Decided by the script from the price.",
                                 evidence=[dict(claim="script Test 7", doc="evidence pack", location="test7")]))
    import style
    corpus = style.source_text(packs[-1]) + " " + style.source_text(packs[-1].replace("-pack.json", "-pack-blinded.json"))
    errs = research.check(run, "entry", corpus)
    if errs:
        sys.exit("chatbot verdict refused (protocol section 4): " + "; ".join(errs[:8]))
    combo = research.combine([run], pack, "entry")
    fname = f"research/{cid}/{date}-chatbot.json"
    json.dump(dict(source="chatbot", model=item["model"], run=run, combined=combo, pack_file=os.path.basename(packs[-1])),
              open(os.path.join(ROOT, fname), "w", encoding="utf-8"), indent=1)
    return dict(type="ai_verdict", date=date, id=cid, model=item["model"], source="chatbot", calibrated=False, protocol=research.PROTOCOL_VERSION, kind="entry",
                result=combo["overall"], disagreements=[], test7=pack["test7"], file=fname,
                **({"asked": item["desk_asks"]} if isinstance(item.get("desk_asks"), dict) else {}), pasted=bool(item.get("pasted")),
                tests={research.TEST_KEYS[t["id"] - 1]: {"result": t["result"], "one_liner": t.get("one_liner", ""), "votes": t["votes"]} for t in combo["tests"]})


INBOX_TYPES = ("owner_decision", "review", "buy", "corporate", "ticker_change", "note", "correction", "exit", "post_mortem", "letter")


def late_from_desk(ev):
    """A dividend or split the record missed, typed in on the desk: checked and worded exactly as when a job finds it."""
    sys.path.insert(0, os.path.join(ROOT, "jobs"))
    import prices
    evs, kind, cid, d = ledger.load(ROOT), ev["adds"], ev["id"], ev["ex_date"]
    if kind not in ledger.LATE:
        raise ValueError(f"a correction can't add {kind!r}")
    field = ledger.LATE[kind]
    x = ev.get(field)
    if isinstance(x, bool) or not isinstance(x, (int, float)) or not 0 < x < 1e6:
        raise ValueError(f"a missed {kind} needs its {field}, above 0")
    if not ledger.real_date(d) or d > ledger.today_utc():
        raise ValueError(f"{d!r} is not a day that has happened")
    if (prices.same_split if kind == "split" else prices.same_dividend)(evs, cid, d, x):
        raise ValueError(f"this {kind} is already on the record")
    fix = prices.late_entry(evs, dict(type=kind, date=d, id=cid, source=str(ev.get("source") or "entered by me on the owner desk"), **{field: x}))
    if not fix:
        raise ValueError(f"neither portfolio held these shares before {d}, so there is nothing to pay or adjust")
    fix["date"] = max(fix["date"], d)   # nothing may have been recorded since the day it took effect
    return fix


FIGURE_WORDS = {"price": "price per share", "ratio": "new shares for each old share", "cash_per_share": "cash per share", "new_price": "buyer's closing price",
                "cost_share": "share of the cost moving to the new company", "amount": "dividend per share", "date": "day it took effect"}


def figure_from_desk(ev):
    """A wrong figure put right, or an entry that never happened cancelled, from the desk. The reason a visitor reads
    starts with the figures themselves, so the old one and the right one are always both on the page."""
    chain = [{k: v for k, v in e.items() if not k.startswith("_")} for e in ledger.load(ROOT)]
    n = ev["target_seq"]
    raw = next((e for e in chain if e["seq"] == n), None)
    if raw is None:
        raise ValueError(f"there is no entry {n} on the record")
    if raw["type"] in ("buy", "random_review"):
        raise ValueError("a price the jobs recorded is checked against two sources and put right by them, never typed in")
    if ev.get("cancels"):
        return dict(ev, reason=f"This never happened, so the entry no longer counts. {ev['reason'].strip()}")
    now, new = ledger.corrected(chain).get(n) or raw, ev.get("replaces")
    if not isinstance(new, dict) or not new or set(new) - set(FIGURE_WORDS):
        raise ValueError("say which figure is wrong, and the right one")
    was = {f: (now.get("counts_from") or now["date"]) if f == "date" else now.get(f) for f in new}
    if raw["type"] == "corporate" and ledger.real_date(new.get("date")):
        sys.path.insert(0, os.path.join(ROOT, "jobs"))
        import common
        before = [e for e in ledger.effective(chain[:n]) if e["date"] <= new["date"]]
        if raw["id"] not in common.held(before, "random") | common.held(before, "wc"):
            raise ValueError(f"neither portfolio held these shares by {new['date']}")
    show = lambda f, v: "not given" if v is None else v if f == "date" else f"{v:g}" if f == "ratio" else f"{v:.2%}" if f == "cost_share" else f"${v:,.2f}" if round(v, 2) == v else f"${v:,.10g}"
    if not all(isinstance(v, str) if f == "date" else isinstance(v, (int, float)) for f, v in new.items()):
        raise ValueError("a figure must be a number, and a day must be a date")
    words = "; ".join(f"{FIGURE_WORDS[f]}: {show(f, was[f])} was wrong, {show(f, v)} is right" for f, v in new.items())
    return dict(ev, reason=f"{words[0].upper()}{words[1:]}. {ev['reason'].strip()}")


def letter_from_desk(ev):
    """The letter's words become letters/YYYY.md, and the entry carries that file's fingerprint. Returns the entry, the file's path and its bytes."""
    text, year = ev.get("text"), ev.get("year")
    if isinstance(year, bool) or not isinstance(year, int) or not 1900 < year < 2200:
        raise ValueError("a letter needs its year")
    if not isinstance(text, str) or len(text.strip()) < 200:
        raise ValueError("the letter is too short (200 characters or more)")
    text = text.replace("\r\n", "\n").strip() + "\n"
    left = re.search(r"^\s*\[.*\]\s*$", text, re.M)
    if left or "DRAFT" in text[:200]:
        raise ValueError(f"the letter still has a line to fill in: {left.group(0).strip()}" if left else "the letter still says DRAFT")
    import style   # the build stops on these for good, so they are refused before the letter is on the record
    errs = []
    style.check_text("letter", re.sub(r"“[^”]*”", " ", text), errs)
    if errs:
        raise ValueError("house style: " + "; ".join(errs[:8]))
    if not text.startswith("# "):
        text = f"# Letter for {year}\n\n{text}"
    rel = f"letters/{year}.md"
    path = os.path.join(ROOT, rel)
    if os.path.exists(path):
        raise ValueError(f"{rel} is already there, and a published letter never changes; add a correction to it instead")
    raw = text.encode("utf-8")
    return dict(type="letter", date=ev.get("date") or dt.date.today().isoformat(), year=year, file=rel, file_sha256=hashlib.sha256(raw).hexdigest()), path, raw


def held_as(ticker):
    """The id a company already has on the record, found by its current ticker; None if it isn't there or if two share
    the ticker (an old company's symbol can be given to a new one)."""
    evs = ledger.effective(ledger.load(ROOT))
    now = {}
    for e in evs:
        if e["type"] in ("draw", "ticker_change"):
            now[e["id"]] = e["ticker"]
        elif e["type"] == "corporate" and e.get("new_id"):
            now[e["new_id"]] = e.get("new_ticker") or now.get(e["new_id"])
        if e["type"] == "corporate" and e["action"] != "spinoff":
            now.pop(e["id"], None)                # bought out, merged away or no longer traded
    ids = [i for i, t in now.items() if ticker and t == ticker]
    return ids[0] if len(ids) == 1 else None


def inbox_entry(ev, arrived):
    """Record one inbox item. Raises (ValueError or SystemExit, with the reason) if it can't go on the record."""
    ev = stamp_decision(ev, arrived)
    if ev.get("type") == "chatbot_verdict":
        ev = chatbot_verdict(ev)
    elif ev.get("type") in ("ai_verdict", "ai_no_consensus"):
        if not (ev.get("file") and os.path.exists(os.path.join(ROOT, ev["file"]))):
            raise ValueError(f"an ai_verdict needs its research file ({ev.get('file')}) in the repo")
        pe = ledger.protocol_entry(ROOT, ev)   # the protocol text is named on the record before its first verdict
        if pe:
            print("added config_change for protocol", pe["protocol"])
    elif ev.get("type") not in INBOX_TYPES:
        raise ValueError(f"type {ev.get('type')!r} cannot be entered from the inbox")
    letter = None
    if ev["type"] == "letter":
        ev, *letter = letter_from_desk(ev)
    elif ev["type"] == "correction" and ev.get("adds"):
        ev = late_from_desk(ev)
    elif ev["type"] == "correction" and isinstance(ev.get("target_seq"), int):   # shown on the page of the company it is about
        about = next((e for e in ledger.load(ROOT) if e["seq"] == ev["target_seq"]), {})
        if about.get("id"):
            ev["id"] = about["id"]
        if len(str(ev.get("reason", "")).strip()) < 20:
            raise ValueError("a correction says what was wrong and what is right, in at least 20 characters")
        if "replaces" in ev or "cancels" in ev:
            ev = figure_from_desk(ev)
    if ev.get("type") == "corporate" and ev.get("new_id"):
        known = held_as(ev.get("new_ticker"))
        # One company, one id: otherwise its shares would sit in two holdings. Two different SEC numbers are two
        # companies, though, whatever their ticker says.
        if known and not (known.startswith("CIK") and ev["new_id"].startswith("CIK")):
            ev["new_id"] = known
    ev.setdefault("date", dt.date.today().isoformat())
    # The desk writes New York's date and the jobs write UTC's, and a takeover carries the day it took effect:
    # place() dates each one so that it fits after the newest entry.
    if letter:   # the file first, so the entry never points at nothing; taken away again if the entry is refused
        os.makedirs(os.path.dirname(letter[0]), exist_ok=True)
        with open(letter[0], "wb") as fh:
            fh.write(letter[1])
    try:
        print("added", ledger.append(ROOT, ledger.place(ledger.load(ROOT), ev))["type"])
    except (Exception, SystemExit):
        if letter:
            os.remove(letter[0])
        raise


def refuse(f, items, why):
    """Set an inbox file aside with the reason and tell the owner. Left in inbox/, it would be refused again on every
    run and nothing after it would ever be recorded."""
    rdir = os.path.join(ROOT, "inbox", "rejected")
    os.makedirs(rdir, exist_ok=True)
    with open(os.path.join(rdir, os.path.basename(f)), "w", encoding="utf-8") as fh:
        json.dump(dict(refused=why, entries=items), fh, indent=1, ensure_ascii=False)
    first = items[0] if isinstance(items, list) and items and isinstance(items[0], dict) else {}
    what = f"{str(first.get('type', 'entry')).replace('_', ' ')} for {first.get('id', 'the record')}"
    print(f"REFUSED {os.path.basename(f)}: {why}", file=sys.stderr)
    sys.path.insert(0, os.path.join(ROOT, "jobs"))
    import common
    common.issue_once(f"Not recorded: {what} ({os.path.basename(f)[:40]})",
                      f"This entry was not added to the record: {why}\n\nIt is kept in `inbox/rejected/{os.path.basename(f)}`. "
                      "Correct it and save it again from the owner desk, then close this issue.")


def cmd_inbox(args):
    """Append owner entries dropped into inbox/ (from the admin page) and remove them. One that breaks a rule is set
    aside in inbox/rejected/ with an issue, and the rest go on."""
    ok, probs, _ = ledger.verify(ledger.load(ROOT))
    if not ok:   # nothing wrong with the entries themselves: leave them waiting until the record is right again
        sys.exit("The record fails verification, so the inbox is left as it is.\n" + "\n".join(probs[:20]))
    files = sorted(glob.glob(os.path.join(ROOT, "inbox", "*.json")))
    for f in files:
        try:
            with open(f, encoding="utf-8") as fh:
                items = json.load(fh)
        except ValueError as ex:
            refuse(f, [open(f, encoding="utf-8", errors="replace").read()], f"the file is not readable JSON ({ex})")
            os.remove(f)
            continue
        items = items if isinstance(items, list) else [items]
        try:   # when the file reached the repo (its first commit); falls back to now
            out = subprocess.run(["git", "log", "--diff-filter=A", "--format=%cI", "--", f], cwd=ROOT, capture_output=True, text=True).stdout.split()
            arrived = dt.datetime.fromisoformat(out[-1]) if out else None
        except (OSError, ValueError):
            arrived = None
        for n, ev in enumerate(items):
            try:
                inbox_entry(ev, arrived)
            except (ValueError, KeyError, TypeError, AttributeError, SystemExit) as ex:
                refuse(f, items[n:], f"{type(ex).__name__}: {ex}" if isinstance(ex, (KeyError, TypeError, AttributeError)) else str(ex))
                break   # later items in one file may rest on this one
        os.remove(f)
    print(f"{len(files)} inbox file(s) processed")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("verify"); v.add_argument("--sample", action="store_true"); v.add_argument("--base", nargs=2)
    a = sub.add_parser("add"); a.add_argument("type"); a.add_argument("json"); a.add_argument("--sample", action="store_true")
    b = sub.add_parser("build"); b.add_argument("--sample", action="store_true"); b.add_argument("--as-of")
    sub.add_parser("inbox")
    r = sub.add_parser("reset-staging"); r.add_argument("confirm")
    g = sub.add_parser("go-live"); g.add_argument("confirm")
    args = ap.parse_args()
    {"verify": cmd_verify, "add": cmd_add, "build": cmd_build, "inbox": cmd_inbox,
     "reset-staging": cmd_reset_staging, "go-live": cmd_go_live}[args.cmd](args)


if __name__ == "__main__":
    main()
