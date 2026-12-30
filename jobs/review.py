"""Second-AI review of a verdict, before it is posted (protocol section 4d).

A different model (the reviewer) reads the research rules, the same blinded evidence pack, the
combined verdict and the three runs behind it (Buffett, Munger and mechanical lenses, protocol 0e), and questions it: invented rules, wrong figures, quotes that aren't in the pack,
results that don't follow from the decision steps, evidence called missing that is there. The model
that wrote the first run (the researcher) answers each objection, for all three runs: it accepts and corrects the test, or
rejects it and says why. Then the reviewer looks again. Up to MAX_ROUNDS rounds of questions.

The owner's rule: the two AIs must reach consensus. Only an agreed verdict is posted.
  - Agreement: the verdict is posted as revised, marked "reviewed and agreed".
  - No agreement after the last round: NO verdict is posted. The stalemate is recorded (an
    ai_no_consensus event with the whole exchange), and the owner can run the research again or decide alone.
  - The researcher answers every round, the last one included, and the reviewer always has the last word:
    after the last round's answers it takes a final look and keeps or withdraws each objection (no new
    ones). A test is "disputed" only when the reviewer kept its objection after reading the answer.
  - If the reviewer repeats exactly the same objections after reading the answers, more rounds won't
    change anything: that is the stalemate, and the review ends early (saves free quota).
  - Test 7 is the script's: its result never changes; only its reasoning can be questioned.
  - A correction must pass the same checks as any run (research.check); one that fails is not applied.
  - If either AI can't be reached at any point (quota, outage), the review is INCOMPLETE, not a
    stalemate: nothing is recorded and the job can be run again (Incomplete is raised). The steps already
    finished are on the tape, so the next try goes on from there.
Every message of the exchange is kept in the research file.
"""
import copy, datetime as dt, hashlib, json, time

MAX_ROUNDS = 5
KINDS = ("invented_rule", "wrong_figure", "unsupported_quote", "step_not_followed", "missing_evidence", "other")
FIELDS = ("id", "name", "result", "one_liner", "reasoning", "failed_steps", "missing", "evidence", "steps")


def for_review(combo):
    """The verdict as the reviewer sees it: each test's call and its own words, no vote counts."""
    return [{k: t[k] for k in FIELDS if k in t} for t in combo["tests"]]


def _head(protocol, pack):
    return (protocol + "\n\n# Evidence pack (computed by the script; do not recalculate)\n```json\n" + json.dumps(pack) + "\n```\n\n")


class Incomplete(RuntimeError):
    """One of the two AIs couldn't be reached: the review didn't finish, so nothing is recorded. It names the step that is
    open: who has to answer, in which round, the step's key on the tape, and prompt(head), its question with any head."""
    def __init__(self, msg, who="reviewer", rnd=1, final=False, key="", prompt=None):
        super().__init__(msg)
        self.who, self.rnd, self.final, self.key, self.prompt = who, rnd, final, key, prompt


RUN_FIELDS = ("id", "result", "failed_steps", "one_liner", "reasoning")
LENS = {"buffett": "Warren Buffett (lens 1)", "munger": "Charlie Munger (lens 2)", "mechanical": "the mechanical judge (lens 3)"}


def the_runs(runs):
    """The three researchers' own calls, each labelled with its lens (section 0e), for the reviewer to read."""
    out = []
    for n, r in enumerate(runs or [], 1):
        if isinstance(r, dict) and isinstance(r.get("tests"), list):
            out.append({"run": n, "lens": LENS.get(r.get("role"), "none"),
                        "tests": [{k: t[k] for k in RUN_FIELDS if k in t} for t in r["tests"] if isinstance(t, dict)]})
    return out


