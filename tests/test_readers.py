import pytest
"""Blind labels ("Name J") and "**" never reach the page, and no box misses its long version. A reader sees real names,
no markdown, and every bot has its long version under every heading."""
import json, os, sys, subprocess, tempfile, shutil
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "tools"), os.path.join(ROOT, "jobs")]
import research

TEXT = ("We generate revenues in the U.S.; Europe, the Middle East and Africa (\u201cEMEA\u201d); and Asia Pacific (\u201cAPAC\u201d). "
        "Acme Registry Inc runs the Shared Registration System (\u201cSRS\u201d). The SRS and the Zebra Gate Project are key. "
        "Zebra Gate Project output rose. The Zebra Gate Project is in Nevada.")


def pack():
    return dict(company=dict(name="ACME REGISTRY INC /DE/", ticker="ACRG"),
                peer_set=dict(members=[dict(name="TERADATA CORP /DE/", revenue=1), dict(name="EPAM Systems, Inc.", revenue=2)]),
                market_share=dict(largest_competitors=[dict(name="COGNIZANT TECHNOLOGY SOLUTIONS CORP", revenue=3, share=0.5)]),
                documents=dict(ten_k_sections={"1": TEXT}, insider_trades_24m=dict(
                    by_person={"CALYS JOHN": dict(title="EVP, Chief Financial Officer", sold_shares=1)},
                    large_holders_not_officers={"BERKSHIRE HATHAWAY INC": dict(sold_shares=5)})))


def test_nice_names():
    assert research.nice_name("TERADATA CORP /DE/") == "Teradata"
    assert research.nice_name("COGNIZANT TECHNOLOGY SOLUTIONS CORP") == "Cognizant Technology Solutions"
    assert research.nice_name("CALYS JOHN", person=True) == "John Calys"
    assert research.nice_name("BERKSHIRE HATHAWAY INC", person=True) == "Berkshire Hathaway"
    assert research.nice_name("EVP - Technology &amp; CSO") == "EVP - Technology & CSO"


def test_generic_acronyms_are_not_hidden():
    b = json.dumps(research.blind(pack()))
    assert "EMEA" in b and "APAC" in b and "Zebra Gate" not in b and "Teradata" not in b.title()


def test_every_label_maps_back_to_the_real_name():
    p = pack()
    b = research.blind(p)
    maps = research.unblind_map(p, b, "Acme Registry, Inc.")
    labels = sorted(set(research.PLACEHOLDER.findall(json.dumps(b))))
    assert labels, "the test pack should produce labels"
    for lab in labels:
        out = research.unblind(f"x {lab} y", maps)
        assert lab not in out, (lab, out)
    s = research.unblind("**Profit drivers**. The Company beat Peer 1 and Peer 2; Competitor 1 leads. Insider 1 sold; "
                         "Large holder 1 sold. `code`\n## Heading", maps)
    assert s.startswith("Profit drivers. Acme Registry beat Teradata and EPAM Systems; Cognizant Technology Solutions leads.")
    assert "John Calys (EVP, Chief Financial Officer) sold" in s and "Berkshire Hathaway sold" in s
    assert "*" not in s and "`" not in s and "#" not in s
    zebra = next(l for l in labels if l.startswith("Project"))
    assert "Zebra Gate" in research.unblind(zebra + "-driven", maps)


def test_labels_are_the_same_in_every_process():
    code = ("import sys,json; sys.path.insert(0,'jobs'); sys.path.insert(0,'tests'); import research, test_readers as t; "
            "print(json.dumps(research.defined_terms(t.pack())))")
    outs = {subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True,
                           env={**os.environ, "PYTHONHASHSEED": str(seed)}).stdout for seed in (1, 2, 3, 4)}
    assert len(outs) == 1 and outs.pop().strip()


def test_made_up_labels_and_markdown_are_refused():
    import plain
    assert [e for e in plain.problems("Pass. Name Q sells more than Peer 7.", "pass", "") if "label" in e]
    assert [e for e in plain.long_problems([{"point": "Profit drivers", "detail": "**Sales** grew in Name J every single year."}] * 1, "", lo=1, hi=1)
            if "label" in e or "markdown" in e]


