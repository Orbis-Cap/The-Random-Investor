"""Every file a visitor can download is saved with the right ending and a name holding the date and time of its version."""
import json, os, re, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "tools")]
import stamp, tri

SERVER = re.compile(json.load(open(os.path.join(ROOT, "vercel.json")))["headers"][-1]["has"][0]["value"].replace("(?<", "(?P<"))


def build(out, trades="a"):
    os.makedirs(os.path.join(out, "ledger"), exist_ok=True)
    for f in ["ledger/tri-record.html", "ledger.jsonl", "ledger/index.json", "ledger/2027.jsonl", "ledger/2027-02.jsonl", "site.json",
              "trades-random.csv", "values-random.csv", "trades-wc.csv", "values-wc.csv"]:
        open(os.path.join(out, f), "w").write(trades if f.startswith("trades") else "same")
    tri.write_download_names(out)
    s = open(os.path.join(out, "downloads.js")).read()
    return json.loads(s[s.index("{"):s.rindex("}") + 1])


def test_names_have_the_ending_and_the_time_and_the_server_accepts_them(tmp_path):
    names = build(str(tmp_path))
    assert len(names) == 10 and len(set(names.values())) == 10
    for f, n in names.items():
        assert os.path.splitext(n)[1] == os.path.splitext(f)[1]
        assert re.search(r"_\d{4}-\d\d-\d\d_\d{4}-UTC\.", n) and SERVER.fullmatch(n), n


def test_the_time_is_the_versions_not_the_rebuilds(tmp_path):
    out = str(tmp_path)
    build(out)
    f = os.path.join(out, "downloads.json")
    d = json.load(open(f))
    for x in d.values():
        x["made"] = "2020-01-02T03:04Z"   # a time long past, never today
    json.dump(d, open(f, "w"))
    names = build(out, trades="b")
    assert names["data/ledger/tri-record.html"] == "TRI-record_2020-01-02_0304-UTC.html"
    assert "2020-01-02" not in names["data/trades-wc.csv"]


def test_fixed_files_and_stamps():
    assert tri.save_name("stock-list", "2026-12-11", ".txt.gz") == "TRI-stock-list_2026-12-11.txt.gz"
    assert tri.save_name("site", "2026-12 (v2)", ".html") == "TRI-site_2026-12-v2.html"
    p = dict(seq=5, hash12="abc", block_time="2027-01-02T03:04:05Z", bitcoin=True)
    assert stamp.save_name(p) == "TRI-stamp_entry-5_abc_2027-01-02_0304-UTC.txt"
    assert stamp.save_name(dict(p, block_time=None, bitcoin=False)) == "TRI-stamp_entry-5_abc_waiting-for-Bitcoin.txt"
    assert SERVER.fullmatch(stamp.save_name(p) + ".ots")


def test_every_download_link_is_named():
    for page in ["verify.html", "ledger.html", "index.html"]:
        s = open(os.path.join(ROOT, "site", page), encoding="utf-8").read()
        assert s.index("data/downloads.js") < s.index("js/downloads.js")
    known = set(json.load(open(os.path.join(ROOT, "site", "data", "downloads.json"))))
    for page in ["verify.html", "ledger.html", "js/app.js"]:
        s = open(os.path.join(ROOT, "site", page), encoding="utf-8").read()
        for href in re.findall(r'<a [^>]*href="([^"$]+)" download>', s):
            assert href[len("data/"):] in known, (page, href)


def test_the_date_steps_put_the_proof_first():
    """opentimestamps.org makes a NEW stamp when the text file goes in first, so the steps must say proof first."""
    for f in ["site/verify.html", "tools/record_html.py"]:
        s = open(os.path.join(ROOT, f), encoding="utf-8").read()
        assert s.index("Save both files") < s.index("Put the proof in first") < s.index("Then put the text file") < s.index("attests existence as of")
