"""Evidence pack (RESEARCH-PROTOCOL v2.0, sections 1, 1b and each test's "Calculate (script)").

The script gathers and calculates; the model only reads and judges. Point in time: only filings
filed on or before the judging date are used, and each yearly figure is the latest value reported by then
(restated where the company restated it). Nothing filed after the date is used.

  python3 jobs/evidence.py 0000320193 2016-05-16 [--price 90.52] [--out pack.json]

What the pack holds
  company          CIK, name, tickers, SIC (blinded before the model sees it)
  history          up to 10 fiscal years of every figure the tests use (XBRL company facts)
  peers            the peer set by rule 1b (same SIC, 0.25x-4x revenue, 5+ years of data,
                   widen 4 -> 3 -> 2 digits until 8, keep the 20 closest) and their figures
  figures          one row per metric: value, peer median/p25/p75, company percentile, rule, met
  test7            decided here: 5-year average owner earnings, growth = lower of own and peer
                   median growth for 10 years, then none; discounted at the 10-year Treasury yield;
                   Pass if price <= value per share AND price multiple <= peer 25th percentile
  filings          10-K sections (Items 1, 1A, 3, 7, 9A, segment note), proxy excerpts
                   (related-party transactions, summary compensation), 8-K items for 10 years,
                   10-Qs since the last 10-K, and fact flags (Item 4.02, going concern, covenants)
"""
import datetime as dt, html, json, math, os, re, statistics, sys, time
from html.parser import HTMLParser
from common import get, PROTOCOL_VERSION

ANNUAL = ("10-K", "10-K405", "10-KT", "20-F", "40-F")
_cache, _last = {}, [0.0]


def sec(url, raw=False):
    """SEC fair access: under 10 requests a second, with a declared User-Agent (common.get)."""
    if url in _cache:
        return _cache[url]
    wait = 0.12 - (time.time() - _last[0])
    if wait > 0:
        time.sleep(wait)
    for i in range(3):
        try:
            body = get(url, raw=raw, timeout=90)
            break
        except Exception as e:
            if "404" in str(e) or i == 2:
                raise
            time.sleep(2 + 3 * i)
    _last[0] = time.time()
    if len(_cache) < 400:
        _cache[url] = body
    return body


# ------------------------------------------------------------------ XBRL concepts
D, I = "duration", "instant"
C = {   # name: (kind, [(taxonomy, concept, unit), ...] in priority order)
    "revenue": (D, [("us-gaap", c, "USD") for c in ("Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax",
                    "SalesRevenueNet", "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueGoodsNet",
                    "SalesRevenueServicesNet", "RevenuesNetOfInterestExpense")] + [("ifrs-full", "Revenue", "USD")]),
    "cost_of_revenue": (D, [("us-gaap", c, "USD") for c in ("CostOfRevenue", "CostOfGoodsAndServicesSold", "CostOfGoodsSold",
                            "CostOfGoodsAndServiceExcludingDepreciationDepletionAndAmortization")]),
    "gross_profit": (D, [("us-gaap", "GrossProfit", "USD"), ("ifrs-full", "GrossProfit", "USD")]),
    "operating_income": (D, [("us-gaap", "OperatingIncomeLoss", "USD"), ("ifrs-full", "ProfitLossFromOperatingActivities", "USD")]),
    "net_income": (D, [("us-gaap", c, "USD") for c in ("NetIncomeLoss", "NetIncomeLossAvailableToCommonStockholdersBasic", "ProfitLoss")]
                   + [("ifrs-full", "ProfitLossAttributableToOwnersOfParent", "USD")]),
    "da": (D, [("us-gaap", c, "USD") for c in ("DepreciationDepletionAndAmortization", "DepreciationAndAmortization",
               "DepreciationAmortizationAndAccretionNet", "Depreciation", "Depletion", "DepletionOfOilAndGasProperties")]
              + [("ifrs-full", c, "USD") for c in ("DepreciationAndAmortisationExpense", "AdjustmentsForDepreciationAndAmortisationExpense")]),
    "op_cash": (D, [("us-gaap", "NetCashProvidedByUsedInOperatingActivities", "USD"),
                    ("us-gaap", "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations", "USD"),
                    ("ifrs-full", "CashFlowsFromUsedInOperatingActivities", "USD")]),
    "capex": (D, [("us-gaap", c, "USD") for c in ("PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets",
                  "PaymentsForCapitalImprovements")] + [("ifrs-full", "PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities", "USD")]),
    # Royalty, streaming and mining companies: buying mineral, stream and royalty interests is their capital
    # spending when no property-and-equipment figure is reported (TRI working rule)
    "capex_mineral": (D, [("ifrs-full", "PurchaseOfExplorationAndEvaluationAssets", "USD")] +
                      [("us-gaap", c, "USD") for c in ("PaymentsToAcquireMiningAssets", "PaymentsToAcquireMineralRights",
                                                        "PaymentsToAcquireRoyaltyInterestsInMiningProperties")]),
    "interest": (D, [("us-gaap", c, "USD") for c in ("InterestExpense", "InterestExpenseDebt", "InterestPaidNet", "InterestPaid")]),
    "buybacks": (D, [("us-gaap", "PaymentsForRepurchaseOfCommonStock", "USD")]),
    "sbc": (D, [("us-gaap", c, "USD") for c in ("ShareBasedCompensation", "AllocatedShareBasedCompensationExpense")]
              + [("ifrs-full", "AdjustmentsForSharebasedPayments", "USD")]),
    "dividends": (D, [("us-gaap", c, "USD") for c in ("PaymentsOfDividends", "PaymentsOfDividendsCommonStock")]),
    "acquisitions": (D, [("us-gaap", "PaymentsToAcquireBusinessesNetOfCashAcquired", "USD")]),
    "goodwill_impairment": (D, [("us-gaap", "GoodwillImpairmentLoss", "USD")]),
    "diluted_shares": (D, [("us-gaap", "WeightedAverageNumberOfDilutedSharesOutstanding", "shares"),
                           ("us-gaap", "WeightedAverageNumberOfShareOutstandingBasicAndDiluted", "shares"),
                           ("ifrs-full", "AdjustedWeightedAverageShares", "shares")]),
    "eps_diluted": (D, [("us-gaap", "EarningsPerShareDiluted", "USD/shares"), ("us-gaap", "EarningsPerShareBasicAndDiluted", "USD/shares")]),
    "equity": (I, [("us-gaap", "StockholdersEquity", "USD"),
                   ("us-gaap", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest", "USD"),
                   ("ifrs-full", "EquityAttributableToOwnersOfParent", "USD")]),
    "assets": (I, [("us-gaap", "Assets", "USD"), ("ifrs-full", "Assets", "USD")]),
    # Test 3 step 1: return on tangible equity (equity less goodwill and other intangibles; Buffett, 1983 goodwill appendix)
    "goodwill": (I, [("us-gaap", "Goodwill", "USD"), ("ifrs-full", "Goodwill", "USD")]),
    "intangibles": (I, [("us-gaap", c, "USD") for c in ("IntangibleAssetsNetExcludingGoodwill", "FiniteLivedIntangibleAssetsNet",
                        "IndefiniteLivedIntangibleAssetsExcludingGoodwill")] + [("ifrs-full", "IntangibleAssetsOtherThanGoodwill", "USD")]),
    "cash": (I, [("us-gaap", c, "USD") for c in ("CashAndCashEquivalentsAtCarryingValue", "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
                 "CashAndDueFromBanks", "Cash")] + [("ifrs-full", "CashAndCashEquivalents", "USD")]),
    "st_investments": (I, [("us-gaap", c, "USD") for c in ("ShortTermInvestments", "MarketableSecuritiesCurrent", "AvailableForSaleSecuritiesCurrent",
                           "AvailableForSaleSecuritiesDebtSecuritiesCurrent")]),
    "ltd_total": (I, [("us-gaap", c, "USD") for c in ("LongTermDebt", "DebtLongtermAndShorttermCombinedAmount", "DebtInstrumentCarryingAmount")]),
    "ltd_noncurrent": (I, [("us-gaap", c, "USD") for c in ("LongTermDebtNoncurrent", "LongTermDebtAndCapitalLeaseObligations", "LongTermNotesPayable",
                           "SeniorNotes", "ConvertibleNotesPayable")] + [("ifrs-full", "NoncurrentPortionOfNoncurrentBorrowings", "USD")]),
    "ltd_current": (I, [("us-gaap", c, "USD") for c in ("LongTermDebtCurrent", "LongTermDebtAndCapitalLeaseObligationsCurrent")]),
    "debt_current": (I, [("us-gaap", "DebtCurrent", "USD"), ("ifrs-full", "CurrentBorrowings", "USD")]),
    "st_borrowings": (I, [("us-gaap", c, "USD") for c in ("ShortTermBorrowings", "CommercialPaper", "OtherShortTermBorrowings")]),
    # Test 3: return on invested capital (works when buybacks have left equity negative, where ROE means nothing)
    "income_tax": (D, [("us-gaap", "IncomeTaxExpenseBenefit", "USD"), ("ifrs-full", "IncomeTaxExpenseContinuingOperations", "USD")]),
    "pretax": (D, [("us-gaap", c, "USD") for c in ("IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
                   "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments",
                   "IncomeLossFromContinuingOperationsBeforeIncomeTaxesDomestic")] + [("ifrs-full", "ProfitLossBeforeTax", "USD")]),
    "due_1y": (I, [("us-gaap", "LongTermDebtMaturitiesRepaymentsOfPrincipalInNextTwelveMonths", "USD")]),
    "due_2y": (I, [("us-gaap", "LongTermDebtMaturitiesRepaymentsOfPrincipalInYearTwo", "USD")]),
}


# More IFRS names (foreign filers' XBRL), tried after the U.S. GAAP ones, so 10-K filers are unaffected.
IFRS_MORE = {
    "cost_of_revenue": ["CostOfSales"],
    "net_income": ["ProfitLoss"],
    "da": ["AdjustmentsForDepreciationAndAmortisationExpense", "DepreciationExpense", "AdjustmentsForDepreciationExpense",
           "DepreciationAmortisationAndImpairmentLossReversalOfImpairmentLossRecognisedInProfitOrLoss"],
    "capex": ["PurchaseOfPropertyPlantAndEquipmentIntangibleAssetsOtherThanGoodwillInvestmentPropertyAndOtherNoncurrentAssets"],
    "interest": ["InterestExpense", "FinanceCosts", "InterestPaidClassifiedAsOperatingActivities", "InterestPaidClassifiedAsFinancingActivities"],
    "buybacks": ["PaymentsToAcquireOrRedeemEntitysShares"],
    "dividends": ["DividendsPaidClassifiedAsFinancingActivities", "DividendsPaid"],
    "acquisitions": ["CashFlowsUsedInObtainingControlOfSubsidiariesOrOtherBusinessesClassifiedAsInvestingActivities"],
    "goodwill_impairment": ["ImpairmentLossRecognisedInProfitOrLossGoodwill"],
    "eps_diluted": ["DilutedEarningsLossPerShare"],
    "equity": ["Equity"],
}
for _k, _names in IFRS_MORE.items():
    _kind, _specs = C[_k]
    _unit = "USD/shares" if _k == "eps_diluted" else "USD"
    C[_k] = (_kind, _specs + [("ifrs-full", n, _unit) for n in _names if ("ifrs-full", n, _unit) not in _specs])


# ------------------------------------------------------------------ reporting currency
# A foreign company reports in its own currency (Toyota in yen, Alibaba in yuan) and often repeats a few lines in U.S.
# dollars at one year-end rate (a "convenience translation"). Mixing those dollar lines with the rest would give wrong
# figures, so every figure is read in the currency of the company's latest annual report and turned into dollars here:
# amounts over a year at that year's average daily rate, amounts on a date at that date's rate (the usual translation
# rule, IAS 21 and ASC 830). A year whose rate can't be fetched is left out, so it counts as missing, never as a guess.
MONEY = re.compile(r"[A-Z]{3}")
_CUR, _FX = {}, {}


def reporting_currency(facts, asof):
    """The money unit used by most figures in the latest annual report filed on or before asof (USD if none)."""
    key = (id(facts), asof)
    if key in _CUR:
        return _CUR[key][1]
    per = {}
    for tax in ("us-gaap", "ifrs-full"):
        for v in facts.get(tax, {}).values():
            for u, rows in v.get("units", {}).items():
                if not MONEY.fullmatch(u):
                    continue
                for r in rows:
                    if r.get("form") in ANNUAL and r.get("filed", "9999") <= asof and r.get("accn"):
                        a = per.setdefault(r["accn"], [r["filed"], {}])
                        a[1][u] = a[1].get(u, 0) + 1
    cur = "USD"
    if per:
        filed, units = max(per.values(), key=lambda a: (a[0], sum(a[1].values())))
        cur = max(units, key=units.get)
    _CUR[key] = (facts, cur)   # the facts are kept with the answer, so the key can't be reused by another company
    return cur


def fx_series(cur):
    """[(date, U.S. dollars per one unit of cur)] of daily closes since 2005, from Yahoo Finance ("JPYUSD=X")."""
    if cur in _FX:
        return _FX[cur]
    path = os.path.join(TCACHE, f"fx-{cur}.json")
    today = dt.date.today().isoformat()
    if os.path.exists(path):
        d = json.load(open(path))
        if d.get("fetched", "") >= (dt.date.today() - dt.timedelta(days=3)).isoformat():
            _FX[cur] = d["rows"]; return d["rows"]
    rows = []
    try:
        j = get(f"https://query1.finance.yahoo.com/v8/finance/chart/{cur}USD=X?period1=1104537600&period2={int(time.time())}&interval=1d",
                headers={"User-Agent": "Mozilla/5.0"})
        res = j["chart"]["result"][0]
        rows = [[dt.datetime.fromtimestamp(t, dt.timezone.utc).date().isoformat(), c]
                for t, c in zip(res["timestamp"], res["indicators"]["quote"][0]["close"]) if c]
    except Exception as e:
        print(f"  exchange rate {cur}->USD unavailable: {str(e)[:120]}", file=sys.stderr)
    if rows:
        os.makedirs(TCACHE, exist_ok=True)
        json.dump(dict(fetched=today, rows=rows), open(path, "w"))
    _FX[cur] = rows
    return rows


def fx_rate(cur, start, end):
    """Dollars per unit of cur: the average daily close from start to end, or the close on end (the last within a week)."""
    if cur == "USD":
        return 1.0
    rows = fx_series(cur)
    if start:
        v = [c for d, c in rows if start <= d <= end]
        return sum(v) / len(v) if len(v) >= 100 else None
    lo = (dt.date.fromisoformat(end) - dt.timedelta(days=7)).isoformat()
    v = [c for d, c in rows if lo <= d <= end]
    return v[-1] if v else None


# ------------------------------------------------------------------ share receipts (ADRs)
# A foreign company listed through American depositary shares trades as receipts that each stand for a fixed number of
# its shares (one Vodafone receipt is ten shares, one Evotec receipt half a share). Its report counts shares, the price
# is per receipt, so the share count is turned into receipts before price and value per share are compared. The ratio
# is the one the company files (dei EntityListingDepositoryReceiptRatio), else the one in the exchange's listing name.
# A receipt whose ratio can't be found leaves the share count unknown, so Test 7 counts it as missing evidence.
NUM_WORDS = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
                                         "fifteen sixteen seventeen eighteen nineteen twenty".split())}
NUM_WORDS.update({"thirty": 30, "forty": 40, "fifty": 50, "hundred": 100, "one hundred": 100, "a": 1, "an": 1, "one-half": .5,
                  "one half": .5, "half": .5, "one-third": 1 / 3, "one-fourth": .25, "one-quarter": .25, "one-fifth": .2, "one-tenth": .1})
RECEIPT = re.compile(r"\b(american|global)\s+deposit[ao]ry|\badss?\b|\badrs?\b|\bsponsored\b", re.I)


TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
RATIO_AT = re.compile(r"\brepresent\w*(?:\s+by)?\s+(?:an?\s+)?((?:\d+(?:\.\d+)?\s*/\s*\d+)|\d+(?:\.\d+)?|[a-z]+(?:[- ][a-z]+)?)"
                      r"(?:\s*\((\d+(?:\.\d+)?)\))?\s+(?:of\s+(?:an?|one)\s+)?(?:underlying\s+)?(?:(?:fully\s+paid\s+)?(?:class|series)\s+\w+\s+)?"
                      r"(?:of\s+the\s+\w+(?:'s|’s)?\s+)?(ordinary|common|equity|shares?|units?|participation|registered)", re.I)


def words_number(w):
    w = w.lower().strip()
    if w in NUM_WORDS:
        return NUM_WORDS[w]
    parts = re.split(r"[- ]", w)
    if len(parts) == 2 and parts[0] in TENS and parts[1] in NUM_WORDS and NUM_WORDS[parts[1]] < 10:
        return TENS[parts[0]] + NUM_WORDS[parts[1]]
    return TENS.get(w)


def parse_ratio(text):
    """Shares per receipt from the first wording that states it: 'each representing ten Ordinary Shares', 'represents
    two ordinary shares', 'represented by one Equity Share', '1/2 of one ordinary share', 'thirty-five (35) Class A'."""
    for m in RATIO_AT.finditer(text or ""):
        w, digits = m.group(1), m.group(2)
        if digits:
            v = float(digits)
        elif "/" in w:
            x, y = (float(t) for t in w.replace(" ", "").split("/"))
            v = x / y if y else None
        elif re.fullmatch(r"\d+(\.\d+)?", w):
            v = float(w)
        else:
            v = words_number(w) or words_number(w.split("-")[0].split()[0])
        if v and 0 < v <= 10000:
            return float(v)
    return None


_RECEIPT_TEXT = {}


def receipt_text(cik, filed):
    """The receipt wording of the latest 20-F filed on or before `filed`: its cover page names each listed security."""
    key = (cik, filed)
    if key not in _RECEIPT_TEXT:
        _RECEIPT_TEXT[key] = _receipt_text(cik, filed)
    return _RECEIPT_TEXT[key]


def _receipt_text(cik, filed):
    try:
        f = next(f for f in all_filings(cik) if f["form"] == "20-F" and f["filingDate"] <= (filed or "9999") and f.get("primaryDocument"))
        raw = sec(f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{f['accessionNumber'].replace('-', '')}/{f['primaryDocument']}", raw=True)
    except Exception:
        return ""
    text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", raw.decode("utf-8", "replace"))))
    hits = [text[m.start():m.start() + 260] for m in re.finditer(r"American\s+Deposit[ao]ry\s+(?:Shares?|Receipts?)|\bADSs?\b|\bADRs?\b", text)]
    return " | ".join(hits[:40])


def listed_name(ticker):
    """The ticker's name in the newest saved draw list (data/universe), or None."""
    if not ticker:
        return None
    folder = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "universe")
    try:
        files = sorted((f for f in os.listdir(folder) if f.endswith(".txt")), reverse=True)
    except OSError:
        return None
    for f in files:
        for line in open(os.path.join(folder, f), encoding="utf-8", errors="replace"):
            sym, _, name = line.rstrip("\n").partition("|")
            if sym == ticker:
                return name
    return None