def test_the_public_research_files_have_no_labels_or_markdown():
    """Every research file the page loads, as tri builds it today."""
    import tri, glob, re
    bad = re.compile(r"\*\*|__|`|\b(?:Name|Project) [A-Z]\b|\b(?:Peer|Competitor|Insider|Large holder) \d+\b|\bthe Company\b")
    files = sorted(glob.glob(os.path.join(ROOT, "research", "CIK*", "*-review*.json")) + glob.glob(os.path.join(ROOT, "research", "CIK*", "*-entry*.json")))
    files = [f for f in files if not re.search(r"-(pack|pack-blinded|plain|plain-\w+)\.json$", f)]
    try:
        for f in files:
            name = tri.research_detail(os.path.basename(os.path.dirname(f)), dict(file=os.path.relpath(f, ROOT), date="x"))
            hits = bad.findall(json.dumps(tri.RESEARCH_OUT[name]["tests"], ensure_ascii=False))
            assert not hits, (f, hits[:5])
    finally:
        tri.RESEARCH_OUT.clear()


def test_each_heading_is_asked_alone_and_never_left_without_a_long_version(monkeypatch):
    import plain, models
    rec = dict(runs=[dict(role="buffett", tests=[dict(id=2, result="pass", one_liner="x", evidence=[],
                                                   reasoning="Step 1: the Company keeps 85% gross margin against 50% at Peer 1 over 10 years.")])],
               models=["g"], combined=dict(tests=[dict(id=2, result="pass", votes=["pass"])]), pack_file="p-pack.json")
    d = tempfile.mkdtemp(dir=os.path.join(ROOT, "research"))
    p = pack()
    json.dump(p, open(os.path.join(d, "p-pack.json"), "w")); json.dump(research.blind(p), open(os.path.join(d, "p-pack-blinded.json"), "w"))
    f = os.path.join(d, "2026-12-19-review.json"); json.dump(rec, open(f, "w"))
    asked = []
    bullets = [{"point": f"Point number {w}", "detail": f"The Company keeps a wide gross margin against Peer 1, a {w} sign."}
               for w in ("first", "second", "third", "fourth", "fifth", "sixth")]
    def ask(prov, model, text):
        asked.append(text)
        if len(asked) == 1:
            return json.dumps({"tests": {"moat": "Pass. **Wide** moat."}, "long": {"moat": bullets[:2]}})
        return json.dumps({"tests": {"moat": "Pass. The Company keeps 85% margins. Peer 1 keeps 50%."}, "long": {"moat": bullets}})
    monkeypatch.setattr(research, "ask", ask)
    monkeypatch.setattr(models, "choose", lambda: {"chain": ["gemini:x"]})
    monkeypatch.setenv("TRI_PAUSE", "0")
    try:
        plain.write_bots(f, "Acme Registry, Inc.", keep=False)
        out = json.load(open(os.path.join(d, "2026-12-19-review-plain-buffett.json")))
        assert "[moat]" in asked[0] and "[understand]" not in asked[0]
        assert out["long"]["moat"] and "Teradata" in json.dumps(out) and "Peer 1" not in json.dumps(out) and "**" not in json.dumps(out)
        assert out["tests"]["moat"] == "Pass. Wide moat."          # the markdown went before the check, not the words
        assert "Acme Registry keeps a wide gross margin against Teradata" in out["long"]["moat"][0]["detail"]   # closest long version kept
    finally:
        shutil.rmtree(d)


def test_one_ai_writes_the_whole_bot_and_the_next_is_asked_when_one_gives_nothing(monkeypatch):
    import plain, models
    rec = dict(runs=[dict(role="buffett", tests=[dict(id=2, result="pass", one_liner="x", evidence=[],
                                                   reasoning="Step 1: the Company keeps 85% gross margin against 50% at Peer 1 over 10 years.")])],
               models=["g"], combined=dict(tests=[dict(id=2, result="pass", votes=["pass"])]), pack_file="p-pack.json")
    d = tempfile.mkdtemp(dir=os.path.join(ROOT, "research"))
    p = pack()
    json.dump(p, open(os.path.join(d, "p-pack.json"), "w")); json.dump(research.blind(p), open(os.path.join(d, "p-pack-blinded.json"), "w"))
    f = os.path.join(d, "2026-12-19-review.json"); json.dump(rec, open(f, "w"))
    who = []
    starts = ["Gross margin sits near 85%", "Against Peer 1, margins run wider", "Over ten years the gap held", "Pricing power shows in the margin",
              "Customers keep paying the same fee", "No rival matched the margin"]
    bullets = [{"point": f"Point number {w}", "detail": f"{st}, a {w} sign of a wide moat."}
               for w, st in zip(("first", "second", "third", "fourth", "fifth", "sixth"), starts)]
    def ask(prov, model, text):
        who.append(prov)
        if prov == "gemini":
            return "{}"                                   # answered, but nothing usable
        return json.dumps({"tests": {"moat": "Pass. The Company keeps 85% margins. Peer 1 keeps 50%."}, "long": {"moat": bullets}})
    monkeypatch.setattr(research, "ask", ask)
    monkeypatch.setattr(models, "choose", lambda: {"chain": ["gemini:x", "openrouter:y", "groq:openai/gpt-oss-120b"]})
    monkeypatch.setenv("TRI_PAUSE", "0")
    plain._DEAD.clear()
    try:
        plain.write_bots(f, "Acme Registry, Inc.", keep=False)
        out = json.load(open(os.path.join(d, "2026-12-19-review-plain-buffett.json")))
        assert who == ["gemini", "openrouter"]            # Groq, last, was never needed
        assert out["model"] == "openrouter:y"             # the whole bot from one AI
    finally:
        shutil.rmtree(d)


