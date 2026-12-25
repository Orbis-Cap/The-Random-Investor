"""Finishing research with an AI the owner uses, by file (jobs/outside.py, protocol 4e): finished parts are kept and never
replaced, the file asks only for what is left, an uploaded answer passes the same checks, and the Review Bot stays a
different AI. The private repo is a dictionary here; no AI and no network is asked."""
import datetime as dt, glob, json, os, sys
import pytest
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "jobs"), os.path.join(ROOT, "tools")]
import irsite, models, outside, plain, research, review

CID = "CIK0009999999"
SENTENCE = "The Company sells one plain product to many small customers and the figures show it earning a steady return above its peers. "


class Box(outside.Store):
    def __init__(self):
        self.f = {}

    def on(self):
        return True

    def read(self, path, ref):
        return self.f.get((ref, path))

    def names(self, folder, ref):
        return {p[len(folder) + 1:]: "s" for r, p in self.f if r == ref and p.startswith(folder + "/")}

    def write(self, path, ref, text, message):
        self.f[(ref, path)] = text
        return True

    def drop(self, path, ref, message):
        self.f.pop((ref, path), None)


def a_test(i, result="pass", bad=False):
    steps = " ".join(f"Step {n} is met. " + SENTENCE * 3 for n in range(1, research.STEPS.get(i, 1) + 1))
    t = dict(id=i, result=result, failed_steps=[1] if result == "fail" else [], one_liner="A plain shop that earns its keep.",
             reasoning="too short" if bad else "This kind of business is read through its lens. " + steps + SENTENCE * 8, evidence=[dict(claim="x", doc="10-K", location="Item 1", quote="")], missing=[])
    if i in research.METHOD_QS:
        t["method_answers"] = {q: "yes" for q in research.METHOD_QS[i]}
    return t


def run_of(ids=range(1, 8), bad=(), **kw):
    return dict(tests=[a_test(i, bad=i in bad, **kw) for i in ids], overall=dict(summary="Fine."))


def review_of(obj=()):
    return dict(tests=[dict(id=i, agree=i not in obj, objections=[dict(kind="wrong_figure", detail="The margin is wrong.", where="figures")] if i in obj else [],
                            assessment=SENTENCE * 3, checked=[]) for i in range(1, 8)], summary="Checked.")


def answer(code, parts):
    return json.dumps({"tri_answer": code, "parts": parts})


@pytest.fixture
def desk(monkeypatch, tmp_path):
    """A company with no research yet. free: what each free model answers (a list, used in order), else it is out (429)."""
    box, free, asked = Box(), {}, []
    monkeypatch.setattr(outside, "STORE", box)

    def ask(prov, model, prompt):
        if prompt == research.PING:
            if free.get(model):
                return "{}"
            raise RuntimeError("HTTP Error 429")
        if not free.get(model):
            raise RuntimeError("HTTP Error 429")
        asked.append((model, prompt))
        return json.dumps(free[model].pop(0))
    monkeypatch.setattr(research, "ask", ask)
    monkeypatch.setattr(models, "choose", lambda: dict(chain=["gemini:gemini-4-one", "openrouter:big-70b"]))
    monkeypatch.setattr(models, "calibrated", lambda info, used=None: all(u.startswith("gemini:") for u in used or []))   # only the Gemini model passed calibration
    packs = []

    def pack(cid, date, price, comp=None):
        packs.append(date)
        return dict(company=dict(name="Acme Widgets Inc", ticker="ACME", sic="1"), test7=dict(result="pass"), figures=[], documents={})
    monkeypatch.setattr(research, "evidence_pack", pack)
    monkeypatch.setattr(irsite, "save", lambda d: None)
    monkeypatch.setattr(research, "ROOT", str(tmp_path))
    os.makedirs(tmp_path / "research", exist_ok=True)
    json.dump(dict(chain=[]), open(tmp_path / "research" / "models-in-use.json", "w"))
    monkeypatch.setenv("TRI_PAUSE", "0"); monkeypatch.setenv("TRI_INBOX", "1"); monkeypatch.setenv("TRI_STOP_FILE", str(tmp_path / "why.txt"))
    for v in ("TRI_RESEARCH_MODEL", "TRI_REVIEW_MODEL"):
        monkeypatch.delenv(v, raising=False)

    class D:
        def run(self, kind="entry", *more):
            research.DEAD.clear(); research.BUSY.clear()
            monkeypatch.setattr(sys, "argv", ["research.py", CID, "--kind", kind, "--price", "10", *more])
            try:
                research.main()
                return None
            except SystemExit as e:
                return str(e)

        def upload(self, ai, *texts, kind="entry", n=[0]):
            n[0] += 1
            box.f[("comments", f"desk/uploads/{CID}-{kind}-{n[0]:05d}.json")] = json.dumps(dict(ai=ai, at="2026-12-23T00:00:00Z", texts=list(texts)))

        def status(self, kind="entry"):
            return json.loads(box.f[("main", f"pending-runs/{CID}-{kind}-status.json")])

        def file(self, kind="entry"):
            return box.f[("main", f"pending-runs/{CID}-{kind}-file.txt")]

        def pack_now(self):
            return pack(CID, "", 10)

        def verdict(self):
            f = glob.glob(str(tmp_path / "inbox" / "*.json"))
            return json.load(open(f[0])) if f else None

        def record(self):
            return json.load(open(tmp_path / self.verdict()["file"]))
    d = D(); d.box, d.free, d.asked, d.packs = box, free, asked, packs
    proto = research.PROTOCOL
    yield d
    research.PROTOCOL = proto


