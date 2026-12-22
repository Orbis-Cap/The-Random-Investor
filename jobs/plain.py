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
JARGON = [r"\bsteps? \d", r"\bitem \d", r"\b(8|10)-[kq]\b", r"\bmethod [abc]\b", r"\b[abc]\d\b", r"\bxbrl\b", r"\bpeer_\w+",
          r"\b\w+_\w+\b", r"\bsection \d", r"\bP\d\b", r"\btest \d", r"\bdef 14a\b", r"\bsic\b", r"\bcik\b"]
# How the sausage is made never reaches a visitor: no scripts, packs, field names, JSON, protocol sections
# or talk about the AI itself. The reader should meet the company, not the machinery.
INTERNALS = [r"\bscripts?\b", r"\b(evidence )?packs?\b", r"\bjson\b", r"\bprotocol\b", r"\bschema\b", r"\bfield\b",
             r"\bobject\b", r"\bnull\b", r"\bthe (ai|model|researcher|reviewer)\b", r"\bcalibrat\w*", r"\bworking threshold\b",
             r"\brule \d", r"\bshown as (zero|0)\b", r"\bcount (is|was )?shown\b", r"[{}\[\]<>|=]", r"\w:\s*[\"“]", r"\b(result|reason|missing):",
             r"\b(true|false)\b", r"\bdata (set|point)s?\b"]
# The verdict sits beside the heading already; a bullet that says it again is filler.
VERDICT_WORD = r"\b(fail|fails|failed|failing|pass|passes|passed)\b"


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
    _ALLOWED[working] = out
    return out


# ---- One shared way to ask a model (20-21 Dec lesson: the daily job kept cycling through models that were out of quota for
# hours, used up the next day's free allowance and made the VeriSign research run fail) --------------------------------------
_DEAD = set()


def _ask(prov, model, text):
    """Ask once; a model that answers 429 (out of quota, after research.ask's own waits) or 400 is skipped for the rest of this
    run. When every model is out, _out_of_time() turns true, so every loop stops asking and saves the clean parts so far."""
    import research, models
    spec = f"{prov}:{model}"
    if spec in _DEAD:
        raise RuntimeError("skipped: out of quota earlier in this run")
    try:
        out = research.parse_json(research.ask(prov, model, text))
    except Exception as e:
        if re.search(r"\b(429|400|402)\b|Too Many Requests|Bad Request|Payment Required", str(e)):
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


def problems(text, verdict, working, max_words=70, sentences=(2, 4), max_numbers=3):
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
    new = sorted(n for n in numbers(t) - allowed(working) if n not in {"1", "2", "3", "10", "20", "50", "100"})
    if new:
        errs.append(f"numbers not in the full working: {new}")
    if re.search(r"[\"“”]", t):
        errs.append("quotation marks (no quotes in plain words)")
    words = len(t.split())
    n_sent = len(re.findall(r"[.!?](\s|$)", t))
    if words > max_words or not sentences[0] <= n_sent <= sentences[1]:
        errs.append(f"{words} words, {n_sent} sentences (want {sentences[0]}-{sentences[1]} sentences, at most {max_words} words)")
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
        errs += [f"long {i}: {e}" for e in label_problems(both)]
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

