"""Critic faults 69, 72, 86, 87 and 88 (23 Dec 2026)."""
import json, os, re, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "jobs"), os.path.join(ROOT, "tools")]
import plain, models  # noqa: E402


def test_tidy_up_never_changes_a_figure():   # 72 and 88
    for t in ("4.25% senior notes due 2030", "0.04% of sales", "a loss of 0.375 per share", "a dividend of $0.375",
              "gross margin rose 2.61 percentage points", "a 5.875% coupon"):
        assert plain.reader_tidy(t) == t, t
        assert plain.lay_words(t).lower() == t.lower(), t
    assert plain.lay_words("Cover was 0.423 times") == "Cover was 0.42 times"
    assert plain.lay_words("a loss of 0.375 per share") == "A loss of 0.375 per share"
    assert plain.reader_tidy("margin 85.54% and 85.55%") == "margin 85.5% and 85.6%"   # half up, never to even
    assert plain.lay_words("returns of 0.3873 on assets") == "Returns of 38.7% on assets"


def test_tests_never_overwrite_the_saved_ai_list(monkeypatch, tmp_path):   # 69
    f = os.path.join(ROOT, "research", "models-in-use.json")
    before = open(f).read()
    for k in ("GEMINI_API_KEY", "OPENROUTER_API_KEY", "GROQ_API_KEY", "TRI_MODELS"):
        monkeypatch.delenv(k, raising=False)
    info = models.choose()
    assert open(f).read() == before
    assert len(info["chain"]) > 1, "with no keys the saved list stands"
    assert len(json.loads(before)["chain"]) >= 5


def test_a_much_larger_model_ranks_above_a_small_famous_one():   # 87
    big, small = dict(id="nvidia/nemotron-3-ultra-550b-a55b:free"), dict(id="google/gemma-4-31b-it:free")
    assert models.score_openrouter(big) > models.score_openrouter(small)


def test_waiting_message_gives_the_real_reason():   # 86
    import tri
    assert tri.stop_cause({"why": "Every free model is out of quota for today (429)."}) == "ai"
    assert tri.stop_cause({"why": "The company's website documents couldn't be read back. Nothing recorded."}) == "filings"
    assert tri.stop_cause({"why": "The Review Bot's chosen AI wrote some of the research, and a model can't check its own work."}) == "setup"
    assert tri.stop_cause(None) is None
    assert "website documents" in tri.stop_words("stopped before a verdict", {"why": "The company's website documents couldn't be read back."})


def test_ratios_stay_ratios_and_tiny_shares_never_show_as_zero():
    import plain
    for t in ("debt to equity of 0.875", "0.875 debt to equity", "a debt-to-equity figure of 0.875", "leverage of 0.875",
              "a current ratio of 0.875"):
        assert "%" not in plain.lay_words(t) and "%" not in plain.reader_tidy(t), t
    assert "0.04% of shares" in plain.lay_words("Insiders hold 0.0004 of shares.")
    assert "0.04% of shares" in plain.reader_tidy("Insiders hold 0.0004 of shares.")
    assert "0.004%" in plain.lay_words("held 0.00004 of the stock")
    assert "21.5%" in plain.lay_words("margin was 0.215")
    assert "4.9% of diluted shares" in plain.reader_tidy("Insiders own 0.049 of diluted shares")


def test_rewording_never_doubles_words():
    import plain
    cases = {"The company restated under Item 4.02.": "The company restated its accounts.",
             "An Item 4.02 restatement was filed.": "A restatement notice was filed.",
             "No 8-K Item 4.02 notice.": "No restatement notice.",
             "Form 4 insider trading filings show sales.": "Insider trading reports show sales.",
             "Insider trading reports insider trading.": "Insider trading reports.",
             "XBRL tagged data": "SEC-tagged data",
             "the Item 1A risk factors": "The risk section"}
    for raw, want in cases.items():
        assert plain.reader_tidy(raw) == want, (raw, plain.reader_tidy(raw))
    assert plain.reader_tidy("He had had enough.") == "He had had enough."


