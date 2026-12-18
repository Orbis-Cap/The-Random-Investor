"""The draw universe: every U.S.-listed common stock, fetched LIVE at the moment a draw is asked for
(freeze(live=True), called by draw.py request) from Nasdaq Trader's symbol directory, the list the
exchanges themselves publish and refresh through the day. If Nasdaq Trader can't be reached, Finnhub's
U.S. symbol list (an API already connected) stands in, and the request says so. Either way the list is
saved, hashed and put on the record BEFORE the random number exists, so it can't be chosen after.
The original source files are kept too (in data/universe/sources/, served by the site, and a copy in release "draw-sources"), with their hashes in the record.
Common stocks on NYSE, Nasdaq, NYSE American, NYSE Arca and Cboe; no funds (closed-end funds included),
ETFs, ETNs, warrants, rights, units, preferreds, notes, bonds, SPACs or test issues.
ADRs are excluded unless TRI_INCLUDE_ADR=1. The rule is U.S.-LISTED, not U.S.-based: a foreign
company whose ordinary shares trade directly on a U.S. exchange (Example Metals, say) is in."""
import datetime as dt, gzip, os, re, hashlib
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
FILTER_VERSION = "2026-12-18"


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
                   "preferreds, notes, bonds, SPACs, closed-end funds or test issues" + ("" if os.environ.get("TRI_INCLUDE_ADR") == "1" else "; no ADRs") + "; sorted by symbol")
    cc = cross_check(u, source)
    if cc:
        ev["cross_check"] = cc
    return add(ev)


def main():
    freeze(live=False)


if __name__ == "__main__":
    main()
