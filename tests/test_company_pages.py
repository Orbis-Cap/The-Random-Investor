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


OWN = dict(decision="pass", date="2027-01-10")
ALL = {k: ["pass", ""] for k, _ in cp.TESTS}


def test_the_newest_word_comes_first():
    held = pick("CIK0000000001", "ABC", decision="pass", owner=OWN, criteria=ALL, held=dict(random=True, wc=True))
    assert cp.standing(held) is None and "It met all seven" in cp.summary(held, False)
    ai = dict(held, ai_review=dict(date="2028-02-01", result="fail", tests=dict(moat="fail", management="pass")))
    text = cp.page(ai, "abc", "https://x.example", False)
    assert "(ABC): Pass, but the latest AI review says Sell" in text
    assert cp.summary(ai, False).startswith("The latest AI review, on Feb 1, 2028, says Sell, because of durable advantage.")
    sold = dict(ai, held=dict(random=True, wc=False), exit=dict(date="2028-03-01", rule="X4", price=2))
    assert cp.standing(sold)["word"] == "Sold" and cp.summary(sold, False).startswith("I sold it from the Warren–Charlie Portfolio on Mar 1, 2028 because the balance sheet")
    assert cp.standing(dict(held, held=dict(wc=False), exit=dict(date="2028-03-01", rule="RW2")))["word"] == "Closed"
    again = dict(sold, redraws=[dict(date="2028-04-01", decision="pending", entry=None)], first_decision="pass", decision="pending")
    assert cp.standing(again) is None and "My decision on the earlier draw was Pass" in cp.summary(again, False)


def test_every_draw_and_a_tiny_price_are_shown():
    p = pick("CIK0000000001", "ABC", entry=dict(price=0.0712, asOf="2027-01-05 close"), first_decision="fail",
             redraws=[dict(date="2027-06-01", decision="pending", entry=dict(price=3.5, asOf="2027-06-02 close")), dict(date="2027-09-01", decision="pending", entry=None)])
    text = cp.page(p, "abc", "https://x.example", False)
    for want in ("$0.0712", "$3.50", "Jun 1, 2027", "Sep 1, 2027", "waiting for the first close"):
        assert want in text


def test_draws_pair_with_their_own_buys_and_decisions():
    import tri
    draws = [dict(id="A", seq=1, date="2027-01-04"), dict(id="A", seq=9, date="2027-06-01"), dict(id="A", seq=12, date="2027-09-01")]
    buys = [dict(id="A", side="buy", kind=k, date=d, price=x) for k, d, x in (("entry", "2027-01-05", 1), ("redraw", "2027-06-02", 2))]
    assert [b and b["price"] for _, b in tri.draw_buys(draws, buys)] == [1, 2, None]
    evs = [dict(type="owner_decision", id="A", seq=4, decision="fail", date="2027-01-06"), dict(type="owner_decision", id="A", seq=10, decision="pass", date="2027-06-03")]
    assert tri.draw_decisions(draws, evs, "pending") == ["fail", "pass", "pending"]


def test_my_calls_at_a_review_show_beside_the_ais_newest():
    import tri
    rv = lambda d, **x: dict(type="review", id="A", date=d, **x)
    evs = [rv("2026-01-01", tests=dict(moat="fail")), dict(type="owner_decision", id="A", date="2027-01-10"), rv("2027-02-01", tests=dict(moat="pass", predict="fail"), test_notes=dict(moat="Strong.")),
           rv("2027-03-01"), dict(rv("2027-03-02", tests=dict(moat="fail")), id="B"), rv("2027-04-01", tests=dict(moat="fail"))]
    calls = tri.review_calls(evs, "A")      # the newest call on each test since my decision, each with its own note only
    assert calls == dict(moat=dict(result="fail", date="2027-04-01"), predict=dict(result="fail", date="2027-02-01"))
    assert tri.review_calls(evs[:2], "A") == {}
    p = pick("CIK0000000001", "ABC", decision="pass", owner=OWN, criteria=ALL, held=dict(wc=True), my_calls=dict(predict=dict(result="fail", date="2027-02-01", note="I can't <see> it.")),
             ai_review=dict(date="2027-01-20", result="pass", tests=dict(predict="pass", moat="pass")))
    text = cp.page(p, "abc", "https://x.example", False)
    assert "My call at my review on Feb 1, 2027. I can&#x27;t &lt;see&gt; it." in text or "My call at my review on Feb 1, 2027. I can't &lt;see&gt; it." in text
    assert text.count('chip fail') == 1 and "(the AI said Pass)" in text


def test_the_record_checks_my_calls_at_a_review():
    import ledger
    ev = dict(type="review", portfolio="wc", id="CIK0000000001", date="2027-02-01", kind="annual", result="hold", topup_max=0)
    bad = lambda **x: [e for e in ledger.validate(dict(ev, **x)) if "test" in e]
    assert not bad() and not bad(tests=dict(moat="pass", predict="fail"), test_notes=dict(predict="Hard to say."))
    assert bad(tests=dict(luck="pass")) and bad(tests=dict(moat="maybe")) and bad(tests=dict(moat=["pass"])) and bad(tests=dict(moat="pass"), test_notes=dict(predict="x")) and bad(tests=dict(moat="fail"), topup_max=5)