def test_nothing_free_then_my_ai_then_the_free_ai_finishes(desk):
    why = desk.run()
    assert "kept" in why and desk.verdict() is None
    st = desk.status(); code = st["file"]["code"]
    assert [p["label"] for p in st["pending"]] == ["Warren Bot, all 7 tests", "Munger Bot, all 7 tests", "Abacus Bot, all 7 tests", "Review Bot"]
    text = desk.file()
    assert code in text and "Acme" not in text and "ACME" not in text and "ACME" not in st["file"]["name"] and st["file"]["name"].endswith("UTC.txt")
    assert text.count("Two outcomes only") == 1                    # the rules and the evidence stand in it once, not per part
    # Warren Bot whole, Munger Bot with a faulty Test 4, Abacus Bot missing; wrapped in chat, a trailing comma, a fence
    a = "Here you go!\n```json\n" + answer(code, dict(warren=run_of(), munger=run_of(bad=[4])))[:-2] + ",}}\n```\nHope it helps."
    desk.upload("Claude Opus 5", a)
    assert "kept" in desk.run()
    st = desk.status(); up = st["last_upload"]
    assert up["ai"] == "Claude Opus 5" and up["accepted"][0].startswith("Warren Bot, tests 1, 2") and up["refused"][0]["what"] == "Munger Bot, test 4"
    assert "250 words" in up["refused"][0]["why"]
    assert [p["label"] for p in st["pending"]][:2] == ["Munger Bot, test 4", "Abacus Bot, all 7 tests"]
    assert 'PART "warren"' not in desk.file() and "Write only these" in desk.file() and st["file"]["code"] != code
    assert not [k for k in desk.box.f if k[0] == "comments"]       # the upload was read and removed
    # the free AI is back: it writes only Munger's Test 4 and Abacus Bot, then another free AI reviews
    desk.free.update({"gemini-4-one": [run_of(result="fail"), run_of()], "big-70b": [review_of()]})
    assert desk.run() is None
    ev, rec = desk.verdict(), desk.record()
    assert ev["result"] == "pass" and ev["calibrated"] is False
    assert ev["done_by"][:3] == [dict(part="Warren Bot", by=["own:Claude Opus 5"]), dict(part="Munger Bot", by=["own:Claude Opus 5", "gemini:gemini-4-one"]), dict(part="Abacus Bot", by=["gemini:gemini-4-one"])]
    assert ev["model"] == "own:Claude Opus 5,own:Claude Opus 5,gemini:gemini-4-one"
    munger = rec["runs"][1]
    assert munger["tests_by"]["4"] == "gemini:gemini-4-one" and munger["tests"][3]["result"] == "fail" and munger["tests"][2]["result"] == "pass"
    assert len(desk.packs) == 1                                    # one evidence pack from first to last


