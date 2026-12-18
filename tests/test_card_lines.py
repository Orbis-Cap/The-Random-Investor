"""Company cards show plain words: the plain retelling's line, never a one-liner with inside words."""
import json, os, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "tools"), os.path.join(ROOT, "jobs")]
import tri, research


def test_plain_line_wins_and_raw_jargon_is_dropped():
    d = tempfile.mkdtemp(dir=os.path.join(ROOT, "research"))
    try:
        rel = os.path.relpath(os.path.join(d, "v.json"), ROOT)
        json.dump({"tests": {"predict": "Fail. Only five years of results exist. A young bridge."}}, open(os.path.join(d, "v-plain.json"), "w"))
        ver = {"file": rel, "tests": {"predict": {"one_liner": "Only 5 years; protocol needs 7."},
                                      "moat": {"one_liner": "Step 3 failed on Method C."},
                                      "balance": {"one_liner": "Net cash, no debt."}}}
        assert tri.card_lines(ver) == {"predict": "Only five years of results exist.", "moat": "", "balance": "Net cash, no debt."}
    finally:
        import shutil; shutil.rmtree(d)


def test_check_refuses_inside_words_in_one_liner():
    run = {"tests": [{"id": 6, "result": "pass", "one_liner": "Only 5 years of data; the protocol needs 7."}]}
    assert any("inside word (protocol)" in e for e in research.check(run, "entry"))
