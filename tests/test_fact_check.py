"""Critic items 10, 11, 22 and 35 (22 Dec): no published statement contradicts the figures, the company's own account or
another bot; figures are rounded the way people say them; terms of art are in plain words; sources are grouped, all kept."""
import json, os, shutil, sys, re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "jobs"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import plain  # noqa: E402

FIX = os.path.join(ROOT, "tests", "fixtures", "fact-check")   # own copies: Go live removes the test record's research

FIVE_YEARS = dict(span=5, sales_years=5, first="2021", last="2025", interest_cover=63.8)   # a short history that earns its interest 64 times over
NO_SALES = dict(span=10, sales_years=0, first="2017", last="2026")   # a mine being built: ten years of figures, no sales yet
VRSN = "research/CIK0001014473/2026-12-19-review-2.json"


def test_rule_catches_the_critics_examples():
    f = FIVE_YEARS
    assert plain.claim_problems("The ten-year average gross margin of 57.6% trails peers.", f)
    assert plain.claim_problems("It has infinite interest cover.", f)
    assert plain.claim_problems("With fewer than 5 years of history, there is no earning power.", NO_SALES)
    assert not plain.claim_problems("It lost money in each of the last ten years.", NO_SALES)


def test_rule_leaves_true_and_forward_looking_statements_alone(monkeypatch):
    monkeypatch.setattr(plain, "_cut_absence", lambda t, f: []); monkeypatch.setattr(plain, "_machinery", lambda t: [])   # their own tests cover these
    f = dict(span=5, first="2021", last="2025")
    for t in ("Over the next ten years the business should look the same.", "Registrations run for one- to ten-year terms.",
              "A five-year average gross margin of 57.6%.", "Buffett asks where the business will be in ten years."):
        assert plain.claim_problems(t, f) == [], t
    v = plain.facts_for(os.path.join(FIX, VRSN))
    assert v["span"] == 10
    flagged = {s["id"]: plain.claim_problems(s["text"], v) for s in plain.statements(os.path.join(FIX, VRSN))}
    flagged = {k: e for k, e in flagged.items() if e}
    # the one statement a rule proves wrong: the ten-year average gross margin given as if it were today's (critic 97)
    assert list(flagged) == ["review.moat.long.4"] and "latest year, 2025, was 88.2%" in flagged["review.moat.long.4"][0]


def figure_problems(text):
    """The figure styles reader_tidy should have fixed in a text a reader sees."""
    t, errs = str(text or ""), []
    m = re.search(r"\$?\d{1,3}(?:,\d{3}){2,}", t)
    if m:
        errs.append(f"figure written out in full: {m.group(0)} (round it, e.g. $2.1 billion, 4.3 million shares)")
    m = next((x for x in re.finditer(r"(\d+\.\d{2,})\s?%", t) if plain.round_pct(x.group(1), t, x.start(1)) != x.group(1)), None)
    if m:
        errs.append(f"percentage with two decimals: {m.group(0)} (one decimal at most)")
    m = re.search(r"(?<![\d.])0\.\d{2,4} of ", t)
    if m:
        errs.append(f"a share written as a decimal: {m.group(0).strip()} (write it as a percentage)")
    m = re.search(r"\b(down|fell|dropped|declined|lower)( by)? [\u2212\u2013-]\d", t, re.I)
    if m:
        errs.append(f"a fall with a minus sign: {m.group(0)} (the word already says it fell)")
    for pat, w in plain.PLAIN_TERMS[1:]:
        m = re.search(pat, t)
        if m:
            errs.append(f"jargon: {m.group(0)} (say '{w}')"); break
    return errs


