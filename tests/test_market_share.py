import os, sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "jobs"))
import evidence


def test_market_share_is_worked_out(monkeypatch):
    # The sort key once used a name that wasn't set there, so every company got "could not be worked out" (23-30 Dec 2026).
    frames = {2025: {"A": 500.0, "B": 300.0, "C": 200.0}, 2020: {"A": 400.0, "B": 400.0, "C": 200.0}}
    monkeypatch.setattr(evidence, "sic_members", lambda sic: {"A", "B", "C"})
    monkeypatch.setattr(evidence, "revenue_frame", lambda y: frames.get(y, {}))
    monkeypatch.setattr(evidence, "submissions", lambda c: {"name": f"Company {c}"})
    m = evidence.market_share("B", "7370", 2025, 300.0)
    assert m, m
    flat = repr(m)
    assert "0.3" in flat and "Company A" in flat


def test_a_code_fault_in_part_of_the_evidence_alerts_the_owner(monkeypatch):
    import common
    said = []
    monkeypatch.setattr(common, "issue_once", lambda title, body, **k: said.append(title) or True)
    evidence.part_failed("market share", NameError("c"), "CIK1")
    evidence.part_failed("market share", TimeoutError("busy"), "CIK1")   # a busy source isn't a fault in the code
    assert said == ["Part of the evidence failed: market share"]
