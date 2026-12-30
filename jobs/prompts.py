"""Every prompt the AIs are given. The texts are NOT in this public repo: the owner doesn't want visitors to read them.

Where they live (Orbis-Cap/TRI-private, read with TRI_PRIVATE_TOKEN; the desk reads them after its server-side sign-in):
  main:prompts/<name>.txt        the original of each prompt; voices.json (each bot's voice, for the format pass);
                                 desk_styles.json (the desk's Rephrase choices); index.json (the desk's list, from --export)
  comments:desk/prompts/<name>.txt   the owner's edited copy, saved from the desk; its git history is the list of versions,
                                 and deleting it goes back to the original
This file holds only what is safe to show: each prompt's name, what it is for, the parts it must keep, and the fingerprint
(sha256) of each original. A job checks every original against its fingerprint, so the text sent to the AI is the same, to
the byte, as the one reviewed here; a changed original means a code change (and a new calibration), never a quiet edit.

Each prompt is a template. {{NAME}} marks where the script puts the case's own text (the research rules, the evidence,
the verdict, the headings to write...). Edits apply to runs that start after the save. Research files and write-ups made
with an edited prompt carry its version (a short fingerprint), never its text, and models.code_version() includes the
versions of edited research and review prompts, so a verdict made with them counts as uncalibrated until calibration is
run again with those edits.

If the prompts can't be read, or an original doesn't match its fingerprint, or an edited copy lacks a required part, the
job stops with a plain message (Unavailable). It never falls back to another prompt. Nothing here prints a prompt's text:
workflow logs are public.

The research rules themselves (research/PROTOCOL.md, including each bot's lens in section 0e) are the published protocol:
they stay public and change only through a new protocol version.
"""
import base64, hashlib, json, os, re, sys

PRIVATE_REPO = "Orbis-Cap/TRI-private"
ORIGINALS = ("main", "prompts")          # branch, folder
EDITS = ("comments", "desk/prompts")     # the desk's own branch (it already keeps the owner's notes there)
MAX_CHARS = 40000
FIELD = re.compile(r"\{\{([A-Z_]+)\}\}")

BOT_NAMES = {"buffett": "Warren Bot", "munger": "Munger Bot", "mechanical": "Abacus Bot", "review": "Review Bot"}

# sha256 of each file in TRI-private main:prompts/ (api/_prompts.js checks the ones the site uses the same way).
# Change one only together with that file, in a reviewed change to both repos.
PINS = {
    "answer.txt": "bddb7f2356e89c7df06f5c795ec78dd9e8063fa0f1366c47cd6494ee3c476956",
    "desk_question.txt": "2202da4ead5413e1324fb92de681ad47466a036099dffc2157f8b34b6ea41464",
    "desk_rephrase.txt": "5b4841432589b70c718773d5b14e3af946270f38bbfd63b12014d168e2efc1a9",
    "desk_styles.json": "e18c1dce9ccd80979a88a43252ec7006a9227425498bd0e39e2b583821555fbc",
    "fact_check.txt": "394a00c711893eef0dd43b28c2939f923c1f1971ab0d01d4e25e881008b05df3",
    "filing_news.txt": "dbadcff45100c8e3232358de7850e709937e1b2631ae29f9c50aa4a91d737bcd",
    "format.txt": "7774b09138e19e278d486a919ee8bdb5078ab856700811f1a9190e02be01fc5f",
    "house_rules.txt": "6dc41e6ff747cbbc680df6a5b4f0e2b02b8c6a2d2bc251eec3e7e1004d790919",
    "lens_buffett.txt": "8217ff38cddadc3c07e7e488ed921699df410e3169b1af33c02bf02f915e4afa",
    "lens_mechanical.txt": "a56771dd5d1f07972fbd56b39d239257cdf59aac3973ba4734a89a1d29ffb269",
    "lens_munger.txt": "3d55ba55f1b035d815818d5512a190a3b12e11ecd5ebe319985a2b05e366a78d",
    "moderator.txt": "cc60c92b462a1debfd318b82815be3fd1676f647b3c1662c97c08e59ace2a0db",
    "outside_research.txt": "b649ed5c2efdedc860f28f4875555a8220d6758e0d4c9e2acd879fc3acdd5524",
    "outside_writeup.txt": "bca800ac237706476bb4fe969f3227ee5b90c740edffea079c9605cbf5ce8047",
    "research_task.txt": "8d04fb3cc5ccbd975e4933ac89835650142018e95d01ab9dfeb0493aa946bbbd",
    "review.txt": "d444d1fb3aca211e3c992c418bbd9f8a1a673f5625570806e64766c2b1604633",
    "voices.json": "bf25f116d3ddc82b5c12743bd420b052e08adc3a089542aa096276c30cd9ab82",
    "writeup_buffett.txt": "0544b65c602c634792b88d41007b22c1cc1c0c3ca5e2552b5c3de4374521b29e",
    "writeup_mechanical.txt": "6d0e9b095373fb12597b46a46a879467932f7550ded7720fe5f5dfeb7a76fcae",
    "writeup_munger.txt": "78e97db01074befda84328cad48d093f949a2c7951d8103897f9408d02713256",
    "writeup_review.txt": "e732fbd63c79754d046cd7f9469b8b69aca8a1e09ad0f20f2f367c7374f6cae6",
    "writeup_short.txt": "8da486756135954672a2a62e81c43da4cb3f13947443e2396affffdd77de7620",
}


