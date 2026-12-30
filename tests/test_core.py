import os
import datetime as dt, json, sys, tempfile, unittest
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "tools"), os.path.join(ROOT, "jobs")]
import ledger, engine
from engine import Series

PARAMS = json.load(open(os.path.join(ROOT, "config", "params.json")))


def chain(evs):
    out = []
    for e in evs:
        out.append(ledger.make_event(out, e))
    return out


def data(prices, spy=None, rate=0.0):
    flat = spy or {"2026-01-01": 100, "2027-12-31": 100}
    return dict(prices={k: Series(v.items()) for k, v in prices.items()}, SPY=Series(flat.items()), RSP=Series(flat.items()),
                TBILL=Series([("2026-01-01", rate)]))


class Chain(unittest.TestCase):
    def test_sample_verifies(self):
        ok, probs, _ = ledger.verify(ledger.load(ROOT, sample=True))
        self.assertTrue(ok, probs[:3])

    def test_tamper_detected(self):
        evs = chain([dict(type="note", date="2026-01-02", text="a"), dict(type="note", date="2026-01-03", text="b")])
        evs[0]["text"] = "edited"
        ok, probs, _ = ledger.verify(evs)
        self.assertFalse(ok)
        self.assertIn("hash mismatch", " ".join(probs))

    def test_append_only(self):
        self.assertTrue(ledger.append_only("a\n", "a\nb\n"))
        self.assertFalse(ledger.append_only("a\nb\n", "a\nc\n"))

    def test_rules_enforced(self):
        with self.assertRaises(ValueError):  # price is never an exit reason: only X1-X4
            chain([dict(type="review", date="2026-01-02", portfolio="wc", id="A", kind="annual", result="exit", rule="RW1")])
        with self.assertRaises(ValueError):  # override needs a reason
            chain([dict(type="owner_decision", date="2026-01-02", id="A", decision="pass", accepts_ai=False, reason="no")])


class Context(unittest.TestCase):
    def test_wc_buy_needs_owner_pass_once(self):
        d = [dict(type="draw", date="2026-01-05", id="A", ticker="A", name="A", seed={})]
        buy = dict(type="buy", date="2026-01-07", portfolio="wc", id="A", price=10.0)
        with self.assertRaises(ValueError):
            chain(d + [buy])                                              # no owner decision
        ok = d + [dict(type="owner_decision", date="2026-01-06", id="A", decision="pass", accepts_ai=True, reason="agrees"), buy]
        self.assertEqual(len(chain(ok)), 3)
        with self.assertRaises(ValueError):
            chain(ok + [dict(buy, date="2026-01-08")])                    # already held / decision used
        with self.assertRaises(ValueError):
            chain([dict(type="buy", date="2026-01-07", portfolio="random", id="Z", price=1.0)])   # no draw


class DecisionTiming(unittest.TestCase):
    def test_no_look_ahead_on_decision_close(self):
        from common import first_session_after
        self.assertEqual(first_session_after("2027-03-03T14:00:00Z"), "2027-03-03")   # 09:00 New York, Wednesday: that day's close
        self.assertEqual(first_session_after("2027-03-03T21:30:00Z"), "2027-03-04")   # after the close: next day
        self.assertEqual(first_session_after("2027-03-05T22:00:00Z"), "2027-03-08")   # Friday evening: Monday
        self.assertEqual(first_session_after("2027-03-06T12:00:00Z"), "2027-03-08")   # Saturday: Monday
        self.assertEqual(first_session_after("2026-11-27T19:00:00Z"), "2026-11-30")   # 14:00 ET on the half day after Thanksgiving
        self.assertEqual(first_session_after("2026-11-27T16:00:00Z"), "2026-11-27")   # 11:00 ET, before the 13:00 close
        self.assertEqual(first_session_after("2025-07-03T18:30:00Z"), "2025-07-04")   # 3 July 2025 half day; 4 July has no close, so the 7th is used

    def test_retest7(self):
        import evidence
        t7 = dict(conservative_value_per_share=100.0, base_owner_earnings=1e9, diluted_shares=1e8, peer_multiple_p25=12.0)
        self.assertEqual(evidence.retest7(t7, 90.0)["result"], "pass")      # 90 <= 100 and 9x <= 12x
        self.assertEqual(evidence.retest7(t7, 130.0)["result"], "fail")


class Mechanics(unittest.TestCase):
    def run_engine(self, evs, prices, as_of="2026-03-31", **kw):
        return engine.run(chain(evs), data(prices, **kw), PARAMS, as_of)["portfolios"]

    def test_buy_costs_and_cash_interest(self):
        evs = [dict(type="draw", date="2026-01-05", id="A", ticker="AAA", name="A", seed={}, market_cap=5e10),
               dict(type="buy", date="2026-01-06", portfolio="random", id="A", price=100.0)]
        pf = self.run_engine(evs, {"A": {"2026-01-06": 100, "2026-03-31": 100}})["random"]
        pos = pf["positions"][0]
        self.assertAlmostEqual(pos["shares"], 1000 / (100 * 1.0002), places=6)  # 0.02% half-spread on a >$10B company
        self.assertAlmostEqual(pf["totals"]["fees"], 1000 - pos["shares"] * 100, places=6)

    def test_sale_fees_dividends_to_cash_and_tbill(self):
        evs = [dict(type="draw", date="2026-01-05", id="A", ticker="AAA", name="A", seed={}, market_cap=1e8),
               dict(type="buy", date="2026-01-06", portfolio="random", id="A", price=10.0),
               dict(type="dividend", date="2026-02-02", id="A", amount=0.5),
               dict(type="random_review", date="2026-03-02", id="A", seed="s", digest="1", result="sell", price=10.0)]
        pf = self.run_engine(evs, {"A": {"2026-01-06": 10, "2026-03-31": 10}}, rate=3.65)["random"]
        shares = 1000 / (10 * 1.005)
        gross = shares * 10
        sec = engine.cents_up(gross * 20.60 / 1e6)
        taf = max(0.01, engine.cents_up(shares * 0.000195))
        self.assertAlmostEqual(pf["totals"]["dividends"], shares * 0.5, places=2)
        self.assertAlmostEqual(pf["totals"]["sec"], sec)
        self.assertAlmostEqual(pf["totals"]["taf"], taf)
        self.assertGreater(pf["totals"]["interest"], 0)
        self.assertEqual(pf["positions"][0]["exit"]["rule"], "RW1")
        self.assertAlmostEqual(pf["value"], pf["cash"], places=1)

    def test_wc_topup_from_cash_largest_margin_first(self):
        evs = [dict(type="draw", date="2026-01-05", id=x, ticker=x, name=x, seed={}, market_cap=5e10) for x in "ABC"] + \
              [dict(type="owner_decision", date="2026-01-06", id=x, decision="pass", accepts_ai=True, reason="agrees") for x in "ABC"] + \
              [dict(type="buy", date="2026-01-06", portfolio="wc", id=x, price=10.0) for x in "ABC"] + \
              [dict(type="review", date="2026-02-02", portfolio="wc", id="A", kind="event", result="exit", rule="X2"),
               dict(type="review", date="2026-02-02", portfolio="wc", id="B", kind="annual", result="hold", test7="pass", margin_of_safety=0.2),
               dict(type="review", date="2026-02-02", portfolio="wc", id="C", kind="annual", result="hold", test7="pass", margin_of_safety=0.4)]
        pf = self.run_engine(evs, {x: {"2026-01-06": 10, "2026-03-31": 10} for x in "ABC"})["wc"]
        lots = {p["id"]: len(p["lots"]) for p in pf["positions"] if not p["exit"]}
        self.assertEqual(lots, {"B": 1, "C": 2})   # C (40% margin of safety) got the whole Cash
        self.assertLess(pf["cash"], 1)

    def test_cash_takeover_no_market_fees(self):
        evs = [dict(type="draw", date="2026-01-05", id="A", ticker="A", name="A", seed={}, market_cap=5e10),
               dict(type="buy", date="2026-01-06", portfolio="random", id="A", price=50.0),
               dict(type="corporate", date="2026-02-02", id="A", action="cash_takeover", price=60.0)]
        pf = self.run_engine(evs, {"A": {"2026-01-06": 50, "2026-02-02": 60}})["random"]
        self.assertEqual(pf["positions"][0]["exit"]["rule"], "RW2")
        self.assertEqual(pf["totals"]["sec"], 0)

    def test_stock_merger_joins_existing_holding_and_needs_fields(self):
        evs = [dict(type="draw", date="2026-01-05", id=x, ticker=x, name=x, seed={}, market_cap=5e10) for x in "AB"] + \
              [dict(type="buy", date="2026-01-06", portfolio="random", id=x, price=10.0) for x in "AB"]
        with self.assertRaises(ValueError):
            chain(evs + [dict(type="corporate", date="2026-02-02", id="A", action="stock_merger")])     # no new_id, ratio
        with self.assertRaises(ValueError):
            chain(evs + [dict(type="corporate", date="2026-02-02", id="A", action="cash_takeover")])    # no deal price
        evs.append(dict(type="corporate", date="2026-02-02", id="A", action="stock_merger", new_id="B", new_ticker="B", ratio=2.0))
        pf = self.run_engine(evs, {x: {"2026-01-06": 10, "2026-03-31": 10} for x in "AB"})["random"]
        b = [p for p in pf["positions"] if p["id"] == "B" and not p["exit"]][0]
        one = 1000 / (10 * 1.0002)
        self.assertAlmostEqual(b["shares"], one * 3, places=4)   # its own lot plus 2 B shares for each A share
        import common
        self.assertEqual(common.held(chain(evs), "random"), {"B"})

    def test_benchmark_same_dollars(self):
        evs = [dict(type="draw", date="2026-01-05", id="A", ticker="A", name="A", seed={}),
               dict(type="buy", date="2026-01-06", portfolio="random", id="A", price=10.0)]
        pf = self.run_engine(evs, {"A": {"2026-01-06": 10, "2026-03-31": 10}}, spy={"2026-01-01": 100, "2026-03-31": 110})["random"]
        self.assertAlmostEqual(pf["bret"], 0.10, delta=0.01)


