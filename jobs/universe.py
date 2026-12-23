"""The draw universe: every U.S.-listed common stock, fetched LIVE at the moment a draw is asked for
(freeze(live=True), called by draw.py request) from Nasdaq Trader's symbol directory, the list the
exchanges themselves publish and refresh through the day. If Nasdaq Trader can't be reached, Finnhub's
U.S. symbol list (an API already connected) stands in, and the request says so. Either way the list is
saved, hashed and put on the record BEFORE the random number exists, so it can't be chosen after.
The original source files are kept too (in data/universe/sources/, served by the site, and a copy in release "draw-sources"), with their hashes in the record.
Common stocks on NYSE, Nasdaq, NYSE American, NYSE Arca and Cboe; no funds (closed-end funds included),
ETFs, ETNs, warrants, rights, units, preferreds, notes, bonds, SPACs or other blank-check shells, or test issues (shells and funds known by their SEC filings, see SEC_KINDS).
ADRs are excluded unless TRI_INCLUDE_ADR=1. The rule is U.S.-LISTED, not U.S.-based: a foreign
company whose ordinary shares trade directly on a U.S. exchange (Example Metals, say) is in."""
import datetime as dt, gzip, json, os, re, sys, time, hashlib
from common import ROOT, get, add, today

EXCLUDE = re.compile(r"\b(warrants?|rights?|units?|preferred|pfd|prd|depositary\s+shares?\s+each|dep\s+shs|notes?\s+due|notes\b|debentures?"
                     r"|(mortgage\s+)?bonds?\s+(due|series)|mortgage\s+bonds?|etns?\b|% |trust\s+preferred|funds?\b|etfs?\b|exchange[- ]traded"
                     r"|when[- ]issued|subordinated|senior\s+notes|capital\s+securities|trust\s+securities|certificates?\b|strats|zones\b"
                     r"|capital\s+trust\b|beneficial\s+(interest|ownership)|shs\s+of\s+bi\b|closed[- ]end|series\s+\d{4}-"
                     r"|due\s+(january|february|march|april|may|june|july|august|september|october|november|december|\d{4})\b"
                     r"|acquisition\s+(corp|corporation|company|co\b|limited|ltd|inc|holdings)|merger\s+(corp|corporation|company|limited|ltd|inc)"
                     r"|blank\s+check|spac\b|capital\s+corp(oration)?\.?\s+[ivx]+\b|capital\s+corp(oration)?\.?\s*(-\s*)?(class\s+a\s+)?ordinary)", re.I)
# "Depositary" and "Depository" both appear in the exchanges' files, and so do ADS, ADSs, ADR and ADRs.
ADR = re.compile(r"\b(american\s+deposit[ao]ry|deposit[ao]ry\s+(shares?|receipts?)|adss?\b|adrs?\b|each\s+representing)", re.I)
# Closed-end funds are listed as plain "Common Stock", so they are known by their names: a fund word before
# "Trust" (Municipal Income Trust), or a fund sponsor's name with a fund word. Property, mortgage and bank
# names are companies, never funds, whatever else they say.
FUND_TRUST = re.compile(r"\b(income|municipals?|muni|dividend|bond|credit|yield|duration|target\s+term|floating\s+rate|opportunit(y|ies)|premium"
                        r"|enhanced|strategic|equity|utility|resources|health\s+sciences|investment\s+grade|global|international|energy"
                        r"|tax[- ]advantaged)\b.*\btrust\b|\btrust\b.*\b(fund|portfolio|municipals?)\b", re.I)
