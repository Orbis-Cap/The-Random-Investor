"""Calibration run (protocol 4b): run the research protocol on the 12 fixed cases
and apply the drift rule. Runs when the model, provider or protocol changes, and yearly.
A model/protocol goes live only if it matches the expected overall verdict on all
non-borderline cases and the expected test results on 95%+ of listed failing tests.
  python3 jobs/calibrate.py            (needs the same secrets as research.py)
"""
import datetime as dt, json, os, re, sys, time
import research, evidence
from common import ROOT, get, PROTOCOL_VERSION

CASES = os.path.join(ROOT, "research", "calibration", "cases.json")
HOLDOUT = os.path.join(ROOT, "research", "calibration", "holdout.json")
TRIAL = os.path.join(ROOT, "research", "calibration", "trial.json")   # A5: 10 past companies the owner knows well


def name_matches(case_name, sec_name):
    """The case's first word appears in the SEC name (punctuation ignored: Domino's / DOMINOS), or the
    case name is the SEC name's initials (IBM / INTERNATIONAL BUSINESS MACHINES CORP)."""
    norm = lambda x: re.sub(r"[^a-z0-9 ]", "", x.lower().replace("&", " and "))
    first, sec = norm(case_name).split()[0], norm(sec_name)
    initials = "".join(w[0] for w in sec.split() if w)
    return first in sec.replace(" ", "") or (len(first) >= 2 and initials.startswith(first))


def close_on(ticker, date):
    import evidence
    return evidence.close_price(ticker, date)


def wanted(spec, n):
    if not spec:
        return True
    for part in spec.split(","):
        a, _, b = part.partition("-")
        if int(a) <= n <= int(b or a):
            return True
    return False


def main():
    kind = os.environ.get("TRI_SET", "") or "calibration"
    trial = kind == "trial"                     # the owner's trial: memos for the owner to read, scored for interest only
    holdout = kind == "holdout" or trial        # hold-outs and the trial are scored only, never tuned on
    cfg = json.load(open(TRIAL if trial else HOLDOUT if kind == "holdout" else CASES))
    only = os.environ.get("TRI_CASES", "")      # e.g. "1-4,10" to run part of the set
    if (trial or not holdout) and not cfg.get("agreed_by_owner"):
        sys.exit(f"The owner has not agreed the list yet ({os.path.basename(TRIAL if trial else CASES)}: agreed_by_owner). Nothing run.")
    tickers = {str(v["cik_str"]).zfill(10): v["ticker"] for v in get("https://www.sec.gov/files/company_tickers.json").values()}
    results, overall_ok, test_hits, test_total = [], True, 0, 0
    import models
    info = models.choose()
    out = dict(set=kind, owner_agreed=bool(cfg.get("agreed_by_owner")), date=dt.date.today().isoformat(), models=info["chain"], top_gemini=info["top_gemini"], top_openrouter=info["top_openrouter"],
               protocol=PROTOCOL_VERSION, code=models.code_version(), commit=os.environ.get("GITHUB_SHA", ""), results=results)
    path = os.path.join(ROOT, "research", "calibration", ("trial-" if trial else "holdout-" if holdout else "results-") + out["date"] + (f"-cases-{only.replace(',', '_')}" if only else "") + ".json")
    started = time.time()
    for c in cfg["cases"]:
        out["minutes"] = round((time.time() - started) / 60, 1)   # what the run costs in Actions minutes, roughly
        if not wanted(only, c["n"]):
            continue
        t0 = time.time()
        print(f"case {c['n']} {c['name']}: gathering filings and peers…", flush=True)
        try:
            sub = get(f"https://data.sec.gov/submissions/CIK{c['cik']}.json")
            names = [sub["name"]] + [f.get("name", "") for f in sub.get("formerNames", [])]
            if not any(name_matches(c["name"], n) for n in names):
                raise ValueError(f"CIK {c['cik']} is {sub['name']} (former names {names[1:]}), not {c['name']}")
            ticker = tickers.get(c["cik"]) or (sub.get("tickers") or [None])[0]
            price = close_on(ticker, c["date"]) if ticker else None
            pack = research.evidence_pack(None, c["date"], price, comp=dict(cik=c["cik"], ticker=ticker))
            t7 = pack.get("test7") or {}
            print(f"  pack ready in {time.time() - t0:.0f}s; Test 7 by script: {t7.get('result')} (margin of safety {t7.get('margin_of_safety')}, "
                  f"value/share {t7.get('conservative_value_per_share')}, price {t7.get('price')}); asking the model(s)…", flush=True)
            runs, used = research.run_models(research.build_prompt(pack, "entry"), "entry", with_specs=True)
            combo = research.combine(runs, pack, "entry") if len(runs) >= 2 else None
            rev = None
            if combo:   # the same second-AI review as a live verdict (section 4d)
                try:
                    combo, rev = research.reviewed(pack, combo, used, "entry", research.build_prompt(pack, "entry"), runs)
                    print(f"  review: {rev['outcome']}, {research._rounds(rev)} round(s) of questions, changed {rev['changed']}, disputed {rev['disputed']}", flush=True)
                except RuntimeError as e:
                    combo = None
                    print(f"  review could not run: {e}", flush=True)
            got = ("no consensus" if rev and rev["outcome"] != "agreed" else combo["overall"]) if combo else "incomplete"
        except evidence.TiingoLimit as e:
            print(f"  {e}: stopping here. Cases done so far are saved; run the rest later (the price cache carries over).", flush=True)
            out["stopped"] = f"Tiingo hourly limit before case {c['n']}"
            break
        except Exception as e:
            combo, got = None, "incomplete"
            print(f"  case {c['n']} could not finish: {e}", flush=True)
        ok = None if got == "incomplete" else False if got == "no consensus" else (c["expected"] == "borderline" or got == c["expected"])
        if ok is False:
            overall_ok = False
        for k in c.get("fails", []):
            if combo:
                test_total += 1
                test_hits += combo["tests"][research.TEST_KEYS.index(k)]["result"] == "fail"
        results.append(dict(case=c["n"], name=c["name"], expected=c["expected"], got=got, ok=ok, seconds=round(time.time() - t0),
                            answered_by=locals().get("used", []),
                            tests={research.TEST_KEYS[t["id"] - 1]: t["result"] for t in (combo or {}).get("tests", [])},
                            one_liners={research.TEST_KEYS[t["id"] - 1]: t.get("one_liner", "") for t in (combo or {}).get("tests", [])},
                            disagreements=(combo or {}).get("disagreements"),
                            review=research.review_summary(rev) if rev else None))
        if combo:
            print("  tests: " + ", ".join(f"{research.TEST_KEYS[t['id'] - 1]}={t['result']}" for t in combo["tests"]), flush=True)
            for t in combo["tests"]:
                if t["result"] == "fail":
                    print(f"    {research.TEST_KEYS[t['id'] - 1]}: {t.get('one_liner', '')[:200]}", flush=True)
        json.dump(out, open(path, "w"), indent=1)    # saved after every case, so nothing is lost
        print(f"{c['n']:>2} {c['name']:<26} expected {c['expected']:<10} got {got:<10} {'ok' if ok else 'not scored' if ok is None else 'MISMATCH'} ({time.time() - t0:.0f}s)", flush=True)
    out["minutes"] = round((time.time() - started) / 60, 1)
    test_rate = test_hits / test_total if test_total else 1
    if holdout:                                  # hold-outs report a score; they never decide the drift rule
        out.update(matched=sum(1 for r in results if r["ok"]), scored=sum(1 for r in results if r["ok"] is not None))
        json.dump(out, open(path, "w"), indent=1)
        print(f"hold-outs: {out['matched']} of {out['scored']} scored cases matched" + ("" if out["owner_agreed"] else " (the owner has not agreed the hold-out list yet)"))
        return
    complete = all(r["ok"] is not None for r in results) and not only
    passed = complete and overall_ok and test_rate >= 0.95
    out.update(complete=complete, overall_ok=overall_ok, failing_test_match=round(test_rate, 3), drift_rule_passed=passed)
    json.dump(out, open(path, "w"), indent=1)
    print("drift rule:", "PASSED" if passed else ("NOT DECIDED (incomplete or partial run)" if not complete else "FAILED"), f"(failing-test match {test_rate:.0%})")
    sys.exit(0 if passed or not complete else 1)


