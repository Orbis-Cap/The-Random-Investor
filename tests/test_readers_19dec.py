"""Owner, 19 Dec 2026: "Name J, Name H" and "**" on the page, and boxes missing the long version. A reader sees real names,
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
    code = ("import sys,json; sys.path.insert(0,'jobs'); sys.path.insert(0,'tests'); import research, test_readers_19dec as t; "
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
    ev = [json.loads(l) for l in open(os.path.join(ROOT, "data", "ledger.jsonl"))] if os.path.exists(os.path.join(ROOT, "data", "ledger.jsonl")) else []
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
