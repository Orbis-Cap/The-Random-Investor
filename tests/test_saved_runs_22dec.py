"""22 Dec (one model answering: the bots run and are kept, the review waits): runs kept after a failed review are reused only for the same kind, protocol and (later) prompt, within
PENDING_DAYS; the early check stops a job when fewer than two different free models answer."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "jobs"))
import research


def test_kept_runs_reused_only_when_unchanged_and_recent():
    rec = dict(kind="review", protocol_sha256=research.protocol_sha256(), date="2026-12-22", runs=[{}, {}, {}])
    assert research.pending_ok(rec, "review", "2026-12-23")
    assert not research.pending_ok(rec, "entry", "2026-12-23")
    assert not research.pending_ok(rec, "review", "2026-12-25")          # too old
    assert not research.pending_ok(dict(rec, protocol_sha256="x"), "review", "2026-12-23")
    assert not research.pending_ok(dict(rec, runs=[{}]), "review", "2026-12-23")
    assert not research.pending_ok(None, "review", "2026-12-23")


def test_early_check_needs_two_different_models(monkeypatch):
    answers = {"helium": True, "neon": False, "glm": True}
    def fake_ask(prov, model, prompt):
        if not answers.get(model):
            raise RuntimeError("HTTP Error 429")
        return "{}"
    monkeypatch.setattr(research, "ask", fake_ask)
    assert research.ready_models(["gemini:helium", "gemini:neon", "openrouter:glm"], 2) == ["gemini:helium", "openrouter:glm"]
    answers["glm"] = False
    assert research.ready_models(["gemini:helium", "gemini:neon", "openrouter:glm"], 2) == ["gemini:helium"]
    # with kept runs written by helium, only a different model counts as a reviewer
    assert research.ready_models(["gemini:helium", "gemini:neon"], 1, exclude_models={"helium"}) == []


def test_no_token_means_nothing_kept(monkeypatch):
    monkeypatch.delenv("TRI_PRIVATE_TOKEN", raising=False)
    assert research.pending_load("CIK1", "review") is None
    assert research.pending_save("CIK1", "review", "2026-12-22", 1.0, "p", [{}], ["gemini:x"]) is False
