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


def test_crosscheck_compare(tmp_path, monkeypatch):
    """Record move = last close x recorded splits / first close; a missing split shows as a gap against the second source."""
    import crosscheck
    monkeypatch.setattr(crosscheck, "record_closes", lambda cid: {"2025-01-02": 10.0, "2025-06-02": 50.0})
    evs = [dict(type="draw", date="2025-01-02", id="A", ticker="AAA"), dict(type="split", date="2025-03-03", id="A", ratio=0.1)]
    fetch = lambda t, a, b: {"2025-01-02": 100.0, "2025-06-02": 50.0}       # split-adjusted: a 1-for-10 reverse split
    r, y, a, b = crosscheck.compare(evs, "A", "2025-01-02", fetch)
    assert abs(r - 0.5) < 1e-9 and abs(y - 0.5) < 1e-9
    r2, y2, _, _ = crosscheck.compare(evs[:1], "A", "2025-01-02", fetch)    # split missing from the record
    assert abs(r2 / y2 - 1) > 0.02