NOT_FUND = re.compile(r"\b(realty|propert(y|ies)|real\s+estate|reit|residential|lodging|hospitality|healthcare\s+trust|bancorp|bank|financial|royalty)\b", re.I)
SPONSOR = re.compile(r"\b(blackrock|nuveen|eaton\s+vance|pimco|invesco|gamco|gabelli|western\s+asset|abrdn|aberdeen|cohen\s*&\s*steers|calamos"
                     r"|john\s+hancock|flaherty|kayne|tortoise|clearbridge|virtus|mfs|putnam|templeton|dws|allspring|saba|liberty\s+all[- ]star"
                     r"|royce|tekla|voya|neuberger|pgim|first\s+trust|doubleline|angel\s+oak|bancroft|ellsworth|rivernorth|guggenheim|cornerstone"
                     r"|highland|barings|duff\s*&\s*phelps|federated|franklin|lazard|pioneer|oxford\s+lane|eagle\s+point|special\s+opportunities"
                     r"|swiss\s+helvetia|central\s+securities|general\s+american\s+investors|tri[- ]continental|source\s+capital|adams\s+(diversified|natural)"
                     r"|mexico\s+fund|japan\s+smaller|korea\s+fund|taiwan\s+fund|india\s+fund|china\s+fund|asa\s+gold|sprott\s+focus|ofs\s+credit)\b", re.I)
SPONSOR_WORD = re.compile(r"\b(trust|fund|portfolio|income|municipal|opportunit|strateg|dividend|yield|credit|global|natural|investors|securities|focus"
                          r"|diversified|utility|equity|precious)", re.I)
SYMBOL = re.compile(r"[A-Z]{1,5}(\.[A-Z])?")      # a "$" marks a preferred share in the exchanges' files: never a common stock
FILTER_VERSION = "2026-12-22"
# Names alone can't tell a blank-check shell (Cantor Equity Partners IV, Gores Holdings XI) or a fund that is listed as
# "Common Stock" (Pearl Diver Credit Company) from a company. The SEC's own filings can: a shell carries the industry
# code 6770 (blank checks), and a registered fund files the reports only funds file (N-CSR shareholder reports, NPORT-P
# portfolio reports, N-CEN). A business development company files none of those (it reports on 10-K like a company), is
# marked "bdc" by its N-54A election and stays in the draw. What each listed company is, by its SEC filings, is kept here
# and refreshed every night, so the draw only has to look up the few that listed since.
SEC_KINDS = os.path.join(ROOT, "data", "universe", "sec-kinds.json")
# N-PX is NOT a fund form: since 2024 every institutional manager files it (banks, insurers, Amazon, Nvidia), and N-54C
# withdraws a BDC election. Each entry keeps the forms of these kinds it saw, so a change here re-sorts without a re-read.
FUND_FORMS = {"N-CSR", "N-CSRS", "NPORT-P", "N-CEN", "N-30D"}
BDC_FORMS = {"N-54A"}
SEEN_FORMS = FUND_FORMS | BDC_FORMS | {"N-54C", "N-PX", "N-2"}
UNCHECKED_MAX = 0.02   # a draw refuses a list with more than this share of stocks the SEC table couldn't vouch for
SHELL_SIC = {"6770"}
STALE_DAYS = 30      # a shell that found its company changes its industry code, so each entry is read again after this


RECENT_DAYS = 730   # a fund form counts only if filed in the last two years: a former fund that became a company
                    # (Global Self Storage, Seven Hills Realty) still has old N-CSRs among its filings


def kind_of(sub, now=None):
    """'shell', 'fund', 'bdc' (kept in) or 'company', from a company's SEC submissions record."""
    return kind_from(str(sub.get("sic") or ""), forms_of(sub), now)


def forms_of(sub):
    """{form: latest filing date} for the forms that tell a fund or a BDC from a company."""
    rec = sub.get("filings", {}).get("recent", {}) or {}
    out = {}
    for f, d in zip(rec.get("form") or [], rec.get("filingDate") or []):
        if f in SEEN_FORMS and d > out.get(f, ""):
            out[f] = d
    return dict(sorted(out.items()))


def kind_from(sic, forms, now=None):
    now = now or dt.date.today().isoformat()
    since = (dt.date.fromisoformat(now) - dt.timedelta(days=RECENT_DAYS)).isoformat()
    recent = {f for f, d in forms.items() if d >= since}
    if sic in SHELL_SIC:
        return "shell"
    if recent & FUND_FORMS:
        return "fund"
    return "bdc" if set(forms) & BDC_FORMS and "N-54C" not in forms else "company"