class Jobs(unittest.TestCase):
    def test_random_review_rule(self):
        import random_review as rr
        d, res = rr.decide("abc", "CIK1", "2027-03-01")
        self.assertEqual(res, "sell" if int(d[-1], 16) % 2 else "hold")
        self.assertTrue(rr.due("2026-03-02", "2027-03-02"))
        self.assertTrue(rr.due("2026-02-28", "2027-03-01"))   # Sunday 28 Feb 2027 -> Monday
        self.assertFalse(rr.due("2026-03-02", "2026-12-02"))
        self.assertTrue(rr.due("2026-01-01", "2027-01-04"))    # holiday or missed run: next trading day, never skipped
        self.assertFalse(rr.due("2026-01-01", "2027-01-05", "2027-01-04"))   # once a year only
        self.assertTrue(rr.due("2025-12-31", "2027-01-04", "2026-01-02"))    # Dec 31 anniversary reviewed in January

    def test_draw_is_reproducible(self):
        import draw
        syms = [["AAA", "A"], ["BBB", "B"], ["CCC", "C"]]
        self.assertEqual(draw.pick("r", "2027-01-04", "u", syms), draw.pick("r", "2027-01-04", "u", syms))

    def test_universe_filter(self):
        import universe
        n = "Symbol|Security Name|Market Category|Test Issue|Financial Status|Round Lot Size|ETF|NextShares\nAAPL|Apple Inc. - Common Stock|Q|N|N|100|N|N\nQQQ|Invesco QQQ Trust|G|N|N|100|Y|N\nABCDW|ABC Corp - Warrants|G|N|N|100|N|N\nZZZT|Test|G|Y|N|100|N|N\nFile Creation Time: x"
        o = "ACT Symbol|Security Name|Exchange|CQS Symbol|ETF|Round Lot Size|Test Issue|NASDAQ Symbol\nKO|Coca-Cola Company (The) Common Stock|N|KO|N|100|N|KO\nBABA|Alibaba Group American Depositary Shares|N|BABA|N|100|N|BABA"
        self.assertEqual(list(universe.parse(n, o)), ["AAPL", "BABA", "KO"])   # an ADR is a listed share


class Blinding(unittest.TestCase):
    def test_pack_hides_name_ticker_price(self):
        sys.path.insert(0, os.path.join(ROOT, "jobs"))
        import research
        pack = dict(company=dict(cik="0000320193", name="Apple Inc.", ticker="AAPL", sic="3571", sic_description="Electronic Computers"),
                    as_of="2016-05-16", price=90.5, metrics=dict(roe_avg=.3), series=dict(revenue={"2015": 1}),
                    peer_set=dict(members=[dict(cik="1", name="Dell Technologies", revenue=5)]),
                    test7=dict(conservative_value_per_share=120, price=90.5, margin_of_safety=.25, rule="r", result="pass"),
                    filings=[dict(doc="10-K", date="2015-10-28", accession="x", url="https://www.sec.gov/Archives/edgar/data/320193/x/")],
                    note="Apple figures from SEC XBRL", text="Line one\nApple said\nAppleCare grew",
                    audit=dict(simfin=["revenue 2015: filings 1, SimFin 2"]))
        b = research.blind(pack); t = json.dumps(b)
        for bad in ("Apple", "AAPL", "Dell", "90.5", "320193", "conservative_value", "SimFin"):
            self.assertNotIn(bad, t)
        self.assertEqual(b["test7"]["result"], "pass"); self.assertEqual(b["company"]["label"], "the Company")
        self.assertIn("roe_avg", t)

    def test_defined_terms_and_short_tickers_are_blinded(self):
        import research
        txt = ("NioCorp Developments Ltd. (\u201cNioCorp\u201d) is developing the Elk Creek Project (the \u201cProject\u201d), "
               "known as the \u201cElk Creek Project\u201d, in Nebraska. Our subsidiary Elk Creek Resources Corp. (\u201cECRC\u201d) "
               "plans to produce niobium. The Elk Creek Project is permitted. Elk Creek drilling continued. The Elk Creek Project "
               "has a feasibility study. The (\u201cSEC\u201d) requires filings. NB shares trade; NBA is unrelated.")
        pack = dict(company=dict(name="NioCorp Developments Ltd", ticker="NB"), text=txt, test7=dict(result="fail"))
        t = json.dumps(research.blind(pack), ensure_ascii=False)
        for bad in ("Elk Creek", "NioCorp", "ECRC", " NB "):
            self.assertNotIn(bad, t)
        for keep in ("Nebraska", "niobium", "SEC", "NBA", "Project D" if "Project D" in t else "Project "):
            self.assertIn(keep, t)


