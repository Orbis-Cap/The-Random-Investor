"""The early check stops a job when fewer than two different free models answer (kept research: tests/test_outside.py)."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "jobs"))
import research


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