def load_kinds():
    """The saved table. An entry saved before entries kept their forms is read again (its kind may rest on a form that
    no longer counts); one that has them is re-sorted under the current rules."""
    try:
        kinds = json.load(open(SEC_KINDS))
    except (OSError, ValueError):
        return {}
    return {t: dict(v, kind=kind_from(v.get("sic", ""), v["forms"])) for t, v in kinds.items() if isinstance(v.get("forms"), dict)}


def sec_ciks(fetch=None):
    fetch = fetch or get
    """Ticker -> 10-digit CIK, from the SEC's list (class letters written with "-" there, "." in the exchanges' files)."""
    return {v["ticker"].upper().replace("-", "."): str(v["cik_str"]).zfill(10) for v in fetch("https://www.sec.gov/files/company_tickers.json").values()}


def refresh_kinds(tickers, limit, fetch=None, now=None, ciks=None):
    """Look up what each ticker is, newest listings and oldest lookups first, up to limit SEC requests (they allow ten a
    second; this keeps under eight). Saves and returns the table {ticker: {cik, kind, sic, checked}}."""
    fetch, now = fetch or get, now or dt.date.today().isoformat()
    kinds = load_kinds()
    ciks = ciks or sec_ciks(fetch)
    old = (dt.date.fromisoformat(now) - dt.timedelta(days=STALE_DAYS)).isoformat()
    todo = sorted((t for t in tickers if t in ciks and (t not in kinds or kinds[t].get("cik") != ciks[t] or kinds[t]["checked"] < old)),
                  key=lambda t: kinds.get(t, {}).get("checked", ""))
    for t in todo[:limit]:
        try:
            sub = fetch(f"https://data.sec.gov/submissions/CIK{ciks[t]}.json")
        except Exception as e:
            print(f"{t}: SEC lookup failed ({e}); tried again next time")
            continue
        kinds[t] = dict(cik=ciks[t], kind=kind_of(sub, now), sic=str(sub.get("sic") or ""), forms=forms_of(sub), checked=now)
        time.sleep(0.13)
    for t in [t for t in kinds if t not in tickers]:
        del kinds[t]                       # no longer listed
    os.makedirs(os.path.dirname(SEC_KINDS), exist_ok=True)
    with open(SEC_KINDS, "w") as f:
        json.dump(dict(sorted(kinds.items())), f, indent=0)
    return kinds


def sec_filter(u, limit=400, fetch=None):
    """(kept, left_out, note): drops the shells and funds the SEC's records show. A ticker the SEC lists no company for
    stays in (note: no_sec_record); one it lists but that couldn't be looked up in time stays in too, and is counted as
    not_checked, which a live draw refuses past UNCHECKED_MAX."""
    ciks = None
    try:
        ciks = sec_ciks(fetch)
        kinds = refresh_kinds(u, limit, fetch, ciks=ciks)
    except Exception as e:
        kinds = load_kinds()
        print("SEC lookup failed:", e)
    out = {t: kinds[t]["kind"] for t in u if kinds.get(t, {}).get("kind") in ("shell", "fund")}
    kept = {t: n for t, n in u.items() if t not in out}
    note = dict(shells=sum(1 for k in out.values() if k == "shell"), funds=sum(1 for k in out.values() if k == "fund"),
                not_checked=sum(1 for t in kept if t not in kinds and (ciks is None or t in ciks)),
                no_sec_record=0 if ciks is None else sum(1 for t in kept if t not in ciks),
                how="SEC EDGAR: industry code 6770 (blank check) is a shell; a filer of the reports only registered funds "
                    "file (N-CSR, NPORT-P, N-CEN) is a fund; business development companies stay in")
    return kept, out, note


