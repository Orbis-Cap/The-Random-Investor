"""Plain words: rewrite an AI verdict's reasoning so anyone can read it (house style, PROTOCOL 0d).

The research runs write their reasoning for the record: steps, form numbers, method codes. After
the verdict is fixed, this job asks a free model to retell each test in plain words, in the
spirit of Buffett's and Munger's letters: verdict first, short sentences, a little dry wit, every
term explained. It never changes a result. The record keeps both: the full working, and this.

Checks before anything is saved (a failed text is retried on the next model, then left out,
and the site falls back to the full working):
  - the same verdict word (Pass or Fail) opens each test's text
  - no step numbers, form or item numbers, method codes or script field names
  - every number in the text appears in that test's full working (no new figures)
  - no quotation marks (so no invented quotes), no hype words (tools/style.py)
  - 2 to 5 sentences per test, under 110 words

    python3 jobs/plain.py research/<id>/<date>-entry.json [--name "Company name"]
    python3 jobs/plain.py --missing [--id CIK...]   # every verdict on record without plain words yet

Writes research/<id>/<date>-<kind>-plain.json beside the research file (that file itself is never edited).
"""
import argparse, glob, json, os, re, sys, time
from common import ROOT

sys.path.insert(0, os.path.join(ROOT, "tools"))
TESTS = ["understand", "moat", "economics", "management", "balance", "predict", "valuation"]
NAMES = ["Understandability", "Durable advantage", "Business economics", "Management", "Balance sheet", "Predictability", "Valuation"]
JARGON = [r"\bsteps? \d", r"\bitem \d", r"\b(8|10)-[kq]\b", r"\bmethod [abc]\b",  r"\bxbrl\b", r"\bpeer_\w+",
          r"\b\w+_\w+\b", r"\bsection \d", r"\bP\d\b", r"\btest \d", r"\bdef 14a\b", r"\bsic\b", r"\bcik\b"]
# How the sausage is made never reaches a visitor: no scripts, packs, field names, JSON, protocol sections
# or talk about the AI itself. The reader should meet the company, not the machinery.
INTERNALS = [r"\bscripts?\b", r"\b(?:evidence|research|data) packs?\b|\bthe pack(?:'s)?\b(?! of)", r"\bjson\b", r"\b(?:the research|tri's|our|research) protocol\b|(?<=\bthe )protocol(?=(?:'s)? (?:needs|requires|says|asks|rules?|demands|allows|sets|calls|test|threshold|minimum)\b)|\bprotocol (?:section|rule|step|version)s?\b|\bsection \d\w* of the protocol\b", r"\bschema\b", r"\b(?:data|json|pack|record) fields?\b|\bfield names?\b",
             r"\bjson objects?\b", r"\bnull\b", r"\bthe (ai|model|researcher|reviewer)\b", r"\bcalibrat\w*", r"\bworking threshold\b",
             r"\brule \d", r"\bshown as (zero|0)\b", r"\bcount (is|was )?shown\b", r"[{}\[\]<>|=]", r"\w:\s*[\"“]", r"\b(result|reason|missing):",
             r"\b(true|false)\b", r"\bdata (set|point)s?\b"]
# The verdict sits beside the heading already; a bullet that says it again is filler.
VERDICT_WORD = r"\b(fail|fails|failed|failing|pass|passes|passed)\b"
# a space in a pattern also matches the narrow and non-breaking spaces some AIs write ("Test\u202f5" passed, critic 146 recheck)
JARGON = [p.replace(" ", r"\s") for p in JARGON]
INTERNALS = [p.replace(" ", r"\s") for p in INTERNALS]


def numbers(s):
    """Numbers as written, normalised: 1,850 -> 1850; 160% -> 160; $1.85B -> 1.85."""
    return {n.replace(",", "").rstrip(".") for n in re.findall(r"\d[\d,]*\.?\d*", s)}


_ALLOWED = {}


def allowed(working):
    """The numbers a retelling may use: those in the working, and the same numbers rounded the way people write them
    (1.5414 -> 1.54 or 1.5; 0.3873 -> 38.7%; 1,207,700,000 -> 1.21 billion or 1,208 million). Never a new figure."""
    if working in _ALLOWED:
        return _ALLOWED[working]
    out = set(numbers(working))
    def add(v):
        for k in (0, 1, 2):
            r = round(v, k)
            out.add(f"{r:.{k}f}"); out.add(f"{r:.{k}f}".rstrip("0").rstrip(".") if "." in f"{r:.{k}f}" else f"{r:.{k}f}")
    for n in list(out):
        try:
            x = float(n)
        except ValueError:
            continue
        add(x)
        if abs(x) < 10:
            add(x * 100)
        if abs(x) >= 1e5:
            add(x / 1e6); add(x / 1e9)
    for n, unit in re.findall(r"(\d[\d,]*\.?\d*)\s?(million|[kK])\b", working):   # $1,656.6 million is $1.7 billion; $120k is $120,000
        x = float(n.replace(",", ""))
        if unit != "million":
            out.add(f"{x * 1000:.0f}")
        elif x >= 1000:
            add(x / 1000)
    _ALLOWED[working] = out
    return out


# ---- One shared way to ask a model. A model that is out of quota is left alone for the rest of the run: asking it again and
# again uses up the next day's free allowance, and the research runs then fail. --------------------------------------------
_DEAD = set()


# Write-ups the owner uploaded from an AI of their own (jobs/outside.py): {(research file, part): {"spec", "reply"}}. Each is
# tried first, like one more model, through the same checks; what a check refuses is noted for the desk.
_OWN, _NOW, OWN_NOTES = {}, [None], []


def _with_own(path, part, chain):
    own = _OWN.get((path, part))
    _NOW[0] = (path, part) if own else None
    return ([own["spec"]] if own else []) + chain


def _own_note(spec, part, key, errs):
    if spec.startswith("own:") and errs:
        OWN_NOTES.append((part, key, "; ".join(errs[:3])))


_SLOW = {}
_DUE = []


def research_due():
    """Research that will run today on the free AIs and hasn't yet: a drawn company with no verdict that still has automatic
    tries left and hasn't been tried today, or a Retry press on the desk. While any is due, the write-ups leave Gemini (the
    researchers' first AI) and OpenRouter's 50 free requests a day (the Review Bot's) alone, so the research gets them first
    (critic 141). A company whose automatic tries are used up, or that was already tried today, no longer holds them back,
    so the write-ups are never locked out for days (critic 142). Other services are used as before."""
    if not _DUE:
        try:
            import research_queue
            from common import events
            today = dt.date.today().isoformat() if "dt" in globals() else __import__("datetime").date.today().isoformat()
            try:
                rows = {r["id"]: r for r in json.load(open(research_queue.QUEUE, encoding="utf-8")).get("waiting") or []}
            except (OSError, ValueError):
                rows = {}
            auto = [w for w in research_queue.waiting(events())
                    if int((rows.get(w["id"]) or {}).get("auto", 0)) < research_queue.MAX_AUTO_TRIES]
            # The queue starts one research run a day (research_queue.plan). It is due while a run is going (it may take hours,
            # critic 141 recheck) or while today's run hasn't started; once today's has run, other waiting companies wait for
            # tomorrow and don't hold the AIs all day (critic 142 recheck).
            # On Actions the run list comes from GitHub; the run this job is part of (research.yml writes its own company's
            # write-ups after the research) is not "a research run going", but it is today's run
            runs = None
            if os.environ.get("GITHUB_REPOSITORY") and os.environ.get("GITHUB_TOKEN"):
                me = os.environ.get("GITHUB_RUN_ID", "")
                runs = research_queue.research_runs(with_id=True)
            if runs is None:
                tried = any(today in ((rows.get(w["id"]) or {}).get("tries") or []) for w in auto)
                due = bool(auto) and not tried
            else:
                due = (any(r[0] in research_queue.ACTIVE and str(r[3]) != me for r in runs)
                       or (bool(auto) and not any(r[1] == today for r in runs)))
            _DUE.append(due or bool(glob.glob(os.path.join(ROOT, "requests", "research", "*.json"))))
        except Exception as e:   # can't tell: keep Gemini and OpenRouter for the research, the safe side
            print(f"  research waiting? couldn't tell ({e}); Gemini and OpenRouter are kept for it", flush=True)
            _DUE.append(True)
    return _DUE[0]


def _ask(prov, model, text):
    """Ask once; a model that answers 429 (out of quota, after research.ask's own waits) or 400 is skipped for the rest of this
    run. When every model is out, _out_of_time() turns true, so every loop stops asking and saves the clean parts so far."""
    import research
    spec = f"{prov}:{model}"
    if prov == "own":
        own = _OWN.pop(_NOW[0], None)
        if not own:
            raise RuntimeError("an uploaded answer is read once")
        return own["reply"] if isinstance(own["reply"], dict) else {}
    if spec in _DEAD:
        raise RuntimeError("skipped: out of quota earlier in this run")
    if prov in ("openrouter", "gemini") and research_due():
        raise RuntimeError(f"skipped: {prov}'s free requests are kept for the research due today (it runs first)")
    try:
        out = research.parse_json(research.ask(prov, model, text))
    except Exception as e:
        # out of quota, refused, unpaid, or gone from the service (404: the free model was withdrawn): not asked again this run
        # 401/403: the key is refused or a paid service's balance is empty
        if re.search(r"\b(429|400|401|402|403|404)\b|Too Many Requests|Bad Request|Payment Required|Not Found|Forbidden|Unauthorized", str(e)):
            _DEAD.add(spec)
        # busy or too slow (503 after research.ask's own waits, a read that timed out after 5 minutes): twice in a run and the
        # model is not asked again, so one stuck service can't eat the run's time (30 Dec: four short Valuation views waited
        # on a busy Gemini and a timing-out NVIDIA model)
        elif re.search(r"\b(500|502|503|504)\b|timed out|Service Unavailable|Gateway", str(e)):
            _SLOW[spec] = _SLOW.get(spec, 0) + 1
            if _SLOW[spec] >= 2:
                _DEAD.add(spec)
        raise
    return out if isinstance(out, dict) else {}


def _part(out, part, key, n_tests=1):
    """A heading's part of a model answer, whichever shape the model used ({"long": {"moat": [...]}} or, asked about one
    heading, {"long": [...]}). Anything else counts as missing."""
    v = out.get(part) if isinstance(out, dict) else None
    if isinstance(v, dict):
        return v.get(key)
    if n_tests == 1 and v is not None and not isinstance(v, dict):
        return v
    return None


def label_problems(t):
    """A placeholder label that could not be mapped back to a real name (the model made one up), or markdown."""
    import research
    errs = []
    m = research.PLACEHOLDER.search(t or "")
    if m:
        errs.append(f"made-up label '{m.group(0)}' (keep labels exactly as the working writes them, or name the thing in plain words)")
    if re.search(r"\*\*|__|`|^#", t or "", re.M):
        errs.append("markdown (no asterisks, underscores, backticks or # marks; the page does the bold)")
    return errs


def readers_map(path, name=None):
    """The map from the working's blind labels back to real names (research.unblind_map), for this research file."""
    import research
    try:
        r = json.load(open(path))
        d = os.path.dirname(path)
        pack = json.load(open(os.path.join(d, r["pack_file"])))
    except (OSError, ValueError, KeyError, TypeError):
        return []
    try:
        blinded = json.load(open(os.path.join(d, re.sub(r"-pack\.json$", "-pack-blinded.json", r["pack_file"]))))
    except (OSError, ValueError):
        blinded = None
    return research.unblind_map(pack, blinded, name)


def for_readers(o, maps):
    """Model output with the real names back and markdown stripped, before it is checked and saved."""
    import research
    return research.unblind(o, maps)


SOFT = re.compile(r"words \(want|bullets \(want|more than one sentence|three details open|quote of|same point twice")


def near_miss(items, errs):
    """A long version whose only faults are length and rhythm (never a made-up number, a label, jargon or a verdict word)."""
    return isinstance(items, list) and len(items) >= 4 and all(isinstance(x, dict) and str(x.get("point", "")).strip()
                                                               and len(str(x.get("detail", "")).split()) >= 6 for x in items) \
        and all(SOFT.search(e) for e in errs)


def problems(text, verdict, working, max_words=70, sentences=(2, 4), max_numbers=3, added=(0, 0)):
    """added: (words, sentences) the caller put around a one-line text to check it; they are left out of what the writer is told."""
    errs = []
    t = (text or "").strip()
    if not t:
        return ["empty"]
    if not re.match(rf"^\W*{verdict}\b", t, re.I):
        errs.append(f"does not open with the verdict ({verdict.capitalize()})")
    for pat in JARGON + INTERNALS:
        m = re.search(pat, t, re.I)
        if m:
            errs.append(f"jargon: {m.group(0)}")
    errs += label_problems(t)
    errs += claim_problems(t)
    new = sorted(n for n in numbers(t) - allowed(working) if n not in {"1", "2", "3", "10", "20", "50", "100"})
    if new:
        errs.append(f"numbers not in the full working: {new}")
    if re.search(r"[\"“”]", t):
        errs.append("quotation marks (no quotes in plain words)")
    words = len(t.split())
    n_sent = len(re.findall(r"[.!?](\s|$)", t))
    if words > max_words or not sentences[0] <= n_sent <= sentences[1]:
        lo, hi = sentences[0] - added[1], sentences[1] - added[1]
        errs.append(f"{words - added[0]} words, {n_sent - added[1]} sentences (want {lo if lo == hi else f'{lo}-{hi}'} sentence{'s' if hi > 1 else ''}, at most {max_words - added[0]} words)")
    if len(re.findall(r"\bmeaning\b", t, re.I)) > 1:
        errs.append("explains more than one term with 'meaning' (keep it to the one that matters)")
    if len(numbers(t)) > max_numbers:
        errs.append(f"{len(numbers(t))} figures (at most {max_numbers}: keep the one or two that decide it)")
    longest = max((len(x.split()) for x in re.split(r"[.!?](?:\s|$)", t) if x.strip()), default=0)
    if longest > 26:
        errs.append(f"a {longest}-word sentence (keep sentences short)")
    if "!" in t:
        errs.append("exclamation mark")
    import style
    e2 = []
    style.check_text("plain", t, e2, visitor=True)
    return errs + e2


def long_problems(items, working, lo=3, hi=5, dmax=30):
    """The long version: 3 to 5 bullets, each a short bold point and one plain sentence that a curious
    visitor can follow. Short quotes (12 words or fewer) from the filing are allowed; codes, step numbers,
    the machinery (scripts, packs, field names, JSON), restated verdicts and stubby filler are not."""
    if not isinstance(items, list) or not lo <= len(items) <= hi:
        return [f"long: {len(items) if isinstance(items, list) else 0} bullets (want {lo} to {hi})"]
    errs, seen_pts, openers = [], set(), {}
    import style
    for i, it in enumerate(items, 1):
        if not isinstance(it, dict):
            errs.append(f"long {i}: not an object"); continue
        pt, de = str(it.get("point", "")).strip(), str(it.get("detail", "")).strip()
        if not 2 <= len(pt.split()) <= 6:
            errs.append(f"long {i}: point has {len(pt.split())} words (want 2 to 6)")
        nd = len(de.split())
        if not 8 <= nd <= dmax:
            errs.append(f"long {i}: detail has {nd} words (want one full sentence of 8 to {dmax})")
        if len(re.findall(r"[.!?](\s|$)", de)) > 1:
            errs.append(f"long {i}: detail has more than one sentence")
        for q in re.findall(r"[\"“]([^\"”]+)[\"”]", de):
            if len(q.split()) > 12:
                errs.append(f"long {i}: quote of {len(q.split())} words (at most 12)")
        both = pt + " " + de
        unquoted = re.sub(r"[\"“][^\"”]*[\"”]", " ", both)
        for pat in JARGON + INTERNALS:
            m = re.search(pat, unquoted, re.I)
            if m:
                errs.append(f"long {i}: jargon: {m.group(0)}")
        m = re.search(VERDICT_WORD, unquoted, re.I)
        if m:
            errs.append(f"long {i}: restates the verdict ({m.group(0)})")
        errs += [f"long {i}: {e}" for e in label_problems(both) + claim_problems(unquoted)]
        key = re.sub(r"\W+", " ", pt.lower()).strip()
        if key in seen_pts:
            errs.append(f"long {i}: same point twice")
        seen_pts.add(key)
        op = " ".join(re.findall(r"\w+", de.lower())[:2])
        openers[op] = openers.get(op, 0) + 1
        if openers[op] == 3:
            errs.append(f"long: three details open with '{op}' (vary it)")
        new = sorted(n for n in numbers(both) - allowed(working) if n not in {"1", "2", "3", "10", "20", "50", "100"})
        if new:
            errs.append(f"long {i}: numbers not in the full working: {new}")
        if "!" in both:
            errs.append(f"long {i}: exclamation mark")
        e2 = []
        style.check_text(f"long {i}", unquoted, e2, visitor=True)
        errs += e2
    return errs


def gap_problems(items, n_missing):
    if not isinstance(items, list) or not 1 <= len(items) <= min(5, max(1, n_missing)):
        return [f"gaps: want 1 to {min(5, max(1, n_missing))} phrases"]
    errs = []
    for g in items:
        g = str(g).strip()
        if not 2 <= len(g.split()) <= 6:
            errs.append(f"gap '{g}': 2 to 6 words")
        for pat in JARGON + INTERNALS + [r"\bdata\b", r"\b[A-Z]{2,}\b", r"\bform\b", r"\([^)]*\)"]:
            if re.search(pat, g, 0 if pat.startswith(r"\b[A-Z]") else re.I):
                errs.append(f"gap '{g}': jargon"); break
    return errs


def plain_gap(m):
    """A fallback when no model wrote clean gaps: the researcher's own phrase, tidied."""
    g = re.sub(r"\s*\([^)]*\)", "", m)
    g = re.sub(r"\s+(data|figures)\b|\s+for [A-Z]\d\b|\bproxy\s+", "", g, flags=re.I).strip()
    g = re.sub(r"\bROE\b", "return on equity", g)
    return g[:1].upper() + g[1:]


# A heading never goes without its tag line: when no model writes a clean one, a plain stock line for the test
# and its result stands in (listed in tags_fallback), and the daily plain job keeps asking for a better one.
FALLBACK_TAGS = {
    "understand": {"pass": "Easy to explain", "fail": "Too hard to explain"},
    "moat": {"pass": "A moat that holds", "fail": "No moat in sight"},
    "economics": {"pass": "Earns its keep", "fail": "Returns run thin"},
    "management": {"pass": "Careful, candid stewards", "fail": "Stewardship in question"},
    "balance": {"pass": "Sleeps well at night", "fail": "Debt weighs it down"},
    "predict": {"pass": "Steady as she goes", "fail": "Hard to forecast"},
    "valuation": {"pass": "Priced with a cushion", "fail": "No margin of safety"},
}


def incomplete(path):
    """A plain file that lacks a test's text, tag line or long version, or the summary, or still uses a stock tag."""
    pf = re.sub(r"\.json$", "-plain.json", path)
    if not os.path.exists(pf):
        return True
    try:
        tests, _ = load(path)
        d = json.load(open(pf, encoding="utf-8"))
    except (OSError, ValueError, KeyError):
        return True
    keys = {t["key"] for t in tests}
    return bool(keys - set(d.get("tests") or {}) or keys - set(d.get("tags") or {}) or keys - set(d.get("long") or {})
                or not d.get("summary") or d.get("tags_fallback"))