def test_reader_tidy_rounds_and_says_it_plainly():
    t = plain.reader_tidy("VeriSign spent $2,107,200,000 while insiders sold 4,300,000 shares, 0.049 of diluted shares. "
                          "Margin was 85.54% and fell -10.0%; sales were down \u221213.2%. The MD&A gives an ROE of 4% and RSUs.")
    assert "$2.1 billion" in t and "4.3 million shares" in t and "4.9% of diluted shares" in t and "85.5%" in t
    assert "fell 10.0%" in t and "down 13.2%" in t and "MD&A" not in t and "ROE" not in t and "RSU" not in t
    assert "a return on equity" in t
    assert figure_problems(t) == []
    assert plain.reader_tidy("https://www.sec.gov/x/2,107,200,000") == "https://www.sec.gov/x/2,107,200,000"
    o = plain.reader_tidy_all({"detail": "$24,214,787", "quote": "Warren Buffett (2) 8,989,880 9.87 %", "url": "u"})
    assert o == {"detail": "$24.2 million", "quote": "Warren Buffett (2) 8,989,880 9.87 %", "url": "u"}


def _copy(tmp_path, rel):
    """A research file with its pack and write-ups, copied so the test can change them."""
    src = os.path.join(FIX, os.path.dirname(rel))
    dst = tmp_path / os.path.dirname(rel)
    dst.mkdir(parents=True)
    stem = os.path.basename(rel)[:-5]
    r = json.load(open(os.path.join(FIX, rel)))
    for n in os.listdir(src):
        if n.startswith(stem) or n == r.get("pack_file") or n == (r.get("pack_file") or "").replace("-pack.json", "-pack-blinded.json"):
            shutil.copy(os.path.join(src, n), dst / n)
    return str(dst / os.path.basename(rel))


def test_fact_check_flags_sends_back_and_the_page_holds_back(tmp_path, monkeypatch):
    monkeypatch.setattr(plain, "_cut_absence", lambda t, f: []); monkeypatch.setattr(plain, "_machinery", lambda t: [])   # their own tests cover these
    p = _copy(tmp_path, VRSN)
    st = plain.statements(p)
    target = next(s for s in st if s["who"] == "buffett" and s["key"] == "economics" and ".long." in s["id"])
    asked = []

    def fake_ask(prov, model, text):
        asked.append(text)
        assert "[" + target["id"] + "]" in text and "Business description" in text
        return {"problems": [{"id": target["id"], "kind": "company", "why": "VeriSign is itself the .com registry operator."},
                             {"id": "made.up.id", "why": "ignored"}]}
    monkeypatch.setattr(plain, "_ask", fake_ask)
    monkeypatch.setenv("TRI_PAUSE", "0")
    redo = plain.fact_check(p, "VeriSign")
    assert sorted(redo) == [("buffett", "economics"), ("review", "moat")] and len(asked) == 1   # review.moat: the rule (critic 97)
    saved = json.load(open(plain.check_file(p)))
    assert sorted(saved["flagged"]) == sorted([target["id"], "review.moat.long.4"]) and saved["flagged"][target["id"]]["sha"]
    # sent back: the heading leaves the bot's file, and its next request carries the reason
    assert "registry operator" in plain.bot_request(p, "buffett", "VeriSign", ["economics"]) and plain.feedback_text(p, "munger", plain.TESTS) == ""
    # the page leaves out a flagged statement whose text is unchanged, and says a point was left out
    import tri
    monkeypatch.setattr(tri, "ROOT", str(tmp_path))
    i = int(target["id"].rsplit(".", 1)[1])
    d = json.load(open(plain.bot_file(p, "buffett")))
    tests = {"economics": {"bots": [dict(role="buffett", long=list(d["long"]["economics"]), plain=d["tests"]["economics"])]}}
    assert tri.hold_back(tests, p) is False
    b = tests["economics"]["bots"][0]
    assert b["held"] and len(b["long"]) == len(d["long"]["economics"]) - 1 and d["long"]["economics"][i] not in b["long"]
    plain.drop_flagged(p, redo)
    d2 = json.load(open(plain.bot_file(p, "buffett")))
    assert "economics" not in d2["long"] and "economics" not in d2["tests"] and "understand" in d2["long"]
    # the reason stays with the heading until it is written again, even when a later check finds no AI answering
    monkeypatch.setattr(plain, "_ask", lambda *a: 1 / 0)
    plain.fact_check(p, "VeriSign")
    assert "registry operator" in plain.feedback_text(p, "buffett", ["economics"])
    json.dump(d, open(plain.bot_file(p, "buffett"), "w"))
    monkeypatch.setattr(plain, "_ask", lambda *a: {"problems": []})
    plain.fact_check(p, "VeriSign")
    assert plain.feedback_text(p, "buffett", ["economics"]) == ""