def receipt_ratio(h, ticker, filed, cik=None):
    """(shares per listed share, where it comes from) as known when `filed`; ratio None if a receipt's ratio is unknown."""
    rows = h.get("receipt_ratio_filed") or []
    if rows:
        before = [v for f, v in rows if f <= (filed or "9999")]
        return (before[-1] if before else rows[0][1]), "the ratio the company files in its reports"
    if cik and h.get("foreign_filer"):
        # a foreign filer's 20-F cover names its receipts even when the exchange's list calls them common stock (Toyota)
        r = parse_ratio(receipt_text(cik, filed))
        if r:
            return r, "the ratio on the cover of the company's annual report (20-F)"
    name = listed_name(ticker)
    receipt = bool(name and RECEIPT.search(name))
    if receipt:
        r = parse_ratio(name)
        return (r, "the ratio in the exchange's listing name") if r else (None, "a share receipt whose ratio is not stated")
    if name is None and h.get("foreign_filer"):
        return None, "a foreign filer whose listing could not be found"
    return 1.0, "shares listed directly"


# ------------------------------------------------------------------ figures under a company's own label
# Some filers tag a figure with a name of their own (an "extension") instead of the standard one: Toyota files its
# spending on property and equipment as tm:PurchaseOfPropertyPlantAndEquipmentExcludingEquipmentLeasedToOthers... and
# tm:PurchaseOfEquipmentLeasedToOthers... The SEC's companyfacts leaves such names out, so the figure is read from the
# annual report's own XBRL file: the whole-company amount (no segment) for each year it covers, in its currency. The
# figure was filed, so it is used rather than counted as missing.
CAPEX_OWN = re.compile(r"^(Purchases?|Payments?|Acquisitions?|Expenditures?|CapitalExpenditures?)(Of|For|To|ToAcquire|On)?"
                       r"(PropertyPlant|PropertiesPlant|PropertyAndEquipment|Equipment|FixedAssets|TangibleFixed|TangibleAssets|Plant)", re.I)
_OWN = {}


def instance_url(cik, f):
    base = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{f['accessionNumber'].replace('-', '')}/"
    try:
        items = [i["name"] for i in sec(base + "index.json")["directory"]["item"]]
    except Exception:
        return None
    xml = [n for n in items if n.endswith("_htm.xml")] or [n for n in items if re.fullmatch(r"[a-z0-9-]+-\d{8}\.xml", n)]
    return base + xml[0] if xml else None


_INST = {}


def instance_facts(url, form="", filed="", accn=""):
    """The whole-company facts (no segment) of one report's XBRL file, shaped like companyfacts:
    {taxonomy: {concept: {"units": {unit: [rows]}}}}. Names that are not U.S. GAAP, IFRS, dei or srt go under "own"."""
    if url in _INST:
        return _INST[url]
    import xml.etree.ElementTree as ET
    out = {}
    try:
        root = ET.fromstring(sec(url, raw=True))
    except Exception:
        _INST[url] = out
        return out
    ctx, units = {}, {}
    for c in root.iter():
        t = c.tag.rsplit("}", 1)[-1]
        if t == "context":
            if any(x.tag.endswith("}segment") or x.tag.endswith("}scenario") for x in c.iter()):
                continue
            d = {x.tag.rsplit("}", 1)[-1]: (x.text or "").strip() for x in c.iter()}
            if d.get("endDate"):
                ctx[c.get("id")] = (d.get("startDate"), d["endDate"])
            elif d.get("instant"):
                ctx[c.get("id")] = (None, d["instant"])
        elif t == "unit":
            ms = [(x.text or "").split(":")[-1].strip() for x in c.iter() if x.tag.endswith("}measure")]
            units[c.get("id")] = "/".join(ms) if len(ms) == 2 else (ms[0] if ms else "")
    for e in root:
        if not e.tag.startswith("{") or e.get("contextRef") not in ctx or e.get("unitRef") is None or not (e.text or "").strip():
            continue
        ns, name = e.tag[1:].split("}", 1)
        tax = ("us-gaap" if "fasb.org/us-gaap" in ns else "ifrs-full" if "xbrl.ifrs.org" in ns else "dei" if "xbrl.sec.gov/dei" in ns
               else "srt" if "fasb.org/srt" in ns else "own")
        try:
            v = float(e.text.strip())
        except ValueError:
            continue
        st, en = ctx[e.get("contextRef")]
        row = dict(end=en, val=v, form=form, filed=filed, accn=accn, **({"start": st} if st else {}))
        rows = out.setdefault(tax, {}).setdefault(name, {"units": {}})["units"].setdefault(units.get(e.get("unitRef"), ""), [])
        if row not in rows:
            rows.append(row)
    _INST[url] = out
    return out


def add_missing_reports(cik, facts, asof, n=2):
    """The SEC's companyfacts can lag or leave out a report (Toyota's 20-F of June 2026 is missing from it). For each of
    the newest n annual reports filed by asof that it lacks, the report's own XBRL file is read and its facts added."""
    have = {}
    for t in facts.values():
        for v in t.values():
            for rows in v.get("units", {}).values():
                for r in rows:
                    have[r.get("accn")] = have.get(r.get("accn"), 0) + 1
    added = []
    try:
        reports = [f for f in all_filings(cik) if f["form"] in ANNUAL and f["filingDate"] <= asof][:n]
    except Exception:
        return added
    for f in reports:
        if have.get(f["accessionNumber"], 0) >= 100:   # a report companyfacts holds in full (a full report has hundreds)
            continue
        url = instance_url(cik, f)
        got = instance_facts(url, f["form"], f["filingDate"], f["accessionNumber"]) if url else {}
        n = 0
        for tax in ("us-gaap", "ifrs-full", "dei"):
            for name, v in got.get(tax, {}).items():
                for unit, rows in v["units"].items():
                    old = facts.setdefault(tax, {}).setdefault(name, {"units": {}})["units"].setdefault(unit, [])
                    seen = {(r.get("accn"), r.get("start"), r["end"]) for r in old}
                    new = [r for r in rows if (r["accn"], r.get("start"), r["end"]) not in seen]
                    old.extend(new); n += len(new)
        if n:
            added.append(f"{f['form']} filed {f['filingDate']} ({n} figures)")
    return added


def own_label_capex(cik, asof, cur):
    """{fiscal year: (U.S. dollars, label)} of property-and-equipment spending filed under the company's own names, from
    the newest annual reports filed by asof (each covers three years). Where one name is a total "excluding" a part
    and another is that part, the two are added; otherwise the largest is the total."""
    key = (cik, asof)
    if key in _OWN:
        return _OWN[key]
    out = {}
    try:
        reports = [f for f in all_filings(cik) if f["form"] in ANNUAL and f["filingDate"] <= asof][:4]
    except Exception:
        reports = []
    for f in reports:
        url = instance_url(cik, f)
        own = (instance_facts(url, f["form"], f["filingDate"], f["accessionNumber"]) if url else {}).get("own", {})
        by_year = {}
        for name, v in own.items():
            if not CAPEX_OWN.search(name) or re.search(r"Proceeds|Sale|Disposal", name):
                continue
            for r in v["units"].get(cur, []):
                if not r.get("start"):
                    continue
                days = (dt.date.fromisoformat(r["end"]) - dt.date.fromisoformat(r["start"])).days
                if 340 <= days <= 390:
                    by_year.setdefault(fiscal_label(r["end"]), {})[name] = (abs(r["val"]), r["start"], r["end"])
        for y, names in by_year.items():
            if y in out:
                continue    # a newer report already gave this year (restated figures win)
            parts = [n for n in names if "Excluding" in n]
            if parts:
                tail = parts[0].split("Excluding", 1)[1]
                pick = [parts[0]] + [n for n in names if n != parts[0] and tail[:20] and tail[:20] in n]
            else:
                pick = [max(names, key=lambda n: names[n][0])]
            v = sum(names[n][0] for n in pick)
            _, st, en = names[pick[0]]
            rate = fx_rate(cur, st, en)
            if rate:
                out[y] = (v * rate, " + ".join(pick))
    _OWN[key] = out
    return out


_CLASSES = {}


def share_classes(cik, asof):
    """Per kind of share, from the newest annual report filed by asof (its own XBRL file):
    {"cover": date of the share counts, "kinds": {member: {"ticker", "shares", "eps"}}, "eps", "weighted"}.
    shares = the cover page's count outstanding; eps = earnings per share of that kind for the year (basic, else diluted);
    eps/weighted (top level) = the one figure for all shares, where the report gives no split by kind."""
    key = (cik, asof)
    if key in _CLASSES:
        return _CLASSES[key]
    import xml.etree.ElementTree as ET
    out = None
    try:
        f = next(f for f in all_filings(cik) if f["form"] in ANNUAL and f["filingDate"] <= asof)
        root = ET.fromstring(sec(instance_url(cik, f), raw=True))
    except Exception:
        _CLASSES[key] = None
        return None
    ctx = {}
    for c in root.iter():
        if c.tag.endswith("}context"):
            dims = [(m.get("dimension") or "", (m.text or "").strip()) for m in c.iter() if m.tag.endswith("}explicitMember")]
            d = {x.tag.rsplit("}", 1)[-1]: (x.text or "").strip() for x in c.iter()}
            cls = [v for k, v in dims if k.endswith("StatementClassOfStockAxis")]
            if len(cls) <= 1 and all(k.endswith("StatementClassOfStockAxis") or k.endswith("EntityListingsExchangeAxis") for k, _ in dims):
                ctx[c.get("id")] = (cls[0] if cls else None, d.get("startDate"), d.get("endDate") or d.get("instant"))
    kinds, top, cover = {}, {}, None
    end = f.get("reportDate") or ""
    for e in root:
        name = e.tag.rsplit("}", 1)[-1]
        if e.get("contextRef") not in ctx or not (e.text or "").strip():
            continue
        cls, st, en = ctx[e.get("contextRef")]
        if name == "TradingSymbol" and cls:
            kinds.setdefault(cls, {})["ticker"] = e.text.strip().upper().replace("-", ".")
            continue
        try:
            v = float(e.text.strip())
        except ValueError:
            continue
        if name == "EntityCommonStockSharesOutstanding" and cls:
            kinds.setdefault(cls, {})["shares"] = v
            cover = en
        elif name in ("EarningsPerShareBasic", "EarningsPerShareDiluted", "EarningsPerShareBasicAndDiluted") and st and en == end:
            if (dt.date.fromisoformat(en) - dt.date.fromisoformat(st)).days < 340:
                continue
            slot = kinds.setdefault(cls, {}) if cls else top
            if name == "EarningsPerShareBasic" or "eps" not in slot:   # basic first: every kind of share has one
                slot["eps"] = v
        elif name in ("WeightedAverageNumberOfDilutedSharesOutstanding", "WeightedAverageNumberOfSharesOutstandingBasic") and not cls and st and en == end:
            top.setdefault("weighted", v)
    letter = lambda m: (re.findall(r"Class([A-Z])(?=[A-Z][a-z]|$)", m.split(":")[-1].replace("Member", "")) or [None])[0]
    for m, k in kinds.items():   # earnings per share given on a "per equivalent Class A share" member (Berkshire)
        if k.get("shares") and k.get("eps") is None and letter(m):
            alt = [x for x, v in kinds.items() if x != m and not v.get("shares") and v.get("eps") is not None and letter(x) == letter(m)]
            if len(alt) == 1:
                k["eps"] = kinds[alt[0]]["eps"]
    out = dict(cover=cover, report=f"{f['form']} filed {f['filingDate']}", kinds=kinds, **top)
    _CLASSES[key] = out
    return out


def class_shares(cik, ticker, kinds, asof):
    """(shares of this kind that the whole company's earnings are spread over, where it comes from, date of the
    counts), or None when the company has one kind of listed share; True in place of the count when every kind has an
    equal claim, so the reported diluted count stands. Each kind's count is turned into this kind's
    units with the earnings per share the company reports for each kind (a BRK.B share earns 1/1,500 of a BRK.A
    share; Biglari's Class B earns a fifth of Class A). Accounting rules make a company with unequal kinds report
    earnings per share for each, so a report with one figure for all kinds gives them equal claims (HEICO). Anything else is not settled by the
    filing: (None, why, None), which Test 7 counts as missing evidence rather than guessing from the prices."""
    ticker = (ticker or "").replace("-", ".")
    others = {k.replace("-", ".") for k in kinds or [] if k} - {ticker}
    others = {k for k in others if listed_name(k)}   # only other listed shares in the draw list, never notes or ETNs
    if not ticker or not cik or not others:
        return None
    sc = share_classes(cik, asof)
    if not sc:
        return None, "the annual report's XBRL file could not be read for its kinds of share", None
    bare = lambda t: (t or "").replace(".", "")
    held = {m: k for m, k in sc["kinds"].items() if k.get("shares")}
    on_cover = {bare(k.get("ticker")) for k in sc["kinds"].values()}
    if not any(k.get("ticker") for k in sc["kinds"].values()):
        return None, f"the annual report ({sc['report']}) does not list its kinds of share", None
    if not {bare(t) for t in others} & on_cover:
        return None   # the other tickers are not shares of this company's common stock (a note, an ETN, a trust preferred)
    mine = [m for m, k in sc["kinds"].items() if bare(k.get("ticker")) == bare(ticker)]
    if len(held) < 2:
        return None, f"the annual report ({sc['report']}) gives no count for each kind of share", None
    if not mine or mine[0] not in held:
        return None, f"the annual report ({sc['report']}) gives no share count for {ticker}", None
    me = held[mine[0]]
    names = ", ".join(f"{k.get('ticker') or 'unlisted ' + m.split(':')[-1].replace('Member', '')} {k['shares']:,.0f}" for m, k in sorted(held.items()))
    if all(k.get("eps") is not None for k in held.values()) and me["eps"]:
        n = sum(k["shares"] * k["eps"] / me["eps"] for k in held.values())
        return n, (f"{ticker}-equivalent shares from each kind's count and its earnings per share in the {sc['report']} "
                   f"({names})"), sc["cover"]
    if not any(k.get("eps") is not None for k in held.values()) and sc.get("eps") is not None and sc.get("weighted"):
        total = sum(k["shares"] for k in held.values())
        if abs(math.log(total / sc["weighted"])) < math.log(1.5):   # not a count of one kind's equivalents (Berkshire's)
            return True, (f"one earnings per share for every kind in the {sc['report']}, over a share count close to all "
                          f"kinds together, so each kind has an equal claim and the reported diluted count is used ({names})"), None
    return None, f"the {sc['report']} does not say how earnings are shared between its kinds of share", None


def kind_shares(cik, ticker, kinds, date, reported, ratio):
    """(shares that a price of this ticker is compared with, basis or None). reported = the diluted count already
    adjusted for splits and share receipts; it stands for a company with one kind of listed share, or kinds with equal
    claims. None in place of the count when the filing doesn't settle how earnings are shared between the kinds."""
    cs = class_shares(cik, ticker, kinds, date)
    if not cs:
        return reported, None
    n, basis, cover = cs
    if n is True:
        return reported, basis
    if n and ticker:
        n *= split_multiplier(ticker, cover, date)
    return (n / ratio if n and ratio else None), basis


def fiscal_label(end):
    """Fiscal year label from the period end (a year ending Jan 2016 is fiscal 2015)."""
    return (dt.date.fromisoformat(end) - dt.timedelta(days=92)).year


FILED = {}   # (id(facts), name) -> {year: filed date} for share counts


def yearly(facts, name, asof):
    """{fiscal_year: value} for up to 10 years, each value as LAST reported (restated) in an annual
    report filed on or before `asof`. Concepts are merged in priority order per year. Amounts are in U.S.
    dollars: read in the reporting currency and translated (reporting_currency, fx_rate)."""
    kind, specs = C[name]
    cur = reporting_currency(facts, asof)
    latest = True   # restated values, as known on the judging date
    out = {}
    if latest:
        FILED[(id(facts), name)] = {}
    for tax, concept, unit in specs:
        unit = unit.replace("USD", cur)
        rows = facts.get(tax, {}).get(concept, {}).get("units", {}).get(unit, [])
        best = {}
        for r in rows:
            form = r.get("form", "")
            if form not in ANNUAL or r.get("filed", "9999") > asof:
                continue
            end = r.get("end")
            if not end or end > asof:
                continue
            if kind == D:
                if not r.get("start"):
                    continue
                days = (dt.date.fromisoformat(end) - dt.date.fromisoformat(r["start"])).days
                if not 340 <= days <= 390:
                    continue
            y = fiscal_label(end)
            if y not in best or (r["filed"] > best[y][0] if latest else r["filed"] < best[y][0]):
                best[y] = (r["filed"], r["val"], r.get("start"), end)
        for y, (f, v, start, end) in best.items():
            if unit != "shares" and cur != "USD":
                rate = fx_rate(cur, start if kind == D else None, end)
                if rate is None:
                    continue
                v = v * rate
            if y not in out:
                out[y] = v
                if latest:
                    FILED[(id(facts), name)][y] = f
    return dict(sorted(out.items())[-10:])


BACKFILL_FIGS = ("revenue", "cost_of_revenue", "gross_profit", "operating_income", "net_income", "da", "op_cash", "capex", "interest",
                 "equity", "assets", "cash", "ltd_noncurrent")
# Diluted shares are not back-filled: XBRL shares are on today's split basis, older tables on the basis of their day.


def annual_docs(cik, f):
    """The 10-K's main document plus any Exhibit 13 (annual report) that holds the statements."""
    base = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{f['accessionNumber'].replace('-', '')}/"
    urls = [base + f["primaryDocument"]] if f.get("primaryDocument") else []
    try:
        idx = sec(base + "index.json")["directory"]["item"]
        urls += [base + i["name"] for i in idx if re.search(r"ex-?13|exhibit13|ex13", i["name"], re.I) and i["name"].lower().endswith((".htm", ".html", ".txt"))]
    except Exception:
        pass
    return urls


def backfill(cik, h, asof, max_docs=5):
    """Fill years before XBRL from the 10-K tables themselves (jobs/backfill.py). Returns notes."""
    import backfill as bf
    have = set(h["revenue"]) | set(h["net_income"])
    if len(have) >= 10:
        return []
    first_xbrl = min(have) if have else int(asof[:4])
    try:
        tenks = [f for f in all_filings(cik) if f["form"] in ("10-K", "10-K405") and f["filingDate"] <= asof]
    except Exception:
        return ["backfill: filing list unavailable"]
    # the 10-Ks whose years are not in XBRL yet: filed up to about a year after the first XBRL year
    # 10-Ks from before XBRL plus the first few with XBRL: their five-year tables reach back before
    # XBRL and confirm each other (a year needs two agreeing tables to be used)
    old = [f for f in tenks if f["filingDate"][:4] <= str(first_xbrl + 3)][:max_docs]
    docs = []
    for f in old:
        parsed = {}
        for u in annual_docs(cik, f):
            try:
                raw = sec(u, raw=True).decode("utf-8", "replace")
            except Exception:
                continue
            for fig, ys in bf.parse_doc(raw).items():
                for y, v in ys.items():
                    parsed.setdefault(fig, {}).setdefault(y, v)
        if parsed:
            docs.append((f["filingDate"], parsed))
    if not docs:
        return ["backfill: no readable tables in the older 10-Ks"]
    docs = [(fd, {k: v for k, v in d.items() if k in BACKFILL_FIGS}) for fd, d in docs]
    vals, notes = bf.merge(docs, {k: h.get(k, {}) for k in BACKFILL_FIGS})
    filled = 0
    for fig, ys in vals.items():
        for y, v in ys.items():
            if y not in h[fig] and str(y) <= asof[:4]:
                h[fig][y] = v; filled += 1
                h.setdefault("_source", {}).setdefault(fig, {})[y] = "10-K table"
    for fig in vals:
        h[fig] = dict(sorted(h[fig].items())[-10:])
    return [f"backfill: {filled} values from {len(docs)} older 10-K(s)"] + notes


