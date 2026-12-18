"""One buy rule for both portfolios (owner, 18 Dec): the first U.S. close after the pick or decision became known."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "jobs"))
from common import buy_session


def test_draw_before_the_close_buys_that_day():
    # Monday 21 Dec 2026, 14:15 UTC = 09:15 New York: that Monday's close
    assert buy_session(dict(date="2026-12-21", timing=dict(round_published_at="2026-12-21T14:15:30Z"))) == "2026-12-21"


def test_draw_after_the_close_buys_next_trading_day():
    # Friday 11 Dec 2026, 19:21 New York (00:21 UTC Saturday): Monday's close
    assert buy_session(dict(date="2026-12-12", timing=dict(round_published_at="2026-12-12T00:21:00Z"))) == "2026-12-14"


def test_half_day_closes_at_one():
    # Thursday 24 Dec 2026 closes at 13:00 New York; 14:00 there is after the close. Friday 25 Dec is a holiday with
    # no close, so the price lookup takes the first close on or after it (Monday 28 Dec).
    assert buy_session(dict(date="2026-12-24", timing=dict(round_published_at="2026-12-24T19:00:00Z"))) == "2026-12-25"
    assert buy_session(dict(date="2026-12-24", timing=dict(round_published_at="2026-12-24T17:00:00Z"))) == "2026-12-24"


def test_decision_uses_the_same_rule():
    assert buy_session(dict(date="2026-12-21", decided_at="2026-12-21T15:00:00Z")) == "2026-12-21"
    assert buy_session(dict(date="2026-12-21", decided_at="2026-12-21T22:00:00Z")) == "2026-12-22"


def test_date_only_counts_as_after_that_close():
    assert buy_session(dict(date="2026-12-11")) == "2026-12-14"
    assert buy_session(dict(date="2026-06-10")) == "2026-06-11"
