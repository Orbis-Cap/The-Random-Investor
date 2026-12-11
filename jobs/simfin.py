"""SimFin cross-check (owner, 11 Dec): verification only, never the record.

The research pack's figures come from SEC filings, as restated by the judging date. SimFin's free data (restated today,
standardised) is used only to flag large differences for a person to look at. Nothing here changes a
figure, a test or a verdict. Key: SIMFIN_API_KEY (GitHub secret). Without it, the check is skipped.

  python3 jobs/simfin.py TICKER [--raw]     print SimFin's yearly revenue and net income
"""
import json, os, sys, urllib.parse, urllib.request

BASE = "https://backend.simfin.com/api/v3/companies/statements/compact"
FIELDS = {"revenue": ("Revenue",), "net_income": ("Net Income", "Net Income (Common)", "Net Income Available to Common Shareholders")}
TOLERANCE = 0.02


def fetch(ticker, statements="PL", period="FY"):
    key = os.environ.get("SIMFIN_API_KEY", "")
    if not key:
        return None
    q = urllib.parse.urlencode(dict(ticker=ticker, statements=statements, period=period))
    req = urllib.request.Request(f"{BASE}?{q}", headers={"Authorization": f"api-key {key}", "Accept": "application/json",
                                                         "User-Agent": "TRI research cross-check"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read())


def yearly(resp):
    """{figure: {fiscal_year: value}} from a compact response (one company, PL statement)."""
    out = {}
    companies = resp if isinstance(resp, list) else [resp]
    for c in companies:
        for st in c.get("statements", []) if isinstance(c, dict) else []:
            cols, rows = st.get("columns") or [], st.get("data") or []
            idx = {n: i for i, n in enumerate(cols)}
            fy = idx.get("Fiscal Year")
            if fy is None:
                continue
            for fig, names in FIELDS.items():
                col = next((idx[n] for n in names if n in idx), None)
                if col is None:
                    continue
                for r in rows:
                    if r[fy] is not None and r[col] is not None:
                        out.setdefault(fig, {})[int(r[fy])] = float(r[col])
    return out


def cross_check(ticker, history):
    """Notes on years where SimFin differs from the pack by more than 2%. Empty list = agrees or skipped."""
    if not ticker or not os.environ.get("SIMFIN_API_KEY"):
        return ["SimFin cross-check skipped (no key or ticker)"]
    try:
        sf = yearly(fetch(ticker))
    except Exception as ex:
        return [f"SimFin cross-check unavailable ({str(ex)[:80]})"]
    notes, compared = [], 0
    for fig, ys in sf.items():
        mine = history.get(fig) or {}
        for y, v in ys.items():
            m = mine.get(y, mine.get(str(y)))
            if m is None or not v:
                continue
            compared += 1
            if abs(m - v) > TOLERANCE * abs(v):
                notes.append(f"{fig} {y}: filings {m:,.0f}, SimFin {v:,.0f} (SimFin restates; a restatement, discontinued "
                             f"operations or a reading error can explain it). Figures used: the filings'.")
    return [f"SimFin cross-check: {compared} year-figures compared, {len(notes)} differ by more than 2%"] + notes


if __name__ == "__main__":
    r = fetch(sys.argv[1])
    if "--raw" in sys.argv:
        print(json.dumps(r)[:3000])
    print(json.dumps(yearly(r) if r is not None else "no SIMFIN_API_KEY", indent=1))
