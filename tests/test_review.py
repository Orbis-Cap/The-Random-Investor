"""Second-AI review (protocol section 4d): rounds, corrections, disputes, Test 7, and who reviews."""
import json, os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "jobs"))
import review


def combo(results=("fail", "pass", "pass", "pass", "pass", "pass", "pass")):
    tests = [dict(id=i + 1, name=f"T{i + 1}", result=r, one_liner="x", reasoning="r", votes=[r] * 3,
                  **({"failed_steps": [1]} if r == "fail" else {})) for i, r in enumerate(results)]
    return dict(tests=tests, overall="pass" if all(r == "pass" for r in results) else "fail", disagreements=[])


def check(run, kind, corpus=None):   # stand-in for research.check: a Fail must name its steps
    return [f"test {t['id']}: a fail must name the decision steps that failed (failed_steps)"
            for t in run["tests"] if t["result"] == "fail" and not t.get("failed_steps")]


def agree():
    return {"tests": [{"id": i, "agree": True, "objections": [], "assessment": " ".join(["checked"] * 40)} for i in range(1, 8)], "summary": "fine"}


def objecting(tid, detail="Figure is wrong."):
    r = agree(); r["tests"][tid - 1] = {"id": tid, "agree": False, "objections": [{"kind": "wrong_figure", "detail": detail, "where": "history"}], "assessment": " ".join(["checked"] * 40)}
    return r


class Script:
    """A fake ask(): answers from a queue per model, and records who was asked what."""
    def __init__(self, answers):
        self.answers, self.calls = answers, []

    def __call__(self, prov, model, prompt):
        spec = f"{prov}:{model}"
        self.calls.append((spec, "review" if "review another AI" in prompt else "answer"))
        q = self.answers.get(spec)
        if not q:
            raise RuntimeError(spec + " 429")
        a = q.pop(0)
        if isinstance(a, Exception):
            raise a
        return json.dumps(a)


CHAIN = ["gemini:g1", "gemini:g2", "openrouter:o-70b", "openrouter:openrouter/free"]
USED = ["gemini:g1", "gemini:g1", "gemini:g1"]


def run(answers, c=None, used=USED):
    s = Script(answers)
    out, rec = review.review("RULES", {"p": 1}, c or combo(), used, "entry", CHAIN, s, json.loads, check, "", pause=0, log=lambda *a: None)
    return out, rec, s


