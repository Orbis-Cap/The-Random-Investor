"""Every test heading gets its tag line: partial plain files are filled in, and a stock line stands in meanwhile."""
import json, os, sys, shutil, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "jobs"), os.path.join(ROOT, "tools")]
import plain, models


def test_partial_file_is_kept_filled_and_listed_until_complete(monkeypatch):
    d = tempfile.mkdtemp()
    try:
        path = os.path.join(d, "2026-12-18-entry.json")
        json.dump({"combined": {"tests": [{"id": 1, "result": "pass", "reasoning": "r"}, {"id": 3, "result": "fail", "reasoning": "r"}]}}, open(path, "w"))
        pf = path.replace(".json", "-plain.json")
        json.dump({"model": "gemini:x", "tests": {"understand": "Pass. Easy.", "economics": "Fail. Thin."}, "tags": {"understand": "Toll bridge of gold"},
                   "long": {"understand": [], "economics": []}, "summary": {"headline": "h"}}, open(pf, "w"))
        assert plain.incomplete(path)
        monkeypatch.setattr(models, "choose", lambda: {"chain": []})   # no model answers today
        monkeypatch.setattr(plain, "sources", lambda p: {})               # offline: no filing links
        assert plain.write(path, "Co")
        out = json.load(open(pf))
        assert out["tags"] == {"understand": "Toll bridge of gold", "economics": "Returns run thin"}
        assert out["tags_fallback"] == ["economics"] and out["tests"]["economics"] == "Fail. Thin."
        assert plain.incomplete(path)          # the daily job keeps asking for a model-written tag
    finally:
        shutil.rmtree(d)
