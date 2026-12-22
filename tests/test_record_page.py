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
        self.page = record_html.make(self.lines, self.evs[-1]["hash"], "2027-02-02", "live", {}, "# Format\n\nKept __ROWS__ whole.\n")

    def embedded(self, id_):
        m = re.search(r'<script type="application/json" id="%s">(.*?)</script>' % id_, self.page, re.S)
        return json.loads(m.group(1))

    def test_lines_exact_and_chain_ok(self):
        got = self.embedded("rows")
        self.assertEqual(got, self.lines)
        self.assertTrue(ledger.verify([json.loads(l) for l in got])[0])
        self.assertEqual(self.embedded("meta")["head"], self.evs[-1]["hash"])
        self.assertIn("<p>Kept __ROWS__ whole.</p>", self.page)      # the format text is never filled in either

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

    def test_the_test_run_is_named_only_while_it_lasts(self):
        words = r"(?i)test (run|record)|go.?live|staging|rehears"
        fmt = open(os.path.join(ROOT, "events", "FORMAT.md"), encoding="utf-8").read()
        for mode, found in (("live", False), ("staging", True)):
            page = record_html.make(self.lines, self.evs[-1]["hash"], "2027-02-02", mode, {}, fmt)
            self.assertEqual(bool(re.search(words, page)), found, mode)
        self.assertNotRegex(record_html.format_page(fmt), words)

    def test_build_stops_on_mismatch(self):
        src = open(os.path.join(ROOT, "tools", "tri.py"), encoding="utf-8").read()
        self.assertIn('sys.exit("Build stopped: the public record page would not match the ledger.")', src)


class HowItIsKept(unittest.TestCase):
    """events/FORMAT.md is shown as a laid-out page, never as raw marks, and what it says is true."""
    text = open(os.path.join(ROOT, "events", "FORMAT.md"), encoding="utf-8").read()

    def test_no_raw_marks_and_nothing_lost(self):
        import html
        title, body = record_html.format_html(self.text)
        self.assertEqual(title, "How the record is kept")
        plain = html.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"<pre>.*?</pre>", " ", body, flags=re.S)))
        self.assertNotRegex(plain, r"[`#|]|\*\*|^- ")
        said = " ".join(re.findall(r"\w+", html.unescape(re.sub(r"<[^>]+>", " ", body))))
        for w in set(re.findall(r"\w{3,}", self.text)) - {"python"}:
            self.assertIn(w, said + title)
        self.assertEqual(body.count("<details>"), body.count("</details>"))
        self.assertLess(body.index("Nothing is erased"), body.index("<details>"))   # the plain words come first, outside the fold

    def test_an_unknown_mark_stops_the_build(self):
        for bad in ("See [this](x)", "a **bold", "a ` tick"):
            self.assertRaises(ValueError, record_html.format_html, bad)

    def test_every_kind_and_its_fields_are_listed(self):
        rows = {m[1]: re.findall(r"`(\w+)`", m[2]) for m in re.finditer(r"^\| `(\w+)` \| [^|]+ \| (`[^|]+) \|$", self.text, re.M)}
        self.assertEqual(rows, ledger.REQUIRED)

    def test_every_figure_a_correction_can_change_is_listed(self):
        table = self.text.split("| Figure | What it is |")[1].split("\n\n")[0]
        self.assertEqual(set(re.findall(r"^\| `(\w+)`", table, re.M)), set().union(*ledger.REPLACEABLE.values()))

    def test_the_printed_check_works(self):
        import subprocess
        d = tempfile.mkdtemp(); os.makedirs(os.path.join(d, "events"))
        for t in ("one", "zwei ü\u2028", "three"):
            ledger.append(d, dict(type="note", date="2027-02-01", text=t))
        prog = os.path.join(d, "check.py")
        open(prog, "w", encoding="utf-8").write(re.search(r"```python\n(.*?)```", self.text, re.S)[1])
        f = ledger.files(d)[0]
        run = lambda: subprocess.run([sys.executable, prog, f], capture_output=True, text=True)
        self.assertIn("3 entries check out. Newest fingerprint: " + ledger.load(d)[-1]["hash"], run().stdout)
        s = open(f, encoding="utf-8").read()
        open(f, "w", encoding="utf-8").write(s.replace("zwei", "drei"))
        self.assertIn("Entry 1 does not check out", run().stderr)


if __name__ == "__main__":
    unittest.main()


def test_every_entry_reads_as_plain_words():
    import pathlib, subprocess
    root = pathlib.Path(__file__).resolve().parent.parent
    lines = b"".join(p.read_bytes() for p in sorted(root.glob("events/**/*.jsonl")))
    r = subprocess.run(["node", str(root / "tests/entry_words.mjs")], input=lines, capture_output=True, timeout=120)
    assert r.returncode == 0, r.stderr.decode()[-800:]