def eps_from_tables(cik, asof, n=2):
    """({year: diluted EPS}, notes) from the statements and five-year table of the latest n 10-Ks filed by asof.
    Rule A2: a year counts only if two tables agree (two 10-Ks, or the statements and the five-year
    table of one 10-K). The latest filing's figure is used, so all years share one split basis."""
    import backfill as bf
    try:
        tenks = [f for f in all_filings(cik) if f["form"] in ("10-K", "10-K405") and f["filingDate"] <= asof]
    except Exception:
        return {}, ["EPS tables: filing list unavailable"]
    docs = []
    for f in sorted(tenks, key=lambda f: f["filingDate"])[-n:]:
        ys = {}
        for u in annual_docs(cik, f):
            try:
                for y, v in bf.parse_doc(sec(u, raw=True).decode("utf-8", "replace")).get("eps_diluted", {}).items():
                    ys.setdefault(int(y), (v, bf.TABLES_AGREEING.get(("eps_diluted", y, v), 1)))
            except Exception:
                continue
        if ys:
            docs.append((f["filingDate"], ys))
    return eps_agree(docs, asof)


def eps_agree(docs, asof):
    """docs: [(filed, {year: (eps, tables_in_that_10K_agreeing)})], oldest first."""
    out, notes = {}, []
    for y in sorted({y for _, ys in docs for y in ys}):
        if str(y) > asof[:4]:
            continue
        seen = [(fd, ys[y][0], ys[y][1]) for fd, ys in docs if y in ys]
        fd, v, n_in = seen[-1]                                   # the latest filing's figure
        others = [w for _, w, _ in seen[:-1] if abs(w - v) <= 0.01 * max(abs(v), 0.01)]
        if others or n_in >= 2:
            out[y] = v
            notes.append(f"diluted EPS {y}: {v} from the 10-K filed {fd}, confirmed by " +
                         ("an earlier 10-K" if others else "the statements and the five-year table"))
        else:
            notes.append(f"diluted EPS {y}: {v} in the 10-K filed {fd} only, not confirmed by a second table; not used"
                         + (f" (an earlier 10-K shows {seen[0][1]})" if len(seen) > 1 else ""))
    return out, notes


MONTH = r"(?:January|February|March|April|May|June|July|August|September|October|November|December|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)\.?"
DEBT_WORD = r"(?:notes?|debentures?|bonds?|loans?|debt|borrowings?|facility|credit\s+agreement|commercial\s+paper)"


def doc_text(raw):
    """A filing's HTML as text, table cells kept apart by ' | ' and rows by line breaks."""
    t = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", raw)
    t = re.sub(r"(?i)</t[dh]>", " | ", t)
    t = re.sub(r"(?i)</tr>|<br\s*/?>", "\n", t)
    t = html.unescape(re.sub(r"<[^>]+>", " ", t))
    return re.sub(r"[ \t\xa0\u200b]+", " ", t)


DUE_YEAR = (r"\b(?:due|matur\w*|expir\w*|repayable|payable|terminat\w*)\s+(?:(?:on|in|at|by)\s+)?(?:(?:the\s+)?(?:maturity\s+)?date\s+of\s+)?"
            r"(?:" + MONTH + r"\s+(?:\d{1,2},?\s+)?)?(20\d\d)\b(?!\s*(?:-|–|to|through)\s*20\d\d)")
CAPACITY = re.compile(r"\b(facility|facilities|revolv\w*|commercial\s+paper|line\s+of\s+credit|credit\s+line)\b", re.I)
DRAWN = re.compile(r"\b(borrow\w*|outstanding|drawn|draws)\b", re.I)
NOT_PRINCIPAL = re.compile(r"\b(interest|fair\s+value|capacity|available|availability|undrawn|unused|issuance\s+costs?|premium|discount|fees?|"
                           r"proceeds|repaid|redeemed|repurchased|extinguish\w*|retired)\b[^$]{0,40}$", re.I)
SCALE = {"thousand": 1e3, "thousands": 1e3, "million": 1e6, "millions": 1e6, "billion": 1e9, "billions": 1e9}
AMOUNT = re.compile(r"\$\s?(\d[\d,]*(?:\.\d+)?)\s*(thousand|million|billion)\b", re.I)


def _num(x):
    x = x.strip()
    if re.fullmatch(r"[—–-]+", x):
        return 0.0
    m = re.fullmatch(r"\(?\s*(\d[\d,]*(?:\.\d+)?)\s*\)?", x)
    return float(m.group(1).replace(",", "")) if m else None


def _cells(row):
    """A table row's cells without the lone '$' and empty cells."""
    return [c.strip() for c in row.split("|") if c.strip() not in ("", "$")]


def _scale(text, at, raw_total, debt):
    """The table's unit: its own 'in thousands/millions' when stated just above it, else the one that brings its
    total closest to the balance sheet's debt."""
    sc = re.findall(r"\bin\s+(thousands|millions|billions)\b", text[max(0, at - 1500):at], re.I)
    if sc:
        return SCALE[sc[-1].lower()]
    if not raw_total or not debt:
        return None
    return min((1e3, 1e6, 1e9), key=lambda s: abs(math.log(raw_total * s / debt)))


NON_DEBT = re.compile(r"\b(leases?|leasing|leased|rent(al)?s?|purchase|commitments?|pensions?|post-?retirement|benefits?|interest\s+(payments?|expense)|"
                      r"amorti[sz]ation|depreciation|investments?|securities|receivables?|contractual\s+obligations|operating|royalt\w+|"
                      r"licen[cs]\w*|content\s+obligations|purchase\s+obligations|tax\w*|grants?|awards?|options?|units)\b", re.I)
DEBT_CTX = re.compile(r"\b(debt|notes|borrowings?|loans?|debentures|bonds|senior|credit\s+facility|principal)\b", re.I)


def about_debt(ctx):
    """Whether the words just before a table (its heading) say it is a debt table: a debt word, with no word for
    leases, purchases, pensions, interest or amortization after it. "(excluding finance lease obligations)" is no lease table."""
    ctx = re.sub(r"\(?\b(excluding|exclusive\s+of|other\s+than|net\s+of)\b[^.):|]{0,120}\)?", " ", ctx, flags=re.I)
    d = [m.end() for m in DEBT_CTX.finditer(ctx)]
    n = [m.end() for m in NON_DEBT.finditer(ctx)]
    return bool(d) and (not n or max(d) > max(n))


def maturity_schedules(text, debt):
    """[{year or 'later': principal}] from repayment tables: years down the side ("2026 | $ | 500,000") or across the
    top ("Maturities by Period | 2026 | 2027 | ... | Thereafter" then rows of amounts; the Total row when there is one)."""
    found = []
    for m in re.finditer(r"maturit\w*|principal\s+(re)?payments?|repayments?\s+of|scheduled\s+payments?|payments\s+due|contractual\s+obligations",
                         text, re.I):
        seg = text[m.start():m.start() + 2500]
        lines = seg.split("\n")
        if re.match(r"principal|maturit", m.group(0), re.I):   # a "Principal payments" row under a header of years
            back = text[max(0, m.start() - 1200):m.start()].split("\n")[-10:]
            lines = back + lines
        down, n_bad, first = {}, 0, None
        for ln in lines[1:40]:
            c = _cells(ln)
            if len(c) >= 2 and (re.fullmatch(r"(fiscal\s+)?20\d\d", c[0], re.I) or re.match(r"thereafter|after\s+20\d\d|later", c[0], re.I)):
                v = _num(c[1])
                if v is None:
                    break
                first = first or ln
                down["later" if not re.search(r"\d{4}$", c[0]) or re.match(r"after", c[0], re.I) else int(c[0][-4:])] = v
            elif down and (not c or re.match(r"total", c[0], re.I)):
                break
            elif down:
                n_bad += 1
                if n_bad > 1:
                    break
        if len([k for k in down if k != "later"]) >= 3:
            at = text.find(first, m.start() - 1300)
            head = text[max(0, at - 300):at]
            if about_debt(head) and len(_cells(first)) <= 3:   # one amount column: a table of debts and leases side by side is not used
                found.append((m.start(), down))
            continue
        for i, ln in enumerate(lines[:12]):
            c = _cells(ln)
            yrs = [x for x in c if re.fullmatch(r"20\d\d|thereafter|after\s+20\d\d", x, re.I)]
            if len([x for x in yrs if x.isdigit()]) < 3 or len(yrs) < len(c) - 3:
                continue
            keys = [int(x) if x.isdigit() else "later" for x in yrs]
            rows = []
            for ln2 in lines[i + 1:i + 25]:
                c2 = _cells(ln2)
                if not c2 or re.search(r"rate|%|fair\s+value", ln2, re.I):
                    continue
                vals = [_num(x) for x in c2[1:]]
                if len(vals) >= len(keys) and all(v is not None for v in vals[:len(keys)]):
                    rows.append((c2[0], vals[:len(keys)]))
            at = text.find(ln, m.start() - 1300)
            debt_rows = [r for r in rows if re.search(r"debt|notes?|loans?|borrow|principal|maturit|debentures|bonds", r[0], re.I)
                         and not NON_DEBT.search(r[0])]
            tot = [r for r in rows if re.match(r"total", r[0], re.I)] if about_debt(text[max(0, at - 300):at]) and \
                all(not NON_DEBT.search(r[0]) for r in rows) else []
            use = tot[:1] or debt_rows   # a table mixing debt with leases or interest: its debt rows only
            if use:
                found.append((m.start(), {k: sum(r[1][j] for r in use) for j, k in enumerate(keys)}))
            break
    for sent in re.split(r"(?<=[.;])\s+(?=[A-Z(])|\n", text):   # "principal payments of $49.3 million in 2026, $1.34 billion in 2027, ..."
        runs = re.findall(r"\$\s?(\d[\d,]*(?:\.\d+)?)\s*(thousand|million|billion)\s+(?:in|during|due\s+in)\s+(?:fiscal\s+(?:year\s+)?)?(20\d\d)\b", sent, re.I)
        if len(runs) >= 3 and re.search(r"maturit|principal|repay|payments", sent, re.I) and about_debt(sent[:sent.find("$")]):
            d = {}
            for v, u, y in runs:
                d[int(y)] = d.get(int(y), 0) + float(v.replace(",", "")) * SCALE[u.lower()]
            found.append((None, d))
    out = []
    for at, d in found:
        if at is None:
            out.append(d)
            continue
        sc = _scale(text, at, sum(d.values()), debt)
        if sc:
            out.append({k: v * sc for k, v in d.items()})
    return out


def debt_instruments(text, debt):
    """[(due year, principal, rate or None)] for each debt named with a due date: prose ("$550.0 million of 4.75%
    senior notes due 2027", "a $1.2 billion term loan that matures in June 2027", "borrowings of $400 million under
    the credit facility, which expires in 2028") and debt-table rows ("Senior notes due 2027 | July 15, 2027 | 4.75 | % |
    550.0 | 550.0", the first amount being the latest year). A facility's size is not a debt; what is drawn on it is."""
    found = []
    for sent in re.split(r"(?<=[.;])\s+(?=[A-Z(])|\n", text):
        amts = list(AMOUNT.finditer(sent))
        years = [y for y in re.finditer(DUE_YEAR, sent, re.I)]
        claimed = set()
        for i, am in enumerate(amts):
            lo = amts[i - 1].end() if i else 0
            hi = amts[i + 1].start() if i + 1 < len(amts) else len(sent)
            # the due date nearest the amount on either side, up to the next amount, and not one an earlier amount took
            cands = [(am.start() - y.end(), y, sent[lo:am.start()]) for y in years if lo <= y.start() and y.end() <= am.start() and y.start() not in claimed]
            cands += [(y.start() - am.end(), y, sent[am.end():hi]) for y in years if am.end() <= y.start() and y.end() <= hi]
            cands = [c for c in cands if re.search(r"\b" + DEBT_WORD + r"\b", c[2], re.I)]
            if not cands or NOT_PRINCIPAL.search(sent[max(0, am.start() - 60):am.start()]) or \
                    re.match(r"\s*(in\s+)?(of\s+)?(borrowing\s+)?(capacity|available|availability|undrawn|unused|commitments?)\b", sent[am.end():am.end() + 40], re.I):
                continue
            _, yr, near = min(cands, key=lambda c: c[0])
            claimed.add(yr.start())
            between = sent[am.end():yr.start()] if yr.start() >= am.end() else sent[yr.end():am.start()]
            if len(set(re.findall(r"(\d{1,2}(?:\.\d{1,4})?)\s?%", between))) >= 2:
                continue   # one amount for two issues ("$1.5 billion of 4.212% Notes and 4.319% Notes"): not one debt's
            if CAPACITY.search(sent[max(0, am.start() - 80):am.end()] + near) and not DRAWN.search(sent[max(0, am.start() - 80):am.start()] + near[:60]):
                continue
            rate = re.search(r"(\d{1,2}(?:\.\d{1,4})?)\s?%", sent[max(0, am.start() - 10):am.end()] + near)
            owed = bool(re.search(r"\b(outstanding|remain\w*|owed|still\s+due)\b", sent[max(0, am.start() - 40):am.end()] + near))
            found.append((int(yr.group(1)), float(am.group(1).replace(",", "")) * SCALE[am.group(2).lower()],
                          float(rate.group(1)) if rate else None, "owed" if owed else "text"))
    rows = []
    for m in re.finditer(r"^([^|\n]*\b" + DEBT_WORD + r"\b[^|\n]*)\|([^\n]*)$", text, re.I | re.M):
        label = m.group(1)
        yr = re.search(DUE_YEAR, label, re.I) or re.search(r"\b(20\d\d)\s+(?:senior\s+|subordinated\s+|convertible\s+)?(?:notes|debentures|bonds|term\s+loan)\b", label, re.I)
        yr = int(yr.group(1)) if yr else None
        if re.search(r"\b(total|less|current\s+portion|unamorti[sz]ed|fair\s+value|interest\s+(expense|paid|payments?))\b", label, re.I):
            continue
        if yr is None and re.search(r"\|\s*(maturity(\s+date)?|due(\s+date)?|matures)\s*\|", text[max(0, m.start() - 1500):m.start()], re.I):
            # a table with a maturity column ("4.375% Senior Notes | 1,000 | 1,000 | October 2016 | November 2026"):
            # the issue date comes first, so the maturity is the later date
            dates = [int(x or z) for x, z in re.findall(MONTH + r"\s+(?:\d{1,2},?\s+)?(20\d\d)\b|\b\d{1,2}/\d{1,2}/(20\d\d)\b", m.group(2), re.I)]
            yr = max(dates) if dates else None
        if yr is None:
            continue
        rest = re.sub(MONTH + r"\s+(?:\d{1,2},?\s+)?\d{4}|\b\d{1,2}/\d{1,2}/\d{2,4}", " ", m.group(2))
        rest = re.sub(r"\d+(?:\.\d+)?\s*\|?\s*%", " ", rest)
        cell = next((v for v in map(_num, _cells(rest)) if v is not None), None)
        rate = re.search(r"(\d{1,2}(?:\.\d{1,4})?)\s?%", label + "|" + m.group(2))
        if cell is not None:
            rows.append((m.start(), yr, cell, float(rate.group(1)) if rate else None))
    if rows:
        sc = _scale(text, rows[0][0], sum(r[2] for r in rows), debt)
        found += [(y, v * sc, r, "table") for _, y, v, r in rows] if sc else []
    table = [x for x in found if x[3] == "table"]
    if table and debt and 0.85 <= sum(x[1] for x in table) / debt <= 1.15:
        found = table   # the debt table lists each debt once, at the amount owed: prose adds nothing but repeats
    # One debt named twice counts once: the same year and amount, or the same year and rate ("issued $600 million of
    # 4.75% notes due 2027" and "$550 million of the 4.75% notes due 2027 were outstanding"), keeping the amount owed.
    uniq = []
    for y, v, r, src in found:
        same = next((u for u in uniq if u[0] == y and (abs(u[1] - v) <= 0.005 * max(u[1], v, 1) and (u[2] is None or r is None or u[2] == r)
                                                      or (r is not None and u[2] == r))), None)
        if same is None:
            uniq.append([y, v, r, src])
            continue
        if same[2] is None:
            same[2] = r
        if (src == "owed") != (same[3] == "owed"):
            same[1], same[3] = (v, src) if src == "owed" else (same[1], same[3])
        else:
            same[1] = min(same[1], v)
    return [tuple(u[:3]) for u in uniq]


def debt_due_within_2y(text, last, debt):
    """(principal due in the two fiscal years after `last`, note) from a 10-K's text, or (None, why). A full repayment
    table is used when one adds up to the balance sheet's debt. Otherwise every debt named with a due date is added up;
    if together they fall well short of the debt, some of it has no readable date, so the answer is missing, never nil."""
    debt = debt or 0
    for sch in sorted(maturity_schedules(text, debt), key=lambda d: abs(math.log(max(sum(d.values()), 1) / max(debt, 1)))):
        tot = sum(sch.values())
        if debt and 0.8 <= tot / debt <= 1.25 and (last + 1) in sch:
            due = sch.get(last + 1, 0) + sch.get(last + 2, 0)
            return due, f"the 10-K's repayment table: ${sch.get(last + 1, 0) / 1e6:,.1f}m in {last + 1}, ${sch.get(last + 2, 0) / 1e6:,.1f}m in {last + 2}"
    inst = [x for x in debt_instruments(text, debt) if x[0] > last]
    if not inst:
        return None, "no debt with a readable due date in the 10-K"
    tot = sum(v for _, v, _ in inst)
    listed = ", ".join(f"{y}: ${v / 1e6:,.1f}m" for y, v, _ in sorted(inst))
    if debt and tot < 0.85 * debt:
        return None, f"only ${tot / 1e6:,.1f}m of ${debt / 1e6:,.1f}m debt has a readable due date in the 10-K ({listed})"
    if debt and tot > 1.15 * debt:   # one debt read twice (issued amount and amount still owed, say): can't tell which
        return None, f"the dated debts add up to ${tot / 1e6:,.1f}m, well over the ${debt / 1e6:,.1f}m on the balance sheet ({listed})"
    soon = sum(v for y, v, _ in inst if y <= last + 2)
    gap = debt - tot if debt else 0
    if gap > 0.01 * debt:   # debt with no readable date is taken as due soon, never as nothing due
        return soon + gap, f"the 10-K's debt note ({listed}), plus ${gap / 1e6:,.1f}m with no readable date counted as due soon"
    return soon, f"the 10-K's debt note ({listed})"


