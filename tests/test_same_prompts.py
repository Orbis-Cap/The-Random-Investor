"""The owner's own AI gets the prompts the free AIs get. Every request the jobs send is caught here as it goes out, and
compared, letter for letter, with the desk's downloads: the file of unfinished parts (jobs/outside.py) and the desk's Ask
box (api/_ask.js). If either side is changed alone, this fails."""
import json, os, re, subprocess, sys
import pytest
from test_outside import CID, LONG, ROOT, SHORT, WORKING, Box, a_test, answer, desk, review_of, run_of   # noqa: F401 (desk is a fixture)
import common, models, outside, plain, prompts, research, review

LINE = re.escape(outside.LINE)


def parts_of(text):
    """{part id: its request} of a downloaded file."""
    got = re.findall(rf'{LINE}\nPART "(\w+)": [^\n]*\n{LINE}\n(.*?)(?=\n\n{LINE}\nPART |\Z)', text, re.S)
    assert got
    end = prompts.text("outside_writeup" if "write-up" in text[:3000] else "outside_research").split("{{TASKS}}")[1]
    code = re.search(r"TRI-[A-Z2-7]{8}", text).group(0)
    last = got[-1][1]
    tail = end.replace("{{CODE}}", code)
    assert last.endswith(tail)
    return dict(got[:-1] + [(got[-1][0], last[:len(last) - len(tail)])])


def test_the_research_file_asks_what_the_bots_and_the_review_bot_get(desk, monkeypatch):
    sent = []

    def ask(prov, model, prompt):   # every model answers the short check and nothing else
        if prompt == research.PING:
            return "{}"
        sent.append(prompt)
        raise RuntimeError("HTTP Error 503")
    monkeypatch.setattr(research, "ask", ask)
    desk.run()
    got, shared = parts_of(desk.file()), research.build_prompt(desk.pack_now(), "entry")
    assert list(got) == ["warren", "munger", "abacus"] and shared in desk.file()
    assert {x.replace(outside.ABOVE, shared) for x in got.values()} == set(sent)
    desk.upload("Claude Opus 5", answer(desk.status()["file"]["code"], dict(warren=run_of(), munger=run_of(), abacus=run_of())))
    sent.clear(); desk.run()
    got, shared = parts_of(desk.file()), review._head(research.PROTOCOL, research.blind(desk.pack_now()))
    assert list(got) == ["review"] and shared in desk.file()
    assert {got["review"].replace(outside.ABOVE + "\n\n", shared)} == set(sent)