# House rules shared by every write-up prompt (owner, 19 Dec: "ensure each AI's prompt is exhaustive and comprehensive, i dont want
# it breaking down sometime in future"). They cover the cases that come up across sectors and kinds of company, so no prompt
# depends on the company in hand.
HOUSE_RULES = """House rules (they apply to every company, sector and filing type):
- Facts: use only what the text below says. No outside knowledge, nothing after the judging date, no forecasts of the share
  price, and no advice to buy, sell or hold. If the text does not support a point, leave the point out; never pad or guess.
- Numbers: copy them from the text, rounded the usual way. Ratios become percentages with one decimal (0.3873 is 38.7%,
  -0.0261 is -2.6%); money in words with one decimal ($1,207,700,000 is $1.2 billion; $850,400,000 is $850.4 million); cover and
  multiples as "14.6 times"; periods as "1.5 years". Say what a negative number means ("fell 2.6%"). Dates as "November 30, 2030".
  Never more decimals than the original, and no number the text does not contain.
- Measures that could not be worked out (negative equity after buybacks, negative invested capital, too few years, no
  competitors in the same size band) are explained in a few plain words, with the measure used instead. They are never a fault
  unless the text says so.
- Missing evidence: say plainly what was not found in the filings, and that its absence decided the point if it did.
- Disputed figures: say the figure is disputed, by whom, and who decides.
- Documents by their plain names: "the annual report" (10-K, 20-F, 40-F, annual information form), "the quarterly report"
  (10-Q), "the proxy statement" (DEF 14A, management circular), "an insider trading report" (Form 4), "the company's website".
  Sections by what they are: "the risk section", "management's discussion", "the business section", "the financial statements".
- Kinds of company: a bank, insurer, miner, royalty company, property trust, utility, start-up or foreign filer is described in
  its own terms (deposits and loans, reserves and claims, ounces and mine life, royalties, rents, regulated returns, cash runway,
  IFRS accounts); a short history (3 years or more is enough) is stated as the number of years available.
- Explain any finance term or abbreviation once, in a few words, the first time it appears (EMEA is Europe, the Middle East
  and Africa; owner earnings are the cash the owners could take out each year).
- Quotes from a filing: 12 words or fewer, in quotation marks, only when the exact words matter.
- Write about the company in the third person. Never "you" or "your". No exclamation marks, hype, or words like guaranteed.
- Return exactly the JSON asked for, with every key present, and nothing before or after it.
"""