def debt_due_from_filing(cik, asof, last, debt=None):
    """(principal due in the two years after fiscal year `last`, note) from the latest 10-K filed by asof, or (None, why)."""
    try:
        tenks = [f for f in all_filings(cik) if f["form"] in ("10-K", "10-K405") and f["filingDate"] <= asof]
    except Exception:
        return None, "filing list unavailable"
    if not tenks:
        return None, "no 10-K"
    f = max(tenks, key=lambda f: f["filingDate"])
    for u in annual_docs(cik, f)[:1]:
        try:
            got, why = debt_due_within_2y(doc_text(sec(u, raw=True).decode("utf-8", "replace")), last, debt)
            return got, f"{why} ({f['filingDate'][:4]} 10-K)"
        except Exception as ex:
            return None, f"10-K unreadable ({ex})"
    return None, "no 10-K document"


def history(facts, asof, cik=None):
    h = {k: yearly(facts, k, asof) for k in C}
    h["currency"] = reporting_currency(facts, asof)
    dei = facts.get("dei", {})
    h["receipt_ratio_filed"] = sorted((r["filed"], float(r["val"])) for r in dei.get("EntityListingDepositoryReceiptRatio", {}).get("units", {}).get("pure", [])
                                      if r.get("filed", "9999") <= asof and r.get("val"))
    forms = [(r.get("filed", ""), r.get("form")) for r in dei.get("EntityCommonStockSharesOutstanding", {}).get("units", {}).get("shares", [])
             if r.get("form") in ANNUAL and r.get("filed", "9999") <= asof]
    h["foreign_filer"] = bool(forms) and max(forms)[1] in ("20-F", "40-F")
    h["backfill_notes"] = backfill(cik, h, asof, max_docs=6 if cik and cik == MAIN[0] else 3) if cik else []
    years = sorted(set(h["revenue"]) | set(h["net_income"]))[-10:]
    # Derived series -------------------------------------------------------
    gp = {}
    for y in years:
        if y in h["gross_profit"]:
            gp[y] = h["gross_profit"][y]
        elif y in h["revenue"] and y in h["cost_of_revenue"]:
            gp[y] = h["revenue"][y] - h["cost_of_revenue"][y]
    h["gross_profit_calc"] = gp
    debt, debt_basis = {}, {}
    for y in sorted(set(years) | set(h["equity"])):
        g = lambda k: h[k].get(y)
        noncur = g("ltd_noncurrent")
        if noncur is None and g("ltd_total") is not None:
            noncur = g("ltd_total") - (g("ltd_current") or 0)
        cur = g("debt_current")
        if cur is None:
            cur = (g("ltd_current") or 0) + (g("st_borrowings") or 0)
        if noncur is None and not cur:
            if any(h[k] for k in ("ltd_total", "ltd_noncurrent", "ltd_current", "debt_current", "st_borrowings")):
                continue          # company reports debt in other years: leave this year unknown
            debt[y], debt_basis[y] = 0, "no debt reported in any filing"
        else:
            debt[y], debt_basis[y] = (noncur or 0) + (cur or 0), "reported"
    h["debt"], h["debt_basis"] = debt, debt_basis
    # Debt due within two years. Many companies tag no maturity schedule; then the current portion alone would miss
    # notes due in the second year (VeriSign: $550m due 2027, current portion nil), so the 10-K's debt note is read.
    if years and h["due_1y"].get(years[-1]) is None and h["due_2y"].get(years[-1]) is None and debt.get(years[-1]):
        h["due_2y_filing"] = debt_due_from_filing(cik, asof, years[-1], debt[years[-1]]) if cik else (None, "no filing to read")
    h["cash_total"] = {y: v + (h["st_investments"].get(y) or 0) for y, v in h["cash"].items()}
    if cik and any(h["capex"].get(y) is None for y in years[-5:]):
        for y, (v, label) in own_label_capex(cik, asof, h["currency"]).items():
            if y in years and h["capex"].get(y) is None:
                h["capex"][y] = v
                h.setdefault("_source", {}).setdefault("capex", {})[y] = f"the company's own label in its annual report's XBRL: {label}"
    mineral = []
    for y in years:
        if h["capex"].get(y) is None and h["capex_mineral"].get(y) is not None:
            h["capex"][y] = h["capex_mineral"][y]
            mineral.append(y)
            h.setdefault("_source", {}).setdefault("capex", {})[y] = ("purchases of mineral, stream and royalty interests, new ones included "
                                                                       "(no property-and-equipment figure reported; TRI working rule)")
    # One basis for the whole window (TRI working rule): net income + D&A - capital spending;
    # if any year lacks a D&A figure, operating cash flow - capital spending for every year, when cash flow is there
    # for all of them; otherwise the years without D&A are data gaps. Never a mix of the two.
    with_cx = [y for y in years if h["capex"].get(y) is not None]
    need = [y for y in with_cx if h["da"].get(y) is None]
    cash_basis = bool(need) and all(h["op_cash"].get(y) is not None for y in with_cx)
    oe = {}
    for y in with_cx:
        ni, da, cx, ocf = h["net_income"].get(y), h["da"].get(y), h["capex"][y], h["op_cash"].get(y)
        if cash_basis:
            oe[y] = ocf - cx
        elif ni is not None and da is not None:
            oe[y] = ni + da - cx
    h["owner_earnings"] = oe
    h["owner_earnings_gap_years"] = [] if cash_basis else need
    h["owner_earnings_note"] = (
        ("operating cash flow - capital spending for every year (some years have no depreciation or depletion figure; one basis "
         "for the whole window; TRI working rule)" if cash_basis else
         "net income + depreciation and amortisation - total capital expenditure (maintenance capex is not reported in XBRL)"
         + (f"; no depreciation figure, so a data gap, in {', '.join(map(str, need))}" if need else ""))
        + (f"; capital spending includes purchases of new mineral, stream and royalty interests in {', '.join(map(str, mineral))} (TRI working rule)" if mineral else ""))
    h["years"] = years
    h["diluted_shares_filed"] = dict(FILED.get((id(facts), "diluted_shares"), {}))
    sh = h["diluted_shares"]
    if sh:   # a share count far from the company's usual level may be a tagging error (seen: 1,980 shares for a 130m-share company)
        odd = odd_share_counts(sh, h["net_income"], h["eps_diluted"])
        for y in odd:
            sh.pop(y); h["diluted_shares_filed"].pop(y, None)
        if odd:
            h["backfill_notes"].append(f"diluted shares for {odd} dropped: far from the usual count (tagging error)")
    # Companies with several share classes (Visa, for one) tag share counts only by class, which the
    # SEC's company-facts data leaves out. Then the count is implied: net income / diluted EPS. When
    # XBRL has no diluted EPS either, it is read from the latest 10-K tables (Class A, the traded class).
    if cik and not h["diluted_shares"] and not h["eps_diluted"]:
        eps, eps_notes = eps_from_tables(cik, asof)
        h["backfill_notes"] += ["no undimensioned XBRL share count or diluted EPS: EPS read from the 10-K tables"] + eps_notes
        if eps:
            h["eps_diluted"] = eps
    eps_filed = FILED.get((id(facts), "eps_diluted"), {})
    if not h["diluted_shares"]:
        got, notes = implied_shares(h["net_income"], h["eps_diluted"], years)
        h["diluted_shares"] = got
        h["diluted_shares_filed"].update({y: eps_filed[y] for y in got if y in eps_filed})
        h["backfill_notes"] += notes
    else:   # a few years missing beside tagged ones: fill them only if they sit close to their tagged neighbours
        got, notes = implied_shares(h["net_income"], h["eps_diluted"], [y for y in years if y not in h["diluted_shares"]], h["diluted_shares"])
        h["diluted_shares"].update(got)
        h["diluted_shares"] = dict(sorted(h["diluted_shares"].items()))
        h["diluted_shares_filed"].update({y: eps_filed[y] for y in got if y in eps_filed})
        h["backfill_notes"] += notes
    return h