@pytest.fixture
def words(monkeypatch, tmp_path):
    """A finished verdict with two headings and no write-ups, and free AIs that take the request and fail."""
    box, sent = Box(), []

    def ask(prov, model, prompt):
        sent.append(prompt)
        raise RuntimeError("took too long")
    for o, k, v in ((outside, "STORE", box), (models, "choose", lambda: dict(chain=["gemini:gemini-4-one"])), (research, "ask", ask),
                    (plain, "sources", lambda *a, **k: {}), (plain, "company_name", lambda p: "Acme Widgets"), (plain, "ROOT", str(tmp_path)), (common, "ROOT", str(tmp_path))):
        monkeypatch.setattr(o, k, v)
    for k, v in (("TRI_PAUSE", "0"), ("TRI_BOT_ROUNDS", "1"), ("TRI_CHECK_ROUNDS", "0")):
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(sys, "argv", ["plain.py", "--missing", "--id", CID])
    plain._DEAD.clear(); plain._OWN.clear(); plain.OWN_NOTES.clear()
    d = tmp_path / "research" / CID; os.makedirs(d)
    tests = [dict(id=i, result="pass", reasoning="[company] sells it. " + WORKING, one_liner="Plain shop.", evidence=[], missing=["pay table"]) for i in (1, 2)]
    path = str(d / "2026-12-20-entry.json")
    json.dump(dict(company=dict(name="Acme Widgets Inc", ticker="ACME"), figures=[dict(test=2, metric="margin", value=0.4, peer_median=0.2)]), open(d / "2026-12-20-pack.json", "w"))
    rounds = [dict(assessments={str(i): dict(assessment="[company] is fine. " + WORKING, checked=[]) for i in (1, 2)},
                   objections=[dict(id=1, objections=[dict(kind="other", detail="Is it plain? " + WORKING)])], answers=[dict(id=1, accept=False, reply="It is. " + WORKING)])]
    json.dump(dict(kind="entry", judged_at={"date": "2026-12-20"}, models=["gemini:gemini-4-one"], pack_file="2026-12-20-pack.json",
                   runs=[dict(role=w, tests=tests, overall=dict(summary="Fine.")) for w in outside.ROLES], combined=dict(tests=tests, summaries=["Fine."]), review=dict(rounds=rounds)), open(path, "w"))

    class W:
        def run(self):
            sent.clear(); plain._DEAD.clear(); plain.main()
            return json.loads(box.f[("main", f"pending-runs/{CID}-writeups-status.json")])

        def file(self):
            return box.f[("main", f"pending-runs/{CID}-writeups-file.txt")]

        def upload(self, st, parts):
            box.f[("comments", f"desk/uploads/{CID}-writeups-1.json")] = json.dumps(dict(ai="Claude Opus 5", at="2026-12-25T00:00:00Z", texts=[answer(st["file"]["code"], parts)]))
    w = W(); w.path, w.sent, w.box = path, sent, box
    return w


def test_the_write_up_file_asks_what_every_writer_gets(words):
    words.run()
    got = parts_of(words.file())
    assert list(got) == ["short", "warren", "munger", "abacus", "review", "format"]
    for pid, ask in got.items():
        assert pid == "format" or ask in words.sent, f"part {pid} differs from what a free AI is sent"
    assert "Acme" in got["warren"]
    # an answer the checks refuse: the next file says why, in the words a free AI is told
    st = json.loads(words.box.f[("main", f"pending-runs/{CID}-writeups-status.json")])
    words.upload(st, dict(warren=dict(tests=dict(understand=SHORT, moat="Pass."), long=dict(understand=LONG, moat=LONG[:2]))))
    words.run(); words.run()   # and it stays until the part is done
    got = parts_of(words.file())["warren"]
    ask, why = got.split(plain.retry_text([]))
    assert ask in words.sent and "[understand]" not in ask and why.startswith("moat: ") and "moat long: " in why
    words.box.f.clear()
    # part way: the same headings are asked for, on both sides, and nothing that is finished
    json.dump(dict(role="buffett", model="x", tests=dict(understand=SHORT), long=dict(understand=LONG)), open(plain.bot_file(words.path, "buffett"), "w"))
    json.dump(dict(model="x", tests=dict(understand=SHORT, moat=SHORT), long=dict(understand=LONG[:4], moat=LONG[:4]), tags=dict(understand="Plain as bread", moat="A sturdy moat")),
              open(words.path.replace(".json", "-plain.json"), "w"))
    words.run()
    got = parts_of(words.file())
    for pid, ask in got.items():
        assert pid == "format" or ask in words.sent, f"part {pid} differs from what a free AI is sent"
    assert "[understand]" not in got["warren"] and "[moat]" in got["warren"] and "Already written, and kept as they are: understand, moat." in got["short"]


def test_a_figure_written_as_the_house_rules_ask_is_not_refused():
    ok = plain.allowed("Revenue was $1,656.6 million; the limit is $120k; it paid $5 million.")
    assert {"1.7", "1.66", "120000"} <= ok and "0.01" not in ok