def reviewer_prompt(protocol, pack, combo, history, rnd, final=False, runs=None, head=None):
    past = ""
    if history:
        past = ("\nEarlier rounds (your objections and the researcher's answers):\n<history>\n" + json.dumps(history) + "\n</history>\n"
                "Keep an objection only if the answer doesn't settle it. Withdraw it otherwise.\n")
    if final:
        past += ("\nThis is your FINAL look. The researcher has answered your last objections and there are no more rounds. "
                 "Don't raise new objections. For each earlier objection, keep it (the answer doesn't settle it) or withdraw it.\n")
    title = "final look" if final else f"round {rnd} of {MAX_ROUNDS}"
    lens_part, run_block = "", ""
    if the_runs(runs):
        lens_part = ("\nThe verdict combines three researchers, each reading through its own lens (section 0e): Warren Buffett, Charlie Munger "
                     "and the mechanical judge. Their own calls are below. Read all of them. Where they split, check that the combined result "
                     "follows from the decision steps and the evidence, whichever lens reached it. If any run let its lens add a rule or "
                     "threshold the rules don't have, and that shaped the combined verdict, object (invented_rule).")
        run_block = "\n<researchers>\n" + json.dumps(the_runs(runs)) + "\n</researchers>"
    import prompts
    return prompts.render("review", RULES_AND_EVIDENCE=head or _head(protocol, pack), TITLE=title, THREE_RESEARCHERS=lens_part, EARLIER_ROUNDS=past,
                          OBJECTION_KINDS="|".join(KINDS), VERDICT=json.dumps(for_review(combo)), RESEARCHERS=run_block)


def researcher_prompt(protocol, pack, combo, objections, history=None, panel=False, head=None):
    who = ("\nThe verdict combines three researchers' runs (section 0e: Buffett, Munger and the mechanical judge). You answer for all "
           "three, under the rules alone and with no lens of your own.") if panel else ""
    past = ("\nEarlier rounds (the objections and your answers), so your answers stay consistent:\n<history>\n" + json.dumps(history) + "\n</history>\n") if history else ""
    import prompts
    return prompts.render("answer", RULES_AND_EVIDENCE=head or _head(protocol, pack), PANEL_NOTE=who, EARLIER_ROUNDS=past,
                          VERDICT=json.dumps(for_review(combo)), OBJECTIONS=json.dumps(objections))


def assessments_of(rev):
    """The reviewer's own write-up of each test (Review Bot on the site): {id: {"assessment", "checked"}}."""
    out = {}
    for t in rev.get("tests") or []:
        if not isinstance(t, dict):
            continue
        try:
            tid = int(t.get("id"))
        except (TypeError, ValueError):
            continue
        a = str(t.get("assessment") or "").strip()
        if 1 <= tid <= 7 and a:
            ck = [c for c in (t.get("checked") or []) if isinstance(c, dict)][:12]
            out[str(tid)] = {"assessment": a[:4000], "checked": [{k: str(c.get(k, ""))[:400] for k in ("doc", "location", "quote")} for c in ck]}
    return out


def latest_assessments(rec):
    """Each test's newest assessment across the rounds (the final look may cover only the tests still in question)."""
    out = {}
    for rd in (rec or {}).get("rounds") or []:
        out.update(rd.get("assessments") or {})
    return out


def objections_of(rev):
    out = []
    for t in rev.get("tests", []) if isinstance(rev, dict) else []:
        try:
            tid = int(t.get("id"))
        except (TypeError, ValueError):
            continue
        obs = [o for o in (t.get("objections") or []) if isinstance(o, dict) and str(o.get("detail", "")).strip()]
        if obs and not t.get("agree", False) and 1 <= tid <= 7:
            out.append({"id": tid, "objections": [{"kind": o.get("kind") if o.get("kind") in KINDS else "other",
                                                   "detail": str(o["detail"])[:800], "where": str(o.get("where", ""))[:200]} for o in obs[:5]]})
    return out


