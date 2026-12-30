"""Protocol section 0e: run 1 reads as Buffett, run 2 as Munger, run 3 as the mechanical judge; the reviewer reads all three."""
import json, os, sys, unittest
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "jobs"))
import research, review, models


def a_run(result="pass"):
    return {"tests": [dict(id=i, result=result, one_liner="Sells soap to everyone.", evidence=[{"quote": "x"}],
                           method_answers={"A1": "x"}, **({"failed_steps": [1]} if result == "fail" else {})) for i in range(1, 8)]}


class Lenses(unittest.TestCase):
    def test_protocol_describes_all_three_lenses(self):
        for words in ("## 0e.", "Lens 1: Warren Buffett", "Lens 2: Charlie Munger", "Lens 3: The mechanical judge",
                      "the rule wins", "How the reviewer uses the lenses"):
            self.assertIn(words, research.PROTOCOL)

    def test_each_run_gets_its_own_lens_and_the_same_rules(self):
        asked = []

        def fake_ask(prov, model, prompt):
            asked.append(prompt)
            return json.dumps(a_run())
        old = (research.ask, research.check, models.choose)
        research.ask, research.check = fake_ask, lambda *a, **k: []
        models.choose = lambda: {"chain": ["gemini:g1", "openrouter:o-70b"]}
        os.environ["TRI_PAUSE"] = "0"
        try:
            runs, used = research.run_models("RULES AND PACK", "entry", with_specs=True)
        finally:
            research.ask, research.check, models.choose = old
        self.assertEqual([r["role"] for r in runs], ["buffett", "munger", "mechanical"])
        self.assertTrue(all(p.startswith("RULES AND PACK") for p in asked))
        self.assertIn("Warren Buffett", asked[0]); self.assertIn("Charlie Munger", asked[1]); self.assertIn("mechanical judge", asked[2])
        self.assertTrue(all("the rule wins" in p for p in asked))

    def test_combined_verdict_names_which_lens_cast_each_vote(self):
        runs = [dict(a_run("pass"), role="buffett"), dict(a_run("fail"), role="munger"), dict(a_run("pass"), role="mechanical")]
        combo = research.combine(runs, {"test7": {"result": "pass"}}, "entry")
        t1 = combo["tests"][0]
        self.assertEqual(t1["votes"], ["pass", "fail", "pass"]); self.assertEqual(t1["vote_roles"], ["buffett", "munger", "mechanical"])
        self.assertEqual(t1["result"], "pass")   # majority, as before
        self.assertNotIn("vote_roles", review.for_review(combo)[0])   # the reviewer judges the evidence, not the tally

    def test_reviewer_reads_all_three_runs_and_researcher_answers_for_all(self):
        runs = [dict(a_run(), role=r) for r in research.ROLES]
        combo = research.combine(runs, {"test7": {"result": "pass"}}, "entry")
        p = review.reviewer_prompt("RULES", {"p": 1}, combo, [], 1, runs=runs)
        for lens in ("Warren Buffett (lens 1)", "Charlie Munger (lens 2)", "the mechanical judge (lens 3)", "<researchers>", "invented_rule"):
            self.assertIn(lens, p)
        self.assertIn("no lens of your own", review.researcher_prompt("RULES", {}, combo, [], panel=True))
        self.assertNotIn("<researchers>", review.reviewer_prompt("RULES", {"p": 1}, combo, [], 1))   # older callers unchanged


    def test_runs_leave_the_other_provider_free_to_review(self):
        """Keep one strong model free for review. A busy model is skipped by later runs only."""
        import urllib.error

        def fake_ask(prov, model, prompt):
            if model == "g0":
                raise urllib.error.HTTPError("u", 429, "busy", {}, None)
            if "review another AI" in prompt:
                return json.dumps({"tests": [{"id": i, "agree": True, "objections": [], "assessment": " ".join(["checked"] * 40)} for i in range(1, 8)], "summary": "ok"})
            return json.dumps(a_run())
        old = (research.ask, research.check, models.choose, models.capable)
        research.ask, research.check = fake_ask, lambda *a, **k: []
        models.choose = lambda: {"chain": ["gemini:g0", "gemini:g1", "openrouter:o-70b"]}
        models.capable = lambda m: True
        os.environ["TRI_PAUSE"] = "0"; os.environ["TRI_BEST_TRIES"] = "1"
        research.DEAD.clear(); research.BUSY.clear()
        try:
            runs, used = research.run_models("P", "entry", with_specs=True)
            self.assertEqual(used, ["gemini:g1"] * 3)                       # the other provider is not used to write
            self.assertIn("gemini:g0", research.BUSY); self.assertNotIn("gemini:g0", research.DEAD)
            combo, rec = research.reviewed({"test7": {"result": "pass"}}, research.combine(runs, {"test7": {"result": "pass"}}, "entry"), used, "entry", "P", runs)
            self.assertEqual(rec["reviewer"], "openrouter:o-70b")
        finally:
            research.ask, research.check, models.choose, models.capable = old
            research.DEAD.clear(); research.BUSY.clear(); os.environ["TRI_BEST_TRIES"] = "5"

    def test_a_model_that_times_out_twice_is_not_asked_by_the_later_bots(self):
        calls = []

        def fake_ask(prov, model, prompt):
            calls.append(model)
            if model == "slow":
                raise TimeoutError("The read operation timed out")
            return json.dumps(a_run())
        old = (research.ask, research.check, models.choose, models.capable)
        research.ask, research.check = fake_ask, lambda *a, **k: []
        models.choose = lambda: {"chain": ["nvidia:slow", "cloudflare:quick"]}
        models.capable = lambda m: True
        os.environ["TRI_PAUSE"] = "0"; os.environ["TRI_BEST_TRIES"] = "1"
        research.DEAD.clear(); research.BUSY.clear(); research.SLOW.clear()
        try:
            runs, used = research.run_models("P", "entry", with_specs=True)
            self.assertEqual(used, ["cloudflare:quick"] * 3)
            self.assertEqual(calls.count("slow"), 2)   # two timeouts for the first bot, then never again
        finally:
            research.ask, research.check, models.choose, models.capable = old
            research.DEAD.clear(); research.BUSY.clear(); research.SLOW.clear(); os.environ["TRI_BEST_TRIES"] = "5"

    def test_reviewer_gets_a_second_pass_when_all_are_busy(self):
        import review as rv
        tries = []

        def ask(prov, model, prompt):
            tries.append(model)
            if len(tries) == 1:
                raise RuntimeError("429")
            return json.dumps({"tests": [{"id": i, "agree": True, "objections": [], "assessment": " ".join(["checked"] * 40)} for i in range(1, 8)], "summary": "ok"})
        runs = [dict(a_run(), role=r) for r in research.ROLES]
        combo = research.combine(runs, {"test7": {"result": "pass"}}, "entry")
        old = models.capable; models.capable = lambda m: True
        try:
            out, rec = rv.review("R", {}, combo, ["gemini:g1"] * 3, "entry", ["gemini:g1", "gemini:g2"], ask, json.loads,
                                 lambda *a, **k: [], "", pause=0, log=lambda *a: None, runs=runs)
        finally:
            models.capable = old
        self.assertEqual(tries, ["g2", "g2"]); self.assertEqual(rec["outcome"], "agreed")


    def test_the_best_models_are_waited_for(self):
        chain = ["gemini:g1", "gemini:g2", "gemini:g3", "openrouter:big-70b", "openrouter:other-40b", "openrouter:third-30b"]
        best = research.best_models(chain)
        self.assertEqual(best, {"gemini:g1", "gemini:g2", "openrouter:big-70b", "openrouter:other-40b"})
        seen = []
        ask = research.patient(lambda p, m, q: seen.append(research.PATIENT[0]) or "{}", best)
        os.environ["TRI_BEST_TRIES"] = "5"
        ask("gemini", "g1", "x"); ask("gemini", "g3", "x")
        self.assertEqual(seen, [5, None]); self.assertIsNone(research.PATIENT[0])


if __name__ == "__main__":
    unittest.main()