def prompt_for(name, tests, summaries):
    parts = "\n\n".join(f"[{t['key']}] {t['name']}: the verdict was {t['result'].upper()}.\nFull working:\n{t['reasoning']}"
                          + (f"\nNot found in the filings: {'; '.join(t['missing'])}" if t.get("missing") else "") for t in tests)
    return f"""You write for The Random Investor, a public experiment that judges companies by Warren Buffett's and Charlie Munger's tests.
Below is an AI researcher's full working on {name}. The verdicts are final; do not change them.

Retell each test for a curious reader who has never read an annual report, the way Buffett and Munger wrote their letters:
- Open with the verdict word ("Pass." or "Fail.") and the single main reason, in one short sentence.
- Then one or two more short sentences, at most. Under 70 words in all. No sentence over 25 words.
- Pick the one or two facts that decide it. At most three numbers. Leave the rest to the full working.
- Use everyday words instead of finance words. If one term is unavoidable, explain it once, briefly. Never stack explanations.
- End with dry wit or a homespun comparison where it fits (a toll bridge, a leaky boat, a corner shop), aimed at the situation, never at people. Wit never replaces the reason.
- Use only facts and numbers from the full working. Add no new numbers.
- Labels such as "the Company", "Peer 3", "Competitor 2", "Insider 4" or "Name J" stand for real names: copy them exactly as
  written (they are swapped for the real names before anyone reads it); never invent a label of your own.
- Plain text only: no markdown, no asterisks, underscores, backticks or # marks.

{HOUSE_RULES}
- No step numbers, form or item numbers, method codes, field names, quotation marks, exclamation marks or hype words. Write about the company in the third person, by name or as "the company". Never address the reader. Keep it friendly and fun: gentle wit about the business, never mocking, insulting or threatening anyone.

A good example (fictional): "Fail. The company keeps printing new shares to pay its bills, and the count rose 160% in one year. Each owner's slice of the pie keeps getting thinner. Buffett liked managers who treat shares like family silver, not loose change."

For each test also write a "tag": 3 or 4 sharp, witty words that sum up why it passed or failed, the way Buffett would quip in a letter, shown next to the test's heading. Examples of the tone (fictional): "Printing shares, not profits." "A toll bridge, untaxed." "Debt wearing a tuxedo." "Too hard pile." No numbers, no jargon, no names of people.

For each test also write "long": the long version for a reader who wants more, as 3 to 5 bullets.
Each bullet is an object {{"point": "2 to 5 words, shown in bold", "detail": "one full plain sentence, 10 to 25 words"}}.
Write it as Buffett or Munger would explain it across the kitchen table: what the facts mean for an owner of the business,
not a list of what was or wasn't computed. Most important first. Each bullet says something new; never repeat a fact,
and never repeat the short version's joke. Make the last bullet the one a reader remembers: a dry, homespun line tied to
this company's facts. A short quote from the filing (12 words or fewer, in quotation marks) is fine when it says it best.
The full working above is the researcher's private notes. The reader must never see how it was made: never mention a
script, an evidence pack, a protocol, sections, fields, data names written_like_this, JSON, brackets, true/false, the AI,
the model or the researcher. Never write the verdict words (pass, fail) in the bullets; the verdict is already shown.
No stubs like "Neither exists." or "Growth cannot be computed." Say instead what the gap means, e.g. "With only two
years of red ink to go on, there is no earning power to put a price on."
No method codes (B1, Method B), step numbers, item or form numbers, or long quotes.

For each test that lists "Not found in the filings", also write "gaps": the same gaps as a list of short plain phrases
(2 to 6 words each, at most 5), the way a visitor would say them: "Sales history", "How rivals price", "What insiders bought".
No codes, form names, abbreviations like ROE, or the word data. Leave a test out of "gaps" if it lists nothing.

Also write "summary" for the whole company as an object, same rules:
  "headline": one short sentence with the overall verdict and the main reason;
  "points": 3 or 4 bullet points, each one short sentence (under 20 words) on one deciding fact;
  "closer": one witty line in Buffett's spirit that a reader could repeat to a friend.

Return JSON only: {{"tests": {{"understand": "...", "moat": "...", "economics": "...", "management": "...", "balance": "...", "predict": "...", "valuation": "..."}}, "tags": {{"understand": "...", "moat": "...", "economics": "...", "management": "...", "balance": "...", "predict": "...", "valuation": "..."}}, "long": {{"understand": [{{"point": "...", "detail": "..."}}], "moat": [...], "economics": [...], "management": [...], "balance": [...], "predict": [...], "valuation": [...]}}, "gaps": {{"moat": ["...", "..."], ...}}, "summary": {{"headline": "...", "points": ["...", "..."], "closer": "..."}}}}

{parts}

Overall commentary from the runs:
{chr(10).join(summaries)}
"""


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
    prompt = prompt_for(name, tests, summaries)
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
        se = [f"headline: {e}" for e in problems(head + " It stands.", overall, working_all, max_words=35, sentences=(2, 2), max_numbers=2)]
        if not 3 <= len(pts) <= 4:
            se.append(f"{len(pts)} points (want 3 or 4)")
        for i, x in enumerate(pts):
            se += [f"point {i + 1}: {e}" for e in problems("Fail. " + x, "fail", working_all, max_words=24, sentences=(2, 2), max_numbers=2)]
        se += [f"closer: {e}" for e in problems(overall.capitalize() + ". " + closer, overall, working_all, max_words=26, sentences=(2, 2), max_numbers=1)]
        summ = dict(headline=head, points=pts, closer=closer)
        return got, errs, tags, summ, se, longs, gaps

    for spec in ([] if done() else models.choose()["chain"]):
        if _out_of_time():
            print("  time budget spent; saving what is clean", flush=True)
            break
        prov, model = spec.split(":", 1)
        ask_text = prompt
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
            ask_text = prompt + "\n\nYour previous answer broke these rules; rewrite the whole JSON and fix them:\n" + "\n".join(fixes)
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
    json.dump(dict(source=os.path.relpath(path, ROOT), model=used, written=time.strftime("%Y-%m-%dT%H:%MZ", time.gmtime()),
                   note="Plain-words retelling of the AI's full working (house style). The verdicts are the research file's.", **best),
              open(out_path, "w"), indent=1, ensure_ascii=False)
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