def test_a_summary_may_open_with_the_verdict_word_like_every_other_text(words):
    """Refused before, so the overall summary stayed open on nearly every company."""
    st = words.run()
    points = ["The shop sells one plain product.", "Customers come back every year.", "It earns a steady return."]
    words.upload(st, dict(short=dict(summary=dict(headline="Pass. A plain shop that earns its keep.", points=points + ["One. Two."], closer="Bread sells on rainy days too."))))
    why = next(r["why"] for r in words.run()["last_upload"]["refused"] if "summary" in r["what"])
    assert "headline" not in why and "point 4: 2 words, 2 sentences (want 1 sentence, at most 23 words)" in why


def finish(path):
    json.dump(dict(model="x", needs_check=True, tests=dict(understand=SHORT, moat=SHORT), long=dict(understand=LONG[:4], moat=LONG[:4]), gaps=dict(understand=["x"], moat=["x"]),
                   tags=dict(understand="Plain as bread", moat="A sturdy moat"), summary=dict(headline="Pass. Plain.", points=["a b", "c d", "e f"], closer="Fine.")), open(path.replace(".json", "-plain.json"), "w"))
    for w in (*outside.ROLES, "review"):
        json.dump(dict(role=w, model="x", needs_check=True, tests=dict(understand=SHORT, moat=SHORT), long=dict(understand=LONG, moat=LONG)), open(plain.bot_file(path, w), "w"))
    json.dump(dict(blocks={x["key"]: dict(lead="x", points=[]) for x in plain.raw_texts(path)}), open(plain.format_file(path), "w"))


def test_the_fact_check_can_be_done_by_file_too(words):
    """The page waits for the fact check, so my own AI can do it: the same request, the same handling of its answer."""
    finish(words.path)
    os.remove(plain.format_file(words.path))   # the texts to lay out are asked for once the bots' write-ups are there
    words.run()
    got = parts_of(words.file())
    assert list(got) == ["format"] and got["format"] in words.sent
    finish(words.path)
    st = words.run()
    got = parts_of(words.file())
    assert [(p["label"], p["yours"]) for p in st["pending"]] == [("The fact check", True)] and list(got) == ["check"] and got["check"] in words.sent
    # an answer in the wrong shape is refused and says so; a good one lets the page go up, but for what it flags
    words.upload(st, dict(check=dict(fine=True)))
    st = words.run()
    assert plain.check_state(words.path) == "unchecked" and [r["what"] for r in st["last_upload"]["refused"]] == ["The fact check"] and "format" in st["last_upload"]["refused"][0]["why"]
    words.upload(st, dict(check=dict(problems=[dict(id="munger.moat.short", kind="company", why="It opened in 2020.")])))
    st = words.run()
    assert plain.check_state(words.path) == "ok" and st["last_upload"]["accepted"] == ["The fact check"]
    # what it flagged comes back in the next file with the reason, in the free AIs' own words for it
    assert [p["label"] for p in st["pending"]] == ["Munger Bot's write-up, Durable advantage"]
    ask = parts_of(words.file())["munger"]
    assert "It opened in 2020." in ask and ask == plain.bot_request(words.path, "munger", "Acme Widgets", ["moat"])


def test_a_fact_check_of_older_texts_is_not_used(words):
    finish(words.path)
    st = words.run()
    d = json.load(open(plain.bot_file(words.path, "munger"))); d["tests"]["moat"] = SHORT.replace("sells", "makes"); json.dump(d, open(plain.bot_file(words.path, "munger"), "w"))
    words.upload(st, dict(check=dict(problems=[])))
    st = words.run()
    assert plain.check_state(words.path) == "unchecked" and "changed since" in st["last_upload"]["refused"][0]["why"]


