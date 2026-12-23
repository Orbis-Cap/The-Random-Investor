"""The live draw: the list is fetched and fixed with the request (before the random number), a failed
fetch makes no request (no quiet fallback to an old list), Finnhub stands in only when Nasdaq Trader
fails and the record says so, and a changed list file stops the draw."""
import hashlib, json, os, sys, tempfile, unittest
from unittest import mock
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "tools"), os.path.join(ROOT, "jobs")]
import common, universe, draw

HEAD_N = "Symbol|Security Name|Market Category|Test Issue|Financial Status|Round Lot Size|ETF|NextShares\n"
HEAD_O = "ACT Symbol|Security Name|Exchange|CQS Symbol|ETF|Round Lot Size|Test Issue|NASDAQ Symbol\n"


def nasdaq_files(k=3200):
    n = HEAD_N + "".join(f"{chr(65 + i // 676)}{chr(65 + i // 26 % 26)}{chr(65 + i % 26)}X|Alpha {i} Inc. - Common Stock|Q|N|N|100|N|N\n" for i in range(k)) + \
        "QQQ|Invesco QQQ Trust|G|N|N|100|Y|N\nFile Creation Time: 1212202609:31||||||\n"
    o = HEAD_O + "KO|Coca-Cola Company (The) Common Stock|N|KO|N|100|N|KO\nFile Creation Time: 1212202609:30||||||\n"
    return n.encode(), o.encode()


class LiveDraw(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.tmp, "config")); os.makedirs(os.path.join(self.tmp, "events", "staging"))
        json.dump({"mode": "staging"}, open(os.path.join(self.tmp, "config", "mode.json"), "w"))
        self.p = [mock.patch.object(m, "ROOT", self.tmp) for m in (common, universe, draw)]
        for x in self.p: x.start()
        os.environ.pop("FINNHUB_API_KEY", None)

    def tearDown(self):
        for x in self.p: x.stop()

    def fake_get(self, nasdaq_ok=True, finnhub=None):
        n, o = nasdaq_files()
        def get(url, headers=None, raw=False, timeout=60):
            if "nasdaqtrader" in url:
                if not nasdaq_ok: raise OSError("unreachable")
                return n if "nasdaqlisted" in url else o
            if "finnhub" in url:
                if finnhub is None: raise OSError("no finnhub")
                return json.dumps(finnhub).encode() if raw else finnhub
            if url.endswith("company_tickers.json"):
                return {}                     # no SEC records: every stock stays in, none counted as unchecked
            if url.endswith("/info"):
                return {"genesis_time": 1692803367, "period": 3, "hash": draw.DRAND, "public_key": "pk"}
            raise AssertionError(url)
        return get

    def test_request_fixes_the_live_list_first(self):
        with mock.patch.object(universe, "get", self.fake_get()), mock.patch.object(draw, "get", self.fake_get()):
            req = draw.request("owner")
        evs = common.events()
        u = evs[-2]
        self.assertEqual([e["type"] for e in evs], ["universe", "draw_request"])
        self.assertTrue(u["live"]); self.assertTrue(u["source"].startswith("Nasdaq Trader"))
        self.assertEqual(req["universe_seq"], u["seq"]); self.assertEqual(req["universe_sha256"], u["file_sha256"])
        body = open(os.path.join(self.tmp, u["file"])).read()
        self.assertEqual(hashlib.sha256(body.encode()).hexdigest(), u["file_sha256"])
        self.assertEqual(body.splitlines(), sorted(body.splitlines()), "sorted by symbol before indexing")
        self.assertNotIn("QQQ|", body, "same filters as before (no ETFs)")
        self.assertEqual(u["sources"]["nasdaqlisted.txt"]["created"], "2026-12-12 09:31 ET")
        self.assertEqual(u["sources"]["otherlisted.txt"]["sha256"], hashlib.sha256(nasdaq_files()[1]).hexdigest())
        kept = os.listdir(os.path.join(self.tmp, "data", "universe", "sources"))
        self.assertEqual(len(kept), 2)

    def test_no_list_no_request(self):
        with mock.patch.object(universe, "get", self.fake_get(nasdaq_ok=False)), mock.patch.object(draw, "get", self.fake_get(nasdaq_ok=False)):
            with self.assertRaises(RuntimeError):
                draw.request("owner")
        self.assertEqual(common.events(), [], "nothing recorded, and no old list used")

    def test_finnhub_stands_in_and_says_so(self):
        os.environ["FINNHUB_API_KEY"] = "k"
        rows = [dict(symbol=f"F{i:04d}".replace("0", "A").replace("1", "B").replace("2", "C").replace("3", "D").replace("4", "E")
                     .replace("5", "F").replace("6", "G").replace("7", "H").replace("8", "I").replace("9", "J"), description=f"Firm {i} Inc", type="Common Stock", mic="XNYS") for i in range(3100)]
        rows += [dict(symbol="OTCX", description="Pink Co", type="Common Stock", mic="OOTC"), dict(symbol="SPY", description="SPDR S&P 500 ETF", type="ETP", mic="ARCX")]
        g = self.fake_get(nasdaq_ok=False, finnhub=rows)
        with mock.patch.object(universe, "get", g), mock.patch.object(draw, "get", g):
            draw.request("owner")
        u = common.events()[0]
        self.assertIn("Finnhub", u["source"]); self.assertIn("Nasdaq Trader could not be reached", u["source"])
        body = open(os.path.join(self.tmp, u["file"])).read()
        self.assertNotIn("OTCX", body); self.assertNotIn("SPY", body)
        self.assertIn("finnhub-us-symbols.json", u["sources"])

    def test_changed_list_stops_the_draw(self):
        with mock.patch.object(universe, "get", self.fake_get()), mock.patch.object(draw, "get", self.fake_get()):
            draw.request("owner")
        u = common.events()[0]
        with open(os.path.join(self.tmp, u["file"]), "a") as f:
            f.write("ZZZZ|Slipped In\n")
        with self.assertRaises(SystemExit) as c:
            draw.main()
        self.assertIn("doesn't match its hash", str(c.exception))

    def test_created_stamp(self):
        self.assertEqual(universe.created("x\nFile Creation Time: 0102202715:05|||"), "2027-01-02 15:05 ET")
        self.assertIsNone(universe.created("nothing"))


if __name__ == "__main__":
    unittest.main()
