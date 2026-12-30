"""Weekdays: watch SEC EDGAR for every holding in both portfolios.

Warren–Charlie holdings: a new 10-K opens an "Annual review due" issue (R1); material 8-K items
open an "Event review due" issue (R2); a 10-Q opens a "Quarterly report to read" issue (R3). A 10-K or 10-Q that
raises substantial doubt about the company carrying on (a going-concern warning) says so in its issue. Each is also put
on data/reviews-due.json, which the owner desk lists until a review is recorded. Reviews are then
researched (jobs/research.py) and decided by the owner. Nothing is sold automatically:
Warren–Charlie exits need a review event with rule X1–X4.

Every holding (both portfolios): signs of a corporate event (M7, RW2–RW4) open a
"Corporate event check" issue: Form 25 (delisting), Form 15 (deregistration), merger and tender
offer filings, and 8-K items 1.03 (bankruptcy), 3.01 (delisting notice)
and 5.01 (change in control). The owner records the event from the owner desk with its price
or ratio; the ledger refuses one that lacks them.

data/edgar-seen.json remembers, per company, the newest filing date looked at and the filings of the 30 days before
it. Older filings were all handled, so they aren't listed: a big bank files thousands a year, and keeping every one
had grown the file to 10 MB, saved again every night."""
import datetime as dt, html, json, os, re, urllib.parse
from common import ROOT, get, happened, held, company, issue_once, load_json, review_due, save_text

MATERIAL = {"1.01": "material agreement", "1.03": "bankruptcy", "2.01": "acquisition or disposal", "2.06": "impairment",
            "3.01": "delisting notice", "4.02": "restatement", "5.01": "change in control", "5.02": "CEO/CFO/director change"}
CORP_ITEMS = {"1.03", "3.01", "5.01"}   # 2.01 left out: acquirers file it too
# A company from abroad files its annual report on Form 20-F or 40-F; 10-KT covers a changed financial year
ANNUAL_FORMS = {"10-K", "10-K/A", "10-KT", "10-KT/A", "20-F", "20-F/A", "40-F", "40-F/A"}
CORP_FORMS = {"25", "25-NSE", "15-12B", "15-12G", "15-15D", "15F-12B", "15F-12G", "15F-15D", "DEFM14A", "PREM14A", "SC TO-T", "SC 14D9", "SC 13E3", "8-K12B"}
STATE = os.path.join(ROOT, "data", "edgar-seen.json")
KEEP_DAYS = 30


def check(form, items):
    """(review kind or None, corporate signal or None) for one filing."""
    its = [i.strip() for i in str(items).split(",") if i.strip()]
    hits = [f"{i} {MATERIAL[i]}" for i in its if i in MATERIAL]
    review = "annual" if form in ANNUAL_FORMS else "event" if form == "8-K" and hits else "quarterly" if form in ("10-Q", "6-K", "6-K/A") else None
    corp = None
    if form in CORP_FORMS:
        corp = f"Form {form}"
    elif form == "8-K" and CORP_ITEMS & set(its):
        corp = "8-K items " + ", ".join(f"{i} {MATERIAL[i]}" for i in its if i in CORP_ITEMS)
    return review, corp, hits


# A company from abroad files everything else on Form 6-K, most of it routine (share buyback notices, meeting dates,
# press releases). Its wording decides what it is: results are read like a 10-Q (R3), news of the kind an 8-K item
# would carry is an event (R2), and a takeover, delisting or insolvency is also a corporate event check.
SIXK_RESULTS = re.compile(r"\b((first|second|third|fourth|1st|2nd|3rd|4th)\s+(fiscal\s+)?(quarter|half)|\bq[1-4]|\bh[12]|half[- ]year(ly)?|interim|quarterly|semi[- ]annual)"
                          r"\b.{0,60}\b(financial\s+)?(results|report|statements|earnings)\b|\bunaudited\s+(condensed\s+)?(consolidated\s+)?(interim\s+)?financial\s+statements"
                          r"|\b(three|six|nine|twelve)[- ]months?\s+ended\b|\bearnings\s+release\b|\bfinancial\s+results\b", re.I | re.S)