def test_the_free_bots_are_done_and_my_ai_reviews(desk):
    desk.free["gemini-4-one"] = [run_of(), run_of(), run_of()]
    assert "Review Bot" in desk.run()
    st = desk.status()
    assert [p["label"] for p in st["pending"]] == ["Review Bot, round 1"] and st["not_ai"] == ["gemini-4-one"] and len(st["done"]) == 3
    code = st["file"]["code"]
    # the same AI, or one that can't be told apart from it, can't check its own work
    for same in ("Gemini", "Gemini 4 One", "google gemini app"):
        desk.upload(same, answer(code, dict(review=review_of())))
        desk.run()
        assert "different AI" in desk.status()["last_upload"]["refused"][0]["why"], same
    desk.upload("ChatGPT GPT-6", answer(code, dict(review=dict(tests=review_of()["tests"][:3]))))
    desk.run()
    assert "leaves out tests 4, 5, 6, 7" in desk.status()["last_upload"]["refused"][0]["why"]
    # it objects: the bots' own AI has to answer, and it is out, so the desk waits for it and offers no file
    desk.upload("ChatGPT GPT-6", answer(code, dict(review=review_of([3]))))
    desk.run()
    st = desk.status()
    assert st["pending"][0]["label"] == "Answers to the Review Bot, round 1" and not st["pending"][0]["yours"] and st["file"] is None
    # next day it answers; the reviewer's second look comes from the owner's AI again
    desk.free["gemini-4-one"] = [dict(answers=[dict(id=3, objection=0, accept=False, reply="It matches.")], revised_tests=[])]
    desk.run()
    st = desk.status(); assert st["pending"][0]["label"] == "Review Bot, round 2" and "It matches." in desk.file()
    desk.upload("ChatGPT GPT-6", answer(st["file"]["code"], dict(review=review_of())))
    assert desk.run() is None
    ev = desk.verdict()
    assert ev["review"]["reviewer"] == "own:ChatGPT GPT-6" and ev["review"]["rounds"] == 1
    assert ev["done_by"][3:] == [dict(part="Review Bot", by=["own:ChatGPT GPT-6"]), dict(part="Answers to the Review Bot", by=["gemini:gemini-4-one"])] and ev["model"].count("gemini-4-one") == 3
    assert sum(1 for m, p in desk.asked) == 4                      # three bots and one answer; nothing was asked twice


def test_finished_parts_are_never_replaced(desk):
    desk.free["gemini-4-one"] = [run_of(result="fail")]
    desk.run()
    code = desk.status()["file"]["code"]
    st = outside.load(CID, "entry")
    assert not outside.missing_tests(st, "buffett")
    kept, no = outside.add_tests(st, "buffett", run_of(), "own:Claude Opus 5", research.check, None)
    assert kept == [] and st["runs"]["buffett"]["tests"]["1"]["result"] == "fail"
    desk.upload("Claude Opus 5", answer(code, dict(warren=run_of(), munger=run_of())))
    desk.run()
    st = desk.status()
    assert {"what": "A part called warren", "why": "the file didn't ask for it"} in st["last_upload"]["refused"]
    assert outside.load(CID, "entry")["runs"]["buffett"]["by"]["1"] == "gemini:gemini-4-one"


def test_a_free_answer_with_faults_keeps_its_good_tests(desk):
    desk.free["gemini-4-one"] = [run_of(bad=[2]), run_of(bad=[2, 5])]
    desk.run()
    assert desk.status()["pending"][0]["label"] == "Warren Bot, test 2"


def test_kept_for_as_long_as_it_takes_but_not_for_another_draw(desk):
    st = outside.new_state("entry", "2026-12-01", 1, {}, "P", "4.0", "c")
    evs = [dict(type="draw", id=CID, date="2026-12-01")]
    assert outside.outdated(st, evs, CID, "2027-06-01") is None
    assert "drawn again" in outside.outdated(st, evs + [dict(type="draw", id=CID, date="2027-01-05")], CID, "2027-06-01")
    assert "on the record" in outside.outdated(st, evs + [dict(type="ai_verdict", id=CID, research_state=st["state_id"])], CID, "2026-12-02")
    old = outside.new_state("review", "2026-12-01", 1, {}, "P", "4.0", "c")
    assert outside.outdated(old, evs, CID, "2026-12-30") is None and "90 days" in outside.outdated(old, evs, CID, "2027-06-01")


def test_a_kept_file_that_cant_be_read_stops_the_job(desk, monkeypatch):
    desk.run()
    monkeypatch.setattr(desk.box, "read", lambda *a: (_ for _ in ()).throw(OSError("down")))
    assert "throw them away" in desk.run()


