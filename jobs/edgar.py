"""Weekdays: watch SEC EDGAR for each Warren–Charlie holding.
A new 10-K opens an "Annual review due" issue (R1); material 8-K items open an
"Event review due" issue (R2); a 10-Q is listed for reading (R3). Reviews are
then researched (jobs/research.py) and decided by the owner. Nothing is sold
automatically: Warren–Charlie exits need a review event with rule X1–X4."""
import json, os, urllib.request
from common import ROOT, get, events, held, company

MATERIAL = {"1.01": "material agreement", "1.03": "bankruptcy", "2.01": "acquisition or disposal", "2.06": "impairment",
            "3.01": "delisting notice", "4.02": "restatement", "5.01": "change in control", "5.02": "CEO/CFO/director change"}
STATE = os.path.join(ROOT, "data", "edgar-seen.json")


def issue(title, body):
    repo, tok = os.environ.get("GITHUB_REPOSITORY"), os.environ.get("GITHUB_TOKEN")
    if not (repo and tok):
        print("ISSUE:", title); return
    req = urllib.request.Request(f"https://api.github.com/repos/{repo}/issues", method="POST",
                                 data=json.dumps({"title": title, "body": body, "labels": ["review"]}).encode(),
                                 headers={"Authorization": f"Bearer {tok}", "Accept": "application/vnd.github+json"})
    urllib.request.urlopen(req)


def main():
    seen = json.load(open(STATE)) if os.path.exists(STATE) else {}
    evs = events()
    for cid in sorted(held(evs, "wc")):
        c = company(evs, cid)
        if not c.get("cik"):
            continue
        sub = get(f"https://data.sec.gov/submissions/CIK{c['cik']}.json")
        r = sub["filings"]["recent"]
        for form, acc, date, items in zip(r["form"], r["accessionNumber"], r["filingDate"], r.get("items", [""] * len(r["form"]))):
            if acc in seen.get(cid, []) or date < min(e["date"] for e in evs if e.get("id") == cid):
                continue
            url = f"https://www.sec.gov/Archives/edgar/data/{int(c['cik'])}/{acc.replace('-', '')}/"
            hits = [f"{i} {MATERIAL[i]}" for i in str(items).split(",") if i.strip() in MATERIAL]
            if form in ("10-K", "10-K/A"):
                issue(f"Annual review due: {c['ticker']} ({date})", f"New {form} filed {date}: {url}\nRun the research job (rule R1), then record the review.")
            elif form == "8-K" and hits:
                issue(f"Event review due: {c['ticker']} ({date})", f"8-K filed {date} with items: {', '.join(hits)}\n{url}\nRule R2.")
            elif form == "10-Q":
                print(f"{c['ticker']}: 10-Q {date} to read (R3) {url}")
            seen.setdefault(cid, []).append(acc)
    json.dump(seen, open(STATE, "w"), indent=0)


if __name__ == "__main__":
    main()