def test_the_files_follow_a_changed_prompt(words, desk, monkeypatch):
    """A prompt edited on the desk is in the downloads after "plain.py --files", with a new time in the name; no AI is asked."""
    monkeypatch.setattr(outside, "STORE", words.box); desk.box = words.box
    words.run(); desk.run()
    text = lambda k: words.box.f[("main", f"pending-runs/{CID}-{k}-file.txt")]
    before = {k: text(k) for k in ("writeups", "entry")}
    real = prompts.text
    monkeypatch.setattr(prompts, "text", lambda n: real(n) + (" NEW WORDS" if n in ("writeup_munger", "lens_munger") else ""))
    monkeypatch.setattr(research, "ask", lambda *a: pytest.fail("no AI may be asked"))
    monkeypatch.setattr(outside, "now", lambda: "2027-01-01T00:00:00Z")
    monkeypatch.setattr(sys, "argv", ["plain.py", "--files"]); plain.main()
    for k in before:
        st = json.loads(words.box.f[("main", f"pending-runs/{CID}-{k}-status.json")])
        assert "NEW WORDS" not in before[k] and text(k).count("NEW WORDS") == 1 and st["file"]["at"] == "2027-01-01T00:00:00Z"


def test_the_desk_ask_box_sends_what_the_bots_get():
    """api/_ask.js against jobs/research.py and jobs/review.py, on the evidence files in the repo and a kept copy, and on awkward numbers and letters."""
    import glob, tempfile
    # the repo's own evidence files, and a kept copy so the check runs while the live record has none yet
    files = (sorted(glob.glob(os.path.join(ROOT, "research", "CIK*", "*-pack-blinded.json")))[:5]
             + [os.path.join(ROOT, "tests", "fixtures", "verisign", "2026-12-30-pack-blinded.json")])
    with tempfile.TemporaryDirectory() as t:
        odd = os.path.join(t, "odd.json")
        json.dump({"a": 1.0, "b": [], "c": {}, "d": "é “x” \\ \" , : \n €😀\u007f", "e": [1e-07, -0.0, 1e22, None, True], "k, : ": 12345678901234567890}, open(odd, "w"), indent=1)
        raw = os.path.join(t, "raw.json")
        json.dump({"d": "é €😀"}, open(raw, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
        js = """import "%s/tests/_prompts_stub.mjs"; import fs from "node:fs"; import { createHash } from "node:crypto";
          const { verdictPrompt, questionPrompt, LENSES } = await import("%s/api/_ask.js");
          const sha = t => createHash("sha256").update(t, "utf8").digest("hex"), out = {}, rules = fs.readFileSync("%s/research/PROTOCOL.md", "utf8");
          for (const f of process.argv.slice(1)) { const p = fs.readFileSync(f, "utf8"); out[f] = [await questionPrompt(rules, p, "moat", "Will it last?")].map(sha);
            for (const l of LENSES) for (const k of ["entry", "review"]) out[f].push(sha(await verdictPrompt(rules, p, l, k))); }
          console.log(JSON.stringify(out));""" % (ROOT, ROOT, ROOT)
        got = json.loads(subprocess.run(["node", "--input-type=module", "-e", js, *files, odd, raw], capture_output=True, text=True, check=True).stdout)
        real = lambda pack, kind: prompts.render("research_task", PROTOCOL=research.PROTOCOL, PACK=json.dumps(pack), KIND=kind)
        for f in [*files, odd, raw]:
            pack = json.load(open(f, encoding="utf-8"))
            want = [prompts.render("desk_question", RULES_AND_EVIDENCE=review._head(research.PROTOCOL, pack), TOPIC="Test 2, Lasting advantage (section 2 of the research rules, Test 2)", QUESTION="Will it last?")]
            want += [research.with_role(real(pack, k), role) for role in research.ROLES for k in ("entry", "review")]
            assert got[f] == [outside.sha(x) for x in want], os.path.basename(f)
    assert files


def test_the_site_checks_the_same_originals_as_the_jobs():
    js = open(os.path.join(ROOT, "api", "_prompts.js"), encoding="utf-8").read()
    pins = dict(re.findall(r'"([\w.]+)": "([0-9a-f]{64})"', js))
    assert len(pins) == 8 and all(prompts.PINS[k] == v for k, v in pins.items())