# ---------------------------------------------------------------- each bot's own write-up (owner, 19 Dec 2026)
# Every bot gets the full layout under every heading: its verdict in plain words, a thorough long version that walks
# through every step, figure and factor it weighed, what the filings didn't show, and numbered sources with pages.
BOT_NAMES = {"buffett": "Warren Bot", "munger": "Munger Bot", "mechanical": "Abacus Bot", "review": "Review Bot"}
BOT_VIEW = {"buffett": "thinks and writes like Warren Buffett: a buyer of the whole business for decades, owner earnings over reported profit, "
                       "the moat and pricing power, honest able managers, plain homespun words and gentle wit (a toll bridge, a corner shop)",
            "munger": "thinks and writes like Charlie Munger: invert first and ask what could kill it, incentives and human misjudgment, "
                      "accounting scepticism, several mental models at once, yes / no / too hard, blunt and dry",
            "mechanical": "is purely mechanical, a God's-eye ledger: the numbers, the rules and the peer comparisons, step by step, "
                          "base rates and expected value, no story and no adjectives",
            "review": "checks the other three bots against the evidence and the rules, and writes its own review of each heading"}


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
        return out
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
    return out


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
    return f"""You write for The Random Investor, a public experiment that judges companies by Warren Buffett's and Charlie Munger's tests.
Below is {BOT_NAMES[who]}'s full working on {name}. {BOT_NAMES[who]} {BOT_VIEW[who]}. Its calls are final; do not change them.

Keep {BOT_NAMES[who]}'s own way of thinking: its order of importance, what it presses on hardest and its voice. Thoroughness is
the floor for every bot; the thinking style is what makes each one different.
For each heading write, in {BOT_NAMES[who]}'s voice but in the third person about the company:
"tests": the short version. Open with the verdict word ("Pass." or "Fail.") and the main reason, then one to three more short sentences.
  Under 90 words, no sentence over 25 words, at most four numbers.
"long": the long version, THOROUGH and COMPLETE, as 6 to 14 bullets. Cover every point the working weighs, in order of importance:
  each test step it answered, every figure it compared with competitors (the company's value against the peer median or top quarter,
  and what that means for an owner), every qualitative factor it read (the business model, customers, competitors and market share,
  contracts, risks, management's record, pay, insiders, debt maturities, and whatever matters for this kind of business), and any
  fallback it used when a measure could not be worked out. Each bullet is {{"point": "2 to 6 words, shown in bold", "detail": "one full
  plain sentence of 10 to 40 words"}}. Use the working's own numbers; add none. A short quote from the filing (12 words or fewer, in
  quotation marks) is fine. The last bullet is the one a reader remembers: a dry, homespun line tied to this company's facts.
"gaps": for each heading that lists "Not found in the filings", the same gaps as short plain phrases (2 to 6 words, at most 5).

Labels such as "the Company", "Peer 3", "Competitor 2", "Insider 4" or "Name J" stand for real names: copy them exactly as
written (they are swapped for the real names before anyone reads it); never invent a label of your own. Plain text only: no
markdown, no asterisks, underscores, backticks or # marks (the page sets the point in bold itself).
Plain words for a reader who has never read an annual report: explain any finance term once, briefly. Write about the company in
the third person; never "you" or "your". Round figures the usual way (38.7% for 0.3873, 1.5 years for 1.5414). Every point is
2 to 6 words. No words like guaranteed, certain or sure thing. The reader must never see how
the working was made: never mention a script, a pack, a protocol, sections, steps by number, item or form numbers, method codes,
field names written_like_this, JSON, brackets, true/false, the AI, the model, the researcher or the bot's own name. Never write the
verdict words (pass, fail) in the bullets. No exclamation marks or hype words.

{HOUSE_RULES}
Return JSON only: {{"tests": {{"<key>": "..."}}, "long": {{"<key>": [{{"point": "...", "detail": "..."}}]}}, "gaps": {{"<key>": ["..."]}}}}
using the keys in square brackets below.

{parts}
"""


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