class Evidence(unittest.TestCase):


    def facts(self):
        def d(y, v, filed, fy_end="09-30"):
            return dict(start=f"{y - 1}-10-01", end=f"{y}-{fy_end}", val=v, form="10-K", filed=filed, fy=y, fp="FY")
        rev = [d(2013, 100, "2013-11-01"), d(2014, 110, "2014-11-01"), d(2013, 95, "2014-11-01"),   # 2013 restated later: use 95 (the restated value)
               d(2015, 120, "2015-11-01"), d(2016, 130, "2016-11-01"), d(2017, 999, "2017-11-01")]  # 2017 filed after as_of
        q = dict(start="2015-07-01", end="2015-09-30", val=30, form="10-K", filed="2015-11-01")       # a quarter inside a 10-K: ignored
        sh = [d(2014, 10, "2014-11-01"), d(2014, 70, "2015-11-01"), d(2015, 69, "2015-11-01"), d(2016, 68, "2016-11-01")]  # 7:1 split
        inst = lambda y, v, filed: dict(end=f"{y}-09-30", val=v, form="10-K", filed=filed)
        return {"us-gaap": {
            "Revenues": {"units": {"USD": rev + [q]}},
            "NetIncomeLoss": {"units": {"USD": [d(y, 20 + y - 2013, f"{y}-11-01") for y in range(2013, 2017)]}},
            "PaymentsToAcquirePropertyPlantAndEquipment": {"units": {"USD": [d(y, 5, f"{y}-11-01") for y in range(2013, 2017)]}},
            "DepreciationDepletionAndAmortization": {"units": {"USD": [d(y, 3, f"{y}-11-01") for y in range(2013, 2017)]}},
            "StockholdersEquity": {"units": {"USD": [inst(y, 100, f"{y}-11-01") for y in range(2013, 2017)]}},
            "WeightedAverageNumberOfDilutedSharesOutstanding": {"units": {"shares": sh}},
            "CashAndCashEquivalentsAtCarryingValue": {"units": {"USD": [inst(2016, 50, "2016-11-01")]}},
        }}

    def test_history_point_in_time(self):
        import evidence
        h = evidence.history(self.facts(), "2017-05-01")
        self.assertEqual(h["revenue"], {2013: 95, 2014: 110, 2015: 120, 2016: 130})   # 2013 as restated by 2014; the 2017 report (after as_of) unseen
        self.assertEqual(h["diluted_shares"][2014], 70)            # split-restated
        self.assertEqual(h["owner_earnings"][2016], 23 + 3 - 5)
        self.assertEqual(h["debt"][2016], 0)                        # no debt reported anywhere
        m = evidence.metrics(h)
        self.assertEqual(m["years_of_history"], 4); self.assertTrue(m["net_cash"])
        self.assertIsNone(m["diluted_share_change_3y"])           # needs 4 years

    def test_royalty_company_owner_earnings(self):
        # TRI working rules: with no PP&E figure, purchases of mineral, stream and royalty
        # interests are the capital spending; if any year lacks D&A, owner earnings = cash flow - capital spending
        # for every year (one basis for the window), or the years without D&A are data gaps
        import evidence
        d = lambda y, v: dict(start=f"{y - 1}-10-01", end=f"{y}-09-30", val=v, form="10-K", filed=f"{y}-11-01", fy=y, fp="FY")
        def facts(ocf_years, da_years=()):
            f = self.facts()
            del f["us-gaap"]["PaymentsToAcquirePropertyPlantAndEquipment"], f["us-gaap"]["DepreciationDepletionAndAmortization"]
            f["us-gaap"]["Depletion"] = {"units": {"USD": [d(y, 3) for y in da_years]}}
            f["ifrs-full"] = {"PurchaseOfExplorationAndEvaluationAssets": {"units": {"USD": [d(y, 40) for y in range(2013, 2017)]}},
                              "CashFlowsFromUsedInOperatingActivities": {"units": {"USD": [d(y, 60) for y in ocf_years]}}}
            return evidence.history(f, "2017-05-01")
        h = facts(range(2013, 2017))
        self.assertEqual(h["capex"][2016], 40)
        self.assertIn("new ones included", h["_source"]["capex"][2016])
        self.assertEqual(h["owner_earnings"], {y: 60 - 40 for y in range(2013, 2017)})
        self.assertIn("for every year", h["owner_earnings_note"]); self.assertIn("purchases of new mineral", h["owner_earnings_note"])
        # D&A in some years only: still one basis, cash flow for all of them
        h = facts(range(2013, 2017), da_years=(2015, 2016))
        self.assertEqual(h["owner_earnings"][2016], 60 - 40)
        # cash flow missing in a year: no switch of basis; the years without D&A are data gaps
        h = facts(range(2014, 2017), da_years=(2015, 2016))
        self.assertEqual(h["owner_earnings"], {2015: 22 + 3 - 40, 2016: 23 + 3 - 40})
        self.assertEqual(h["owner_earnings_gap_years"], [2013, 2014]); self.assertIn("data gap", h["owner_earnings_note"])
        # a company that reports PP&E spending and D&A keeps the usual formula
        h2 = evidence.history(self.facts(), "2017-05-01")
        self.assertEqual((h2["capex"][2016], h2["owner_earnings"][2016]), (5, 23 + 3 - 5))

    def test_profit_years_missing_is_not_a_loss(self):
        import evidence
        f = self.facts()
        d = lambda y, v: dict(start=f"{y - 1}-10-01", end=f"{y}-09-30", val=v, form="10-K", filed=f"{y}-11-01", fy=y, fp="FY")
        f["us-gaap"]["OperatingIncomeLoss"] = {"units": {"USD": [d(2013, 5), d(2015, 7), d(2016, -1)]}}   # 2014 missing
        m = evidence.metrics(evidence.history(f, "2017-05-01"))
        self.assertEqual(m["operating_income_positive_years"], 2)
        self.assertEqual(m["operating_income_years_known"], 3)
        self.assertEqual(set(m["operating_income_by_year"]), {2013, 2015, 2016})
        self.assertIsNotNone(m["operating_margin_fall"])
        self.assertEqual(m["operating_income_profitable_share"], 0.6667)  # 2 of the 3 known years; the missing year is not a loss

    def test_profitable_share_needs_three_known_years(self):
        import evidence
        yrs = list(range(2002, 2012))
        h = dict(years=yrs, revenue={y: 100.0 for y in yrs}, net_income={y: 10.0 for y in yrs}, equity={y: 50.0 for y in yrs},
                 gross_profit_calc={}, owner_earnings={}, debt={}, cash_total={}, due_1y={}, due_2y={}, debt_current={}, ltd_current={},
                 st_borrowings={}, interest={}, diluted_shares={}, acquisitions={}, goodwill_impairment={}, assets={},
                 operating_income={2009: 5.0, 2010: 6.0, 2011: 7.0})
        m = evidence.metrics(h)
        self.assertEqual((m["operating_income_positive_years"], m["operating_income_years_known"]), (3, 3))
        self.assertEqual(m["operating_income_profitable_share"], 1.0)    # 3 of 3 known: enough to judge
        h["operating_income"] = {2010: 6.0, 2011: 7.0}
        self.assertIsNone(evidence.metrics(h)["operating_income_profitable_share"])   # 2 known: a data gap, not losses
        h["operating_income"] = {y: (5.0 if y != 2004 else -1.0) for y in yrs[2:]}   # 8 known, 7 profitable
        self.assertEqual(evidence.metrics(h)["operating_income_profitable_share"], 0.875)

    def test_quotes_with_skipped_words(self):
        import style
        corpus = style._norm("Interchange fees are subject to regulation. We guarantee the settlement of many transactions.")
        t = dict(reasoning='It says "Interchange fees... subject to regulation" and "guarantee[s] the settlement of many," '
                           'but also "we overpaid for X" and "fees ... invented words follow here".')
        self.assertEqual(style.unsourced_quotes(t, corpus), ["we overpaid for X", "fees ... invented words follow here"])

    def test_brackets_cannot_change_the_meaning(self):
        import style
        corpus = style._norm("We overpaid for the acquisition and wrote it down.")
        bad = dict(reasoning='The letter says "we [never] overpaid for the acquisition".')
        self.assertEqual(len(style.unsourced_quotes(bad, corpus)), 1)
        long = dict(reasoning='It says "[in its view, plainly] overpaid for the acquisition".')
        self.assertEqual(len(style.unsourced_quotes(long, corpus)), 1)
        ok = dict(reasoning='It says "[the company] overpaid for the acquisition".')
        self.assertEqual(style.unsourced_quotes(ok, corpus), [])

    def test_fail_names_its_own_steps(self):
        import research
        base = dict(name="x", reasoning="r", one_liner="Short line here.", evidence=[{"quote": "q"}], method_answers={"A1": "a"})
        def run(fs):
            ts = [dict(base, id=i, result="pass") for i in range(1, 8)]
            ts[3] = dict(base, id=4, result="fail", **({} if fs is None else {"failed_steps": fs}))
            return dict(tests=ts)
        self.assertTrue(any("failed_steps" in e for e in research.check(run(None), "entry")))
        self.assertTrue(any("not steps of this test" in e for e in research.check(run([11]), "entry")))
        self.assertTrue(any("not steps of this test" in e for e in research.check(run(["3.2"]), "entry")))
        # (protocol 3.2 also asks every step to be answered in the reasoning; that is its own error, not this one)
        self.assertFalse(any("failed_steps" in e or "not steps of this test" in e for e in research.check(run(["4.2", 9]), "entry")))

    def test_desk_lock_node(self):
        import shutil, subprocess
        if not shutil.which("node"):
            self.skipTest("node not installed")
        r = subprocess.run(["node", os.path.join(os.path.dirname(os.path.abspath(__file__)), "admin_lock.mjs")], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.stdout.strip(), "ok", r.stderr[-800:])

    def test_desk_ask_node(self):
        import shutil, subprocess
        if not shutil.which("node"):
            self.skipTest("node not installed")
        r = subprocess.run(["node", os.path.join(os.path.dirname(os.path.abspath(__file__)), "desk_ask.mjs")], capture_output=True, text=True, timeout=60)
        self.assertIn("all checks passed", r.stdout, r.stderr[-800:])

    def test_calibration_name_check(self):
        from calibrate import name_matches as m
        self.assertTrue(m("IBM", "INTERNATIONAL BUSINESS MACHINES CORP"))
        self.assertTrue(m("Domino's Pizza", "DOMINOS PIZZA INC"))
        self.assertFalse(m("Apple", "Visa Inc."))

    def test_owner_earnings_gap_is_not_a_loss(self):
        import evidence
        yrs = list(range(2002, 2012))
        h = dict(years=yrs, revenue={y: 100.0 for y in yrs}, net_income={y: 10.0 for y in yrs}, equity={y: 50.0 for y in yrs},
                 gross_profit_calc={}, owner_earnings={2002: 8.0, 2003: 9.0}, debt={}, cash_total={}, due_1y={}, due_2y={},
                 debt_current={}, ltd_current={}, st_borrowings={}, interest={}, diluted_shares={}, acquisitions={},
                 goodwill_impairment={}, assets={}, operating_income={y: 5.0 for y in yrs})
        m = evidence.metrics(h)
        self.assertTrue(m["owner_earnings_gap"])
        self.assertIsNone(m["owner_earnings_positive_years"])           # 2 of 10 known: a data gap, not 2 good years and 8 bad
        self.assertIsNone(m["owner_earnings_positive_share"])
        self.assertIsNone(m["owner_earnings_5y_avg"])                   # old years never stand in for the latest five
        h["owner_earnings"] = {y: 8.0 for y in yrs[:9]}                  # only the latest year missing
        m = evidence.metrics(h)
        self.assertFalse(m["owner_earnings_gap"]); self.assertEqual(m["owner_earnings_positive_years"], 9)
        self.assertEqual(m["owner_earnings_positive_share"], 1.0)
        self.assertEqual(m["owner_earnings_last5_known"], 4)
        h["owner_earnings"] = {2009: 8.0, 2010: -1.0, 2011: 9.0}       # 3 years is enough to judge
        m = evidence.metrics(h)
        self.assertFalse(m["owner_earnings_gap"]); self.assertEqual(m["owner_earnings_positive_share"], 0.6667)

    def test_test7_names_a_data_gap(self):
        import evidence
        m = dict(years=[2010, 2011], owner_earnings_5y_avg=None, owner_earnings_growth_10y=None, owner_earnings_last5_known=1, years_of_history=9)
        h = dict(diluted_shares={2011: 10.0}, diluted_shares_filed={}, owner_earnings={2011: 1.0})
        orig = evidence.treasury_10y
        evidence.treasury_10y = lambda d: 0.04
        try:
            t = evidence.test7(m, h, 20.0, "2012-01-01", {}, [])
        finally:
            evidence.treasury_10y = orig
        self.assertEqual(t["result"], "fail")
        self.assertIn("DATA GAP, not losses", t["data_gap"])
        self.assertIn("5-year owner earnings", t["missing"])

    def test_value_and_sections(self):
        import evidence
        v = evidence.value_per_share(100, 0.0, 0.05, 10)
        self.assertAlmostEqual(v, 200.0, places=6)                 # no growth: perpetuity 100/0.05/10
        doc = "Table of contents Item 1. Business 3 Item 1A. Risk Factors 9\n" + "Item 1. Business\n" + "We sell widgets. " * 50 + \
              "\nItem 1A. Risk Factors\n" + "Risky. " * 40 + "\nItem 1B. Unresolved Staff Comments\nNone."
        self.assertTrue(evidence.section(doc, "1").startswith("Item 1. Business\nWe sell"))
        self.assertIn("Risky.", evidence.section(doc, "1a"))
        self.assertEqual(evidence.to_text("<p>A&amp;B</p><p>C</p>"), "A&B\nC")


