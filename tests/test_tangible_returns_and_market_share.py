"""Tangible returns, market share (blinded), model floor."""
import os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "jobs"), os.path.join(ROOT, "tools")]
import evidence, research


def hist(goodwill):
    yrs = list(range(2006, 2011))
    return dict(years=yrs, revenue={y: 100.0 for y in yrs}, net_income={y: 30.0 for y in yrs}, equity={y: 300.0 for y in yrs},
                goodwill={y: goodwill for y in yrs}, intangibles={y: goodwill for y in yrs},
                gross_profit_calc={}, owner_earnings={y: 30.0 for y in yrs}, debt={}, cash_total={}, due_1y={}, due_2y={},
                debt_current={}, ltd_current={}, st_borrowings={}, interest={}, diluted_shares={}, acquisitions={},
                goodwill_impairment={}, assets={}, operating_income={y: 40.0 for y in yrs})


def test_return_on_tangible_equity_sees_past_reorganisation_goodwill():
    m = evidence.metrics(hist(100.0))
    assert round(m["roe_10y_avg"], 3) == 0.1 and round(m["rote_10y_avg"], 3) == 0.3
    assert evidence.metrics(hist(0.0))["rote_10y_avg"] is None   # no goodwill or intangibles: ROE says it all


def test_competitors_are_blinded_like_peers():
    pack = dict(company=dict(name="Acme Payments Inc"), market_share=dict(share=0.4, largest_competitors=[dict(name="Rival Corp", revenue=5, share=0.2)]))
    b = research.blind(pack)
    assert b["market_share"]["largest_competitors"] == [dict(label="Competitor 1", revenue=5, share=0.2)]
    assert "Rival" not in str(b)


def test_each_bot_and_the_review_bot_reach_the_company_page():
    import json, tempfile, tri
    runs = [dict(role=r, tests=[dict(id=i, result="pass" if r != "munger" else "fail", one_liner=f"{r} on {i}") for i in range(1, 8)])
            for r in ("buffett", "munger", "mechanical")]
    rec = dict(runs=runs, models=["gemini:g1", "gemini:g1", "openrouter:o-70b"],
               combined=dict(tests=[dict(id=i, result="pass", votes=["pass", "fail", "pass"]) for i in range(1, 8)]),
               review=dict(reviewer="openrouter:o-70b", disputed=[], changed=[2],
                           rounds=[dict(round=1, objections=[dict(id=2, objections=[{"kind": "other", "detail": "x"}])]), dict(round=2, objections=[])]))
    d = tempfile.mkdtemp(dir=os.path.join(ROOT, "research"))
    try:
        f = os.path.join(d, "2026-12-19-review.json"); json.dump(rec, open(f, "w"))
        name = tri.research_detail("CIKTEST", dict(file=os.path.relpath(f, ROOT), date="2026-12-19"))
        t = tri.RESEARCH_OUT[name]["tests"]
        assert [b["bot"] for b in t["moat"]["bots"]] == ["Warren Bot", "Munger Bot", "Abacus Bot"]
        assert t["moat"]["bots"][1]["result"] == "fail" and t["moat"]["bots"][0]["one_liner"] == "buffett on 2"
        rb = t["moat"]["review_bot"]
        assert {k: rb[k] for k in ("questions", "disputed", "changed", "model")} == dict(questions=1, disputed=False, changed=True, model="openrouter:o-70b")
        assert rb["exchange"][0]["questions_f"] == [] and rb["exchange"][0]["pending"]   # never raw: waits for the format pass
        import plain
        json.dump(dict(blocks={plain.fmt_key("x"): dict(lead="X", points=[])}), open(plain.format_file(f), "w"))
        tri.RESEARCH_OUT.clear()
        rb = tri.RESEARCH_OUT[tri.research_detail("CIKTEST", dict(file=os.path.relpath(f, ROOT), date="2026-12-19"))]["tests"]["moat"]["review_bot"]
        assert rb["exchange"][0]["questions_f"] == [dict(lead="X", points=[])]   # shown formatted (format pass)
        assert t["understand"]["review_bot"]["questions"] == 0
    finally:
        import shutil; shutil.rmtree(d); tri.RESEARCH_OUT.clear()


def test_latest_review_is_its_own_block():
    import tri
    evs = [dict(type="ai_verdict", id="C1", date="2026-01-01", kind="entry", result="pass"),
           dict(type="ai_verdict", id="C1", date="2026-12-19", kind="review", result="fail", model="m")]
    r = tri.latest_review(evs, "C1")
    assert r["date"] == "2026-12-19" and r["result"] == "fail" and r["research"] is None
    assert tri.latest_review(evs[:1], "C1") is None