def is_fund(name):
    if NOT_FUND.search(name):
        return False
    return bool(FUND_TRUST.search(name) or (SPONSOR.search(name) and SPONSOR_WORD.search(name)))


def left_out(name, include_adr=False):
    """True if a security with this name is not a common stock under the rule."""
    return bool(EXCLUDE.search(name) or (ADR.search(name) and not include_adr) or is_fund(name))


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
            if left_out(name, include_adr):
                continue
            sym = r.get(sym_col, "").strip()
            if sym and SYMBOL.fullmatch(sym):
                out[sym] = name.strip()
    return dict(sorted(out.items()))


NASDAQ = "https://www.nasdaqtrader.com/dynamic/SymDir/"
LISTED_MICS = {"XNYS": "NYSE", "XNAS": "Nasdaq", "XASE": "NYSE American", "ARCX": "NYSE Arca", "BATS": "Cboe BZX", "IEXG": "IEX"}
FINNHUB_TYPES = {"Common Stock", "REIT", "NY Reg Shrs", "Foreign Sh.", "Tracking Stk", "Royalty Trst", "Stapled Security", "MLP", "Ltd Part"}


def created(txt):
    """Nasdaq Trader stamps each file: 'File Creation Time: 1212202614:31|...' (mmddyyyyhh:mm, Eastern)."""
    m = re.search(r"File Creation Time:\s*(\d{2})(\d{2})(\d{4})(\d{2}):(\d{2})", txt)
    return f"{m[3]}-{m[1]}-{m[2]} {m[4]}:{m[5]} ET" if m else None


def parse_finnhub(rows, include_adr=False):
    """Finnhub /stock/symbol?exchange=US rows -> {symbol: name}: listed on a U.S. exchange (not OTC), a
    common-stock type, and the same name filters as the Nasdaq Trader list."""
    out = {}
    for r in rows:
        sym, name = (r.get("symbol") or "").strip(), (r.get("description") or "").strip()
        if r.get("mic") not in LISTED_MICS or r.get("type") not in FINNHUB_TYPES:
            continue
        if left_out(name, include_adr):
            continue
        if sym and SYMBOL.fullmatch(sym):
            out[sym] = name
    return dict(sorted(out.items()))


def body_of(u):
    return "".join(f"{s}|{name}\n" for s, name in u.items())


def fetch():
    """(universe, source, files): files maps a source file name to its bytes. Nasdaq Trader first;
    Finnhub only if Nasdaq Trader fails. Raises if neither answers (never falls back to an old list)."""
    adr = os.environ.get("TRI_INCLUDE_ADR") == "1"
    errors = []
    try:
        n = get(NASDAQ + "nasdaqlisted.txt", raw=True)
        o = get(NASDAQ + "otherlisted.txt", raw=True)
        u = parse(n.decode(), o.decode(), adr)
        if len(u) < 3000:
            raise ValueError(f"only {len(u)} stocks: the files look cut short")
        return u, "Nasdaq Trader symbol directory (nasdaqlisted.txt + otherlisted.txt)", {"nasdaqlisted.txt": n, "otherlisted.txt": o}
    except Exception as e:
        errors.append(f"Nasdaq Trader: {e}")
    key = os.environ.get("FINNHUB_API_KEY")
    if key:
        try:
            raw = get(f"https://finnhub.io/api/v1/stock/symbol?exchange=US&token={key}", raw=True)
            import json
            u = parse_finnhub(json.loads(raw), adr)
            if len(u) < 3000:
                raise ValueError(f"only {len(u)} stocks")
            return u, "Finnhub U.S. symbol list (Nasdaq Trader could not be reached: " + errors[0][:200] + ")", {"finnhub-us-symbols.json": raw}
        except Exception as e:
            errors.append(f"Finnhub: {e}")
    raise RuntimeError("no live ticker list could be fetched; " + "; ".join(errors))