def tag_problems(tag):
    t = (tag or "").strip()
    n = len(re.findall(r"[A-Za-z’']+", t))
    errs = [] if 2 <= n <= 5 else [f"tag has {n} words (want 3 or 4)"]
    if re.search(r"\d|[\"“”!]", t):
        errs.append("tag has a number, quote or exclamation mark")
    for pat in JARGON:
        if re.search(pat, t, re.I):
            errs.append("tag jargon")
    import style
    style.check_text("tag", t, errs, visitor=True)
    return errs

# The prompts themselves (house rules, write-ups, format pass) live in jobs/prompts.py, where the desk can edit them.


def prompt_for(name, tests, summaries):
    parts = "\n\n".join(f"[{t['key']}] {t['name']}: the verdict was {t['result'].upper()}.\nFull working:\n{t['reasoning']}"
                          + (f"\nNot found in the filings: {'; '.join(t['missing'])}" if t.get("missing") else "") for t in tests)
    import prompts
    return prompts.render("writeup_short", COMPANY=name, HOUSE_RULES=prompts.text("house_rules"), PARTS=parts, SUMMARIES=chr(10).join(summaries))


# ---- One source for every request. The jobs send these texts to the free AIs, and the file for the owner's own AI
# (jobs/outside.py) carries the very same ones, so the two can't drift apart (tests/test_same_prompts.py).
def short_request(path, name=None, keys=None):
    """The combined write-up. keys: the headings still to write, and "summary" (None = everything)."""
    tests, summaries = load(path)
    every = [t["key"] for t in tests] + ["summary"]
    keys = every if keys is None else [k for k in every if k in keys]
    whole = "summary" in keys   # the summary is written from every heading
    ask = prompt_for(name or "the company", tests if whole else [t for t in tests if t["key"] in keys], summaries)
    have = [k for k in every if k not in keys]
    if have:
        ask += (f"\n\nAlready written, and kept as they are: {', '.join(have if whole else ['summary'])}. "
                "Leave them out of your answer; write only the rest.")
    return ask + feedback_text(path, "plain", keys)


def bot_request(path, who, name=None, keys=None):
    """One bot's write-up of these headings (None = all)."""
    maps = readers_map(path, name)
    tests = [t for t in bot_tests(path, who) if keys is None or t["key"] in keys]
    for t in tests:
        t["reasoning"] = for_readers(t["reasoning"], maps)
    return bot_prompt(name or "the company", who, tests) + feedback_text(path, who, [t["key"] for t in tests])


def retry_text(faults):
    """Added when an answer was refused: what the checks found."""
    return "\n\nYour previous answer broke these rules; rewrite the whole JSON and fix them:\n" + "\n".join(faults)


def format_request(name, items):
    """These raw texts (raw_texts), laid out."""
    return fmt_prompt(name or "the company", items)


def check_request(path, name=None, keys=None):
    """The fact check of every statement a visitor would read, or of every statement under these headings (keys)."""
    import prompts
    f = facts_for(path)
    lines = "\n".join(f"[{s['id']}] ({BOT_NAMES.get(s['who'], 'Overall write-up')}, {s['key']}"
                      + (f", call {str(s['call']).upper()}" if s.get("call") else "") + f") {s['text']}"
                      for s in statements(path) if keys is None or s["key"] in keys)
    return prompts.render("fact_check", COMPANY=name or f.get("name") or "the company", FACTS=facts_text(f), STATEMENTS=lines,
                          FILINGS=filing_excerpts(path, keys=keys) or "(no filing text was collected for this company)")


def check_scope(path):
    """The headings a fact check needs to read: those holding a line no AI has read in its present words, when an AI has
    already checked the rest (30 Dec: after four new Valuation views, a check of all 370 lines, 260,000 characters, was too
    big for every service left that day; the 44 new lines alone fit). Every bot's lines under those headings are read
    together, so two bots that contradict each other there are still caught. None = read everything."""
    try:
        prev = json.load(open(check_file(path), encoding="utf-8"))
    except (OSError, ValueError):
        return None
    checked = prev.get("checked") or {}
    if not checked:
        return None
    st = statements(path)
    todo = [x for x in st if checked.get(x["id"]) != _sha(x["text"])]
    if not todo or len(todo) * 2 > len(st):
        return None
    return {x["key"] for x in todo}


def _edits():
    """The version of each prompt edited on the desk that this job used, for the file it writes (never the text)."""
    import prompts
    e = prompts.edits_used()
    return {"prompt_edits": e} if e else {}


def load(path):
    r = json.load(open(path))
    comb = r.get("combined") or {}
    tests = []
    for t in comb.get("tests", []):
        k = TESTS[int(t["id"]) - 1]
        tests.append(dict(key=k, name=NAMES[int(t["id"]) - 1], result=t["result"], reasoning=t.get("reasoning", "") or "",
                          missing=[m for m in t.get("missing") or [] if not re.search(r"withheld", m, re.I)]))
    runs = r.get("runs") or ([r["run"]] if r.get("run") else [])
    summaries = [(run.get("overall") or {}).get("summary", "") for run in runs if (run.get("overall") or {}).get("summary")]
    return tests, summaries


def write(path, name=None, keep=True):
    import research, models
    tests, summaries = load(path)
    if not tests:
        print(f"{path}: no tests; skipped"); return False
    maps = readers_map(path, name)
    name = name or "the company"
    _FACTS_NOW.clear(); _FACTS_NOW.update(facts_for(path))
    for t in tests:                       # checks run on the readable working: real names, as the saved words have them
        t["reasoning"] = for_readers(t["reasoning"], maps)
    summaries = [for_readers(x, maps) for x in summaries]
    working_all = " ".join(t["reasoning"] for t in tests) + " " + " ".join(summaries)
    best, used_by = None, set()
    pf = re.sub(r"\.json$", "-plain.json", path)
    if keep and os.path.exists(pf):   # fill in what an earlier run left out; the clean parts it wrote stay as they are
        old = json.load(open(pf, encoding="utf-8"))
        stock = set(old.get("tags_fallback") or [])
        best = dict(tests=dict(old.get("tests") or {}), tags={k: v for k, v in (old.get("tags") or {}).items() if k not in stock},
                    summary=old.get("summary") or {}, long=dict(old.get("long") or {}), gaps=dict(old.get("gaps") or {}))
        used_by |= {m.strip() for m in str(old.get("model", "")).split(",") if m.strip()}
    done = lambda: best and len(best["tests"]) == len(tests) and len(best["tags"]) == len(tests) and best["summary"] and len(best["long"]) == len(tests)
    def score(out):
        got, errs, tags, longs = {}, {}, {}, {}
        gaps = {}
        for t in tests:
            if left is not None and t["key"] not in left:   # finished earlier, so not asked for
                continue
            if t.get("missing"):
                gv = (out.get("gaps") or {}).get(t["key"])
                if not gap_problems(gv, len(t["missing"])):
                    gaps[t["key"]] = [str(g).strip() for g in gv]
            lv = (out.get("long") or {}).get(t["key"])
            le = long_problems(lv, t["reasoning"])
            if not le:
                longs[t["key"]] = [{"point": str(x["point"]).strip(), "detail": str(x["detail"]).strip()} for x in lv]
            else:
                errs.setdefault(t["key"] + " long", le)
            txt = str((out.get("tests") or {}).get(t["key"], "")).strip()
            e = problems(txt, t["result"], t["reasoning"])
            (errs.__setitem__(t["key"], e) if e else got.__setitem__(t["key"], txt))
            tg = str((out.get("tags") or {}).get(t["key"], "")).strip()
            if tg and not tag_problems(tg):
                tags[t["key"]] = tg
        overall = "fail" if any(t["result"] == "fail" for t in tests) else "pass"
        sm = out.get("summary") if isinstance(out.get("summary"), dict) else {}
        head, pts, closer = str(sm.get("headline", "")).strip(), [str(x).strip() for x in (sm.get("points") or [])], str(sm.get("closer", "")).strip()
        se = [f"headline: {e}" for e in problems(head + " It stands.", overall, working_all, max_words=35, sentences=(2, 3), max_numbers=2, added=(2, 1))]   # "Fail: why." or "Fail. Why."
        if not 3 <= len(pts) <= 4:
            se.append(f"{len(pts)} points (want 3 or 4)")
        for i, x in enumerate(pts):
            se += [f"point {i + 1}: {e}" for e in problems("Fail. " + x, "fail", working_all, max_words=24, sentences=(2, 2), max_numbers=2, added=(1, 1))]
        se += [f"closer: {e}" for e in problems(overall.capitalize() + ". " + closer, overall, working_all, max_words=26, sentences=(2, 2), max_numbers=1, added=(1, 1))]
        summ = dict(headline=head, points=pts, closer=closer)
        return got, errs, tags, summ, se, longs, gaps

    for spec in ([] if done() else _with_own(path, "short", models.choose()["chain"])):
        if _out_of_time() and not spec.startswith("own:"):
            print("  time budget spent; saving what is clean", flush=True)
            break
        prov, model = spec.split(":", 1)
        left = None if not best else [t["key"] for t in tests if not all(t["key"] in best[x] for x in ("tests", "long", "tags"))] + ([] if best["summary"] else ["summary"])
        ask_text = prompt = short_request(path, name, left)   # what is still missing by now
        for attempt in (1, 2):            # a second try on the same model is told exactly what to fix
            try:
                time.sleep(float(os.environ.get("TRI_PAUSE", "4")))
                out = for_readers(_ask(prov, model, ask_text), maps)
            except Exception as e:
                print(f"  {spec}: {e}", flush=True); break
            got, errs, tags, summ, se, longs, gaps = score(out)
            actual = research.LAST_MODEL.pop("openrouter", model) if prov == "openrouter" else model
            print(f"  {prov}:{actual} try {attempt}: {len(got)} of {len(tests)} tests clean, {len(tags)} tags" + (f"; summary: {se}" if se else ""), flush=True)
            for k, e in errs.items():
                print(f"    {k}: {e}", flush=True)
                _own_note(spec, "short", k, e)
            _own_note(spec, "short", "summary", se)
            best = best or dict(tests={}, tags={}, summary={}, long={}, gaps={})
            for k, v in gaps.items():
                best["gaps"].setdefault(k, v)
            for k, v in longs.items():
                if k not in best["long"]:
                    best["long"][k] = v; used_by.add(f"{prov}:{actual}")
            for k, v in got.items():                      # each part is checked on its own, so keep
                if k not in best["tests"]:                # the first clean version of each, whichever
                    best["tests"][k] = v; used_by.add(f"{prov}:{actual}")      # model wrote it
            for k, v in tags.items():
                if k not in best["tags"] and k in best["tests"]:
                    best["tags"][k] = v; used_by.add(f"{prov}:{actual}")
            if not se and not best["summary"]:
                best["summary"] = summ; used_by.add(f"{prov}:{actual}")
            if len(best["tests"]) == len(tests) and len(best["tags"]) == len(tests) and best["summary"] and len(best["long"]) == len(tests):
                break
            got = {k: v for k, v in best["tests"].items()}
            errs = {k: e for k, e in errs.items() if (k[:-5] not in best["long"] if k.endswith(" long") else k not in best["tests"])}
            se = [] if best["summary"] else se
            tags = best["tags"]
            fixes = [f"{k}: {'; '.join(e)}" for k, e in errs.items()] + ([f"summary: {'; '.join(se)}"] if se else []) + \
                    [f"{t['key']} tag: needs 3 or 4 witty words" for t in tests if t["key"] not in tags]
            ask_text = prompt + retry_text(fixes)
        if best and len(best["tests"]) == len(tests) and len(best["tags"]) == len(tests) and best["summary"] and len(best["long"]) == len(tests):
            break
    used = ", ".join(sorted(used_by))
    if not best or not best["tests"]:
        print(f"{path}: no clean plain words from any model; the site shows the full working"); return False
    best["tags_fallback"] = sorted(t["key"] for t in tests if t["key"] not in best["tags"])
    for t in tests:                                  # a heading never goes without its tag line
        best["tags"].setdefault(t["key"], FALLBACK_TAGS[t["key"]][t["result"]])
    if not best["tags_fallback"]:
        del best["tags_fallback"]
    for t in tests:                                  # gaps no model wrote cleanly: the tidied originals
        if t.get("missing") and t["key"] not in best["gaps"]:
            best["gaps"][t["key"]] = [plain_gap(m) for m in t["missing"]][:5]
    best = for_readers(best, maps)
    try:
        best["sources"] = sources(path)
    except Exception as e:
        print(f"  sources: {e}"); best["sources"] = {}
    out_path = re.sub(r"\.json$", "-plain.json", path)
    _dump(dict(source=os.path.relpath(path, ROOT), model=used, written=time.strftime("%Y-%m-%dT%H:%MZ", time.gmtime()),
               note="Plain-words retelling of the AI's full working (house style). The verdicts are the research file's.", needs_check=True, **best, **_edits()),
          out_path)
    print(f"wrote {os.path.relpath(out_path, ROOT)} ({len(best['tests'])} of {len(tests)} tests)")
    return True


ITEM_NAMES = {"1": "Business", "1a": "Risk factors", "3": "Legal proceedings", "7": "Management's discussion", "8": "Financial statements",
              "9a": "Controls and procedures"}


def _page_of(text, quote, start=0, end=None, with_pos=False):
    """The printed page number for a quotation. Filings print it at the foot of each page, just
    before the page break (kept in the text as evidence.PAGE_MARK), so the page is the number
    on its own line closest above the first break after the quote. With no break marks, nothing
    is guessed: a bare number elsewhere could be a footnote or a table cell. The AI's quotes may
    skip words ("...") or say "the Company", so six words in a row from the quote are enough."""
    import evidence
    if not text or not quote or evidence.PAGE_MARK not in text:
        return (None, None) if with_pos else None
    for part in re.split(r"\.{3}|…|\[[^\]]*\]", quote):
        words = re.findall(r"[A-Za-z0-9$%]+", part)
        for i in range(0, max(1, len(words) - 5)):
            win = words[i:i + 6]
            if len(win) < 6 or sum(w.lower() not in ("the", "company", "of", "and", "a", "to", "in") for w in win) < 3:
                continue
            pat = re.compile(r"\W+".join(re.escape(w) for w in win), re.I)
            m = pat.search(text, start, end if end is not None else len(text))
            if m:
                brk = text.find(evidence.PAGE_MARK, m.end())
                foot = re.findall(r"(?m)^\s*(?:page\s*)?(\d{1,3})\s*$", text[max(m.end(), brk - 400):brk]) if brk >= 0 else []
                page = int(foot[-1]) if foot else None
                return (page, m.start()) if with_pos else page
    return (None, None) if with_pos else None


# Which reported figures each test's calculations use (evidence.C names), and how a visitor would say them.
TEST_FIGURES = {
    2: ["revenue", "cost_of_revenue", "gross_profit", "operating_income"],
    3: ["net_income", "equity", "da", "capex"],
    4: ["acquisitions", "goodwill_impairment", "diluted_shares"],
    5: ["ltd_noncurrent", "ltd_total", "ltd_current", "debt_current", "st_borrowings", "cash", "st_investments",
        "operating_income", "interest", "net_income", "da", "capex", "diluted_shares"],
    6: ["operating_income", "revenue"],
    7: ["net_income", "da", "capex", "diluted_shares"],
}
FIGURE_NAMES = {"revenue": "sales", "cost_of_revenue": "cost of sales", "gross_profit": "gross profit", "operating_income": "operating profit",
                "net_income": "profit or loss", "da": "depreciation", "capex": "spending on property and equipment", "equity": "owners' equity",
                "acquisitions": "money spent buying businesses", "goodwill_impairment": "write-downs of past purchases",
                "diluted_shares": "share count", "ltd_noncurrent": "debt", "ltd_total": "debt", "ltd_current": "debt",
                "debt_current": "debt", "st_borrowings": "debt", "cash": "cash", "st_investments": "short-term investments",
                "interest": "interest paid"}
STATEMENT = {"income": ("revenue", "cost_of_revenue", "gross_profit", "operating_income", "net_income", "interest", "diluted_shares"),
             "cash flow": ("da", "capex", "acquisitions"),
             "balance sheet": ("equity", "cash", "st_investments", "ltd_noncurrent", "ltd_total", "ltd_current", "debt_current", "st_borrowings",
                               "goodwill_impairment")}
HEADINGS = {"income": r"consolidated statements? of (operations|income|loss|comprehensive (loss|income))",
            "cash flow": r"consolidated statements? of cash flows?",
            "balance sheet": r"consolidated (balance sheets?|statements? of financial position)"}
_FACTS = {}


def _years(ys):
    """[2022, 2023, 2024, 2026] -> '2022 to 2024, 2026'"""
    ys, out, i = sorted(set(ys)), [], 0
    while i < len(ys):
        j = i
        while j + 1 < len(ys) and ys[j + 1] == ys[j] + 1:
            j += 1
        out.append(str(ys[i]) if j == i else f"{ys[i]} and {ys[j]}" if j == i + 1 else f"{ys[i]} to {ys[j]}")
        i = j + 1
    return ", ".join(out)


def _statement_page(t, kind):
    """The printed page of a financial statement in a filing's text: the page break after the
    statement's own heading (not its mention in the contents or in the auditor's letter)."""
    import evidence
    if evidence.PAGE_MARK not in t:
        return None
    best = None
    i8 = re.search(r"(?im)^\s*item\s*8\.?\s*[^\n]{0,80}financial statements[^\n]*$", t)
    starts = [m.start() for m in re.finditer(r"(?im)^\s*item\s*8\b", t)]
    from_ = starts[1] if len(starts) > 1 else (i8.start() if i8 else 0)    # skip the contents page's "Item 8"
    for m in re.finditer(HEADINGS[kind], t[from_:], re.I):
        m = re.compile(re.escape(m.group(0))).search(t, from_ + m.start())
        line_start = t.rfind("\n", 0, m.start()) + 1
        line = t[line_start:t.find("\n", m.end()) if t.find("\n", m.end()) >= 0 else len(t)].strip()
        if len(line) > len(m.group(0)) + 40 or re.search(r"\.{4,}|\d\s*$", line):
            continue                       # a sentence or a contents line, not the statement's heading
        brk = t.find(evidence.PAGE_MARK, m.end())
        if brk < 0:
            continue
        nums = re.findall(r"(?m)^\s*(?:page\s*)?(?:F-)?(\d{1,3})\s*$", t[max(m.end(), brk - 400):brk])
        if nums:
            best = int(nums[-1])
            break
    return best


