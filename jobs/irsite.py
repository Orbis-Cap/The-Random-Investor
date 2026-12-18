"""The company's own investor-relations website, as a source beside its SEC filings (owner, 12 Dec 2026).

The owner's request: when the annual report or other documents aren't available on SEC EDGAR (or are
incomplete), find the company's website by search, go through its whole investor-relations site, and
judge using the reports there. This module does the finding and the reading; the models judge, as always,
from the evidence pack, so every run and the reviewer see the same documents (protocol section 1e).

Rules (protocol 1e):
  - Trust. Only the company's own website: its domain must be the one the company gives the SEC
    (EDGAR's website fields) or names in its own filings. A domain found only by search must also
    appear in the company's filings, or it is not used. https only. Documents may be hosted elsewhere
    (an IR provider's file store) only when a page on the company's own site links to them.
  - No hindsight. A document is used only if a published date on or before the judging date can be
    shown from the page that lists it or from the file itself (PDF dates). The fetch date never counts.
    If any date found is later than the judging date (a file changed later), the document is not used.
    Undated documents are listed, not read.
  - Kept as read. Every document read is hashed (sha256); its page-marked text is saved in the
    research folder, and the original file is kept in the private repo (TRI-private, branch web-sources, named by hash),
    so the verdict's source can't change under it.
  - Labelled. Each document carries source "company website (not filed with the SEC)", and the
    cards say so.
  - Polite. robots.txt is obeyed, one request at a time with a pause, and a page budget.
"""
import datetime as dt, hashlib, html, io, json, os, re, sys, time, urllib.error, urllib.parse, urllib.request, urllib.robotparser
from html.parser import HTMLParser

UA = "Mozilla/5.0 (compatible; TRI-research/1.0; personal research, low volume)"
PAUSE = float(os.environ.get("TRI_WEB_PAUSE", "1.0"))
MAX_PAGES = int(os.environ.get("TRI_WEB_PAGES", "150"))
MAX_BYTES = 60 * 1024 * 1024
SOURCE = "company website (not filed with the SEC)"

# Hosts that are never the company's own site, even when a filing names them
NOT_COMPANY = re.compile(r"(^|\.)(sec\.gov|sedar(plus)?\.ca|w3\.org|xbrl\.org|fasb\.org|ifrs\.org|pcaobus\.org|nyse\.com|nasdaq\.com|tsx\.com|tmx\.com|"
                         r"computershare\.com|astfinancial\.com|equiniti\.com|broadridge\.com|proxyvote\.com|google\.com|linkedin\.com|twitter\.com|x\.com|"
                         r"facebook\.com|youtube\.com|instagram\.com|bloomberg\.com|reuters\.com|businesswire\.com|globenewswire\.com|prnewswire\.com|"
                         r"newswire\.ca|cnw\.ca|gov|gc\.ca|europa\.eu|iso\.org|who\.int|un\.org|microsoft\.com|adobe\.com|apple\.com\.au|"
                         r"kpmg\.\w+|pwc\.\w+|ey\.com|deloitte\.\w+|bdo\.\w+|grantthornton\.\w+|mnp\.ca|rsmus\.com|bakertilly\.\w+|"
                         r"tsxtrust\.com|odysseytrust\.com|continentalstock\.com|amstock\.com|vstocktransfer\.com|q4inc\.com|q4cdn\.com|notified\.com|"
                         r"issuerdirect\.com|gcs-web\.com|edgar-online\.com|sedi\.ca|osc\.ca|bcsc\.bc\.ca|asx\.com\.au|lse\.co\.uk|"
                         r"blakes\.com|osler\.com|torys\.com|mccarthy\.ca|stikeman\.com|dentons\.com|bennettjones\.com|goodmans\.ca|fasken\.com|"
                         r"skadden\.com|sullcrom\.com|davispolk\.com|cravath\.com|lw\.com|kirkland\.com|weil\.com|sidley\.com|"
                         r"spglobal\.com|moodys\.com|fitchratings\.com|investing\.com|yahoo\.com|morningstar\.com|wikipedia\.org)$")
TWO_PART = {"co.uk", "com.au", "co.jp", "com.br", "co.za", "com.mx", "co.nz", "com.sg", "com.hk", "co.in", "com.cn", "co.il", "com.ar"}
IR_PATH = re.compile(r"invest|/ir(/|$|-)|^ir\.|financial|report|filing|document|annual|governance|circular|proxy|agm|meeting|shareholder|stockholder|"
                     r"letter|archive|results|quarterly|disclosure|sustainab|esg", re.I)