def write_bots(path, name=None, keep=True):
    """One plain file per bot: research/<id>/<date>-<kind>-plain-<lens|review>.json.
    Each heading is asked on its own (a short prompt the free models answer far more reliably than all seven at once),
    on every model in the chain, for TRI_BOT_ROUNDS rounds, until its short and long versions both pass the checks
    (owner, 19 Dec: "some boxes are missing the long version"). A long version whose only faults are length or rhythm is
    kept if nothing cleaner comes; the page shows the bot's full working only if no model wrote one at all."""
    import research, models
    try:
        need = bots_needed(path)
    except (OSError, ValueError):
        return
    maps = readers_map(path, name)
    chain = models.choose()["chain"]
    rounds = int(os.environ.get("TRI_BOT_ROUNDS", "3"))
    for who in need:
        tests = bot_tests(path, who)
        if not tests:
            continue
        out_path = bot_file(path, who)
        best = dict(tests={}, long={}, gaps={})
        used_by = set()
        if keep and os.path.exists(out_path):
            old = json.load(open(out_path, encoding="utf-8"))
            best = dict(tests=dict(old.get("tests") or {}), long=dict(old.get("long") or {}), gaps=dict(old.get("gaps") or {}))
            used_by |= {m.strip() for m in str(old.get("model", "")).split(",") if m.strip()}
        near = {}
        # First all of this bot's headings in one request (one answer usually covers them all); then each heading that is
        # still missing or failed a check is asked on its own (22 Dec: a company should cost a handful of requests, not dozens).
        for t in tests:
            t["reasoning"] = for_readers(t["reasoning"], maps)
        whole = bot_prompt(name or "the company", who, tests)
        for spec in chain:
            if all(t["key"] in best["tests"] and t["key"] in best["long"] for t in tests) or _out_of_time():
                break
            prov, model = spec.split(":", 1)
            try:
                time.sleep(float(os.environ.get("TRI_PAUSE", "4")))
                out = for_readers(_ask(prov, model, whole), maps)
            except Exception as e:
                print(f"  {BOT_NAMES[who]} all headings {spec}: {e}", flush=True); continue
            for t in tests:
                k = t["key"]
                if k not in best["tests"]:
                    txt = str(_part(out, "tests", k, len(tests)) or "").strip()
                    if not problems(txt, t["result"], t["reasoning"], max_words=90, sentences=(2, 5), max_numbers=4):
                        best["tests"][k] = txt; used_by.add(spec)
                if k not in best["long"]:
                    lv = _part(out, "long", k, len(tests))
                    e = long_problems(lv, t["reasoning"], lo=6, hi=14, dmax=40)
                    if not e:
                        best["long"][k] = [{"point": str(x["point"]).strip(), "detail": str(x["detail"]).strip()} for x in lv]; used_by.add(spec)
                    elif near_miss(lv, e):
                        near[k] = (len(e), [{"point": str(x["point"]).strip(), "detail": str(x["detail"]).strip()} for x in lv], spec)
                if t.get("missing") and k not in best["gaps"]:
                    gv = _part(out, "gaps", k, len(tests))
                    if not gap_problems(gv, len(t["missing"])):
                        best["gaps"][k] = [str(g).strip() for g in gv]
            print(f"  {BOT_NAMES[who]} all headings {spec}: {sum(t['key'] in best['long'] for t in tests)} of {len(tests)} long versions clean", flush=True)
            break                                    # one answer is enough here; the rest is fixed heading by heading
        for t in tests:
            k = t["key"]
            if k in best["tests"] and k in best["long"]:
                continue
            prompt = bot_prompt(name or "the company", who, [t])
            have = lambda: k in best["tests"] and k in best["long"]
            for rnd in range(rounds):
                for spec in chain:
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
                        ask_text = prompt + "\n\nYour previous answer broke these rules; rewrite the whole JSON and fix them:\n" + \
                            "\n".join(f"{part}: {'; '.join(e)}" for part, e in errs.items())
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
        json.dump(dict(source=os.path.relpath(path, ROOT), bot=BOT_NAMES[who], role=who, model=", ".join(sorted(used_by)),
                       written=time.strftime("%Y-%m-%dT%H:%MZ", time.gmtime()),
                       note=f"Plain-words retelling of {BOT_NAMES[who]}'s own working (house style). The calls are the research file's.", **best),
                  open(out_path, "w"), indent=1, ensure_ascii=False)
        print(f"wrote {os.path.relpath(out_path, ROOT)} ({len(best['tests'])} short, {len(best['long'])} long of {len(tests)})", flush=True)


