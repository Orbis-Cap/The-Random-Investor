"""Faults found by the third review: two kinds of share, a split between research and purchase, foreign filers' 6-Ks."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "jobs"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import evidence, edgar


def test_each_kind_of_share_is_counted_from_the_filing(monkeypatch):
    monkeypatch.setattr(evidence, "listed_name", lambda t: "listed")
    brk = dict(cover="2026-01-31", report="10-K filed 2026-03-02", kinds={
        "us-gaap:CommonClassAMember": dict(ticker="BRK.A", shares=511820.0, eps=46563.0),
        "us-gaap:CommonClassBMember": dict(ticker="BRK.B", shares=1389605139.0, eps=31.04)})
    hei = dict(cover="2026-12-14", report="10-K filed 2026-12-17", eps=6.52, weighted=141166000.0, kinds={
        "hei:HeicoCommonStockMember": dict(ticker="HEI", shares=55309782.0), "us-gaap:CommonClassAMember": dict(ticker="HEI.A", shares=84548178.0)})
    tap = dict(cover="2026-02-01", report="10-K filed 2026-02-18", kinds={
        "us-gaap:CommonClassAMember": dict(ticker="TAP.A", shares=2.5e6), "us-gaap:CommonClassBMember": dict(ticker="TAP", shares=1.75e8)})
    andina = dict(cover=None, report="20-F filed 2026-04-01", kinds={})
    files = {"B": brk, "H": hei, "T": tap, "A": andina}
    monkeypatch.setattr(evidence, "share_classes", lambda cik, asof: files[cik])
    a = evidence.class_shares("B", "BRK.A", ["BRK-A", "BRK-B"], "2026-12-18")[0]
    b = evidence.class_shares("B", "BRK.B", ["BRK-A", "BRK-B"], "2026-12-18")[0]
    assert abs(a - (511820 + 1389605139 * 31.04 / 46563)) < 1 and abs(b / a - 46563 / 31.04) < 1e-6
    assert evidence.class_shares("H", "HEI", ["HEI", "HEI-A"], "2026-12-18")[0] is True      # one figure for both: equal claims
    n, why, _ = evidence.class_shares("T", "TAP", ["TAP", "TAP-A"], "2026-12-18")               # nothing in the filing settles it
    assert n is None and "does not say" in why
    assert evidence.class_shares("A", "AKO.B", ["AKO-A", "AKO-B"], "2026-12-18")[0] is None
    assert evidence.class_shares("B", "AAPL", ["AAPL"], "2026-12-18") is None                   # one kind: nothing to do
    monkeypatch.setattr(evidence, "listed_name", lambda t: None if t == "DDT" else "listed")
    assert evidence.class_shares("B", "BRK.B", ["BRK.B", "DDT"], "2026-12-18") is None         # the other line is not a share


def test_a_split_after_the_research_never_makes_a_bargain():
    stored = dict(conservative_value_per_share=50.0, base_owner_earnings=500.0, diluted_shares=100.0, peer_multiple_p25=20.0)
    assert evidence.retest7(stored, 80.0)["result"] == "fail"
    assert evidence.retest7(stored, 40.0, split=2.0)["result"] == "fail"                    # $80 before a 2-for-1 split
    t = evidence.retest7(stored, 24.0, split=2.0)
    assert t["conservative_value_per_share"] == 25.0 and t["result"] == "pass"


def test_foreign_filings_are_sorted_by_what_they_say():
    assert edgar.sixk("Notice of annual general meeting of shareholders") == (None, [])
    assert edgar.sixk("Report on the repurchase of own shares under the buyback programme") == (None, [])
    assert edgar.sixk("FY2026 Second Quarter Financial Results for the six months ended September 30")[0] == "quarterly"
    assert edgar.sixk("Interim Report January-June 2026")[0] == "quarterly"
    assert edgar.sixk("The company has entered into a merger agreement with Acme") == ("event", ["takeover or merger"])
    assert edgar.sixk("announced the resignation of its Chief Executive Officer") == ("event", ["CEO/CFO change"])
    # risks a results report lists are not news; a sentence saying it happened is
    assert edgar.sixk("Third Quarter 2026 Results. Risk factors include the insolvency of customers or bankruptcy of suppliers, "
                      "which could hurt results.") == ("quarterly", [])
    assert edgar.sixk("Second Quarter Financial Results. We may face delisting if the price stays low.") == ("quarterly", [])
    assert edgar.sixk("The Company has filed a voluntary petition under Chapter 11.") == ("event", ["bankruptcy or insolvency"])
    assert edgar.sixk("On 3 May 2026 the company entered into a merger agreement with Acme.") == ("event", ["takeover or merger"])
    # a cautious word after the news leaves it news; words that only look like it are not
    assert edgar.sixk("The Company has signed a definitive merger agreement with Acme under which, subject to approval, holders "
                      "would receive $40 per share.") == ("event", ["takeover or merger"])
    assert edgar.sixk("In the quarter we recorded a non-cash impairment of $900 million, which would otherwise have been "
                      "amortised.") == ("event", ["impairment"])
    assert edgar.sixk("Half-year results. Administration costs rose 4% and administrative expenses fell.") == ("quarterly", [])
    assert edgar.sixk("Interim report. We could record impairment charges if prices fall.") == ("quarterly", [])
    assert edgar.sixk("Forward-looking statements: a merger agreement signed and a tender offer are mentioned.") == (None, [])


def test_a_competitor_with_kinds_of_share_is_counted_the_same_way(monkeypatch):
    monkeypatch.setattr(evidence, "class_shares", lambda cik, t, kinds, d: {"BH": (3139093.0, "filing", None), "BH.A": (627775.0, "filing", None),
                                                                          "HEI": (True, "equal", None), "UHAL": (None, "not settled", None)}.get(t))
    monkeypatch.setattr(evidence, "split_multiplier", lambda t, a, b: 1.0)
    assert evidence.kind_shares("X", "BH", ["BH", "BH.A"], "2026-12-18", 620592.0, 1.0) == (3139093.0, "filing")
    assert evidence.kind_shares("X", "BH.A", ["BH", "BH.A"], "2026-12-18", 620592.0, 1.0) == (627775.0, "filing")
    assert evidence.kind_shares("X", "HEI", ["HEI", "HEI.A"], "2026-12-18", 141e6, 1.0) == (141e6, "equal")
    assert evidence.kind_shares("X", "UHAL", ["UHAL", "UHAL.B"], "2026-12-18", 196e6, 1.0) == (None, "not settled")
    assert evidence.kind_shares("X", "AAPL", ["AAPL"], "2026-12-18", 15e9, 1.0) == (15e9, None)


def test_an_ai_reads_foreign_filings_first_and_the_word_list_stands_in(monkeypatch):
    import json as _j, models, prompts
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    monkeypatch.setattr(prompts, "render", lambda name, **v: "PROMPT " + v["FILING"])
    monkeypatch.setattr(models, "choose", lambda: {"chain": ["gemini:a", "gemini:b"]})
    said = []
    def ask(prov, model, prompt):
        said.append(model)
        if model == "a":
            raise RuntimeError("429 Too Many Requests")
        return _j.dumps({"kind": "event", "news": ["CEO/CFO change", "made up"], "why": "the CEO will step down"})
    text = "Acme said its long-serving leader plans to hand over the top job next spring."    # no word on the list
    assert edgar.sixk(text) == (None, [])
    assert edgar.read_sixk(text, "Acme", ask) == ("event", ["CEO/CFO change"], "gemini:b") and said == ["a", "b"]
    dead = lambda *a: (_ for _ in ()).throw(RuntimeError("503"))
    assert edgar.read_sixk("Interim Report January-June 2026", "Acme", dead) == ("quarterly", [], "the word list")
    monkeypatch.delenv("GEMINI_API_KEY")
    assert edgar.read_sixk("John Doe, Chief Executive Officer, will step down in March.", "Acme")[:2] == ("event", ["CEO/CFO change"])
    assert edgar.sixk("Half-year results. We recorded no impairment of goodwill.") == ("quarterly", [])
    assert edgar.sixk("Beta to acquire Acme for $40 per share in cash.") == ("event", ["takeover or merger"])


def test_heavy_share_issuing_is_never_taken_for_a_split(monkeypatch):
    h = evidence.history({}, "2026-12-18")
    h["diluted_shares"] = {2022: 100.0, 2023: 120.0, 2024: 160.0, 2025: 200.0}
    h["diluted_shares_filed"] = {2022: "2023-02-01", 2023: "2024-02-01", 2024: "2025-02-01", 2025: "2026-02-01"}
    seen = []
    monkeypatch.setattr(evidence, "tiingo_rows", lambda t, a, b: [{"date": "2026-01-01"}])
    monkeypatch.setattr(evidence, "split_multiplier", lambda t, a, b: seen.append((a, b)) or 1.0)
    assert evidence.metrics(h, "ACME")["diluted_share_change_3y"] == 1.0          # doubled by issuing: shown
    assert seen == [("2023-02-01", "2026-02-01")]
    monkeypatch.setattr(evidence, "split_multiplier", lambda t, a, b: 2.0)       # a real 2-for-1 split between the filings
    m = evidence.metrics(h, "ACME")
    assert m["diluted_share_change_3y"] == 0.0 and "split records" in m["diluted_share_change_note"]
    monkeypatch.setattr(evidence, "tiingo_rows", lambda t, a, b: [])             # no price history: can't tell, so said
    m = evidence.metrics(h)
    assert m["diluted_share_change_3y"] is None and "not shown" in m["diluted_share_change_note"]
    h["diluted_shares"][2025] = 145.0                                             # 45% issued, with split records: shown
    monkeypatch.setattr(evidence, "tiingo_rows", lambda t, a, b: [{"date": "2026-01-01"}])
    monkeypatch.setattr(evidence, "split_multiplier", lambda t, a, b: 1.0)
    assert abs(evidence.metrics(h, "ACME")["diluted_share_change_3y"] - 0.45) < 1e-9


def test_a_spin_off_is_noticed_in_the_filings(monkeypatch):
    assert edgar.sixk("The Board approved the spin-off of Beta; the record date for the distribution is 1 May 2026.")[1] == ["spin-off or demerger"]
    assert edgar.sixk("The demerger was completed on 3 March 2026 and holders received one Beta share for each share.")[1] == ["spin-off or demerger"]
    assert edgar.sixk("We could consider a spin-off of our chemicals arm in the future.") == (None, [])
    issues = []
    monkeypatch.setattr(edgar, "issue_once", lambda title, body: issues.append(title) or True)
    monkeypatch.setattr(edgar, "review_due", lambda *a, **k: None)
    monkeypatch.setattr(edgar, "sixk_text", lambda c, acc, doc, fetch=None: "Acme Corp completed the spin-off of Beta Inc. on 2 March 2026.")
    c = dict(cik="1", ticker="ACME", name="Acme Corp")
    assert edgar.report(c, "CIK1", ("8-K", "0001-26-000001", "2026-03-03", "2.01,9.01", "a.htm"), set(), {"CIK1"})
    assert issues == ["Corporate event check: ACME (2026-03-03)"]


def test_cash_earns_the_bills_true_yield():
    import engine
    assert abs(engine.bill_yield(4.0) - 4.097) < 0.001 and engine.bill_yield(0) == 0.0


def test_word_list_keeps_what_it_caught_and_drops_false_alarms():
    import edgar
    R, S = "restatement", "spin-off or demerger"
    hit = [(R, "The Audit Committee concluded that the previously issued financial statements should not be relied upon."),
           (R, "The financial statements for 2024 should no longer be relied on."), (R, "Those reports can no longer be relied upon."),
           (R, "Item 4.02 Non-Reliance on Previously Issued Financial Statements."), (R, "The Company restated its financial statements for 2024."),
           (S, "On 2 April the company completed its separation from GE."),
           (S, "We completed the separation of our Healthcare business into an independent public company."),
           (S, "The Board approved the separation of the Industrial business, with a record date of 1 June."),
           (S, "The company announced the planned separation into two independent publicly traded companies."),
           (S, "The company completed the spin-off of its chemicals unit."), (S, "The demerger became effective on 1 May."),
           ("CEO/CFO change", "Our CEO will step down at the end of the year."),
           ("takeover or merger", "The company agreed to acquire Target for $40 per share."),
           ("bankruptcy or insolvency", "The company filed for Chapter 11 protection on Monday.")]
    for kind, text in hit:
        assert kind in edgar.sixk(text)[1], text
    for text in ("The Board approved the separation of Mr. Smith, effective 31 March.",
                 "The company announced the separation of Ms. Jones from the Company.",
                 "Mr. Smith and the company entered into a separation and transition agreement.",
                 "On 3 March the company entered into a separation agreement with its former Chief Financial Officer.",
                 "The Board approved separation pay for the departing executive.",
                 "The company announced the separation of its Chief Operating Officer.",
                 "Dr. Lee completed his separation from the Company on 1 May.",
                 "There is no longer any substantial doubt about the going concern.", "The company has not filed for bankruptcy.",
                 "The company recorded no impairment charge in the quarter.", "The company has not restated its financial statements."):
        assert edgar.sixk(text)[1] == [], text


def test_heavy_share_issuing_is_never_taken_for_a_split(monkeypatch):
    h = evidence.history({}, "2026-12-18")
    h["diluted_shares"] = {2022: 100.0, 2023: 120.0, 2024: 160.0, 2025: 200.0}
    h["diluted_shares_filed"] = {2022: "2023-02-01", 2023: "2024-02-01", 2024: "2025-02-01", 2025: "2026-02-01"}
    seen = []
    monkeypatch.setattr(evidence, "tiingo_rows", lambda t, a, b: [{"date": "2026-01-01"}])
    monkeypatch.setattr(evidence, "split_multiplier", lambda t, a, b: seen.append((a, b)) or 1.0)
    assert evidence.metrics(h, "ACME")["diluted_share_change_3y"] == 1.0          # doubled by issuing: shown
    assert seen == [("2023-02-01", "2026-02-01")]
    monkeypatch.setattr(evidence, "split_multiplier", lambda t, a, b: 2.0)       # a real 2-for-1 split between the filings
    m = evidence.metrics(h, "ACME")
    assert m["diluted_share_change_3y"] == 0.0 and "split records" in m["diluted_share_change_note"]
    monkeypatch.setattr(evidence, "tiingo_rows", lambda t, a, b: [])             # no price history: can't tell, so said
    m = evidence.metrics(h)
    assert m["diluted_share_change_3y"] is None and "not shown" in m["diluted_share_change_note"]
    h["diluted_shares"][2025] = 145.0                                             # 45% issued, with split records: shown
    monkeypatch.setattr(evidence, "tiingo_rows", lambda t, a, b: [{"date": "2026-01-01"}])
    monkeypatch.setattr(evidence, "split_multiplier", lambda t, a, b: 1.0)
    assert abs(evidence.metrics(h, "ACME")["diluted_share_change_3y"] - 0.45) < 1e-9


def test_a_spin_off_is_noticed_in_the_filings(monkeypatch):
    assert edgar.sixk("The Board approved the spin-off of Beta; the record date for the distribution is 1 May 2026.")[1] == ["spin-off or demerger"]
    assert edgar.sixk("The demerger was completed on 3 March 2026 and holders received one Beta share for each share.")[1] == ["spin-off or demerger"]
    assert edgar.sixk("We could consider a spin-off of our chemicals arm in the future.") == (None, [])
    issues = []
    monkeypatch.setattr(edgar, "issue_once", lambda title, body: issues.append(title) or True)
    monkeypatch.setattr(edgar, "review_due", lambda *a, **k: None)
    monkeypatch.setattr(edgar, "sixk_text", lambda c, acc, doc, fetch=None: "Acme Corp completed the spin-off of Beta Inc. on 2 March 2026.")
    c = dict(cik="1", ticker="ACME", name="Acme Corp")
    assert edgar.report(c, "CIK1", ("8-K", "0001-26-000001", "2026-03-03", "2.01,9.01", "a.htm"), set(), {"CIK1"})
    assert issues == ["Corporate event check: ACME (2026-03-03)"]


def test_cash_earns_the_bills_true_yield():
    import engine
    assert abs(engine.bill_yield(4.0) - 4.097) < 0.001 and engine.bill_yield(0) == 0.0


def test_word_list_keeps_what_it_caught_and_drops_false_alarms():
    import edgar
    hit = {"The Board concluded the previously issued financial statements should no longer be relied upon.": "restatement",
           "The Board approved the separation of the Industrial business, with a record date of 1 June.": "spin-off or demerger",
           "Our CEO will step down at the end of the year.": "CEO/CFO change",
           "The company agreed to acquire Target for $40 per share.": "takeover or merger",
           "The company filed for Chapter 11 protection on Monday.": "bankruptcy or insolvency"}
    for text, kind in hit.items():
        assert kind in edgar.sixk(text)[1], text
    for text in ("On 3 March the company entered into a separation agreement with its former Chief Financial Officer.",
                 "The Board approved a separation agreement and release with Mr. Smith.",
                 "There is no longer any substantial doubt about the going concern.",
                 "The company has not filed for bankruptcy.", "The company recorded no impairment charge in the quarter."):
        assert edgar.sixk(text)[1] == [], text


def test_heavy_share_issuing_is_kept_and_a_tagging_error_dropped():
    import evidence
    assert evidence.odd_share_counts({2020: 130e6, 2021: 1980, 2022: 131e6}, {2021: 5e6}, {2021: 0.04}) == [2021]
    assert evidence.odd_share_counts({2020: 10e6, 2021: 10e6, 2022: 11e6, 2023: 60e6, 2024: 200e6}, {}, {}) == []
    assert evidence.odd_share_counts({2020: 10e6, 2021: 10e6, 2022: 12e6, 2023: 80e6}, {2023: 8e6}, {2023: 0.1}) == []
    assert evidence.odd_share_counts({2020: 10e6, 2021: 900e6, 2022: 10e6}, {}, {}) == [2021]


def test_debt_due_within_two_years_from_the_annual_report():
    import evidence
    due = evidence.debt_due_within_2y
    cases = [
        ("As of December 31, 2025, we also had $750.0 million principal amount outstanding of 2.70% senior unsecured notes due 2031 and "
         "$550.0 million principal amount outstanding of 4.75% senior unsecured notes due 2027.", 1300e6, 550e6),
        ("We have $500 million of 3.5% notes due 2031. We also have a $1.2 billion term loan that matures in June 2027.", 1700e6, 1200e6),
        ("We have $300 million of 3.0% notes due 2027 and $200 million of 5.0% notes due 2027, and $1.0 billion of notes due 2035.", 1500e6, 500e6),
        ("Our notes due 2027 of $550 million and notes due 2031 of $750 million are unsecured.", 1300e6, 550e6),
        ("We have a $2.0 billion revolving credit facility that expires in 2027, with no borrowings outstanding. We have $800 million of notes due 2030.", 800e6, 0),
        ("Borrowings of $400 million under the revolving credit facility, which expires in 2027, were outstanding. We have $800 million of notes due 2030.", 1200e6, 400e6),
        ("We have $550.0 million of 4.75% notes due 2027. The $550.0 million 4.75% notes due 2027 pay interest semi-annually. "
         "We have $750 million of notes due 2031.", 1300e6, 550e6),
        ("Aggregate maturities of long-term debt are as follows (in millions):\n2026 | $ | 100 |\n2027 | 250 |\n2028 | 300 |\n2029 | — |\n2030 | 400 |\n"
         "Thereafter | 950 |\nTotal | $ | 2,000 |", 2000e6, 350e6),
        ("Our notes had scheduled principal payments of $49.3 million in 2026, $1.34 billion in 2027, $836.4 million in 2028 and $2.5 billion in 2029.", 4700e6, 1389.3e6),
        ("(in millions)\n | Issuance Date | Maturity | 2025 | 2024 |\n4.375 % Senior Notes | 1,000 | 1,000 | October 2016 | November 2026 | 1,006 |\n"
         "5.875 % Senior Notes | 1,600 | 1,600 | April 2018 | November 2028 | 1,600 |\n", 2600e6, 1000e6),
        ("(in millions except interest rates)\nSenior notes due 2025 | March 27, 2015 | April 1, 2025 | 5.25 | % | $ | — | $ | 500.0 |\n"
         "Senior notes due 2027 | July 5, 2017 | July 15, 2027 | 4.75 | % | 550.0 | 550.0 |\nSenior notes due 2031 | June 8, 2021 | June 15, 2031 | 2.70 | % | 750.0 | 750.0 |\n", 1300e6, 550e6),
    ]
    for text, debt, want in cases:
        got, why = due(text, 2025, debt)
        assert got is not None and abs(got - want) < 1, (text, got, why)
    got, why = due("We have $880 million of notes due 2031 and a $120 million term loan.", 2025, 1000e6)
    assert got == 120e6 and "due soon" in why       # a little debt with no readable date counts as due soon, never as nothing
    got, why = due("Issued $600.0 million of 4.75% notes due 2027. $550.0 million of 4.75% notes due 2027 were outstanding. "
                   "We have $750.0 million of 2.70% notes due 2031.", 2025, 1300e6)
    assert got == 550e6                             # the same notes named twice count once, at the amount still owed
    assert due("We have $600 million of 4% notes due 2027 and $900 million of 5% notes due 2029.", 2025, 1000e6)[0] is None   # well over the debt
    assert due("$1.5 billion in aggregate principal amount of 4.2% Notes and 4.3% Notes due 2028.", 2025, 1500e6)[0] is None   # one amount for two issues
    lease = "We have $1,000.0 million of 4% senior notes due 2027.\n"
    for table in ("Maturities of lease liabilities (in millions):\n2026 | $ | 150 |\n2027 | 140 |\n2028 | 130 |\n2029 | 120 |\nThereafter | 460 |",
                  "Future minimum payments, maturities | Operating leases | Finance leases |\n(in millions)\n2026 | $ | 100 | $ | 50 |\n"
                  "2027 | 90 | 50 |\n2028 | 80 | 40 |\n2029 | 70 | 30 |\nThereafter | 300 | 190 |",
                  "Purchase commitments are as follows (in millions):\n2026 | $ | 150 |\n2027 | 140 |\n2028 | 130 |\n2029 | 120 |\nThereafter | 460 |"):
        assert due(lease + table, 2025, 1000e6)[0] == 1000e6      # only a debt table is a debt table
    got, why = due("Scheduled maturities of long-term debt (excluding finance lease obligations) are (in millions):\n2026 | $ | 100 |\n"
                   "2027 | 200 |\n2028 | 300 |\n2029 | 400 |", 2025, 1000e6)
    assert got == 300e6
    got, why = due("We have $800 million of notes due 2030 and a $700 million term loan.", 2025, 1500e6)
    assert got is None and "only" in why            # debt with no readable date: missing, never nil
    assert due("Nothing about debt here.", 2025, 900e6)[0] is None


def test_a_company_without_an_sec_number_gets_an_empty_pack_not_a_crash(monkeypatch):
    import evidence, common, urllib.request

    def offline(*a, **k):
        raise OSError("404 offline")
    monkeypatch.setattr(evidence, "sec", lambda url, raw=False: evidence._cache[url] if url in evidence._cache else offline())
    monkeypatch.setattr(evidence, "get", offline, raising=False)
    monkeypatch.setattr(common, "get", offline)
    monkeypatch.setattr(urllib.request, "urlopen", offline)
    p = evidence.build(None, "2026-12-30", 10.0, ticker="ZZZQX")
    assert p["years_of_history"] == 0 and p["company"]["ticker"] == "ZZZQX"   # every figure missing: a Fail, said so