def test_numbers_are_rounded_for_readers():
    assert research.round_numbers("Net debt equals 1.5414 years; interest covered 14.5584 times versus a 2.9666 peer median; 85.54%") == \
        "Net debt equals 1.5 years; interest covered 14.6 times versus a 3.0 peer median; 85.5%"
    assert research.round_numbers("Item 4.02, $1,207.7 million, 0.3873") == "Item 4.02, $1,207.7 million, 0.39"


def test_rule_based_format_is_a_lead_and_bullets_without_machinery():
    import plain
    raw = ("All three researchers passed Test 2 and the reviewer agrees. Step 1's advantage is quoted from Item 7. Script rows for steps 3 "
           "and 4 match the pack: gross margin 85.54% against a peer median of 71.28%, and a fall row of -0.0261. Step 6 was judged on the "
           "visible Item 1A. Method B is summarised.")
    f = plain.lay_format(raw)
    txt = f["lead"] + " " + " ".join(p["detail"] for p in f["points"])
    assert f["lead"].startswith("All three research bots passed the durable advantage heading")
    for bad in ("Step", "Item 7", "Item 1A", "Test 2", "Script", "pack", "Method B", "rubric", "-0.0261", "85.54"):
        assert bad not in txt, (bad, txt)
    assert "-2.6%" in txt and "85.5%" in txt and len(f["points"]) >= 3


def test_format_pass_keeps_the_voice_and_is_checked(monkeypatch):
    import plain, models
    rec = dict(runs=[], combined=dict(tests=[dict(id=2, result="pass", votes=["pass"])]), pack_file="p-pack.json",
               review=dict(rounds=[dict(round=1, objections=[], assessments={"2": dict(assessment="Step 2 checked: gross margin 85.54% against 71.28% at Peer 1.")})]))
    d = tempfile.mkdtemp(dir=os.path.join(ROOT, "research"))
    p = pack()
    json.dump(p, open(os.path.join(d, "p-pack.json"), "w")); json.dump(research.blind(p), open(os.path.join(d, "p-pack-blinded.json"), "w"))
    f = os.path.join(d, "2026-12-19-review.json"); json.dump(rec, open(f, "w"))
    asked = []
    def ask(prov, model, text):
        asked.append(text)
        if len(asked) == 1:   # a made-up number: refused
            return json.dumps({"items": {"0": {"lead": "The Company keeps a far wider margin than its rivals, 99% of the time.", "points": []}}})
        return json.dumps({"items": {"0": {"lead": "The Company keeps a far wider gross margin than Peer 1.",
                                            "points": [{"point": "Margin gap", "detail": "Gross margin is 85.5% against 71.3% at Peer 1."}]}}})
    monkeypatch.setattr(research, "ask", ask)
    monkeypatch.setattr(models, "choose", lambda: {"chain": ["gemini:x"]})
    monkeypatch.setenv("TRI_PAUSE", "0")
    try:
        assert plain.format_incomplete(f)
        plain.format_pass(f, "Acme Registry, Inc.")
        assert "STAND-IN voice of review" in asked[0] and "STAND-IN for the house_rules prompt" in asked[0]   # its voice and the house rules (stand-ins)
        blocks = json.load(open(plain.format_file(f)))["blocks"]
        (blk,) = blocks.values()
        assert blk["lead"] == "Acme Registry keeps a far wider gross margin than Teradata." and "99" not in json.dumps(blk)
        assert not plain.format_incomplete(f)
    finally:
        shutil.rmtree(d)