class TestReview(unittest.TestCase):
    def test_reviewer_is_another_model_and_provider_first(self):
        self.assertEqual(review.pick_reviewer(CHAIN, USED), ["openrouter:o-70b", "gemini:g2"])
        self.assertNotIn("openrouter:openrouter/free", review.pick_reviewer(CHAIN, ["gemini:g1"]))

    def test_agreed_at_once(self):
        out, rec, s = run({"openrouter:o-70b": [agree()]})
        self.assertEqual((rec["outcome"], len(rec["rounds"]), rec["reviewer"]), ("agreed", 1, "openrouter:o-70b"))
        self.assertEqual(out["overall"], "fail")

    def test_correction_accepted_then_agreed(self):
        reply = {"answers": [{"id": 2, "objection": 0, "accept": True, "reply": "Right, the margin is below the median."}],
                 "revised_tests": [{"id": 2, "result": "fail", "one_liner": "Margins trail peers.", "reasoning": "...", "failed_steps": [3]}]}
        out, rec, s = run({"openrouter:o-70b": [objecting(2), agree()], "gemini:g1": [reply]})
        self.assertEqual(rec["outcome"], "agreed"); self.assertEqual(rec["changed"], [2])
        self.assertEqual(out["tests"][1]["result"], "fail"); self.assertEqual(out["tests"][1]["revised_from"], "pass")
        self.assertEqual([c[1] for c in s.calls], ["review", "answer", "review"])
        self.assertEqual(s.calls[1][0], "gemini:g1")   # the researcher answers

    def test_same_objections_kept_after_answers_is_a_stalemate(self):
        no = {"answers": [{"id": 3, "objection": 0, "accept": False, "reply": "The pack shows it; history.roe."}], "revised_tests": []}
        out, rec, s = run({"openrouter:o-70b": [objecting(3), objecting(3)], "gemini:g1": [no]})
        self.assertEqual(rec["outcome"], "disputed"); self.assertEqual(rec["disputed"], [3])
        self.assertTrue(rec["rounds"][-1]["kept_unchanged"]); self.assertTrue(out["tests"][2]["disputed"])
        self.assertEqual([c[1] for c in s.calls], ["review", "answer", "review"])   # ends early: saves free quota
        self.assertEqual(review.rounds_of_questions(rec), 1)

    def test_reviewer_has_the_last_word_after_round_five(self):
        n = review.MAX_ROUNDS
        no = {"answers": [{"id": 3, "objection": 0, "accept": False, "reply": "No."}], "revised_tests": []}
        objs = [objecting(3, f"Point {i}.") for i in range(n)]
        out, rec, s = run({"openrouter:o-70b": objs + [objecting(3, "Still point 4."), ], "gemini:g1": [no] * n})
        self.assertEqual([c[1] for c in s.calls], ["review", "answer"] * n + ["review"])
        self.assertTrue(rec["rounds"][-1]["final"]); self.assertEqual(rec["outcome"], "disputed"); self.assertEqual(rec["disputed"], [3])
        self.assertEqual(review.rounds_of_questions(rec), n)
        # the same exchange, but the reviewer withdraws at its final look: agreed
        out, rec, s = run({"openrouter:o-70b": [objecting(3, f"Point {i}.") for i in range(n)] + [agree()], "gemini:g1": [no] * n})
        self.assertEqual(rec["outcome"], "agreed"); self.assertEqual(rec["disputed"], [])

    def test_final_look_cannot_raise_new_objections(self):
        n = review.MAX_ROUNDS
        no = {"answers": [{"id": 3, "objection": 0, "accept": False, "reply": "No."}], "revised_tests": []}
        out, rec, s = run({"openrouter:o-70b": [objecting(3, f"Point {i}.") for i in range(n)] + [objecting(5, "New point.")], "gemini:g1": [no] * n})
        self.assertEqual(rec["outcome"], "agreed"); self.assertNotIn("disputed", out["tests"][4])

    def test_last_round_objection_accepted_is_not_disputed(self):
        no = {"answers": [{"id": 3, "objection": 0, "accept": False, "reply": "No."}], "revised_tests": []}
        yes = {"answers": [{"id": 3, "objection": 0, "accept": True, "reply": "Right."}],
               "revised_tests": [{"id": 3, "result": "fail", "one_liner": "x", "reasoning": "r", "failed_steps": [2]}]}
        n = review.MAX_ROUNDS
        out, rec, s = run({"openrouter:o-70b": [objecting(3, f"Point {i}.") for i in range(n)] + [agree()], "gemini:g1": [no] * (n - 1) + [yes]})
        self.assertEqual(rec["outcome"], "agreed"); self.assertEqual(rec["disputed"], []); self.assertEqual(rec["changed"], [3])
        self.assertNotIn("disputed", out["tests"][2])

    def test_a_lost_reviewer_or_researcher_is_incomplete_not_a_stalemate(self):
        no = {"answers": [{"id": 3, "objection": 0, "accept": False, "reply": "No."}], "revised_tests": []}
        with self.assertRaises(review.Incomplete):   # every reviewer out of quota in round 2
            run({"openrouter:o-70b": [objecting(3)], "gemini:g1": [no]})
        with self.assertRaises(review.Incomplete):   # the researcher can't answer
            run({"openrouter:o-70b": [objecting(3)], "gemini:g1": [RuntimeError("429")]})
        with self.assertRaises(review.Incomplete):   # no final look possible
            n = review.MAX_ROUNDS
            run({"openrouter:o-70b": [objecting(3, f"Point {i}.") for i in range(n)], "gemini:g1": [no] * n})

    def test_every_reviewer_is_named(self):
        out, rec, s = run({"openrouter:o-70b": [objecting(2), RuntimeError("429")], "gemini:g2": [agree()],
                           "gemini:g1": [{"answers": [{"id": 2, "accept": False, "reply": "No."}], "revised_tests": []}]})
        self.assertEqual(rec["reviewers"], ["openrouter:o-70b", "gemini:g2"])

    def test_test7_result_never_changes(self):
        reply = {"answers": [{"id": 7, "accept": True}], "revised_tests": [{"id": 7, "result": "fail", "reasoning": "changed my mind"}]}
        out, rec, s = run({"openrouter:o-70b": [objecting(7), agree()], "gemini:g1": [reply]})
        self.assertEqual(out["tests"][6]["result"], "pass"); self.assertEqual(out["tests"][6]["reasoning"], "changed my mind")

    def test_correction_that_fails_the_checks_is_not_applied(self):
        bad = {"answers": [{"id": 2, "accept": True}], "revised_tests": [{"id": 2, "result": "fail", "reasoning": "no steps named"}]}
        out, rec, s = run({"openrouter:o-70b": [objecting(2), agree()], "gemini:g1": [bad]})
        self.assertEqual(out["tests"][1]["result"], "pass")
        self.assertTrue(rec["rounds"][0]["refused_revisions"])

    def test_unaccepted_revision_is_ignored(self):
        sneaky = {"answers": [{"id": 2, "accept": False, "reply": "No."}], "revised_tests": [{"id": 4, "result": "fail", "failed_steps": [1]}]}
        out, rec, s = run({"openrouter:o-70b": [objecting(2), agree()], "gemini:g1": [sneaky]})
        self.assertEqual(out["tests"][3]["result"], "pass")

    def test_no_second_model_means_nothing_posted(self):
        with self.assertRaises(RuntimeError):
            run({})
        out, rec, s = run({"gemini:g2": [agree()]})   # the next model is tried when the first is busy
        self.assertEqual(rec["reviewer"], "gemini:g2")


if __name__ == "__main__":
    unittest.main()


class TestSilenceIsNotAgreement(unittest.TestCase):
    def test_an_empty_or_reasonless_review_is_not_counted(self):
        import outside
        self.assertTrue(outside._review_problem({}, "review"))
        self.assertTrue(outside._review_problem({"tests": [{"id": i, "agree": False, "objections": []} for i in range(1, 7)]}, "review"))
        self.assertTrue(outside._review_problem({"tests": [{"id": i, "agree": True, "objections": []} for i in range(1, 7)]}, "review"))
        self.assertIsNone(outside._review_problem(agree(), "review"))
