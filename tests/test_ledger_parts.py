"""The record scales without limit: a year past the size limit carries on in numbered parts, files are
read in chain order, an entry is never written into an earlier file than the newest, the year's head is
found across parts, and attached files are checked against their fingerprints."""
import hashlib, json, os, sys, tempfile, unittest
from unittest import mock
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "tools")]
import ledger


class Parts(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.root, "events"))

    def add(self, date, text="x"):
        return ledger.append(self.root, dict(type="note", date=date, text=text))

    def test_parts_and_order(self):
        with mock.patch.object(ledger, "PART_BYTES", 600):
            for i in range(12):
                self.add("2027-03-01", "a fairly long note so the file grows " * 2 + str(i))
            self.add("2028-01-02")
        names = [os.path.basename(f) for f in ledger.files(self.root)]
        self.assertEqual(names[0], "2027.jsonl"); self.assertIn("2027-p002.jsonl", names); self.assertEqual(names[-1], "2028.jsonl")
        self.assertEqual(names, sorted(names, key=lambda n: ledger.log_key(n)))
        ok, probs, head = ledger.verify(ledger.load(self.root))
        self.assertTrue(ok, probs[:3])
        self.assertEqual(len(ledger.load(self.root)), 13)
        self.assertEqual(ledger.year_head(self.root, 2027), ledger.load(self.root)[11]["hash"])

    def test_never_into_an_earlier_file(self):
        self.add("2028-01-02")
        e = ledger.append(self.root, dict(type="correction", date="2027-12-31", target_seq=0, reason="a late fix, dated last year"))
        self.assertEqual([os.path.basename(f) for f in ledger.files(self.root)], ["2028.jsonl"])
        self.assertTrue(ledger.verify(ledger.load(self.root))[0])

    def test_names(self):
        self.assertEqual(ledger.log_key("events/2031-p010.jsonl"), (2031, 10))
        self.assertEqual(ledger.log_key("2031.jsonl"), (2031, 1))
        self.assertIsNone(ledger.log_key("sample.jsonl")); self.assertIsNone(ledger.log_key("2031-10.jsonl"))

    def test_attachments(self):
        p = os.path.join(self.root, "memo.json"); open(p, "w").write("{}")
        h = hashlib.sha256(b"{}").hexdigest()
        self.assertEqual(ledger.attachments(self.root, [dict(seq=0, file="memo.json", file_sha256=h)]), (1, []))
        open(p, "w").write('{"x":1}')
        n, bad = ledger.attachments(self.root, [dict(seq=0, file="memo.json", file_sha256=h)])
        self.assertIn("no longer matches", bad[0])
        self.assertIn("missing", ledger.attachments(self.root, [dict(seq=3, file="gone.txt", file_sha256=h)])[1][0])


if __name__ == "__main__":
    unittest.main()