# ---- The format pass (owner, 19 Dec: "the output must be for a lay person end user ... one separate AI format pass of every
# output before its posted"; "keep in mind the style for each including thinking, analysis and output") ----------------------
# Every text the page would otherwise show as written (the Review Bot's own review, each question it asked and the answer it
# got, a bot's working while its long version is missing) gets a second AI pass that turns it into a short lead line and
# bullet points for a lay reader, in that bot's own voice. It never changes a call or adds a fact or a number. If no model
# writes a clean one, lay_format() does a plainer job by rule, so a raw block never reaches the page.
FMT_VIEW = dict(BOT_VIEW, answer="is the three research bots answering the Review Bot's question: direct, factual, to the point",
                question="is the Review Bot asking the research bots a pointed question about their evidence")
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


def lay_words(text):
    """The machinery words of a text swapped for plain ones (see lay_format); used for short lines too, such as the gaps."""
    t = re.sub(r"\s+", " ", str(text or "")).strip()
    if not t:
        return t
    t = t.replace("**", "").replace("__", "").replace("`", "")
    t = re.sub(r"\b(?:8-K )?Item 4\.02(?: restatement)?\b", "restatement notice", t)
    t = re.sub(r"\bstep-\d+ ", "", t)
    t = re.sub(r"\bItem (\d+[A-Ca-c]?)(?:\.\d+)?\b", lambda m: ITEM_WORDS.get(m.group(1).lower(), "the annual report"), t)
    t = re.sub(r"\b([A-C])([1-9])\b", lambda m: "the " + ["first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth"][int(m.group(2)) - 1] + " answer", t)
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
    t = re.sub(r"\b(?:the )?(?:evidence )?pack\b", "the figures", t)
    t = re.sub(r"\brubric's\b", "rules'", t)
    t = re.sub(r"\brubric\b", "rules", t)
    t = re.sub(r"\b(all three|the three|three|the) runs\b", lambda m: m.group(1) + " bots", t)
    t = re.sub(r"\bresearchers\b", "research bots", t)
    t = re.sub(r"\bthe reviewer\b", "the Review Bot", t)
    t = re.sub(r"\b(?:XBRL|SIC|CIK)\b ?", "", t)
    t = re.sub(r"\b([a-z]+)_([a-z_]+)\b", lambda m: (m.group(1) + " " + m.group(2)).replace("_", " "), t)
    def pct(m):
        x = float(m.group(0))
        return f"{x * 100:.1f}%".replace(".0%", "%")
    t = re.sub(r"(?<![\d.$,])-?0\.\d{3,}(?![\d%])", pct, t)
    t = re.sub(r"(\d+\.\d)\d+%", r"\1%", t)
    t = re.sub(r"(?<![\d.$,])(\d+\.\d{3,})(?![\d%])", lambda m: f"{float(m.group(1)):.2f}", t)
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
    return t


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
    parts = "\n\n".join(f"[{i}] by {BOT_NAMES.get(x['who'], 'the research bots' if x['who'] == 'answer' else 'Review Bot')}, "
                         f"who {FMT_VIEW[x['who']]}. On the {x['heading']} heading:\n{x['text']}" for i, x in enumerate(items))
    return f"""You are the format editor of The Random Investor, a public experiment that judges companies by Warren Buffett's and Charlie Munger's tests.
Each text below was written by one of its bots about {name}. Readers are lay people who have never read an annual report.
Rewrite each text so such a reader can follow it at a glance, WITHOUT changing what it says:
- "lead": one or two short sentences (6 to 40 words) that say the bottom line.
- "points": the rest as 2 to 10 bullets, in the original's order of importance. Each is {{"point": "1 to 6 words, shown in bold",
  "detail": "one plain sentence of 5 to 45 words"}}. Keep every fact, figure and reason that matters; drop nothing important.
- Keep the author's own voice and way of thinking: a Buffett-like bot stays homespun and owner-minded, a Munger-like bot stays
  blunt and inverts, the mechanical bot stays numbers-first with no adjectives, the Review Bot stays a careful checker.
- Replace the machinery with plain words: no step numbers, test numbers, item or form numbers, method codes, "rubric", "pack",
  "script", field names written_like_this, brackets or JSON. Say "the risk section of the annual report", not "Item 1A".
- Write ratios as percentages, rounded the usual way (-0.0261 is -2.6%; 85.54% is 85.5%). Add no number that is not in the text.
- Labels such as "the Company", "Peer 3", "Insider 4" or "Name J" stand for real names: copy them exactly as written.
- Plain text only: no markdown, asterisks, underscores, backticks or # marks. Never "you" or "your".

{HOUSE_RULES}
Return JSON only: {{"items": {{"<n>": {{"lead": "...", "points": [{{"point": "...", "detail": "..."}}]}}}}}} using the numbers in square brackets.

{parts}
"""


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
    import research, models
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
    chain = models.choose()["chain"]
    rounds = int(os.environ.get("TRI_BOT_ROUNDS", "3"))
    size = int(os.environ.get("TRI_FORMAT_BATCH", "8"))
    for b0 in range(0, len(todo), size):
        batch = todo[b0:b0 + size]
        prompt = fmt_prompt(name or "the company", batch)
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
                    ask_text = prompt + "\n\nYour previous answer broke these rules; rewrite the whole JSON and fix them:\n" + \
                        "\n".join(f"[{i}]: {'; '.join(e)}" for i, e in errs.items())
            if all(x["key"] in store for x in batch):
                break
    json.dump(dict(source=os.path.relpath(path, ROOT), written=time.strftime("%Y-%m-%dT%H:%MZ", time.gmtime()),
                   note="Format pass: each raw text rewritten for a lay reader in its bot's voice (lead + bullets). Keys are sha256[:16] of the raw text.",
                   blocks=store), open(out_path, "w"), indent=1, ensure_ascii=False)
    print(f"wrote {os.path.relpath(out_path, ROOT)} ({len([x for x in items if x['key'] in store])} of {len(items)} texts formatted by AI; the rest by rule)", flush=True)