def test_rules_catch_wrong_years_causes_and_averages():
    import plain
    f = {"span": 5, "sales_years": 5, "first": "2021", "last": "2025",
         "history": {"revenue": {"2021": 150, "2022": 152, "2023": 204, "2024": 269, "2025": 389},
                     "gross_profit_calc": {"2021": 83, "2022": 87, "2023": 102, "2024": 155, "2025": 263},
                     "diluted_shares": {"2021": 146.9, "2022": 156.0, "2023": 199.5, "2024": 201.3, "2025": 204.1}},
         "metrics": {"gross_margin_10y_avg": 0.576, "diluted_share_change_3y": 0.309},
         "notes": {"owner_earnings": "operating cash flow - capital spending for every year"}}
    assert plain.claim_problems("The company's gross margin sits at 57.6%, under the peer median of 71.0%.", f)
    assert not plain.claim_problems("The five-year average gross margin of 57.6% trails peers.", f)
    assert not plain.claim_problems("Gross margin was 67.6% in 2025.", f)
    assert plain.claim_problems("The 30.9% rise stems from a 2025 purchase.", f)
    assert not plain.claim_problems("Most new shares came in 2023, with a purchase.", f)
    assert not plain.claim_problems("The share count rose 30.9% from 2022 to 2025.", f)
    assert plain.claim_problems("Average owner earnings of $69.7 million include a $148 million impairment.", f)
    assert not plain.claim_problems("A $148.0 million impairment in 2024 turned a profit into a loss.", f)
    f["notes"] = {"owner_earnings": "net income + depreciation - capital spending"}
    assert not plain.claim_problems("Average owner earnings of $69.7 million include a $148 million impairment.", f)
    text = plain.facts_text(f)
    assert "gross margin by year" in text and "not the latest year" in text and "write-downs" not in text


def test_page_says_when_older_rules_were_used():
    import tri
    assert tri.old_rules("2.5") == {"version": "2.5", "now": __import__("common").PROTOCOL_VERSION}
    assert tri.old_rules("3.2") is None and tri.old_rules("5.1") is None and tri.old_rules(None) is None


def test_only_the_newest_entry_and_review_are_written_again(tmp_path, monkeypatch):
    import plain
    d = tmp_path / "research" / "CIK0000000001"
    d.mkdir(parents=True)
    for n in ("2026-12-18-entry.json", "2026-12-19-review.json", "2026-12-19-review-2.json", "2026-12-23-review.json",
              "2026-12-23-pack.json", "2026-12-19-review-2-plain.json"):
        (d / n).write_text("{}")
    monkeypatch.setattr(plain, "ROOT", str(tmp_path))
    for fn in ("incomplete", "bots_incomplete", "format_incomplete", "check_needed", "stuck"):
        monkeypatch.setattr(plain, fn, lambda f: True)
    assert sorted(os.path.basename(p) for p in plain.missing()) == ["2026-12-18-entry.json", "2026-12-23-review.json"]


def test_triple_flag_lines_read_plainly():
    import plain
    assert plain.reader_tidy("but no insider trading reports trades are shown.") == "but no insider trades are shown."
    assert "deferred share awards" in plain.reader_tidy("via DSUs and options")
    assert plain.claim_problems("Owner cash was positive in only four of five years, while peers managed nine profitable years.", {"span": 5})
    assert not plain.claim_problems("Four of five years showed positive operating income, an 80% rate, but peers show 100%.", {"span": 5})


def test_company_page_says_older_rules_were_used():
    import company_pages
    assert "earlier version of my research rules (2.5" in company_pages.old_rules_note({"old_rules": {"version": "2.5", "now": "6.0"}})
    assert company_pages.old_rules_note({}) == ""


def test_review_summary_says_keep_not_pass_on_valuation():
    import tri
    tests = {k: {"result": "pass", "plain": "Pass. Fine."} for k in tri.TEST_KEYS[:6]}
    s = tri.summary_by_rule(tests, "pass", {"result": "fail", "price": 337.92, "conservative_value_per_share": 282.23}, "review")
    assert s["headline"] == "Keep: it passes the six tests on the business, but the price is too high to buy more today."
    assert tri.summary_by_rule(tests, "pass", {"result": "pass"}, "entry")["headline"] == "Pass: it met all seven tests."


def test_write_ups_save_as_they_go_only_when_asked(monkeypatch):
    import plain, subprocess
    calls = []
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: calls.append(a) or type("R", (), {"stdout": "pushed", "stderr": ""})())
    monkeypatch.delenv("TRI_SAVE_PROGRESS", raising=False)
    plain.save_progress("x")
    assert calls == []
    monkeypatch.setenv("TRI_SAVE_PROGRESS", "1")
    plain.save_progress("Warren Bot, CIK1")
    assert calls and calls[0][0][-1] == "research" and "Warren Bot, CIK1" in calls[0][0][-2]


def test_review_headline_keeps_the_rule_even_with_an_ai_summary():
    """Critic 134: VeriSign's 28 Dec review showed the AI's "passes every test" headline though the price test failed."""
    import tri
    vrsn = "research/CIK0001014473/2026-12-28-review.json"
    if not os.path.exists(os.path.join(ROOT, vrsn)):   # the test record is set aside at Go live
        return
    try:
        name = tri.research_detail("CIK0001014473", dict(file=vrsn, date="2026-12-28", kind="review"))
        s = tri.RESEARCH_OUT[name]["plain_summary"]
        assert s["headline"].startswith("Keep: it passes the six tests on the business") and "every test" not in s["headline"]
        assert s["points"]   # the AI's own points stay
    finally:
        tri.RESEARCH_OUT.clear()


