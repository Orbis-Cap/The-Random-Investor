"""Critic faults 69, 72, 86, 87 and 88 (23 Dec 2026)."""
import json, os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "jobs"), os.path.join(ROOT, "tools")]
import plain, models  # noqa: E402


def test_tidy_up_never_changes_a_figure():   # 72 and 88
    for t in ("4.25% senior notes due 2030", "0.04% of sales", "a loss of 0.375 per share", "a dividend of $0.375",
              "gross margin rose 2.61 percentage points", "a 5.875% coupon"):
        assert plain.reader_tidy(t) == t, t
        assert plain.lay_words(t).lower() == t.lower(), t
    assert plain.lay_words("Cover was 0.423 times") == "Cover was 0.42 times"
    assert plain.lay_words("a loss of 0.375 per share") == "A loss of 0.375 per share"
    assert plain.reader_tidy("margin 85.54% and 85.55%") == "margin 85.5% and 85.6%"   # half up, never to even
    assert plain.lay_words("returns of 0.3873 on assets") == "Returns of 38.7% on assets"


def test_tests_never_overwrite_the_saved_ai_list(monkeypatch, tmp_path):   # 69
    f = os.path.join(ROOT, "research", "models-in-use.json")
    before = open(f).read()
    for k in ("GEMINI_API_KEY", "OPENROUTER_API_KEY", "MISTRAL_API_KEY", "TRI_MODELS"):
        monkeypatch.delenv(k, raising=False)
    info = models.choose()
    assert open(f).read() == before
    assert len(info["chain"]) > 1, "with no keys the saved list stands"
    assert len(json.loads(before)["chain"]) >= 5


def test_a_much_larger_model_ranks_above_a_small_famous_one():   # 87
    big, small = dict(id="nvidia/nemotron-3-ultra-550b-a55b:free"), dict(id="google/gemma-4-31b-it:free")
    assert models.score_openrouter(big) > models.score_openrouter(small)


def test_waiting_message_gives_the_real_reason():   # 86
    import tri
    assert tri.stop_cause({"why": "Every free model is out of quota for today (429)."}) == "ai"
    assert tri.stop_cause({"why": "The company's website documents couldn't be read back. Nothing recorded."}) == "filings"
    assert tri.stop_cause({"why": "The Review Bot's chosen AI wrote some of the research, and a model can't check its own work."}) == "setup"
    assert tri.stop_cause(None) is None
    assert "website documents" in tri.stop_words("stopped before a verdict", {"why": "The company's website documents couldn't be read back."})


def test_ratios_stay_ratios_and_tiny_shares_never_show_as_zero():
    import plain
    for t in ("debt to equity of 0.875", "0.875 debt to equity", "a debt-to-equity figure of 0.875", "leverage of 0.875",
              "a current ratio of 0.875"):
        assert "%" not in plain.lay_words(t) and "%" not in plain.reader_tidy(t), t
    assert "0.04% of shares" in plain.lay_words("Insiders hold 0.0004 of shares.")
    assert "0.04% of shares" in plain.reader_tidy("Insiders hold 0.0004 of shares.")
    assert "0.004%" in plain.lay_words("held 0.00004 of the stock")
    assert "21.5%" in plain.lay_words("margin was 0.215")
    assert "4.9% of diluted shares" in plain.reader_tidy("Insiders own 0.049 of diluted shares")
