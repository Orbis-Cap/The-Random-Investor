"""Everything visitors can download (the served site and the monthly archive) must hold no keys, secret values,
emails, private comments, desk files or company-website documents. tools/public_check.py
also runs in the Vercel build and before the archive is packed; this keeps it honest."""
import gzip
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))
import public_check  # noqa: E402


def test_repository_public_files_are_clean():
    assert public_check.scan(env={}) == []


def _write(root, rel, text):
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, "w", encoding="utf-8").write(text)


def test_planted_problems_are_caught(tmp_path):
    r = str(tmp_path)
    _write(r, "site/index.html", "<p>ok</p>")
    _write(r, "site/js/a.js", 'const t = "ghp_' + "A" * 36 + '";')
    _write(r, "site/data/x.json", '{"note": "write to someone@gmail.com", "p": "/s3cr3t-desk-path"}')
    _write(r, "site/data/y.js", 'fetch("comments/held/CIK1.jsonl"); x = {"sealed": "..."}')
    _write(r, "site/data/comments.js", 'window.TRI_COMMENTS=' + json.dumps({"CIK1": [{"id": "1", "name": "A", "body": "hi there you", "at": "x", "ip_hash": "abc"}]}) + ";")
    _write(r, "research/CIK1/web/abc.txt", "circular text")
    _write(r, "data/report.pdf", "%PDF")
    _write(r, "data/HANDOVER.md", "notes")
    found = "\n".join(public_check.scan(r, env={"ADMIN_PATH": "/s3cr3t-desk-path"}))
    for want in ["GitHub token", "secret ADMIN_PATH", "email address", "held comments path", "sealed private row",
                 "comments don't belong", "company-website document", ".pdf file", "internal or secret file"]:
        assert want in found, want


def test_zipped_lists_pictures_and_prices_are_searched(tmp_path):
    r = str(tmp_path)
    _write(r, "data/prices/CIK1.csv", "date,close\n2026-01-01,sk-or-v1-" + "a" * 40)
    os.makedirs(os.path.join(r, "site/img")); os.makedirs(os.path.join(r, "site/data"))
    open(os.path.join(r, "site/data/list.txt.gz"), "wb").write(gzip.compress(b"AAPL\nme@gmail.com\n"))
    open(os.path.join(r, "site/img/a.jpg"), "wb").write(b"\xff\xd8\xff\xe1\x00\x20Exif\0\0GPS")
    open(os.path.join(r, "site/img/b.webp"), "wb").write(b"RIFF\0\0\0\0WEBPVP8 a@b.cd ghp_" + b"C" * 36)
    open(os.path.join(r, "site/data/broken.gz"), "wb").write(b"not a zip")
    found = public_check.scan(r, env={})
    text = "\n".join(found)
    for want in ["CIK1.csv: OpenRouter", "list.txt.gz: email address", "a.jpg: the picture carries camera", "b.webp: GitHub token", "broken.gz: couldn't be read"]:
        assert want in text, want
    assert len(found) == 5 and "aaaa" not in text and "CCCC" not in text   # the value itself is never printed


def test_filings_quoted_in_research_may_name_emails(tmp_path):
    r = str(tmp_path)
    _write(r, "research/CIK1/2026-01-01-pack.json", '{"text": "Investor relations: ir@company.com"}')
    assert public_check.scan(r, env={}) == []


def test_visitor_comments_stay_out_of_the_public_files(tmp_path):
    # A comment the owner removes must not live on in the public history or the monthly copies
    r = str(tmp_path)
    _write(r, "site/index.html", "<p>ok</p>")
    assert public_check.scan(r, env={}) == []
    _write(r, "site/data/comments.js", "window.TRI_COMMENTS={};")
    assert len(public_check.scan(r, env={})) == 1
    root = os.path.join(os.path.dirname(__file__), "..")
    assert not os.path.exists(os.path.join(root, "site", "data", "comments.js"))
    for f in ("tools/tri.py", "site/index.html", "site/js/app.js"):
        assert "TRI_COMMENTS" not in open(os.path.join(root, f), encoding="utf-8").read(), f


def test_working_branches_use_none_of_the_days_deploys():
    """Vercel's free plan allows 100 deploys a day, and a skipped one counts too. On 22 Dec 2026 previews of working branches
    used them up and the live site stopped updating, so only main deploys; the tests build the site for every change anyway."""
    import json
    on = json.load(open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "vercel.json"), encoding="utf-8"))["git"]["deploymentEnabled"]
    assert on["claude/*"] is False and on["comments"] is False
    assert "main" not in on and not any(k.startswith("*") for k in on)
