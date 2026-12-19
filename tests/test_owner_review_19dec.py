"""Owner's review of the Visa calibration answers (19 Dec): tangible returns, market share (blinded), model floor."""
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