def test_published_pages_carry_no_contradiction_long_figure_or_jargon():
    folder = os.path.join(ROOT, "site", "data", "research")
    for n in (os.listdir(folder) if os.path.isdir(folder) else []):
        s = open(os.path.join(folder, n), encoding="utf-8").read()
        d = json.loads(s[s.index("={") + 1:s.rindex(";")])
        def walk(o, key=None):
            if isinstance(o, dict):
                for k, v in o.items():
                    if k not in ("reasoning", "working", "review", "summaries", "one_liner") and k not in plain.READER_SKIP:
                        walk(v, k)
            elif isinstance(o, list):
                for v in o:
                    walk(v, key)
            elif isinstance(o, str):
                assert not figure_problems(o), (n, key, o[:200])
                assert not re.search(r"\b(\w[\w' ]+) \(\1\)", o), (n, key, o[:200])
        walk(d)


def test_unchecked_write_ups_wait_and_are_retried(tmp_path, monkeypatch):
    """No AI could fact-check: nothing from the new write-ups is shown, no try is used, and the next run checks again."""
    monkeypatch.setattr(plain, "_cut_absence", lambda t, f: []); monkeypatch.setattr(plain, "_machinery", lambda t: [])   # their own tests cover these
    p = _copy(tmp_path, VRSN)
    for fp in [plain.bot_file(p, "buffett"), p.replace(".json", "-plain.json")]:
        d = json.load(open(fp)); d["needs_check"] = True; json.dump(d, open(fp, "w"))
    assert plain.check_state(p) == "unchecked" and plain.check_needed(p)

    def dead(prov, model, text):
        raise RuntimeError("429 Too Many Requests")
    monkeypatch.setattr(plain, "_ask", dead)
    monkeypatch.setenv("TRI_PAUSE", "0")
    called = []
    for fn in ("write", "write_bots", "format_pass"):
        monkeypatch.setattr(plain, fn, lambda *a, **k: called.append(1))
    plain.check_and_rewrite(p, "VeriSign")
    saved = json.load(open(plain.check_file(p)))
    assert saved["checked_by"] is None and saved.get("tries", 0) == 0 and not called
    assert plain.check_state(p) == "unchecked" and plain.check_needed(p)
    import tri
    monkeypatch.setattr(tri, "ROOT", str(tmp_path))
    d = json.load(open(plain.bot_file(p, "buffett")))
    tests = {"moat": {"plain": "Pass. x.", "bots": [dict(role="buffett", plain=d["tests"]["understand"], one_liner="raw", working_f={"lead": "w"})]}}
    assert tri.hold_back(tests, p) is True
    b = tests["moat"]["bots"][0]
    assert b["held"] == "unchecked" and not any(k in b for k in ("plain", "one_liner", "working_f")) and "plain" not in tests["moat"]
    # once an AI answers, it is shown
    monkeypatch.setattr(plain, "_ask", lambda *a: {"problems": []})
    plain.check_and_rewrite(p, "VeriSign")
    assert plain.check_state(p) == "ok"
    # one heading was sent back and no AI wrote it again: its old text stays, the flagged line stays hidden, and the next run tries again
    saved = json.load(open(plain.check_file(p)))
    assert list(saved["flagged"]) == ["review.moat.long.4"] and saved["tries"] == 0 and plain.check_needed(p) and list(plain.stuck(p)) == [("review", "moat")]
    assert "moat" in json.load(open(plain.bot_file(p, "review")))["long"]


