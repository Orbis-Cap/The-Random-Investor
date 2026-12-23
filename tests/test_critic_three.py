"""Faults found by the third review: two kinds of share, a split between research and purchase, foreign filers' 6-Ks."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "jobs"))
import evidence, edgar


def test_each_kind_of_share_is_valued_at_its_own_price(monkeypatch):
    prices = {"BRK.A": 750000.0, "BRK.B": 500.0, "GOOGL": 300.0, "GOOG": 302.0}
    monkeypatch.setattr(evidence, "listed_name", lambda t: "listed")
    monkeypatch.setattr(evidence, "close_price", lambda t, d: prices.get(t))
    r, basis = evidence.class_ratio("BRK.B", ["BRK-A", "BRK-B"], "2026-12-18", 38000)   # earnings per Class A share
    assert abs(r - 500 / 750000) < 1e-12 and "BRK.A" in basis
    assert evidence.class_ratio("BRK.A", ["BRK-A", "BRK-B"], "2026-12-18", 38000)[0] == 1.0
    assert evidence.class_ratio("GOOG", ["GOOGL", "GOOG"], "2026-12-18", 10)[0] == 1.0       # priced alike: one kind
    assert evidence.class_ratio("AAPL", ["AAPL"], "2026-12-18", 6) == (1.0, None)


def test_a_split_after_the_research_never_makes_a_bargain():
    stored = dict(conservative_value_per_share=50.0, base_owner_earnings=500.0, diluted_shares=100.0, peer_multiple_p25=20.0)
    assert evidence.retest7(stored, 80.0)["result"] == "fail"
    assert evidence.retest7(stored, 40.0, split=2.0)["result"] == "fail"                    # $80 before a 2-for-1 split
    t = evidence.retest7(stored, 24.0, split=2.0)
    assert t["conservative_value_per_share"] == 25.0 and t["result"] == "pass"


def test_foreign_filings_are_sorted_by_what_they_say():
    assert edgar.sixk("Notice of annual general meeting of shareholders") == (None, [])
    assert edgar.sixk("Report on the repurchase of own shares under the buyback programme") == (None, [])
    assert edgar.sixk("FY2026 Second Quarter Financial Results for the six months ended September 30")[0] == "quarterly"
    assert edgar.sixk("Interim Report January-June 2026")[0] == "quarterly"
    assert edgar.sixk("The company has entered into a merger agreement with Acme") == ("event", ["takeover or merger"])
    assert edgar.sixk("announced the resignation of its Chief Executive Officer") == ("event", ["CEO/CFO change"])
