"""After RESET, the old test record's Bitcoin stamps are set aside (kept, never shown), so a new entry with
the same seq can't trip the build's stamp check on the one-page record."""
import argparse, hashlib, json, os, sys, tempfile, unittest
from unittest import mock
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "tools")]
import ledger, stamp, tri


class ResetStamps(unittest.TestCase):
    def test_reset_then_same_seq(self):
        root = tempfile.mkdtemp()
        os.makedirs(os.path.join(root, "config")); os.makedirs(os.path.join(root, "events", "staging"))
        json.dump({"mode": "staging"}, open(os.path.join(root, "config", "mode.json"), "w"))
        old = [ledger.append(root, dict(type="note", date="2027-01-04", text=t)) for t in ("a", "b")]
        tdir = os.path.join(root, "proofs", "test-run"); os.makedirs(tdir)
        base = os.path.join(tdir, f"2027-{1:06d}-{old[1]['hash'][:12]}.txt")
        open(base, "w").write(f"The Random Investor ledger 2027.jsonl entry 1 hash {old[1]['hash']}\n")
        open(base + ".ots", "wb").write(b"\x00OpenTimestamps\x00\x00Proof\x00\xbf\x89\xe2\xe8\x84\xe8\x92\x94\x01\x08" + hashlib.sha256(open(base, "rb").read()).digest())
        with mock.patch.object(stamp, "PDIR", os.path.join(root, "proofs")), mock.patch.object(tri, "ROOT", root):
            self.assertEqual(len(stamp.status(test=True)), 1)
            tri.cmd_reset_staging(argparse.Namespace(confirm="RESET"))
            new = [ledger.append(root, dict(type="note", date="2027-01-05", text=t)) for t in ("c", "d")]
            self.assertNotEqual(new[1]["hash"], old[1]["hash"])
            self.assertEqual(stamp.status(test=True), [])          # nothing old is shown or checked against the new seq 1
            kept = [d for d in os.listdir(tdir) if d.startswith("before-reset-")]
            self.assertEqual(len(kept), 1)
            self.assertEqual(sorted(os.listdir(os.path.join(tdir, kept[0]))), sorted([os.path.basename(base), os.path.basename(base) + ".ots"]))


if __name__ == "__main__":
    unittest.main()