def test_an_answer_for_another_company_or_of_no_use_changes_nothing(desk):
    desk.run()
    desk.upload("Claude Opus 5", answer("TRI-AAAAAAAA", dict(warren=run_of())), "I can't help with that.")
    desk.run()
    up = desk.status()["last_upload"]
    assert up["accepted"] == [] and "isn't one of this company's files" in up["refused"][0]["why"] and "no answer" in up["refused"][1]["why"]
    desk.upload("", answer(desk.status()["file"]["code"], dict(warren=run_of())))
    desk.run()
    assert "which AI" in desk.status()["last_upload"]["refused"][0]["why"]


def test_odd_shapes_are_refused_not_a_crash(desk):
    desk.run()
    code = desk.status()["file"]["code"]
    odd = dict(tests=[dict(id=1, result="pass", reasoning=["x"], evidence="none", method_answers=[1]), 7, None, dict(id="Test 2", result={}, one_liner=3)])
    desk.upload("Claude Opus 5", answer(code, dict(warren=odd, munger="no", abacus=[1])))
    assert "kept" in desk.run() and desk.status()["last_upload"]["accepted"] == []


def test_a_cut_off_answer_keeps_its_whole_tests():
    whole = answer("TRI-ABCDEFGH", dict(warren=run_of(), munger=run_of()))
    cut = whole[:whole.index('"munger"') + 9000]
    got = outside.read_answer("Sure:\n" + cut)
    assert len(got["parts"]["warren"]["tests"]) == 7 and 0 < len(got["parts"]["munger"]["tests"]) < 7
    assert outside.read_answer("no json") is None and outside.read_answer('{"tri_answer": "X"}') is None


def test_who_is_the_same_ai():
    same = outside.same_ai
    assert same("own:Gemini", "gemini:gemini-4-helium") and same("own:Gemini 4 Helium", "gemini:gemini-4-helium-preview")
    assert not same("own:Gemini 3 Pro", "gemini:gemini-4-helium") and not same("own:Claude Opus 5", "gemini:gemini-4-helium")
    assert same("own:Claude", "own:Claude Opus 5") and not same("gemini:a", "openrouter:b")
    assert outside.own_spec("  Claude, Opus <5>\n") == "own:Claude Opus 5" and outside.own_spec("") is None
    assert "openrouter:x-70b" in review.pick_reviewer(["gemini:gemini-4-one", "openrouter:x-70b"], ["own:Gemini"])
    assert review.pick_reviewer(["gemini:gemini-4-one"], ["own:Gemini"]) == []


def test_no_token_keeps_nothing(monkeypatch):
    monkeypatch.delenv("TRI_PRIVATE_TOKEN", raising=False)
    assert outside.load(CID, "entry") is None and outside.keep(CID, dict(kind="entry")) is False and outside.uploads_for(CID, "entry") == []


# ---------------------------------------------------------------- the plain-words write-ups
WORKING = "Step 1 is met. " + "The Company sells one plain product to many small customers and earns 24% on its capital each year. " * 12
SHORT = "Pass. The shop sells one plain product to many small customers. It has done so for years, and nobody needs a manual to follow it."
LONG = [dict(point=f"Point {w}", detail="The company sells one plain product to many small customers, so the way it earns its money is easy to follow.") for w in ("one", "two", "three", "four", "five", "six", "seven")]


