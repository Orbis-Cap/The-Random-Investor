"""Everything visitors can download (the served site and the monthly archive) must hold no keys, secret values,
emails, private comments, desk files or company-website documents (owner, 18 Dec). tools/public_check.py
also runs in the Vercel build and before the archive is packed; this keeps it honest."""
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
                 "carries ['ip_hash']", "company-website document", ".pdf file", "internal or secret file"]:
        assert want in found, want


def test_filings_quoted_in_research_may_name_emails(tmp_path):
    r = str(tmp_path)
    _write(r, "research/CIK1/2026-01-01-pack.json", '{"text": "Investor relations: ir@company.com"}')
    _write(r, "site/data/comments.js", "window.TRI_COMMENTS={};")
    assert public_check.scan(r, env={}) == []


def test_visitor_comments_cannot_block_deploys(tmp_path):
    r = str(tmp_path)
    rows = [{"id": "1", "name": "A", "body": "mail me at a@gmail.com, ghp_" + "B" * 36 + " comments/held/x", "at": "x"}]
    _write(r, "site/data/comments.js", "window.TRI_COMMENTS=" + json.dumps({"CIK1": rows}) + ";")
    assert public_check.scan(r, env={}) == []
    assert public_check.scan(r, env={"DESK_KEY": "B" * 36})            # a real secret value still stops it
