"""A research run that builds a pack (the Tiingo price history) never sleeps on Tiingo's hourly limit: it raises TiingoLimit so the run saves
what it has and stops (a waiting runner is billed by the minute)."""
import os, sys, tempfile, unittest
from unittest import mock
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "jobs")]
import evidence


class Stop(unittest.TestCase):
    def test_raises_instead_of_sleeping(self):
        def boom(*a, **k): raise RuntimeError("HTTP Error 429: Too Many Requests")
        with mock.patch.dict(os.environ, {"TRI_TIINGO_STOP": "1", "PRICE_API_KEY": "x"}), \
             mock.patch.object(evidence, "get", boom), mock.patch.object(evidence, "TCACHE", tempfile.mkdtemp()), \
             mock.patch.object(evidence.time, "sleep", side_effect=AssertionError("slept")):
            evidence._hist.clear()
            with self.assertRaises(evidence.TiingoLimit):
                evidence.close_price("ZZZZ", "2020-01-02")


if __name__ == "__main__":
    unittest.main()