# A spin-off hands holders shares of a new company. Nothing in the price feed says so, so the filings are read for it:
# an 8-K about a disposal or other events, and every 6-K. "Separation" also names a person leaving ("the separation
# of Mr. Smith", "a separation and transition agreement"), so it counts only for a business (sixk's SPIN_PERSON check).
SEPARATION = r"separation(?!\s+(and\s+(?!distribution)\w+\s+)?(agreements?|pay|payments?|benefits?|release|date|plan|policy|letter)\b)"
SPIN = (r"\b(completed|announced|approved|declared|effected|record\s+date|distribution\s+date|will\s+distribute|distributed)\b.{0,100}"
        r"\b(spin[- ]?off|demerger|split[- ]off|" + SEPARATION + r")\b|\b(spin[- ]?off|demerger|split[- ]off)\b.{0,100}\b(completed|was\s+completed|"
        r"is\s+expected\s+to\s+be\s+completed|record\s+date|distribution\s+date|effective)\b|\bpro\s+rata\s+distribution\b.{0,80}\b(shares|common\s+stock)\b")
SPIN_PERSON = re.compile(r"\b(mr|ms|mrs|dr|mx)\b\.?|\b(officer|executive|employee|employment|employed|director|president|chair(man|woman|person)?|"
                         r"ceo|cfo|coo|severance|his|her|him)\b", re.I)
SPIN_ITEMS = {"2.01", "7.01", "8.01"}   # an 8-K that may carry it: its text is read
# The usual wording for accounts withdrawn: "should not be relied upon", "can no longer be relied on". Its "not" is
# the news itself, so it is never read as a denial.
RELY = r"\b(should|can|could|may|must|will)\s+(no\s+longer|not|never)\s+be\s+relied\s+(up)?on\b"
# Each kind of news is matched only as something that happened: a filing made, an agreement signed, a charge recorded.
SIXK_NEWS = {"restatement": r"\b(restated|will\s+restate|to\s+restate|restatement\s+of)\b.{0,60}\b(financial|accounts|results|statements)|" + RELY + r"|\bnon-?reliance\b",
             "going-concern doubt": r"\bsubstantial\s+doubt\b.{0,120}\bgoing\s+concern\b|\bmaterial\s+uncertainty\b.{0,120}\bgoing\s+concern\b",
             "bankruptcy or insolvency": r"\b(filed|files|commenced|initiated|opened)\b.{0,60}\b(bankruptcy|insolvency|chapter\s+11|judicial\s+recovery|receivership|"
             r"liquidation|reorgani[sz]ation\s+proceedings)\b|\b(entered|placed|went|been\s+put)\s+(in|into)\s+(administration|receivership|liquidation)\b|"
             r"\b(administrators?|receivers?|liquidators?)\s+(was\s+|were\s+|have\s+been\s+|has\s+been\s+)?appointed\b|\bappointed\s+(an?\s+)?(joint\s+)?"
             r"(administrators?|receivers?|liquidators?)\b|\bvoluntary\s+petition\b|\bdeclared\s+(bankrupt|insolvent)\b",
             "delisting": r"\b(received|receipt\s+of)\b.{0,60}\b(delisting|notice\s+of\s+(non-?compliance|deficiency))\b|\b(will\s+be|to\s+be|has\s+been|was|been)\s+"
             r"delisted\b|\b(decided|decision|intends|applied|application)\s+to\s+delist\b|\bdelisting\s+(notice|determination)\b",
             "takeover or merger": r"\b(signed|entered\s+into|executed|reached|announced|agreed|launched|commenced|received|accepted|approved|completed)\b.{0,80}"
             r"\b(merger\s+agreement|tender\s+offer|scheme\s+of\s+arrangement|takeover\s+(offer|bid)|definitive\s+agreement|business\s+combination|"
             r"agreement\s+to\s+(acquire|be\s+acquired|merge))\b|\bchange\s+(in|of)\s+control\b.{0,40}\b(occurred|completed|took\s+effect)\b"
             r"|\b(to|will|agree[sd]?\s+to)\s+(acquire|buy|merge\s+with|combine\s+with)\b.{0,80}\b(for|at)\s+(us)?[$€£¥]\s?\d",
             "CEO/CFO change": r"\b(resign\w*|appoint\w*|step(s|ped|ping)?\s+down|retire[sd]?|depart\w*|terminat\w*)\b.{0,80}\b(chief\s+executive|chief\s+financial|ceo|cfo)\b"
             r"|\b(chief\s+executive|chief\s+financial|ceo|cfo)\b.{0,80}\b(resigned|has\s+resigned|stepped\s+down|retired|departed|was\s+terminated|"
             r"(will|is\s+to|to|intends\s+to|has\s+decided\s+to)\s+(step\s+down|retire|resign|leave))\b",
             "impairment": r"\b(recorded|recognized|recognised|booked|took|incurred|reported|announced)\b.{0,80}\b(impairments?|write-?downs?|write-?offs?)\b"
             r"|\b(impairment|write-?down|write-?off)\s+(charge\s+|loss\s+)?of\s+(us)?[$€£¥]",
             "material agreement": r"\b(entered\s+into|signed|executed)\b.{0,40}\bmaterial\s+(definitive\s+)?agreement\b",
             "spin-off or demerger": SPIN}