class Unavailable(RuntimeError):
    """The prompts can't be used as they are: the job stops and says why."""


# What each part stands for, shown on the desk beside the editor.
FIELDS = {
    "PROTOCOL": "the research rules (research/PROTOCOL.md), word for word",
    "PACK": "the evidence pack the script built for this company, with names blinded",
    "KIND": "entry (a new company) or review (a yearly review)",
    "PROMPT": "the shared research task, filled in for this company",
    "RULES_AND_EVIDENCE": "the research rules and the evidence pack, exactly as the research bots got them",
    "TITLE": "which round this is, e.g. 'round 1 of 5' or 'final look'",
    "THREE_RESEARCHERS": "a fixed paragraph telling the Review Bot the verdict combines the three bots, and to read all three",
    "EARLIER_ROUNDS": "the earlier questions and answers, when there were any",
    "OBJECTION_KINDS": "the allowed kinds of objection (invented_rule, wrong_figure and so on)",
    "VERDICT": "the combined verdict being checked",
    "RESEARCHERS": "each of the three bots' own calls",
    "PANEL_NOTE": "a fixed sentence saying the answer speaks for all three bots",
    "OBJECTIONS": "the Review Bot's questions",
    "COMPANY": "the company's name",
    "HOUSE_RULES": "the shared house rules (their own prompt)",
    "PARTS": "each heading's verdict and full working",
    "SUMMARIES": "the bots' overall comments",
    "NAME": "the name the visitor typed (angle brackets made harmless)",
    "COMMENT": "the visitor's comment (angle brackets made harmless)",
    "TOPIC": "the heading the question is about",
    "QUESTION": "your question",
    "STYLE": "the kind of rewrite you picked (tidy, plainer, shorter, Buffett and Munger's voice)",
    "ANSWER": "the answer being rewritten",
    "CODE": "the file's code, which ties the answer to this company and evidence",
    "PART_LIST": "the unfinished parts, one line each",
    "PART_NAMES": "the names of the parts, as they stand in the answer",
    "MATERIAL": "the research rules and the evidence the parts share",
    "TASKS": "each unfinished part, with the exact prompt a free AI gets for it",
    "FACTS": "the company's yearly figures, the worked-out measures and the start of its business description",
    "STATEMENTS": "every statement of the four bots and the overall write-up, one per line with its id",
    "FILINGS": "passages from the company's own filings and website that the bots read, the ones closest to each statement",
    "FILING": "the text of a foreign company's 6-K filing",
}
VERDICT_SHAPE = ['"tests"', '"agree"', '"objections"', '"assessment"', '"checked"', '"summary"']

