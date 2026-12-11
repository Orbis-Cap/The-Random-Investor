"""Calibration run (protocol 4b): run the research protocol on the 12 fixed cases
and apply the drift rule. Runs when the model, provider or protocol changes, and yearly.
A model/protocol goes live only if it matches the expected overall verdict on all
non-borderline cases and the expected test results on 95%+ of listed failing tests.
  python3 jobs/calibrate.py            (needs the same secrets as research.py)
"""
import datetime as dt, json, os, sys, time
import research
from common import ROOT, get

CASES = os.path.join(ROOT, "research", "calibration", "cases.json")


def close_on(cik_ticker, date):
    key = os.environ.get("PRICE_API_KEY")
    rows = get(f"https://api.tiingo.com/tiingo/daily/{cik_ticker}/prices?startDate={date}&endDate={date}&token={key}")
    return rows[0]["close"] if rows else None


def wanted(spec, n):
    if not spec:
        return True
    for part in spec.split(","):
        a, _, b = part.partition("-")
        if int(a) <= n <= int(b or a):
            return True
    return False


def main():
    cfg = json.load(open(CASES))
    only = os.environ.get("TRI_CASES", "")      # e.g. "1-4,10" to run part of the set
    if not cfg.get("agreed_by_owner"):
        sys.exit("The owner has not agreed the expected results yet (cases.json: agreed_by_owner). Nothing run.")
    tickers = {str(v["cik_str"]).zfill(10): v["ticker"] for v in get("https://www.sec.gov/files/company_tickers.json").values()}
    results, overall_ok, test_hits, test_total = [], True, 0, 0
    import models
    info = models.choose()
    out = dict(date=dt.date.today().isoformat(), models=info["chain"], top_gemini=info["top_gemini"], top_openrouter=info["top_openrouter"],
               protocol="1.3", results=results)
    path = os.path.join(ROOT, "research", "calibration", f"results-{out['date']}.json")
    for c in cfg["cases"]:
        if not wanted(only, c["n"]):
            continue
        t0 = time.time()
        print(f"case {c['n']} {c['name']}: gathering filings and peers…", flush=True)
        try:
            sub = get(f"https://data.sec.gov/submissions/CIK{c['cik']}.json")
            names = [sub["name"]] + [f.get("name", "") for f in sub.get("formerNames", [])]
            if not any(c["name"].split()[0].lower() in n.lower() for n in names):
                raise ValueError(f"CIK {c['cik']} is {sub['name']} (former names {names[1:]}), not {c['name']}")
            ticker = tickers.get(c["cik"]) or (sub.get("tickers") or [None])[0]
            price = close_on(ticker, c["date"]) if ticker else None
            pack = research.evidence_pack(None, c["date"], price, comp=dict(cik=c["cik"], ticker=ticker))
            t7 = pack.get("test7") or {}
            print(f"  pack ready in {time.time() - t0:.0f}s; Test 7 by script: {t7.get('result')} (margin of safety {t7.get('margin_of_safety')}, "
                  f"value/share {t7.get('conservative_value_per_share')}, price {t7.get('price')}); asking the model(s)…", flush=True)
            runs, used = research.run_models(research.build_prompt(pack, "entry"), "entry", with_specs=True)
            combo = research.combine(runs, pack, "entry") if len(runs) >= 2 else None
            got = combo["overall"] if combo else "incomplete"
        except Exception as e:
            combo, got = None, "incomplete"
            print(f"  case {c['n']} could not finish: {e}", flush=True)
        ok = None if got == "incomplete" else (c["expected"] == "borderline" or got == c["expected"])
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
                            disagreements=(combo or {}).get("disagreements")))
        if combo:
            print("  tests: " + ", ".join(f"{research.TEST_KEYS[t['id'] - 1]}={t['result']}" for t in combo["tests"]), flush=True)
            for t in combo["tests"]:
                if t["result"] == "fail":
                    print(f"    {research.TEST_KEYS[t['id'] - 1]}: {t.get('one_liner', '')[:200]}", flush=True)
        json.dump(out, open(path, "w"), indent=1)    # saved after every case, so nothing is lost
        print(f"{c['n']:>2} {c['name']:<26} expected {c['expected']:<10} got {got:<10} {'ok' if ok else 'not scored' if ok is None else 'MISMATCH'} ({time.time() - t0:.0f}s)", flush=True)
    test_rate = test_hits / test_total if test_total else 1
    complete = all(r["ok"] is not None for r in results) and not only
    passed = complete and overall_ok and test_rate >= 0.95
    out.update(complete=complete, overall_ok=overall_ok, failing_test_match=round(test_rate, 3), drift_rule_passed=passed)
    json.dump(out, open(path, "w"), indent=1)
    print("drift rule:", "PASSED" if passed else ("NOT DECIDED (incomplete or partial run)" if not complete else "FAILED"), f"(failing-test match {test_rate:.0%})")
    sys.exit(0 if passed or not complete else 1)


if __name__ == "__main__":
    main()
