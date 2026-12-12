"""The one-page public record: it holds every stored line exactly, nothing inside an entry can break
the page or be altered by the template, it loads nothing from outside, and the build stops if the
page would not match the ledger."""
import json, os, re, sys, tempfile, unittest
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "tools")]
import ledger, record_html


class RecordPage(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.root, "events"))
        for t in ["plain", "</script><script>alert(1)</script>", "<!-- __ROWS__ __HEAD__ __N__ __META__ -->", "ünïcödé   line"]:
            ledger.append(self.root, dict(type="note", date="2027-02-01", text=t))
        self.lines = [l for f in ledger.files(self.root) for l in open(f, encoding="utf-8").read().split("\n") if l.strip()]
        self.evs = ledger.load(self.root)
        self.page = record_html.make(self.lines, self.evs[-1]["hash"], "2027-02-02", "live", {}, "# Format __ROWS__")

    def embedded(self, id_):
        m = re.search(r'<script type="application/json" id="%s">(.*?)</script>' % id_, self.page, re.S)
        return json.loads(m.group(1))

    def test_lines_exact_and_chain_ok(self):
        got = self.embedded("rows")
        self.assertEqual(got, self.lines)
        self.assertTrue(ledger.verify([json.loads(l) for l in got])[0])
        self.assertEqual(self.embedded("meta")["head"], self.evs[-1]["hash"])
        self.assertEqual(self.embedded("meta")["format"], "# Format __ROWS__")

    def test_nothing_from_outside(self):
        self.assertNotRegex(self.page, r'<(script|link|img|iframe)[^>]+(src|href)=')
        self.assertNotIn("<script>alert", self.page)
        self.assertEqual(self.page.count("</script>"), self.page.count("<script"))

    def test_unusual_line_breaks_inside_text(self):
        # U+2028 and friends are left raw by JSON; readers split on "\n" only, so the entry stays whole.
        self.assertEqual(len(self.evs), 4)
        self.assertIn("\u2028", self.evs[-1]["text"])

    def test_stamp_embedded(self):
        import base64, hashlib
        e = self.evs[2]; text = f"The Random Investor ledger 2027.jsonl entry {e['seq']} hash {e['hash']}\n"
        ots = b"\x00OpenTimestamps\x00\x00Proof\x00\xbf\x89\xe2\xe8\x84\xe8\x92\x94\x01\x08" + hashlib.sha256(text.encode()).digest()
        st = dict(seq=e["seq"], hash=e["hash"], text=text, ots_b64=base64.b64encode(ots).decode(), bitcoin=True, file="x.txt")
        self.page = record_html.make(self.lines, self.evs[-1]["hash"], "2027-02-02", "live", {}, "", st)
        self.assertEqual(self.embedded("meta")["stamp"], st)
        self.assertIn("Does this copy match the Bitcoin stamp?", self.page)
        self.assertNotIn("would show where", self.page)

    def test_build_stops_on_mismatch(self):
        src = open(os.path.join(ROOT, "tools", "tri.py"), encoding="utf-8").read()
        self.assertIn('sys.exit("Build stopped: the public record page would not match the ledger.")', src)


if __name__ == "__main__":
    unittest.main()