class Backfill(unittest.TestCase):
    """The pre-XBRL 10-K table reader (jobs/backfill.py)."""
    DOC = """<html><body><p>CONSOLIDATED STATEMENTS OF OPERATIONS (in millions, except per share amounts)</p>
    <table><tr><td></td><td>2008</td><td></td><td>2007</td><td></td><td>2006</td></tr>
    <tr><td>Net sales</td><td>$</td><td>1,200</td><td>$</td><td>1,000</td><td>$</td><td>900</td></tr>
    <tr><td>Cost of sales</td><td></td><td>700</td><td></td><td>600</td><td></td><td>550</td></tr>
    <tr><td>Gross profit</td><td></td><td>500</td><td></td><td>400</td><td></td><td>350</td></tr>
    <tr><td>Net income (1)</td><td></td><td>150</td><td></td><td>(20)</td><td></td><td>90</td></tr>
    <tr><td>Diluted</td><td></td><td>100</td><td></td><td>98</td><td></td><td>97</td></tr></table>
    <p>Cash flows (in thousands)</p>
    <table><tr><th>Year</th><th>2008</th><th>2007</th></tr>
    <tr><td>Net cash provided by operating activities</td><td>210,000</td><td>180,000</td></tr>
    <tr><td>Purchases of property and equipment</td><td>(40,000)</td><td>(35,000)</td></tr>
    <tr><td>Depreciation and amortization</td><td>30,000</td><td>28,000</td></tr>
    <tr><td>Other</td><td>1</td><td>2</td></tr></table>
    <p>Percent of net sales (in millions)</p>
    <table><tr><td></td><td>2008</td><td>2007</td></tr><tr><td>Net sales</td><td>100%</td><td>100%</td></tr>
    <tr><td>Gross profit</td><td>41.7%</td><td>40.0%</td></tr><tr><td>x</td><td>1</td><td>1</td></tr></table>
    <table><tr><td>2008</td><td>2007</td></tr><tr><td>Net sales</td><td>5</td><td>4</td></tr><tr><td>a</td><td>1</td><td>1</td></tr><tr><td>b</td><td>1</td><td>1</td></tr></table>
    </body></html>"""

    def test_net_income_attributable_wins(self):
        import backfill as bf
        rows = [("Revenues", "850", "964", "1,030"), ("Net income (loss)", "-140", "-360", "250"),
                ("Net income (loss) attributable to Example stockholders", "-150", "-374", "245"),
                ("Net income attributable to noncontrolling interest", "10", "14", "5"), ("Total assets", "4,000", "2,366", "2,470")]
        html = "<p>(in thousands)</p><table><tr><td></td><td>2007</td><td>2008</td><td>2009</td></tr>" + \
               "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows) + "</table>"
        self.assertEqual(bf.parse_doc(html)["net_income"], {2007: -150e3, 2008: -374e3, 2009: 245e3})

    def test_eps_needs_two_agreeing_tables(self):
        import evidence
        docs = [("2009-11-20", {2008: (1.03, 1), 2009: (3.10, 1)}),
                ("2010-11-19", {2008: (1.03, 1), 2009: (3.25, 1), 2010: (4.01, 2)})]
        eps, notes = evidence.eps_agree(docs, "2011-08-15")
        self.assertEqual(eps, {2008: 1.03, 2010: 4.01})   # 2009: the two 10-Ks disagree; 2010: statements + five-year table
        self.assertTrue(any("2009" in n and "not used" in n for n in notes))

    def test_visa_layouts_with_na_years(self):
        import backfill as bf
        def table(head, rows):
            return "<p>(in millions, except per share data)</p><table><tr><td></td>" + "".join(f"<td>{h}</td>" for h in head) + "</tr>" + \
                   "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows) + "</table>"
        five = table(["2009", "2008", "2007(1)", "2006(1)", "2005(1)"], [
            ("Net income (loss)", "2,353", "804", "(1,076)", "455", "360"), ("Total assets", "1", "2", "3", "4", "5"),
            ("Basic net income per share—class A common stock(2)", "3.11", "0.96", "N/A", "N/A", "N/A"),
            ("Diluted net income per share—class A common stock(2)", "3.10", "0.96", "N/A", "N/A", "N/A")])
        stmt = table(["2009", "2008", "2007(1)"], [
            ("Net income (loss)", "2,353", "804", "(1,076)"), ("Diluted net income per share (Note 16)(2)", "", "", ""),
            ("Class A common stock", "$ 3.10", "$ 0.96", ""), ("Class C (series III and IV) common stock", "", "$ 0.96", "")])
        r = bf.parse_doc(five + stmt)
        self.assertEqual(r["eps_diluted"], {2009: 3.10, 2008: 0.96})
        self.assertEqual(bf.TABLES_AGREEING[("eps_diluted", 2009, 3.10)], 2)   # five-year table and statements agree

    def test_implied_shares_skip_listing_year(self):
        import evidence
        ni = {2006: 455e6, 2007: -1076e6, 2008: 804e6, 2009: 2353e6, 2010: 2966e6}
        eps = {2008: 0.96, 2009: 3.10, 2010: 4.01}
        got, notes = evidence.implied_shares(ni, eps, sorted(ni))
        self.assertEqual(sorted(got), [2009, 2010])            # FY2008 is Visa's IPO year
        self.assertAlmostEqual(got[2010] / 1e6, 739.65, places=1)
        self.assertTrue(any("listing year" in n for n in notes))
        got, notes = evidence.implied_shares({2010: 100.0, 2011: 100.0}, {2010: 1.0, 2011: 1.5}, [2011], tagged={2010: 100})
        self.assertEqual(got, {})                               # 67 vs 100 tagged next door: dropped
        self.assertTrue(any("more than 10%" in n for n in notes))

    def test_class_a_diluted_eps_under_heading(self):
        import backfill as bf
        rows = [("Operating revenues", "8,065", "6,911", "6,263"), ("Net income", "2,966", "2,353", "804"),
                ("Basic earnings per share", "", "", ""), ("Class A common stock", "4.03", "3.10", "1.03"),
                ("Diluted earnings per share", "", "", ""), ("Class A common stock", "$ 4.01", "$ 3.10", "$ 1.03"),
                ("Class B common stock", "2.34", "1.80", "0.60")]
        html = "<p>(in millions, except per share data)</p><table><tr><td></td><td>2010</td><td>2009</td><td>2008</td></tr>" + \
               "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows) + "</table>"
        r = bf.parse_doc(html)
        self.assertEqual(r["eps_diluted"], {2010: 4.01, 2009: 3.1, 2008: 1.03})   # diluted, Class A, not basic
        self.assertEqual(r["net_income"][2010], 2966e6)

    def setUp(self):
        import backfill
        self.bf = backfill

    def test_parse_units_signs_and_noise(self):
        d = self.bf.parse_doc(self.DOC)
        self.assertEqual(d["revenue"], {2008: 1.2e9, 2007: 1.0e9, 2006: 9.0e8})
        self.assertEqual(d["net_income"][2007], -2.0e7)                  # brackets are losses
        self.assertEqual(d["op_cash"][2008], 2.1e8)                      # thousands applied
        self.assertEqual(d["capex"][2008], 4.0e7)                        # outflow stored as a positive amount
        self.assertEqual(d["da"][2007], 2.8e7)
        self.assertEqual(d["gross_profit"][2008], 5.0e8)                 # the percent table is ignored
        self.assertEqual(d["diluted_shares"][2008], 1.0e8)              # "in millions, except per share" covers share counts
        # a table with no stated unit is never read (its "Net sales 5" must not appear)
        self.assertNotIn(5.0, d["revenue"].values())

    def test_merge_rules(self):
        old = {"revenue": {2006: 900.0, 2007: 1000.0}, "net_income": {2006: 90.0}, "assets": {2007: 50.0}}
        new = {"revenue": {2007: 1005.0, 2008: 1200.0}, "net_income": {2006: 95.0}, "assets": {2008: 70.0}}
        xbrl = {"revenue": {2008: 1200.0}, "assets": {2008: 99.0}}
        out, notes = self.bf.merge([("2009-02-01", new), ("2008-02-01", old)], xbrl)
        self.assertEqual(out["revenue"], {2007: 1000.0, 2008: 1200.0})   # 1000 and 1005 agree within 1%; 2006 is in one 10-K only, so left out
        self.assertNotIn("assets", out)                                  # disagrees with XBRL: figure not used
        self.assertNotIn("net_income", out)                              # one filing each, disagreeing, no XBRL: not used
        self.assertTrue(any("latest restated" in n for n in notes))
        self.assertTrue(any("disagree with SEC XBRL" in n for n in notes))

    def test_merge_accepts_xbrl_restatement(self):
        # FY2007 10-K first reports 2006-2007 with a business later sold; the FY2009 10-K restates 2007
        # (discontinued operations) and XBRL holds the restated 2007. The label is still read correctly.
        fy07 = {"revenue": {2005: 700.0, 2006: 800.0, 2007: 900.0}}
        fy08 = {"revenue": {2005: 700.0, 2006: 800.0, 2007: 900.0, 2008: 950.0}}
        fy09 = {"revenue": {2007: 600.0, 2008: 640.0, 2009: 700.0}}
        out, notes = self.bf.merge([("2008-03-01", fy07), ("2009-03-01", fy08), ("2010-03-01", fy09)], {"revenue": {2007: 600.0, 2009: 700.0}})
        self.assertEqual(out["revenue"][2005], 700.0)          # confirmed by two 10-Ks
        self.assertEqual(out["revenue"][2006], 800.0)
        self.assertFalse(any("disagree with SEC XBRL" in n for n in notes))

    def test_merge_uses_latest_restated(self):
        a = {"revenue": {2005: 800.0, 2006: 900.0}}
        b = {"revenue": {2005: 800.0, 2006: 900.0}}
        c = {"revenue": {2005: 600.0, 2006: 700.0}}           # restated (a business sold), seen in two later 10-Ks
        out, notes = self.bf.merge([("2007-03-01", a), ("2008-03-01", b), ("2009-03-01", c), ("2010-03-01", c)], {})
        self.assertEqual(out["revenue"], {2005: 600.0, 2006: 700.0})

    def test_restated_year_confirmed_inside_one_filing(self):
        # A restated pre-XBRL year often appears only in the newest 10-K: once in the statements and once
        # in the five-year table. Those two agreeing tables confirm it, so it beats the first-reported figure.
        def table(head, rows):
            return "<p>(in millions)</p><table><tr><td></td>" + "".join(f"<td>{h}</td>" for h in head) + "</tr>" + \
                   "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows) + "</table>"
        first = table(["2007", "2006"], [("Net sales", "990", "910"), ("Total assets", "1", "2"), ("Other", "1", "1")])
        stmt = table(["2008", "2007", "2006"], [("Net sales", "1,100", "800", "700"), ("Total assets", "1", "2", "3"), ("Other", "1", "1", "1")])
        five = table(["2008", "2007", "2006", "2005", "2004"], [("Net sales", "1,100", "800", "700", "650", "600"),
                                                                ("Total assets", "1", "2", "3", "4", "5"), ("Other", "1", "1", "1", "1", "1")])
        old, new = self.bf.parse_doc(first), self.bf.parse_doc(stmt + five)
        self.assertEqual(self.bf.TABLES_AGREEING[("revenue", 2006, 700e6)], 2)
        out, notes = self.bf.merge([("2008-02-01", old), ("2009-02-01", new)], {})
        self.assertEqual(out["revenue"][2006], 700e6)            # restated, confirmed inside the one 10-K
        self.assertEqual(out["revenue"][2007], 800e6)
        self.assertNotIn(2005, out["revenue"])                   # five-year table only: one table, not confirmed
        self.assertTrue(any("910" in n and "not used" in n for n in notes))

    def test_merge_confirmation_and_shift(self):
        a = {"equity": {2005: 10.0, 2006: 12.0}}
        b = {"equity": {2006: 12.0, 2007: 15.0}}
        out, _ = self.bf.merge([("2007-01-01", a), ("2008-01-01", b)], {})
        self.assertEqual(out["equity"], {2006: 12.0})                    # only the year two filings agree on
        # March year-end: columns headed one year later than the pipeline's labels
        doc = {"revenue": {2009: 500.0, 2010: 600.0}}
        out, notes = self.bf.merge([("2010-06-01", doc), ("2011-06-01", {"revenue": {2009: 500.0, 2010: 600.0, 2011: 700.0}})], {"revenue": {2009: 600.0, 2010: 700.0}})
        self.assertEqual(out["revenue"], {2008: 500.0, 2009: 600.0, 2010: 700.0})
        self.assertTrue(any("shifted" in n for n in notes))

    def test_sanity_drops(self):
        out, _ = self.bf.merge([("2009-01-01", {"equity": {2008: 500.0}, "net_income": {2008: 900.0}})],
                               {"equity": {2008: 500.0}, "assets": {2008: 100.0}, "net_income": {2008: 900.0}, "revenue": {2008: 100.0}})
        self.assertNotIn(2008, out.get("equity", {}))
        self.assertNotIn(2008, out.get("net_income", {}))