SIXK_CORP = {"bankruptcy or insolvency", "delisting", "takeover or merger", "spin-off or demerger"}

# A sentence in a risk or forward-looking passage is about what could happen, and so is a match with a cautious word
# just before it ("could file for bankruptcy"). A cautious word after it ("holders would receive") leaves it news.
SIXK_SECTION = re.compile(r"\b(forward[- ]looking\s+statements?|risk\s+factors?|cautionary|safe\s+harbou?r)\b", re.I)
HEDGE = re.compile(r"(?i:\b(could|might|would|should|if|whether|risks?|no\s+assurance|cannot\s+(assure|guarantee)|potential(ly)?|possible|possibly|"
                   r"in\s+the\s+event|unless)\b)|\bmay\b")   # "May" the month is no hedge


NEG = re.compile(r"\b(no|not|nor|without|nil|none|never)\b", re.I)   # "recorded no impairment" is not an impairment


def sixk(text):
    """(review kind or None, news found) for a 6-K's text: 'quarterly' for results, 'event' for 8-K-like news. News
    counts only where the text says it happened, never where it is about what could happen."""
    head = re.sub(r"\s+", " ", text[:60000])
    sentences = [x for x in re.split(r"(?<=[.;!?])(?<!\bMr\.)(?<!\bMs\.)(?<!\bMrs\.)(?<!\bDr\.)(?<!\bMx\.)(?<!\bInc\.)(?<!\bCo\.)(?<!\bNo\.)"
                                       r"(?<!\bSt\.)\s+(?=[A-Z0-9(\"'])", head) if not SIXK_SECTION.search(x)]
    news = []
    for k, rx in SIXK_NEWS.items():
        for x in sentences:
            if any(not HEDGE.search(x[max(0, m.start() - 80):m.start()]) and not NEG.search(re.sub(RELY, "", x[max(0, m.start() - 20):m.end()], flags=re.I))
                   and not (k == "spin-off or demerger" and not re.search(r"spin|demerger|split|pro\s+rata", m.group(0), re.I)
                            and SPIN_PERSON.search(x[max(0, m.start() - 60):m.end() + 60]))
                   for m in re.finditer(rx, x, re.I)):
                news.append(k)
                break
    if news:
        return "event", news
    return ("quarterly" if SIXK_RESULTS.search(head) else None), []


def sixk_ai(text, name, ask=None, tries=3):
    """(review kind or None, news, the AI that read it) from a free AI that reads the 6-K, or None when none answers
    (no keys, the prompts can't be read, every model busy): then the word list (sixk) decides. The AI reads the whole
    text, so it sees news worded in ways no list foresees, and risk wording for what it is."""
    import models, prompts, research
    if not (os.environ.get("GEMINI_API_KEY") or os.environ.get("OPENROUTER_API_KEY")):
        return None
    try:
        prompt = prompts.render("filing_news", COMPANY=name or "the company", FILING=re.sub(r"\s+", " ", text)[:30000])
        chain = models.choose()["chain"]
    except Exception as ex:
        print(f"6-K reader unavailable ({ex}); the word list decides")
        return None
    for spec in chain[:tries]:
        prov, model = spec.split(":", 1)
        try:
            out = research.parse_json((ask or research.ask)(prov, model, prompt))
        except Exception as ex:
            print(f"6-K reader {spec}: {ex}")
            continue
        kind = str((out or {}).get("kind", "")).lower() if isinstance(out, dict) else ""
        news = [n for n in out.get("news") or [] if n in SIXK_NEWS] if isinstance(out, dict) else []
        if kind == "event" and news:
            return "event", news, spec
        if kind in ("quarterly", "routine"):
            return ("quarterly" if kind == "quarterly" else None), [], spec
        print(f"6-K reader {spec}: an answer in no usable shape")
    return None


def read_sixk(text, name, ask=None):
    """(review kind or None, news, who read it): the AI first, the word list when no AI answers."""
    got = sixk_ai(text, name, ask)
    if got:
        return got
    review, news = sixk(text)
    return review, news, "the word list"