def figure_sources(test_id, cik, pack, find, text):
    """One footnote per filing that supplied a figure this test's calculations use: each year's
    figure is the latest one filed on or before the judging date, so this names that filing."""
    import evidence
    names = TEST_FIGURES.get(test_id) or []
    asof = pack.get("as_of")
    if not names or not asof:
        return []
    if cik not in _FACTS:
        try:
            _FACTS[cik] = evidence.sec(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json")["facts"]
        except Exception as e:
            print(f"  figure sources: {e}", flush=True); _FACTS[cik] = None
    facts = _FACTS[cik]
    if not facts:
        return []
    by_filing = {}                                 # filed date -> {plain name: [years]}
    for n in names:
        vals = evidence.yearly(facts, n, asof)
        filed = evidence.FILED.get((id(facts), n), {})
        for y in vals:
            f = filed.get(y)
            if f:
                by_filing.setdefault(f, {}).setdefault(n, []).append(y)
    refs = []
    for f, got in sorted(by_filing.items(), reverse=True):
        doc = find("10-K", f) or find("20-F", f) or find("40-F", f)
        if not doc:
            continue
        kinds = [k for k, members in STATEMENT.items() if any(n in members for n in got)]
        pages = []
        try:
            t = text(doc)
            for kd in kinds:
                pg = _statement_page(t, kd)
                if pg and pg not in pages:
                    pages.append(pg)
        except Exception:
            pass
        plain = {}
        for n, ys in got.items():
            plain.setdefault(FIGURE_NAMES.get(n, n), set()).update(ys)
        what = "; ".join(f"{name} for {_years(ys)}" for name, ys in plain.items())
        label = f"Annual report ({doc['form']}) filed {f}"
        if pages:                                  # the statements sit on neighbouring pages; a stray heading far
            pages = [p for p in pages if p <= min(pages) + 8]   # away (a schedule, an exhibit) is not one of them
        refs.append(dict(label=label, where=f"Financial statements: {what}", page=min(pages) if pages else None,
                         pages=sorted(pages), url=evidence.doc_url(cik, doc)))
    return refs


WEB_KIND = {"annual_report": "Annual report", "annual_information_form": "Annual information form", "mda": "Management's discussion and analysis",
            "circular": "Management information circular", "letter": "Letter to shareholders", "financial_statements": "Financial statements"}


def web_ref(d, loc, q, docs, folder):
    """A document read from the company's own website (protocol 1e): its title, page and link, labelled as not filed with the SEC."""
    web = (docs.get("company_website") or {}).get("documents") or []
    m = re.match(r"(?i)\s*(W\d+)", d)
    doc = next((x for x in web if m and x["id"].upper() == m.group(1).upper()), None)
    if not doc:
        return None
    page = None
    pm = re.search(r"(?i)\bp(?:age|\.)?\s*(\d+)", loc)
    try:
        text = open(os.path.join(folder, doc["text_file"])).read()
    except Exception:
        text = ""
    if q and text:                      # the page that really holds the quote wins over the one cited
        words = q.replace("…", " ").replace("...", " ").split()[:12]
        mm = re.search(r"\s+".join(map(re.escape, words)), text, re.I) if len(words) >= 4 else None
        at = mm.start() if mm else -1
        if at >= 0:
            i = text.rfind("[p. ", 0, at + 1)
            pg = re.match(r"\[p\. (\d+)\]", text[i:i + 12]) if i >= 0 else None
            page = int(pg.group(1)) if pg else None
    if page is None and pm:
        page = int(pm.group(1))
    kind = WEB_KIND.get(doc["type"], "Document")
    return dict(label=f"{kind}{' for ' + str(doc['year']) if doc.get('year') else ''}, published {doc['published']}, from the company's website (not filed with the SEC)",
                where="", page=page, url=doc["url"] + (f"#page={page}" if page and doc["url"].lower().split("?")[0].endswith(".pdf") else ""), web=True)


def sources(path, tests=None):
    """Per test: the filings the full working relied on, with a link and, where the quoted text
    can be found, the printed page. Figures computed by the script point to the annual report's
    financial statements (the SEC's XBRL data is filed with it)."""
    import evidence
    r = json.load(open(path))
    cid = os.path.basename(os.path.dirname(path))
    cik = re.sub(r"\D", "", cid).zfill(10)
    pack_f = os.path.join(os.path.dirname(path), r.get("pack_file") or "")
    pack = json.load(open(pack_f)) if os.path.isfile(pack_f) else {}
    docs = pack.get("documents") or {}
    filings = evidence.all_filings(cik)
    def find(form, filed):
        return next((f for f in filings if f["form"].startswith(form) and f["filingDate"] == filed), None)
    ar, px = docs.get("annual_report") or {}, docs.get("proxy") or {}
    tenk = find(ar.get("doc", "10-K"), ar.get("filed")) if ar else None
    proxy = find("DEF 14A", px.get("filed")) if px else None
    texts = {}
    def text(f):
        u = evidence.doc_url(cik, f)
        if u not in texts:
            texts[u] = evidence.filing_text(cik, f, pages=True)
        return texts[u]
    year = (ar.get("period") or ar.get("filed") or "")[:4]
    out = {}
    comb = r.get("combined") or {}
    for t in (tests if tests is not None else comb.get("tests", [])):
        k = TESTS[int(t["id"]) - 1]
        refs, seen = [], set()
        for e in t.get("evidence", []) or []:
            if not isinstance(e, dict):
                continue
            d, loc, q = str(e.get("doc", "")), str(e.get("location", "")), e.get("quote") or ""
            if d.startswith("10-K") and tenk:
                items = re.findall(r"item\s*(\d+[a-z]?)", loc, re.I)
                lab = ar.get("labels") or {}                # a 20-F or 40-F names its parts differently
                where = ", ".join(lab.get(i.lower()) or f"Item {i.upper()} ({ITEM_NAMES.get(i.lower(), '')})".replace(" ()", "") for i in items) or loc
                t10 = text(tenk)
                page = None
                for it in items:                           # the Item, among those cited, that really holds the quote
                    sec_txt = evidence.section(t10, it.lower()) if it.lower() in evidence.ITEM_RE else ""
                    at = t10.find(sec_txt[:300]) if sec_txt else -1
                    if at < 0:
                        continue
                    pg, pos = _page_of(t10, q, at, at + len(sec_txt), with_pos=True)
                    if pos is not None:
                        page, where = pg, f"Item {it.upper()} ({ITEM_NAMES.get(it.lower(), '')})".replace(" ()", "")
                        break
                ref = dict(label=f"Annual report ({tenk['form']}) for {year}, filed {tenk['filingDate']}", where=where, page=page, url=evidence.doc_url(cik, tenk))
            elif d.startswith(("DEF 14A", "proxy")) and proxy:
                ref = dict(label=f"Proxy statement filed {proxy['filingDate']}", where=loc, page=_page_of(text(proxy), q), url=evidence.doc_url(cik, proxy))
            elif re.match(r"(?i)^\s*W\d+\b", d) or "website" in d.lower():
                ref = web_ref(d, loc, q, docs, os.path.dirname(path))
                if not ref:
                    continue
            elif d.startswith("8-K"):
                lst = docs.get("item_4_02_restatements_5y") or docs.get("item_4_02_restatements_10y") or [] if "4_02" in loc else []
                for x in lst:
                    f = find("8-K", x["date"])
                    if f:
                        key = evidence.doc_url(cik, f)
                        if key not in seen:
                            seen.add(key)
                            refs.append(dict(label=f"Current report (8-K) filed {x['date']}", where="Item 4.02: accounts that can no longer be relied on", page=None, url=key))
                continue
            elif d.startswith("script") and tenk:
                ref = dict(label=f"Financial statements, annual report (10-K) for {year}", where="Item 8; earlier years from earlier annual reports, as filed with the SEC (XBRL)",
                           page=None, url=evidence.doc_url(cik, tenk))
            elif "pack" in d:
                ref = dict(label="Worked out by TRI from the company's own reported figures", where="", page=None, url=None)
            else:
                continue
            key = (ref["url"], ref["where"], ref["page"])
            if key not in seen:
                seen.add(key); refs.append(ref)
        refs += figure_sources(int(t["id"]), cik, pack, find, text)   # each reported figure: the filing it came from
        out[k] = refs
    pages = sum(1 for v in out.values() for x in v if x.get("page"))
    print(f"  sources: {sum(len(v) for v in out.values())} links, {pages} with a page number; text read: " +
          ", ".join(f"{u.rsplit('/', 1)[-1]} {len(t):,} chars" for u, t in texts.items()), flush=True)
    return out


# ---------------------------------------------------------------- each bot's own write-up
# Every bot gets the full layout under every heading: its verdict in plain words, a thorough long version that walks
# through every step, figure and factor it weighed, what the filings didn't show, and numbered sources with pages.
from prompts import BOT_NAMES   # noqa: E402  (each bot's prompt and voice: jobs/prompts.py, texts in the private repo)


def price_working(t7, kind=None):
    """Test 7 in words, as TRI's script worked it out (protocol section 2, Test 7): the working every bot's view under the
    Valuation heading is written from (owner, 30 Dec: all four bots give their reasons there, Pass or Fail). The call is the
    script's; the bots explain it in their own way of thinking and never change it. Only numbers the script produced."""
    if not t7 or t7.get("result") not in ("pass", "fail"):
        return ""
    pct = lambda x: f"{x * 100:.1f}%"
    L = ["This heading is worked out by TRI's own fixed price formula, the same for every company; the bots don't make this call. "
         "To be met, the share price must be at or below a conservative value a share AND the price must be no more times a "
         "year's owner earnings than the cheapest quarter of comparable companies. Don't retell the calculation (the page "
         "shows it above your view); give your own judgement of it, in your own way of thinking: whether the growth assumed is "
         "realistic for this business given what you found under the other headings (its volumes, prices, contracts, risks), "
         "how much the value depends on that growth (the values at other growth rates below), whether the quality of the "
         "business explains any of the gap to the price, and what would change your mind. Use only numbers given here or in "
         "your findings below; don't say whether the heading is met, as the page shows it."]
    if t7.get("base_owner_earnings"):
        L.append(f"Starting point: owner earnings averaged {_money(t7['base_owner_earnings'])} a year over the last five years.")
    if t7.get("growth_used") is not None:
        L.append("Growth assumed for the next ten years: " + pct(t7["growth_used"]) + " a year"
                 + (f" (the lower of the company's own ten-year growth, {pct(t7['growth_company'])}" if t7.get("growth_company") is not None else "")
                 + (f", and the competitors' median, {pct(t7['growth_peer_median'])})" if t7.get("growth_peer_median") is not None else ")" if t7.get("growth_company") is not None else "")
                 + ", then no growth at all after year ten.")
    if t7.get("discount_rate"):
        L.append(f"Each future year's owner earnings are discounted at {pct(t7['discount_rate'])}, the ten-year U.S. Treasury yield on {t7.get('as_of')}.")
    if t7.get("diluted_shares") and t7.get("conservative_value_per_share"):
        L.append(f"Divided over {_money(t7['diluted_shares'], '')} diluted shares, that gives a conservative value of ${t7['conservative_value_per_share']:,.2f} a share.")
    if t7.get("price"):
        ms = t7.get("margin_of_safety")
        L.append(f"The share price on {t7.get('as_of')} was ${t7['price']:,.2f}, "
                 + ("at or below" if t7.get("price_at_or_below_value") else "above") + " that value"
                 + (f": a margin of safety of {pct(ms)}" if isinstance(ms, (int, float)) and ms >= 0
                    else f": {pct(-ms)} above it, so there is no margin of safety" if isinstance(ms, (int, float)) else "") + ".")
        if t7.get("conservative_value_per_share") and not t7.get("price_at_or_below_value"):
            L.append(f"The price would have to come down to ${t7['conservative_value_per_share']:,.2f} or less for the first half to be met.")
    if t7.get("price_multiple"):
        L.append(f"Price multiple: the price is {t7['price_multiple']:.1f} times a year's owner earnings a share; the cheapest quarter of "
                 + (f"{t7['peer_multiples_n']} comparable companies" if t7.get("peer_multiples_n") else "comparable companies")
                 + (f" were at {t7['peer_multiple_p25']:.1f} times or less" if t7.get("peer_multiple_p25") else "")
                 + (", so this half is met." if t7.get("multiple_at_or_below_peer_p25") else ", so this half is not met."))
    L += price_sensitivity(t7)
    for m in t7.get("missing") or []:
        L.append(f"Not available: {m}")
    L.append("Both halves are met, so the price leaves a margin of safety." if t7["result"] == "pass"
             else "At least one half is not met, so the price leaves no margin of safety today.")
    if kind == "review":
        L.append("The company is already owned, so the price only says whether to buy more today. It is never a reason to sell; "
                 "the six business headings decide whether to keep it.")
    return "\n".join(x for x in L if x)


LENS_READING = r"(Read as an owner of the whole business:|Inverted:|Tally and base rate:)"


def _own_findings(reasoning, limit=3500):
    """A heading's working cut to fit the Valuation prompt, keeping the researcher's own closing reading (lens_*.txt) whole."""
    r = re.sub(r"\nFigures:.*", "", reasoning, flags=re.S)
    m = re.search(LENS_READING, r)
    if not m:
        return r[:limit]
    tail = r[m.start():]
    return (r[:max(0, limit - len(tail))].rstrip() + " ... " + tail) if len(r) > limit else r


def price_sensitivity(t7):
    """How much the conservative value moves with the growth assumed, worked out with the same formula (jobs/evidence.py
    value_per_share): the value at no growth and at a few other rates, and the yearly growth the share price takes for
    granted. Only arithmetic on the price test's own inputs."""
    base, g, rate, sh, price = (t7.get(k) for k in ("base_owner_earnings", "growth_used", "discount_rate", "diluted_shares", "price"))
    if not all(isinstance(x, (int, float)) and x for x in (base, rate, sh, price)) or not isinstance(g, (int, float)):
        return []
    import evidence
    vps = lambda x: evidence.value_per_share(base, x, rate, sh)
    rates = sorted({0.0, 0.03, round(g + 0.02, 3)} - {round(g, 3)})
    out = ["At other growth rates the same formula gives: " + "; ".join(f"{x * 100:.1f}% a year, ${vps(x):,.2f} a share" for x in rates if vps(x)) + "."]
    lo, hi = -0.5, 0.5
    if vps(lo) < price < vps(hi):
        for _ in range(60):
            mid = (lo + hi) / 2
            lo, hi = (mid, hi) if vps(mid) < price else (lo, mid)
        out.append(f"The share price of ${price:,.2f} equals the formula's value only if owner earnings grow about {lo * 100:.1f}% a year for "
                   f"ten years (then not at all), against {g * 100:.1f}% assumed.")
    return out


def _t7(path, r):
    try:
        pack = json.load(open(os.path.join(os.path.dirname(path), r.get("pack_file") or "")))
    except (OSError, ValueError, TypeError):
        pack = {}
    return pack.get("test7") or {}


def bot_tests(path, who):
    """The tests one bot wrote: a research run (by its lens), or the Review Bot's own assessments."""
    r = json.load(open(path))
    comb = {int(t["id"]): t for t in (r.get("combined") or {}).get("tests", []) if str(t.get("id", "")).isdigit() or isinstance(t.get("id"), int)}
    out = []
    figs = _figures_text(path, r)
    if who == "review":
        import review
        for tid, a in sorted(review.latest_assessments(r.get("review")).items(), key=lambda x: int(x[0])):
            tid = int(tid)
            if tid in comb and 1 <= tid <= 7:
                out.append(dict(id=tid, key=TESTS[tid - 1], name=NAMES[tid - 1], result=comb[tid]["result"], reasoning=a["assessment"] + figs.get(tid, ""), missing=[],
                                evidence=[dict(doc=c.get("doc", ""), location=c.get("location", ""), quote=c.get("quote", "")) for c in a.get("checked") or []]))
        return out + _price_test(path, r, out)
    run = next((x for x in r.get("runs") or [] if x.get("role") == who), None)
    for t in (run or {}).get("tests") or []:
        try:
            tid = int(t["id"])
        except (KeyError, TypeError, ValueError):
            continue
        if 1 <= tid <= 7:
            out.append(dict(id=tid, key=TESTS[tid - 1], name=NAMES[tid - 1], result=t.get("result", "fail"),
                            reasoning=(t.get("reasoning", "") or "") + figs.get(tid, ""),
                            missing=[m for m in t.get("missing") or [] if not re.search(r"withheld", m, re.I)], evidence=t.get("evidence") or []))
    return out + (_price_test(path, r, out) if out else [])


def _price_test(path, r, have):
    """The Valuation heading for a bot whose research didn't work it (the price is the script's, and a review never judges
    it): the script's working, so every bot gives its reasons there too (owner, 30 Dec). A bot's own Test 7 working, where
    its run has one, is kept and only gets the script's figures added."""
    t7 = _t7(path, r)
    text = price_working(t7, r.get("kind"))
    if not text:
        return []
    own = [t for t in have if t["id"] in (2, 6, 3)]   # its own findings on the advantage, the future and the economics
    if own:
        text += "\nWhat you found under the other headings (your own research, for judging the growth and the gap):\n" + "\n".join(
            f"{t['name']}: {_own_findings(t['reasoning'])}" for t in own)
    gaps = ["Any forecast of future owner earnings: the filings report past years only, so the growth used is an assumption"] \
        + [m for t in own for m in t.get("missing") or []][:5]
    for t in have:
        if t["id"] == 7:
            if "fixed price formula" not in t["reasoning"]:
                t["reasoning"] = text + "\n" + t["reasoning"]
            return []
    return [dict(id=7, key=TESTS[6], name=NAMES[6], result=t7["result"], reasoning=text, missing=list(t7.get("missing") or []) + gaps,
                 evidence=[dict(doc="script", location="test7", quote=""), dict(doc="evidence pack", location="test7", quote="")], by_script=True)]


def _figures_text(path, r):
    """The figure rows of each test, as the working's appendix: the company's value and the peers' median and top quarter."""
    out = {}
    try:
        pack = json.load(open(os.path.join(os.path.dirname(path), r.get("pack_file") or "")))
    except (OSError, ValueError):
        return out
    for f in pack.get("figures") or []:
        if not isinstance(f.get("test"), int):
            continue
        bits = [f"{f.get('metric')}: {f.get('value')}"] + [f"{k} {f[k]}" for k in ("peer_median", "peer_p25", "peer_p75") if f.get(k) is not None]
        out[f["test"]] = out.get(f["test"], "\nFigures:") + "\n- " + ", ".join(str(b) for b in bits)
    return out


def bots_needed(path):
    r = json.load(open(path))
    who = [x.get("role") for x in r.get("runs") or [] if x.get("role") in BOT_NAMES]
    try:
        import review
        if review.latest_assessments(r.get("review")):
            who.append("review")
    except Exception:
        pass
    return who


def bot_file(path, who):
    return re.sub(r"\.json$", f"-plain-{who}.json", path)


def bots_incomplete(path):
    try:
        need = bots_needed(path)
    except (OSError, ValueError):
        return False
    for who in need:
        f = bot_file(path, who)
        if not os.path.exists(f):
            return True
        d = json.load(open(f))
        keys = {t["key"] for t in bot_tests(path, who)}
        if keys - set(d.get("tests") or {}) or keys - set(d.get("long") or {}):
            return True
    return False


def bot_prompt(name, who, tests):
    parts = "\n\n".join(f"[{t['key']}] {t['name']}: {BOT_NAMES[who]}'s call was {t['result'].upper()}.\nIts full working:\n{t['reasoning']}"
                         + (f"\nNot found in the filings: {'; '.join(t['missing'])}" if t.get("missing") else "") for t in tests)
    import prompts
    return prompts.render("writeup_" + who, COMPANY=name, HOUSE_RULES=prompts.text("house_rules"), PARTS=parts)


def _out_of_time():
    """TRI_PLAIN_MINUTES: stop asking models once the budget is spent, so the write-ups can never cost the verdict itself
    (the research job's clock is shared). Whatever is clean is saved; the daily plain job fills in the rest."""
    lim = float(os.environ.get("TRI_PLAIN_MINUTES") or 0)
    if _DEAD:
        import models
        if all(c in _DEAD for c in models.choose()["chain"]):
            if "all" not in _DEAD:
                _DEAD.add("all"); print("  every free model is out of quota for today; saving what is clean, the rest waits for the next run", flush=True)
            return True
    return bool(lim) and time.time() - _T0 > lim * 60


_T0 = time.time()


def _new_basis(path, who, tests, best):
    """Record which working each formula heading (today: Valuation) was written from. OWNER (30 Dec 2026): "dont go for AI
    rewrite": a heading already written is never written again because its working or the instructions changed since;
    better instructions apply to companies written after the change. (tri.bot_plain still shows a "previous" version if a
    file carries one.)"""
    for t in tests:
        if t.get("by_script"):
            best["basis"].setdefault(t["key"], _sha(t["reasoning"]))


def write_bots(path, name=None, keep=True):
    """One plain file per bot: research/<id>/<date>-<kind>-plain-<lens|review>.json.
    Each heading is asked on its own (a short prompt the free models answer far more reliably than all seven at once),
    on every model in the chain, for TRI_BOT_ROUNDS rounds, until its short and long versions both pass the checks,
    so no box on the page is left without its long version. A long version whose only faults are length or rhythm is
    kept if nothing cleaner comes; the page shows the bot's full working only if no model wrote one at all."""
    import research, models
    try:
        need = bots_needed(path)
    except (OSError, ValueError):
        return
    maps = readers_map(path, name)
    chain = models.choose()["chain"]
    rounds = int(os.environ.get("TRI_BOT_ROUNDS", "3"))
    _FACTS_NOW.clear(); _FACTS_NOW.update(facts_for(path))
    for who in need:
        tests = bot_tests(path, who)
        if not tests:
            continue
        out_path = bot_file(path, who)
        best = dict(tests={}, long={}, gaps={})
        used_by = set()
        if keep and os.path.exists(out_path):
            old = json.load(open(out_path, encoding="utf-8"))
            best = dict(tests=dict(old.get("tests") or {}), long=dict(old.get("long") or {}), gaps=dict(old.get("gaps") or {}),
                        **({"previous": old["previous"]} if old.get("previous") else {}), basis=dict(old.get("basis") or {}))
            used_by |= {m.strip() for m in str(old.get("model", "")).split(",") if m.strip()}
        best.setdefault("basis", {})
        _new_basis(path, who, tests, best)
        near = {}
        # First all of this bot's unwritten headings in one request (one answer usually covers them all); then each heading that is
        # still missing or failed a check is asked on its own, so a company costs a handful of requests, not dozens.
        for t in tests:
            t["reasoning"] = for_readers(t["reasoning"], maps)
        # One AI writes the whole bot where it can (owner, 26 Dec): the AI that already wrote part of this bot is asked first,
        # then the chain in its order (Gemini, OpenRouter, NVIDIA, Cloudflare, Groq). An answer with nothing clean passes the bot to the next AI.
        mine = lambda: sorted(chain, key=lambda s: s not in used_by)
        for spec in _with_own(path, who, mine()):
            if all(t["key"] in best["tests"] and t["key"] in best["long"] for t in tests) or (_out_of_time() and not spec.startswith("own:")):
                break
            prov, model = spec.split(":", 1)
            clean_before = sum(t["key"] in best["tests"] for t in tests) + sum(t["key"] in best["long"] for t in tests)
            try:
                time.sleep(float(os.environ.get("TRI_PAUSE", "4")))
                left = [t["key"] for t in tests if t["key"] not in best["tests"] or t["key"] not in best["long"]]
                out = for_readers(_ask(prov, model, bot_request(path, who, name, left)), maps)
            except Exception as e:
                print(f"  {BOT_NAMES[who]} all headings {spec}: {e}", flush=True); continue
            for t in tests:
                k = t["key"]
                if k not in best["tests"]:
                    txt = str(_part(out, "tests", k, len(tests)) or "").strip()
                    e = problems(txt, t["result"], t["reasoning"], max_words=90, sentences=(2, 5), max_numbers=4)
                    if not e:
                        best["tests"][k] = txt; used_by.add(spec)
                    elif txt:
                        _own_note(spec, who, k, e)
                if k not in best["long"]:
                    lv = _part(out, "long", k, len(tests))
                    e = long_problems(lv, t["reasoning"], lo=6, hi=14, dmax=40)
                    if not e:
                        best["long"][k] = [{"point": str(x["point"]).strip(), "detail": str(x["detail"]).strip()} for x in lv]; used_by.add(spec)
                    else:
                        if near_miss(lv, e):
                            near[k] = (len(e), [{"point": str(x["point"]).strip(), "detail": str(x["detail"]).strip()} for x in lv], spec)
                        if lv:
                            _own_note(spec, who, k + " long", e)
                if t.get("missing") and k not in best["gaps"]:
                    gv = _part(out, "gaps", k, len(tests))
                    if not gap_problems(gv, len(t["missing"])):
                        best["gaps"][k] = [str(g).strip() for g in gv]
            print(f"  {BOT_NAMES[who]} all headings {spec}: {sum(t['key'] in best['long'] for t in tests)} of {len(tests)} long versions clean", flush=True)
            if prov == "own":
                continue                             # the free models still write what it left out
            if sum(t["key"] in best["tests"] for t in tests) + sum(t["key"] in best["long"] for t in tests) == clean_before:
                continue                             # nothing usable from this AI: the next one is asked for the whole bot
            break                                    # one answer is enough here; the rest is fixed heading by heading
        for t in tests:
            k = t["key"]
            if k in best["tests"] and k in best["long"]:
                continue
            prompt = bot_request(path, who, name, [k])
            have = lambda: k in best["tests"] and k in best["long"]
            for rnd in range(rounds):
                for spec in mine():                  # the bot's own AI first, so one AI keeps the whole bot where it can
                    if have() or _out_of_time():
                        break
                    prov, model = spec.split(":", 1)
                    ask_text = prompt
                    for attempt in (1, 2, 3):
                        try:
                            time.sleep(float(os.environ.get("TRI_PAUSE", "4")))
                            out = for_readers(_ask(prov, model, ask_text), maps)
                        except Exception as e:
                            print(f"  {BOT_NAMES[who]} {k} {spec}: {e}", flush=True); break
                        actual = research.LAST_MODEL.pop("openrouter", model) if prov == "openrouter" else model
                        errs = {}
                        if k not in best["tests"]:
                            txt = str(_part(out, "tests", k) or "").strip()
                            e = problems(txt, t["result"], t["reasoning"], max_words=90, sentences=(2, 5), max_numbers=4)
                            if e:
                                errs["short"] = e
                            else:
                                best["tests"][k] = txt; used_by.add(f"{prov}:{actual}")
                        if k not in best["long"]:
                            lv = _part(out, "long", k)
                            e = long_problems(lv, t["reasoning"], lo=6, hi=14, dmax=40)
                            if e:
                                errs["long"] = e
                                if near_miss(lv, e) and len(e) < near.get(k, (99,))[0]:
                                    near[k] = (len(e), [{"point": str(x["point"]).strip(), "detail": str(x["detail"]).strip()} for x in lv], f"{prov}:{actual}")
                            else:
                                best["long"][k] = [{"point": str(x["point"]).strip(), "detail": str(x["detail"]).strip()} for x in lv]
                                used_by.add(f"{prov}:{actual}")
                        if t.get("missing") and k not in best["gaps"]:
                            gv = _part(out, "gaps", k)
                            if not gap_problems(gv, len(t["missing"])):
                                best["gaps"][k] = [str(g).strip() for g in gv]
                        print(f"  {BOT_NAMES[who]} {k} {prov}:{actual} round {rnd + 1} try {attempt}: short {'ok' if k in best['tests'] else 'no'}, "
                              f"long {'ok' if k in best['long'] else 'no'}", flush=True)
                        for part, e in errs.items():
                            print(f"    {part}: {'; '.join(e)[:400]}", flush=True)
                        if have():
                            break
                        ask_text = prompt + retry_text(f"{part}: {'; '.join(e)}" for part, e in errs.items())
                if have():
                    break
            if k not in best["long"] and k in near:
                best["long"][k] = near[k][1]; used_by.add(near[k][2])
                print(f"  {BOT_NAMES[who]} {k}: kept the closest long version (only length or rhythm off)", flush=True)
        for t in tests:
            if t.get("missing") and t["key"] not in best["gaps"]:
                best["gaps"][t["key"]] = [plain_gap(m) for m in t["missing"]][:5]
        best = for_readers(best, maps)
        try:
            best["sources"] = sources(path, tests=[dict(id=t["id"], evidence=t["evidence"]) for t in tests])
        except Exception as e:
            print(f"  {BOT_NAMES[who]} sources: {e}"); best["sources"] = {}
        _dump(dict(source=os.path.relpath(path, ROOT), bot=BOT_NAMES[who], role=who, model=", ".join(sorted(used_by)),
                   written=time.strftime("%Y-%m-%dT%H:%MZ", time.gmtime()),
                   note=f"Plain-words retelling of {BOT_NAMES[who]}'s own working (house style). The calls are the research file's.", needs_check=True, **best, **_edits()),
              out_path)
        print(f"wrote {os.path.relpath(out_path, ROOT)} ({len(best['tests'])} short, {len(best['long'])} long of {len(tests)})", flush=True)
        save_progress(f"{BOT_NAMES[who]}, {os.path.basename(os.path.dirname(path))}")


# ---- The format pass: every output is for a lay reader, so each one gets a separate AI format pass before it is posted, and
# keeps its bot's own style of thinking and writing. ------------------------------------------------------------------------
# Every text the page would otherwise show as written (the Review Bot's own review, each question it asked and the answer it
# got, a bot's working while its long version is missing) gets a second AI pass that turns it into a short lead line and
# bullet points for a lay reader, in that bot's own voice. It never changes a call or adds a fact or a number. If no model
# writes a clean one, lay_format() does a plainer job by rule, so a raw block never reaches the page.
ITEM_WORDS = {"1a": "the risk section of the annual report", "1": "the business section of the annual report",
              "7": "management's discussion in the annual report", "8": "the financial statements", "9a": "the controls section of the annual report",
              "3": "the legal section of the annual report", "5": "the shareholder section of the annual report"}


def fmt_key(text):
    import hashlib
    return hashlib.sha256(str(text or "").strip().encode("utf-8")).hexdigest()[:16]


def lay_format(text):
    """The rule-based fallback: the machinery words out, decimals as percentages, a lead sentence and one bullet per sentence."""
    t = lay_words(text)
    if not t:
        return dict(lead="", points=[])
    parts = [x.strip() for x in re.split(r"(?<=[.?!])\s+(?=[A-Z0-9\"“($])", t) if x.strip()]
    return _lay_points(parts)


# Ratios that are multiples, not shares of a whole: 0.875 debt to equity is 0.875, never "87.5%".
RATIO_NAMES = (r"\b(?:debt[- ]to[- ]equity|debt[- ]to[- ](?:capital|assets|EBITDA|earnings)|debt/equity|D/E|leverage|gearing|"
               r"current ratio|quick ratio|acid[- ]test|beta|turnover|price[- ]to[- ]\w+|P/E|P/B|EV/\w+|interest cover(?:age)?|times)\b")


def share_pct(x):
    """A share written as a decimal (0.049) as a percentage figure: one decimal, or two significant figures when it is
    under 0.1%, so a tiny share never shows as 0% (0.0004 -> 0.04)."""
    v = float(x) * 100
    if v and abs(v) < 0.1:
        out = f"{v:.2g}"
        return out if "e" not in out else f"{v:.6f}".rstrip("0")
    return f"{v:.1f}".replace(".0", "") if f"{v:.1f}".endswith(".0") else f"{v:.1f}"


RATING_NEAR = r"\b(rat(e|es|ed|ing|ings)|moody'?s|fitch|s&p|standard (&|and) poor'?s|credit|grade|upgrad\w*|downgrad\w*|outlook|notes|bonds?|debt|investment[- ]grade)\b"


def _is_rating(t, m):
    """A1 to C9 near a word about credit is a credit rating ("Moody's rates the debt A2", "A3 rated", "upgraded to A2"),
    kept as written (critic 144); elsewhere it is one of the method's questions."""
    return bool(re.search(RATING_NEAR, t[max(0, m.start() - 45):m.start()], re.I) or re.match(r"\s*(\(|rated|rating|/|,\s*(stable|negative|positive))", t[m.end():], re.I))


def lay_words(text):
    """The machinery words of a text swapped for plain ones (see lay_format); used for short lines too, such as the gaps."""
    t = re.sub(r"[\s\u00a0\u202f\u2009\u2007]+", " ", str(text or "")).strip()   # a narrow space hid "Test 5" from the clean-up
    if not t:
        return t
    t = t.replace("**", "").replace("__", "").replace("`", "")
    t = re.sub(r"\brestated (?:its accounts )?(?:under|in|per|via|through|with) (?:an? |its )?(?:8-K )?Item 4\.02(?: (?:notice|filing|report|disclosure))?",
               "restated its accounts", t)
    t = re.sub(r"\b(?:8-K )?Item 4\.02(?: (?:restatement|non-reliance))?(?: (?:notice|filing|report|disclosure)s?)?\b", "restatement notice", t)
    t = re.sub(r"\bstep-\d+ ", "", t)
    t = re.sub(r"\bItem (\d+[A-Ca-c]?)(?:\.\d+)?\b(?: \(?(?:risk factors|MD&A|management's discussion(?: and analysis)?|financial statements|"
               r"controls(?: and procedures)?|legal proceedings|business)\)?)?", lambda m: ITEM_WORDS.get(m.group(1).lower(), "the annual report"), t)
    # A1 to C5 are the method's questions; a credit rating ("rated A2", "an A2 rating", Moody's A2) is left as written (critic 144)
    t = re.sub(r"\b([A-C])([1-9])\b", lambda m: m.group(0) if _is_rating(t, m) else
               "the " + ["first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth"][int(m.group(2)) - 1] + " answer", t)
    t = re.sub(r"\bTest (\d)\b", lambda m: f"the {NAMES[int(m.group(1)) - 1].lower()} heading" if 1 <= int(m.group(1)) <= 7 else "this heading", t)
    t = re.sub(r"\b[Ss]tep \d+'s\b", "The", t)
    t = re.sub(r"\s*\b(?:for|in|at|under) steps? \d+(?:\s*(?:and|to|-|,)\s*\d+)*", "", t)
    t = re.sub(r"\b[Ss]teps? \d+(?:\s*(?:and|to|-|,)\s*\d+)*\s*:\s*", "", t)
    t = re.sub(r"\b[Ss]teps \d+(?:\s*(?:and|to|-|,)\s*\d+)*\b", "these checks", t)
    t = re.sub(r"\b[Ss]tep \d+\b", "this check", t)
    t = re.sub(r"\bthe steps\b", "the checks", t)
    t = re.sub(r"\bthe step\b", "the check", t)
    t = re.sub(r"\b[Mm]ethod [ABC]\b", "the extra cross-check", t)
    t = re.sub(r"\b(?:Form )?10-K\b", "annual report", t)
    t = re.sub(r"\b(?:Form )?10-Q\b", "quarterly report", t)
    t = re.sub(r"\bDEF 14A\b", "proxy statement", t)
    t = re.sub(r"\b[Ss]cript rows?\b", "the worked-out figure", t)
    t = re.sub(r"\b[Tt]he script's\b", "the worked-out", t)
    t = re.sub(r"\b[Tt]he script\b", "the calculation", t)
    t = re.sub(r"\bscript result\b", "worked-out result", t)
    t = re.sub(r"\b[Aa] researcher\b", "a research bot", t)
    t = re.sub(r"\b[Tt]he reviewer\b", "the Review Bot", t)
    t = re.sub(r"\b(?:the )?market-share block\b", "the market-share figures", t)
    t = re.sub(r"\bthe block's\b", "their", t)
    t = re.sub(r"\bfall row\b", "change in margin", t)
    t = re.sub(r"\bthe combined text\b", "the combined write-up", t)
    t = re.sub(r"\b(?:the )?(?:evidence|research|data) pack\b|\bthe pack\b(?! of)", "the figures", t)   # never a battery pack (critic 144)
    t = re.sub(r"\brubric's\b", "rules'", t)
    t = re.sub(r"\brubric\b", "rules", t)
    t = re.sub(r"\b(all three|the three|three|the) runs\b", lambda m: m.group(1) + " bots", t)
    t = re.sub(r"\bresearchers\b", "research bots", t)
    t = re.sub(r"\bthe reviewer\b", "the Review Bot", t)
    t = re.sub(r"\b(?:XBRL|SIC|CIK)\b ?", "", t)
    t = re.sub(r"\b([a-z]+)_([a-z_]+)\b", lambda m: (m.group(1) + " " + m.group(2)).replace("_", " "), t)
    def pct(m):
        return share_pct(m.group(0)) + "%"
    # A bare decimal becomes a percentage only when it is a share of something: never a multiple ("0.423 times"), an amount
    # per share or in money ("a loss of 0.375 per share", "$0.375"), or a rate already written with its own unit.
    t = re.sub(r"(?<![\d.$,])(?<!\$)-?0\.\d{3,}(?![\d%])(?!\s*(?:times|x\b|per\b|a share|an? (?:ADS|unit)|dollars?|cents?|million|billion|years?|months?|days?))",
               lambda m: m.group(0) if re.search(r"\b(?:loss|earnings|profit|income|dividend|EPS|price|paid|cost|value|cover(?:age)?|ratio|multiple)\s+(?:of\s+|was\s+|is\s+)?$",
                                                 t[max(0, m.start() - 30):m.start()], re.I)
               or re.search(RATIO_NAMES + r"[^.;:\d]{0,25}$", t[max(0, m.start() - 50):m.start()], re.I)
               or re.match(r"\s*" + RATIO_NAMES, t[m.end():m.end() + 40], re.I) else pct(m), t)
    t = re.sub(r"(?<![\d.])(\d+\.\d{2,})(?=\s?%)", lambda m: round_pct(m.group(1), t, m.start()), t)
    t = re.sub(r"(?<![\d.$,])(\d+\.\d{3,})(?![\d%])(?!\s*(?:per\b|a share|an? ADS))", lambda m: f"{float(m.group(1)):.2f}", t)
    t = re.sub(r"\b[Tt]he (?:visible |provided |full )?(the (?:risk|business|legal|controls|shareholder) section|the financial statements|management's discussion|the figures|the annual report)",
               lambda m: m.group(1) if m.group(0)[0] == "t" else m.group(1)[0].upper() + m.group(1)[1:], t)
    t = re.sub(r"\b(the|The) the\b", r"\1", t)
    t = re.sub(r"\bfigures's\b", "figures'", t)
    t = re.sub(r"\b(Every|every) the\b", r"\1", t)
    t = re.sub(r"\s+([,.;:])(?=\s|$)", r"\1", t)
    t = re.sub(r"([.;:])\s*,", r"\1", t)
    t = re.sub(r"\s{2,}", " ", t).strip()
    t = re.sub(r"(^|[.?!]\s+)([a-z])", lambda m: m.group(1) + m.group(2).upper(), t)
    t = re.sub(r"\bthe Pass\b", "the pass", t)
    t = re.sub(r"\bthe Fail\b", "the fail", t)
    return no_repeats(t)


# Plain words for the few terms of art a write-up may still carry: said in full, the way a reader would say it.
PLAIN_TERMS = [(r"\ban (?=ROE|ROIC|ROA|RSU|MD&A|EBITDA|EPS)", "a "),
               (r"\bMD&A\b", "management's discussion in the annual report"), (r"\bROE\b", "return on equity"),
               (r"\bROTE\b", "return on tangible equity"), (r"\bROIC\b", "return on invested capital"), (r"\bROA\b", "return on assets"),
               (r"\bRSUs\b", "share awards"), (r"\bRSU\b", "share award"), (r"\bPSUs\b", "performance share awards"),
               (r"\bEBITDA\b", "profit before interest, tax and write-offs"), (r"\bEPS\b", "earnings per share"), (r"\bFCF\b", "free cash flow"),
               (r"\bSG&A\b", "overhead costs"), (r"\bCAGR\b", "yearly growth rate"), (r"\bTLDs?\b", "web address endings"),
               (r"\bCIK\b", "SEC company number"), (r"\bGIPS\b", "the investment-industry reporting standard"),
               (r"\bdrand\b", "the public random-number service"), (r"\bRW[1-4]\b", "the rule"), (r"\bbps\b", "hundredths of a percentage point"),
               (r"\bYoY\b", "from a year earlier"), (r"\bQoQ\b", "from the quarter before"), (r"\bD&A\b", "depreciation"),
               (r"\bcapex\b", "capital spending"), (r"\bcomps\b", "comparable companies"),
               (r"\bPSU\b", "performance share award"), (r"\b(?:inline )?XBRL(?:[- ]tagged)?\b", "SEC-tagged"),
               (r"\brestated (?:its accounts )?(?:under|in|per|via|through|with) (?:an? |its )?(?:8-K )?Item 4\.02(?: (?:notice|filing|report|disclosure))?", "restated its accounts"),
               (r"\b(?:8-K )?Item 4\.02(?: (?:restatement|non-reliance))?(?: (?:notice|filing|report|disclosure)s?)?\b", "restatement notice"), (r"\bItem 1A\b(?: \(?(?:risk factors|risk section)\)?)?", "the risk section"), (r"\bItem 7A?\b(?: \(?(?:MD&A|management's discussion(?: and analysis)?)\)?)?", "management's discussion"),
               (r"\bItem 9A\b(?: \(?controls(?: and procedures)?(?: section)?\)?)?", "the controls section"), (r"\bItem 8\b(?: \(?financial statements\)?)?", "the financial statements"), (r"\bItem 1\b(?!\.\d)(?: \(?business(?: section)?\)?)?", "the business section"),
               (r"\bItem 3\b(?: \(?legal proceedings\)?)?", "the legal section"), (r"\bForm 4s? (trades|transactions|sales|purchases|buys)\b", r"insider \1"), (r"\bDSUs\b", "deferred share awards"),
               (r"\bDSU\b", "deferred share award"),
               (r"\bForm 4s? (?:reports?|shows?|lists?|records?) insider (trading|sales|buying|purchases)\b", r"insider trading reports show \1"),
               (r"\bForm 4s?\b(?: insider(?: trading| sales| buying)?)?(?: (?:filings?|reports?|forms?)\b(?! insider))?", "insider trading reports"), (r"\bDEF 14A\b(?: \(?proxy(?: statement)?\)?)?", "the proxy statement"),
               (r"\b10b5-1\b", "pre-set trading"), (r"\bGAAP\b", "standard accounting"), (r"\bIFRS\b", "international accounting standards")]


RATE_WORDS = re.compile(r"\s?%\s*(?:senior |convertible |subordinated |unsecured |secured |fixed[- ]rate |coupon |interest |annual )*"
                        r"(?:notes?|bonds?|debentures?|coupon|interest|rate|yield|loan|term loan|credit|preferred|dividend rate)\b", re.I)


def round_pct(num, text, pos):
    """A percentage with two or more decimals, rounded to one the usual way (85.54% -> 85.5%), except where the decimals
    are the figure itself: an interest or coupon rate ("4.25% notes" stays), or a small share under 10% ("0.04% of sales",
    "2.61%"), which one decimal would distort. Rounds half up, never to even."""
    from decimal import Decimal, ROUND_HALF_UP
    after = text[pos + len(num):pos + len(num) + 60]
    if RATE_WORDS.match(after):
        return num
    if 0 < abs(float(num)) < 0.01:
        return num   # a tiny share (0.004%) keeps its digits: two decimals would make it 0.00%
    if abs(float(num)) < 10:
        return num if len(num.split(".")[1]) <= 2 else str(Decimal(num).quantize(Decimal("0.01"), ROUND_HALF_UP))
    return str(Decimal(num).quantize(Decimal("0.1"), ROUND_HALF_UP))


def _money(x, unit="$"):
    for v, w in ((1e12, "trillion"), (1e9, "billion"), (1e6, "million")):
        if abs(x) >= v:
            r = f"{x / v:.1f}".rstrip("0").rstrip(".")
            return f"{unit}{r} {w}"
    return f"{unit}{x:,.0f}"


def reader_tidy(text):
    """A write-up's figures the way people say them, and its terms of art in plain words, done by rule just before the page
    shows it (and checked for at write time, see figure_problems): $2,107,200,000 -> $2.1 billion; 4,300,000 shares -> 4.3 million
    shares; 85.54% -> 85.5%; 0.049 of diluted shares -> 4.9% of diluted shares; down -13.2% -> down 13.2%; MD&A -> management's
    discussion in the annual report. Never a new figure: only the same one, rounded."""
    t = str(text or "")
    if not t or re.match(r"https?://", t):
        return t
    t = re.sub(r"\$\s?(\d{1,3}(?:,\d{3}){2,})(?:\.\d+)?(?:\s+(?:dollars|USD))?(?![\d,]*\s*(?:million|billion|trillion))",
               lambda m: _money(float(m.group(1).replace(",", ""))), t)
    t = re.sub(r"(?<![\d.$,])(\d{1,3}(?:,\d{3}){2,})(?![\d,]*\s*(?:million|billion|trillion))(?!,\d)",
               lambda m: _money(float(m.group(1).replace(",", "")), unit=""), t)
    t = re.sub(r"(?<![\d.])0\.(\d{2,4}) of (?=(?:the |its |all )?(?:diluted |outstanding |total )?(?:shares|stock|sales|revenue|assets|profit|earnings))",
               lambda m: share_pct("0." + m.group(1)) + "% of ", t)
    t = re.sub(r"(?<![\d.])(\d+\.\d{2,})(?=\s?%)", lambda m: round_pct(m.group(1), t, m.start()), t)
    t = re.sub(r"\b(down|fell|falls|fall|fallen|dropped|drops|declined|declines|decreased|lower|shrank|slipped)( by)? [\u2212\u2013-]\s?(?=\$?\d)", r"\1\2 ", t)
    t = re.sub(r"\b(up|rose|rises|grew|grows|increased|higher|gained)( by)? \+\s?(?=\$?\d)", r"\1\2 ", t)
    for pat, w in PLAIN_TERMS:
        t = re.sub(pat, w, t)
    # Names of the comparison table's rows are machinery (critic 146): "the returns-above-peers row is a data gap"
    t = re.sub(r"\b(?:a |the )?(?:labelled |labeled )?data gaps?\b", "a gap in the figures", t)
    t = re.sub(r"\b[Tt]he ([a-z]+(?:-[a-z]+){1,4}) row\b", lambda m: "The comparison of " + m.group(1).replace("-", " ").replace("peers", "competitors'")
               if m.group(0)[0] == "T" else "the comparison of " + m.group(1).replace("-", " ").replace("peers", "competitors'"), t)
    t = re.sub(r"\bis a gap in the figures\b", "has a gap in the figures", t)
    t = re.sub(r"\b([Tt]he) the\b", r"\1", t)
    t = no_repeats(t)
    t = re.sub(r"((?:^|(?<!e\.g)(?<!i\.e)[.?!]\s+))(performance share|share award|return on|management's|restatement|the risk|the business|the legal|the controls|the financial|insider trading|pre-set)",
               lambda m: m.group(1) + m.group(2)[0].upper() + m.group(2)[1:], t)
    return t


def no_repeats(t):
    """The words a swap of jargon can leave twice taken out ("restatement notice notice", "reports reports"), and a or an
    put right before the plain words ("an restatement" -> "a restatement", "a SEC-tagged" -> "an SEC-tagged")."""
    for n in (4, 3, 2):
        t = re.sub(rf"\b((?:[A-Za-z][\w'&-]*\s+){{{n - 1}}}[A-Za-z][\w'&-]*)(\s+\1\b)+", r"\1", t, flags=re.I)
    t = re.sub(r"(?i)\b(insider trading reports?) (?:show |list |record )?insider trading\b", r"\1", t)
    t = re.sub(r"\b([Ii])nsider trading reports? (trades|transactions|sales|purchases|buys)\b", r"\1nsider \2", t)
    # one word twice: only longer words, so "had had" and "that that" stay as written
    t = re.sub(r"\b(?!(?:that|had)\b)([A-Za-z][\w'&-]{3,})(\s+\1\b)+", r"\1", t, flags=re.I)
    t = re.sub(r"\b([Aa])n (?=(?:restatement|risk|standard|share|performance|pre-set|profit|yearly|web|comparable|depreciation|"
               r"capital|free|overhead|management|the|legal|controls|business|proxy)\b)", r"\1 ", t)
    t = re.sub(r"\b([Aa]) (?=(?:SEC|insider|international|earnings|annual|overhead|item)\b)", r"\1n ", t)
    return t


READER_SKIP = {"quote", "url", "href", "doc", "file", "id", "date", "model", "by", "label", "location", "pack_file", "at", "key"}


def reader_tidy_all(o, key=None):
    """reader_tidy on every visitor-facing string of a write-up (quotes from the filings, links and ids stay word for word)."""
    if isinstance(o, str):
        return o if key in READER_SKIP else reader_tidy(o)
    if isinstance(o, dict):
        return {k: reader_tidy_all(v, k) for k, v in o.items()}
    if isinstance(o, list):
        return [reader_tidy_all(v, key) for v in o]
    return o


def figure_problems(text):
    """At write time: the figure styles reader_tidy would have to fix, so a model is asked to write them the plain way itself."""
    t, errs = str(text or ""), []
    m = re.search(r"\$?\d{1,3}(?:,\d{3}){2,}", t)
    if m:
        errs.append(f"figure written out in full: {m.group(0)} (round it, e.g. $2.1 billion, 4.3 million shares)")
    m = next((x for x in re.finditer(r"(\d+\.\d{2,})\s?%", t) if round_pct(x.group(1), t, x.start(1)) != x.group(1)), None)
    if m:
        errs.append(f"percentage with two decimals: {m.group(0)} (one decimal at most)")
    m = re.search(r"(?<![\d.])0\.\d{2,4} of ", t)
    if m:
        errs.append(f"a share written as a decimal: {m.group(0).strip()} (write it as a percentage)")
    m = re.search(r"\b(down|fell|dropped|declined|lower)( by)? [\u2212\u2013-]\d", t, re.I)
    if m:
        errs.append(f"a fall with a minus sign: {m.group(0)} (the word already says it fell)")
    for pat, w in PLAIN_TERMS[1:]:
        m = re.search(pat, t)
        if m:
            errs.append(f"jargon: {m.group(0)} (say '{w}')"); break
    return errs


# ---- The fact check: no statement that contradicts the figures, the company's own account of itself or another bot is
# published. Two layers: claim_problems() catches the kinds a rule can settle (a count of years the figures don't have,
# "infinite" cover the figures give a number for) at write time, so the model rewrites them at once; fact_check() then
# asks one AI to read every statement of all four bots and the overall write-up together against the figures and the
# business description, and each heading it flags is written again with the reason. Whatever is still flagged after
# that is held back by the page (tools/tri.py), never shown. ----------------------------------------------------------
NUM_WORDS = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11,
             "twelve": 12, "fifteen": 15, "twenty": 20}