def test_an_ai_check_stands_and_its_headings_are_written_again_on_a_busy_day(tmp_path, monkeypatch):
    """VeriSign, 26 Dec: an AI's check sent 14 headings back; no AI could write them again, and the next run asked for the same
    check again, got no answer, and the rule-only result replaced the AI's (every write-up hidden). Now the AI's check stands,
    and the next run starts by writing the flagged headings again."""
    p = _copy(tmp_path, VRSN)
    for fp in [plain.bot_file(p, "buffett"), p.replace(".json", "-plain.json")]:
        d = json.load(open(fp)); d["needs_check"] = True; json.dump(d, open(fp, "w"))
    monkeypatch.setenv("TRI_PAUSE", "0")
    st = plain.statements(p)
    target = next(s for s in st if s["who"] == "buffett" and s["key"] == "economics" and ".long." in s["id"])
    monkeypatch.setattr(plain, "_ask", lambda *a: {"problems": [{"id": target["id"], "kind": "figures", "why": "wrong year"}]})
    for fn in ("write", "write_bots", "format_pass"):
        monkeypatch.setattr(plain, fn, lambda *a, **k: None)   # no AI writes anything again
    plain.check_and_rewrite(p, "VeriSign")
    first = json.load(open(plain.check_file(p)))
    assert first["checked_by"] and target["id"] in first["flagged"] and first["tries"] == 0 and plain.check_state(p) == "ok"
    # the next run: no AI answers at all
    asked, wrote = [], []
    def dead(prov, model, text):
        asked.append(1); raise RuntimeError("429 Too Many Requests")
    monkeypatch.setattr(plain, "_ask", dead)
    monkeypatch.setattr(plain, "write_bots", lambda *a, **k: wrote.append(sorted(plain.owed(p))))
    plain.check_and_rewrite(p, "VeriSign")
    assert not asked                                        # the same check isn't asked for again
    assert wrote and ("buffett", "economics") in wrote[0]   # the flagged heading was sent to be written again first
    now = json.load(open(plain.check_file(p)))
    assert now["checked_by"] == first["checked_by"] and now["flagged"] == first["flagged"] and plain.check_state(p) == "ok"
    # and a rule-only check never replaces an AI's check of the same statements
    plain.fact_check(p, "VeriSign")
    assert json.load(open(plain.check_file(p)))["checked_by"] == first["checked_by"]


def test_a_rewritten_heading_waits_alone_for_its_check(tmp_path, monkeypatch):
    """27 Dec: after a rewrite, the next check found no AI, and the whole VeriSign page was hidden for one changed heading.
    Now what an AI checked and is unchanged stays on the page, its flags stand, and only the changed lines wait."""
    import tri
    p = _copy(tmp_path, VRSN)
    for fp in [plain.bot_file(p, "buffett"), p.replace(".json", "-plain.json")]:
        d = json.load(open(fp)); d["needs_check"] = True; json.dump(d, open(fp, "w"))
    monkeypatch.setenv("TRI_PAUSE", "0")
    st = plain.statements(p)
    flag = next(s for s in st if s["who"] == "buffett" and s["key"] == "moat" and ".long." in s["id"])
    monkeypatch.setattr(plain, "_ask", lambda *a: {"problems": [{"id": flag["id"], "kind": "figures", "why": "wrong"}]})
    plain.fact_check(p, "VeriSign")
    assert plain.unchecked_ids(p) == set()
    # Warren Bot's economics heading is written again, and no AI answers the next check
    d = json.load(open(plain.bot_file(p, "buffett")))
    d["long"]["economics"][0]["detail"] = "Cash returned to owners came from earnings and from cash on hand."
    json.dump(d, open(plain.bot_file(p, "buffett"), "w"))
    monkeypatch.setattr(plain, "_ask", lambda *a: 1 / 0)
    plain.fact_check(p, "VeriSign")
    saved = json.load(open(plain.check_file(p)))
    assert saved["checked_by"] is None and flag["id"] in saved["flagged"]       # the AI's flag on unchanged text stands
    assert plain.check_state(p) == "unchecked" and plain.unchecked_ids(p) == {"buffett.economics.long.0"}
    monkeypatch.setattr(tri, "ROOT", str(tmp_path))
    d = json.load(open(plain.bot_file(p, "buffett")))
    tests = {k: {"bots": [dict(role="buffett", long=list(d["long"][k]), plain=d["tests"][k])]} for k in ("economics", "moat", "understand")}
    tri.hold_back(tests, p)
    assert len(tests["economics"]["bots"][0]["long"]) == len(d["long"]["economics"]) - 1      # only the new line waits
    assert len(tests["moat"]["bots"][0]["long"]) == len(d["long"]["moat"]) - 1               # the flagged line stays out
    assert tests["understand"]["bots"][0]["long"] == d["long"]["understand"] and tests["understand"]["bots"][0].get("plain")
    assert tests["economics"]["bots"][0]["held"] == "waiting" and tests["moat"]["bots"][0]["held"] is True   # the right note under each


