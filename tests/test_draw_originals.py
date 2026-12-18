"""The exchange's original files behind a draw's list are served by the site (the repo is private),
listed in draw.js with their fingerprints from the record."""
import gzip, hashlib, json, os, sys, tempfile, unittest
from unittest import mock
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "tools")]
import tri


class Originals(unittest.TestCase):
    def test_served_with_fingerprint(self):
        root, out = tempfile.mkdtemp(), tempfile.mkdtemp()
        os.makedirs(os.path.join(root, "data", "universe", "sources"))
        raw = b"Symbol|Security Name\nAAA|Aaa Inc\n"
        h = hashlib.sha256(raw).hexdigest()
        open(os.path.join(root, "data", "universe", "sources", f"{h[:16]}-nasdaqlisted.txt.gz"), "wb").write(gzip.compress(raw, mtime=0))
        body = "AAA|Aaa Inc\n"; open(os.path.join(root, "data", "universe", "x.txt"), "w").write(body)
        evs = [dict(seq=0, type="universe", date="2027-01-04", file="data/universe/x.txt", file_sha256=hashlib.sha256(body.encode()).hexdigest(), count=1,
                    source="nasdaqtrader", sources={"nasdaqlisted.txt": dict(sha256=h, bytes=len(raw), kept_as=f"draw-sources/{h[:16]}-nasdaqlisted.txt.gz")}),
               dict(seq=1, type="draw_request", date="2027-01-04", requested_at="2027-01-04T14:15:00Z", round=5, universe_seq=0)]
        with mock.patch.object(tri, "ROOT", root):
            tri.write_draw(evs, out, False)

        txt = open(os.path.join(out, "draw.js")).read()
        self.assertIn(f"data/universe/sources/{h[:16]}-nasdaqlisted.txt.gz", txt)
        self.assertIn(h, txt)
        self.assertEqual(gzip.decompress(open(os.path.join(out, "universe", "sources", f"{h[:16]}-nasdaqlisted.txt.gz"), "rb").read()), raw)


if __name__ == "__main__":
    unittest.main()
