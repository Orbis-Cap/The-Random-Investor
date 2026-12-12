"""Friday: freeze the draw universe from Nasdaq Trader's symbol directory.
Common stocks on NYSE, Nasdaq, NYSE American, NYSE Arca and Cboe; no funds,
ETFs, warrants, rights, units, preferreds, notes, SPACs or test issues.
ADRs are excluded unless TRI_INCLUDE_ADR=1. The rule is U.S.-LISTED, not U.S.-based: a foreign
company whose ordinary shares trade directly on a U.S. exchange (Example Metals, say) is in."""
import os, re, hashlib
from common import ROOT, get, add, today

EXCLUDE = re.compile(r"\b(warrants?|rights?|units?|preferred|pfd|depositary\s+shares?\s+each|notes?\s+due|notes\b|debentures?|% |trust\s+preferred|fund\b|etf\b|etn\b|exchange[- ]traded|when[- ]issued|subordinated|senior\s+notes|capital\s+securities|beneficial\s+interest|closed[- ]end|acquisition\s+(corp|corporation|company|co\b|limited|ltd|inc|holdings))", re.I)
ADR = re.compile(r"\b(american\s+depositary|ads\b|adr\b|depositary\s+shares?)\b", re.I)


def parse(nasdaq_txt, other_txt, include_adr=False):
    out = {}
    for txt, sym_col, etf_col, test_col in ((nasdaq_txt, "Symbol", "ETF", "Test Issue"), (other_txt, "ACT Symbol", "ETF", "Test Issue")):
        lines = [l for l in txt.splitlines() if l and not l.startswith("File Creation Time")]
        head = lines[0].split("|")
        for l in lines[1:]:
            r = dict(zip(head, l.split("|")))
            name = r.get("Security Name", "")
            if r.get(etf_col) == "Y" or r.get(test_col) == "Y" or r.get("NextShares") == "Y":
                continue
            if EXCLUDE.search(name) or (ADR.search(name) and not include_adr):
                continue
            sym = r.get(sym_col, "").strip()
            if sym and re.fullmatch(r"[A-Z]{1,5}(\.[A-Z])?", sym.replace("$", "")):
                out[sym] = name.strip()
    return dict(sorted(out.items()))


def main():
    base = "https://www.nasdaqtrader.com/dynamic/SymDir/"
    n = get(base + "nasdaqlisted.txt", raw=True).decode()
    o = get(base + "otherlisted.txt", raw=True).decode()
    u = parse(n, o, os.environ.get("TRI_INCLUDE_ADR") == "1")
    body = "".join(f"{s}|{name}\n" for s, name in u.items())
    os.makedirs(os.path.join(ROOT, "data", "universe"), exist_ok=True)
    path = os.path.join(ROOT, "data", "universe", today() + ".txt")
    n = 2
    while os.path.exists(path):        # never overwrite a frozen list another event points to
        path = os.path.join(ROOT, "data", "universe", f"{today()}-{n}.txt"); n += 1
    open(path, "w").write(body)
    add(dict(type="universe", date=today(), file=os.path.relpath(path, ROOT), file_sha256=hashlib.sha256(body.encode()).hexdigest(),
             count=len(u), source="Nasdaq Trader nasdaqlisted.txt + otherlisted.txt"))


if __name__ == "__main__":
    main()