def test_the_page_credits_only_the_bots_that_answered(tmp_path, monkeypatch):
    """Critic 130: "the four bots" and "the other three" only when all of them answered; otherwise the page names who did."""
    import tri
    monkeypatch.setattr(tri, "ROOT", str(tmp_path))
    run = lambda role: dict(role=role, tests=[dict(id="1", result="pass")])
    json.dump(dict(runs=[run("buffett"), run("mechanical"), dict(role="munger", tests=[])], review={"rounds": 1}), open(tmp_path / "r.json", "w"))
    assert tri.bots_answered(dict(file="r.json")) == ["Warren Bot", "Abacus Bot", "Review Bot"]
    assert tri.bots_answered(dict(file="none.json")) is None
    js = open(os.path.join(ROOT, "site", "js", "app.js")).read()
    assert "the four bots looked" not in js and "Checked the other three" not in js and "botsWho(V.bots)" in js


def test_every_bot_gives_its_reasons_under_valuation():
    """Owner, 30 Dec: Valuation shows all four bots' reasons, Pass or Fail. The call is the script's price test; each bot's
    view is written from the script's working, and a review says the price never decides Keep or Sell."""
    t7 = dict(result="fail", as_of="2026-12-28", base_owner_earnings=783.5e6, growth_used=0.065, growth_company=0.065, growth_peer_median=0.071,
              growth_note="lower of the company's and the peer median growth", discount_rate=0.0502, diluted_shares=93.8e6,
              conservative_value_per_share=282.23, price=342.37, price_at_or_below_value=False, margin_of_safety=-0.213,
              price_multiple=40.99, peer_multiple_p25=21.2, peer_multiples_n=6, multiple_at_or_below_peer_p25=False, missing=[])
    w = plain.price_working(t7, "review")
    for x in ("TRI's own fixed price formula", "$783.5 million", "6.5%", "5.0%", "$282.23", "$342.37", "21.3% above", "41.0 times", "21.2 times",
              "no margin of safety today", "never a reason to sell"):
        assert x in w, x
    # the words a long version may not use (the machinery, the verdict word, section numbers) are not put in its mouth
    body = w.split("\n", 1)[1]
    assert not re.search(plain.VERDICT_WORD, body, re.I) and not any(re.search(p, body, re.I) for p in plain.INTERNALS + plain.JARGON)
    assert plain.price_working({}, None) == ""
    import tri
    rows = tri.price_rows(t7)
    assert rows[0]["met"] is False and rows[0]["rule"] == "at or below $282.23" and rows[1]["peer_top"] == "21.2 times"
    js = open(os.path.join(ROOT, "site", "js", "app.js")).read()
    assert 'CRITERIA.filter(([k]) => k !== "valuation")' not in js and "scriptWorking(t)" in js and "diff = (now || (!RV && O)) &&" in js


def test_valuation_working_gives_each_bot_more_to_judge_and_catches_a_median_slip():
    import sys, os
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "jobs"))
    import plain
    t7 = dict(base_owner_earnings=1.0e9, growth_used=0.065, discount_rate=0.1, diluted_shares=1.0e8, price=200.0,
              price_multiple=21.2, peer_multiple_p25=12.0)
    s = plain.price_sensitivity(t7)
    assert s and "0.0% a year" in s[0] and any("equals the formula's value only if" in x for x in s)
    f = {"test7": t7}
    assert plain._multiple_median("The company's multiple is nearly double the peer median.", f)
    assert not plain._multiple_median("The multiple is nearly double the cheapest quarter of peers.", f)
    w = plain.price_working(dict(t7, result="fail", value_per_share=150.0), "review") or ""
    assert "own judgement" in w and "script" not in w.lower()


def test_a_changed_working_never_rewrites_a_written_view():
    import sys, os
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "jobs"))
    import plain
    best = dict(tests={"valuation": "old"}, long={"valuation": [{"point": "a", "detail": "b"}]}, gaps={}, basis={"valuation": "x"})
    plain._new_basis("nowhere.json", "buffett", [dict(key="valuation", reasoning="new working", by_script=True)], best)
    assert best["tests"]["valuation"] == "old" and best["basis"]["valuation"] == "x" and "previous" not in best


def test_the_valuation_working_keeps_each_bots_own_closing_reading_whole():
    import sys, os
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "jobs"))
    import plain
    r = "Step 1 passes. " * 400 + "Inverted: the ways it could go wrong are few; yes."
    out = plain._own_findings(r, limit=1000)
    assert out.endswith("Inverted: the ways it could go wrong are few; yes.") and len(out) <= 1010
    assert plain._own_findings("short working") == "short working"