def test_a_heading_keeps_its_true_sentences():
    f = dict(span=10, first="2017", last="2026", sales_years=0)
    t = "Fail. The company has under 5 years of usable history, and both years were losses. There is no steady earning power to price."
    assert plain.without_wrong_sentences(t, f) == "Fail. There is no steady earning power to price."
    assert plain.without_wrong_sentences("Fail. It has under 5 years of usable history.", f) == ""


def test_the_checker_reads_the_filing_passages_closest_to_each_statement(tmp_path):
    """Critic 132 (30 Dec): true lines were thrown out because the checker saw only the figures sheet. It now gets the
    filing passages that hold each statement's numbers and rarer words; pages the research set aside stay out."""
    filler = " ".join(f"Routine paragraph {i} about registrars, marketing and general matters." for i in range(40))
    pack = dict(documents=dict(
        annual_report=dict(sections=dict(item_1=filler + " As of December 31, 2025, we had 928 employees, of which 926 were full-time. " + filler,
                                         item_7=filler + " We repurchased 3.4 million shares for an aggregate cost of $858.6 million in 2025. " + filler)),
        proxy=dict(ownership="CEO: 6x Base Salary. D. James Bidzos holds 389,602 shares."),
        company_website=dict(pages=[dict(text="The ATLAS distributed lookup system processes hundreds of billions of queries per day.")],
                             not_used=["A page the research set aside: 777,777 widgets."])))
    json.dump(pack, open(tmp_path / "2026-12-28-pack.json", "w"))
    path = str(tmp_path / "2026-12-28-review.json")
    json.dump(dict(pack_file="2026-12-28-pack.json", runs=[]), open(path, "w"))
    json.dump(dict(tests=dict(understand="Pass. It has 928 employees."), long=dict(management=[
        dict(point="Buybacks", detail="It bought back $858.6 million of shares in 2025."),
        dict(point="Ownership", detail="The chief executive holds 389,602 shares under a six-times-salary rule."),
        dict(point="Widgets", detail="It made 777,777 widgets.")])), open(plain.bot_file(path, "mechanical"), "w"))
    x = plain.filing_excerpts(path)
    for t in ("928 employees", "$858.6 million", "389,602", "6x Base Salary"):
        assert t in x, t
    assert "777,777" not in x and "annual report item 7" in x and "proxy ownership" in x
    assert len(plain.filing_excerpts(path, limit=700)) <= 800   # a cap is kept, the best passage first


def test_a_new_fact_checker_gets_its_own_tries(tmp_path, monkeypatch):
    """30 Dec: VeriSign's old checker had used its 3 tries on false flags; the new one (reads the filings) starts afresh."""
    path = str(tmp_path / "x-review.json")
    json.dump(dict(runs=[]), open(path, "w"))
    json.dump(dict(tests=dict(understand="Pass. Fine.")), open(plain.bot_file(path, "mechanical"), "w"))
    key = plain.check_key(path)
    json.dump(dict(checked_by="gemini:x", statements_sha=key, flagged={"mechanical.understand.short": {"why": "x"}}, tries=3),
              open(plain.check_file(path), "w"))
    assert plain.check_needed(path)
    d = json.load(open(plain.check_file(path))); d["checker"] = plain.CHECKER; json.dump(d, open(plain.check_file(path), "w"))
    assert not plain.check_needed(path)