class FactFlags(unittest.TestCase):
    """Test 4 fact flags come from the filing text, not from the figures, so the restated-figures rule cannot hide them."""
    def test_going_concern_and_material_weakness(self):
        import evidence
        text = ("Item 1. Business\nWe make widgets.\nItem 7. Management's Discussion\nSales fell.\n"
                "Item 8. Financial Statements\nThese conditions raise substantial doubt about the Company's ability to continue as a going concern.\n"
                "As discussed in Note 2, the 2006 and 2007 financial statements have been restated.\n"
                "Item 9A. Controls and Procedures\nManagement identified a material weakness in internal control over revenue recognition.\n"
                "Item 9B. Other Information\nNone.")
        saved = evidence.filing_text
        evidence.filing_text = lambda cik, f: text
        try:
            k = evidence.ten_k_sections("0000000001", dict(filingDate="2008-03-01", reportDate="2007-12-31"))
        finally:
            evidence.filing_text = saved
        self.assertEqual(len(k["fact_flags"]["going_concern"]), 1)
        self.assertIn("going concern", k["fact_flags"]["going_concern"][0])
        self.assertEqual(len(k["fact_flags"]["material_weakness"]), 1)
        self.assertIn("material weakness", k["fact_flags"]["material_weakness"][0])
        self.assertEqual(k["fact_flags"]["covenant_breach_or_waiver"], [])
        self.assertIn("identified a material weakness", k["sections"]["item_9a"])

    def test_clean_filing_raises_no_flags(self):
        import evidence
        clean = ("Item 8. Financial Statements\nThe going concern basis of accounting is used.\n"
                 "Item 9A. Controls and Procedures\nNo material weakness was found and controls were effective.\nItem 9B. Other\nNone.")
        saved = evidence.filing_text
        evidence.filing_text = lambda cik, f: clean
        try:
            k = evidence.ten_k_sections("0000000001", dict(filingDate="2008-03-01"))
        finally:
            evidence.filing_text = saved
        self.assertEqual(k["fact_flags"]["going_concern"], [])
        self.assertEqual(k["fact_flags"]["material_weakness"], [])