_N = r"(\d{1,2}|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty)"
_FACTS_NOW = {}


def _n(w):
    w = w.lower()
    return int(w) if w.isdigit() else NUM_WORDS[w]


def facts_for(path):
    """What the figures settle, for the checks: years of figures (all, and sales), interest cover, the business description."""
    try:
        r = json.load(open(path))
        pack = json.load(open(os.path.join(os.path.dirname(path), r.get("pack_file") or "")))
    except (OSError, ValueError, TypeError):
        return {}
    h = pack.get("history") or {}
    yrs = lambda k: sorted((h.get(k) or {}).keys())
    longest = max(("revenue", "net_income", "operating_income", "op_cash", "assets"), key=lambda k: len(yrs(k)))
    span = len(yrs(longest))
    m = pack.get("metrics") or {}
    ic = m.get("interest_cover")
    secs = ((pack.get("documents") or {}).get("annual_report") or {}).get("sections") or {}
    desc = str(secs.get("item_1") or next((v for v in secs.values() if v), "") or "")
    return dict(span=span, sales_years=len(yrs("revenue")), first=(yrs(longest) or [None])[0], last=(yrs(longest) or [None])[-1],
                interest_cover=ic if isinstance(ic, (int, float)) else None, history=h, metrics=m, description=desc,
                name=(pack.get("company") or {}).get("name"), notes=pack.get("history_notes") or {}, test7=pack.get("test7") or {}, kind=r.get("kind"),
                figures=[x for x in pack.get("figures") or [] if isinstance(x, dict)],
                cut=sorted(k for k, v in secs.items() if "[…cut at" in str(v or "")),
                market_share=pack.get("market_share") if isinstance(pack.get("market_share"), dict) else {},
                # the business's own volume measure fell in some year the discussion covers ("a period of decline during 2024")
                volume_fell=bool(re.search(_VOLUME + r"[^.]{0,200}\b(?:declin|decreas|fell|drop)|\b(?:declin|decreas|fell|drop)\w*[^.]{0,200}" + _VOLUME,
                                           str(secs.get("item_7") or ""), re.I)))


