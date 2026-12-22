"""The prompts live in the private repo (jobs/prompts.py); the tests use public stand-ins (tests/fixtures/prompts)."""
import json, os, shutil, sys, tempfile
import pytest
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "jobs"))
import prompts, research, research_queue, models

FIX = os.path.join(ROOT, "tests", "fixtures", "prompts")


@pytest.fixture
def edits(monkeypatch):
    """A copy of the stand-ins with an edited/ folder the test can write to."""
    d = tempfile.mkdtemp()
    shutil.copytree(os.path.join(FIX, "original"), os.path.join(d, "original"))
    os.makedirs(os.path.join(d, "edited"))
    monkeypatch.setenv("TRI_PROMPTS_DIR", d)
    monkeypatch.setattr(prompts, "_CACHE", None)
    monkeypatch.setattr(prompts, "_USED", {})
    yield os.path.join(d, "edited")
    shutil.rmtree(d)
    prompts._CACHE = None


def test_stand_ins_cover_every_prompt_and_pass_the_rules():
    names = set(os.listdir(os.path.join(FIX, "original")))
    assert names == set(prompts.PINS)
    for n in prompts.PROMPTS:
        assert prompts.validate(n, open(os.path.join(FIX, "original", n + ".txt")).read()) == [], n


def test_no_prompt_text_in_the_public_code():
    """The registry keeps names, parts and fingerprints only; no file outside the stand-ins holds a template of its own."""
    src = open(os.path.join(ROOT, "jobs", "prompts.py")).read()
    assert "You are the reviewer" not in src and "You write for" not in src and "You moderate comments" not in src
    for f in ("jobs/research.py", "jobs/review.py", "jobs/plain.py", "api/_ask.js", "api/comments.js"):
        t = open(os.path.join(ROOT, f)).read()
        for words in ("You are the reviewer", "You write for The Random Investor", "format editor of The Random Investor",
                      "You moderate comments", "Your lens for this run", "House rules (they apply", "Rewrite the answer below"):
            assert words not in t, (f, words)


def test_validate_says_what_is_missing_in_plain_words():
    errs = prompts.validate("review", "Check {{VERDICT}} and {{MADE_UP}}")
    assert any("{{RULES_AND_EVIDENCE}} is missing" in e for e in errs)
    assert any('"agree"' in e for e in errs)
    assert any("{{MADE_UP}} isn't a part" in e for e in errs)
    assert prompts.validate("review", "") and prompts.validate("nope", "x")


def test_render_fills_each_part_once():
    t = "A {{PROMPT}} B {{OTHER}}"
    out = prompts.FIELD.sub(lambda m: {"PROMPT": "{{OTHER}} $1 \\1"}.get(m.group(1), m.group(0)), t)
    assert out == "A {{OTHER}} $1 \\1 B {{OTHER}}"


def test_an_edit_is_used_recorded_and_changes_the_calibrated_version(edits):
    before = models.code_version()
    assert prompts.edits_used() == {} and prompts.verdict_edits() == {}
    p0 = research.with_role("X", "munger")
    text = "{{PROMPT}}\n\nEdited lens: Charlie Munger, inverted twice."
    open(os.path.join(edits, "lens_munger.txt"), "w").write(text)
    prompts._CACHE = None
    p1 = research.with_role("X", "munger")
    assert p1 != p0 and p1 == "X\n\nEdited lens: Charlie Munger, inverted twice."
    assert prompts.edits_used() == {"lens_munger": prompts.version(text)}
    assert prompts.verdict_edits() == {"lens_munger": prompts.version(text)}
    assert models.code_version() != before          # a verdict from it isn't calibrated until calibration runs with it
    assert research.run_key("P") != "P"             # kept runs made with the old lens aren't reused


def test_a_write_up_edit_does_not_touch_the_verdict(edits):
    before = models.code_version()
    open(os.path.join(edits, "format.txt"), "w").write("Edited format {{PARTS}} \"items\" \"lead\" \"points\"")
    prompts._CACHE = None
    assert prompts.verdict_edits() == {} and models.code_version() == before


def test_a_broken_edit_stops_the_job_instead_of_falling_back(edits):
    open(os.path.join(edits, "review.txt"), "w").write("no parts at all")
    prompts._CACHE = None
    with pytest.raises(prompts.Unavailable) as e:
        prompts.ready()
    assert "Review Bot: the review" in str(e.value) and "no parts at all" not in str(e.value)


def test_a_changed_original_or_a_missing_token_stops_the_job(monkeypatch, edits):
    monkeypatch.setenv("TRI_PROMPTS_PINNED", "1")   # the stand-ins don't match the real fingerprints
    prompts._CACHE = None
    with pytest.raises(prompts.Unavailable) as e:
        prompts.ready()
    assert "differ from the reviewed ones" in str(e.value)
    monkeypatch.delenv("TRI_PROMPTS_DIR"); monkeypatch.delenv("TRI_PRIVATE_TOKEN", raising=False)
    prompts._CACHE = None
    with pytest.raises(prompts.Unavailable) as e:
        prompts.ready()
    assert "TRI_PRIVATE_TOKEN" in str(e.value)


def test_desk_list_has_no_prompt_text():
    exp = json.dumps(prompts.export())
    assert "STAND-IN" not in exp and {p["name"] for p in prompts.export()["prompts"]} == set(prompts.PROMPTS)


def test_the_ai_chosen_for_a_retry(monkeypatch):
    ch = research_queue.model_choice
    assert ch({}) == {"research_model": "", "review_model": ""}
    assert ch({"research_model": "gemini:g-1", "review_model": "auto"}) == {"research_model": "gemini:g-1", "review_model": ""}
    assert ch({"research_model": "gemini:g-1", "review_model": "openrouter:g-1"}) is None   # the same model can't check itself
    assert ch({"research_model": "x; rm -rf /"}) is None
    monkeypatch.setenv("TRI_RESEARCH_MODEL", "gemini:g-1"); monkeypatch.setenv("TRI_REVIEW_MODEL", "bad value")
    assert research.chosen("TRI_RESEARCH_MODEL") == "gemini:g-1" and research.chosen("TRI_REVIEW_MODEL") is None


def test_a_chosen_research_model_is_used_alone(monkeypatch):
    import json as _j
    asked = []

    def fake(prov, model, prompt):
        asked.append(model)
        return _j.dumps({"tests": []})
    monkeypatch.setattr(research, "ask", fake); monkeypatch.setattr(research, "check", lambda *a, **k: [])
    monkeypatch.setattr(models, "choose", lambda: {"chain": ["gemini:a", "gemini:b", "openrouter:c-70b"]})
    monkeypatch.setenv("TRI_PAUSE", "0"); monkeypatch.setenv("TRI_RESEARCH_MODEL", "gemini:b")
    research.DEAD.clear(); research.BUSY.clear()
    runs, used = research.run_models("P", "entry", with_specs=True)
    assert set(asked) == {"b"} and used == ["gemini:b"] * 3
    monkeypatch.delenv("TRI_RESEARCH_MODEL"); monkeypatch.setenv("TRI_REVIEW_MODEL", "gemini:a")
    asked.clear()
    research.run_models("P", "entry", with_specs=True)
    assert "a" not in asked   # the chosen reviewer is kept free to review