class AiAndOwner(unittest.TestCase):
    """The owner's decision is final; the record keeps the AI verdict beside it with a flag."""
    T = ["understand", "moat", "economics", "management", "balance", "predict", "valuation"]

    def verdict(self, result="fail", fails=("moat",)):
        return dict(type="ai_verdict", date="2026-01-05", id="C1", model="m", protocol="1.3", result=result,
                    tests={k: {"result": "fail" if k in fails else "pass"} for k in self.T})

    def decision(self, decision="fail", fails=("moat",), **kw):
        return dict(type="owner_decision", date="2026-01-06", id="C1", decision=decision, accepts_ai=kw.pop("accepts_ai", False),
                    reason=kw.pop("reason", "A reason that is long enough to count."), tests={k: "fail" if k in fails else "pass" for k in self.T}, **kw)

    def test_flags(self):
        import tri
        v = self.verdict()
        self.assertEqual(tri.agreement(v, None), "awaiting")
        self.assertEqual(tri.agreement(v, self.decision(accepts_ai=True)), "agreed")
        self.assertEqual(tri.agreement(v, self.decision(fails=("moat", "balance"))), "tests_differ")
        self.assertEqual(tri.agreement(v, self.decision("pass", fails=())), "overridden")
        self.assertEqual(tri.agreement(None, self.decision()), "owner_only")
        self.assertIsNone(tri.agreement(None, None))

    def test_accept_must_match_the_verdict(self):
        import ledger
        v = ledger.make_event([], self.verdict())
        ok = self.decision(accepts_ai=True, commentary="Agree.", test_notes={"moat": "No moat."})
        self.assertEqual(ledger.context_errors([v], ok) + ledger.validate(ok), [])
        bad = self.decision(fails=("moat", "balance"), accepts_ai=True)
        self.assertTrue(any("differs from its verdict" in e for e in ledger.context_errors([v], bad)))
        self.assertTrue(ledger.validate(self.decision(test_notes={"nonsense": "x"})))
        self.assertTrue(ledger.validate(self.decision("pass", fails=("moat",))))   # Pass with a failed test

    def test_first_ai_verdict_stands(self):
        import ledger
        v = ledger.make_event([], self.verdict())
        hand = dict(self.verdict(), source="chatbot", date="2026-01-07")
        self.assertTrue(any("can't replace it" in e for e in ledger.context_errors([v], hand)))
        self.assertEqual(ledger.context_errors([], hand), [])     # with no verdict yet, a chatbot verdict is fine

    def test_rerun_needs_reason_and_comes_before_the_decision(self):
        import ledger
        v1 = ledger.make_event([], dict(self.verdict(), file="research/C1/2026-01-05-entry.json"))
        again = dict(self.verdict(), date="2026-01-05", file="research/C1/2026-01-05-entry-2.json")
        errs = ledger.context_errors([v1], again)
        self.assertTrue(any("rerun_reason" in e for e in errs) and any("supersedes" in e for e in errs))
        ok = dict(again, rerun_reason="First run had no annual report text; 40-F reader added.",
                  supersedes=dict(date=v1["date"], file=v1["file"], result=v1["result"]))
        self.assertEqual(ledger.context_errors([v1], ok), [])
        wrong = dict(ok, supersedes=dict(date=v1["date"], file="research/C1/other.json"))
        self.assertTrue(any("supersedes" in e for e in ledger.context_errors([v1], wrong)))
        dec = self.decision(accepts_ai=True)
        self.assertTrue(any("already decided" in e for e in ledger.context_errors([v1, dec], ok)))
        review = dict(self.verdict(), kind="review", date="2027-03-01")   # yearly reviews are not re-runs
        self.assertEqual(ledger.context_errors([v1, dec], review), [])

    def test_stalemate_on_a_rerun_sets_the_verdict_aside(self):
        import ledger, tri
        v1 = ledger.make_event([], dict(self.verdict(), file="research/C1/2026-01-05-entry.json"))
        st = dict(type="ai_no_consensus", date="2026-01-05", id="C1", kind="entry", file="research/C1/2026-01-05-entry-2.json", disputed=["moat"], rounds=2)
        errs = ledger.context_errors([v1], st)    # a stalled re-run follows the re-run rules
        self.assertTrue(any("rerun_reason" in e for e in errs) and any("supersedes" in e for e in errs))
        st_ok = dict(st, rerun_reason="First run had no annual report text; 40-F reader added.", supersedes=dict(date=v1["date"], file=v1["file"], result="fail"))
        self.assertEqual(ledger.context_errors([v1], st_ok) + ledger.validate(st_ok), [])
        self.assertEqual(ledger.context_errors([], st), [])   # a first-time stalemate needs no reason
        # no AI verdict stands after it, for the site and for the decision it answers
        evs = [dict(v1, _file="a", _line=1), dict(st_ok, _file="a", _line=2)]
        self.assertIsNone(tri.current_ai(evs, "C1")); self.assertIsNone(tri.ai_basis(evs, "C1", self.decision()))
        self.assertIs(tri.current_ai(evs[:1], "C1"), evs[0])
        # nothing to accept, and a pasted chatbot verdict can't stand in for the two AIs
        self.assertTrue(any("no AI verdict to accept" in e for e in ledger.context_errors([v1, st_ok], self.decision(accepts_ai=True))))
        self.assertTrue(any("no AI verdict to accept" in e for e in ledger.context_errors([st], self.decision(accepts_ai=True))))
        self.assertEqual(ledger.context_errors([v1, st_ok], self.decision()), [])   # deciding alone is fine
        hand = dict(self.verdict(), source="chatbot")
        self.assertTrue(any("can't replace it" in e for e in ledger.context_errors([st], hand)))
        # a later agreed re-run stands again
        v3 = dict(self.verdict(), date="2026-01-07", file="research/C1/2026-01-07-entry.json")
        self.assertIs(tri.current_ai(evs + [v3], "C1"), v3)

    def test_cited_pack_is_never_overwritten(self):
        import tempfile, json as _j, research
        d = tempfile.mkdtemp()
        self.assertEqual(research.pack_names(d, "2026-12-12"), ("2026-12-12-pack.json", "2026-12-12-pack-blinded.json"))
        _j.dump({"pack_file": "2026-12-12-pack.json"}, open(os.path.join(d, "2026-12-12-entry.json"), "w"))
        self.assertEqual(research.pack_names(d, "2026-12-12")[0], "2026-12-12-2-pack.json")
        _j.dump({"pack_file": "2026-12-12-2-pack.json"}, open(os.path.join(d, "2026-12-12-entry-2.json"), "w"))
        self.assertEqual(research.pack_names(d, "2026-12-12"), ("2026-12-12-3-pack.json", "2026-12-12-3-pack-blinded.json"))
        names = ["2026-12-12-pack.json", "2026-12-12-10-pack.json", "2026-12-12-2-pack.json", "2026-12-11-pack.json"]
        self.assertEqual(sorted(names, key=research.pack_order)[-1], "2026-12-12-10-pack.json")

    def test_drafted_with_ai_is_labelled(self):
        import ledger
        ok = self.decision(commentary="Mine.", test_notes={"moat": "Drafted."}, drafted_with_ai={"commentary": "Gemini", "moat": "Gemini"})
        self.assertEqual(ledger.validate(ok), [])
        self.assertTrue(ledger.validate(self.decision(drafted_with_ai={"nonsense": "x"})))
        self.assertTrue(ledger.validate(self.decision(drafted_with_ai={"moat": ""})))

    def test_site_shows_both_and_final_calls(self):
        import tri
        evs = [self.verdict(), self.decision(fails=("moat", "balance"), commentary="Debt too.", test_notes={"balance": "Refinancing due."})]
        base = tri.ai_basis(evs, "C1", evs[1])
        self.assertIs(base, evs[0])


class PlainWords(unittest.TestCase):
    """The plain-words retelling: verdict first, no jargon, no new numbers, no quotes."""
    W = "Fail. Two Item 4.02 restatements (2022-10-21 and 2023-05-19). Diluted shares rose from 45.1M to 117.2M (160%) in FY2026."

    def test_clean_text_passes(self):
        import plain
        t = ("Fail. The company had to correct accounts it had already published, twice in two years. "
             "It also printed so many new shares that the count rose 160% in a year. "
             "A landlord who keeps printing new deeds to the same house is not minding the tenants.")
        self.assertEqual(plain.problems(t, "fail", self.W), [])

    def test_rejects_jargon_new_numbers_quotes_and_wrong_verdict(self):
        import plain
        self.assertTrue(any("jargon" in e for e in plain.problems("Fail. Item 4.02 filings fail step 1. Bad.", "fail", self.W)))
        self.assertTrue(any("numbers" in e for e in plain.problems("Fail. Shares rose 999% in a year. Not good.", "fail", self.W)))
        self.assertTrue(any("quotation" in e for e in plain.problems('Fail. The filing says "not effective" here. Not good.', "fail", self.W)))
        self.assertTrue(any("verdict" in e for e in plain.problems("Pass. A fine business. Truly fine.", "fail", self.W)))
        stacked = "Fail. Equity, meaning owner money, fell, meaning it shrank. Not good at all."
        self.assertTrue(any("meaning" in e for e in plain.problems(stacked, "fail", self.W)))

    def test_tags(self):
        import plain
        self.assertEqual(plain.tag_problems("Printing shares, not profits."), [])
        self.assertTrue(plain.tag_problems("Bad."))
        self.assertTrue(plain.tag_problems("Diluted shares rose 160 percent"))
        self.assertTrue(plain.tag_problems("Fails step 1 badly"))


class Watchdog(unittest.TestCase):
    def test_last_slot(self):
        import datetime as dt, watchdog as w
        u = lambda t: dt.datetime.fromisoformat(t).replace(tzinfo=dt.timezone.utc)
        daily, weekly, arch = (w.WATCHED[k][1] for k in ("daily.yml", "weekly.yml", "archive.yml"))
        self.assertEqual(w.last_slot(daily, u("2026-12-14T12:00")), u("2026-12-11T21:45"))   # Monday noon: Friday's run
        self.assertEqual(w.last_slot(daily, u("2026-12-15T00:44")), u("2026-12-11T21:45"))   # inside the 3-hour grace
        self.assertEqual(w.last_slot(daily, u("2026-12-15T00:46")), u("2026-12-14T21:45"))
        self.assertEqual(w.last_slot(weekly, u("2026-12-14T18:00")), u("2026-12-14T14:15"))
        self.assertEqual(w.last_slot(weekly, u("2026-12-13T10:00")), u("2026-12-12T14:15"))   # it runs every day
        self.assertEqual(w.last_slot(arch, u("2027-01-01T10:00")), u("2027-01-01T06:00"))
        self.assertEqual(w.last_slot(arch, u("2027-01-01T08:00")), u("2026-12-01T06:00"))