def test_hiding_a_name_leaves_ordinary_words_alone():
    import sys, os
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "jobs"))
    import research
    x = research.blind({"company": {"name": "Best Buy Co., Inc."}, "documents": {"x": "Best Buy follows best practices."}})
    assert x["documents"]["x"] == "the Company follows best practices."
    x = research.blind({"company": {"name": "Target Corp"}, "documents": {"x": "Target sells to target customers."}})
    assert x["documents"]["x"] == "the Company sells to target customers."


def test_rules_catch_the_wrong_lines_the_ai_check_passed():
    """Critic 138: a margin's direction, a company figure given as the competitors', and 'steady' growth with falls."""
    import sys, os
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "jobs"))
    import plain
    f = dict(figures=[dict(metric="gross_margin_fall_from_10y_avg", value=-0.026, peer_median=-0.018, peer_p25=-0.034, peer_p75=0.0065)],
             history=dict(owner_earnings={"2016": 5, "2017": 4, "2018": 6}))
    assert plain._margin_direction("The margin fell 2.6% from its ten-year average.", f)
    assert not plain._margin_direction("Gross margin expanded 2.6% above its 10-year average.", f)
    assert plain._peer_figure("The renewal rate is 75.4% against 72.2% for peers.", f)
    assert not plain._peer_figure("Gross margin rose against 1.8% for peers.", f)
    assert plain._steady_growth("Consistent owner earnings growth over the decade.", f)
    assert not plain._steady_growth("Owner earnings rose from 5 to 6.", f)
    assert "A2" in plain.lay_words("Its notes are rated A2 by Moody's.")


def test_the_stored_verisign_evidence_shows_no_name_in_any_capitals_or_web_address():
    """Critic 137 recheck: the first fix let 'Verisign', 'VERISIGN' and verisign.com through, and missed Cisco and Micron."""
    import sys, os, json, re
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "jobs"))
    import research
    here = os.path.dirname(__file__)
    pack = json.load(open(os.path.join(here, "fixtures", "verisign", "2026-12-28-pack.json")))   # a copy: the live record holds no test research
    b = json.dumps(research.blind(pack))
    assert not re.search(r"verisign", b, re.I)
    assert not re.search(r"the Company[a-z]", b)
    for name, text, gone, kept in [
            ("Best Buy Co., Inc.", "Best Buy follows best practices; BEST BUY; bestbuy.com", r"best ?buy", "best practices"),
            ("Target Corp", "Target ran targeted campaigns; TARGET; target.com", r"\bTarget\b|TARGET|target\.com", "targeted campaigns"),
            ("Cisco Systems, Inc.", "Cisco, CISCO and cisco.com", r"cisco", None),
            ("Micron Technology, Inc.", "Micron and MICRON chips", r"micron", None),
            ("Apple Inc.", "Apple, APPLE, AppleCare and www.apple.com", r"apple", None),
            ("INTEL CORP", "Intel, INTEL and ir@intel.com", r"intel", None)]:
        out = research.blind({"company": {"name": name}, "documents": {"x": text}})["documents"]["x"]
        assert not re.search(gone, out, re.I if kept is None else 0), (name, out)
        assert kept is None or kept in out, (name, out)
        assert not re.search(r"the Company[a-z]", out), (name, out)


def test_rules_hide_pack_talk_and_a_top_percentile_the_figures_deny():
    import plain
    f = {"figures": [{"metric": "gross_margin_10y_avg", "company_percentile": 89}, {"metric": "operating_margin_10y_avg", "company_percentile": 100}]}
    assert plain.claim_problems("Excerpt limits noted. Lease balances are not shown in full in the excerpted pack.", f)
    assert plain.claim_problems("Gross margin averages 85.5% in top percentile.", f)
    assert not plain.claim_problems("Operating margin averages 64.9%, in the 100th percentile among its peers.", f)
    assert not plain.claim_problems("The ten-year average gross margin is 85.5%, in the 89th percentile.", f)
    assert not plain.claim_problems("It makes battery packs for cars.", f)


def test_rules_hide_an_industry_code_share_and_volume_held_when_it_fell():
    import plain
    f = {"market_share": {"share": 0.0412}, "volume_fell": True}
    assert plain.claim_problems("VeriSign holds 4.1% of the domain registry market, ranking fifth among 46 SIC 7371 filers.", f)
    assert plain.claim_problems("Market share 4.1% grew from 3.9%, a small slice of the market.", f)
    assert not plain.claim_problems("It has 4.1% of the combined sales of the listed companies in its industry group.", f)
    assert plain.claim_problems("Prices rose 7% in 2024 without losing domain volume.", f)
    assert not plain.claim_problems("Prices rose 7% in 2024 without losing domain volume.", dict(f, volume_fell=False))
