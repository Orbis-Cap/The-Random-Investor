import json, os, sys, tempfile, unittest
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "tools"), os.path.join(ROOT, "jobs")]
import importlib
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

    def test_draw_is_reproducible(self):
        import draw
        syms = [["AAA", "A"], ["BBB", "B"], ["CCC", "C"]]
        self.assertEqual(draw.pick("r", "2027-01-04", "u", syms), draw.pick("r", "2027-01-04", "u", syms))

    def test_universe_filter(self):
        import universe
        n = "Symbol|Security Name|Market Category|Test Issue|Financial Status|Round Lot Size|ETF|NextShares\nAAPL|Apple Inc. - Common Stock|Q|N|N|100|N|N\nQQQ|Invesco QQQ Trust|G|N|N|100|Y|N\nABCDW|ABC Corp - Warrants|G|N|N|100|N|N\nZZZT|Test|G|Y|N|100|N|N\nFile Creation Time: x"
        o = "ACT Symbol|Security Name|Exchange|CQS Symbol|ETF|Round Lot Size|Test Issue|NASDAQ Symbol\nKO|Coca-Cola Company (The) Common Stock|N|KO|N|100|N|KO\nBABA|Alibaba Group American Depositary Shares|N|BABA|N|100|N|BABA"
        self.assertEqual(list(universe.parse(n, o)), ["AAPL", "KO"])


class Blinding(unittest.TestCase):
    def test_pack_hides_name_ticker_price(self):
        sys.path.insert(0, os.path.join(ROOT, "jobs"))
        import research
        pack = dict(company=dict(cik="0000320193", name="Apple Inc.", ticker="AAPL", sic="3571", sic_description="Electronic Computers"),
                    as_of="2016-05-16", price=90.5, metrics=dict(roe_avg=.3), series=dict(revenue={"2015": 1}),
                    peer_set=dict(members=[dict(cik="1", name="Dell Technologies", revenue=5)]),
                    test7=dict(conservative_value_per_share=120, price=90.5, margin_of_safety=.25, rule="r", result="pass"),
                    filings=[dict(doc="10-K", date="2015-10-28", accession="x", url="https://www.sec.gov/Archives/edgar/data/320193/x/")],
                    note="Apple figures from SEC XBRL", text="Line one\nApple said\nAppleCare grew")
        b = research.blind(pack); t = json.dumps(b)
        for bad in ("Apple", "AAPL", "Dell", "90.5", "320193", "conservative_value"):
            self.assertNotIn(bad, t)
        self.assertEqual(b["test7"]["result"], "pass"); self.assertEqual(b["company"]["label"], "the Company")
        self.assertIn("roe_avg", t)


class Evidence(unittest.TestCase):
    def facts(self):
        def d(y, v, filed, fy_end="09-30"):
            return dict(start=f"{y - 1}-10-01", end=f"{y}-{fy_end}", val=v, form="10-K", filed=filed, fy=y, fp="FY")
        rev = [d(2013, 100, "2013-11-01"), d(2014, 110, "2014-11-01"), d(2013, 95, "2014-11-01"),   # 2013 restated later: keep 100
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
        self.assertEqual(h["revenue"], {2013: 100, 2014: 110, 2015: 120, 2016: 130})
        self.assertEqual(h["diluted_shares"][2014], 70)            # split-restated
        self.assertEqual(h["owner_earnings"][2016], 23 + 3 - 5)
        self.assertEqual(h["debt"][2016], 0)                        # no debt reported anywhere
        m = evidence.metrics(h)
        self.assertEqual(m["years_of_history"], 4); self.assertTrue(m["net_cash"])
        self.assertIsNone(m["diluted_share_change_3y"])           # needs 4 years

    def test_value_and_sections(self):
        import evidence
        v = evidence.value_per_share(100, 0.0, 0.05, 10)
        self.assertAlmostEqual(v, 200.0, places=6)                 # no growth: perpetuity 100/0.05/10
        doc = "Table of contents Item 1. Business 3 Item 1A. Risk Factors 9\n" + "Item 1. Business\n" + "We sell widgets. " * 50 + \
              "\nItem 1A. Risk Factors\n" + "Risky. " * 40 + "\nItem 1B. Unresolved Staff Comments\nNone."
        self.assertTrue(evidence.section(doc, "1").startswith("Item 1. Business\nWe sell"))
        self.assertIn("Risky.", evidence.section(doc, "1a"))
        self.assertEqual(evidence.to_text("<p>A&amp;B</p><p>C</p>"), "A&B\nC")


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