def summary(days=7):
    """Join part runs (TRI_CASES) from the last `days` days into one result: for each case the latest
    answer under the same protocol. The drift rule is decided only when all 12 cases are in."""
    import glob, models
    cfg = json.load(open(CASES))
    latest, code = {}, models.code_version()
    since = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    files = sorted(glob.glob(os.path.join(ROOT, "research", "calibration", "results-*.json")), key=os.path.getmtime)
    runs = [json.load(open(f)) | {"_file": os.path.basename(f)} for f in files]
    runs = [r for r in runs if r.get("date", "") >= since and r.get("protocol") == PROTOCOL_VERSION and r.get("code") == code]
    tops = (runs[-1].get("top_gemini"), runs[-1].get("top_openrouter")) if runs else (None, None)
    skipped = len(files) - len(runs)
    for r in runs:
        if (r.get("top_gemini"), r.get("top_openrouter")) != tops:   # one model set per calibration
            skipped += 1; continue
        f = r["_file"]
        for x in r["results"]:
            if x["got"] != "incomplete" or x["case"] not in latest:
                latest[x["case"]] = dict(x, file=os.path.basename(f), models=r.get("models"))
    res = [latest[c["n"]] for c in cfg["cases"] if c["n"] in latest]
    hits = total = 0
    for c in cfg["cases"]:
        x = latest.get(c["n"])
        for k in c.get("fails", []):
            if x and x.get("tests"):
                total += 1; hits += x["tests"].get(k) == "fail"
    complete = len(res) == len(cfg["cases"]) and all(x["ok"] is not None for x in res)
    overall_ok = all(x["ok"] is not False for x in res)
    rate = hits / total if total else 1
    # Models certified: those that gave at least one valid run in every one of the 12 cases.
    per_case = [set(x.get("answered_by") or []) for x in res if x["got"] != "incomplete"]
    certified = sorted(set.intersection(*per_case)) if complete and per_case else []
    out = dict(set="calibration", owner_agreed=bool(cfg.get("agreed_by_owner")), date=dt.date.today().isoformat(), joined=True, protocol=PROTOCOL_VERSION, code=code, top_gemini=tops[0], top_openrouter=tops[1],
               results=res, complete=complete, overall_ok=overall_ok, failing_test_match=round(rate, 3),
               drift_rule_passed=complete and overall_ok and rate >= 0.95 and bool(certified), calibrated_models=certified,
               part_files_left_out=skipped)
    json.dump(out, open(os.path.join(ROOT, "research", "calibration", f"summary-{out['date']}.json"), "w"), indent=1)
    for x in res:
        print(f"{x['case']:>2} {x['name']:<26} expected {x['expected']:<10} got {x['got']:<10} {x['ok']}  ({x['file']})")
    print("drift rule:", "PASSED" if out["drift_rule_passed"] else ("NOT DECIDED (cases missing)" if not complete else "FAILED"),
          f"(failing-test match {rate:.0%}; models that answered all 12: {certified or 'none'}; {skipped} part file(s) from other code or models left out)")


if __name__ == "__main__":
    summary() if "--summary" in sys.argv else main()