# name: title, who uses it, parts it may use, parts it must keep, words of the answer format it must keep, shapes a verdict?
PROMPTS = {}


def _add(name, title, who, fields, required, shape=(), verdict=False):
    PROMPTS[name] = dict(title=title, who=who, fields=list(fields), required=list(required), shape=list(shape), verdict=verdict)


_add("research_task", "Research bots: the shared task", "Warren Bot, Munger Bot and Abacus Bot (each research run starts with this)",
     ["PROTOCOL", "PACK", "KIND"], ["PROTOCOL", "PACK", "KIND"], verdict=True)
for _w in ("buffett", "munger", "mechanical"):
    _add("lens_" + _w, f"{BOT_NAMES[_w]}: its lens line", f"{BOT_NAMES[_w]}'s research run (the shared task, then this line)",
         ["PROMPT"], ["PROMPT"], verdict=True)
_add("review", "Review Bot: the review", "Review Bot, each round of questions",
     ["RULES_AND_EVIDENCE", "TITLE", "THREE_RESEARCHERS", "EARLIER_ROUNDS", "OBJECTION_KINDS", "VERDICT", "RESEARCHERS"],
     ["RULES_AND_EVIDENCE", "VERDICT", "RESEARCHERS", "OBJECTION_KINDS"], VERDICT_SHAPE, verdict=True)
_add("answer", "Research bots: answering the Review Bot", "The three research bots, answering the Review Bot's questions",
     ["RULES_AND_EVIDENCE", "PANEL_NOTE", "EARLIER_ROUNDS", "VERDICT", "OBJECTIONS"], ["RULES_AND_EVIDENCE", "VERDICT", "OBJECTIONS"],
     ['"answers"', '"revised_tests"'], verdict=True)
for _w in ("buffett", "munger", "mechanical", "review"):
    _add("writeup_" + _w, f"{BOT_NAMES[_w]}: its write-up", f"{BOT_NAMES[_w]}'s plain-words write-up under every heading",
         ["COMPANY", "HOUSE_RULES", "PARTS"], ["PARTS"], ['"tests"', '"long"', '"gaps"'])
_add("writeup_short", "The short write-up of the verdict", "The plain-words retelling of the combined verdict",
     ["COMPANY", "HOUSE_RULES", "PARTS", "SUMMARIES"], ["PARTS"], ['"tests"', '"tags"', '"long"', '"gaps"', '"summary"'])
_add("format", "Format editor", "The format pass every text gets before it is posted", ["COMPANY", "HOUSE_RULES", "PARTS"], ["PARTS"],
     ['"items"', '"lead"', '"points"'])
_add("fact_check", "Fact checker", "Reads every statement of the four bots and the overall write-up before it is published, and flags any "
     "that contradicts the figures, the company's filings, its own account of itself or another bot", ["COMPANY", "FACTS", "FILINGS", "STATEMENTS"], ["FACTS", "STATEMENTS"],
     ['"problems"', '"id"', '"why"'])
_add("filing_news", "Foreign filings: what a 6-K reports", "Reads each 6-K a foreign holding files (jobs/edgar.py) and says whether it is "
     "routine, results, or news the owner must review; the word list in jobs/edgar.py is used when no AI answers", ["COMPANY", "FILING"], ["FILING"],
     ['"kind"', '"news"', '"why"'])
_add("house_rules", "House rules", "Shared by every write-up and the format pass", [], [])
_add("moderator", "Comment moderator", "Reads each visitor comment before it is shown (api/comments.js); if it can't be read, comments wait for you",
     ["NAME", "COMMENT"], ["NAME", "COMMENT"], ['"decision"', '"approve"', '"reject"', '"hold"'])
