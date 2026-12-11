"""Calibration run (protocol 4b): run the research protocol on the 12 fixed cases
and apply the drift rule. Runs when the model, provider or protocol changes, and yearly.
A model/protocol goes live only if it matches the expected overall verdict on all
non-borderline cases and the expected test results on 95%+ of listed failing tests.
  python3 jobs/calibrate.py            (needs the same secrets as research.py)
"""
import datetime as dt, json, os, sys
import research
from common import ROOT, get

CASES = os.path.join(ROOT, "research", "calibration", "cases.json")


def close_on(cik_ticker, date):
    key = os.environ.get("PRICE_API_KEY")
    rows = get(f"https://api.tiingo.com/tiingo/daily/{cik_ticker}/prices?startDate={date}&endDate={date}&token={key}")
    return rows[0]["close"] if rows else None


def main():
    cfg = json.load(open(CASES))
    if not cfg.get("agreed_by_owner"):
        sys.exit("The owner has not agreed the expected results yet (cases.json: agreed_by_owner). Nothing run.")
    tickers = {str(v["cik_str"]).zfill(10): v["ticker"] for v in get("https://www.sec.gov/files/company_tickers.json").values()}
    results, overall_ok, test_hits, test_total = [], True, 0, 0
    for c in cfg["cases"]:
        sub = get(f"https://data.sec.gov/submissions/CIK{c['cik']}.json")
        if c["name"].split()[0].lower() not in sub["name"].lower():
            sys.exit(f"Case {c['n']}: CIK {c['cik']} is {sub['name']}, not {c['name']}. Fix cases.json.")
        ticker = tickers.get(c["cik"]) or sub.get("tickers", [None])[0]
        price = close_on(ticker, c["date"]) if ticker else None
        pack = research.evidence_pack(None, c["date"], price, comp=dict(cik=c["cik"], ticker=ticker))
        prompt = research.build_prompt(pack, "entry")
        runs = research.run_models(prompt, "entry")
        combo = research.combine(runs, pack, "entry") if len(runs) >= 2 else None
        got = combo["overall"] if combo else "no-valid-runs"
        ok = c["expected"] == "borderline" or got == c["expected"]
        overall_ok &= ok
        for k in c.get("fails", []):
            i = research.TEST_KEYS.index(k)
            test_total += 1
            test_hits += bool(combo) and combo["tests"][i]["result"] == "fail"
        results.append(dict(case=c["n"], name=c["name"], expected=c["expected"], got=got, ok=ok,
                            tests={research.TEST_KEYS[t["id"] - 1]: t["result"] for t in (combo or {}).get("tests", [])},
                            disagreements=(combo or {}).get("disagreements")))
        print(f"{c['n']:>2} {c['name']:<26} expected {c['expected']:<10} got {got:<8} {'ok' if ok else 'MISMATCH'}")
    test_rate = test_hits / test_total if test_total else 1
    passed = overall_ok and test_rate >= 0.95
    out = dict(date=dt.date.today().isoformat(), models=os.environ.get("TRI_MODELS", research.DEFAULT_MODELS), protocol="1.3",
               overall_ok=overall_ok, failing_test_match=round(test_rate, 3), drift_rule_passed=passed, results=results)
    path = os.path.join(ROOT, "research", "calibration", f"results-{out['date']}.json")
    json.dump(out, open(path, "w"), indent=1)
    print("drift rule:", "PASSED" if passed else "FAILED", f"(failing-test match {test_rate:.0%})")
    sys.exit(0 if passed else 1)


if __name__ == "__main__":
    main()
