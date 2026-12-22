"""Every heading checked exhaustively, fallbacks where a measure breaks, full bot write-ups."""
import json, os, sys, tempfile, shutil
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "tools"), os.path.join(ROOT, "jobs")]
import evidence, research, review


def hist(eq):
    ys = list(range(2016, 2026))
    flat = lambda v: {y: v for y in ys}
    h = {k: {} for k in evidence.C}
    h.update(revenue=flat(1500.0), net_income=flat(600.0), operating_income=flat(1000.0), equity=flat(eq), assets=flat(1800.0),
             debt=flat(1800.0), cash_total=flat(600.0), interest=flat(70.0), owner_earnings=flat(700.0), buybacks=flat(800.0),
             gross_profit_calc=flat(1300.0), diluted_shares=flat(100.0), due_1y={2025: 0}, due_2y={2025: 100.0})
    h.update(years=ys, owner_earnings_gap_years=[])
    return h


def test_negative_equity_is_judged_on_other_returns():
    m = evidence.metrics(hist(-2000.0))
    assert m["roe_meaningful"] is False and m["roe_10y_avg"] is None
    assert m["customer_funded_years"] == 10            # debt + equity - cash below zero with an operating profit
    assert round(m["roa_10y_avg"], 3) == round(600 / 1800, 3)
    assert m["losses_last5"] == 0 and m["cash_conversion_5y"] > 1


def test_severe_recession_test():
    m = evidence.metrics(hist(-2000.0))
    # net debt 1,200 = 1.7 years of owner earnings; interest 70 covered 7 times by half the operating profit; cash repays the 100 due
    assert m["survives_severe_recession"] is True
    h = hist(-2000.0); h["interest"] = {y: 400.0 for y in h["years"]}
    assert evidence.metrics(h)["survives_severe_recession"] is False


def test_bad_years_and_trend():
    h = hist(500.0); h["operating_income"][2022] = 700.0
    m = evidence.metrics(h)
    assert any(b["year"] == 2022 for b in m["bad_result_years"])
    assert evidence.metrics(hist(500.0))["bad_result_years"] == []


def test_reasoning_must_cover_every_step():
    t = dict(id=3, name="x", result="pass", one_liner="Short line here.", evidence=[{"quote": "q"}], reasoning="Step 1 pass. " * 300)
    errs = research.check(dict(tests=[t]), "review")
    assert any("skips step(s) [2, 3, 4, 5]" in e for e in errs)


def test_insider_names_and_values_are_blinded():
    pack = dict(company=dict(name="Acme Inc"), documents=dict(insider_trades_24m=dict(open_market_sold_value=9e6, open_market_sold_shares=100,
                by_person={"Jane Roe": dict(title="CEO", sold_shares=100, sold_value=9e6)})))
    ins = research.blind(pack)["documents"]["insider_trades_24m"]
    assert "Jane" not in json.dumps(ins) and "sold_value" not in json.dumps(ins) and ins["by_person"][0]["label"] == "Insider 1"


def test_review_bot_assessments_and_bot_write_ups_reach_the_page():
    import tri
    rev = {"tests": [{"id": 2, "agree": True, "objections": [], "assessment": "Checked every step.", "checked": [{"doc": "10-K", "location": "Item 1", "quote": "q"}]}]}
    a = review.assessments_of(rev)
    assert a["2"]["assessment"] == "Checked every step."
    runs = [dict(role=r, tests=[dict(id=i, result="pass", one_liner="x") for i in range(1, 8)]) for r in ("buffett", "munger", "mechanical")]
    rec = dict(runs=runs, models=["g"] * 3, combined=dict(tests=[dict(id=i, result="pass", votes=["pass"] * 3) for i in range(1, 8)]),
               review=dict(reviewer="o", disputed=[], changed=[], rounds=[dict(round=1, objections=[], assessments=a)]), pack_file="p.json")
    d = tempfile.mkdtemp(dir=os.path.join(ROOT, "research"))
    try:
        f = os.path.join(d, "2026-12-19-review.json"); json.dump(rec, open(f, "w"))
        json.dump(dict(figures=[dict(test=2, metric="gross_margin_10y_avg", value=0.85, peer_median=0.5, peer_p75=0.7, peer_n=12, met=True)]),
                  open(os.path.join(d, "p.json"), "w"))
        json.dump(dict(tests={"moat": "Pass. A toll bridge."}, long={"moat": [{"point": "Toll bridge", "detail": "d"}]}, sources={"moat": [dict(label="10-K")]}),
                  open(os.path.join(d, "2026-12-19-review-plain-buffett.json"), "w"))
        name = tri.research_detail("CIKTEST", dict(file=os.path.relpath(f, ROOT), date="2026-12-19"))
        t = tri.RESEARCH_OUT[name]["tests"]["moat"]
        wb = t["bots"][0]
        assert wb["plain"] == "Pass. A toll bridge." and wb["long"][0]["point"] == "Toll bridge" and wb["sources"][0]["label"] == "10-K"
        assert "assessment_f" not in t["review_bot"] and t["review_bot"]["assessment_pending"]   # never shown raw or tidied by rule
        import plain
        json.dump(dict(blocks={plain.fmt_key("Checked every step."): dict(lead="Checked every step.", points=[])}), open(plain.format_file(f), "w"))
        tri.RESEARCH_OUT.clear()
        name = tri.research_detail("CIKTEST", dict(file=os.path.relpath(f, ROOT), date="2026-12-19"))
        t = tri.RESEARCH_OUT[name]["tests"]["moat"]
        assert t["review_bot"]["assessment_f"]["lead"] == "Checked every step."   # the format pass's text is shown
        assert t["numbers"][0]["name"].startswith("Gross margin") and t["numbers"][0]["value"] == "85.0%" and t["numbers"][0]["met"] is True
    finally:
        shutil.rmtree(d); tri.RESEARCH_OUT.clear()


def test_rounded_figures_are_not_new_numbers():
    import plain
    w = "net_debt_in_years_of_owner_earnings: 1.5414, roa 0.3873, net debt 1207700000"
    assert not [e for e in plain.problems("Pass. Net debt is 1.54 years, return on assets 38.7%.", "pass", w) if "numbers" in e]
    assert [e for e in plain.problems("Pass. Net debt is 2.9 years.", "pass", w) if "numbers" in e]
