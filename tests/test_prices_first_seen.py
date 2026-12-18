"""A company's prices, dividends and splits are read from the day it was first drawn (or its shares arrived),
never from the start of the whole record, so a new draw can't bring years of back-dated entries."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "jobs"))
import prices


def test_first_seen():
    evs = [dict(type="draw", date="2016-01-04", id="A"), dict(type="draw", date="2027-03-01", id="B"),
           dict(type="draw", date="2028-03-06", id="B"), dict(type="corporate", date="2029-05-01", id="B", action="spinoff", new_id="C")]
    assert prices.first_seen(evs, "B", "2016-01-04") == "2027-03-01"
    assert prices.first_seen(evs, "C", "2016-01-04") == "2029-05-01"
    assert prices.first_seen(evs, "Z", "2016-01-04") == "2016-01-04"