def _ratio_by_year(h, top, bottom):
    """A yearly ratio from two yearly figures, {year: share}, only where both are there and the bottom isn't zero."""
    a, b = h.get(top) or {}, h.get(bottom) or {}
    return {y: a[y] / b[y] for y in sorted(set(a) & set(b)) if isinstance(a[y], (int, float)) and isinstance(b[y], (int, float)) and b[y]}


def _margins(f):
    """Each margin the figures give: name -> (by year, average in the pack or None)."""
    h, m = f.get("history") or {}, f.get("metrics") or {}
    gp = "gross_profit" if h.get("gross_profit") else "gross_profit_calc"
    return {"gross": (_ratio_by_year(h, gp, "revenue"), m.get("gross_margin_10y_avg")),
            "operating": (_ratio_by_year(h, "operating_income", "revenue"), m.get("operating_margin_10y_avg"))}


def _share_changes(f):
    """The share count's change in each year against the year before, {year: share}."""
    sh = {y: v for y, v in sorted(((f.get("history") or {}).get("diluted_shares") or {}).items()) if isinstance(v, (int, float)) and v}
    ys = list(sh)
    return {ys[i]: sh[ys[i]] / sh[ys[i - 1]] - 1 for i in range(1, len(ys))}


def _cash_owner_earnings(f):
    note = (f.get("notes") or {}).get("owner_earnings") or ""
    return bool(re.match(r"\s*operating cash flow", str(note), re.I))


AVERAGE_WORDS = r"\b(?:average|averag|avg|mean|median|typical|typically|over (?:the )?(?:last|past|\w+) |across|\d+-year|\w+-year|years? of)"


def claim_problems(text, facts=None):
    """Statements a rule can prove wrong against the figures. [] when there is nothing to check against."""
    f = _FACTS_NOW if facts is None else facts
    t = str(text or "")
    if not f or not t:
        return []
    errs, span = [], f.get("span") or 0
    future = r"(next|coming|following|another|over the next|in|within|for the next|ahead)\s+$"
    if span:
        for m in re.finditer(rf"\b{_N}[- ]year (average|median|mean|record|track record|history|trend|span|run|stretch|window|growth rate)\b"
                             rf"|\b(?:last|past|previous|prior|latest) {_N} (?:fiscal |financial |full )?years\b"
                             rf"|\b{_N} (?:straight |consecutive |full |reported )?years (?:of|with) (?:losses|loss|profits?|history|data|figures|"
                             rf"results|records|filings|sales|revenue|growth|operating (?:losses|profits?))\b"
                             rf"|\bevery year for (?:the )?(?:past |last )?{_N} years\b|\bdecade of (?:losses|profits?|results|history|figures|data)\b",
                             t, re.I):
            if re.search(future, t[:m.start()], re.I):
                continue
            w = next((g for g in m.groups() if g and g.lower() in NUM_WORDS or (g or "").isdigit()), None)
            n = 10 if w is None else _n(w)
            if n > span:
                errs.append(f"says '{m.group(0)}' but the company's figures cover only {span} year{'s' if span != 1 else ''}"
                            f"{' (' + str(f['first']) + ' to ' + str(f['last']) + ')' if f.get('first') else ''}")
        for m in re.finditer(rf"\b(?:under|less than|fewer than|only|just|barely) {_N} years? of (?:\w+ )?(?:history|data|figures|results|records|filings|track record)\b", t, re.I):
            n = _n(m.group(1))
            if span >= n:
                errs.append(f"says '{m.group(0)}' but the company's figures cover {span} years ({f.get('first')} to {f.get('last')})"
                            + (f", with sales figures in {f.get('sales_years')} of them" if f.get("sales_years", span) < span else ""))
    if f.get("interest_cover") is not None and re.search(r"(?<!not )\b(?:infinite|unlimited|endless)\b[^.;]{0,40}\b(?:interest|cover)|\b(?:interest|cover)[^.;]{0,40}(?<!not )\b(?:infinite|unlimited|endless)\b"
                                                       r"|\bno interest (?:cost|expense|bill|payments?)\b|\bpays no interest\b|\bzero interest\b", t, re.I):
        errs.append(f"calls interest cover infinite or says there is no interest cost, but the figures give interest cover of "
                    f"{f['interest_cover']:.1f} times")
    errs += _average_as_latest(t, f) + _share_year_cause(t, f) + _owner_earnings_writedown(t, f) + _unequal_windows(t) + _multiple_median(t, f) + _margin_direction(t, f) + _peer_figure(t, f) + _steady_growth(t, f) + _against_quartile(t) \
        + _cut_absence(t, f) + _machinery(t) + _top_percentile(t, f) + _no_volume_loss(t, f) + _industry_share(t, f)
    return errs


_FELL = r"(?:fell|fallen|falling|dropped|declined|decreased|shrank|slipped|eroded|contracted|lower)"
_ROSE = r"(?:rose|risen|rising|grew|grown|increased|expanded|widened|improved|climbed|higher|gained)"