def apply_revisions(combo, reply, kind, check, corpus, pack):
    """Corrected tests that pass the protocol checks replace the old ones. Returns (new combo, applied ids, refused)."""
    new = copy.deepcopy(combo)
    applied, refused = [], []
    accepted = {int(a.get("id")) for a in reply.get("answers", []) if isinstance(a, dict) and a.get("accept") and str(a.get("id", "")).isdigit()}
    for rt in reply.get("revised_tests", []) if isinstance(reply.get("revised_tests"), list) else []:
        if not isinstance(rt, dict) or not str(rt.get("id", "")).isdigit():
            continue
        tid = int(rt["id"])
        if tid not in accepted or not 1 <= tid <= len(new["tests"]):
            continue
        old = new["tests"][tid - 1]
        cand = {**old, **{k: rt[k] for k in FIELDS if k in rt and k not in ("id", "name")}}
        if tid == 7:
            cand["result"] = old["result"]   # the script decides Test 7
        trial = {"tests": [cand if t["id"] == tid else t for t in new["tests"]]}
        try:
            errs = [e for e in check(trial, kind, corpus) if e.startswith(f"test {tid}")]
        except Exception as e:   # a correction of the wrong shape is refused like any other faulty one
            errs = [f"test {tid}: not in the asked format ({type(e).__name__})"]
        if errs:
            refused.append({"id": tid, "why": "; ".join(errs[:3])})
            continue
        if cand["result"] != old["result"]:
            cand["revised_from"] = old["result"]
        new["tests"][tid - 1] = cand
        applied.append(tid)
    new["overall"] = "pass" if all(t["result"] == "pass" for t in new["tests"]) else "fail"
    return new, applied, refused


def models_base(spec):
    import models
    return models.base_model(spec)


def pick_reviewer(chain, used, dead=()):
    """A model other than the ones that wrote the verdict, best first; another provider is preferred."""
    import outside
    wrote = {models_base(u) for u in used}
    provs = {u.split(":", 1)[0] for u in used}
    import models
    others = [c for c in chain if models_base(c) not in wrote and not any(outside.same_ai(c, u) for u in used) and c not in dead and not c.endswith("openrouter/free")
              and (not c.startswith("openrouter:") or models.capable(c.split(":", 1)[1]))]   # no small model signs off a verdict
    return sorted(others, key=lambda c: c.split(":", 1)[0] in provs)   # other provider first; stable keeps rank


def _same(a, b):
    """Two sets of objections say the same thing (same tests, kinds and words)."""
    key = lambda obs: sorted((o["id"], x["kind"], " ".join(x["detail"].lower().split())) for o in obs for x in o["objections"])
    return key(a) == key(b)


def step_key(who, *what):
    """Names one step of the review by what was asked (the verdict, the round, the objections), not by the prompt's wording,
    so a finished step still counts after a prompt is edited on the desk."""
    return hashlib.sha256(json.dumps([who, *what], sort_keys=True).encode()).hexdigest()


