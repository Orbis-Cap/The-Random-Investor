"""One page per company, made by the build: addresses that never change hands, safe text, and no search listing during the test run."""
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import company_pages as cp  # noqa: E402


def draw(seq, cid, ticker, kind="draw"):
    return dict(seq=seq, type=kind, id=cid, ticker=ticker)


def pick(cid, ticker, **more):
    return dict(dict(id=cid, ticker=ticker, name="Acme <b>& Sons", date="2027-01-04", decision="pending", criteria={}, history=[],
                     entry=dict(price=None, asOf=""), held={}), **more)


def test_an_address_never_changes_hands():
    evs = [draw(1, "CIK0000000001", "ABC"), draw(2, "CIK0000000001", "XYZ", "ticker_change"),
           draw(3, "CIK0000000002", "ABC"), draw(4, "CIK0000000003", "BRK.B"), draw(5, "CIK0000000004", "NEW", "ticker_change")]
    before = cp.addresses(evs[:1])
    after = cp.addresses(evs)
    assert before["CIK0000000001"] == ["abc"] and after["CIK0000000001"] == ["abc", "xyz"]
    assert after["CIK0000000002"] == ["abc-2"] and after["CIK0000000003"] == ["brk-b"]
    assert "CIK0000000004" not in after


def test_a_new_pick_gets_its_page_and_live_pages_are_listed(tmp_path):
    evs = [draw(1, "CIK0000000001", "ABC"), draw(2, "CIK0000000001", "XYZ", "ticker_change")]
    site = dict(picks=[pick("CIK0000000001", "XYZ")])
    out = tmp_path / "company"
    assert cp.write(site, evs, str(out), "https://x.example", False) == 2
    text = (out / "abc.html").read_text()
    assert 'canonical" href="https://x.example/company/abc"' in text and text == (out / "xyz.html").read_text()
    assert "noindex" not in text and "Acme &lt;b&gt;&amp; Sons" in text and "<b>&" not in text
    assert "https://x.example/company/abc<" in (out / "sitemap.xml").read_text() and site["picks"][0]["page"] == "abc"
    evs.append(draw(3, "CIK0000000002", "NEW"))
    site["picks"].append(pick("CIK0000000002", "NEW", decision="fail", criteria={"moat": ["fail", "No moat."], "balance": ["pass", ""]}))
    cp.write(site, evs, str(out), "https://x.example", False)
    assert "It failed Buffett and Munger’s test on durable advantage." in (out / "new.html").read_text()


def test_test_run_pages_stay_out_of_search_engines(tmp_path):
    out = tmp_path / "company"
    cp.write(dict(picks=[pick("CIK0000000001", "ABC")]), [draw(1, "CIK0000000001", "ABC")], str(out), "https://x.example", True)
    assert 'name="robots" content="noindex"' in (out / "abc.html").read_text() and "Test run, not a real verdict" in (out / "abc.html").read_text()
    assert "/company/" not in re.sub(r"<urlset[^>]*>", "", (out / "sitemap.xml").read_text())