class Lineage(unittest.TestCase):
    """Reviewer round 4: yearly Random reviews after mergers, spin-offs and re-buys."""
    def setUp(self):
        import random_review as rr
        self.rr = rr

    def evs(self, extra):
        base = [dict(type="draw", date="2026-01-05", id=x, ticker=x, name=x, seed={}, market_cap=5e10) for x in "AB"] + \
               [dict(type="buy", date="2026-01-06", portfolio="random", id="A", price=10.0)]
        return chain(base + extra)

    def test_merger_keeps_parent_date_and_its_review(self):
        evs = self.evs([dict(type="random_review", date="2027-01-06", id="A", seed="s", digest="2", result="hold", price=10.0),
                        dict(type="corporate", date="2027-03-01", id="A", action="stock_merger", new_id="N", new_ticker="N", ratio=1.0)])
        self.assertEqual(self.rr.due_now(evs, "2027-03-02"), [])                       # A's January review counts for N
        self.assertEqual(self.rr.due_now(evs, "2028-01-06"), [("N", dt.date(2028, 1, 6))])

    def test_spinoff_own_review_after_spin(self):
        evs = self.evs([dict(type="corporate", date="2026-06-01", id="A", action="spinoff", new_id="S", new_ticker="S", ratio=0.5, cost_share=0.2),
                        dict(type="random_review", date="2027-01-06", id="A", seed="s", digest="2", result="hold", price=10.0)])
        self.assertEqual(self.rr.due_now(evs, "2027-01-07"), [("S", dt.date(2027, 1, 6))])   # A's later review doesn't count for S

    def test_rebuy_starts_new_date(self):
        evs = self.evs([dict(type="random_review", date="2027-01-06", id="A", seed="s", digest="1", result="sell", price=10.0),
                        dict(type="draw", date="2027-05-03", id="A", ticker="A", name="A", seed={}, redraw=True),
                        dict(type="buy", date="2027-05-04", portfolio="random", id="A", price=12.0, kind="redraw")])
        self.assertEqual(self.rr.due_now(evs, "2028-01-10"), [])
        self.assertEqual(self.rr.due_now(evs, "2028-05-04"), [("A", dt.date(2028, 5, 4))])

    def test_engine_and_holdings_agree_on_opening_dates(self):
        import common
        evs = self.evs([dict(type="buy", date="2026-01-07", portfolio="random", id="B", price=10.0),
                        dict(type="corporate", date="2026-03-02", id="A", action="spinoff", new_id="S", new_ticker="S", ratio=0.5, cost_share=0.2),
                        dict(type="corporate", date="2026-04-01", id="A", action="stock_merger", new_id="B", new_ticker="B", ratio=1.0),
                        dict(type="corporate", date="2026-05-01", id="S", action="stock_merger", new_id="N", new_ticker="N", ratio=2.0),
                        dict(type="random_review", date="2027-01-07", id="B", seed="s", digest="1", result="sell", price=10.0),
                        dict(type="draw", date="2027-03-01", id="B", ticker="B", name="B", seed={}, redraw=True),
                        dict(type="buy", date="2027-03-02", portfolio="random", id="B", price=11.0, kind="redraw")])
        px = {x: {"2026-01-06": 10, "2027-06-30": 10} for x in "ABSN"}
        r = engine.run(evs, data(px), PARAMS, "2027-06-30")["portfolios"]["random"]
        eng = {p["id"]: p["opened"] for p in r["positions"] if not p["exit"]}
        self.assertEqual(eng, common.holdings(evs, "random"))
        self.assertEqual(eng, {"N": "2026-01-06", "B": "2027-03-02"})

    def test_spinoff_cost_split_and_mixed_deal(self):
        evs = self.evs([dict(type="corporate", date="2026-06-01", id="A", action="spinoff", new_id="S", new_ticker="S", ratio=0.5, cost_share=0.2),
                        dict(type="corporate", date="2026-07-01", id="A", action="stock_merger", new_id="N", new_ticker="N", ratio=1.0, cash_per_share=5.0, new_price=5.0)])
        r = engine.run(evs, data({x: {"2026-01-06": 10, "2026-12-31": 10} for x in "ASN"}), PARAMS, "2026-12-31")["portfolios"]["random"]
        pos = {p["id"]: p for p in r["positions"] if not p["exit"]}
        self.assertAlmostEqual(pos["S"]["invested"], 200.0, delta=0.5)          # 20% of the parent's $1,000
        self.assertAlmostEqual(pos["N"]["invested"], 400.0, delta=0.5)          # 80% left, half cash, half stock
        self.assertAlmostEqual(r["cash"], 1000 / 10.002 * 5, delta=1)           # the cash part went to Cash
        with self.assertRaises(ValueError):
            chain([dict(type="corporate", date="2026-06-01", id="A", action="spinoff", new_id="S", new_ticker="S", ratio=0.5)])
        with self.assertRaises(ValueError):
            chain([dict(type="corporate", date="2026-06-01", id="A", action="stock_merger", new_id="N", new_ticker="N", ratio=1.0, cash_per_share=5.0)])


class Deadlines(unittest.TestCase):
    def test_window_alerts(self):
        import deadlines
        evs = [dict(type="draw", id="A", ticker="AAA", name="A Co", date="2027-01-04"),
               dict(type="draw", id="B", ticker="BBB", name="B Co", date="2027-01-04"),
               dict(type="owner_decision", id="B", date="2027-01-20")]
        p = deadlines.pending(evs, "2027-01-30")
        self.assertEqual([x["id"] for x in p], ["A"]); self.assertEqual(p[0]["left"], 4)
        self.assertEqual(deadlines.pending(evs, "2027-02-10")[0]["left"], -7)


class Extras(unittest.TestCase):
    def test_staging_then_go_live(self):
        d = tempfile.mkdtemp(); os.makedirs(os.path.join(d, "events")); os.makedirs(os.path.join(d, "config"))
        json.dump({"mode": "staging"}, open(os.path.join(d, "config", "mode.json"), "w"))
        ledger.append(d, dict(type="note", date="2026-12-11", text="rehearsal"))
        self.assertTrue(os.path.exists(os.path.join(d, "events", "staging", "2026.jsonl")))
        self.assertFalse(os.path.exists(os.path.join(d, "events", "2026.jsonl")))
        json.dump({"mode": "live"}, open(os.path.join(d, "config", "mode.json"), "w"))
        self.assertEqual(ledger.load(d), [])          # the live record starts empty
        ledger.append(d, dict(type="note", date="2026-12-12", text="day one"))
        self.assertTrue(os.path.exists(os.path.join(d, "events", "2026.jsonl")))

    def test_sealed_year_refuses_entries(self):
        d = tempfile.mkdtemp(); os.makedirs(os.path.join(d, "events"))
        ledger.append(d, dict(type="note", date="2026-05-01", text="a"))
        ledger.append(d, dict(type="seal", date="2027-01-01", year=2026, head="x"))
        with self.assertRaises(SystemExit):
            ledger.append(d, dict(type="note", date="2026-12-31", text="late"))
        ledger.append(d, dict(type="note", date="2027-01-02", text="fine"))

    def test_style_catches_problems(self):
        import style
        errs = []
        style.check_text("x", "You will love this revolutionary pick. My rules say buy.", errs)
        kinds = " ".join(errs)
        self.assertIn("addresses the visitor", kinds)
        self.assertIn("hype word", kinds)
        self.assertIn("theirs, not mine", kinds)

    def test_stats_from_sample(self):
        import tri
        evs = [{k: v for k, v in e.items() if not k.startswith("_")} for e in ledger.load(ROOT, sample=True)]
        data = tri.load_data(True)
        res = engine.run(evs, data, PARAMS, "2026-12-09")
        s = tri.to_site(res, evs, True, "2026-12-09", "x", data)["stats"]
        self.assertEqual(s["decided"], sum(v["pass"] + v["fail"] for v in s["sectors"].values()))
        self.assertTrue(any(m["kind"] == "exit" for m in s["mistakes"]))   # the sample X2 sale is listed


if __name__ == "__main__":
    unittest.main()


class FilingReader(unittest.TestCase):
    """Proxy sections skip the table of contents; quotes find their printed page."""

    def test_proxy_skips_contents(self):
        import evidence
        toc = "CERTAIN RELATIONSHIPS AND RELATED PERSON TRANSACTIONS | \n 61 | \n Related Person Transactions | \n 61 | \n Other | \n 62 | \n"
        body = "\nCERTAIN RELATIONSHIPS AND RELATED PERSON TRANSACTIONS\nDuring 2025 the Company paid a director for consulting.\n"
        text = toc + "filler " * 200 + "as described under “Certain Relationships and Related Person Transactions.”\nMore. " + body
        old = evidence.filing_text
        evidence.filing_text = lambda c, f: text
        try:
            r = evidence.proxy_sections("1", {"filingDate": "2026-01-01"})
        finally:
            evidence.filing_text = old
        self.assertTrue(r["related_party"].startswith("CERTAIN RELATIONSHIPS AND RELATED PERSON TRANSACTIONS\nDuring 2025"))

    def test_page_of_quote_with_gaps(self):
        import plain, evidence
        html = ('<p>Intro</p><p style="text-align:center">12</p><div style="break-before:page"></div>'
                '<p>The Company had no revenues from mining operations during the fiscal years presented below.</p>'
                '<table><tr><td>1</td></tr></table><p>More text</p><p>13</p><hr style="page-break-after: always"/><p>Next</p>')
        text = evidence.to_text(html, pages=True)
        self.assertEqual(plain._page_of(text, "The Company had no revenues from mining operations... approximately $1,849 million"), 13)
        self.assertIsNone(plain._page_of(text, "words that are nowhere in this filing at all"))
        self.assertNotIn(evidence.PAGE_MARK, evidence.to_text(html))
        self.assertIsNone(plain._page_of(evidence.to_text(html), "The Company had no revenues from mining operations"))