def review(protocol, pack, combo, used, kind, chain, ask, parse, check, corpus, pause=4.0, log=print, runs=None, tape=None, writers=None):
    """Run the review. Returns (final combo, record). Raises Incomplete when either AI can't be reached.
    tape: the finished steps of an earlier try, in order; they are read back instead of asked again, and each new answer is
    added. writers: every AI that wrote any part of the verdict (default: used); none of them can be the reviewer."""
    researcher = used[0]
    candidates = pick_reviewer(chain, writers or used)
    history, rounds, current = [], [], combo
    state = {"reviewer": None, "reviewers": []}
    tape = [] if tape is None else tape
    at = [0]

    def step(who, key, live):
        """The next answer: from the tape when this very step is on it, else asked now and added to it."""
        i = at[0]; at[0] += 1
        if i < len(tape) and tape[i].get("who") == who and tape[i].get("key") == key:
            return tape[i]["reply"], tape[i]["spec"]
        del tape[i:]
        reply, spec = live()
        tape.append(dict(who=who, key=key, spec=spec, reply=reply, at=dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")))
        return reply, spec

    def call(spec, prompt):
        time.sleep(pause)
        p, m = spec.split(":", 1)
        return parse(ask(p, m, prompt))

    def ask_reviewer(rnd, final=False):
        cur = state["reviewer"]
        key = step_key("reviewer", rnd, final, for_review(current), history)
        prompt = lambda head=None, c=current, h=list(history): reviewer_prompt(protocol, pack, c, h, rnd, final=final, runs=runs, head=head)

        def live():
            text = prompt()
            for sweep in range(2 if candidates else 0):   # free models are often busy for a minute: one more pass after a wait
                if sweep:
                    log(f"  every reviewer was busy; waiting {15 * pause:.0f}s and asking once more")
                    time.sleep(15 * pause)
                for spec in ([cur] if cur in candidates else []) + [c for c in candidates if c != cur]:
                    try:
                        rev = call(spec, text)
                        import outside   # silence is not agreement: only a complete review counts (critic 136)
                        why = outside._review_problem(rev, kind)
                        if why:
                            raise ValueError(f"an incomplete review ({why})")
                        return rev, spec
                    except Exception as e:
                        log(f"  reviewer {spec}: {e}")
            raise Incomplete("no second model could answer the review; nothing is posted (run it again later)", "reviewer", rnd, final, key, prompt)
        rev, spec = step("reviewer", key, live)
        state["reviewer"] = spec
        if spec not in state["reviewers"]:
            state["reviewers"].append(spec)
        return rev

    def ask_researcher(rnd, obs):
        key = step_key("researcher", rnd, for_review(current), obs, history)
        prompt = lambda head=None, c=current, h=list(history): researcher_prompt(protocol, pack, c, obs, h, panel=bool(the_runs(runs)), head=head)

        def live():
            try:
                if researcher.startswith("own:"):
                    raise RuntimeError("it is an AI the owner uses, so its answer comes by file")
                reply = call(researcher, prompt())
                if not isinstance(reply, dict):
                    raise ValueError("not the answer shape")
                return reply, researcher
            except Exception as e:
                raise Incomplete(f"the researcher ({researcher}) couldn't answer round {rnd}: {str(e)[:200]}; nothing is posted",
                                 "researcher", rnd, False, key, prompt)
        return step("researcher", key, live)[0]

    final_obs = None
    for rnd in range(1, MAX_ROUNDS + 1):
        rev = ask_reviewer(rnd)
        obs = objections_of(rev)
        entry = {"round": rnd, "reviewer": state["reviewer"], "summary": str(rev.get("summary", ""))[:400], "objections": obs,
                 "assessments": assessments_of(rev)}
        log(f"  review round {rnd} by {state['reviewer']}: {sum(len(o['objections']) for o in obs)} objection(s)")
        if not obs:
            rounds.append(entry); final_obs = []
            break
        if rounds and _same(obs, rounds[-1]["objections"]):
            # The reviewer read the answers and kept every objection word for word: more rounds won't move it
            entry["kept_unchanged"] = True
            rounds.append(entry); final_obs = obs
            log("  the reviewer kept the same objections after reading the answers: stalemate")
            break
        reply = ask_researcher(rnd, obs)
        current, applied, refused = apply_revisions(current, reply, kind, check, corpus, pack)
        entry["answers"] = [{"id": a.get("id"), "objection": a.get("objection"), "accept": bool(a.get("accept")), "reply": str(a.get("reply", ""))[:800]}
                            for a in reply.get("answers", []) if isinstance(a, dict)]
        entry["revised"], entry["refused_revisions"] = applied, refused
        rounds.append(entry)
        history.append({"round": rnd, "objections": obs, "answers": entry["answers"], "revised_tests": applied})

    if final_obs is None:
        # The researcher answered the last round; the reviewer gets the last word on those objections only
        asked = {o["id"] for o in rounds[-1]["objections"]}
        rev = ask_reviewer(MAX_ROUNDS + 1, final=True)
        final_obs = [o for o in objections_of(rev) if o["id"] in asked]
        rounds.append({"round": MAX_ROUNDS + 1, "final": True, "reviewer": state["reviewer"],
                       "summary": str(rev.get("summary", ""))[:400], "objections": final_obs, "assessments": assessments_of(rev)})
        log(f"  final look by {state['reviewer']}: kept {sum(len(o['objections']) for o in final_obs)} objection(s)")

    disputed = sorted({o["id"] for o in final_obs})
    changed = sorted({t["id"] for t in current["tests"] if t.get("revised_from")})
    for t in current["tests"]:
        if t["id"] in disputed:
            t["disputed"] = next(o["objections"] for o in final_obs if o["id"] == t["id"])
    record = {"reviewer": state["reviewer"], "reviewers": state["reviewers"], "researcher": researcher, "rounds": rounds, "max_rounds": MAX_ROUNDS,
              "outcome": "disputed" if disputed else "agreed", "disputed": disputed, "changed": changed,
              "overall_before": combo["overall"], "overall_after": current["overall"]}
    return current, record


def rounds_of_questions(rec):
    """Rounds in which the researcher answered (the reviewer's final look isn't a round of questions)."""
    return sum(1 for r in rec["rounds"] if r.get("answers") is not None)