def _margin_direction(t, f):
    """A margin's change from its 10-year average told the wrong way round (critic 138: "the margin fell 2.6%" where the
    latest margin was 2.6 points ABOVE its average). The figure rows say which way it moved, for the company and its
    competitors' median."""
    errs = []
    for row in f.get("figures") or []:
        mt = str(row.get("metric", ""))
        mm = re.match(r"(gross|operating)_margin_fall_from_10y_avg", mt)
        if not mm or not isinstance(row.get("value"), (int, float)):
            continue
        name = mm.group(1)
        for who, v in (("company", row["value"]), ("competitors' median", row.get("peer_median"))):
            if not isinstance(v, (int, float)) or abs(v) < 0.002:
                continue
            pts = f"{abs(v) * 100:.1f}"
            for sent in re.split(r"(?<=[.;])\s+", t):
                if not re.search(rf"\bmargins?\b", sent, re.I) or not re.search(rf"(?<![\d.]){re.escape(pts)}\s*(%|percentage points?|points?)", sent):
                    continue
                if who == "company" and name not in sent.lower() and "margin" not in sent.lower():
                    continue
                near = re.search(rf"({_FELL}|{_ROSE})[^.;]{{0,40}}?(?<![\d.]){re.escape(pts)}\s*(%|percentage points?|points?)"
                                 rf"|(?<![\d.]){re.escape(pts)}\s*(%|percentage points?|points?)[^.;]{{0,15}}?({_FELL}|{_ROSE})", sent, re.I)
                if not near:
                    continue
                word = next(g for g in near.groups() if g and re.fullmatch(rf"{_FELL}|{_ROSE}", g, re.I))
                said_fell = re.fullmatch(_FELL, word, re.I) is not None
                if said_fell != (v > 0):
                    errs.append(f"says the {'competitors' + chr(39) + ' median ' if who != 'company' else ''}{name} margin {word} {pts}, "
                                f"but it {'fell' if v > 0 else 'rose'} {pts} points against its 10-year average")
    return list(dict.fromkeys(errs))


def _peer_figure(t, f):
    """A figure called the competitors' that no competitor figure matches (critic 138: "75.4% against 72.2% for peers", where
    72.2% is the company's own figure of a year earlier). Only for "X% against/versus Y% for peers" forms, and only when Y
    matches none of the competitors' figures (median, quarters) in any row."""
    pool = set()
    for row in f.get("figures") or []:
        for k in ("peer_median", "peer_p25", "peer_p75"):
            v = row.get(k)
            if isinstance(v, (int, float)):
                pool |= {abs(round(v * 100, 1)), abs(round(v, 1)), abs(round(v * 100)), abs(round(v))}   # a fall is said as a positive number
    if not pool:
        return []
    errs = []
    for m in re.finditer(r"(?:against|versus|vs\.?|compared with|than)\s+(?:an?\s+|the\s+)?(-?\d+(?:\.\d+)?)\s*%\s+(?:for|among|at|across)\s+(?:its\s+|the\s+)?"
                         r"(?:peers|competitors|rivals|comparable companies)\b"
                         r"|\b(?:peer|competitor|rival)s?'?\s+(?:figure|rate|level|number|share|margin|median|average)\s+(?:of|at|was|is|stood at)\s+(-?\d+(?:\.\d+)?)\s*%", t, re.I):
        y = abs(float(m.group(1) or m.group(2)))
        if not any(abs(y - q) < 0.06 for q in pool):
            errs.append(f"gives {y:g}% as the competitors' figure, but no competitor figure in the comparisons is {y:g}%")
    return errs


def _steady_growth(t, f):
    """Owner earnings called steady or consistent in their growth when they fell in some years (critic 138)."""
    oe = (f.get("history") or {}).get("owner_earnings") or {}
    ys = sorted(oe)
    down = [b for a, b in zip(ys, ys[1:]) if isinstance(oe[a], (int, float)) and isinstance(oe[b], (int, float)) and oe[b] < oe[a]]
    if not down:
        return []
    for m in re.finditer(r"\b(consistent|steady|steadily|unbroken|uninterrupted|every year|each year|year after year|without a break)\b[^.;]{0,40}\bowner earnings\b[^.;]{0,25}\b(growth|grew|rose|rising|increas\w*)"
                         r"|\bowner earnings\b[^.;]{0,25}\b(grew|rose|increased|climbed|rising|growing)\b[^.;]{0,15}\b((every|each) year|steadily|consistently|without a break|year after year)"
                         r"|\bowner earnings\b[^.;]{0,10}\b(steadily|consistently)\s+(grew|rose|increased|climbed)"
                         r"|\b(consistent|steady|unbroken)\s+owner earnings growth", t, re.I):
        if re.search(r"\b(not|no|never|nor|without|lacks?|isn't|wasn't|doesn't|didn't|n't)\b[^.;]{0,25}$", t[:m.start()], re.I):
            continue   # "does not show consistent owner earnings growth" says the true thing
        return [f"says owner earnings grew steadily, but they fell in {', '.join(down)}"]
    return []


def _against_quartile(t):
    """A figure called above (or below) a competitors' mark that the numbers put on the other side (critic 138 recheck:
    "1.0, above the 0.5 floor and the peer 25th percentile of 1.1")."""
    num = r"(-?\d+(?:\.\d+)?)\s*(%|times|x)?"
    mark = r"(?:peer|competitor|rival)s?'?\s+(?:median|average|(?:25th|75th) percentile|top quarter|bottom quarter|lowest quarter|highest quarter)"
    errs = []
    any_ = r"(?:[^.;]|\.(?=\d))"
    for m in re.finditer(rf"(?<![\w.]){num}(?![\d.]*\s*(?:years?|days?|months?)\b)(?:[^.;\d]){{0,40}}?\b(above|below|higher than|lower than|beat\w*|exceed\w*)\b((?:(?!\b(?:above|below|despite|while|but|though|although|its own|first|average|years?)\b){any_}){{0,50}}?)\b{mark}\s*(?:of|at|was|is|stood at|:|,)?\s*(?:about|around|roughly|nearly|only|just)?\s*{num}", t, re.I):
        x, ux, word, y, uy = float(m.group(1)), (m.group(2) or "").lower(), m.group(3).lower(), float(m.group(5)), (m.group(6) or "").lower()
        if ux != uy and ux and uy:
            continue
        up = word in ("above", "higher than") or word.startswith(("beat", "exceed"))
        if (up and x < y) or (not up and x > y):
            errs.append(f"says {x:g} is {word} the competitors' mark of {y:g}, but it is {'below' if up else 'above'} it")
    return errs


def _cut_absence(t, f):
    """A risk section the bots got only part of can't show that something is absent (critic 139); nor is how much of it
    was given a reader's business ("35,000 of 60,707 characters")."""
    errs = []
    if "item_1a" in (f.get("cut") or []) and re.search(
            r"\b(no|none of the|not a single|never)\b[^.;]{0,40}\brisk (factor|section)s?\b[^.;]{0,60}\b(names?|cites?|mentions?|describes?|shows?)"
            r"|\brisk (factor|section)s?\b[^.;]{0,60}\b(names?|cites?|mentions?|describes?|shows?)\s+no\b"
            r"|\bno (rival|replacement|substitute|new) technolog\w*[^.;]{0,30}\b(was |is )?(named|cited|mentioned|described)", t, re.I):
        errs.append("says the risk section names no such threat, but only part of the risk section was read")
    if re.search(r"\b\d[\d,]* of [\d,]+ characters\b", t, re.I):
        errs.append("talks about how many characters of a filing were read, which is not about the company")
    return errs


def _machinery(t):
    """How the figures were made, not the company: a part of the evidence that failed, or a heading by number."""
    if re.search(r"\b(?:market[- ]share )?block (?:errored|failed)\b|\bmarket[- ]share block\b|\berrored\b", t, re.I):
        return ["talks about a part of the evidence that failed to be worked out, which is not about the company"]
    # how much of a filing the bots were given (31 Dec, VeriSign: "not shown in full in the excerpted pack")
    if re.search(r"\bexcerpt(?:ed|s)?\b[^.]{0,60}\bpack\b|\b(?:the|excerpted|evidence) pack\b|\bnot shown in full\b|\b(?:excerpt|pack) limits?\b", t, re.I):
        return ["talks about how much of the filings the AI was given, which is not about the company"]
    return []


_METRIC_WORDS = (("gross_margin_10y_avg", r"gross margin"), ("operating_margin_10y_avg", r"operating margin"),
                 ("roa_10y_avg", r"return on assets"), ("roic_10y_avg", r"return on (?:invested )?capital"))


_VOLUME = r"(?:domain name base|name base|unit (?:volume|sales)|volumes?|registrations|subscribers|customer count|shipments)"


def _no_volume_loss(t, f):
    """"Prices rose without losing volume" when the company's own discussion says the volume fell in that time (31 Dec,
    VeriSign: names fell 2% in 2024, the year both fee rises took effect; the checker sent it back, the rewrite kept it)."""
    if f.get("volume_fell") and re.search(r"\bwithout (?:losing|any loss of|a loss of|a drop in|a fall in) (?:\w+ ){0,2}(?:volume|names|customers|registrations|units|subscribers)\b"
                                          r"|\bno (?:loss|drop|fall|decline) (?:of|in) (?:\w+ ){0,2}(?:volume|names|customers|registrations|units)\b", t, re.I):
        return ["says volume held up, but the company's own discussion reports a period when it fell"]
    return []


def _industry_share(t, f):
    """The market share the figures give is the company's share of the sales of SEC filers under one industry code, not of
    its real market (31 Dec, VeriSign: "4.1% of the domain registry market", though it runs all of .com)."""
    if re.search(r"\bSIC(?: code)?\s*\d{2,4}\b|\bSIC codes?\b", t):
        return ["names the SEC's industry code, which is how the figures were made, not about the company"]
    ms = f.get("market_share") or {}
    sh = ms.get("share")
    if sh and re.search(rf"\b{sh * 100:.1f}\s?%|\b{round(sh * 100)}\s?%", t) and re.search(r"\bmarket\b", t, re.I) \
            and not re.search(r"\b(?:listed|public|SEC)\b[^.]{0,40}\b(?:companies|peers|competitors|filers)\b|\bfilers\b|\b(?:broad|industry) group\b|\bof (?:the )?(?:competitors|peers)'? (?:combined )?(?:sales|revenue)", t, re.I):
        return [f"gives {sh * 100:.1f}% as the company's share of its market, but it is its share of the sales of the listed companies "
                "in its industry group, not of the whole market"]
    return []


def _top_percentile(t, f):
    """"Top percentile" or "100th percentile" said of a figure the evidence ranks lower (31 Dec, VeriSign: gross margin
    "in the top percentile", where it is at the 89th)."""
    if not re.search(r"\btop percentile\b|\b100th percentile\b|\bhighest (?:of|among) (?:all )?(?:its )?(?:peers|competitors)\b", t, re.I):
        return []
    out = []
    for key, words in _METRIC_WORDS:
        row = next((r for r in f.get("figures") or [] if r.get("metric") == key), None)
        pct = (row or {}).get("company_percentile")
        if pct is None or pct >= 99:
            continue
        m = re.search(words, t, re.I)
        if m and re.search(r"\btop percentile\b|\b100th percentile\b|\bhighest\b", t[m.end():m.end() + 80], re.I):
            out.append(f"puts the {words} at the top of the competitors, but the figures rank it at the {pct}th percentile")
    return out


def _multiple_median(t, f):
    """The price test compares the price multiple with the cheapest quarter of comparable companies, never their median
    (30 Dec: "nearly double the peer median" passed the AI check for VeriSign, where 21.2 times is the cheapest quarter)."""
    t7 = f.get("test7") or {}
    pm, p25 = t7.get("price_multiple"), t7.get("peer_multiple_p25")
    if not pm or not p25 or t7.get("peer_multiple_median"):
        return []
    says_multiple = re.search(rf"\b{pm:.1f}\b|\b{round(pm)}\s*(times|x)\b|\bmultiples?\b|times (a year's |annual )?owner earnings", t, re.I)
    if says_multiple and re.search(r"\b(median|middle|typical|average) (peer|competitor|rival|comparable)|\b(peer|competitor|rival|comparable)s?'? (median|average)\b", t, re.I):
        return [f"compares the price multiple ({pm:.1f} times) with the competitors' median, but the price test gives only the "
                f"cheapest quarter of comparable companies ({p25:.1f} times or less), not a median"]
    return []


def _average_as_latest(t, f):
    """A margin given without saying it is an average, when the figure is the average and the latest year differs."""
    errs = []
    for name, (by_year, avg) in _margins(f).items():
        if not by_year or not isinstance(avg, (int, float)):
            continue
        last_y = max(by_year)
        latest, avg_p = by_year[last_y] * 100, avg * 100
        for m in re.finditer(rf"\b{name} margins?\b(?:[^.;%]|\.(?=\d)){{0,60}}?(-?\d+(?:\.\d+)?)\s?%|(-?\d+(?:\.\d+)?)\s?%\s+{name} margins?\b", t, re.I):
            x = float(m.group(1) or m.group(2))
            around = t[max(0, m.start() - 40):m.end() + 15]
            if abs(x - avg_p) <= 0.15 and abs(x - latest) > 1 and not re.search(AVERAGE_WORDS, around, re.I):
                errs.append(f"gives the {name} margin as {x:g}% without saying it is the average of the years of figures; "
                            f"the latest year, {last_y}, was {latest:.1f}%")
    return errs


def _share_year_cause(t, f):
    """A rise in the share count put down to one year, when the figures show most of it came in another."""
    ch = _share_changes(f)
    if len(ch) < 2:
        return []
    three = (f.get("metrics") or {}).get("diluted_share_change_3y")
    errs = []
    for sent in re.split(r"(?<=[.?!])\s+", t):
        pcts = [float(x) for x in re.findall(r"(\d+(?:\.\d+)?)\s?%", sent)]
        about_shares = re.search(r"\b(?:share count|shares? outstanding|number of shares|diluted shares|dilution|new shares|more shares|"
                                 r"shares? (?:rose|grew|increased|went up|jumped))\b", sent, re.I) and not re.search(r"\bshare price\b", sent, re.I)
        matches_three = isinstance(three, (int, float)) and any(abs(x - three * 100) <= 0.15 for x in pcts)
        if not (about_shares or matches_three) or not re.search(r"\b(?:ris(?:e|es|ing)|rose|increase|grew|growth|jump|came from|stems? from|"
                                                                r"due to|because of|caused by|driven by|from an?|after)\b", sent, re.I):
            continue
        yrs = sorted(set(re.findall(r"\b(20\d\d|19\d\d)\b", sent)))
        if len(yrs) != 1 or re.search(r"\b(?:since|between|from \d{4}|to \d{4}|through|until|by \d{4})\b", sent, re.I):
            continue
        y = yrs[0]
        ups = {k: v for k, v in ch.items() if v > 0}
        if not ups or y not in ch:
            continue
        top = max(ups, key=ups.get)
        if top != y and ch[y] < ups[top] / 3:
            errs.append(f"puts the rise in the share count down to {y}, but the figures show the share count changed "
                        f"{ch[y] * 100:+.1f}% in {y} and {ups[top] * 100:+.1f}% in {top}, where most of the rise came")
    return errs


def _unequal_windows(t):
    """A count of good years set against peers' count over a different number of years ("four of five years, while peers
    managed nine"), which reads as a like-for-like comparison but isn't. A share of years (80% against 100%) is fine."""
    errs = []
    for sent in re.split(r"(?<=[.?!])\s+", t):
        own = re.search(rf"\b{_N} (?:out )?of (?:the |its )?{_N} (?:known |reported |full )?years\b", sent, re.I)
        if not own or not re.search(r"\b(?:peers?|competitors?|rivals?|comparable companies)\b", sent[own.end():], re.I):
            continue
        rest = sent[own.end():]
        other = re.search(rf"\b{_N} (?:out )?of (?:the |their )?{_N}\b", rest, re.I)
        if other:
            if _n(other.group(2)) != _n(own.group(2)):
                errs.append(f"compares {own.group(0)} with peers' {other.group(0)}: different numbers of years, so say both as a share of years")
            continue
        bare = re.search(rf"\b(?:managed|had|showed|show|posted|reached|with) {_N} (?:profitable |positive |good |straight )?years\b", rest, re.I)
        if bare and _n(bare.group(1)) > _n(own.group(2)):
            errs.append(f"compares {own.group(0)} with peers' {bare.group(1)} years: different numbers of years, so say both as a share of years")
    return errs


def _owner_earnings_writedown(t, f):
    """Owner earnings said to include a write-down, when they are worked out from cash, which a write-down doesn't touch."""
    if not _cash_owner_earnings(f):
        return []
    w = r"(?:write-?downs?|write-?offs?|impairments?)"
    c = r"(?:[^.;]|\.(?=\d))"   # any character within the sentence, a decimal point included
    if re.search(rf"\bowner earnings\b{c}{{0,90}}\b(?:includ\w*|after|reflect\w*|hit by|reduced by|dragged|weighed|lowered|cut)\b{c}{{0,50}}\b{w}"
                 rf"|\b{w}\b{c}{{0,60}}\b(?:in|from|lowered|cut|reduced|dragged down|hit)\b{c}{{0,30}}\bowner earnings\b", t, re.I):
        return ["says owner earnings include a write-down, but here they are worked out from cash (operating cash flow minus "
                "capital spending), which a write-down doesn't change"]
    return []


def without_wrong_sentences(text, facts):
    """A short write-up with only the sentences a rule proves wrong taken out. "" when nothing true is left after the verdict."""
    sents = [x for x in re.split(r"(?<=[.?!])\s+", str(text or "").strip()) if x]
    if not sents:
        return ""
    head = sents[0] if re.match(r"^\W*(pass|fail)\W*$", sents[0], re.I) else ""
    keep = [x for x in (sents[1:] if head else sents) if not claim_problems(x, facts)]
    return " ".join(([head] if head else []) + keep) if keep else ""


def facts_text(f):
    """The figures sheet the fact checker reads: each yearly figure, each worked-out measure, and the business description."""
    if not f:
        return "(no figures)"
    lines = [f"Years of figures: {f['span']} ({f.get('first')} to {f.get('last')}); years with sales figures: {f['sales_years']}."]
    for k, v in (f.get("history") or {}).items():
        if v:
            lines.append(f"{FIGURE_NAMES.get(k, k.replace('_', ' '))} by year: " + ", ".join(f"{y}: {_money(x, '') if isinstance(x, (int, float)) and abs(x) >= 1e6 else x}"
                                                                                       for y, x in sorted(v.items())))
    for name, (by_year, avg) in _margins(f).items():
        if by_year:
            lines.append(f"{name} margin by year (worked out): " + ", ".join(f"{y}: {v * 100:.1f}%" for y, v in by_year.items())
                         + (f"; average of these years {avg * 100:.1f}% (an average, not the latest year)" if isinstance(avg, (int, float)) else ""))
    ch = _share_changes(f)
    if ch:
        lines.append("share count change against the year before: " + ", ".join(f"{y}: {v * 100:+.1f}%" for y, v in ch.items()))
    note = (f.get("notes") or {}).get("owner_earnings")
    if note:
        lines.append("how owner earnings are worked out: " + str(note)
                     + (" (cash figures, so write-downs and other non-cash charges are not in them)" if _cash_owner_earnings(f) else ""))
    span = f.get("span") or 0
    for k, v in (f.get("metrics") or {}).items():
        if v is None or isinstance(v, (dict, list)):
            continue
        label = k.replace("_", " ")
        if span and re.search(r"_10y_", k):
            label = label.replace("10y", f"over the {span} years of figures,") + " (not the latest year)"
        elif re.search(r"_3y$", k):
            label = label.replace(" 3y", ", over the last three years (not one year)")
        lines.append(f"{label}: {round(v, 4) if isinstance(v, float) else v}")
    if price_working(f.get("test7"), f.get("kind")):
        lines.append("The price test (Test 7), as TRI's script worked it out; the Valuation heading's call is this one:\n"
                     + price_working(f.get("test7"), f.get("kind")))
    lines.append("Business description (the company's own words, the start of its annual report):\n" + re.sub(r"\s+", " ", f.get("description") or "(none)")[:6000])
    return "\n".join(lines)


