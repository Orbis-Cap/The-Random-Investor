"""Weekdays: watch SEC EDGAR for every holding in both portfolios.

Warren–Charlie holdings: a new 10-K opens an "Annual review due" issue (R1); material 8-K items
open an "Event review due" issue (R2); a 10-Q is listed for reading (R3). Reviews are then
researched (jobs/research.py) and decided by the owner. Nothing is sold automatically:
Warren–Charlie exits need a review event with rule X1–X4.

Every holding (both portfolios): signs of a corporate event (M7, RW2–RW4) open a
"Corporate event check" issue: Form 25 (delisting), Form 15 (deregistration), merger and tender
offer filings, and 8-K items 1.03 (bankruptcy), 3.01 (delisting notice)
and 5.01 (change in control). The owner records the event from the owner desk with its price
or ratio; the ledger refuses one that lacks them."""
import json, os, urllib.request
from common import ROOT, get, events, held, company

MATERIAL = {"1.01": "material agreement", "1.03": "bankruptcy", "2.01": "acquisition or disposal", "2.06": "impairment",
            "3.01": "delisting notice", "4.02": "restatement", "5.01": "change in control", "5.02": "CEO/CFO/director change"}
CORP_ITEMS = {"1.03", "3.01", "5.01"}   # 2.01 left out: acquirers file it too
CORP_FORMS = {"25", "25-NSE", "15-12B", "15-12G", "15-15D", "DEFM14A", "PREM14A", "SC TO-T", "SC 14D9", "SC 13E3", "8-K12B"}
STATE = os.path.join(ROOT, "data", "edgar-seen.json")


def issue(title, body):
    repo, tok = os.environ.get("GITHUB_REPOSITORY"), os.environ.get("GITHUB_TOKEN")
    if not (repo and tok):
        print("ISSUE:", title); return
    req = urllib.request.Request(f"https://api.github.com/repos/{repo}/issues", method="POST",
                                 data=json.dumps({"title": title, "body": body, "labels": ["review"]}).encode(),
                                 headers={"Authorization": f"Bearer {tok}", "Accept": "application/vnd.github+json"})
    urllib.request.urlopen(req)


def check(form, items):
    """(review kind or None, corporate signal or None) for one filing."""
    its = [i.strip() for i in str(items).split(",") if i.strip()]
    hits = [f"{i} {MATERIAL[i]}" for i in its if i in MATERIAL]
    review = "annual" if form in ("10-K", "10-K/A") else "event" if form == "8-K" and hits else "quarterly" if form == "10-Q" else None
    corp = None
    if form in CORP_FORMS:
        corp = f"Form {form}"
    elif form == "8-K" and CORP_ITEMS & set(its):
        corp = "8-K items " + ", ".join(f"{i} {MATERIAL[i]}" for i in its if i in CORP_ITEMS)
    return review, corp, hits


def main():
    seen = json.load(open(STATE)) if os.path.exists(STATE) else {}
    evs = events()
    wc, rnd = held(evs, "wc"), held(evs, "random")
    for cid in sorted(wc | rnd):
        c = company(evs, cid)
        if not c.get("cik"):
            print(f"{cid}: no SEC number, not watched"); continue
        try:
            sub = get(f"https://data.sec.gov/submissions/CIK{int(c['cik']):010d}.json")
        except Exception as ex:
            print(f"{c.get('ticker')}: EDGAR not reachable ({ex}); tried again on the next run"); continue
        r = sub["filings"]["recent"]
        first = min(e["date"] for e in evs if e.get("id") == cid or e.get("new_id") == cid)
        where = " and ".join(n for n, s_ in (("Random", rnd), ("Warren–Charlie", wc)) if cid in s_)
        for form, acc, date, items in zip(r["form"], r["accessionNumber"], r["filingDate"], r.get("items", [""] * len(r["form"]))):
            if acc in seen.get(cid, []) or date < first:
                continue
            url = f"https://www.sec.gov/Archives/edgar/data/{int(c['cik'])}/{acc.replace('-', '')}/"
            review, corp, hits = check(form, items)
            if cid in wc and review == "annual":
                issue(f"Annual review due: {c['ticker']} ({date})", f"New {form} filed {date}: {url}\nRun the research job (rule R1), then record the review.")
            elif cid in wc and review == "event":
                issue(f"Event review due: {c['ticker']} ({date})", f"8-K filed {date} with items: {', '.join(hits)}\n{url}\nRule R2.")
            elif cid in wc and review == "quarterly":
                print(f"{c['ticker']}: 10-Q {date} to read (R3) {url}")
            if corp:
                issue(f"Corporate event check: {c['ticker']} ({date})",
                      f"{corp} filed {date} for {c.get('name', cid)}, held in the {where} Portfolio: {url}\n"
                      "If a deal closed, the shares were delisted or the company went bankrupt, record it on the owner desk "
                      "(Record a corporate event): cash takeover at the deal price (RW2), stock merger with the acquirer's ticker and ratio (RW3), "
                      "delisting at the last trade or bankruptcy at zero (RW4). If nothing has happened yet, close this issue.")
            seen.setdefault(cid, []).append(acc)
    json.dump(seen, open(STATE, "w"), indent=0)


if __name__ == "__main__":
    main()