def test_models_out_of_quota_are_skipped_and_odd_shapes_are_read(monkeypatch):
    import plain, models
    calls = []
    def ask(prov, model, text):
        calls.append(model); raise RuntimeError("HTTP Error 429: Too Many Requests")
    monkeypatch.setattr(research, "ask", ask)
    monkeypatch.setattr(models, "choose", lambda: {"chain": ["gemini:a", "openrouter:b"]})
    plain._DEAD.clear()
    for m in ("a", "b", "a", "b"):
        try:
            plain._ask("gemini" if m == "a" else "openrouter", m, "x")
        except RuntimeError:
            pass
    assert calls == ["a", "b"] and plain._out_of_time()
    plain._DEAD.clear()
    assert plain._part({"long": [{"point": "p"}]}, "long", "moat") == [{"point": "p"}]
    assert plain._part({"long": {"moat": [1]}}, "long", "moat") == [1]
    assert plain._part(["not a dict"], "long", "moat") is None


KEYS = ("GROQ_API_KEY", "NVIDIA_API_KEY", "CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID", "MISTRAL_API_KEY", "XAI_API_KEY",
        "GEMINI_API_KEY", "OPENROUTER_API_KEY", "TRI_MODELS")


def test_backup_services_switch_on_with_their_key_and_come_in_the_owners_order(monkeypatch):
    import models, common
    for k in KEYS:
        monkeypatch.delenv(k, raising=False)
    assert models.backups_ranked() == []
    for k in ("GROQ_API_KEY", "NVIDIA_API_KEY", "CLOUDFLARE_API_TOKEN"):
        monkeypatch.setenv(k, "x")
    def fake_get(url, headers=None):
        if "groq.com" in url:
            return {"data": [{"id": "whisper-large-v3"}, {"id": "openai/gpt-oss-20b"}, {"id": "qwen/qwen3.8-27b"},
                             {"id": "meta-llama/llama-prompt-guard-2-86m"}, {"id": "openai/gpt-oss-120b"}]}
        if "nvidia.com" in url:
            return {"data": [{"id": "nvidia/nemotron-3.5-super-vl-120b-a12b"}, {"id": "z-ai/glm-5-3-flash"}, {"id": "moonshotai/kimi-k3.1-pro"},
                             {"id": "nvidia/nv-embed-v2"}]}
        raise AssertionError("Cloudflare's models are named, not listed: " + url)
    monkeypatch.setattr(models, "get", fake_get)
    # no CLOUDFLARE_ACCOUNT_ID yet: Cloudflare stays off
    assert models.backups_ranked() == ["nvidia:moonshotai/kimi-k3.1-pro", "nvidia:nvidia/nemotron-3.5-super-vl-120b-a12b",
                                       "groq:openai/gpt-oss-120b", "groq:qwen/qwen3.8-27b"]
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "acct")
    monkeypatch.setattr(models, "gemini_ranked", lambda: ["gemini:g"])
    monkeypatch.setattr(models, "openrouter_ranked", lambda: ["openrouter:o"])
    monkeypatch.setattr(models, "ROOT", tempfile.mkdtemp())
    assert models.choose()["chain"] == ["gemini:g", "openrouter:o", "nvidia:moonshotai/kimi-k3.1-pro", "nvidia:nvidia/nemotron-3.5-super-vl-120b-a12b",
                                        "cloudflare:@cf/openai/gpt-oss-120b", "cloudflare:@cf/nvidia/nemotron-3-120b-a12b",
                                        "groq:openai/gpt-oss-120b", "groq:qwen/qwen3.8-27b"]
    assert models.base_url("cloudflare") == "https://api.cloudflare.com/client/v4/accounts/acct/ai/v1"
    assert set(models.BACKUPS) == {"nvidia", "cloudflare", "groq"}   # no paid service (no Grok, no Mistral)


def test_nvidia_stays_on_until_its_key_is_deleted(monkeypatch):
    import models, common, research
    for k in KEYS:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("NVIDIA_API_KEY", "x")
    monkeypatch.setattr(models, "get", lambda url, headers=None: {"data": [{"id": "moonshotai/kimi-k3.1-pro"}]})
    sent = []
    monkeypatch.setattr(research, "_post", lambda url, body, headers, tries=None: sent.append((url, body)) or {"choices": [{"message": {"content": '{"ok": true}'}}]})
    monkeypatch.setattr(common, "staging", lambda: False)   # live mode too: the owner decides by hand ("Don't switch off anything")
    assert models.backups_ranked() == ["nvidia:moonshotai/kimi-k3.1-pro"]
    research.ask("nvidia", "moonshotai/kimi-k3.1-pro", "hi")
    assert sent[0][0] == "https://integrate.api.nvidia.com/v1/chat/completions" and sent[0][1]["max_tokens"] == 16000
    assert "response_format" not in sent[0][1]
    monkeypatch.delenv("NVIDIA_API_KEY")                    # the hand switch: delete the secret
    assert models.backups_ranked() == []
    with pytest.raises(RuntimeError, match="switched off"):
        research.ask("nvidia", "moonshotai/kimi-k3.1-pro", "hi")
    assert len(sent) == 1