def test_a_busy_or_slow_model_is_dropped_after_two_failures(monkeypatch):
    """30 Dec: a run waited on a busy Gemini and a timing-out NVIDIA model; twice in a run and they are skipped."""
    import research
    monkeypatch.setattr(plain, "_DEAD", set()); monkeypatch.setattr(plain, "_SLOW", {})
    def boom(prov, model, text):
        raise TimeoutError("The read operation timed out")
    monkeypatch.setattr(research, "ask", boom)
    for _ in range(2):
        try:
            plain._ask("nvidia", "kimi", "x")
        except Exception:
            pass
    assert "nvidia:kimi" in plain._DEAD


def test_write_ups_leave_openrouter_to_waiting_research(monkeypatch):
    """Hourly write-ups must not spend OpenRouter's 50 a day while research waits for its Review Bot."""
    import research
    monkeypatch.setattr(plain, "_DEAD", set()); monkeypatch.setattr(research, "ask", lambda *a: '{"ok": 1}')
    monkeypatch.setattr(plain, "_DUE", [True])
    try:
        plain._ask("openrouter", "z-ai/glm-5.3:free", "x"); assert False
    except RuntimeError as e:
        assert "kept for the research" in str(e)
    try:
        plain._ask("gemini", "g", "x"); assert False   # critic 141: Gemini too, the researchers' first AI
    except RuntimeError as e:
        assert "kept for the research" in str(e)
    assert plain._ask("nvidia", "n", "x") == {"ok": 1}
    monkeypatch.setattr(plain, "_DUE", [False])
    assert plain._ask("openrouter", "z-ai/glm-5.3:free", "x") == {"ok": 1}


def test_only_new_headings_are_checked_again(tmp_path, monkeypatch):
    """30 Dec: four new Valuation views made the whole check too big for the services left; only those headings are read,
    every other line keeps its earlier AI check and flags."""
    path = str(tmp_path / "x-review.json")
    json.dump(dict(runs=[]), open(path, "w"))
    long = [dict(point="Point one here", detail="A plain detail sentence about the business today.")]
    json.dump(dict(tests=dict(understand="Pass. Old.", moat="Pass. Old.", economics="Pass. Old.", valuation="Fail. New."),
                   long=dict(understand=long, moat=long, economics=long)), open(plain.bot_file(path, "mechanical"), "w"))
    st = {s["id"]: s["text"] for s in plain.statements(path)}
    old = {k: plain._sha(v) for k, v in st.items() if ".valuation." not in k}
    json.dump(dict(checked_by="gemini:x", checked=old, flagged={"mechanical.moat.long.0": dict(why="old flag", by="gemini:x", sha=old["mechanical.moat.long.0"])}),
              open(plain.check_file(path), "w"))
    assert plain.check_scope(path) == {"valuation"}
    seen = {}
    monkeypatch.setattr(plain, "check_request", lambda p, n=None, keys=None: seen.setdefault("keys", keys) or "x")
    monkeypatch.setattr(plain, "_with_own", lambda p, w, chain: ["gemini:g"])
    monkeypatch.setattr(plain, "_ask", lambda prov, model, text: {"problems": []})
    monkeypatch.setattr(plain, "TRI_PAUSE", 0, raising=False); monkeypatch.setenv("TRI_PAUSE", "0")
    import models
    monkeypatch.setattr(models, "choose", lambda: {"chain": ["gemini:g"]})
    plain.fact_check(path)
    d = json.load(open(plain.check_file(path)))
    assert seen["keys"] == {"valuation"} and set(d["checked"]) == set(st) and "mechanical.moat.long.0" in d["flagged"]
    assert plain.check_scope(path) is None