_add("desk_question", "Desk: Ask the AI a question", "The desk's Ask the AI box, for a question on one heading",
     ["RULES_AND_EVIDENCE", "TOPIC", "QUESTION"], ["RULES_AND_EVIDENCE", "QUESTION"])
_add("desk_rephrase", "Desk: Rephrase an answer", "The desk's Rephrase button", ["STYLE", "ANSWER"], ["ANSWER"])
_add("outside_research", "My own AI: the file for unfinished research", "The file I download from the desk for my own AI, when the bots or the Review Bot aren't finished",
     ["CODE", "PART_LIST", "PART_NAMES", "MATERIAL", "TASKS"], ["CODE", "PART_LIST", "PART_NAMES", "MATERIAL", "TASKS"], ['"tri_answer"', '"parts"'])
_add("outside_writeup", "My own AI: the file for unfinished write-ups", "The file I download from the desk for my own AI, when only plain-words write-ups are missing",
     ["CODE", "PART_LIST", "PART_NAMES", "TASKS"], ["CODE", "PART_LIST", "PART_NAMES", "TASKS"], ['"tri_answer"', '"parts"'])


def validate(name, text):
    """What an edited copy lacks, in plain words; [] when it can be used. Never quotes the text."""
    p = PROMPTS.get(name)
    if not p:
        return ["there is no prompt called " + str(name)[:40]]
    errs = []
    if not str(text).strip():
        errs.append("it is empty")
    if len(text) > MAX_CHARS:
        errs.append(f"it is {len(text)} characters long; the limit is {MAX_CHARS}")
    errs += [f"the part {{{{{f}}}}} is missing ({FIELDS[f]})" for f in p["required"] if "{{" + f + "}}" not in text]
    errs += [f"the answer format must still name {s}, or the script can't read the reply" for s in p["shape"] if s not in text]
    errs += [f"{{{{{f}}}}} isn't a part this prompt can fill" for f in sorted(set(FIELD.findall(text)) - set(p["fields"]))]
    return errs


def version(t):
    return hashlib.sha256(t.encode("utf-8")).hexdigest()[:12]


# ---------------------------------------------------------------- reading them
_CACHE = None


def _testing():
    return "pytest" in sys.modules or "unittest" in sys.modules and os.environ.get("TRI_PROMPTS_DIR")


def _get(path, ref):
    import urllib.request
    tok = os.environ.get("TRI_PRIVATE_TOKEN")
    req = urllib.request.Request(f"https://api.github.com/repos/{PRIVATE_REPO}/contents/{path}?ref={ref}",
                                 headers={"Authorization": "Bearer " + tok, "Accept": "application/vnd.github+json", "User-Agent": "tri-prompts"})
    return json.load(urllib.request.urlopen(req, timeout=30))


def _folder(ref, folder, names):
    """{file name: text} of the wanted files in one folder of the private repo ({} if the folder doesn't exist)."""
    import urllib.error
    try:
        listing = _get(folder, ref)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return {}
        raise
    return {f["name"]: base64.b64decode(_get(f"{folder}/{f['name']}", ref)["content"]).decode("utf-8")
            for f in listing if f.get("type") == "file" and f["name"] in names}