def sixk_text(c, acc, doc, fetch=None):
    """The 6-K's main document as plain text ('' if it can't be read: then it is treated as results, to be safe)."""
    if not doc:
        return ""
    try:
        raw = (fetch or get)(f"https://www.sec.gov/Archives/edgar/data/{int(c['cik'])}/{acc.replace('-', '')}/{doc}", raw=True)
        raw = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw)
    except Exception as ex:
        print(f"6-K {acc} not readable ({ex}); treated as results to read")
        return ""
    return html.unescape(re.sub(r"<[^>]+>", " ", raw))


def days_before(date, n):
    return (dt.date.fromisoformat(date) - dt.timedelta(days=n)).isoformat()


def unseen(filings, state, first):
    """The filings [(form, accession, date, items)] not looked at yet, filed since the company joined the record.
    state: this company's entry in STATE (an older form, still read, is a plain list of every accession)."""
    old = isinstance(state, list)
    known = set(state if old else state.get("acc", []))
    since = first if old or not state.get("upto") else max(first, days_before(state["upto"], KEEP_DAYS))
    return [f for f in filings if f[2] >= since and f[1] not in known]


def remember(filings, first, missed=()):
    """What to keep for next time: the newest filing date and the last 30 days' filings. missed: filings whose alert
    couldn't be sent, left out so the next run tries them again."""
    dates = [f[2] for f in filings if f[2] >= first]
    if not dates:
        return {}
    upto = max(dates)
    return dict(upto=upto, acc=sorted(f[1] for f in filings if f[2] >= max(first, days_before(upto, KEEP_DAYS)) and f[1] not in missed))


def going_concern(cik, acc, date, fetch=None):
    """True when EDGAR's full-text search finds "substantial doubt" and "going concern" in this filing, False when it
    doesn't, None when the search couldn't be asked (the issue is opened anyway, without the warning line)."""
    # The auditor's and management's wording when the doubt is real. The accounting-policy boilerplate ("an entity's
    # ability") and denials ("no substantial doubt") still slip through sometimes, so the issue asks the owner to check.
    q = '"raise substantial doubt about its ability to continue as a going concern" OR ' \
        '"raise substantial doubt about the Company\'s ability to continue as a going concern"'
    url = "https://efts.sec.gov/LATEST/search-index?" + urllib.parse.urlencode(
        dict(q=q, ciks=f"{int(cik):010d}", dateRange="custom", startdt=date, enddt=date))
    try:
        hits = (fetch or get)(url)["hits"]["hits"]
    except (OSError, ValueError, KeyError, TypeError) as ex:
        print(f"full-text search not reachable for {acc} ({ex})")
        return None
    return any(str(h.get("_source", {}).get("adsh") or str(h.get("_id", "")).split(":")[0]) == acc for h in hits)