_STOP = set("""about above after again against because been before being below between both could does doing during each
every further having here into itself more most once only other over same should some such than that their theirs them then there
these they this those through under until very were what when where which while whom with would years year company companys""".split())


def _passages(pack):
    """The filing text the bots read, cut into passages of about 700 characters: the annual report's sections and segment
    note, the proxy parts, the company website pages and documents the research used, and the insider trades summary.
    Pages the research set aside (company_website.not_used) are left out, as the bots never read them."""
    docs = (pack or {}).get("documents") or {}
    out = []

    def add(label, text):
        text = re.sub(r"\s*\|\s*(\|\s*)+", " | ", re.sub(r"\s+", " ", str(text or ""))).strip()
        for i in range(0, len(text), 600):
            out.append((label, text[max(0, i - 100):i + 600]))
    ar = docs.get("annual_report") or {}
    for k, v in (ar.get("sections") or {}).items():
        add(f"annual report {k.replace('_', ' ')}", v)
    add("annual report segment note", ar.get("segment_note"))
    for k in ("related_party", "summary_compensation", "ownership"):
        add(f"proxy {k.replace('_', ' ')}", (docs.get("proxy") or {}).get(k))
    web = docs.get("company_website") or {}

    def walk(label, x):
        if isinstance(x, str):
            if len(x) > 80:
                add(label, x)
        elif isinstance(x, dict):
            for k, v in x.items():
                walk(label, v)
        elif isinstance(x, list):
            for v in x:
                walk(label, v)
    for k in ("pages", "documents", "sections"):
        walk("company website", web.get(k))
    ins = docs.get("insider_trades_24m")
    if ins:
        add("insider trades, last 24 months (Form 4)", json.dumps(ins, ensure_ascii=False))
    if docs.get("eight_k_items_10y"):
        add("8-K reports, last 10 years (date and item numbers)", json.dumps(docs["eight_k_items_10y"]))
    return [p for p in out if p[1]]


def _num_keys(t):
    """The numbers in a text, both as written and without thousands commas (858.6, 389,602 and 389602, 4.8)."""
    out = set()
    for m in re.findall(r"\d[\d,]*(?:\.\d+)?", t):
        m = m.rstrip(",.")
        if len(m.replace(",", "").replace(".", "")) >= 2 or "." in m:
            out.add(m.replace(",", ""))
    return out


def filing_excerpts(path, limit=150000, keys=None):
    """For each statement, the filing passages most likely to settle it (critic 132, 30 Dec: the checker threw out true
    lines, the $858.6 million of buybacks and the 928 employees, because it saw only the figures sheet). A passage scores
    for each number and each rarer word it shares with the statement, rarer ones counting more (a bare year counts as a
    word). Every statement's best passage goes in first, then each one's second best, shared passages once, up to limit
    characters, and they are listed in filing order."""
    import math
    try:
        r = json.load(open(path))
        pack = json.load(open(os.path.join(os.path.dirname(path), r.get("pack_file") or "")))
    except (OSError, ValueError, TypeError):
        return ""
    ps = _passages(pack)
    if not ps:
        return ""
    year = re.compile(r"(19|20)\d\d$")
    # the company's own name is in nearly every passage, so it says nothing about which one fits (it was a fixed word list
    # with one company's name in it, critic 145)
    stop = _STOP | set(re.findall(r"[a-z][a-z.]{3,}", str((pack.get("company") or {}).get("name") or "").lower()))
    toks = []
    for _, t in ps:
        ws = set(w for w in re.findall(r"[a-z][a-z.]{3,}", t.lower()) if w not in stop)
        toks.append(ws | {"#" + n for n in _num_keys(t) if not year.match(n)} | {n for n in _num_keys(t) if year.match(n)})
    df = {}
    for ws in toks:
        for w in ws:
            df[w] = df.get(w, 0) + 1
    idf = {w: math.log(len(ps) / c) * (3 if w.startswith("#") else 1) for w, c in df.items()}
    ranked = []
    for s in statements(path):
        if keys is not None and s["key"] not in keys:
            continue
        sw = set(w for w in re.findall(r"[a-z][a-z.]{3,}", s["text"].lower()) if w not in stop)
        sw |= {("" if year.match(n) else "#") + n for n in _num_keys(s["text"])}
        scored = sorted(((sum(idf.get(w, 0) for w in sw & toks[i]), i) for i in range(len(ps))), reverse=True)
        ranked.append([i for sc, i in scored[:3] if sc > 0])
    keep, size = [], 0
    for rank in range(3):
        for best in ranked:
            if rank < len(best) and best[rank] not in keep and size + len(ps[best[rank]][1]) <= limit:
                keep.append(best[rank]); size += len(ps[best[rank]][1]) + 40
    return "\n".join(f"({ps[i][0]}) {ps[i][1]}" for i in sorted(keep))


CHECK_WHO = ("buffett", "munger", "mechanical", "review")


def _checker():
    import prompts
    return prompts.PINS.get("fact_check.txt", "")[:12]


CHECKER = _checker()   # which fact checker made a check file: its pinned prompt