def test_research_that_used_its_tries_or_ran_today_no_longer_holds_the_ai_back(tmp_path, monkeypatch):
    """Critic 142: a company past its automatic tries kept the write-ups off OpenRouter for days."""
    import datetime, research_queue, common
    q = tmp_path / "q.json"
    monkeypatch.setattr(research_queue, "QUEUE", str(q))
    monkeypatch.setattr(research_queue, "waiting", lambda evs: [dict(id="CIK1"), dict(id="CIK2")])
    monkeypatch.setattr(common, "events", lambda *a, **k: [])
    monkeypatch.setattr(plain, "ROOT", str(tmp_path))
    today = datetime.date.today().isoformat()
    monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)
    for rows, due in (([dict(id="CIK1", auto=5, tries=["x"] * 5), dict(id="CIK2", auto=1, tries=[today])], False),
                      ([dict(id="CIK1", auto=1, tries=[]), dict(id="CIK2", auto=1, tries=[today])], False),   # one try a day: done
                      ([dict(id="CIK1", auto=5, tries=[]), dict(id="CIK2", auto=2, tries=["2026-01-01"])], True)):
        json.dump(dict(waiting=rows), open(q, "w"))
        monkeypatch.setattr(plain, "_DUE", [])
        assert plain.research_due() is due


def test_a_frozen_research_is_never_written_again_but_a_new_one_is(tmp_path, monkeypatch):
    import json, os, plain
    d = tmp_path / "research" / "CIK0000000001"
    d.mkdir(parents=True)
    (tmp_path / "research" / "no-rewrite.json").write_text(json.dumps({"ids": ["CIK0000000001/2026-12-28-review"]}))
    monkeypatch.setattr(plain, "ROOT", str(tmp_path))
    assert plain.no_rewrite() == {"CIK0000000001/2026-12-28-review"}
    cid, f = "CIK0000000001", str(d / "2026-12-28-review.json")
    frozen = plain.no_rewrite()
    assert cid in frozen or f"{cid}/{os.path.basename(f)[:-5]}" in frozen
    g = str(d / "2026-12-31-review.json")
    assert not (cid in frozen or f"{cid}/{os.path.basename(g)[:-5]}" in frozen)


def test_a_check_too_big_for_every_ai_is_done_heading_by_heading(tmp_path, monkeypatch):
    """31 Dec, VeriSign: nobody took the whole 244,000-character check; each heading alone is small enough."""
    path = str(tmp_path / "x-review.json")
    json.dump(dict(runs=[]), open(path, "w"))
    long = [dict(point="Point one here", detail="A plain detail sentence about the business today.")]
    json.dump(dict(tests=dict(understand="Pass. A.", moat="Pass. B.", economics="Pass. C."),
                   long=dict(understand=long, moat=long, economics=long)), open(plain.bot_file(path, "mechanical"), "w"))
    st = {s["id"]: s for s in plain.statements(path)}
    monkeypatch.setattr(plain, "check_request", lambda p, n=None, keys=None: "ALL" if keys is None else "ONE:" + ",".join(sorted(keys)))
    monkeypatch.setattr(plain, "_with_own", lambda p, w, chain: chain)
    moat = next(k for k, s in st.items() if s["key"] == "moat")

    def ask(prov, model, text):
        if text == "ALL":
            raise RuntimeError("empty answer")
        if text == "ONE:economics":
            raise RuntimeError("busy")
        return {"problems": [{"id": moat, "kind": "figures", "why": "wrong"}] if text == "ONE:moat" else []}
    monkeypatch.setattr(plain, "_ask", ask); monkeypatch.setenv("TRI_PAUSE", "0")
    import models
    monkeypatch.setattr(models, "choose", lambda: {"chain": ["nvidia:n"]})
    plain.fact_check(path)
    d = json.load(open(plain.check_file(path)))
    assert d["checked_by"] == "nvidia:n"
    assert {st[k]["key"] for k in d["checked"]} == {"understand", "moat"}   # economics waits for the next run
    assert moat in d["flagged"]
    assert plain.check_scope(path) == {"economics"}