def odd_share_counts(sh, ni, eps):
    """Years whose diluted share count is a tagging error. A count far from the usual level is checked against net
    income / diluted EPS for that year: kept when the two agree within 2x, dropped when they don't. With no EPS to
    check against, a count far below is dropped (a real company doesn't shrink fivefold), and one far above is dropped
    only as a one-year spike between two usual years: heavy issuing stays, so it is never missed."""
    med = sorted(sh.values())[len(sh) // 2]
    ys = sorted(sh)
    odd = []
    for i, y in enumerate(ys):
        v = sh[y]
        if 0.2 * med <= v <= 5 * med:
            continue
        n, e = ni.get(y), eps.get(y)
        if n and e and abs(e) >= 0.01 and n / e > 0:
            if not 0.5 <= v / (n / e) <= 2:
                odd.append(y)
        elif v < 0.2 * med or (0 < i < len(ys) - 1 and all(sh[z] <= 5 * med for z in (ys[i - 1], ys[i + 1]))):
            odd.append(y)
    return odd


def implied_shares(ni, eps, years, tagged=None, jump=0.10):
    """{year: net income / diluted EPS} and notes. Not for a listing year (net income for the year
    before exists but no EPS: part of the year's income came before the shares existed), and not
    when the count moves more than 10% from a neighbouring confirmed count with no explanation."""
    tagged = tagged or {}
    out, notes, raw = {}, [], {}
    for y in years:
        n, e = ni.get(y), eps.get(y)
        if n and e and abs(e) >= 0.01 and n / e > 0:
            raw[y] = round(n / e)
    for y in sorted(raw):
        if ni.get(y - 1) is not None and eps.get(y - 1) is None and (y - 1) not in tagged:
            notes.append(f"diluted shares {y}: not implied (first year with EPS, so a listing year; income before the listing breaks net income / EPS)")
            continue
        out[y] = raw[y]
    for y in sorted(out):
        nb = [v for k, v in list(tagged.items()) + list(out.items()) if abs(k - y) == 1]
        if nb and all(abs(out[y] - v) > jump * v for v in nb):
            notes.append(f"diluted shares {y}: implied {out[y]:,} is more than {jump:.0%} from the next year's count; not used")
            out.pop(y)
    if out:
        notes.append(f"diluted shares implied as net income / diluted EPS for {sorted(out)} (share counts are tagged by class only)")
    return out, notes


MAIN = [None]   # the company being judged (gets more documents than peers)


# ------------------------------------------------------------------ metrics
def _div(a, b):
    return a / b if a is not None and b not in (None, 0) else None


def _cagr(series):
    ys = sorted(series)
    if len(ys) < 3:
        return None
    a, b, n = series[ys[0]], series[ys[-1]], ys[-1] - ys[0]
    if a is None or b is None or a <= 0 or b <= 0 or n <= 0:
        return None
    return (b / a) ** (1 / n) - 1


MIN_KNOWN = 3   # Tests 3 and 6: years (of up to 10) with a figure needed to judge (the owner's rule: 3 years is enough)
MIN_HISTORY = 3   # section 1: fewer years of history than this fails Tests 3, 6 and 7


def _tax_rate(h, y):
    """Effective tax rate for the year when it is sensible (0-50%), else the U.S. federal statutory rate of that year."""
    t, p = h.get("income_tax", {}).get(y), h.get("pretax", {}).get(y)
    r = _div(t, p) if p and p > 0 else None
    if r is not None and 0 <= r <= 0.5:
        return r
    return 0.35 if y < 2018 else 0.21


def _yr_change(a, b):
    """Change from a to b as a share of a, only when a is positive."""
    return (b / a - 1) if a is not None and b is not None and a > 0 else None


def extra_metrics(h, yrs, last, oe, avg_oe5, net_debt, due2, cash_last, roe):
    """The measures beyond the basic ones: every heading is checked exhaustively, with a fallback wherever a measure can break."""
    G = lambda k: h.get(k) or {}   # tests build partial histories
    ni, eq, rev, opi = G("net_income"), G("equity"), G("revenue"), G("operating_income")
    # Return on invested capital: after-tax operating income / (debt + equity - cash). Unlike ROE it does not break when
    # buybacks have taken equity below zero, and unlike ROE it is not flattered by debt.
    ic = {y: (G("debt").get(y) or 0) + eq[y] - (G("cash_total").get(y) or 0) for y in yrs if y in eq and y in G("debt")}
    roic = {y: opi[y] * (1 - _tax_rate(h, y)) / ic[y] for y in yrs if y in ic and ic[y] > 0 and opi.get(y) is not None}
    # Debt + equity - cash below zero while operating income is positive: customers (prepaid fees, deferred revenue) fund
    # the business, so it earns its profit on no capital of its own. No ratio can be worked out; the years are counted.
    neg_cap = [y for y in yrs if y in ic and ic[y] <= 0 and (opi.get(y) or 0) > 0]
    roa = {y: v for y, v in ((y, _div(ni.get(y), G("assets").get(y))) for y in yrs) if v is not None}
    eq_known = [y for y in yrs if y in eq]
    eq_neg = [y for y in eq_known if eq[y] <= 0]
    # Earnings that turn into cash: owner earnings over net income, latest 5 years of the window
    l5 = yrs[-5:]
    ni5 = sum(ni[y] for y in l5 if y in ni and y in oe)
    oe5s = sum(oe[y] for y in l5 if y in ni and y in oe)
    conv = round(oe5s / ni5, 4) if ni5 > 0 and sum(1 for y in l5 if y in ni and y in oe) >= 3 else None
    # Where buybacks and dividends came from: owner earnings, or new debt
    pay5 = sum((G("buybacks").get(y) or 0) + (G("dividends").get(y) or 0) for y in l5)
    oe_all5 = sum(oe.get(y) or 0 for y in l5)
    d0 = G("debt").get(yrs[-6]) if len(yrs) >= 6 else (G("debt").get(yrs[0]) if yrs else None)
    debt_rise = (G("debt").get(last) - d0) if last in G("debt") and d0 is not None else None
    short = max(0, pay5 - max(oe_all5, 0))
    by_debt = (round(min(short, max(debt_rise, 0)) / pay5, 4) if pay5 > 0 and debt_rise is not None else None)
    losses5 = sum(1 for y in l5 if (ni.get(y) or 0) < 0)
    # Years with a bad result that management should explain (Test 4 step 9, Method C2)
    bad = []
    for a, b in zip(yrs, yrs[1:]):
        why = []
        c = _yr_change(rev.get(a), rev.get(b))
        if c is not None and c < -0.05:
            why.append(f"revenue fell {-c:.0%}")
        c = _yr_change(opi.get(a), opi.get(b))
        if c is not None and c < -0.10:
            why.append(f"operating income fell {-c:.0%}")
        if (ni.get(b) or 0) < 0:
            why.append("net loss")
        gi, ast = G("goodwill_impairment").get(b) or 0, G("assets").get(b)
        if ast and gi > 0.02 * ast:
            why.append(f"goodwill write-down of {gi / ast:.0%} of assets")
        if why:
            bad.append(dict(year=b, what="; ".join(why)))
    # Earning power over the window: the latest 3 years' operating income against the first 3 years'
    ok = [y for y in yrs if opi.get(y) is not None]
    trend = None
    if len(ok) >= 6:
        a3, b3 = statistics.mean(opi[y] for y in ok[:3]), statistics.mean(opi[y] for y in ok[-3:])
        trend = round(b3 / a3 - 1, 4) if a3 > 0 else None
    rk = [y for y in yrs if rev.get(y) is not None]
    rev_g = _cagr({y: rev[y] for y in rk}) if len(rk) >= 3 else None
    # Severe-recession test (Test 5): the worst owner-earnings year of the window, or half the 5-year average if that is lower
    oek = [oe[y] for y in yrs if y in oe]
    stressed = min(min(oek), 0.5 * avg_oe5) if oek and avg_oe5 is not None else None
    intr = G("interest").get(last)
    s_cover = (0.5 * opi[last] / intr) if intr and opi.get(last) is not None else (math.inf if (G("debt").get(last) or 0) == 0 else None)
    nd_y = _div(net_debt, avg_oe5) if net_debt is not None and net_debt > 0 and avg_oe5 and avg_oe5 > 0 else (0 if net_debt is not None and net_debt <= 0 else None)
    s_2y = None if stressed is None or due2 is None else (cash_last or 0) + 2 * max(stressed, 0) >= due2
    recession = None
    if nd_y is not None and s_cover is not None and s_2y is not None:
        recession = nd_y <= 3 and s_cover >= 3 and s_2y
    return dict(
        roic_by_year=roic, roic_10y_median=statistics.median(roic.values()) if len(roic) >= 3 else None,
        customer_funded_years=len(neg_cap), invested_capital_years_known=len(ic),
        roa_by_year=roa, roa_10y_avg=statistics.mean(roa.values()) if len(roa) >= 3 else None,
        equity_negative_years=len(eq_neg), equity_years_known=len(eq_known),
        roe_meaningful=bool(eq_known) and len(eq_neg) * 2 < len(eq_known),
        cash_conversion_5y=conv,
        payouts_5y=pay5, owner_earnings_5y_sum=oe_all5, debt_rise_5y=debt_rise, payouts_share_funded_by_debt=by_debt,
        losses_last5=losses5, bad_result_years=bad,
        stock_pay_share_of_owner_earnings_5y=(round(sum(G("sbc").get(y) or 0 for y in l5) / oe_all5, 4) if oe_all5 > 0 and any(y in G("sbc") for y in l5) else None),
        operating_income_trend=trend, revenue_growth_10y=round(rev_g, 4) if rev_g is not None else None,
        stressed_owner_earnings=stressed, stressed_interest_cover=(round(s_cover, 2) if s_cover not in (None, math.inf) else s_cover),
        stressed_cash_covers_2y_debt=s_2y, survives_severe_recession=recession,
    )


def metrics(h, ticker=None):
    yrs = h["years"]
    roe = {y: _div(h["net_income"].get(y), h["equity"].get(y)) for y in yrs}
    roe = {y: v for y, v in roe.items() if v is not None and h["equity"].get(y, 0) > 0}
    # Return on tangible equity: a business whose books carry goodwill or intangibles from a merger or reorganisation
    # shows a low ROE that says nothing about the business itself. Years with no tangible equity left are excluded.
    tang = {y: h["equity"][y] - (h.get("goodwill", {}).get(y) or 0) - (h.get("intangibles", {}).get(y) or 0) for y in yrs if y in h["equity"]}
    rote = {y: _div(h["net_income"].get(y), t) for y, t in tang.items() if t > 0 and h["net_income"].get(y) is not None}
    rote = {y: v for y, v in rote.items() if v is not None}
    has_intang = any((h.get("goodwill", {}).get(y) or 0) + (h.get("intangibles", {}).get(y) or 0) > 0 for y in yrs)
    gm = {y: _div(h["gross_profit_calc"].get(y), h["revenue"].get(y)) for y in yrs}
    gm = {y: v for y, v in gm.items() if v is not None}
    om = {y: _div(h["operating_income"].get(y), h["revenue"].get(y)) for y in yrs}
    om = {y: v for y, v in om.items() if v is not None}
    oe = h["owner_earnings"]
    last = yrs[-1] if yrs else None
    # the latest 5 years of the window, not the latest 5 years that happen to have a figure
    oe5 = [oe[y] for y in yrs[-5:] if y in oe]
    avg_oe5 = statistics.mean(oe5) if len(oe5) >= 3 else None
    oe_known = sum(1 for y in yrs if y in oe)
    ni_known = sum(1 for y in yrs if h["net_income"].get(y) is not None)
    # a year with net income but no capital expenditure figure is missing, not a loss
    oe_gap = oe_known < min(MIN_KNOWN, ni_known)
    # worst fall in revenue from a previous peak
    peak, worst = None, 0.0
    for y in yrs:
        r = h["revenue"].get(y)
        if r is None:
            continue
        peak = r if peak is None else max(peak, r)
        if peak > 0:
            worst = max(worst, 1 - r / peak)
    ni = [h["net_income"].get(y) for y in yrs]
    prof = [i for i, v in enumerate(ni) if v is not None and v > 0]
    turnaround = False
    if prof:
        k = prof[-1]
        prior = [v for v in ni[max(0, k - 3):k] if v is not None]
        turnaround = sum(1 for v in prior if v < 0) >= 2
    debt_last, cash_last = h["debt"].get(last), h["cash_total"].get(last)
    net_debt = debt_last - (cash_last or 0) if debt_last is not None else None
    due2, due2_note = None, "maturity schedule tagged in XBRL"
    if h["due_1y"].get(last) is not None or h["due_2y"].get(last) is not None:
        due2 = (h["due_1y"].get(last) or 0) + (h["due_2y"].get(last) or 0)
    elif last in h["debt"]:
        cur = h["debt_current"].get(last, (h["ltd_current"].get(last) or 0) + (h["st_borrowings"].get(last) or 0))
        if not h["debt"][last]:
            due2, due2_note = 0, "no debt"
        else:   # no tagged schedule: the debt note's due years, never the current portion alone (it misses year two)
            got, why = h.get("due_2y_filing") or (None, "maturity schedule not tagged")
            due2 = None if got is None else max(got, cur or 0)
            due2_note = why if got is not None else f"missing: no maturity schedule tagged and {why}"
    sh = h["diluted_shares"]
    shy = sorted(sh)
    share_change_3y = (sh[shy[-1]] / sh[shy[-4]] - 1) if len(shy) >= 4 and sh[shy[-4]] else None
    share_change_note = None
    if share_change_3y is not None:
        # Two years' counts taken from different filings can sit on different split bases. The real split records
        # (the price history's split factors between the two filings) put the older count on the newer basis, so heavy
        # issuing (50% or 100% more shares) is never mistaken for a split. Without a price history (a peer, or no
        # prices) a change close to a usual split ratio can't be told apart, so it is left blank and said to be.
        filed = h.get("diluted_shares_filed") or {}
        rows = tiingo_rows(ticker, "2005-01-01", "9999") if ticker else []
        if rows:
            f = split_multiplier(ticker, filed.get(shy[-4]), filed.get(shy[-1]) or "9999")
            share_change_3y = sh[shy[-1]] / (sh[shy[-4]] * f) - 1
            if f != 1:
                share_change_note = f"the older count is put on today's basis with the split records ({f:g} new shares for each old one)"
        elif any(abs((1 + share_change_3y) / k - 1) < 0.08 for k in (1.5, 2, 3, 4, 5, 7, 10, 1 / 2, 1 / 3, 1 / 4, 1 / 5, 1 / 10)):
            share_change_3y = None
            share_change_note = "no split records to tell a split between filings from new shares issued, so the change is not shown"
    acq5 = sum(h["acquisitions"].get(y) or 0 for y in yrs[-6:-1]) if yrs else 0
    gwi = max([h["goodwill_impairment"].get(y) or 0 for y in yrs[-5:]] or [0])
    big_acq = bool(last and h["assets"].get(last) and acq5 > 0.10 * h["assets"][last])
    x = extra_metrics(h, yrs, last, oe, avg_oe5, net_debt, due2, cash_last, roe)
    return dict(**x,
        years=yrs, years_of_history=len([y for y in yrs if y in h["revenue"] and y in h["net_income"]]),
        roe_by_year=roe, roe_10y_avg=statistics.mean(roe.values()) if len(roe) >= 3 else None,
        # the median year, not the mean: a year with almost no tangible equity left gives a ratio in the thousands of percent
        rote_by_year=rote, rote_10y_avg=statistics.median(rote.values()) if len(rote) >= 3 and has_intang else None,
        gross_margin_by_year=gm, gross_margin_10y_avg=statistics.mean(gm.values()) if len(gm) >= 3 else None,
        gross_margin_fall=(statistics.mean(gm.values()) - gm[max(gm)]) if len(gm) >= 3 else None,
        operating_margin_10y_avg=statistics.mean(om.values()) if len(om) >= 3 else None,
        operating_margin_fall=(statistics.mean(om.values()) - om[max(om)]) if len(om) >= 3 else None,
        owner_earnings_by_year=oe, owner_earnings_positive_years=None if oe_gap else sum(1 for y in yrs if (oe.get(y) or 0) > 0),
        owner_earnings_years_known=oe_known, owner_earnings_last5_known=len(oe5), owner_earnings_gap=oe_gap,
        # Test 3 step 3 compares the positive share of the years that have a figure, so a short history is not a shortfall
        owner_earnings_positive_share=None if oe_gap or not oe_known else round(sum(1 for y in yrs if (oe.get(y) or 0) > 0) / oe_known, 4),
        owner_earnings_5y_avg=avg_oe5, owner_earnings_growth_10y=_cagr(oe),
        # only the years in the 10-year window count; a year with no figure is missing, not a loss
        operating_income_positive_years=sum(1 for y in yrs if (h["operating_income"].get(y) or 0) > 0),
        operating_income_years_known=sum(1 for y in yrs if h["operating_income"].get(y) is not None),
        # Test 6 step 2 compares like with like: the profitable share of the years that have a figure,
        # and only when at least MIN_KNOWN of the window's years have one (else the row is a data gap).
        operating_income_profitable_share=(round(sum(1 for y in yrs if (h["operating_income"].get(y) or 0) > 0)
                                                 / sum(1 for y in yrs if h["operating_income"].get(y) is not None), 4)
                                           if sum(1 for y in yrs if h["operating_income"].get(y) is not None) >= MIN_KNOWN else None),
        operating_income_by_year={y: h["operating_income"][y] for y in yrs if y in h["operating_income"]},
        worst_revenue_fall=round(worst, 4), turnaround=turnaround,
        net_debt=net_debt, net_debt_in_years_of_owner_earnings=(_div(net_debt, avg_oe5) if net_debt is not None and net_debt > 0 and avg_oe5 and avg_oe5 > 0
                                                               else (0 if net_debt is not None and net_debt <= 0 else None)),
        net_cash=net_debt is not None and net_debt <= 0,
        interest_cover=_div(h["operating_income"].get(last), h["interest"].get(last)) if h["interest"].get(last) else
                       (math.inf if debt_last == 0 and h["operating_income"].get(last, 0) > 0 else None),
        debt_due_2y=due2, debt_due_2y_note=due2_note, cash_plus_1y_oe_covers_2y_debt=(None if due2 is None or oe.get(last) is None
                                                          else (cash_last or 0) + max(oe.get(last), 0) >= due2),
        diluted_share_change_3y=share_change_3y, diluted_share_change_note=share_change_note,
        acquisitions_5y=acq5, goodwill_impairment_5y_max=gwi,
        acquisition_written_down=bool(big_acq and gwi > 0.25 * acq5),
    )


def pct(values, q):
    v = sorted(values)
    if not v:
        return None
    k = (len(v) - 1) * q
    f, c = math.floor(k), math.ceil(k)
    return v[f] + (v[c] - v[f]) * (k - f)


def stats(values, x):
    v = [a for a in values if a is not None and not (isinstance(a, float) and math.isinf(a))]
    if len(v) < 5:
        return dict(peer_n=len(v), enough_peers=False)
    xs = x if x is not None and not (isinstance(x, float) and math.isinf(x)) else None
    return dict(peer_median=round(pct(v, .5), 4), peer_p25=round(pct(v, .25), 4), peer_p75=round(pct(v, .75), 4),
                company_percentile=(round(100 * sum(1 for a in v if a <= xs) / len(v)) if xs is not None else (100 if x == math.inf else None)),
                peer_n=len(v), enough_peers=True)


# ------------------------------------------------------------------ peers (rule 1b)
def submissions(cik):
    return sec(f"https://data.sec.gov/submissions/CIK{cik}.json")


def all_filings(cik, sub=None):
    sub = sub or submissions(cik)
    rows = []
    def take(block):
        keys = ("form", "filingDate", "accessionNumber", "primaryDocument", "items", "reportDate")
        n = len(block.get("form", []))
        for i in range(n):
            rows.append({k: (block.get(k) or [""] * n)[i] for k in keys})
    take(sub.get("filings", {}).get("recent", {}))
    for f in sub.get("filings", {}).get("files", []):
        try:
            take(sec(f"https://data.sec.gov/submissions/{f['name']}"))
        except Exception:
            pass
    return sorted(rows, key=lambda r: r["filingDate"], reverse=True)


def ceo_pay(facts, asof):
    """Total pay of the CEO (principal executive officer) by fiscal year, from the pay-versus-performance table that
    proxies tag in XBRL since 2023 (ecd:PeoTotalCompAmt). The latest proxy filed on or before `asof` wins for each year."""
    out = {}
    for concept in ("PeoTotalCompAmt", "PeoActuallyPaidCompAmt"):
        best = {}
        for r in facts.get("ecd", {}).get(concept, {}).get("units", {}).get("USD", []):
            if r.get("filed", "9999") > asof or not r.get("end") or not r.get("start") or r["end"] > asof:
                continue
            if r.get("segment") or not 330 <= (dt.date.fromisoformat(r["end"]) - dt.date.fromisoformat(r["start"])).days <= 400:
                continue
            y = fiscal_label(r["end"])
            if y not in best or r["filed"] > best[y][0]:
                best[y] = (r["filed"], r["val"])
        out[concept] = {y: v for y, (_, v) in sorted(best.items())}
    return out


def _xml(tag, block):
    m = re.search(rf"<{tag}>\s*(?:<value>)?\s*([^<]*)", block)
    return m.group(1).strip() if m else None


def insiders(cik, filings, date, months=24, cap=400):
    """Section 1d C5: open-market buying and selling by officers and directors in the 24 months before the judging date,
    from their Form 4 filings (codes P = bought, S = sold; grants, option exercises and tax withholding are not trades)."""
    start = (dt.date.fromisoformat(date) - dt.timedelta(days=int(months * 30.44))).isoformat()
    f4 = [f for f in filings if f["form"] == "4" and start < f["filingDate"] <= date][:cap]
    people, outsiders, read, failed = {}, {}, 0, 0
    for f in f4:
        doc = re.sub(r"^xsl[^/]*/", "", f.get("primaryDocument") or "")
        if not doc.endswith(".xml"):
            continue
        try:
            x = sec(f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{f['accessionNumber'].replace('-', '')}/{doc}", raw=True)
            x = x.decode("utf-8", "replace") if isinstance(x, bytes) else x
        except Exception:
            failed += 1
            continue
        read += 1
        name = _xml("rptOwnerName", x) or "unknown"
        # C5 asks about the people running the company: officers and directors. A holder of 10% or more who is neither
        # (an investment firm, say) trades for its own reasons and is listed apart, never counted as insider selling.
        officer_or_director = _xml("isOfficer", x) in ("1", "true") or _xml("isDirector", x) in ("1", "true")
        if not officer_or_director:
            big = outsiders.setdefault(name, dict(sold_shares=0, bought_shares=0, filings=0))
            big["filings"] += 1
            for t in re.findall(r"<nonDerivativeTransaction>(.*?)</nonDerivativeTransaction>", x, re.S):
                try:
                    n = float(_xml("transactionShares", t) or 0)
                except ValueError:
                    continue
                code = _xml("transactionCode", t)
                if code in ("S", "P"):
                    big["sold_shares" if code == "S" else "bought_shares"] += n
            continue
        title = _xml("officerTitle", x) or ("Director" if _xml("isDirector", x) in ("1", "true") else "")
        plan = _xml("aff10b5One", x) in ("1", "true")
        p = people.setdefault(name, dict(title=title, bought_shares=0, bought_value=0, sold_shares=0, sold_value=0,
                                         sales_under_10b5_1_plan=0, shares_held_after_last=None, filings=0))
        p["filings"] += 1
        for t in re.findall(r"<nonDerivativeTransaction>(.*?)</nonDerivativeTransaction>", x, re.S):
            code = _xml("transactionCode", t)
            try:
                n = float(_xml("transactionShares", t) or 0); px = float(_xml("transactionPricePerShare", t) or 0)
            except ValueError:
                continue
            if code == "P":
                p["bought_shares"] += n; p["bought_value"] += n * px
            elif code == "S":
                p["sold_shares"] += n; p["sold_value"] += n * px
                p["sales_under_10b5_1_plan"] += int(plan)
            after = _xml("sharesOwnedFollowingTransaction", t)
            if after:
                try:
                    p["shares_held_after_last"] = float(after)
                except ValueError:
                    pass
    tot = lambda k: round(sum(v[k] for v in people.values()))
    return dict(window_from=start, window_to=date, form4_filings=len(f4), read=read, unreadable=failed,
                capped=len(f4) == cap, open_market_bought_shares=tot("bought_shares"), open_market_bought_value=tot("bought_value"),
                open_market_sold_shares=tot("sold_shares"), open_market_sold_value=tot("sold_value"),
                by_person={k: {a: (round(b) if isinstance(b, float) else b) for a, b in v.items()} for k, v in people.items()},
                large_holders_not_officers={k: {a: (round(b) if isinstance(b, float) else b) for a, b in v.items()} for k, v in outsiders.items()},
                note="Officers and directors only (holders of 10% or more who are neither are listed apart and not counted). Form 4 open-market trades only (code P bought, S sold). Grants, option exercises and shares withheld for tax are not "
                     "trades. Sales under a 10b5-1 plan were set in advance. Values are the prices on the forms.")


REV_FRAMES = ("Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet")


def revenue_frame(year):
    out = {}
    for c in REV_FRAMES:
        try:
            for r in sec(f"https://data.sec.gov/api/xbrl/frames/us-gaap/{c}/USD/CY{year}.json")["data"]:
                out.setdefault(str(r["cik"]).zfill(10), r["val"])
        except Exception:
            pass
    return out


def sic_members(prefix):
    """CIKs whose SIC code (as EDGAR shows it today) starts with `prefix` (EDGAR company browse)."""
    codes = [prefix] if len(prefix) == 4 else [prefix + f"{i:0{4 - len(prefix)}d}" for i in range(10 ** (4 - len(prefix)))]
    out = set()
    for code in codes:
        for start in range(0, 5000, 100):
            try:
                page = sec(f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&SIC={code}&owner=include&count=100&start={start}",
                           raw=True).decode("utf-8", "replace")
            except Exception as e:
                if start == 0:   # the list itself couldn't be read: say so, never "1 company, 100%" (critic 155)
                    raise RuntimeError(f"the SEC's list of companies with industry code {code} could not be read ({type(e).__name__})")
                break
            ciks = set(re.findall(r"CIK=(\d{4,10})", page))
            out.update(c.zfill(10) for c in ciks)
            if len(ciks) < 100:
                break
    return out


def market_share(cik, sic, year, revenue):
    """Test 2 step 2: the company's share of revenue among SEC filers with the same 4-digit SIC code, its rank, the
    largest competitors, and the same share 5 years earlier. Objective but partial: only companies that file with the
    SEC and tag revenue in XBRL are counted (foreign and private rivals are not), so it is a floor on concentration."""
    if not (sic and revenue and revenue > 0):
        return None
    pool = sic_members(str(sic)[:4]) | {cik}   # raises when the SEC's list can't be read: market share is then a gap
    if len(pool) < 2:
        raise RuntimeError("no other company with this industry code was found, so no share can be worked out")

    def share_in(y, own=None):
        frame = {}
        for yy in (y, y - 1):
            for k, v in revenue_frame(yy).items():
                frame.setdefault(k, v)
        if own is not None:
            frame[cik] = own
        rows = sorted(((c, frame[c]) for c in pool if c in frame and frame[c] and frame[c] > 0), key=lambda r: (-r[1], r[0] != cik))
        # One group can file twice (a parent and its listed subsidiary, e.g. Accenture plc and Accenture SCA, with the same
        # revenue to the dollar): count it once, or its share and the total are doubled.
        seen, kept = set(), []
        for c, v in rows:
            if v in seen and c != cik:
                continue
            seen.add(v)
            kept.append((c, v))
        rows = kept
        tot = sum(v for _, v in rows)
        if not tot or cik not in dict(rows):
            return None, rows, tot
        return dict(rows)[cik] / tot, rows, tot

    sh, rows, tot = share_in(year, revenue)
    if sh is None:
        return None
    sh5, _, _ = share_in(year - 5)
    top = []
    for c, v in rows[:6]:
        if c == cik:
            continue
        try:
            nm = submissions(c).get("name")
        except Exception:
            nm = None
        top.append(dict(name=nm, revenue=v, share=round(v / tot, 4)))
    return dict(sic_code=str(sic)[:4], year=year, companies_counted=len(rows), share=round(sh, 4),
                rank=[c for c, _ in rows].index(cik) + 1, share_5y_earlier=round(sh5, 4) if sh5 is not None else None,
                largest_competitors=top[:5],
                note="Share of revenue among SEC filers with the same 4-digit SIC code (XBRL revenue frames). Foreign and private "
                     "competitors are not counted, so read it as a floor, together with the filings' own market-share statements.")


def peer_set(cik, sic, revenue, year, asof):
    """Rule 1b. Returns (members, level, figures-per-peer)."""
    if not (sic and revenue and revenue > 0):
        return [], None, {}
    frame = {}
    for y in (year, year - 1):
        for k, v in revenue_frame(y).items():
            frame.setdefault(k, v)
    tried, members, mets = set(), [], {}
    for level in (4, 3, 2):
        try:
            pool = sic_members(str(sic)[:level])
        except RuntimeError as e:   # the peers come from the other levels; the pack's peer count shows how many were found
            print(f"  peers: {e}", flush=True)
            pool = set()
        cands = sorted((c for c in pool if c in frame and c != cik and c not in tried and 0.25 * revenue <= frame[c] <= 4 * revenue),
                       key=lambda c: abs(math.log(frame[c] / revenue)))
        for c in cands[:60]:
            tried.add(c)
            try:
                f = sec(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{c}.json")["facts"]
            except Exception:
                continue
            h = history(f, asof, cik=c)
            m = metrics(h)
            if m["years_of_history"] < 5:
                continue
            s = submissions(c)
            members.append(dict(cik=c, name=s.get("name"), tickers=s.get("tickers") or [], revenue=frame[c], sic=s.get("sic")))
            mets[c] = (h, m)
            if len(members) >= 20 and level == 4:
                break
        print(f"  peers: SIC {str(sic)[:level]}: {len(pool)} companies, {len(cands)} in the revenue band, {len(members)} kept so far", file=sys.stderr, flush=True)
        if len(members) >= 8:
            break
    members.sort(key=lambda p: abs(math.log(p["revenue"] / revenue)))
    members = members[:20]
    return members, level, {p["cik"]: mets[p["cik"]] for p in members}


# ------------------------------------------------------------------ Test 7
def treasury_10y(date):
    try:
        txt = get("https://fred.stlouisfed.org/graph/fredgraph.csv?id=DGS10", raw=True).decode()
    except Exception:
        return None
    best = None
    for line in txt.splitlines()[1:]:
        d, _, v = line.partition(",")
        if d <= date and v.strip() not in ("", "."):
            best = float(v) / 100
    return best


# Tiingo (free plan: about 50 requests an hour). Each symbol's full daily history is fetched once
# and kept in research/cache/tiingo/ (the workflows keep that folder in the Actions cache), so a
# calibration re-run costs no requests. A 429 waits for the limit to reset, a bounded number of times.
class TiingoLimit(RuntimeError):
    """Tiingo's hourly limit was hit and the run was told not to wait (TRI_TIINGO_STOP=1): a waiting
    runner is billed by the minute, so the run saves what it has and the next one carries on."""


TCACHE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "research", "cache", "tiingo")
_hist = {}


def _tiingo_history(ticker):
    t = ticker.lower().replace(".", "-")
    if t in _hist:
        return _hist[t]
    path = os.path.join(TCACHE, t + ".json")
    today = dt.date.today().isoformat()
    if os.path.exists(path):
        d = json.load(open(path))
        if d.get("fetched", "") >= (dt.date.today() - dt.timedelta(days=3)).isoformat() or d.get("delisted"):
            _hist[t] = d["rows"]; return d["rows"]
    key = os.environ.get("PRICE_API_KEY")
    if not key:
        _hist[t] = []; return []
    rows = None
    for attempt in range(int(os.environ.get("TRI_TIINGO_WAITS", "4")) + 1):
        try:
            raw = get(f"https://api.tiingo.com/tiingo/daily/{t}/prices?startDate=2005-01-01&endDate={today}&format=json&columns=date,close,splitFactor&token={key}")
            rows = [[r["date"][:10], r["close"], r.get("splitFactor") or 1.0] for r in raw]
            break
        except Exception as e:
            if "429" in str(e) and os.environ.get("TRI_TIINGO_STOP") == "1":
                raise TiingoLimit(f"Tiingo hourly limit reached at {t}")
            if "429" in str(e) and attempt < int(os.environ.get("TRI_TIINGO_WAITS", "4")):
                print(f"  Tiingo hourly limit reached; waiting 16 minutes (wait {attempt + 1})", file=sys.stderr, flush=True)
                time.sleep(960); continue
            if "404" in str(e):
                rows = []
            break
    if rows is None:
        _hist[t] = []; return []
    os.makedirs(TCACHE, exist_ok=True)
    json.dump(dict(fetched=today, rows=rows), open(path, "w"))
    _hist[t] = rows
    return rows


def close_price(ticker, date):
    """Raw (unadjusted) close on `date`, or the last trading day before it within a week."""
    if not ticker:
        return None
    lo = (dt.date.fromisoformat(date) - dt.timedelta(days=7)).isoformat()
    best = None
    for d, c, _ in _tiingo_history(ticker):
        if lo <= d <= date:
            best = c
    return best


def tiingo_rows(ticker, start, end):
    if not ticker:
        return []
    return [dict(date=d, close=c, splitFactor=f) for d, c, f in _tiingo_history(ticker) if start <= d <= end]


def split_multiplier(ticker, after, upto):
    """Product of stock splits with effective dates after `after` and up to `upto` (Tiingo)."""
    if not after or after >= upto:
        return 1.0
    f = 1.0
    for r in tiingo_rows(ticker, after, upto):
        if r["date"][:10] > after and (r.get("splitFactor") or 1.0) != 1.0:
            f *= r["splitFactor"]
    return f


def own_history_multiples(ticker, h, m, date, cik=None, kind_ratio=1.0):
    """Section 1c fallback for Test 7 step 3 when fewer than 5 peers have prices: the company's
    own price multiple at each past fiscal year end (price on the as-of share basis, using Tiingo's
    split factors, divided by that year's owner earnings per share)."""
    yrs = [y for y in m["years"][:-1] if h["owner_earnings"].get(y) and h["diluted_shares"].get(y)]
    if not (ticker and len(yrs) >= 5):
        return []
    rows = tiingo_rows(ticker, f"{yrs[0]}-01-01", date)
    if not rows:
        return []
    # cumulative split factor from each day to the as-of date
    factor, cum = {}, 1.0
    for r in reversed(rows):
        factor[r["date"][:10]] = cum
        cum *= r.get("splitFactor") or 1.0
    out = []
    for y in yrs:
        ends = [r for r in rows if r["date"][:4] == str(y + 1) and r["date"][5:7] <= "03"] or [r for r in rows if r["date"][:4] == str(y)]
        if not ends:
            continue
        r = ends[0] if ends[0]["date"][:4] == str(y + 1) else ends[-1]
        px = r["close"] / factor[r["date"][:10]] if factor.get(r["date"][:10]) else None
        sh_asof = h["diluted_shares"][y] * split_multiplier(ticker, h["diluted_shares_filed"].get(y), date)
        ratio = receipt_ratio(h, ticker, h["diluted_shares_filed"].get(y), cik)[0]
        if not ratio:
            continue
        oeps = h["owner_earnings"][y] / (sh_asof / ratio / kind_ratio)
        if px and oeps > 0:
            out.append(px / oeps)
    return out


def value_per_share(base_oe, growth, rate, shares):
    if None in (base_oe, growth, rate, shares) or base_oe <= 0 or shares <= 0 or rate <= 0:
        return None
    total, oe = 0.0, base_oe
    for t in range(1, 11):
        oe *= 1 + growth
        total += oe / (1 + rate) ** t
    total += (oe / rate) / (1 + rate) ** 10          # no growth after year 10
    return total / shares


def test7(m, h, price, date, peer_mets, peer_members, ticker=None, cik=None, kinds=None):
    """Section 2, Test 7, exactly as written. The price never reaches the model."""
    out = dict(_ticker=ticker, as_of=date, rule="Pass if price <= conservative value per share AND price multiple <= peer 25th percentile")
    shares = h["diluted_shares"].get(m["years"][-1]) if m["years"] else None
    filed = h["diluted_shares_filed"].get(m["years"][-1]) if m["years"] else None
    if shares and ticker:   # a split after the last annual report would otherwise mismatch the price
        shares *= split_multiplier(ticker, filed, date)
    ratio, ratio_basis = receipt_ratio(h, ticker, filed, cik)
    if shares:   # the price is per listed share: a receipt standing for several shares is counted as one
        shares = shares / ratio if ratio else None
    out.update(currency=h.get("currency", "USD"), shares_per_listed_share=ratio, shares_per_listed_share_basis=ratio_basis)
    cr, rep = 1.0, shares
    cs = None
    if shares:
        shares, basis = kind_shares(cik, ticker, kinds, date, shares, ratio)
        if basis:   # two or more kinds of listed share: the count in this kind's units, from the filing's own figures
            cs = (shares, basis)
            out.update(kind_of_share_shares=round(shares) if shares else None, kind_of_share_basis=basis)
            cr = rep / shares if shares else 1.0   # past years' counts are in the reported basis: the same step turns them
    base = m["owner_earnings_5y_avg"]
    own_g = m["owner_earnings_growth_10y"]
    peer_g = [pm["owner_earnings_growth_10y"] for _, pm in peer_mets.values() if pm["owner_earnings_growth_10y"] is not None]
    peer_g_med = pct(peer_g, .5) if len(peer_g) >= 5 else None
    if own_g is None and peer_g_med is None:
        g, g_note = None, "growth cannot be computed for the company or 5+ peers"
    elif own_g is None:
        g, g_note = min(0.0, peer_g_med), "company growth not computable (a negative or missing start year); lower of zero and the peer median used"
    elif peer_g_med is None:
        g, g_note = min(0.0, own_g), "fewer than 5 peers with a growth rate; lower of zero and the company's own growth used"
    else:
        g, g_note = min(own_g, peer_g_med), "lower of the company's and the peer median growth"
    rate = treasury_10y(date)
    vps = value_per_share(base, g, rate, shares)
    oeps = base / shares if base and shares else None
    multiple = price / oeps if price and oeps and oeps > 0 else None
    peer_mult = []
    for p in [p for p in peer_members if p.get("tickers")]:   # every peer, as the rules say (critic 152: only the first 10 were priced)
        _, pm = peer_mets[p["cik"]]
        ph = peer_mets[p["cik"]][0]
        psh = ph["diluted_shares"].get(pm["years"][-1]) if pm["years"] else None
        pb = pm["owner_earnings_5y_avg"]
        ptk = (p.get("tickers") or [None])[0]
        pp = close_price(ptk, date)
        if psh and pp:
            pfiled = ph["diluted_shares_filed"].get(pm["years"][-1])
            psh *= split_multiplier(ptk, pfiled, date)
            pr = receipt_ratio(ph, ptk, pfiled, p["cik"])[0]
            psh = psh / pr if pr else None
            psh = kind_shares(p["cik"], ptk, p.get("tickers"), date, psh, pr)[0] if psh else None   # a peer with kinds of share too
        if pp and psh and pb and pb > 0:
            peer_mult.append(pp / (pb / psh))
    p25, p25_basis = (pct(peer_mult, .25), "peer") if len(peer_mult) >= 5 else (None, None)
    own = []
    if p25 is None:
        own = own_history_multiples(out.get("_ticker"), h, m, date, cik, cr)
        if len(own) >= 5:
            p25, p25_basis = pct(own, .25), "judgement: the company's own price multiples at its past 5-10 fiscal year ends (section 1c), because fewer than 5 peers have price data"
    below_value = (price <= vps) if price and vps else None
    cheap_vs_peers = (multiple <= p25) if multiple and p25 else None
    missing = [k for k, v in (("price", price), ("5-year owner earnings", base), ("growth", g), ("10-year Treasury yield", rate),
                              ("diluted shares" if ratio and not cs else f"shares of this kind ({cs[1]})" if ratio else f"diluted shares per listed share ({ratio_basis})", shares), ("price-multiple comparison (5+ peers, or 5+ years of own history)", p25)) if v is None]
    result = "pass" if below_value and cheap_vs_peers else "fail"
    out.update(base_owner_earnings=base, growth_company=own_g, growth_peer_median=peer_g_med, growth_used=g, growth_note=g_note,
               discount_rate=rate, diluted_shares=shares, conservative_value_per_share=round(vps, 2) if vps else None, price=price,
               price_multiple=round(multiple, 2) if multiple else None, peer_multiple_p25=round(p25, 2) if p25 else None,
               peer_multiples_n=len(peer_mult), own_history_multiples_n=len(own), multiple_comparison_basis=p25_basis, price_at_or_below_value=below_value, multiple_at_or_below_peer_p25=cheap_vs_peers,
               missing=missing, result=result,
               margin_of_safety=round(1 - price / vps, 3) if price and vps else None)
    out.pop("_ticker", None)
    if base is None:
        out["data_gap"] = (f"DATA GAP, not losses: only {m.get('owner_earnings_last5_known', 0)} of the latest 5 years have both net income and "
                           "capital expenditure, so owner earnings and the value per share cannot be worked out; missing evidence counts as a Fail (P6)")
    if m["years_of_history"] < MIN_HISTORY:
        out.update(result="fail", reason=f"fewer than {MIN_HISTORY} years of financial history (section 1)")
    return out


def retest7(t7, price, split=1.0):
    """Test 7 re-run at a new price (protocol 3.14: the decision-day close), from the stored
    value per share, owner earnings, shares and comparison multiple. Nothing else changes, except that a split since
    the research (split = new shares per old share) is applied to the stored per-share value and share count, so a
    price halved by a 2-for-1 split is never mistaken for a bargain."""
    vps, base, shares, p25 = (t7 or {}).get("conservative_value_per_share"), (t7 or {}).get("base_owner_earnings"), \
        (t7 or {}).get("diluted_shares"), (t7 or {}).get("peer_multiple_p25")
    split = split or 1.0
    vps = round(vps / split, 2) if vps else vps
    shares = shares * split if shares else shares
    oeps = base / shares if base and shares else None
    multiple = price / oeps if price and oeps and oeps > 0 else None
    below = bool(price and vps and price <= vps)
    cheap = bool(multiple and p25 and multiple <= p25)
    return dict(result="pass" if below and cheap else "fail", price=price, conservative_value_per_share=vps,
                price_multiple=round(multiple, 2) if multiple else None, peer_multiple_p25=p25,
                margin_of_safety=round(1 - price / vps, 3) if price and vps else None)


# ------------------------------------------------------------------ filing text
class _Text(HTMLParser):
    BLOCK = {"p", "div", "br", "tr", "li", "h1", "h2", "h3", "h4", "h5", "h6", "table", "section"}
    VOID = {"br", "img", "hr", "meta", "link", "input"}
    def __init__(self):
        super().__init__(convert_charrefs=True); self.parts, self.stack, self.hidden = [], [], 0
    def handle_starttag(self, tag, attrs):
        style = "".join((v or "") for k, v in attrs if k == "style").replace(" ", "").lower()
        if re.search(r"page-break-(before|after):always|break-(before|after):page", style):
            self.parts.append("\n" + PAGE_MARK + "\n")          # where the printed page ends (often an <hr>)
        if tag in self.VOID:
            if tag == "br":
                self.parts.append("\n")
            return
        hide = tag in ("script", "style", "head", "title") or "display:none" in style
        self.stack.append((tag, hide)); self.hidden += hide
        if tag in self.BLOCK:
            self.parts.append("\n")
    def handle_endtag(self, tag):
        if tag in self.VOID:
            return
        while self.stack:                       # pop to the matching tag (tolerates sloppy HTML)
            t, hide = self.stack.pop(); self.hidden -= hide
            if t == tag:
                break
        if tag in ("td", "th"):
            self.parts.append(" | ")
        if tag in self.BLOCK:
            self.parts.append("\n")
    def handle_data(self, d):
        if not self.hidden:
            self.parts.append(d)


PAGE_MARK = "[[TRI-PAGE-BREAK]]"


def to_text(raw, pages=False):
    """Plain text of a filing. With pages=True, page breaks stay in as PAGE_MARK lines, so a
    quotation can be placed on its printed page; otherwise they are dropped."""
    s = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw
    s = re.sub(r"(?is)<ix:header>.*?</ix:header>", " ", s)
    if "<" in s[:2000] or "<html" in s.lower()[:5000]:
        p = _Text(); p.feed(s); s = "".join(p.parts)
    s = html.unescape(s).replace("\xa0", " ")
    s = re.sub(r"[ \t\r\f\v]+", " ", s)
    s = re.sub(r"\n\s*\n+", "\n", s)
    if not pages:
        s = re.sub(r"\n?" + re.escape(PAGE_MARK) + r"\n?", "\n", s)
    return s.strip()


SEP = r"[\s\.\:\-–—\|]*"
ITEM_RE = {
    "1": r"item\s*1"+SEP+r"(and\s*2"+SEP+r")?business",
    "1a": r"item\s*1a"+SEP+r"risk\s*factors",
    "1b": r"item\s*1b"+SEP+r"unresolved",
    "1c": r"item\s*1c"+SEP+r"cybersecurity",
    "2": r"item\s*2"+SEP+r"(description\s*of\s*)?propert",
    "3": r"item\s*3"+SEP+r"legal\s*proceedings",
    "4": r"item\s*4"+SEP+r"(mine\s*safety|submission|\(?removed|reserved)",
    "5": r"item\s*5"+SEP+r"market",
    "7": r"item\s*7"+SEP+r"management.{0,3}s\s*discussion",
    "7a": r"item\s*7a"+SEP+r"quantitative",
    "8": r"item\s*8"+SEP+r"financial\s*statements",
    "9": r"item\s*9"+SEP+r"changes\s*in",
    "9a": r"item\s*9a"+SEP+r"(\(t\)\s*)?controls",
    "9b": r"item\s*9b"+SEP+r"other",
}
NEXT = {"1": ["1a", "1b", "2"], "1a": ["1b", "1c", "2"], "3": ["4", "5"], "7": ["7a", "8"], "9a": ["9b", "9"], "8": ["9", "9a"]}


def section(text, item):
    """The longest span from an Item heading to the next Item heading (skips the table of contents)."""
    low = text.lower()
    starts = [m.start() for m in re.finditer(ITEM_RE[item], low)]
    ends = sorted(m.start() for n in NEXT.get(item, []) for m in re.finditer(ITEM_RE[n], low))
    best = ""
    for s in starts:
        e = next((x for x in ends if x > s + 5), None)
        chunk = text[s:e] if e else text[s:s + 60000]
        if len(chunk) > len(best):
            best = chunk
    return best


def clip(s, n):
    s = s.strip()
    return s if len(s) <= n else s[:n].rsplit(" ", 1)[0] + f" […cut at {n:,} characters of {len(s):,}]"


def find_snippets(text, pattern, width=350, limit=4):
    out = []
    for m in re.finditer(pattern, text, flags=re.I):
        a, b = max(0, m.start() - width), min(len(text), m.end() + width)
        while a > 0 and not text[a - 1].isspace() and m.start() - a < width + 40:   # start and end on whole words,
            a -= 1                                                                  # so no half name survives blinding
        while b < len(text) and not text[b].isspace() and b - m.end() < width + 40:
            b += 1
        out.append(re.sub(r"\s+", " ", text[a:b]).strip())
        if len(out) >= limit:
            break
    return out


def doc_url(cik, f):
    return f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{f['accessionNumber'].replace('-', '')}/{f['primaryDocument']}"


def filing_text(cik, f, pages=False):
    try:
        return to_text(sec(doc_url(cik, f), raw=True), pages=pages)
    except Exception:
        return ""


# Foreign issuers file a 20-F or a 40-F, not a 10-K. The same four kinds of text live under other
# headings: a 20-F has its own Item numbers; a 40-F puts the business and risks in an Annual
# Information Form exhibit and the MD&A in another exhibit. Each maps to the 10-K Item it stands for.
FOREIGN_20F = {   # 10-K key: (start heading, [end headings])
    "1": (r"item\s*4"+SEP+r"information\s*on\s*the\s*company", [r"item\s*4a", r"item\s*5"+SEP]),
    "1a": (r"risk\s*factors", [r"item\s*4"+SEP+r"information\s*on"]),
    "3": (r"legal\s*proceedings", [r"\n\s*[a-z]\.\s*\d", r"item\s*\d"]),
    "7": (r"item\s*5"+SEP+r"operating\s*and\s*financial\s*review", [r"item\s*6"+SEP]),
    "8": (r"item\s*18"+SEP+r"financial\s*statements", [r"item\s*19"]),
    "9a": (r"item\s*15"+SEP+r"controls\s*and\s*procedures", [r"item\s*16"]),
}
FOREIGN_LABEL = {"20-F": {"1": "Item 4 (Information on the company)", "1a": "Item 3.D (Risk factors)", "3": "Legal proceedings",
                          "7": "Item 5 (Operating and financial review)", "9a": "Item 15 (Controls and procedures)"},
                 "40-F": {"1": "Annual information form (Business)", "1a": "Annual information form (Risk factors)",
                          "3": "Annual information form (Legal proceedings)", "7": "Management's discussion and analysis",
                          "9a": "Controls and procedures"}}


def span(text, start_re, end_res, cap=60000):
    """Like section(): the longest stretch from a heading at the start of a line to the next end
    heading (so a contents line, a short hop to the next heading, loses to the real section)."""
    low = text.lower()
    starts = [m.start() for m in re.finditer(r"(?m)^[ \t]*(?:[a-z0-9]{1,2}[.)]\s*)?" + start_re, low)
              if not re.search(r"\.{3,}|\s\d{1,3}\s*$", low[m.start():(low.find("\n", m.start()) + 1 or len(low)) - 1])]   # not a contents line
    ends = sorted(set(m.start() for r in end_res for m in re.finditer(r"(?m)^[ \t]*" + r, low)) | set(starts))
    best = ""
    for st in starts:
        e = next((x for x in ends if x > st + 40), None)       # a contents line stops at the real heading
        chunk = text[st:min(e, st + cap) if e else st + cap]
        if len(chunk) > len(best):
            best = chunk
    return best


def exhibits(cik, f):
    """[(name, text)] for the filing's .htm/.txt exhibits (a 40-F's AIF, MD&A, statements)."""
    base = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{f['accessionNumber'].replace('-', '')}/"
    out = []
    try:
        for i in sec(base + "index.json")["directory"]["item"]:
            n = i["name"]
            if n != f.get("primaryDocument") and n.lower().endswith((".htm", ".html", ".txt")) and not n.lower().endswith("-index.htm") \
                    and re.search(r"ex|99", n, re.I):
                try:
                    out.append((n, to_text(sec(base + n, raw=True))))
                except Exception:
                    pass
    except Exception:
        pass
    return out


def foreign_sections(cik, f, t):
    """{10-K key: text} for a 20-F or a 40-F."""
    if f["form"].startswith("20-F"):
        return {k: span(t, a, b) for k, (a, b) in FOREIGN_20F.items()}
    ex = exhibits(cik, f)
    aif = max((x for n, x in ex if re.search(r"annual\s+information\s+form", x[:6000], re.I)), key=len, default="")
    mda = max((x for n, x in ex if re.search(r"management.{0,3}s\s+discussion\s+and\s+analysis", x[:6000], re.I)), key=len, default="")
    fs = max((x for n, x in ex if re.search(r"consolidated\s+(balance\s+sheets?|statements?\s+of\s+financial\s+position)", x[:20000], re.I)), key=len, default="")
    return {
        "1": next((x for x in (span(aif, h, [r"risk\s+factors", r"dividends", r"description\s+of\s+capital"])
                               for h in (r"(general\s+)?description\s+of\s+(the|our)\s+business", r"general\s+development\s+of\s+the\s+business",
                                         r"business\s+overview", r"our\s+business\s*\n")) if len(x) > 3000), ""),
        "1a": span(aif, r"risk\s+factors", [r"dividends", r"description\s+of\s+capital", r"market\s+for\s+securities", r"legal\s+proceedings"]),
        "3": span(aif, r"legal\s+proceedings", [r"interest\s+of\s+management", r"transfer\s+agent", r"material\s+contracts"], cap=8000),
        "7": mda,
        "8": fs,
        "9a": span(t + "\n" + mda, r"(disclosure\s+)?controls\s+and\s+procedures", [r"notices?\s+pursuant", r"code\s+of\s+ethics", r"audit\s+committee"], cap=8000),
    }


def ten_k_sections(cik, f):
    t = filing_text(cik, f)
    foreign = f.get("form", "10-K").startswith(("20-F", "40-F"))
    secs = foreign_sections(cik, f, t) if foreign else {k: section(t, k) for k in ("1", "1a", "3", "7", "8", "9a")}
    item8 = secs.pop("8")
    seg = ""
    for m in re.finditer(r"(?i)\n[^\n]{0,40}segment (information|reporting|data)[^\n]{0,60}\n", item8 or t):
        seg = (item8 or t)[m.start():m.start() + 13000]
    if not seg:   # a one-segment company says so in a sentence, not a note of its own (Visa: "one reportable segment")
        m = re.search(r"(?i)[^.\n]{0,200}\b(one|single|a single) (reportable |operating |business )?segment\b[^.]{0,400}\.", item8 or t)
        seg = m.group(0).strip() if m else ""
    if not foreign and secs.get("3") and len(secs["3"]) < 2000:
        # Item 3 often just says "Refer to Note 22 - Legal Matters" (Visa 2010). Follow it to the note itself, or the
        # legal matters are never read (calibration, Visa 2011: "uncollected legal disclosures").
        ref = re.search(r"(?i)note\s*(\d{1,2})\s*[\u2014\u2013\-.:]?\s*\n?\s*([A-Za-z ,&]{3,60})", secs["3"])
        if ref:
            n = ref.group(1)
            heads = [h for h in re.finditer(r"(?im)^\s*(note\s*)?" + n + r"\s*[\u2014\u2013\-.:)]\s*(legal|litigation|commitments|contingenc)[^\n]{0,80}$", t)]
            if heads:
                h = heads[-1]   # the note itself comes after every cross-reference to it
                nxt = re.search(r"(?im)^\s*(note\s*)?" + str(int(n) + 1) + r"\s*[\u2014\u2013\-.:)]\s*[A-Z][^\n]{0,80}$", t[h.end():])
                note = t[h.start():h.end() + (nxt.start() if nxt else 40000)]
                secs["3"] = secs["3"].rstrip() + "\n\n[The note Item 3 refers to, from the financial statements:]\n" + note
    flags = dict(
        going_concern=find_snippets(t, r"substantial doubt[^.]{0,120}going concern|going concern[^.]{0,120}substantial doubt"),
        covenant_breach_or_waiver=find_snippets(t, r"(not in compliance|breach(ed)?|waiver)[^.]{0,80}covenant|covenant[^.]{0,80}(waiver|breach|not in compliance)"),
        customer_concentration=find_snippets(t, r"(\d{1,2}(\.\d)?%|ten percent)[^.]{0,120}(of (our |its |the company.s )?(total |net |consolidated )?(revenue|sales|net sales))[^.]{0,80}customer"
                                             r"|customer[^.]{0,120}(\d{1,2}(\.\d)?%|ten percent)[^.]{0,60}(revenue|sales)", limit=5),
        material_weakness=find_snippets(secs["9a"] or t, r"(identified|disclosed|reported|remediat\w*|concluded that)[^.]{0,120}material weakness(es)?"
                                        r"|material weakness(es)? (was|were|has been|have been|existed|exists) (identified|reported|in our)", limit=3),
        non_gaap_adjusted=find_snippets(secs["7"] or "", r"(adjusted|non-gaap|non gaap)\s+(net income|earnings|ebitda|operating income|eps)", width=200, limit=4),
    )
    # Generous, so a clause near the end of a long Item 1 (a contract's renewal terms, say) is never cut off.
    # The whole risk section as a rule (critic 139: a bot read 35,000 of 60,707 characters and wrote as if it had read it
    # all); about 80k tokens in all, inside every model the chain allows (128k+ context). A cut is marked "[…cut at …]".
    budget = {"1": 45000, "1a": 100000, "3": 60000, "7": 60000, "9a": 6000}
    return dict(doc=f.get("form") if foreign else "10-K", filed=f["filingDate"], period=f.get("reportDate"), length=len(t),
                labels=FOREIGN_LABEL.get(f.get("form", "")[:4]) if foreign else None,
                sections={("item_" + k): clip(v, budget[k]) for k, v in secs.items()},
                segment_note=clip(seg, 12000), fact_flags=flags,
                found={k: bool(v) for k, v in secs.items()})


def proxy_sections(cik, f):
    t = filing_text(cik, f)
    def grab(pattern, n):
        """The section itself, not its line in the table of contents or a passing 'see ...':
        a table-of-contents entry is followed by page numbers on their own lines, and a real
        heading starts its line. Among the rest, the first heading wins."""
        heads, others = [], []
        for m in re.finditer(pattern, t, flags=re.I):
            chunk = t[m.start():m.start() + n]
            head = chunk[:700]
            if re.search(r"\.{5,}", head[:200]) or len(re.findall(r"(?m)^\s*\d{1,3}\s*\|?\s*$", head)) >= 2:
                continue
            a, z = t.rfind("\n", 0, m.start()) + 1, t.find("\n", m.end())
            line = re.sub(r"[\s|]+", " ", t[a:z if z >= 0 else len(t)]).strip()
            (heads if len(line) <= len(m.group(0)) + 40 and not re.search(r"[.;:,”\"]\s*$", line) else others).append(chunk)
        best = (heads or others or [""])[0]
        return clip(best, n)
    return dict(doc="DEF 14A", filed=f["filingDate"],
                related_party=grab(r"(certain relationships and related|related[- ]person transactions|related[- ]party transactions|transactions with related persons)", 15000),
                summary_compensation=grab(r"summary compensation table", 15000),
                ownership=grab(r"(security ownership of certain beneficial owners|beneficial ownership of)", 8000))


def website_gaps(docs):
    """What the SEC filings didn't give (protocol 1e): the company's website is read for these."""
    ar, gaps = docs.get("annual_report"), []
    if not ar:
        gaps.append("no annual report on EDGAR before the judging date")
    else:
        gaps += [f"annual report text not found on EDGAR: item_{k}" for k, v in (ar.get("found") or {}).items() if not v]
    if not docs.get("proxy"):
        gaps.append("no proxy statement on EDGAR (pay, related parties, ownership)")
    gaps.append("letters to shareholders (EDGAR holds them only inside an annual report)")
    return gaps


def website(cik, sub, date, tenk, docs):
    """The company's own investor website, read for what EDGAR lacked (protocol 1e). Off with TRI_WEBSITE=0."""
    if os.environ.get("TRI_WEBSITE", "1") == "0":
        return dict(skipped="TRI_WEBSITE=0")
    import irsite
    gaps = website_gaps(docs)
    try:
        t = filing_text(cik, tenk) if tenk else ""
        if tenk and tenk["form"].startswith("40-F"):
            t += "\n".join(x for _, x in exhibits(cik, tenk))[:3_000_000]
        res = irsite.gather(cik, sub, date, t, gaps, log=lambda m: print(m, flush=True))
    except Exception as e:
        return dict(error=f"the company website could not be read: {str(e)[:200]}", why=gaps)
    # Keep the website's text only where it fills a gap; the SEC filing stays the source of record
    ar = docs.get("annual_report") or {}
    have = {("item_" + k) for k, v in (ar.get("found") or {}).items() if v}
    if docs.get("proxy"):
        have |= {"summary_compensation", "related_party", "ownership"}
    res["sections"] = {k: v for k, v in res.get("sections", {}).items() if k not in have}
    res["note"] = ("Documents from the company's own website, not filed with the SEC. They fill what EDGAR lacked (listed under why). "
                   "Cite them by id (W1, W2...) with the page shown as [p. N]. Where an SEC filing covers the same ground, the filing is the source of record.")
    return res


def clean(o):
    if isinstance(o, float) and math.isinf(o):
        return "infinite (no interest expense)"
    if isinstance(o, dict):
        return {str(k): clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [clean(v) for v in o]
    return o


# ------------------------------------------------------------------ the pack
# A fault in this code (not a busy or missing source) that leaves a part of the evidence out is reported to the owner
# at once, as a GitHub issue per part (critic 135: market share failed silently for every company for a week).
CODE_FAULTS = (NameError, TypeError, KeyError, IndexError, AttributeError, ValueError, ZeroDivisionError, UnboundLocalError)


def part_failed(part, e, cik):
    if not isinstance(e, CODE_FAULTS):
        return
    import common
    common.issue_once(f"Part of the evidence failed: {part}",
                      f"Building the evidence for {cik} stopped part-way through {part}: {type(e).__name__}: {str(e)[:300]}. "
                      "The research carried on without it, so every company researched since gets no figure there until the code "
                      "is fixed. Close this issue once it is fixed; a new one opens if it happens again.", label="review", state="open")


def build(cik, date, price=None, ticker=None):
    if not cik:
        # A listed share with no SEC number of its own: the SEC's ticker list may know it; if not, there is nothing
        # filed to read, so the pack is built empty and the research ends in a Fail for missing evidence, not a crash.
        try:
            cik = {v["ticker"].upper(): v["cik_str"] for v in sec("https://www.sec.gov/files/company_tickers.json").values()}.get(str(ticker or "").upper())
        except Exception:
            cik = None
    if not cik:
        cik = "0000000000"
        _cache[f"https://data.sec.gov/submissions/CIK{cik}.json"] = {"name": ticker or "", "filings": {"recent": {}}, "no_sec_number": True}
    cik = str(cik).zfill(10)
    sub = submissions(cik)
    try:
        if sub.get("no_sec_number"):
            raise LookupError("404: no SEC number")
        facts = sec(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json")["facts"]
    except Exception as e:
        if "404" not in str(e):
            raise
        # no financial figures filed in a form the SEC reads (a new shell, a fund): the pack is built with none, so
        # the tests that need figures fail for missing evidence and the research ends in a verdict, not a crash
        facts = {}
    added_reports = add_missing_reports(cik, facts, date)
    MAIN[0] = cik
    h = history(facts, date, cik=cik)
    m = metrics(h, ticker)
    yrs = m["years"]
    last = yrs[-1] if yrs else int(date[:4]) - 1
    stale = stale_at = None   # the newest annual report filed by the judging date is newer than the newest year of figures
    try:
        newest = next(f for f in all_filings(cik, sub) if f["form"] in ANNUAL and f["filingDate"] <= date and f.get("reportDate"))
        if yrs and fiscal_label(newest["reportDate"]) > yrs[-1]:
            stale = (f"The newest annual report ({newest['form']} for the year ended {newest['reportDate']}, filed {newest['filingDate']}) "
                     f"could not be read for figures, so the figures run only to fiscal {yrs[-1]}: they are a year or more old. "
                     "Weigh the latest year's results with that in mind.")
            stale_at = dict(year=yrs[-1], form=newest["form"], report_date=newest["reportDate"], filed=newest["filingDate"])
    except StopIteration:
        pass
    rev = h["revenue"].get(last)
    members, level, peer_mets = peer_set(cik, sub.get("sic"), rev, last, date)
    try:
        share = market_share(cik, sub.get("sic"), last, rev)
    except Exception as e:
        share = dict(error=f"market share could not be worked out: {str(e)[:120]}")
        part_failed("market share", e, cik)
    ticker = ticker or (sub.get("tickers") or [None])[0]
    if price is None:
        price = close_price(ticker, date)

    def ps(key, x):
        return stats([pm[key] for _, pm in peer_mets.values()], x)

    # yearly peer medians for ROE and operating income (Tests 3 and 6)
    roe_med = {}
    for y in yrs:
        v = [pm["roe_by_year"].get(y) for _, pm in peer_mets.values() if pm["roe_by_year"].get(y) is not None]
        if len(v) >= 5:
            roe_med[y] = pct(v, .5)
    below = sum(1 for y, r in m["roe_by_year"].items() if y in roe_med and r < roe_med[y])

    def below_count(key):   # years the company's measure sat below the peers' median of the same measure that year
        med = {}
        for y in yrs:
            v = [pm[key].get(y) for _, pm in peer_mets.values() if pm.get(key, {}).get(y) is not None]
            if len(v) >= 5:
                med[y] = pct(v, .5)
        # only years where the company has a figure too: a year it has none is not a year compared
        both = [y for y, r in m[key].items() if y in med and r is not None]
        return sum(1 for y in both if m[key][y] < med[y]), len(both), sum(1 for y in both if m[key][y] >= med[y])
    opinc_med_negative = any(
        pct([pm["operating_income_by_year"].get(y) for _, pm in peer_mets.values() if pm["operating_income_by_year"].get(y) is not None], .5) < 0
        for y in yrs if len([1 for _, pm in peer_mets.values() if pm["operating_income_by_year"].get(y) is not None]) >= 5)
    t7 = test7(m, h, price, date, peer_mets, members, ticker, cik, kinds=sub.get("tickers"))

    def row(test, metric, value, rule, met, peer=None, basis="peer", calc=""):
        r = dict(test=test, metric=metric, value=(round(value, 4) if isinstance(value, float) and not math.isinf(value) else
                                                  ("no interest expense" if value == math.inf else value)),
                 rule=rule, met=met, basis=basis, calculation=calc)
        if peer:
            r.update(peer)
        return r

    def ge(x, p, k):
        return None if x is None or not p.get("enough_peers") else x >= p[k]

    def le(x, p, k):
        return None if x is None or not p.get("enough_peers") else x <= p[k]

    s_gm, s_gmf = ps("gross_margin_10y_avg", m["gross_margin_10y_avg"]), ps("gross_margin_fall", m["gross_margin_fall"])
    s_roe, s_oep = ps("roe_10y_avg", m["roe_10y_avg"]), ps("owner_earnings_positive_share", m["owner_earnings_positive_share"])
    # peers' return on tangible equity, using their ROE where they carry no goodwill or intangibles (the two are then the same)
    s_rote = stats([pm["rote_10y_avg"] if pm.get("rote_10y_avg") is not None else pm["roe_10y_avg"] for _, pm in peer_mets.values()],
                   m.get("rote_10y_avg"))
    s_roic, s_roa = ps("roic_10y_median", m["roic_10y_median"]), ps("roa_10y_avg", m["roa_10y_avg"])
    s_conv, s_trend = ps("cash_conversion_5y", m["cash_conversion_5y"]), ps("operating_income_trend", m["operating_income_trend"])
    s_rg = ps("revenue_growth_10y", m["revenue_growth_10y"])
    # Step 1 passes on ROE, return on tangible equity or return on invested capital; step 2 follows the measure that passed
    roe_ok = ge(m["roe_10y_avg"], s_roe, "peer_p75") if m["roe_meaningful"] else None
    step1 = [("roe_by_year", "return on equity", roe_ok), ("rote_by_year", "return on tangible equity", ge(m.get("rote_10y_avg"), s_rote, "peer_p75")),
             ("roic_by_year", "return on invested capital", ge(m["roic_10y_median"], s_roic, "peer_p75")),
             ("roa_by_year", "return on assets", ge(m["roa_10y_avg"], s_roa, "peer_p75"))]
    used = next((k for k, n, ok in step1 if ok), "roe_by_year" if m["roe_meaningful"] else "roa_by_year")
    below, n_cmp, _ = below_count(used)
    roe_med = {i: 0 for i in range(n_cmp)}
    used_name = dict((k, n) for k, n, _ in step1)[used]
    roic_above, roic_cmp = below_count("roic_by_year")[2], below_count("roic_by_year")[1]
    below_max = max(0, round(0.2 * len(roe_med))) if roe_med else 2   # 2 of 10, scaled to the years compared
    s_nd = ps("net_debt_in_years_of_owner_earnings", m["net_debt_in_years_of_owner_earnings"])
    s_ic = ps("interest_cover", m["interest_cover"])
    s_opy, s_wf = ps("operating_income_profitable_share", m["operating_income_profitable_share"]), ps("worst_revenue_fall", m["worst_revenue_fall"])
    s_om = ps("operating_margin_10y_avg", m["operating_margin_10y_avg"])
    if m["gross_margin_10y_avg"] is None and m["operating_margin_10y_avg"] is not None:
        # No cost of revenue reported (a payment network, a registry): section 1c, operating margin stands in,
        # compared with the peers' operating margin, and the row says so.
        s_omf = ps("operating_margin_fall", m["operating_margin_fall"])
        margin_rows = [
            row(2, "operating_margin_10y_avg (stands in for gross margin, which is not reported: section 1c)", m["operating_margin_10y_avg"],
                "value >= peer_median", ge(m["operating_margin_10y_avg"], s_om, "peer_median"), s_om,
                calc="operating income / revenue, average of up to 10 years", basis="peer (1c substitute)"),
            row(2, "operating_margin_fall_from_10y_avg (stands in for gross margin fall: section 1c)", m["operating_margin_fall"],
                "value <= peer_median (fell no more than peers)", le(m["operating_margin_fall"], s_omf, "peer_median"), s_omf,
                calc="10-year average operating margin minus latest year (positive = fallen)", basis="peer (1c substitute)")]
    else:
        margin_rows = [
            row(2, "gross_margin_10y_avg", m["gross_margin_10y_avg"], "value >= peer_median", ge(m["gross_margin_10y_avg"], s_gm, "peer_median"), s_gm,
                calc="gross profit / revenue, average of up to 10 years"),
            row(2, "gross_margin_fall_from_10y_avg", m["gross_margin_fall"], "value <= peer_median (fell no more than peers)",
                le(m["gross_margin_fall"], s_gmf, "peer_median"), s_gmf, calc="10-year average gross margin minus latest year (positive = fallen)")]
    filings = all_filings(cik, sub)
    pay = ceo_pay(facts, date)
    tot_pay = pay.get("PeoTotalCompAmt") or {}
    ret = m["roe_by_year"] if m["roe_meaningful"] else (m["roic_by_year"] if len(m["roic_by_year"]) >= 3 else m["roa_by_year"])
    ret_name = "return on equity" if m["roe_meaningful"] else ("return on invested capital" if len(m["roic_by_year"]) >= 3 else "return on assets")
    rises = []
    py = sorted(tot_pay)
    for a, b in zip(py, py[1:]):
        if tot_pay[b] > tot_pay[a] and ret.get(a) and ret.get(b) is not None and ret[a] > 0 and ret[b] < 0.75 * ret[a]:
            rises.append(b)
    pay_row = row(4, "ceo_pay_rose_while_returns_fell_by_a_quarter (step 5)", rises if len(py) >= 2 else None,
                  "value == [] (no such year)" if len(py) >= 2 else
                  "no pay-versus-performance figures filed by the judging date: read the proxy's summary compensation table",
                  (not rises) if len(py) >= 2 else None, dict(ceo_total_pay_by_year=tot_pay, compensation_actually_paid_by_year=pay.get("PeoActuallyPaidCompAmt")),
                  basis="fact", calc=f"CEO total pay (proxy pay-versus-performance table, XBRL) against {ret_name}; "
                                     "pay that fell or held is never a concern")
    try:
        ins = insiders(cik, filings, date)
    except Exception as e:
        ins = dict(error=f"Form 4 filings could not be read: {str(e)[:120]}")
        part_failed("insider trades (Form 4)", e, cik)
    shares_now = h["diluted_shares"].get(last)
    bb2 = sum(h["buybacks"].get(y) or 0 for y in yrs[-2:])
    sold_pct = (ins.get("open_market_sold_shares", 0) / shares_now) if shares_now and "error" not in ins else None
    conflict = None if sold_pct is None else bool(sold_pct > 0.01 and bb2 > 0)
    ins_row = row(4, "insider_selling_while_company_buys_back (Method C5)", conflict,
                  "value == false: heavy selling = officers and directors together sold over 1% of the shares on the open market in 24 months "
                  "while the company bought back stock", None if conflict is None else not conflict,
                  dict(insider_sold_share_of_diluted_shares=round(sold_pct, 5) if sold_pct is not None else None,
                       insider_bought_shares=ins.get("open_market_bought_shares"), buybacks_latest_2y=bb2), basis="fact",
                  calc="from the Form 4 filings in documents.insider_trades_24m")
    figures = margin_rows + [
        row(2, "operating_margin_10y_avg (context; use under section 1c if gross margin is not reported)", m["operating_margin_10y_avg"],
            "context only", None, s_om),
        row(3, "roe_10y_avg", m["roe_10y_avg"] if m["roe_meaningful"] else None,
            "value >= peer_p75 (step 1 passes on any one of the four return measures)" if m["roe_meaningful"] else
            "NOT MEANINGFUL: equity was zero or negative in most years, so return on equity says nothing; step 1 is judged on "
            "the other return measures (protocol 3.2), and the negative equity itself is no Fail", roe_ok, s_roe,
            calc=f"net income / year-end equity; years with negative equity excluded; equity negative in {m['equity_negative_years']} "
                 f"of {m['equity_years_known']} years"),
        row(3, "roic_10y_median (return on invested capital)", m["roic_10y_median"],
            "value >= peer_p75 (step 1 passes on any one of the four return measures)", ge(m["roic_10y_median"], s_roic, "peer_p75"), s_roic,
            calc="median year of operating income x (1 - tax rate) / (debt + equity - cash); effective tax rate when 0-50%, else the "
                 f"statutory rate (35% before 2018, 21% after); years with no invested capital excluded. In {m['customer_funded_years']} of "
                 f"{m['invested_capital_years_known']} years debt + equity - cash was below zero while operating income was positive: "
                 "customers' prepayments fund the business, so it earns its profit on no capital of its own (no ratio; a strength, not a gap)"),
        row(3, "roa_10y_avg (return on assets; never breaks, since assets are always positive; the measure for banks and insurers)", m["roa_10y_avg"],
            "value >= peer_p75 (step 1 passes on any one of the four return measures)", ge(m["roa_10y_avg"], s_roa, "peer_p75"), s_roa,
            calc="net income / year-end total assets, average of up to 10 years"),
        row(3, "rote_10y_median (return on tangible equity)", m.get("rote_10y_avg"), "value >= peer_p75 (step 1 passes on any one of the four return measures)",
            ge(m.get("rote_10y_avg"), s_rote, "peer_p75"), s_rote,
            calc="median year of net income / (year-end equity - goodwill - other intangibles); years with no tangible equity excluded; "
                 "shown only when the company carries goodwill or intangibles; peers without them are compared on ROE"),
        row(3, f"years_below_peer_median ({used_name}, the measure step 1 uses)", below,
            f"value <= {below_max} (2 in 10 of the {len(roe_med)} years compared, rounded)",
            below <= below_max if roe_med else None, dict(years_compared=len(roe_med), measure=used_name), basis="peer"),
        row(3, "cash_conversion_5y (owner earnings / net income, latest 5 years)", m["cash_conversion_5y"],
            "step 5: Fail only if value < 0.5 AND below peer_p25 (profits that do not turn into cash)",
            None if m["cash_conversion_5y"] is None else (m["cash_conversion_5y"] >= 0.5 or bool(ge(m["cash_conversion_5y"], s_conv, "peer_p25"))),
            s_conv),
        row(3, "stock_pay_share_of_owner_earnings_5y (stock-based pay, a real cost to owners)", m["stock_pay_share_of_owner_earnings_5y"],
            "context for steps 3 and 5 and the software lens", None, ps("stock_pay_share_of_owner_earnings_5y", m["stock_pay_share_of_owner_earnings_5y"])),
        row(3, "losses_in_latest_5_years", m["losses_last5"], "step 5: equity shrinking through losses (2 or more loss years) is a Fail",
            m["losses_last5"] < 2, basis="fact"),
        row(3, "payouts_share_funded_by_debt (buybacks + dividends, latest 5 years)", m["payouts_share_funded_by_debt"],
            "context for step 5: buybacks and dividends paid from owner earnings never fail; debt-funded payouts count only through Test 5 (step 4)",
            None, dict(payouts_5y=m["payouts_5y"], owner_earnings_5y=m["owner_earnings_5y_sum"], debt_rise_5y=m["debt_rise_5y"]), basis="fact",
            calc="share of the payouts not covered by owner earnings and matched by a rise in debt"),
        row(3, "owner_earnings_positive_share", m["owner_earnings_positive_share"], "value >= peer_median",
            ge(m["owner_earnings_positive_share"], s_oep, "peer_median"), s_oep,
            basis="data gap" if m["owner_earnings_gap"] else "peer",
            calc=h["owner_earnings_note"] + f"; positive in {m['owner_earnings_positive_years']} of {m['owner_earnings_years_known']} years with a figure"
                 + ("" if not m["owner_earnings_gap"] else
                 f". DATA GAP, not losses: only {m['owner_earnings_years_known']} of {len(yrs)} years have both net income and capital "
                 "expenditure, so this step cannot be judged; missing evidence counts as a Fail (P6)")),
        row(4, "acquisition_over_10pct_assets_written_down_25pct", m["acquisition_written_down"], "value == false",
            not m["acquisition_written_down"], basis="fact",
            calc="acquisitions paid in the 5 prior years > 10% of assets and largest goodwill impairment in 5 years > 25% of that spend"),
        pay_row,
        row(4, "bad_result_years (step 9 and Method C2)", m["bad_result_years"],
            "if empty, there was no bad result to explain and step 9 and C2 pass; otherwise management must name the cause of the worst one",
            None, basis="fact", calc="revenue down more than 5%, operating income down more than 10%, a net loss, or a goodwill write-down over 2% of assets"),
        ins_row,
        row(5, "net_debt_in_years_of_owner_earnings", m["net_debt_in_years_of_owner_earnings"],
            "net cash, or value <= peer_median, or survives_severe_recession == true",
            True if m["net_cash"] or m["survives_severe_recession"] else le(m["net_debt_in_years_of_owner_earnings"], s_nd, "peer_median"), s_nd,
            calc="(total debt - cash and short-term investments) / 5-year average owner earnings; 0 = net cash"),
        row(5, "survives_severe_recession", m["survives_severe_recession"],
            "true if net debt <= 3 years of owner earnings AND interest is covered 3 times with operating income halved AND cash plus 2 years "
            "of stressed owner earnings repays all debt due within 2 years", m["survives_severe_recession"],
            dict(stressed_owner_earnings=m["stressed_owner_earnings"], stressed_interest_cover=m["stressed_interest_cover"],
                 stressed_cash_covers_2y_debt=m["stressed_cash_covers_2y_debt"]), basis="fact",
            calc="stressed owner earnings = the worst year of the window or half the 5-year average, whichever is lower"),
        row(5, "interest_cover", m["interest_cover"], "value >= peer_median, or net cash (TRI working rule)",
            True if m["interest_cover"] == math.inf or m["net_cash"] else ge(m["interest_cover"], s_ic, "peer_median"),
            s_ic, calc="operating income / interest expense, latest year; met when cash exceeds debt, since the interest can be paid from cash (as step 2 passes net cash)"),
        row(5, "cash_plus_1y_owner_earnings_covers_debt_due_2y", m["cash_plus_1y_oe_covers_2y_debt"], "value == true",
            m["cash_plus_1y_oe_covers_2y_debt"], dict(debt_due_2y=m["debt_due_2y"]), basis="fact", calc=m.get("debt_due_2y_note") or ""),
        row(5, "diluted_shares_change_3y", m["diluted_share_change_3y"], "value <= 0.10 unless an acquisition explains it",
            None if m["diluted_share_change_3y"] is None else m["diluted_share_change_3y"] <= 0.10, basis="fact",
            calc=m.get("diluted_share_change_note") or ""),
        row(6, "operating_income_profitable_share", m["operating_income_profitable_share"],
            f"value >= peer_p75; needs an operating income figure for at least {MIN_KNOWN} years (owner's rule)",
            ge(m["operating_income_profitable_share"], s_opy, "peer_p75"), s_opy,
            basis="peer" if m["operating_income_profitable_share"] is not None else "data gap",
            calc=(f"years with positive operating income / years with a figure, in the 10-year window; {m['operating_income_positive_years']} of "
                  f"{m['operating_income_years_known']} known years were profitable"
                  + ("" if m["operating_income_profitable_share"] is not None else
                     f". DATA GAP, not losses: only {m['operating_income_years_known']} of {len(yrs)} years have a figure, so this step cannot be "
                     "judged; missing evidence counts as a Fail (P6)"))),
        row(6, "worst_revenue_fall_from_peak", m["worst_revenue_fall"], "value <= peer_median", le(m["worst_revenue_fall"], s_wf, "peer_median"), s_wf),
        row(6, "turnaround", m["turnaround"], "value == false (losses in 2 of the 3 years before the latest profitable year)", not m["turnaround"], basis="fact"),
        row(6, "peer_median_operating_income_negative_in_any_year", opinc_med_negative, "context for step 4 rubric", None, basis="peer"),
        row(6, "operating_income_trend (latest 3 years' average against the first 3 years' average)", m["operating_income_trend"],
            "step 5: value >= 0, or value >= peer_median", None if m["operating_income_trend"] is None else
            (m["operating_income_trend"] >= 0 or bool(ge(m["operating_income_trend"], s_trend, "peer_median"))), s_trend),
        row(6, "revenue_growth_10y (yearly rate over the window)", m["revenue_growth_10y"], "context", None, s_rg),
        row(2, "roic_years_at_or_above_peer_median (returns held above competitors: measurable moat evidence for step 2)",
            roic_above if roic_cmp else None,
            "context; above the peer median in at least 8 of every 10 years compared counts as measurable evidence", None,
            dict(years_compared=roic_cmp), basis="peer" if roic_cmp else "data gap",
            calc="" if roic_cmp else "can't be worked out: no year has both the company's return on invested capital and enough "
                                     "competitors' figures (it is undefined when invested capital is zero or negative)"),
    ]
    before = [f for f in filings if f["filingDate"] <= date]
    tenks = [f for f in before if f["form"] in ANNUAL]
    tenk = tenks[0] if tenks else None
    proxy = next((f for f in before if f["form"] == "DEF 14A"), None)
    ten_years = (dt.date.fromisoformat(date) - dt.timedelta(days=3653)).isoformat()
    eightks = [dict(date=f["filingDate"], items=f.get("items", "")) for f in before if f["form"] == "8-K" and f["filingDate"] >= ten_years]
    tenqs = [dict(date=f["filingDate"], period=f.get("reportDate")) for f in before if f["form"] == "10-Q" and tenk and f["filingDate"] > tenk["filingDate"]]
    spin_off = next((f["filingDate"] for f in reversed(filings) if f["form"] in ("10-12B", "10-12G")), None)
    docs = dict(
        annual_report=ten_k_sections(cik, tenk) if tenk else None,
        proxy=proxy_sections(cik, proxy) if proxy else None,
        eight_k_items_10y=eightks[:400],
        item_4_02_restatements_10y=[e for e in eightks if "4.02" in (e["items"] or "")],
        # Test 4 step 1 counts only these (TRI working rule); the 10-year list stays as context
        item_4_02_restatements_5y=[e for e in eightks if "4.02" in (e["items"] or "") and e["date"] >= (dt.date.fromisoformat(date) - dt.timedelta(days=1826)).isoformat()],
        ten_qs_since_annual=tenqs,
        form_10_registration=spin_off, spin_off_within_5y=bool(spin_off and spin_off >= (dt.date.fromisoformat(date) - dt.timedelta(days=1826)).isoformat()),
        insider_trades_24m=ins,
        not_collected=["SEC litigation releases (read Item 3 Legal Proceedings; an action disclosed there counts)"],
    )
    docs["company_website"] = website(cik, sub, date, tenk, docs)
    sic = str(sub.get("sic") or "")
    bank = sic[:2] in ("60", "61", "62", "63") or sic == "6411"
    return clean(dict(
        pack_version="2.0", protocol_version=PROTOCOL_VERSION, as_of=date,
        company=dict(cik=cik, name=sub.get("name"), former_names=[x.get("name") for x in sub.get("formerNames", [])], ticker=ticker,
                     tickers=sub.get("tickers"), sic=sic, sic_description=sub.get("sicDescription"), bank_or_insurer=bank),
        price=price, years_of_history=m["years_of_history"],
        reporting_currency=h["currency"],
        **({"figures_out_of_date": stale, "figures_run_to": stale_at} if stale else {}),
        **({"reports_read_from_their_own_xbrl": added_reports} if added_reports else {}),
        **({"currency_note": f"The company reports in {h['currency']}. Every amount here is in U.S. dollars: amounts over a year at that "
                             "year's average daily exchange rate, amounts on a date at that date's rate (Yahoo Finance daily rates). "
                             "Share counts are the company's own shares; Test 7 turns them into listed shares."} if h["currency"] != "USD" else {}),
        history={k: h[k] for k in ("revenue", "gross_profit_calc", "operating_income", "net_income", "da", "capex", "owner_earnings", "op_cash",
                                   "equity", "assets", "cash_total", "debt", "interest", "income_tax", "pretax", "sbc", "diluted_shares", "buybacks", "dividends", "acquisitions",
                                   "goodwill_impairment", "goodwill", "intangibles")},
        history_notes=dict(owner_earnings=h["owner_earnings_note"], debt_basis=h["debt_basis"], backfill=h.get("backfill_notes"),
                           sources_other_than_xbrl=h.get("_source", {}),
                           restated="each figure is the latest value (restated where restated) in an annual report filed on or before as_of; nothing filed later is used"),
        # For people only: SimFin's restated data, compared with the filings. Never a figure, never shown to the model
        # (it is today's data, so it could carry hindsight); blind() removes it.
        audit=dict(simfin=__import__("simfin").cross_check(ticker, {k: {y: v for y, v in h[k].items() if str(y) <= date[:4]} for k in ("revenue", "net_income")})),
        metrics={k: v for k, v in m.items() if not k.endswith("_by_year") and k != "years"},
        peer_set=dict(rule="1b", sic_level=level, sic_code=sic, revenue_band=[0.25 * (rev or 0), 4 * (rev or 0)], members=members,
                      enough_peers=len(members) >= 5, sic_note="SIC codes as EDGAR shows them today (EDGAR keeps no history of SIC changes)"),
        figures=figures, test7=t7, documents=docs, market_share=share,
        note="All figures computed by the script from SEC filings filed on or before as_of. The model judges; it does not recalculate.",
    ))


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("cik"); ap.add_argument("date"); ap.add_argument("--price", type=float); ap.add_argument("--out")
    a = ap.parse_args()
    t0 = time.time()
    p = build(a.cik, a.date, a.price)
    js = json.dumps(p, indent=1, default=str)
    if a.out:
        open(a.out, "w").write(js)
    t = p["test7"]
    print(f"{p['company']['name']}: {p['years_of_history']} years, {len(p['peer_set']['members'])} peers (SIC level {p['peer_set']['sic_level']}), "
          f"Test 7 {t['result']} (value/share {t.get('conservative_value_per_share')}, price {t.get('price')}, multiple {t.get('price_multiple')}, "
          f"peer p25 {t.get('peer_multiple_p25')}, missing {t.get('missing')}); {len(js):,} chars; {time.time() - t0:.0f}s")