class LongVersion(unittest.TestCase):
    """The long version: short bold points, one plain sentence each, no codes, short quotes only."""

    def test_checks(self):
        import plain
        w = "Fail. Method B: B1 no moat. Revenue 0; capex $1,849 million. Steps 1, 2 fail."
        good = [{"point": "No sales yet.", "detail": "The company sells nothing, and its one mine needs $1,849 million to build."},
                {"point": "No moat.", "detail": "Better funded rivals could copy the project once the rocks are known."},
                {"point": "A plan, not a business.", "detail": "The filing says \"These other companies may be better capitalized than us.\""}]
        self.assertEqual(plain.long_problems(good, w), [])
        bad = good[:2] + [{"point": "Codes", "detail": "Method B: B1 fails and Steps 1, 2 fail."}]
        self.assertTrue(any("jargon" in e for e in plain.long_problems(bad, w)))
        longq = good[:2] + [{"point": "Quote", "detail": "\"" + "word " * 15 + "\""}]
        self.assertTrue(any("quote" in e for e in plain.long_problems(longq, w)))
        self.assertTrue(plain.long_problems(good[:2], w))

    def test_no_machinery_or_filler(self):
        """House style: never write like this. No scripts, packs, field names, JSON, section
        numbers, restated verdicts or stubs like "Neither exists." in what a visitor reads."""
        import plain
        w = "Fewer than 5 years of history (section 1). years_of_history: 0. Owner earnings 2025 and 2026 negative."
        ok = {"point": "Two years of red ink", "detail": "Owner earnings exist only for 2025 and 2026, and both were below zero."}
        filler = {"point": "Another plain point", "detail": "There is nothing more to say about the price than this."}
        cases = [
            {"point": "Short history", "detail": "The script determines the company has fewer than 5 years of history (section 1)."},
            {"point": "History count", "detail": "The evidence pack shows years_of_history: 0 for this company today."},
            {"point": "Raw record", "detail": 'The record shows result: "fail" with missing: ["growth"] in the list today.'},
            {"point": "Neither exists", "detail": "Neither exists."},
            {"point": "The final word", "detail": "So the company fails on price, as the numbers above make clear."},
        ]
        for bad in cases:
            self.assertTrue(plain.long_problems([ok, filler, bad], w), bad)
        self.assertEqual(plain.long_problems([ok, filler, {"point": "Nothing to price", "detail": "With two short years of losses, there is no earning power to put a price on."}], w), [])

    def test_gaps(self):
        import plain
        self.assertEqual(plain.plain_gap("Insider trading (Form 4) data"), "Insider trading")
        self.assertEqual(plain.plain_gap("Prior shareholder letters for C1"), "Prior shareholder letters")
        self.assertTrue(plain.gap_problems(["Peer ROE data"], 1))
        self.assertEqual(plain.gap_problems(["Sales history", "How rivals price"], 2), [])


class FigureSources(unittest.TestCase):
    """Every figure keeps its own source. Each year's figure names the filing it
    was taken from (the latest filed on or before the judging date), with the statement's page."""

    def test_each_year_names_its_filing(self):
        import plain, evidence
        cik = "0000000001"
        row = lambda y, v, filed: dict(start=f"{y}-01-01", end=f"{y}-12-31", val=v, form="10-K", filed=filed)
        plain._FACTS[cik] = {"us-gaap": {"NetIncomeLoss": {"units": {"USD": [
            row(2023, -4, "2024-03-01"), row(2024, -5, "2025-03-01"), row(2025, -7, "2026-03-01"), row(2024, -6, "2026-03-01"),
            row(2026, -9, "2027-03-01")]}}}}
        fil = [dict(form="10-K", filingDate=d, accessionNumber=f"0001-{d[2:4]}-1", primaryDocument="a.htm") for d in ("2026-03-01", "2025-03-01", "2024-03-01")]
        find = lambda form, filed: next((f for f in fil if f["form"].startswith(form) and f["filingDate"] == filed), None)
        text = lambda f: "CONSOLIDATED STATEMENTS OF OPERATIONS ....... 40\nConsolidated Statements of Operations\nx\n52\n" + evidence.PAGE_MARK
        refs = plain.figure_sources(7, cik, {"as_of": "2026-12-11"}, find, text)
        self.assertEqual([r["label"] for r in refs], ["Annual report (10-K) filed 2026-03-01", "Annual report (10-K) filed 2024-03-01"])
        self.assertIn("2024 and 2025", refs[0]["where"])        # the restated 2024 comes from the later filing
        self.assertEqual(refs[0]["page"], 52)                    # the statement's page, not the contents line
        self.assertNotIn("2026", refs[0]["where"])               # filed after the judging date: never used
        plain._FACTS.pop(cik)


class DrawOnRequest(unittest.TestCase):
    """Draws happen whenever the owner has time, at most one a day, at least one a
    week. A request naming a future drand round goes on the record first; a retry completes it."""

    def test_open_request_and_limits(self):
        import draw, datetime as dt
        d = dt.date.today().isoformat()
        old = (dt.date.today() - dt.timedelta(days=3)).isoformat()
        req = dict(type="draw_request", seq=5, date=d, round=99, kind="owner", requested_at="x")
        self.assertEqual(draw.open_request([req]), req)
        self.assertIsNone(draw.open_request([req, dict(type="draw", seq=6, date=d, id="X")]))
        saved = draw.happened
        try:
            draw.happened = lambda: [dict(type="draw", seq=1, date=old, id="A")]
            self.assertIsNone(draw.request("weekly"))            # a draw 3 days ago meets the weekly minimum
            draw.happened, mode = (lambda: []), draw.staging
            try:
                draw.staging = lambda: True
                self.assertIsNone(draw.request("weekly"))        # a test record is never given a company by itself
            finally:
                draw.staging = mode
            draw.happened = lambda: [dict(type="draw", seq=1, date=d, id="A")]
            self.assertIsNone(draw.request("owner"))             # one a day at most
            draw.happened = lambda: [req]
            self.assertEqual(draw.request("owner"), req)         # an open request is completed, never replaced
        finally:
            draw.happened = saved

    def test_request_must_land_before_its_round(self):
        """A request that reached the record after its round was published (or
        whose arrival can't be shown) is voided in public, never quietly re-rolled."""
        import draw
        info = {"genesis_time": 1000, "period": 3}
        req = dict(round=101)                                # published at 1000 + 100*3 = 1300
        iso = lambda t: draw._iso(t)
        self.assertTrue(draw.check_in_time(req, info, iso(1290))[0])
        ok, rt, why = draw.check_in_time(req, info, iso(1300))
        self.assertFalse(ok); self.assertEqual(rt, 1300); self.assertIn("after its round", why)
        self.assertFalse(draw.check_in_time(req, info, None)[0])
        void = dict(type="draw_void", seq=6, date="2026-12-11", request_seq=5, reason=why)
        self.assertIsNone(draw.open_request([dict(type="draw_request", seq=5, round=101), void]))


class ForeignFilers(unittest.TestCase):
    """A 20-F or 40-F has no 10-K Items, so map its own parts to the same four
    kinds of text, skipping contents lines, instead of reporting them missing."""

    def test_20f_parts(self):
        import evidence
        t = ("Item 4. Information on the Company ..... 20\nItem 5. Operating and Financial Review ..... 40\n"
             "Item 3. Key Information\nD. Risk Factors\nOur mine may flood. " + "risk text. " * 50 +
             "\nItem 4. Information on the Company\nWe stream gold. " + "business. " * 80 + "\nItem 4A. Unresolved\nNone.\n"
             "Item 5. Operating and Financial Review and Prospects\nRevenue rose. " + "mda. " * 60 + "\nItem 6. Directors\n"
             "Item 15. Controls and Procedures\nEffective. " + "ctl. " * 20 + "\nItem 16. Reserved\n")
        r = evidence.foreign_sections("1", {"form": "20-F"}, t)
        self.assertTrue(r["1"].startswith("Item 4. Information on the Company\nWe stream"))
        self.assertTrue(r["1a"].startswith("D. Risk Factors"))
        self.assertTrue(r["7"].startswith("Item 5. Operating and Financial Review and Prospects"))   # not the contents line
        self.assertIn("Effective", r["9a"])