def missing(redo=False):
    """Research files of recorded verdicts whose plain-words file is missing or incomplete."""
    out = []
    for f in sorted(glob.glob(os.path.join(ROOT, "research", "CIK*", "*-*.json"))):
        if re.search(r"-(pack|pack-blinded|plain|plain-[\w-]+)\.json$", f):
            continue
        if redo or incomplete(f) or bots_incomplete(f) or format_incomplete(f):   # a partial file (a busy day for the models) is filled in, never left half done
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("path", nargs="?")
    ap.add_argument("--name")
    ap.add_argument("--missing", action="store_true")
    ap.add_argument("--id", help="with --missing: only this company")
    ap.add_argument("--redo", action="store_true", help="with --missing: rewrite even where plain words exist")
    ap.add_argument("--sources-only", action="store_true", help="refresh only the filing links and page numbers; the words stay")
    a = ap.parse_args()
    paths = [p for p in missing(a.redo or a.sources_only) if not a.id or os.path.basename(os.path.dirname(p)) == a.id] if a.missing else [os.path.abspath(a.path)]
    for p in paths:
        if a.sources_only:
            out = re.sub(r"\.json$", "-plain.json", p)
            if os.path.exists(out):
                d = json.load(open(out)); d["sources"] = sources(p)
                json.dump(d, open(out, "w"), indent=1, ensure_ascii=False); print("sources refreshed:", os.path.relpath(out, ROOT))
            continue
        write(p, a.name or company_name(p), keep=not a.redo)
        write_bots(p, a.name or company_name(p), keep=not a.redo)
        format_pass(p, a.name or company_name(p), keep=not a.redo)   # last: it formats whatever is still raw after the write-ups


if __name__ == "__main__":
    main()