DOCS_PATH = re.compile(r"financ|report|filing|document|annual|circular|proxy|letter|sec-|regulatory|agm|meeting", re.I)
SKIP_PATH = re.compile(r"\.(jpg|jpeg|png|gif|svg|webp|mp4|mp3|zip|xlsx?|docx?|pptx?|css|js|ico|xml|rss)(\?|$)|/(news|press|media|events?|webcast|careers?|jobs|contact|"
                       r"privacy|terms|legal-notice|cookie|login|search|tag|category)(/|$)|mailto:|tel:|javascript:", re.I)
NOT_DOC = re.compile(r"downloadical|ical|calendar|\.ics(\?|$)", re.I)
DOC_LINK = re.compile(r"\.pdf(\?|#|$)|/download|/files/|doc_financials|/static-files/|/getdoc|/document/|attachment", re.I)

TYPES = [   # (type, pattern on link text + URL), first match wins
    ("annual_information_form", r"annual\s*information\s*form|\baif\b"),
    ("circular", r"information\s*circular|proxy\s*(statement|circular)|notice\s*of\s*(annual\s*)?meeting|def\s*14a"),
    ("letter", r"letter\s*to\s*(our\s*)?(share|stock)holders|shareholder\s*letter|chairman.?s\s*letter|ceo.?s?\s*letter|message\s*from\s*(the|our)\s*(ceo|chair|president)"),
    ("annual_report", r"annual\s*report|integrated\s*report|\b10-?k\b|\b20-?f\b|\b40-?f\b"),
    ("mda", r"\bmd\s*&?\s*a\b|management.?s\s*discussion"),
    ("financial_statements", r"financial\s*statements|annual\s*(financial\s*)?results|year[- ]end\s*(financial\s*)?(statements|results)"),
    ("sustainability", r"sustainab|\besg\b|responsib|climate|tcfd"),
    ("presentation", r"presentation|investor\s*day|fact\s*sheet"),
]
QUARTERLY = re.compile(r"\bq[1-4]\b|first\s*quarter|second\s*quarter|third\s*quarter|interim|quarterly|three\s*months|six\s*months|nine\s*months", re.I)
MONTHS = "january|february|march|april|may|june|july|august|september|october|november|december|jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec"
DATE_RES = [
    re.compile(r"\b(" + MONTHS + r")\.?\s+(\d{1,2}),?\s+((?:19|20)\d\d)\b", re.I),        # March 4, 2024
    re.compile(r"\b(\d{1,2})\s+(" + MONTHS + r")\.?,?\s+((?:19|20)\d\d)\b", re.I),        # 4 March 2024
    re.compile(r"\b((?:19|20)\d\d)-(\d\d)-(\d\d)\b"),                                       # 2024-03-04
]
MNUM = {m: i for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"], 1)}


def _month(s):
    s = s.lower().rstrip(".")
    return next((n for m, n in MNUM.items() if m.startswith(s[:3])), None)


def dates_in(text):
    """Every calendar date written in the text, as ISO strings."""
    out = []
    for i, r in enumerate(DATE_RES):
        for m in r.finditer(text or ""):
            try:
                if i == 0:
                    d = dt.date(int(m.group(3)), _month(m.group(1)), int(m.group(2)))
                elif i == 1:
                    d = dt.date(int(m.group(3)), _month(m.group(2)), int(m.group(1)))
                else:
                    d = dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
                out.append((m.start(), d.isoformat()))
            except (TypeError, ValueError):
                pass
    return out


def site_of(host):
    """The registrable domain: tripleflagpm.com for ir.tripleflagpm.com."""
    parts = (host or "").lower().strip(".").split(".")
    if parts and parts[0] == "www":
        parts = parts[1:]
    n = 3 if ".".join(parts[-2:]) in TWO_PART else 2
    return ".".join(parts[-n:])


# ------------------------------------------------------------------ fetching
class Fetcher:
    def __init__(self, log=print):
        self.robots, self.count, self.log, self.last = {}, 0, log, 0.0
        self.browser, self.pw = None, None
        self.render_ok = os.environ.get("TRI_WEB_RENDER", "1") != "0"

    def render(self, url):
        """The page as a browser shows it, after its scripts run (most investor sites load their
        document lists with JavaScript). Returns html or None when no browser is available."""
        if not self.render_ok:
            return None
        if not self.allowed(url):
            raise PermissionError("robots.txt disallows")
        try:
            if not self.browser:
                from playwright.sync_api import sync_playwright
                self.pw = sync_playwright().start()
                self.browser = self.pw.chromium.launch()
            wait = self.last + PAUSE - time.time()
            if wait > 0:
                time.sleep(wait)
            pg = self.browser.new_page(user_agent=UA)
            try:
                pg.goto(url, wait_until="load", timeout=45000)
                try:
                    pg.wait_for_load_state("networkidle", timeout=8000)
                except Exception:
                    pass                     # sites that keep polling never go idle; what loaded is enough
                pg.wait_for_timeout(1000)
                if not pg.url.startswith("https://"):
                    raise ValueError("redirected to http")
                return pg.content(), pg.url
            finally:
                pg.close(); self.last = time.time(); self.count += 1
        except ImportError:
            self.render_ok = False
            self.log("  no browser available; reading pages without running their scripts")
            return None

    def close(self):
        try:
            if self.browser:
                self.browser.close(); self.pw.stop()
        except Exception:
            pass

    def allowed(self, url):
        p = urllib.parse.urlsplit(url)
        key = p.scheme + "://" + p.netloc
        if key not in self.robots:
            rp = urllib.robotparser.RobotFileParser()
            try:
                body = self.get(key + "/robots.txt", check=False, limit=500_000)[0].decode("utf-8", "replace")
                rp.parse(body.splitlines())
            except Exception:
                rp.parse([])            # no robots.txt: allowed
            self.robots[key] = rp
        return self.robots[key].can_fetch(UA, url)

    def get(self, url, check=True, limit=MAX_BYTES):
        """(bytes, final url, headers). https only; a redirect to http is refused."""
        if not url.startswith("https://"):
            raise ValueError("not https")
        if check and not self.allowed(url):
            raise PermissionError("robots.txt disallows")
        wait = self.last + PAUSE - time.time()
        if wait > 0:
            time.sleep(wait)
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html,application/pdf,*/*;q=0.8", "Accept-Language": "en"})
        try:
            with urllib.request.urlopen(req, timeout=40) as r:
                final = r.geturl()
                if not final.startswith("https://"):
                    raise ValueError("redirected to http")
                data = r.read(limit + 1)
                if len(data) > limit:
                    raise ValueError("file too large")
                return data, final, dict(r.headers)
        finally:
            self.last = time.time(); self.count += 1


class Links(HTMLParser):
    """Links with their text and the text around them (for the date a listing shows)."""
    BLOCK = {"p", "div", "li", "tr", "td", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article", "table", "br", "span", "time"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.chunks, self.links, self.open, self.title, self._t, self.hidden = [], [], [], "", False, 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("script", "style", "noscript"):
            self.hidden += 1
        if tag == "title":
            self._t = True
        if tag in self.BLOCK:
            self.chunks.append("\n")
        if tag == "time" and a.get("datetime"):
            self.chunks.append(" " + a["datetime"][:10] + " ")
        if tag == "a" and a.get("href"):
            self.open.append(dict(href=a["href"], at=len(self.chunks), text=[a.get("title") or "", a.get("aria-label") or ""]))

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript"):
            self.hidden = max(0, self.hidden - 1)
        if tag == "title":
            self._t = False
        if tag == "a" and self.open:
            l = self.open.pop(); l["end"] = len(self.chunks); self.links.append(l)
        if tag in self.BLOCK:
            self.chunks.append("\n")

    def handle_data(self, d):
        if self._t:
            self.title += d
            return
        if self.hidden:
            return
        self.chunks.append(d)
        for l in self.open:
            l["text"].append(d)

    def results(self, base):
        out = []
        for l in self.links:
            href = html.unescape(l["href"]).strip()
            url = urllib.parse.urljoin(base, href).split("#")[0]
            if not url.startswith("http"):
                continue
            text = re.sub(r"\s+", " ", " ".join(l["text"])).strip()
            ctx = re.sub(r"\s+", " ", "".join(self.chunks[max(0, l["at"] - 30):l.get("end", l["at"]) + 30])).strip()
            out.append(dict(url=url, text=text[:300], context=ctx[:600]))
        return out


def parse_links(raw, base):
    p = Links()
    try:
        p.feed(raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw)
    except Exception:
        pass
    return p.results(base), re.sub(r"\s+", " ", p.title).strip()


# ------------------------------------------------------------------ finding the site
def domains_in(text):
    """Website domains a filing names (www.example.com, https://example.com/...)."""
    out = {}
    for m in re.finditer(r"(?i)\b(?:https?://)?(?:www\.)((?:[a-z0-9-]+\.)+[a-z]{2,6})\b|\bhttps?://((?:[a-z0-9-]+\.)+[a-z]{2,6})\b", text or ""):
        d = site_of(m.group(1) or m.group(2))
        if d and not NOT_COMPANY.search(d) and "." in d:
            out[d] = out.get(d, 0) + 1
    return out


SEARCH = [("DuckDuckGo", "https://html.duckduckgo.com/html/?q="), ("Bing", "https://www.bing.com/search?q=")]


def search(query, fetch, log=print):
    """Result URLs from a web search (DuckDuckGo's plain page, then Bing). Results are only candidates:
    a domain is used only if the company's own SEC filings name it."""
    for name, base in SEARCH:
        try:
            raw = fetch.get(base + urllib.parse.quote(query), check=False)[0].decode("utf-8", "replace")
        except Exception as e:
            log(f"  {name} search unavailable: {str(e)[:100]}"); continue
        urls = []
        for m in re.finditer(r'href="([^"]+)"', raw):
            u = html.unescape(m.group(1))
            q = urllib.parse.parse_qs(urllib.parse.urlsplit(u).query).get("uddg")
            u = q[0] if q else u
            host = urllib.parse.urlsplit(u).netloc
            if u.startswith("https://") and not re.search(r"duckduckgo|bing\.|microsoft|msn\.com|go\.microsoft", host) and u not in urls:
                urls.append(u)
        log(f"  {name} search: {len(urls)} result link(s)")
        if urls:
            return urls[:20]
    return []


def find_site(name, sub, filing_text, fetch, log=print):
    """The company's own domain and where its investor pages start. Returns dict(domain, how, start, searched)."""
    named = domains_in(filing_text)
    sec_named = {}
    for k in ("website", "investorWebsite"):
        v = (sub or {}).get(k) or ""
        if v:
            d = site_of(urllib.parse.urlsplit(v if "//" in v else "https://" + v).netloc)
            if d:
                sec_named[d] = v
    trusted = list(dict.fromkeys(list(sec_named) + sorted(named, key=lambda d: -named[d])))
    how = {d: ("given to the SEC (EDGAR)" if d in sec_named else f"named {named[d]} time(s) in its own filing") for d in trusted}
    starts, searched = [], []
    clean = re.sub(r"(?i)[,.]?\s+(inc|corp|corporation|co|company|ltd|limited|plc|n\.?v|s\.?a|holdings?|group)\.?$", "", name or "").strip()
    results = search(f"{clean} investor relations annual report", fetch, log)
    for u in results:
        d = site_of(urllib.parse.urlsplit(u).netloc)
        ok = d in trusted
        searched.append(dict(url=u, domain=d, trusted=ok))
        if ok and u not in starts:
            starts.append(u)
    if not trusted:
        return dict(domain=None, how="no website named in the SEC record or the filing; search results can't be checked against it", start=[], searched=searched)
    # The best-attested domain whose home page answers
    for d in trusted:
        for root in (f"https://www.{d}/", f"https://{d}/", f"https://investors.{d}/", f"https://ir.{d}/"):
            try:
                raw, final, _ = fetch.get(root)
                if site_of(urllib.parse.urlsplit(final).netloc) != d:
                    continue
                page_text = re.sub(r"<[^>]+>", " ", raw.decode("utf-8", "replace")).lower()
                words = [w for w in re.findall(r"[a-z]{4,}", clean.lower()) if w not in ("corp", "corporation", "company", "group", "holdings", "international", "the")]
                if d not in sec_named:      # named only in the filing: its home page must name the company too
                    if not words or not all(w in page_text for w in words[:2]):
                        log(f"  {d}: home page doesn't name the company; not trusted"); break
                    hw = how[d] + f"; its home page names the company ({' '.join(words[:2])})"
                else:
                    hw = how[d]
                return dict(domain=d, how=hw, home=final, start=[u for u in starts if site_of(urllib.parse.urlsplit(u).netloc) == d] + [final],
                            searched=searched, other_domains=[x for x in trusted if x != d][:5])
            except Exception as e:
                log(f"  {root}: {e}")
    return dict(domain=None, how="the named website didn't answer over https", start=[], searched=searched, tried=trusted[:5])


# ------------------------------------------------------------------ going through the site
def crawl(site, fetch, log=print):
    """Every investor page reachable from the home page and the search results, on the company's own
    domain (IR sub-domains included), up to MAX_PAGES pages. Returns (pages, documents)."""
    dom = site["domain"]
    own = lambda u: site_of(urllib.parse.urlsplit(u).netloc) == dom
    queue = list(dict.fromkeys(site["start"]))
    seen, pages, docs = set(), [], {}
    while queue and len(pages) < MAX_PAGES:
        queue.sort(key=lambda u: 0 if DOCS_PATH.search(urllib.parse.urlsplit(u).path) else 1 if IR_PATH.search(urllib.parse.urlsplit(u).path + urllib.parse.urlsplit(u).netloc) else 2)
        url = queue.pop(0)
        if url in seen:
            continue
        seen.add(url)
        try:
            raw, final, hd = fetch.get(url)
        except Exception as e:
            log(f"  skip {url}: {e}"); continue
        if not own(final):
            continue
        if "pdf" in (hd.get("Content-Type") or "").lower():
            docs.setdefault(final, dict(url=final, text="", context="", found_on=url)); continue
        links, title = parse_links(raw, final)
        path = urllib.parse.urlsplit(final).path
        # Run the page's scripts only where document lists live: report, filing and investor index pages
        if b"<script" in raw[:2_000_000] and (DOCS_PATH.search(path) or (IR_PATH.search(path) and path.strip("/").count("/") <= 2)):
            try:
                r = fetch.render(final)
                if r:
                    more, t2 = parse_links(r[0], r[1])
                    known = {l["url"] for l in links}
                    links += [l for l in more if l["url"] not in known]
                    title = title or t2
            except Exception as e:
                log(f"  render {final}: {str(e)[:120]}")
        pages.append(dict(url=final, title=title[:150]))
        log(f"  page {len(pages)}: {final[:120]} ({len(links)} links)")
        home_level = urllib.parse.urlsplit(final).path.strip("/") == ""
        for l in links:
            u = l["url"]
            if NOT_DOC.search(u):
                continue
            if DOC_LINK.search(u) or re.search(r"\.pdf\b", l["text"], re.I):
                if u.startswith("https://"):
                    d = docs.setdefault(u, dict(url=u, text=l["text"], context=l["context"], found_on=final))
                    if len(l["text"]) > len(d["text"]):
                        d.update(text=l["text"], context=l["context"])
                continue
            if not own(u) or SKIP_PATH.search(u) or u in seen or not u.startswith("https://"):
                continue
            # From the home page follow only investor links; deeper, follow everything under them
            if home_level and not IR_PATH.search(u + " " + l["text"]):
                continue
            if IR_PATH.search(u + " " + l["text"]) or any(IR_PATH.search(urllib.parse.urlsplit(p["url"]).path) for p in pages[-1:]):
                queue.append(u)
    log(f"  went through {len(pages)} page(s) on {dom}; {len(docs)} document link(s)")
    return pages, list(docs.values())


YEAR = r"(?<!\d)((?:19|20)\d\d)(?!\d)"


def classify(d):
    """(kind, fiscal year). A fourth-quarter or full-year financial report is the year's MD&A and statements
    (Canadian filers publish them that way); other quarters are not read. The year comes from the link
    text first, then the file name, then the folders (an upload folder's date is not the fiscal year)."""
    path = urllib.parse.unquote(urllib.parse.urlsplit(d["url"]).path)
    name = path.rsplit("/", 1)[-1]
    s = f"{d.get('text', '')} {path}"
    kind = next((t for t, p in TYPES if re.search(p, s, re.I)), "other")
    full_year = re.search(r"(?i)\bq4\b|[-_ ]q4[-_ ]|\bfy[-_ ]?\d{0,4}\b|full[- ]year|year[- ]end|annual", d.get("text", "") + " " + name)
    if re.search(r"(?i)press[- ]release|news[- ]release|announces|webcast|transcript", d.get("text", "") + " " + name):
        return "other", None    # news about a report is not the report
    if kind in ("other", "financial_statements") and full_year and re.search(r"(?i)financial[-_ ]report|report|results", s):
        kind = "mda"            # the year's MD&A and financial statements in one report
    if kind in ("annual_report", "mda", "financial_statements") and QUARTERLY.search(d.get("text", "") + " " + name) and not full_year:
        kind = "quarterly"
    for src in (d.get("text", ""), name, path):
        for r in DATE_RES:              # a full date ("published March 3, 2025") says when, not which fiscal year
            src = r.sub(" ", src)
        ys = [int(y) for y in re.findall(YEAR, src)]
        if ys:
            return kind, max(ys)
    return kind, None


PERIOD = re.compile(r"(?i)(ended|ending|as\s+at|as\s+of|year[- ]end(ed)?|for\s+the\s+(period|year|quarter)|period|through|to)\W{0,3}$")


def not_period(text, found):
    """Drop dates that are a period's end ("for the year ended December 31, 2024"): they say what a document
    covers, not when it came out."""
    return [(i, d) for i, d in found if not PERIOD.search(text[max(0, i - 30):i])]


def period_end(d, year):
    """The end of the period a document covers: the latest period-end date written by the link, else the
    end of its fiscal year (31 December, the latest a year can end)."""
    s = d.get("text", "") + " " + d.get("context", "")
    ends = [x for i, x in dates_in(s) if PERIOD.search(s[max(0, i - 30):i])]
    if year:
        ends.append(f"{year}-12-31")
    return max(ends) if ends else None


def listing_date(d):
    """The date shown next to the link on the listing page (closest to the link text), never a period end."""
    ctx, txt = d.get("context", ""), d.get("text", "")
    found = not_period(txt, dates_in(txt)) or not_period(ctx, dates_in(ctx))
    if not found:
        return None
    at = ctx.find(txt[:40]) if txt else -1
    return min(found, key=lambda x: abs(x[0] - at) if at >= 0 else x[0])[1]


def pdf_dates(meta):
    out = {}
    for k in ("/CreationDate", "/ModDate"):
        m = re.search(r"D?:?((?:19|20)\d\d)(\d\d)(\d\d)", str(meta.get(k) or ""))
        if m:
            try:
                out[k.strip("/")] = dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
            except ValueError:
                pass
    return out


def read_doc(raw, url):
    """(text with [p. N] page marks, pages, file dates). PDFs page by page; HTML as one page."""
    if raw[:5] == b"%PDF-":
        import pypdf
        r = pypdf.PdfReader(io.BytesIO(raw))
        meta = dict(r.metadata or {})
        parts = []
        for i, pg in enumerate(r.pages, 1):
            try:
                t = pg.extract_text() or ""
            except Exception:
                t = ""
            t = re.sub(r"[ \t]+", " ", t)
            parts.append(f"[p. {i}]\n{t.strip()}")
        return "\n".join(parts), len(r.pages), pdf_dates(meta)
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import evidence
    return "[p. 1]\n" + evidence.to_text(raw), 1, {}


# ------------------------------------------------------------------ sections the pack takes
def page_of(text, pos):
    i = text.rfind("[p. ", 0, pos + 1)
    m = re.match(r"\[p\. (\d+)\]", text[i:i + 12]) if i >= 0 else None
    return int(m.group(1)) if m else None


def sections(kind, text):
    """{name: text} in the 10-K's terms (item_1, item_1a, item_3, item_7, item_9a) or the proxy's, with page marks kept."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from evidence import span, clip
    low_marks = text  # page marks are kept inside spans, so a quote can be placed on its page
    out = {}
    if kind in ("annual_information_form", "annual_report"):
        out["item_1"] = next((x for x in (span(low_marks, h, [r"risk\s+factors", r"dividends", r"description\s+of\s+capital", r"management.?s\s+discussion"])
                                          for h in (r"(general\s+)?description\s+of\s+(the|our)\s+business", r"general\s+development\s+of\s+the\s+business",
                                                    r"business\s+overview", r"our\s+business\s*\n", r"about\s+(us|the\s+company)")) if len(x) > 2000), "")
        out["item_1a"] = span(low_marks, r"risk\s+factors", [r"dividends", r"description\s+of\s+capital", r"market\s+for\s+securities", r"legal\s+proceedings"])
        out["item_3"] = span(low_marks, r"legal\s+proceedings", [r"interest\s+of\s+management", r"transfer\s+agent", r"material\s+contracts"], cap=8000)
    if kind in ("annual_report", "mda"):
        out["item_7"] = span(low_marks, r"management.?s\s+discussion\s+and\s+analysis", [r"consolidated\s+financial\s+statements\s*\n", r"independent\s+auditor"], cap=90000) \
            or (low_marks if kind == "mda" else "")
        out["item_9a"] = span(low_marks, r"(disclosure\s+)?controls\s+and\s+procedures", [r"critical\s+accounting", r"outstanding\s+share", r"non-?(gaap|ifrs)"], cap=8000)
    if kind == "circular":
        out["summary_compensation"] = span(low_marks, r"summary\s+compensation\s+table", [r"incentive\s+plan\s+awards", r"outstanding\s+(share|option)"], cap=8000)
        out["related_party"] = span(low_marks, r"(interest\s+of\s+informed\s+persons|certain\s+relationships|related[- ]part(y|ies)|related[- ]person)",
                                    [r"interest\s+of\s+certain\s+persons", r"management\s+contracts", r"additional\s+information", r"auditors?\s*\n"], cap=6000)
        out["ownership"] = span(low_marks, r"(voting\s+securities\s+and\s+principal\s+holders|principal\s+(share|stock)holders|security\s+ownership|beneficial\s+ownership)",
                                [r"election\s+of\s+directors", r"business\s+of\s+the\s+meeting", r"quorum"], cap=4000)
    if kind in ("letter", "annual_report"):
        m = re.search(r"(?i)(letter\s+to\s+(our\s+)?(share|stock)holders|dear\s+(fellow\s+)?(share|stock)holders|message\s+from\s+(the|our)\s+(ceo|chair|president|chief\s+executive))", text)
        if m:
            out["letter"] = text[max(0, text.rfind("[p. ", 0, m.start())):m.start() + 12000]
        elif kind == "letter":
            out["letter"] = text[:12000]
    budget = {"item_1": 16000, "item_1a": 14000, "item_3": 4000, "item_7": 24000, "item_9a": 4000, "summary_compensation": 6000, "related_party": 5000, "ownership": 3000, "letter": 9000}
    def start_page(v):                 # each section starts with the page it begins on, so every quote can be placed
        if v.lstrip().startswith("[p. "):
            return v
        pg = page_of(text, text.find(v[:200]))
        return (f"[p. {pg}]\n" if pg else "") + v
    return {k: clip(start_page(v), budget[k]) for k, v in out.items() if v and len(v.strip()) > 200}


# ------------------------------------------------------------------ the whole step
KEEP = {}   # sha256 -> (text file, page-marked text, archive name, original bytes), saved by save()


def save(outdir):
    """Write what was read: page-marked text to <outdir>/web/ and the original files to <outdir>/web/files/.
    The job copies both to the private repo (Orbis-Cap/TRI-private, branch web-sources) and drops them, so the
    public record keeps only each document's hash, link, dates and the excerpts the pack uses."""
    for sha, (tf, text, arch, raw) in KEEP.items():
        os.makedirs(os.path.join(outdir, "web", "files"), exist_ok=True)
        open(os.path.join(outdir, tf), "w").write(text)
        open(os.path.join(outdir, "web", "files", arch), "wb").write(raw)
WANT = {"annual_report": 1, "annual_information_form": 1, "mda": 1, "circular": 1, "letter": 3}


def gather(cik, sub, as_of, filing_text, gaps, outdir=None, log=print):
    """The website part of the evidence pack. gaps names what the SEC filings lacked (it decides what is
    read; letters to shareholders are always looked for, since EDGAR holds them only inside a 10-K)."""
    fetch = Fetcher(log)
    t0 = time.time()
    site = find_site(sub.get("name"), sub, filing_text, fetch, log)
    res = dict(source=SOURCE, why=gaps, as_of=as_of, site=site.get("domain"), site_check=site.get("how"), home=site.get("home"),
               searched=site.get("searched", [])[:10], pages_read=0, documents=[], sections={}, not_used=[])
    if not site.get("domain"):
        log(f"  company website: none usable ({site.get('how')})")
        return res
    pages, links = crawl(site, fetch, log)
    res["pages_read"], res["pages"] = len(pages), [p["url"] for p in pages][:300]
    cands = []
    for d in links:
        kind, year = classify(d)
        if kind in ("other", "quarterly", "presentation", "sustainability"):
            res["not_used"].append(dict(title=d["text"][:120], url=d["url"], type=kind, why="not a kind of document the tests read"))
            continue
        cands.append(dict(d, type=kind, year=year, listed=listing_date(d)))
    # Newest first by the year in its title, then by the date listed
    cands.sort(key=lambda c: ((c["year"] or 0), c["listed"] or ""), reverse=True)
    taken = {}
    for c in cands:
        if taken.get(c["type"], 0) >= WANT.get(c["type"], 0):
            res["not_used"].append(dict(title=c["text"][:120], url=c["url"], type=c["type"], listed=c["listed"], why="an older one of a kind already read"))
            continue
        if c["listed"] and c["listed"] > as_of:
            res["not_used"].append(dict(title=c["text"][:120], url=c["url"], type=c["type"], listed=c["listed"], why="published after the judging date"))
            continue
        if c["year"] and c["year"] > int(as_of[:4]):
            res["not_used"].append(dict(title=c["text"][:120], url=c["url"], type=c["type"], why="covers a year after the judging date"))
            continue
        try:
            raw, final, hd = fetch.get(c["url"], check=True)
        except Exception as e:
            res["not_used"].append(dict(title=c["text"][:120], url=c["url"], type=c["type"], why=f"could not be fetched ({str(e)[:80]})")); continue
        try:
            text, npages, fdates = read_doc(raw, final)
        except Exception as e:
            res["not_used"].append(dict(title=c["text"][:120], url=c["url"], type=c["type"], why=f"could not be read ({str(e)[:80]})")); continue
        dates = {k: v for k, v in dict(listed=c["listed"], **fdates).items() if v}
        # A circular's title year is its meeting's year; it reports on the fiscal year before
        end = period_end(c, (c["year"] - 1) if c["year"] and c["type"] == "circular" else c["year"])
        proof = {k: v for k, v in dates.items() if not end or v > end}   # a date on or before the period's end proves nothing
        if not proof:
            res["not_used"].append(dict(title=c["text"][:120], url=final, type=c["type"], dates=dates, period_end=end,
                                        why="no published date after the period it covers, on the page or in the file, so it can't be shown to predate the judging date"))
            continue
        if max(dates.values()) > as_of:
            res["not_used"].append(dict(title=c["text"][:120], url=final, type=c["type"], dates=dates, why="dated after the judging date (published or changed later)"))
            continue
        if len(re.sub(r"\[p\. \d+\]|\s", "", text)) < 2000:
            res["not_used"].append(dict(title=c["text"][:120], url=final, type=c["type"], why="no readable text (a scanned or image-only file)"))
            continue
        sha = hashlib.sha256(raw).hexdigest()
        wid = f"W{len(res['documents']) + 1}"
        secs = sections(c["type"], text)
        doc = dict(id=wid, type=c["type"], title=c["text"][:160], year=c["year"], url=final, found_on=c["found_on"], published=max(proof.values()),
                   date_basis=dates, period_end=end, pages=npages, sha256=sha, bytes=len(raw), text_file=f"web/{sha[:16]}.txt", sections=sorted(secs),
                   archive=f"kept privately (TRI-private, web-sources): {sha}{os.path.splitext(urllib.parse.urlsplit(final).path)[1][:5] or '.bin'}", source=SOURCE)
        res["documents"].append(doc)
        for k, v in secs.items():
            res["sections"].setdefault(k, []).append(dict(doc=wid, type=c["type"], year=c["year"], text=v))
        KEEP[sha] = (doc["text_file"], text, doc["archive"].split(": ", 1)[1], raw)
        if outdir:
            save(outdir)
        taken[c["type"]] = taken.get(c["type"], 0) + 1
        log(f"  read {wid} {c['type']} {c['year']} ({npages} pages, published {doc['published']} by {', '.join(dates)}): {sorted(secs)}")
    fetch.close()
    res["seconds"] = round(time.time() - t0)
    res["requests"] = fetch.count
    return res


if __name__ == "__main__":
    import argparse
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import evidence
    ap = argparse.ArgumentParser(description="Go through a company's investor website as the research step would, and print what it finds")
    ap.add_argument("cik"); ap.add_argument("date"); ap.add_argument("--out")
    a = ap.parse_args()
    cik = a.cik.zfill(10)
    sub = evidence.submissions(cik)
    fl = [f for f in evidence.all_filings(cik, sub) if f["filingDate"] <= a.date and f["form"] in evidence.ANNUAL]
    text = evidence.filing_text(cik, fl[0]) if fl else ""
    if fl and fl[0]["form"].startswith("40-F"):
        text += "\n".join(x for _, x in evidence.exhibits(cik, fl[0]))[:3_000_000]
    print(sub.get("name"), "| SEC website fields:", sub.get("website"), sub.get("investorWebsite"), "| domains named in filing:", sorted(domains_in(text).items(), key=lambda x: -x[1])[:8])
    r = gather(cik, sub, a.date, text, ["scout"], outdir=os.path.dirname(a.out) if a.out else None)
    print(json.dumps({k: v for k, v in r.items() if k != "sections"}, indent=1)[:20000])
    for k, v in r["sections"].items():
        for x in v:
            print(f"--- {k} from {x['doc']} ({x['type']} {x['year']}), {len(x['text'])} chars: {x['text'][:500]!r}")
    if a.out:
        json.dump(r, open(a.out, "w"), indent=1)