def report(c, cid, filing, wc, rnd, fetch=None):
    """Open the issues one filing calls for. False if one of them couldn't be opened."""
    form, acc, date, items = filing[:4]
    url = f"https://www.sec.gov/Archives/edgar/data/{int(c['cik'])}/{acc.replace('-', '')}/"
    review, corp, hits = check(form, items)
    if form in ("8-K", "8-K/A") and SPIN_ITEMS & {i.strip() for i in str(items).split(",")}:
        text = sixk_text(c, acc, filing[4] if len(filing) > 4 else "", fetch)
        if text and "spin-off or demerger" in sixk(text)[1]:
            corp = ((corp + "; ") if corp else "") + "8-K reporting a spin-off or demerger"
    if form in ("6-K", "6-K/A"):
        text = sixk_text(c, acc, filing[4] if len(filing) > 4 else "", fetch)
        review, news, reader = read_sixk(text, c.get("name") or c.get("ticker")) if text else ("quarterly", [], None)
        if not review:
            print(f"{c.get('ticker')} 6-K {acc}: routine ({reader})")
            return True    # routine: a notice, a meeting date, a buyback report
        if review == "event":
            hits = [f"{n} (read by {reader})" for n in news]
            if SIXK_CORP & set(news):
                corp = "6-K reporting " + ", ".join(n for n in news if n in SIXK_CORP)
    ok = True
    warn = ""
    if cid in wc and review in ("annual", "quarterly") and going_concern(c["cik"], acc, date, fetch):
        warn = ("\n\n**Possible going-concern warning:** EDGAR's full-text search finds wording about substantial doubt that the "
                "company can carry on. Check the auditor's report and the notes: if it is real, it bears on Test 5 (balance sheet) and exit rule X4.")
    if cid in wc and review == "annual":
        ok &= issue_once(f"Annual review due: {c['ticker']} ({date})", f"New {form} filed {date}: {url}\nRun the research job (rule R1), then record the review.{warn}")
        review_due("annual", cid, date, f"New {form}" + (" with a possible going-concern warning" if warn else ""), url)
    elif cid in wc and review == "event":
        ok &= issue_once(f"Event review due: {c['ticker']} ({date})", f"{form} filed {date} with: {', '.join(hits)}\n{url}\nRule R2.")
        review_due("event", cid, date, f"{form}: " + ", ".join(hits), url)
    elif cid in wc and review == "quarterly" and warn:
        ok &= issue_once(f"Event review due: {c['ticker']} ({date})", f"{form} filed {date}: {url}{warn}\nRule R2.")
        review_due("event", cid, date, f"{form} with a possible going-concern warning", url)
    elif cid in wc and review == "quarterly":
        ok &= issue_once(f"Quarterly report to read: {c['ticker']} ({date})",
                         f"New {form} filed {date}: {url}\nRead it for anything that calls for a fresh look (rule R3). If something does, "
                         "record a review on the owner desk; if not, close this issue.")
        review_due("quarterly", cid, date, f"New {form} to read", url)
    if corp:
        where = " and ".join(n for n, ids in (("Random", rnd), ("Warren–Charlie", wc)) if cid in ids)
        ok &= issue_once(f"Corporate event check: {c['ticker']} ({date})",
                         f"{corp} filed {date} for {c.get('name', cid)}, held in the {where} Portfolio: {url}\n"
                         "If a deal closed, the shares were delisted or the company went bankrupt, record it on the owner desk "
                         "(Record a corporate event): cash takeover at the deal price (RW2), stock merger with the acquirer's ticker and ratio (RW3), "
                         "delisting at the last trade or bankruptcy at zero (RW4), a spin-off with the new company's ticker, its shares for each "
                         "share held and the share of the cost it takes (the issuer's Form 8937). If nothing has happened yet, close this issue.")
    return ok


def main():
    seen = load_json(STATE, {})
    evs = happened()
    wc, rnd = held(evs, "wc"), held(evs, "random")
    sec_ids = None
    for cid in sorted(wc | rnd):
        c = company(evs, cid)
        if not c.get("cik"):
            # A share listed without an SEC number of its own (some foreign receipts, trusts): it may get one later,
            # so the SEC's ticker list is looked up each run; until then the owner is told once to follow its news by hand.
            if sec_ids is None:
                try:
                    sec_ids = {v["ticker"].upper(): str(v["cik_str"]).zfill(10) for v in get("https://www.sec.gov/files/company_tickers.json").values()}
                except (OSError, ValueError, KeyError, AttributeError) as ex:
                    print(f"SEC ticker list not reachable ({ex}); tried again on the next run")
                    sec_ids = {}
            found = sec_ids.get(str(c.get("ticker") or "").upper())
            if not found:
                issue_once(f"Filings not watched: {c.get('ticker') or cid} has no SEC number",
                           f"{c.get('name') or c.get('ticker')} ({cid}) is held but files nothing with the SEC under a number of its own, "
                           "so no filing can open a review or corporate event check. Follow its news by hand (its own website and "
                           "home-market filings) and record anything that happens on the owner desk. Close this issue once it has an "
                           "SEC number: the watch then starts by itself.", label="review", state="open")
                continue
            c = dict(c, cik=found)
            print(f"{cid}: SEC number {found} found by ticker; watched")
        try:
            r = get(f"https://data.sec.gov/submissions/CIK{int(c['cik']):010d}.json")["filings"]["recent"]
        except (OSError, ValueError, KeyError) as ex:
            print(f"{c.get('ticker')}: EDGAR not reachable ({ex}); tried again on the next run"); continue
        filings = list(zip(r["form"], r["accessionNumber"], r["filingDate"], r.get("items", [""] * len(r["form"])),
                           r.get("primaryDocument", [""] * len(r["form"]))))
        first = min(e["date"] for e in evs if e.get("id") == cid or e.get("new_id") == cid)
        missed = {f[1] for f in unseen(filings, seen.get(cid, {}), first) if not report(c, cid, f, wc, rnd)}
        seen[cid] = remember(filings, first, missed)
    save_text(STATE, json.dumps(seen, indent=0, sort_keys=True))


if __name__ == "__main__":
    main()