def test_lines_no_ai_has_read_keep_the_check_going_after_the_tries(tmp_path):
    """31 Dec, VeriSign: 98 rewritten lines under two headings no checker answered; the job had stopped asking."""
    path = str(tmp_path / "x-review.json")
    json.dump(dict(runs=[]), open(path, "w"))
    json.dump(dict(tests=dict(understand="Pass. Fine.", moat="Pass. Wide.")), open(plain.bot_file(path, "mechanical"), "w"))
    st = plain.statements(path)
    one = {st[0]["id"]: plain._sha(st[0]["text"])}
    json.dump(dict(checked_by="nvidia:n", statements_sha=plain.check_key(path), checker=plain.CHECKER, tries=4, flagged={}, checked=one),
              open(plain.check_file(path), "w"))
    assert plain.check_needed(path)
    d = json.load(open(plain.check_file(path))); d["checked"] = {s["id"]: plain._sha(s["text"]) for s in st}
    json.dump(d, open(plain.check_file(path), "w"))
    assert not plain.check_needed(path)


def test_unread_lines_are_checked_after_the_rewrite_tries_are_used(tmp_path, monkeypatch):
    path = str(tmp_path / "x-review.json")
    json.dump(dict(runs=[]), open(path, "w"))
    long = [dict(point="Point one here", detail="A plain detail sentence about the business today.")]
    json.dump(dict(tests=dict(understand="Pass. A.", moat="Pass. B.", economics="Pass. C."),
                   long=dict(understand=long, moat=long, economics=long)), open(plain.bot_file(path, "mechanical"), "w"))
    st = plain.statements(path)
    read = {s["id"]: plain._sha(s["text"]) for s in st if s["key"] != "economics"}
    moat = next(s["id"] for s in st if s["key"] == "moat")
    json.dump(dict(checked_by="nvidia:n", statements_sha=plain.check_key(path), checker=plain.CHECKER, tries=4, checked=read,
                   flagged={moat: dict(why="wrong", by="nvidia:n", sha=read[moat])}, rewrite={"mechanical.moat": ["x"]}),
              open(plain.check_file(path), "w"))
    asked = []
    monkeypatch.setattr(plain, "check_request", lambda p, n=None, keys=None: asked.append(keys) or "x")
    monkeypatch.setattr(plain, "_with_own", lambda p, w, chain: chain)
    monkeypatch.setattr(plain, "_ask", lambda *a: {"problems": []}); monkeypatch.setenv("TRI_PAUSE", "0")
    monkeypatch.setattr(plain, "write_bots", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no rewrite after the tries")))
    import models
    monkeypatch.setattr(models, "choose", lambda: {"chain": ["nvidia:n"]})
    plain.check_and_rewrite(path, "X")
    d = json.load(open(plain.check_file(path)))
    assert asked == [{"economics"}]
    assert not plain.check_needed(path) and moat in d["flagged"]



def test_a_running_research_keeps_the_ai_until_it_ends(monkeypatch):
    import datetime, research_queue, common
    monkeypatch.setenv("GITHUB_REPOSITORY", "x/y"); monkeypatch.setenv("GITHUB_TOKEN", "t"); monkeypatch.setenv("GITHUB_RUN_ID", "7")
    monkeypatch.setattr(research_queue, "waiting", lambda evs: [dict(id="CIK1")])
    monkeypatch.setattr(common, "events", lambda *a, **k: [])
    today = datetime.date.today().isoformat()
    for runs, due in (([("in_progress", today, "CIK1", 5)], True), ([("completed", today, "CIK1", 5)], False),
                      ([("completed", "2026-01-01", "x", 5)], True),
                      # the research run this job is part of never holds back its own write-ups (critic recheck, 30 Dec)
                      ([("in_progress", today, "CIK1", 7)], False), ([("in_progress", today, "CIK1", 7), ("in_progress", today, "CIK2", 5)], True)):
        monkeypatch.setattr(research_queue, "research_runs", lambda with_id=False, r=runs: r)
        monkeypatch.setattr(plain, "_DUE", [])
        assert plain.research_due() is due, runs