def _load():
    """Originals and edits, read once per job. Raises Unavailable with a plain reason."""
    global _CACHE
    if _CACHE is not None:
        return _CACHE
    wanted = set(PINS)
    local = os.environ.get("TRI_PROMPTS_DIR")
    if local and _testing():   # tests only: a folder with original/ and edited/ (stand-ins in tests/fixtures/prompts)
        read = lambda d: {f: open(os.path.join(d, f), encoding="utf-8", newline="").read()
                          for f in (os.listdir(d) if os.path.isdir(d) else []) if f in wanted}
        orig, edits = read(os.path.join(local, "original")), read(os.path.join(local, "edited"))
        check_pins = os.environ.get("TRI_PROMPTS_PINNED") == "1"
    else:
        if not os.environ.get("TRI_PRIVATE_TOKEN"):
            raise Unavailable("The prompts live in the private repo and TRI_PRIVATE_TOKEN isn't set for this job, so no AI was asked.")
        try:
            orig, edits = _folder(ORIGINALS[0], ORIGINALS[1], wanted), _folder(EDITS[0], EDITS[1], wanted)
        except Exception as e:
            code = getattr(e, "code", None)
            raise Unavailable(f"Couldn't read the prompts from the private repo ({'GitHub said ' + str(code) if code else type(e).__name__}), "
                              "so no AI was asked. Nothing was recorded; run it again once GitHub answers.")
        check_pins = True
    missing = sorted(w[:-4] if w.endswith(".txt") else w for w in wanted - set(orig))
    if missing:
        raise Unavailable(f"These original prompts are missing from the private repo: {', '.join(missing)}. No AI was asked.")
    if check_pins:
        bad = [f for f in PINS if hashlib.sha256(orig[f].encode("utf-8")).hexdigest() != PINS[f]]
        if bad:
            raise Unavailable(f"These original prompts in the private repo differ from the reviewed ones: {', '.join(bad)}. "
                              "Edit prompts from the desk (that keeps the original); no AI was asked.")
    edited = {f[:-4]: t for f, t in edits.items() if f.endswith(".txt")}
    for n, t in edited.items():
        errs = validate(n, t)
        if errs:
            raise Unavailable(f"The edited {PROMPTS[n]['title']} prompt can't be used: {'; '.join(errs)}. Fix it on the desk, or go back "
                              "to the original. No AI was asked.")
    _CACHE = dict(original={f[:-4]: t for f, t in orig.items() if f.endswith(".txt")}, edited=edited, voices=json.loads(orig["voices.json"]))
    return _CACHE


def ready():
    """Read and check every prompt now, at the start of a job, so a problem stops it before anything is asked."""
    _load()


_USED = {}


def text(name):
    """The template to use: the owner's edited copy when there is one, else the original."""
    d = _load()
    if name in d["edited"]:
        _USED[name] = version(d["edited"][name])
        return d["edited"][name]
    return d["original"][name]


def render(name, **values):
    """Fill the template's parts in one pass (text put in is never scanned again). A part with no value stays as written."""
    return FIELD.sub(lambda m: values[m.group(1)] if m.group(1) in values else m.group(0), text(name))


def voice(who):
    """How a bot thinks and writes, in a few words (the format pass tells the editor whose text it is reformatting)."""
    return _load()["voices"][who]


def edits_used():
    """{name: version} of every edited prompt used by this job so far ({} when none)."""
    return dict(_USED)


def verdict_edits():
    """{name: version} of the edited prompts that shape a verdict (research and review). {} when the prompts can't be read."""
    try:
        d = _load()
    except Unavailable:
        return {}
    return {n: version(t) for n, t in sorted(d["edited"].items()) if PROMPTS[n]["verdict"]}


def export():
    """The desk's list (TRI-private main:prompts/index.json): names, titles, parts and rules. No prompt text."""
    return {"note": "Written by jobs/prompts.py --export in the public repo. Do not edit by hand.", "fields": FIELDS, "max_chars": MAX_CHARS,
            "prompts": [dict(name=n, **p) for n, p in PROMPTS.items()]}


if __name__ == "__main__":
    if "--export" in sys.argv:
        print(json.dumps(export(), indent=1))
    elif "--check" in sys.argv:   # names and versions only, never the text: workflow logs are public
        try:
            d = _load()
        except Unavailable as e:
            print(e); sys.exit(1)
        print(f"All {len(PINS)} original prompt files match their fingerprints.")
        for n, t in sorted(d["edited"].items()):
            print(f"Edited on the desk: {PROMPTS[n]['title']} (version {version(t)})")