def test_one_model_through_two_services_counts_once():
    import models, review, outside
    assert models.base_model("groq:openai/gpt-oss-120b") == models.base_model("cloudflare:@cf/openai/gpt-oss-120b") \
        == models.base_model("openrouter:openai/gpt-oss-120b:free") == "gpt-oss-120b"
    assert outside.same_ai("groq:openai/gpt-oss-120b", "cloudflare:@cf/openai/gpt-oss-120b")
    chain = ["cloudflare:@cf/openai/gpt-oss-120b", "groq:openai/gpt-oss-120b", "nvidia:moonshotai/kimi-k3.1-pro"]
    assert review.pick_reviewer(chain, ["openrouter:openai/gpt-oss-120b:free"]) == ["nvidia:moonshotai/kimi-k3.1-pro"]


def test_groq_takes_only_a_whole_request_and_is_paced(monkeypatch):
    import research
    monkeypatch.setenv("GROQ_API_KEY", "x")
    sent = []
    monkeypatch.setattr(research, "_post", lambda url, body, headers, tries=None: sent.append(body) or {"choices": [{"message": {"content": '{"ok": true}'}}]})
    with pytest.raises(RuntimeError, match="over its free plan"):
        research.ask("groq", "openai/gpt-oss-120b", "x" * 16001)   # too big for the free plan: skipped, never cut
    assert sent == []
    waits = []
    clock = [1000.0]
    monkeypatch.setattr(research.time, "time", lambda: clock[0])
    def sleep(s):
        waits.append(s); clock[0] += s
    monkeypatch.setattr(research.time, "sleep", sleep)
    research._SENT.clear()
    research.ask("groq", "openai/gpt-oss-120b", "x" * 9000)
    assert sent[0]["messages"][0]["content"] == "x" * 9000 and waits == []
    research.ask("groq", "openai/gpt-oss-120b", "x" * 9000)   # 2 x ~5,500 tokens is over 8,000 a minute: it waits first
    assert waits and len(sent) == 2
    research._SENT.clear()


def test_the_page_never_shows_a_raw_working_or_a_file_name():
    """VeriSign, 22 Dec: a bot's working, tidied by rule, reached the page with "Method the fifth answer" and the data file's
    name where the company's name belongs. Only checked plain text may be shown; the company is named by its name."""
    import tri, glob, re
    shown = ("plain", "long", "working_f", "assessment_f", "questions_f", "reply_f", "one_liner", "missing")
    machinery = re.compile(r"CIK\d{10}|\.js\b|\.json\b|\bMethod [A-Z]?\d|\bStep \d+\b|\b[a-z]+_[a-z0-9_]+\b")
    files = sorted(glob.glob(os.path.join(ROOT, "research", "CIK*", "*-review*.json")) + glob.glob(os.path.join(ROOT, "research", "CIK*", "*-entry*.json")))
    files = [f for f in files if not re.search(r"-(pack|pack-blinded|plain|plain-\w+)\.json$", f)]

    def walk(o, key=None):
        if isinstance(o, dict):
            assert "working" not in o and "assessment" not in o and "reply" not in o and not isinstance(o.get("questions"), list), sorted(o)
            for k, v in o.items():
                yield from walk(v, k if k in shown else key)
        elif isinstance(o, list):
            for v in o:
                yield from walk(v, key)
        elif isinstance(o, str) and key:
            yield key, o
    try:
        for f in files:
            name = tri.research_detail(os.path.basename(os.path.dirname(f)), dict(file=os.path.relpath(f, ROOT), date="x"), "Acme Registry")
            for t in tri.RESEARCH_OUT[name]["tests"].values():
                for b in t.get("bots", []) + ([t["review_bot"]] if t.get("review_bot") else []):
                    for k, txt in walk(b):
                        hit = machinery.search(txt)
                        assert not hit, (os.path.basename(f), b.get("bot"), k, hit.group(0), txt[:120])
    finally:
        tri.RESEARCH_OUT.clear()