def statements(path):
    """Every statement a visitor would read, with an id: <who>.<heading>.short / .long.<n>, plain.summary.<n>."""
    out = []
    files = [("plain", re.sub(r"\.json$", "-plain.json", path))] + [(w, bot_file(path, w)) for w in CHECK_WHO]
    r = json.load(open(path))
    calls = {w: {} for w in CHECK_WHO}
    for run in r.get("runs") or []:
        if run.get("role") in calls:
            for t in run.get("tests") or []:
                if str(t.get("id", "")).isdigit() and 1 <= int(t["id"]) <= 7:
                    calls[run["role"]][TESTS[int(t["id"]) - 1]] = t.get("result")
    comb = {TESTS[int(t["id"]) - 1]: t.get("result") for t in (r.get("combined") or {}).get("tests", []) if str(t.get("id", "")).isdigit()}
    calls["plain"] = calls["review"] = comb
    for who, fp in files:
        try:
            d = json.load(open(fp, encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for k in TESTS:
            call = (calls.get(who) or {}).get(k)
            if (d.get("tests") or {}).get(k):
                out.append(dict(id=f"{who}.{k}.short", who=who, key=k, text=reader_tidy(d["tests"][k]), call=call))
            for i, x in enumerate((d.get("long") or {}).get(k) or []):
                if isinstance(x, dict):
                    out.append(dict(id=f"{who}.{k}.long.{i}", who=who, key=k, text=reader_tidy(f"{x.get('point', '')}: {x.get('detail', '')}"), call=None))
        sm = d.get("summary") or {}
        for i, x in enumerate([sm.get("headline")] + list(sm.get("points") or []) + [sm.get("closer")]):
            if x:
                out.append(dict(id=f"{who}.summary.{i}", who=who, key="summary", text=reader_tidy(x), call=None))
    return out


def check_file(path):
    return re.sub(r"\.json$", "-plain-check.json", path)


def _sha(t):
    import hashlib
    return hashlib.sha256(str(t).encode("utf-8")).hexdigest()[:16]


def fact_check(path, name=None):
    """One AI reads every statement against the figures, the business description and the other statements (prompt
    fact_check); claim_problems() adds what a rule proves. Saved to <file>-plain-check.json: {flagged: {id: {why, sha}}}.
    Returns {(who, heading): [why, ...]} for the headings to write again."""
    import models
    f = facts_for(path)
    st = statements(path)
    if not st:
        return {}
    flagged = {}
    for s in st:
        e = claim_problems(s["text"], f)
        if e:
            flagged[s["id"]] = dict(why="; ".join(e), kind="figures", by="rule")
    keys = check_scope(path)
    prompt = check_request(path, name, keys)
    ids = {s["id"] for s in st if keys is None or s["key"] in keys}
    if keys is not None:
        print(f"fact check: only the headings with new or changed lines: {', '.join(sorted(keys))} ({len(ids)} of {len(st)} lines)", flush=True)
    by, own = None, _OWN.get((path, "check"))
    if own and own.get("key") != [check_key(path)]:   # the texts changed after the file was made
        _own_note(own["spec"], "check", (own.get("key") or [""])[0], ["the write-ups changed since that file was made; download the new one"])
        _OWN.pop((path, "check"))
    def ask_all(prompt, ids, own=True):
        """Every model in turn until one answers with a problems list; that model, or None."""
        for spec in (_with_own(path, "check", models.choose()["chain"]) if own else models.choose()["chain"]):
            if _out_of_time() and not spec.startswith("own:"):
                break
            prov, model = spec.split(":", 1)
            try:
                time.sleep(float(os.environ.get("TRI_PAUSE", "4")))
                out = _ask(prov, model, prompt)
            except Exception as e:
                print(f"  fact check {spec}: {e}", flush=True); continue
            probs = out.get("problems")
            if not isinstance(probs, list):
                _own_note(spec, "check", check_key(path), ["it isn't in the asked format"])
                print(f"  fact check {spec}: no problems list in the answer", flush=True); continue
            for x in probs:
                if isinstance(x, dict) and x.get("id") in ids and str(x.get("why", "")).strip():
                    flagged.setdefault(x["id"], dict(why=str(x["why"]).strip()[:600], kind=str(x.get("kind", ""))[:20], by=spec))
            return spec
        return None

    by = ask_all(prompt, ids)
    if by is None and not _out_of_time() and len({s["key"] for s in st if s["id"] in ids}) > 1:
        # Nobody took the whole check (31 Dec, VeriSign: 244,000 characters; Gemini busy, NVIDIA sent back nothing, Groq takes
        # 16,000): each heading is checked on its own, with its own filing passages, so a smaller request fits the services
        # left. Every bot's lines under a heading are still read together. The headings answered count as checked; the rest
        # wait for the next run (check_scope then asks only for them).
        done = set()
        for k in sorted({s["key"] for s in st if s["id"] in ids}):
            if _out_of_time():
                break
            part = {s["id"] for s in st if s["key"] == k}
            got = ask_all(check_request(path, name, {k}), part, own=False)
            print(f"  fact check, heading {k} alone: " + (f"answered by {got}" if got else "no AI answered"), flush=True)
            if got:
                done |= part; by = got
        if by:
            keys, ids = {s["key"] for s in st if s["id"] in done}, done
    text_of = {s["id"]: s["text"] for s in st}
    try:
        prev = json.load(open(check_file(path), encoding="utf-8"))
    except (OSError, ValueError):
        prev = {}
    if by and keys is None:   # every statement an AI has read, by its text: what is unchanged later still counts as checked
        checked = {k: _sha(t) for k, t in text_of.items()}
    elif by:   # only some headings were read: those lines are checked now, the rest keep their earlier check and its flags
        checked = {k: v for k, v in (prev.get("checked") or {}).items() if k in text_of and _sha(text_of[k]) == v}
        checked.update({k: _sha(text_of[k]) for k in ids})
        for k, v in (prev.get("flagged") or {}).items():
            if v.get("by") != "rule" and k in text_of and k not in ids and v.get("sha") == _sha(text_of[k]):
                flagged.setdefault(k, v)
    else:
        # no AI answered: an AI's check of these very statements is never replaced by a rule-only one (VeriSign, 26 Dec)
        if prev.get("checked_by") and prev.get("statements_sha") == check_key(path):
            print(f"fact check: no AI answered; the check by {prev['checked_by']} of these same statements stands", flush=True)
            return {}
        # what an AI checked earlier and is unchanged stays checked, and its flags on unchanged text stand; only the new or
        # changed statements wait for an AI (27 Dec: one rewritten heading no longer hides the whole page)
        checked = {k: v for k, v in (prev.get("checked") or {}).items() if k in text_of and _sha(text_of[k]) == v}
        for k, v in (prev.get("flagged") or {}).items():
            if v.get("by") != "rule" and k in text_of and v.get("sha") == _sha(text_of[k]):
                flagged.setdefault(k, v)
    for k, v in flagged.items():
        v["sha"] = _sha(text_of[k])
    redo = {}
    for k, v in flagged.items():
        who, key = k.split(".")[:2]
        redo.setdefault((who, key), []).append(f"{text_of[k][:200]} -> {v['why']}")
    # What each heading sent back got wrong stays with it until it is written again, in whichever run that happens
    rewrite = {**{f"{w}.{k}": why for (w, k), why in owed(path).items()}, **{f"{w}.{k}": why for (w, k), why in redo.items()}}
    _dump(dict(source=os.path.relpath(path, ROOT), written=time.strftime("%Y-%m-%dT%H:%MZ", time.gmtime()), checked_by=by,
               statements=len(st), note="Fact check of every published statement. Flagged statements are written again; any still "
               "flagged is held back from the page.", flagged=flagged, rewrite=rewrite, checked=checked, **_edits()),
          check_file(path))
    print(f"fact check: {len(st)} statements, {len(flagged)} flagged" + ("" if by else " (no AI answered; rule checks only)"), flush=True)
    for k, v in flagged.items():
        print(f"    {k}: {v['why'][:300]}", flush=True)
    return redo


def _written(path, who, key):
    try:
        d = json.load(open(re.sub(r"\.json$", "-plain.json", path) if who == "plain" else bot_file(path, who), encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return bool(d.get("summary")) if key == "summary" else key in (d.get("tests") or {}) and key in (d.get("long") or {})


def owed(path):
    """{(who, heading): [what was said -> why it is wrong, ...]} of the headings the fact check sent back that aren't written
    again yet, or that it still holds back."""
    try:
        d = json.load(open(check_file(path), encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out = {tuple(k.split(".", 1)): why for k, why in (d.get("rewrite") or {}).items()}
    return {**{k: why for k, why in out.items() if not _written(path, *k)}, **stuck(path)}


def check_key(path):
    """Which statements a fact check covers: it counts only for exactly these."""
    return _sha([x["text"] for x in statements(path)])


def feedback_text(path, who, keys):
    """What the fact check found wrong in an earlier version, added to the request that writes it again."""
    items = [(k, w) for (o, k), ws in owed(path).items() if o == who and k in keys for w in ws]
    if not items:
        return ""
    return ("\n\nAn earlier version of this write-up said things the figures or the company's own filings show are wrong. "
            "Write it again without these errors (each line: what was said -> why it is wrong):\n" + "\n".join(f"[{k}] {w}" for k, w in items))


def check_needed(path):
    """The statements changed since the last fact check, or it still flags some and has tries left."""
    try:
        st = statements(path)
    except (OSError, ValueError):
        return False
    if not st:
        return False
    try:
        d = json.load(open(check_file(path), encoding="utf-8"))
    except (OSError, ValueError):
        return True
    checked = d.get("checked") or {}
    # lines no AI has read in their present words (a heading the checker didn't answer, 31 Dec: VeriSign's management and
    # economics after the rewrites) wait hidden until one does, however many rewrite tries are used up
    unread = "checked" in d and any(checked.get(x["id"]) != _sha(x["text"]) for x in st)
    return (not d.get("checked_by") or d.get("statements_sha") != _sha([s["text"] for s in st]) or unread
            or bool(d.get("flagged")) and (int(d.get("tries", 0)) < CHECK_TRIES or d.get("checker") != CHECKER))


def check_state(path):
    """'ok': the write-ups passed (or went through) the AI fact check as they stand. 'unchecked': written by this code but not
    yet checked by an AI (no model answered, or the text changed since): the page waits and shows none of it, and the next
    write-up run checks it again. 'legacy': written before the fact check existed; only the rule checks apply."""
    files = [re.sub(r"\.json$", "-plain.json", path)] + [bot_file(path, w) for w in CHECK_WHO]
    marked = False
    for fp in files:
        try:
            marked = marked or bool(json.load(open(fp, encoding="utf-8")).get("needs_check"))
        except (OSError, ValueError):
            pass
    if not marked:
        return "legacy"
    try:
        d = json.load(open(check_file(path), encoding="utf-8"))
        st = statements(path)
    except (OSError, ValueError):
        return "unchecked"
    return "ok" if d.get("checked_by") and d.get("statements_sha") == _sha([x["text"] for x in st]) else "unchecked"


CHECK_TRIES = 3   # fact checks that may send a heading back, over all runs; after that a flagged statement stays held back


def check_and_rewrite(path, name=None):
    """Fact check; each flagged heading is written again with the reason, then checked again, up to TRI_CHECK_ROUNDS times."""
    if not check_needed(path):
        return
    try:
        d = json.load(open(check_file(path), encoding="utf-8"))
        # a new fact checker (its prompt changed, e.g. 30 Dec when it began reading the filings) starts the tries afresh
        tries = int(d.get("tries", 0)) if d.get("checker") == CHECKER else 0
    except (OSError, ValueError):
        tries = 0
    rounds = int(os.environ.get("TRI_CHECK_ROUNDS", "2"))
    # An AI already checked these very statements and sent headings back that no AI could write again then: they are written
    # again first, from that check, instead of asking for the same check again (which a busy day can't answer).
    try:
        prev = json.load(open(check_file(path), encoding="utf-8"))
    except (OSError, ValueError):
        prev = {}
    pending = ({tuple(k.split(".", 1)): why for k, why in (prev.get("rewrite") or {}).items()}
               if prev.get("checked_by") and prev.get("flagged") and prev.get("statements_sha") == check_key(path) else None)
    if pending and tries >= CHECK_TRIES:
        # the rewrite tries are used up (what is still flagged stays hidden); only lines no AI has read are checked now, so
        # they can be shown (31 Dec, VeriSign: 98 rewritten lines under two headings had waited unread)
        pending = None
        ch = prev.get("checked") or {}
        if not any(ch.get(x["id"]) != _sha(x["text"]) for x in statements(path)):
            return
    for rnd in range(rounds + 1):
        if pending:
            redo, pending = pending, None
            print(f"  fact check by {prev['checked_by']} stands: {len(redo)} headings to write again", flush=True)
        else:
            redo = fact_check(path, name)
            answered = bool(json.load(open(check_file(path), encoding="utf-8")).get("checked_by"))
            if not answered:   # no AI could check it: nothing is published from it and the next run tries again (no try used)
                _mark_check(path, tries)
                print("  fact check: no AI answered; the write-ups wait for the next run and are not shown until checked", flush=True)
                break
        tries += 1
        _mark_check(path, tries)
        if not redo or rnd == rounds or tries > CHECK_TRIES or _out_of_time():
            break
        was = drop_flagged(path, redo)
        write(path, name, keep=True)
        write_bots(path, name, keep=True)
        if put_back(path, was) == len(was):   # no AI wrote any of them again: the check stands, and the page shows all but what it flagged
            _mark_check(path, tries - 1)          # and the next run gives them this try again
            break
        format_pass(path, name, keep=True)


def _mark_check(path, tries):
    fp = check_file(path)
    try:
        d = json.load(open(fp, encoding="utf-8"))
    except (OSError, ValueError):
        return
    d["tries"] = tries
    d["checker"] = CHECKER
    d["statements_sha"] = _sha([s["text"] for s in statements(path)])
    json.dump(d, open(fp, "w"), indent=1, ensure_ascii=False)


def drop_flagged(path, redo):
    """Take each flagged heading out of its file, so the next write fills it in again (with feedback_text). Returns what it took out."""
    was = {}
    for (who, key), _ in redo.items():
        fp = re.sub(r"\.json$", "-plain.json", path) if who == "plain" else bot_file(path, who)
        try:
            d = json.load(open(fp, encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if key == "summary":
            was[(who, key)] = {"summary": d.get("summary") or {}}
            d["summary"] = {}
        else:
            was[(who, key)] = {part: (d.get(part) or {}).pop(key) for part in ("tests", "long") if key in (d.get(part) or {})}
        json.dump(d, open(fp, "w"), indent=1, ensure_ascii=False)
    return was


def put_back(path, was):
    """The headings no AI wrote again get their old text back; its flagged statements stay held back. Returns how many."""
    n = 0
    for (who, key), old in was.items():
        fp = re.sub(r"\.json$", "-plain.json", path) if who == "plain" else bot_file(path, who)
        if not old or _written(path, who, key) or not os.path.exists(fp):
            continue
        d = json.load(open(fp, encoding="utf-8"))
        for part, v in old.items():
            if part == "summary":
                d["summary"] = v
            else:
                d.setdefault(part, {})[key] = v
        json.dump(d, open(fp, "w"), indent=1, ensure_ascii=False); n += 1
    return n


def unchecked_ids(path):
    """The statements no AI has fact-checked in their present words, or None when the check file can't tell statement by
    statement (older files, or no AI has checked any of it): then check_state() decides for the whole page."""
    try:
        d = json.load(open(check_file(path), encoding="utf-8"))
        st = statements(path)
    except (OSError, ValueError):
        return None
    if not d.get("checked"):   # no AI has checked any of it yet (or an older file)
        return None
    ok = d.get("checked") or {}
    return {s["id"] for s in st if ok.get(s["id"]) != _sha(s["text"])}


def held_back(path):
    """{statement id} the last fact check flagged, still with the same text: the page leaves these out."""
    try:
        d = json.load(open(check_file(path), encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return d.get("flagged") or {}


def stuck(path):
    """{(who, heading): [why, ...]} an AI's fact check flagged, as they stand: the page leaves those statements out until the
    heading is written again. The free AIs get CHECK_TRIES tries; meanwhile the desk offers them to an AI the owner uses."""
    try:
        d = json.load(open(check_file(path), encoding="utf-8"))
        st = {x["id"]: x["text"] for x in statements(path)}
    except (OSError, ValueError):
        return {}
    out = {}
    if d.get("checked_by"):
        for sid, v in (d.get("flagged") or {}).items():
            if sid in st and v.get("sha") == _sha(st[sid]):
                out.setdefault(tuple(sid.split(".")[:2]), []).append(f"{st[sid][:200]} -> {v.get('why', '')}")
    return out


def _lay_points(parts):
    split = []
    for x in parts:                                     # a long list of findings becomes one bullet each
        if len(x.split()) > 40 and ";" in x:
            head, _, rest = x.partition(":") if ":" in x.split(";")[0] else ("", "", x)
            bits = [b.strip().rstrip(".") for b in re.split(r";\s+(?:and\s+)?", rest) if b.strip()]
            if head:
                split.append(head.strip() + ":")
            split += [b + "." for b in bits]
        else:
            split.append(x)
    parts = [x[:1].upper() + x[1:] for x in split]
    if not parts:
        return dict(lead="", points=[])
    return dict(lead=parts[0], points=[dict(point="", detail=x) for x in parts[1:]])


def fmt_problems(block, source):
    errs = []
    if not isinstance(block, dict):
        return ["not an object with lead and points"]
    lead, pts = str(block.get("lead", "")).strip(), block.get("points")
    if not 6 <= len(lead.split()) <= 40:
        errs.append(f"lead has {len(lead.split())} words (want 6 to 40)")
    if not isinstance(pts, list) or len(pts) > 12:
        return errs + ["points: want a list of up to 12"]
    for i, x in enumerate(pts, 1):
        if not isinstance(x, dict):
            errs.append(f"point {i}: not an object"); continue
        pt, de = str(x.get("point", "")).strip(), str(x.get("detail", "")).strip()
        if not 1 <= len(pt.split()) <= 6:
            errs.append(f"point {i}: point has {len(pt.split())} words (want 1 to 6)")
        if not 5 <= len(de.split()) <= 45:
            errs.append(f"point {i}: detail has {len(de.split())} words (want 5 to 45)")
    allt = lead + " " + " ".join(f"{x.get('point', '')} {x.get('detail', '')}" for x in pts if isinstance(x, dict))
    unq = re.sub(r"[\"“][^\"”]*[\"”]", " ", allt)
    for pat in JARGON + INTERNALS:
        m = re.search(pat, unq, re.I)
        if m:
            errs.append(f"jargon: {m.group(0)}")
    errs += label_problems(allt)
    new = sorted(n for n in numbers(allt) - allowed(source) if n not in {"1", "2", "3", "10", "20", "50", "100"})
    if new:
        errs.append(f"numbers not in the original: {new}")
    if re.search(r"\b(you|your)\b", unq, re.I):
        errs.append("talks to the reader as 'you'")
    return errs


def fmt_prompt(name, items):
    import prompts
    parts = "\n\n".join(f"[{i}] by {BOT_NAMES.get(x['who'], 'the research bots' if x['who'] == 'answer' else 'Review Bot')}, "
                         f"who {prompts.voice(x['who'])}. On the {x['heading']} heading:\n{x['text']}" for i, x in enumerate(items))
    return prompts.render("format", COMPANY=name, HOUSE_RULES=prompts.text("house_rules"), PARTS=parts)


def raw_texts(path):
    """Every text the page would show as written, with who wrote it and under which heading."""
    import review
    r = json.load(open(path))
    rv = r.get("review") or {}
    out = []
    for tid, a in (review.latest_assessments(rv) or {}).items():
        try:
            h = NAMES[int(tid) - 1]
        except (ValueError, IndexError):
            continue
        out.append(dict(who="review", heading=h, text=a.get("assessment", "")))
    for rd in rv.get("rounds") or []:
        for o in rd.get("objections") or []:
            try:
                h = NAMES[int(o.get("id")) - 1]
            except (TypeError, ValueError, IndexError):
                continue
            for x in o.get("objections") or []:
                out.append(dict(who="question", heading=h, text=str(x.get("detail", ""))))
        for a in rd.get("answers") or []:
            try:
                h = NAMES[int(a.get("id")) - 1]
            except (TypeError, ValueError, IndexError):
                continue
            out.append(dict(who="answer", heading=h, text=str(a.get("reply", ""))))
    for run in r.get("runs") or []:
        who = run.get("role")
        if who not in BOT_NAMES:
            continue
        have = {}
        try:
            have = json.load(open(bot_file(path, who))).get("long") or {}
        except (OSError, ValueError):
            pass
        for t in run.get("tests") or []:
            try:
                k = TESTS[int(t["id"]) - 1]
            except (KeyError, TypeError, ValueError, IndexError):
                continue
            if not have.get(k) and t.get("reasoning"):
                out.append(dict(who=who, heading=NAMES[TESTS.index(k)], text=t["reasoning"]))
    seen, uniq = set(), []
    for x in out:
        x["key"] = fmt_key(x["text"])
        if x["text"].strip() and x["key"] not in seen:
            seen.add(x["key"]); uniq.append(x)
    return uniq


def format_file(path):
    return re.sub(r"\.json$", "-plain-format.json", path)


def format_incomplete(path):
    try:
        need = {x["key"] for x in raw_texts(path)}
    except (OSError, ValueError, KeyError):
        return False
    try:
        have = set((json.load(open(format_file(path))).get("blocks") or {}))
    except (OSError, ValueError):
        have = set()
    return bool(need - have)


def format_pass(path, name=None, keep=True):
    """The separate AI format pass over every raw text (see above). Batches of 4 texts, every model in the chain, 3 rounds."""
    import models
    items = raw_texts(path)
    out_path = format_file(path)
    store = {}
    if keep and os.path.exists(out_path):
        try:
            store = json.load(open(out_path)).get("blocks") or {}
        except (OSError, ValueError):
            store = {}
    todo = [x for x in items if x["key"] not in store]
    if not todo:
        return
    maps = readers_map(path, name)
    own = _OWN.pop((path, "format"), None)
    for x in todo if own else []:
        blk = for_readers(own["reply"].get(x["key"]), maps)
        if not blk:
            continue
        e = fmt_problems(blk, for_readers(x["text"], maps))
        if e:
            _own_note(own["spec"], "format", x["heading"], e)
        else:
            store[x["key"]] = dict(lead=str(blk["lead"]).strip(), points=[dict(point=str(p.get("point", "")).strip(),
                                   detail=str(p.get("detail", "")).strip()) for p in blk.get("points") or []], by=own["spec"])
    todo = [x for x in todo if x["key"] not in store]
    chain = models.choose()["chain"]
    rounds = int(os.environ.get("TRI_BOT_ROUNDS", "3"))
    size = int(os.environ.get("TRI_FORMAT_BATCH", "8"))
    for b0 in range(0, len(todo), size):
        batch = todo[b0:b0 + size]
        prompt = format_request(name, batch)
        for rnd in range(rounds):
            for spec in chain:
                left = [x for x in batch if x["key"] not in store]
                if not left or _out_of_time():
                    break
                prov, model = spec.split(":", 1)
                ask_text = prompt
                for attempt in (1, 2):
                    try:
                        time.sleep(float(os.environ.get("TRI_PAUSE", "4")))
                        got = for_readers(_ask(prov, model, ask_text), maps)
                    except Exception as e:
                        print(f"  format {spec}: {e}", flush=True); break
                    errs = {}
                    for i, x in enumerate(batch):
                        if x["key"] in store:
                            continue
                        blk = _part(got, "items", str(i), len(batch))
                        e = fmt_problems(blk, for_readers(x["text"], maps))
                        if e:
                            errs[str(i)] = e
                        else:
                            store[x["key"]] = dict(lead=str(blk["lead"]).strip(), points=[dict(point=str(p.get("point", "")).strip(),
                                                   detail=str(p.get("detail", "")).strip()) for p in blk.get("points") or []], by=f"{prov}:{model}")
                    print(f"  format batch {b0 // size + 1} {spec} round {rnd + 1} try {attempt}: {len(batch) - len(errs)} of {len(batch)} clean", flush=True)
                    for i, e in errs.items():
                        print(f"    [{i}] {'; '.join(e)[:300]}", flush=True)
                    if not errs:
                        break
                    ask_text = prompt + retry_text(f"[{i}]: {'; '.join(e)}" for i, e in errs.items())
            if all(x["key"] in store for x in batch):
                break
    _dump(dict(source=os.path.relpath(path, ROOT), written=time.strftime("%Y-%m-%dT%H:%MZ", time.gmtime()),
               note="Format pass: each raw text rewritten for a lay reader in its bot's voice (lead + bullets). Keys are sha256[:16] of the raw text.",
               blocks=store, **_edits()), out_path)
    print(f"wrote {os.path.relpath(out_path, ROOT)} ({len([x for x in items if x['key'] in store])} of {len(items)} texts formatted by AI; the rest by rule)", flush=True)


def no_rewrite():
    """Companies whose write-ups the owner froze (research/no-rewrite.json; owner, 30 Dec 2026: "dont go for AI rewrite"
    for VeriSign). No job writes, formats or fact-checks them again; rule checks still hide a wrong line at build."""
    try:
        return set(json.load(open(os.path.join(ROOT, "research", "no-rewrite.json"), encoding="utf-8")).get("ids") or [])
    except (OSError, ValueError):
        return set()


def missing(redo=False):
    """Research files of recorded verdicts whose plain-words file is missing or incomplete."""
    out, newest = [], {}
    for f in glob.glob(os.path.join(ROOT, "research", "CIK*", "*-*.json")):
        if re.search(r"-(pack|pack-blinded|plain|plain-[\w-]+)\.json$", f):
            continue
        m = re.match(r"(\d{4}-\d{2}-\d{2})-(entry|review)(?:-(\d+))?\.json$", os.path.basename(f))
        if not m:
            continue
        key, rank = (os.path.dirname(f), m.group(2)), (m.group(1), int(m.group(3) or 1))
        if key not in newest or rank > newest[key][0]:
            newest[key] = (rank, f)
    # Only the newest entry and the newest review of each company are on the page; an older one, replaced since, is never
    # written again (a run once spent its whole time on a replaced review and never reached the new one).
    frozen = no_rewrite()
    for f in sorted(f for _, f in newest.values()):
        cid = os.path.basename(os.path.dirname(f))
        # the owner said no AI rewrite: a frozen company ("CIK…") or one frozen research ("CIK…/2026-12-28-review", so a new
        # research of that company, which the owner asked for, is still written up) is never written or checked again
        if cid in frozen or f"{cid}/{os.path.basename(f)[:-5]}" in frozen:
            continue
        if redo or incomplete(f) or bots_incomplete(f) or format_incomplete(f) or check_needed(f) or stuck(f):   # a partial file (a busy day for the models) is filled in, never left half done
            out.append(f)
    return out


def company_name(path):
    import ledger
    cid = os.path.basename(os.path.dirname(path))
    try:
        evs = ledger.load(ROOT, False)
    except Exception:
        return None
    n = next((e.get("name") for e in reversed(evs) if e.get("id") == cid and e.get("type") == "draw"), None)
    return n.split(" - ")[0].strip() if n else None   # "NioCorp Developments Ltd. - Common Stock" -> the company


def _take_uploads(paths):
    """Read the uploaded write-ups of these companies into _OWN. Returns {company id: what to say about the upload}."""
    import outside
    out = {}
    for cid in dict.fromkeys(os.path.basename(os.path.dirname(p)) for p in paths):
        try:
            got = outside.writeup_uploads(cid)
        except Exception as e:
            print(f"  {cid}: uploaded write-ups couldn't be read ({type(e).__name__})", flush=True); continue
        if got:
            _OWN.update(got["parts"]); out[cid] = got
            for (src, part), up in got["parts"].items():   # a heading the fact check holds back makes way for its new version
                r = up["reply"]
                new = {k for box in ("tests", "long") if isinstance(r.get(box), dict) for k in r[box]} | ({"summary"} if r.get("summary") else set())
                drop_flagged(src, {k: w for k, w in stuck(src).items() if k[0] == ("plain" if part == "short" else part) and k[1] in new})
    return out


def _hand_over(paths, uploads):
    """After the free models had their turn: the desk's status and file of the write-ups still missing, per company."""
    import outside
    for cid in dict.fromkeys(os.path.basename(os.path.dirname(p)) for p in paths):
        mine = [p for p in paths if os.path.basename(os.path.dirname(p)) == cid]
        try:
            outside.writeup_status(cid, mine, company_name(mine[-1]), uploads.get(cid))
        except Exception as e:
            print(f"  {cid}: the desk's file of missing write-ups couldn't be saved ({type(e).__name__}: {str(e)[:80]})", flush=True)


def _dump(d, path):
    """Write a write-up file, unless only its time would change. The hourly run then has nothing to save when no AI
    added anything: every save is a push to main and so a Vercel upload, and Vercel takes only 100 uploads a day."""
    try:
        old = json.load(open(path))
        new = json.loads(json.dumps(d, ensure_ascii=False))
        if {k: v for k, v in old.items() if k != "written"} == {k: v for k, v in new.items() if k != "written"}:
            return False
    except (OSError, ValueError):
        pass
    json.dump(d, open(path, "w"), indent=1, ensure_ascii=False)
    return True


def save_progress(label):
    """Save what is written so far to main, when the job asks for it (TRI_SAVE_PROGRESS=1 in plain.yml): a long run that
    is stopped, or runs out of time, keeps every finished part instead of losing all of it. Each bot's write-ups, and each
    stage of a company, are saved as they finish, and the next run carries on from there. Never fatal."""
    if os.environ.get("TRI_SAVE_PROGRESS") != "1":
        return
    import subprocess
    try:
        r = subprocess.run(["bash", os.path.join(ROOT, "tools", "push.sh"), f"Plain words so far: {label} [skip ci]", "research"],
                           cwd=ROOT, capture_output=True, text=True, timeout=600)
        print(f"  saved so far ({label}): {(r.stdout or r.stderr).strip().splitlines()[-1:] or ['done']}", flush=True)
    except Exception as e:
        print(f"  couldn't save so far ({label}): {type(e).__name__}; the end of the run saves it", flush=True)
    if _DESK:   # the desk's file for the owner's own AI leaves out what is finished by now
        _DESK[0]()


_DESK = []


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("path", nargs="?")
    ap.add_argument("--name")
    ap.add_argument("--missing", action="store_true")
    ap.add_argument("--id", help="with --missing: only this company")
    ap.add_argument("--redo", action="store_true", help="with --missing: rewrite even where plain words exist")
    ap.add_argument("--sources-only", action="store_true", help="refresh only the filing links and page numbers; the words stay")
    ap.add_argument("--asked", action="store_true", help="with --missing: only the companies named in requests/plain/ (an uploaded answer is waiting)")
    ap.add_argument("--files", action="store_true", help="only make the desk's files for the owner's own AI again, from the prompts as they are now; no AI is asked")
    a = ap.parse_args()
    if not a.sources_only:   # the prompts are read from the private repo; stop now, with the reason, if they can't be used
        import prompts
        try:
            prompts.ready()
        except prompts.Unavailable as e:
            sys.exit(str(e))
    if a.files:
        import outside
        _hand_over(missing(), {})
        outside.refresh_research()
        return
    paths = [p for p in missing(a.redo or a.sources_only) if not a.id or os.path.basename(os.path.dirname(p)) == a.id] if a.missing else [os.path.abspath(a.path)]
    if a.asked:
        import outside
        ids = outside.asked_writeups()
        paths = [p for p in paths if os.path.basename(os.path.dirname(p)) in ids]
    uploads = {} if a.sources_only or not a.missing else _take_uploads(paths)
    for p in paths:
        if a.sources_only:
            out = re.sub(r"\.json$", "-plain.json", p)
            if os.path.exists(out):
                d = json.load(open(out)); d["sources"] = sources(p)
                json.dump(d, open(out, "w"), indent=1, ensure_ascii=False); print("sources refreshed:", os.path.relpath(out, ROOT))
            continue
        nm = a.name or company_name(p)
        cid = os.path.basename(os.path.dirname(p))
        _DESK[:] = [lambda c=cid: _hand_over([q for q in paths if os.path.basename(os.path.dirname(q)) == c], {})]
        write(p, nm, keep=not a.redo)
        save_progress(f"overall, {cid}")
        write_bots(p, nm, keep=not a.redo)    # each bot is saved as it finishes (save_progress)
        format_pass(p, nm, keep=not a.redo)   # it formats whatever is still raw after the write-ups
        save_progress(f"format pass, {cid}")
        check_and_rewrite(p, nm)              # last: nothing that contradicts the figures or another bot is published
        save_progress(f"fact check, {cid}")   # one company is finished, and saved, before the next starts
    _DESK.clear()
    if a.missing and not a.sources_only:
        _hand_over(paths, uploads)


if __name__ == "__main__":
    main()