def cross_check(u, source):
    """How the list compares with the other connected source (counts only; it never changes the list)."""
    try:
        if source.startswith("Nasdaq") and os.environ.get("FINNHUB_API_KEY"):
            other = parse_finnhub(get(f"https://finnhub.io/api/v1/stock/symbol?exchange=US&token={os.environ['FINNHUB_API_KEY']}"),
                                  os.environ.get("TRI_INCLUDE_ADR") == "1")
            name = "Finnhub"
        else:
            return None
    except Exception as e:
        return dict(against="Finnhub", error=str(e)[:200])
    a, b = set(u), set(other)
    return dict(against=name, in_both=len(a & b), only_in_list=len(a - b), only_in_other=len(b - a))


def freeze(live=False):
    """Fetch, save and record the universe now. Returns the universe event."""
    now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    u, source, files = fetch()
    u, dropped, sec_note = sec_filter(u)
    if live and sec_note["not_checked"] > UNCHECKED_MAX * len(u):
        # never draw from a list the shell and fund check couldn't cover: no request is recorded, the run fails and the
        # watchdog reports it; asking again once the SEC answers (or after the nightly refresh) draws as normal
        raise RuntimeError(f"{sec_note['not_checked']} of {len(u)} stocks couldn't be checked against the SEC's records "
                           "for shells and funds; not drawing from an unchecked list")
    body = body_of(u)
    stamp = now.strftime("%Y-%m-%d-%H%M%S")
    os.makedirs(os.path.join(ROOT, "data", "universe"), exist_ok=True)
    path = os.path.join(ROOT, "data", "universe", (stamp if live else today()) + ".txt")
    n = 2
    while os.path.exists(path):        # never overwrite a frozen list another event points to
        path = os.path.join(ROOT, "data", "universe", f"{stamp if live else today()}-{n}.txt"); n += 1
    open(path, "w").write(body)
    src = {}
    keep = os.path.join(ROOT, "data", "universe", "sources")   # kept in the repo and served by the site; a copy also goes to the "draw-sources" release
    os.makedirs(keep, exist_ok=True)
    for name, raw in files.items():
        h = hashlib.sha256(raw).hexdigest()
        with open(os.path.join(keep, f"{h[:16]}-{name}.gz"), "wb") as f:
            f.write(gzip.compress(raw, mtime=0))
        src[name] = dict(sha256=h, bytes=len(raw), **({"created": created(raw.decode(errors="replace"))} if name.endswith(".txt") else {}),
                         kept_as=f"draw-sources/{h[:16]}-{name}.gz")
    ev = dict(type="universe", date=today(), file=os.path.relpath(path, ROOT), file_sha256=hashlib.sha256(body.encode()).hexdigest(),
              count=len(u), source=source, sources=src, fetched_at=now.isoformat().replace("+00:00", "Z"), live=live, filter_version=FILTER_VERSION,
              rule="U.S.-listed common stocks on NYSE, Nasdaq, NYSE American, NYSE Arca, Cboe and IEX; no funds, ETFs, warrants, rights, units, "
                   "preferreds, notes, bonds, SPACs or other blank-check shells, closed-end funds or test issues" + ("" if os.environ.get("TRI_INCLUDE_ADR") == "1" else "; no ADRs") + "; sorted by symbol")
    ev["left_out_by_sec"] = dict(sec_note, tickers=dict(sorted(dropped.items())))
    cc = cross_check(u, source)
    if cc:
        ev["cross_check"] = cc
    return add(ev)


def main():
    if sys.argv[1:2] == ["kinds"]:      # the nightly refresh: every listed stock, a share of them each night
        u, _, _ = fetch()
        k = refresh_kinds(u, int(sys.argv[2]) if len(sys.argv) > 2 else 1500)
        print(f"{len(k)} of {len(u)} listed stocks looked up;", sum(1 for v in k.values() if v["kind"] == "shell"), "shells,",
              sum(1 for v in k.values() if v["kind"] == "fund"), "funds,", sum(1 for v in k.values() if v["kind"] == "bdc"), "business development companies (kept in)")
        return
    freeze(live=False)


if __name__ == "__main__":
    main()
