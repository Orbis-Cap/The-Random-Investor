"""The draw universe: every U.S.-listed common stock, fetched LIVE at the moment a draw is asked for
(freeze(live=True), called by draw.py request) from Nasdaq Trader's symbol directory, the list the
exchanges themselves publish and refresh through the day. If Nasdaq Trader can't be reached, Finnhub's
U.S. symbol list (an API already connected) stands in, and the request says so. Either way the list is
saved, hashed and put on the record BEFORE the random number exists, so it can't be chosen after.
The original source files are kept too (in data/universe/sources/, served by the site, and a copy in release "draw-sources"), with their hashes in the record.
Every listed share on NYSE, Nasdaq, NYSE American, NYSE Arca and Cboe, blank-check shells and closed-end funds
included; no ETFs, ETNs, warrants, rights, shells' units, preferreds, notes, bonds or test issues.
The rule is U.S.-LISTED, not U.S.-based: a foreign company whose ordinary shares trade directly on a U.S.
exchange (Example Metals, say) is in, and so is one listed through American depositary shares (ADRs), the
U.S.-dollar receipts that trade here; its home-market shares never are."""
import datetime as dt, gzip, os, re, hashlib
from common import ROOT, get, add, today

# Only lines that are not a company's own shares are left out: ETFs, ETNs, warrants, rights, units of a shell (a share
# plus a warrant), preferreds, notes and bonds. Every listed share stays in, a blank-check shell, a closed-end fund, a
# partnership's common units and a foreign company's American depositary shares included: what is listed can be drawn,
# and one with too little to research ends in a Fail for missing evidence. Each word ends on a word boundary, so
# "United", "Unity" or "Rightmove" in a company's name never matches.
EXCLUDE = re.compile(r"\b(warrants?|rights?|preferred|preference\s+shares?|pfd|prd"
                     r"|(?<!american\s)(?<!global\s)deposit[ao]ry\s+shares?|dep\s+shs|notes?|debentures?"
                     r"|(mortgage\s+)?bonds?\s+(due|series)|mortgage\s+bonds?|etns?|trust\s+preferred|etfs?|exchange[- ]traded"
                     r"|when[- ]issued|subordinated|capital\s+securities|trust\s+securities|(?<!participation\s)(?<!unit\s)certificates?"
                     r"|strats|zones|capital\s+trust|due\s+(january|february|march|april|may|june|july|august|september|october|november"
                     r"|december|\d{4}))\b|%|\bseries\s+\d{4}-", re.I)
# A unit is left out when it is a shell's bundle of a share and a warrant or right; a partnership's or a trust's own
# units are its shares ("Common Units representing limited partner interests", "Units of Beneficial Interest").
UNIT = re.compile(r"\bunits?\b", re.I)
OWN_UNITS = re.compile(r"\b(common|depositary|partnership|beneficial|class\s+[a-z])\s+units?\b|\bunits?\s+(of\s+(beneficial|limited)|representing)", re.I)
# "Depositary" and "Depository" both appear in the exchanges' files, and so do ADS, ADSs, ADR and ADRs.
ADR = re.compile(r"\b(american\s+deposit[ao]ry|global\s+deposit[ao]ry|adss?\b|adrs?\b)", re.I)
SYMBOL = re.compile(r"[A-Z]{1,5}(\.[A-Z])?")      # a "$" marks a preferred share in the exchanges' files: never a common stock
FILTER_VERSION = "2026-12-23"
# The words that say a line is a company's own shares, and the ones that say it is something else even then. A word in
# the company's own name never decides it: "Preferred Bank - Common Stock" and "Unit Corporation Common Stock" are
# shares, "Warrants to purchase Common Stock" is not.
SHARE = re.compile(r"\b(common|ordinary|capital)\s+(stock|shares?)\b|\bshares?\s+of\s+beneficial\s+interest\b|\bcmn\s+shs\b|\bcommon\s+units?\b", re.I)
NOT_SHARE = re.compile(r"%|\bwarrants?\b|\brights?\b|(?<!common\s)(?<!partnership\s)\bunits?\s*(,|\(|each\b|consist)"
                       r"|\b(when|ex)[- ](issued|distribution)\b|\bnotes?\b|\bdebentures?\b|(?<!american\s)(?<!global\s)\bdeposit[ao]ry\s+shares?\b", re.I)
# A closed-end fund that holds preferreds is named for them ("Nuveen Preferred & Income Opportunities Fund"): its own
# shares are listed shares.
FUND = re.compile(r"\bfund\b|\bincome\s+(trust|fund)\b", re.I)
# Issuers with no shares at all whose debt the exchange lists under a share's name: the Tennessee Valley Authority is
# a federal corporation, and its listed "common stock" (TVC, TVE) are its power bonds.
NO_SHARES = re.compile(r"^tennessee\s+valley\s+authority\b", re.I)


def left_out(name, include_adr=True):
    """True if a security with this name is not a company's own listed share under the rule."""
    if NO_SHARES.search(name):
        return True
    if ADR.search(name):
        # a receipt for a foreign company's shares is its listed share (Brazil's banks list receipts for preferred shares,
        # their main traded equity); a warrant, right or note on one is not
        return bool(not include_adr or re.search(r"\b(warrants?|rights?|notes?)\b|%", name, re.I))
    if SHARE.search(name) or (FUND.search(name) and not re.search(r"\bseries\b|\bcumulative\b|\bterm\s+preferred\b", name, re.I)):
        return bool(NOT_SHARE.search(name))
    return bool(EXCLUDE.search(name) or (UNIT.search(name) and not OWN_UNITS.search(name)))


def parse(nasdaq_txt, other_txt, include_adr=True):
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
FINNHUB_TYPES = {"Common Stock", "ADR", "GDR", "Closed-End Fund", "REIT", "NY Reg Shrs", "Foreign Sh.", "Tracking Stk", "Royalty Trst", "Stapled Security", "MLP", "Ltd Part"}


def created(txt):
    """Nasdaq Trader stamps each file: 'File Creation Time: 1212202614:31|...' (mmddyyyyhh:mm, Eastern)."""
    m = re.search(r"File Creation Time:\s*(\d{2})(\d{2})(\d{4})(\d{2}):(\d{2})", txt)
    return f"{m[3]}-{m[1]}-{m[2]} {m[4]}:{m[5]} ET" if m else None


def parse_finnhub(rows, include_adr=True):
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
    errors = []
    try:
        n = get(NASDAQ + "nasdaqlisted.txt", raw=True)
        o = get(NASDAQ + "otherlisted.txt", raw=True)
        u = parse(n.decode(), o.decode())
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
            u = parse_finnhub(json.loads(raw))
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
            other = parse_finnhub(get(f"https://finnhub.io/api/v1/stock/symbol?exchange=US&token={os.environ['FINNHUB_API_KEY']}"))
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
              rule="Every listed share on NYSE, Nasdaq, NYSE American, NYSE Arca, Cboe and IEX, blank-check shells, closed-end funds, "
                   "partnerships' common units and foreign companies' American depositary shares included; no ETFs, ETNs, warrants, rights, "
                   "shells' units, preferreds, notes, bonds or test issues; sorted by symbol")
    cc = cross_check(u, source)
    if cc:
        ev["cross_check"] = cc
    return add(ev)


def main():
    freeze(live=False)


if __name__ == "__main__":
    main()
