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


def numbers(s):
    """Numbers as written, normalised: 1,850 -> 1850; 160% -> 160; $1.85B -> 1.85."""
    return {n.replace(",", "").rstrip(".") for n in re.findall(r"\d[\d,]*\.?\d*", s)}


def problems(text, verdict, working, max_words=70, sentences=(2, 4), max_numbers=3):
    errs = []
    t = (text or "").strip()
    if not t:
        return ["empty"]
    if not re.match(rf"^\W*{verdict}\b", t, re.I):
        errs.append(f"does not open with the verdict ({verdict.capitalize()})")
    for pat in JARGON:
        m = re.search(pat, t, re.I)
        if m:
            errs.append(f"jargon: {m.group(0)}")
    new = sorted(n for n in numbers(t) - numbers(working) if n not in {"1", "2", "3", "10", "20", "50", "100"})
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


def prompt_for(name, tests, summaries):
    parts = "\n\n".join(f"[{t['key']}] {t['name']}: the verdict was {t['result'].upper()}.\nFull working:\n{t['reasoning']}" for t in tests)
    return f"""You write for The Random Investor, a public experiment that judges companies by Warren Buffett's and Charlie Munger's tests.
Below is an AI researcher's full working on {name}. The verdicts are final; do not change them.

Retell each test for a curious reader who has never read an annual report, the way Buffett and Munger wrote their letters:
- Open with the verdict word ("Pass." or "Fail.") and the single main reason, in one short sentence.
- Then one or two more short sentences, at most. Under 70 words in all. No sentence over 25 words.
- Pick the one or two facts that decide it. At most three numbers. Leave the rest to the full working.
- Use everyday words instead of finance words. If one term is unavoidable, explain it once, briefly. Never stack explanations.
- End with dry wit or a homespun comparison where it fits (a toll bridge, a leaky boat, a corner shop), aimed at the situation, never at people. Wit never replaces the reason.
- Use only facts and numbers from the full working. Add no new numbers.
- No step numbers, form or item numbers, method codes, field names, quotation marks, exclamation marks or hype words. Write about the company in the third person, by name or as "the company". Never address the reader.

A good example (fictional): "Fail. The company keeps printing new shares to pay its bills, and the count rose 160% in one year. Each owner's slice of the pie keeps getting thinner. Buffett liked managers who treat shares like family silver, not loose change."

For each test also write a "tag": 3 or 4 sharp, witty words that sum up why it passed or failed, the way Buffett would quip in a letter, shown next to the test's heading. Examples of the tone (fictional): "Printing shares, not profits." "A toll bridge, untaxed." "Debt wearing a tuxedo." "Too hard pile." No numbers, no jargon, no names of people.

Also write "summary": the overall verdict for {name} in 3 to 5 short plain sentences, under 90 words, same rules, ending with a line a reader could repeat to a friend.

Return JSON only: {{"tests": {{"understand": "...", "moat": "...", "economics": "...", "management": "...", "balance": "...", "predict": "...", "valuation": "..."}}, "tags": {{"understand": "...", "moat": "...", "economics": "...", "management": "...", "balance": "...", "predict": "...", "valuation": "..."}}, "summary": "..."}}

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
        tests.append(dict(key=k, name=NAMES[int(t["id"]) - 1], result=t["result"], reasoning=t.get("reasoning", "") or ""))
    runs = r.get("runs") or ([r["run"]] if r.get("run") else [])
    summaries = [(run.get("overall") or {}).get("summary", "") for run in runs if (run.get("overall") or {}).get("summary")]
    return tests, summaries


def write(path, name=None):
    import research, models
    tests, summaries = load(path)
    if not tests:
        print(f"{path}: no tests; skipped"); return False
    name = name or "the company"
    prompt = prompt_for(name, tests, summaries)
    working_all = " ".join(t["reasoning"] for t in tests) + " " + " ".join(summaries)
    best, best_errs, used = None, None, None
    def score(out):
        got, errs, tags = {}, {}, {}
        for t in tests:
            txt = str((out.get("tests") or {}).get(t["key"], "")).strip()
            e = problems(txt, t["result"], t["reasoning"])
            (errs.__setitem__(t["key"], e) if e else got.__setitem__(t["key"], txt))
            tg = str((out.get("tags") or {}).get(t["key"], "")).strip()
            if tg and not tag_problems(tg):
                tags[t["key"]] = tg
        summ = str(out.get("summary", "")).strip()
        overall = "fail" if any(t["result"] == "fail" for t in tests) else "pass"
        se = problems(summ, overall, working_all, max_words=90, sentences=(3, 5), max_numbers=4)
        return got, errs, tags, summ, se

    for spec in models.choose()["chain"]:
        prov, model = spec.split(":", 1)
        ask_text = prompt
        for attempt in (1, 2):            # a second try on the same model is told exactly what to fix
            try:
                time.sleep(float(os.environ.get("TRI_PAUSE", "4")))
                out = research.parse_json(research.ask(prov, model, ask_text))
            except Exception as e:
                print(f"  {spec}: {e}", flush=True); break
            got, errs, tags, summ, se = score(out)
            actual = research.LAST_MODEL.pop("openrouter", model) if prov == "openrouter" else model
            print(f"  {prov}:{actual} try {attempt}: {len(got)} of {len(tests)} tests clean, {len(tags)} tags" + (f"; summary: {se}" if se else ""), flush=True)
            for k, e in errs.items():
                print(f"    {k}: {e}", flush=True)
            if best is None or len(got) + len(tags) > len(best["tests"]) + len(best["tags"]):
                best, used = dict(tests=got, tags={k: v for k, v in tags.items() if k in got}, summary=summ if not se else ""), f"{prov}:{actual}"
            if len(got) == len(tests) and len(tags) == len(tests) and not se:
                break
            fixes = [f"{k}: {'; '.join(e)}" for k, e in errs.items()] + ([f"summary: {'; '.join(se)}"] if se else []) + \
                    [f"{t['key']} tag: needs 3 or 4 witty words" for t in tests if t["key"] not in tags]
            ask_text = prompt + "\n\nYour previous answer broke these rules; rewrite the whole JSON and fix them:\n" + "\n".join(fixes)
        if best and len(best["tests"]) == len(tests) and len(best["tags"]) == len(tests) and best["summary"]:
            break
    if not best or not best["tests"]:
        print(f"{path}: no clean plain words from any model; the site shows the full working"); return False
    out_path = re.sub(r"\.json$", "-plain.json", path)
    json.dump(dict(source=os.path.relpath(path, ROOT), model=used, written=time.strftime("%Y-%m-%dT%H:%MZ", time.gmtime()),
                   note="Plain-words retelling of the AI's full working (house style). The verdicts are the research file's.", **best),
              open(out_path, "w"), indent=1, ensure_ascii=False)
    print(f"wrote {os.path.relpath(out_path, ROOT)} ({len(best['tests'])} of {len(tests)} tests)")
    return True


def missing(redo=False):
    """Research files of recorded verdicts that have no plain-words file yet."""
    out = []
    for f in sorted(glob.glob(os.path.join(ROOT, "research", "CIK*", "*-*.json"))):
        if re.search(r"-(pack|pack-blinded|plain)\.json$", f):
            continue
        if redo or not os.path.exists(re.sub(r"\.json$", "-plain.json", f)):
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
    a = ap.parse_args()
    paths = [p for p in missing(a.redo) if not a.id or os.path.basename(os.path.dirname(p)) == a.id] if a.missing else [os.path.abspath(a.path)]
    for p in paths:
        write(p, a.name or company_name(p))


if __name__ == "__main__":
    main()