def test_writeups_only_missing_headings_and_never_a_finished_one(monkeypatch, tmp_path):
    import prompts
    box = Box()
    monkeypatch.setattr(outside, "STORE", box)
    monkeypatch.setattr(models, "choose", lambda: dict(chain=["gemini:gemini-4-one"]))

    def out(*a):
        raise RuntimeError("HTTP Error 429")
    monkeypatch.setattr(research, "ask", out)
    monkeypatch.setattr(plain, "sources", lambda *a, **k: {})
    monkeypatch.setattr(plain, "company_name", lambda p: "Acme Widgets")
    monkeypatch.setattr(plain, "ROOT", str(tmp_path))
    import common
    monkeypatch.setattr(common, "ROOT", str(tmp_path))
    monkeypatch.setenv("TRI_PAUSE", "0"); monkeypatch.setenv("TRI_BOT_ROUNDS", "1")
    plain._DEAD.clear(); plain._OWN.clear(); plain.OWN_NOTES.clear()
    d = tmp_path / "research" / CID; os.makedirs(d)
    tests = [dict(id=i, result="pass", reasoning=WORKING, one_liner="Plain shop.", evidence=[], missing=[]) for i in (1, 2)]
    path = str(d / "2026-12-20-entry.json")
    json.dump(dict(kind="entry", judged_at={"date": "2026-12-20"}, models=["gemini:gemini-4-one"], runs=[dict(role="buffett", tests=tests, overall=dict(summary="Fine."))],
                   combined=dict(tests=tests, summaries=["Fine."])), open(path, "w"))
    done = "Pass. Written by a free AI before, and kept."
    json.dump(dict(role="buffett", model="gemini:gemini-4-one", tests=dict(understand=done), long=dict(understand=LONG)), open(plain.bot_file(path, "buffett"), "w"))
    argv = ["plain.py", "--missing", "--id", CID]
    monkeypatch.setattr(sys, "argv", argv); plain.main()
    st = json.loads(box.f[("main", f"pending-runs/{CID}-writeups-status.json")])
    warren = [p["label"] for p in st["pending"] if p["label"].startswith("Warren")]
    assert warren == ["Warren Bot's write-up, Durable advantage"] and "Warren Bot's write-up, Understandability" in [x["label"] for x in st["done"]]
    # the answer tries to replace the finished heading as well, and brings the missing one
    reply = dict(tests=dict(understand=SHORT, moat=SHORT), long=dict(understand=LONG[::-1], moat=LONG))
    box.f[("comments", f"desk/uploads/{CID}-writeups-1.json")] = json.dumps(dict(ai="Claude Opus 5", at="2026-12-23T00:00:00Z", texts=[answer(st["file"]["code"], dict(warren=reply))]))
    os.makedirs(tmp_path / "requests" / "plain"); json.dump(dict(id=CID), open(tmp_path / "requests" / "plain" / f"{CID}.json", "w"))
    plain._DEAD.clear(); monkeypatch.setattr(sys, "argv", ["plain.py", "--missing", "--asked"]); plain.main()
    got = json.load(open(plain.bot_file(path, "buffett")))
    assert got["tests"]["understand"] == done and got["long"]["understand"] == LONG
    assert got["tests"]["moat"] == SHORT and "own:Claude Opus 5" in got["model"]
    st = json.loads(box.f[("main", f"pending-runs/{CID}-writeups-status.json")])
    assert st["last_upload"]["accepted"] == ["Warren Bot's write-up, Durable advantage"] and not [p for p in st["pending"] if p["label"].startswith("Warren")]
    assert not [k for k in box.f if k[0] == "comments"] and not os.listdir(tmp_path / "requests" / "plain")
    # the fact check gave up on a finished heading: it is held back from the page, so the desk offers it, with what was wrong
    sid = "buffett.understand.short"
    text = {x["id"]: x["text"] for x in plain.statements(path)}[sid]
    json.dump(dict(checked_by="x", tries=plain.CHECK_TRIES, statements_sha=plain._sha([x["text"] for x in plain.statements(path)]),
                   flagged={sid: dict(why="It opened in 2020.", sha=plain._sha(text))}), open(plain.check_file(path), "w"))
    plain._DEAD.clear(); monkeypatch.setattr(sys, "argv", argv); plain.main()
    st = json.loads(box.f[("main", f"pending-runs/{CID}-writeups-status.json")])
    assert "Warren Bot's write-up, Understandability" in [p["label"] for p in st["pending"]]
    assert "It opened in 2020." in box.f[("main", f"pending-runs/{CID}-writeups-file.txt")]
    box.f[("comments", f"desk/uploads/{CID}-writeups-2.json")] = json.dumps(dict(ai="Claude Opus 5", at="2026-12-23T00:00:00Z", texts=[answer(st["file"]["code"], dict(warren=dict(tests=dict(understand=SHORT, moat=done), long=dict(understand=LONG))))]))
    plain._DEAD.clear(); plain.main()
    got = json.load(open(plain.bot_file(path, "buffett")))
    assert got["tests"]["understand"] == SHORT and got["tests"]["moat"] == SHORT and got["needs_check"]
    st = json.loads(box.f[("main", f"pending-runs/{CID}-writeups-status.json")])
    assert plain.check_state(path) == "unchecked" and any(p["label"] == "The fact check" and not p["yours"] for p in st["pending"])   # not shown before a check
