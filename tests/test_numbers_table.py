import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import tri


def rows(*figs):
    return {r["name"]: r for r in tri.numbers_table({"figures": [dict(test=2, **f) for f in figs]}, 2)}


def test_a_margin_that_rose_shows_a_plus_and_the_best_quarter_is_the_right_way_round():
    r = rows(dict(metric="gross_margin_fall_from_10y_avg", value=-0.0261, peer_median=-0.0182, peer_p25=-0.034, peer_p75=0.0065,
                  rule="value <= peer_median (fell no more than peers)", met=True),
             dict(metric="net_debt_in_years_of_owner_earnings", value=1.0, peer_median=2.0, peer_p25=0.5, peer_p75=4.0,
                  rule="net cash, or value <= peer_median", met=True),
             dict(metric="gross_margin_10y_avg", value=0.85, peer_median=0.71, peer_p25=0.6, peer_p75=0.77, rule="value >= peer_median", met=True))
    g = r["Gross margin, latest year against its 10-year average"]
    assert (g["value"], g["peer_median"], g["peer_top"]) == ("+2.6 points", "+1.8 points", "+3.4 points")
    assert g["rule"].startswith("A fall no bigger")
    assert [x["peer_top"] for n, x in r.items() if n.startswith("Net debt")] == ["0.5"]      # lower is better: the bottom quarter
    assert r["Gross margin, 10-year average"]["peer_top"] == "77.0%"


def test_a_count_with_nothing_to_count_says_so():
    r = tri.numbers_table({"figures": [dict(test=3, metric="roic_10y_median", value=None, rule="value >= peer_p75"),
                                       dict(test=2, metric="roic_years_at_or_above_peer_median", value=0, rule="context", years_compared=10)]}, 2)
    assert r[0]["value"] == "can't be worked out"


def test_every_fail_shows_its_limit():
    assert tri.rule_words("diluted_shares_change_3y", "value <= 0.10 unless an acquisition explains it") == "At most 10.0% unless an acquisition explains it"
    assert "1% of the shares" in tri.rule_words("insider_selling_while_company_buys_back", "value == false: heavy selling = ...")
    assert tri.rule_words("roe_10y_avg", "value >= peer_p75") == "At least the competitors' top quarter"


def test_exchange_names_and_price_source():
    assert tri.display_exchange("NASDAQ NMS - GLOBAL SELECT MARKET") == "Nasdaq"
    assert tri.display_exchange("NASDAQ CAPITAL MARKET") == "Nasdaq"
    assert tri.display_exchange("TXSE") == "Texas Stock Exchange"
    assert tri.display_exchange("TORONTO STOCK EXCHANGE") == "U.S.-listed · home exchange Toronto Stock Exchange"
    assert tri.display_exchange("NYSE", "TORONTO STOCK EXCHANGE") == "NYSE"
    buy = dict(type="buy", id="X", portfolio="random", date="2026-12-14", source="Tiingo close, the first close after the draw")
    assert tri.price_source([buy], "X", {"date": "2026-12-14"}) == "Tiingo"
