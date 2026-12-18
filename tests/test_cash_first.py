"""Owner rule (18 Dec 2026): a new position is paid from Cash first, and fresh money (matched in the benchmarks)
only covers what Cash can't. Returns are measured per unit, so new money never moves the return or the drawdown."""
from test_core import chain, data, PARAMS, engine


def run(evs, px, as_of, spy=None):
    return engine.run(chain(evs), data(px, spy=spy), PARAMS, as_of)["portfolios"]["random"]


def draw(d, x):
    return dict(type="draw", date=d, id=x, ticker=x, name=x, seed={}, market_cap=5e10)


def test_second_pick_is_paid_from_sale_cash():
    evs = [draw("2026-01-05", "A"), dict(type="buy", date="2026-01-06", portfolio="random", id="A", price=10.0),
           dict(type="random_review", date="2027-01-06", id="A", seed="s", digest="1", result="sell", price=20.0),
           draw("2027-02-01", "B"), dict(type="buy", date="2027-02-02", portfolio="random", id="B", price=5.0)]
    r = run(evs, {"A": {"2026-01-06": 10, "2027-01-06": 20}, "B": {"2027-02-02": 5, "2027-06-30": 5}}, "2027-06-30")
    assert r["deposits"] == 1000                     # B cost nothing new: ~$2,000 of sale cash paid for it
    assert 990 < r["cash"] < 1000                    # what was left after the $1,000 purchase
    assert abs(r["value"] - (r["cash"] + 1000 / 1.0002)) < 0.05      # B at cost less its 0.02% spread


def test_short_cash_is_topped_up_and_benchmarks_get_only_the_new_money():
    evs = [draw("2026-01-05", "A"), dict(type="buy", date="2026-01-06", portfolio="random", id="A", price=10.0),
           dict(type="dividend", date="2026-03-02", id="A", amount=1.0),
           draw("2026-04-01", "B"), dict(type="buy", date="2026-04-02", portfolio="random", id="B", price=10.0)]
    r = run(evs, {"A": {"2026-01-06": 10, "2026-06-30": 10}, "B": {"2026-04-02": 10, "2026-06-30": 10}}, "2026-06-30")
    div = 1000 / 10.002
    assert abs(r["deposits"] - (2000 - div)) < 0.02  # the dividend paid part of B
    assert abs(r["bench"] - r["deposits"] * (1 - PARAMS["benchmark_half_spread"])) < 0.05


def test_new_money_does_not_move_the_return():
    spy = {"2026-01-01": 100, "2026-02-01": 50, "2026-03-01": 100, "2026-12-31": 100}
    evs = [draw("2026-01-05", "A"), dict(type="buy", date="2026-01-06", portfolio="random", id="A", price=10.0),
           draw("2026-02-02", "B"), dict(type="buy", date="2026-02-03", portfolio="random", id="B", price=5.0)]
    px = {"A": {"2026-01-06": 10, "2026-02-03": 5, "2026-03-02": 10, "2026-12-31": 10}, "B": {"2026-02-03": 5, "2026-03-02": 10, "2026-12-31": 10}}
    r = run(evs, px, "2026-12-31", spy=spy)
    # A halves, then everything doubles: per unit that is 0.5 x 2 = 1.0, whatever the money put in
    assert abs(r["ret"]) < 0.01
    assert r["mdd"] < -0.45                           # the fall shows in full; deposits don't dilute it
    assert r["gain"] > 0.4                            # gain on money put in tells a different story


def test_wiped_out_portfolio_stays_wiped_out():
    evs = [draw("2026-01-05", "A"), dict(type="buy", date="2026-01-06", portfolio="random", id="A", price=10.0),
           draw("2026-03-02", "B"), dict(type="buy", date="2026-03-03", portfolio="random", id="B", price=10.0)]
    px = {"A": {"2026-01-06": 10, "2026-03-02": 0}, "B": {"2026-03-03": 10, "2026-06-30": 20}}
    r = run(evs, px, "2026-06-30")
    assert r["ret"] < -0.99          # everything was lost before B; B's doubling can't bring the per-unit return back
    assert r["gain"] > -0.01         # money put in: $2,000; value about $2,000
