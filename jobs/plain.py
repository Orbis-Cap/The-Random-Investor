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


def problems(text, verdict, working, max_words=110, sentences=(2, 5)):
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
- Open with the verdict word ("Pass." or "Fail.") and the main reason in one short sentence.
- Then one to three more short sentences. Explain any term the first time in a few plain words (for example: a restatement is when a company has to correct accounts it already published; dilution is when new shares shrink each owner's slice).
- Add dry wit or a homespun comparison where it fits (a toll bridge, a leaky boat, a corner shop): aimed at the situation, never at people. One at most per test. Wit never replaces the reason.
- Use only facts and numbers from the full working. Add no new numbers. Round nothing differently.
- No step numbers, form or item numbers, method codes, field names, quotation marks, exclamation marks or hype words. Write about the company in the third person by name or as "the company". Never address the reader.
- 2 to 5 sentences and under 110 words per test.

For each test also write a "tag": 3 or 4 sharp, witty words that sum up why it passed or failed, the way Buffett would quip in a letter, shown next to the test's heading. Examples of the tone (fictional): "Printing shares, not profits." "A toll bridge, untaxed." "Debt wearing a tuxedo." "Too hard pile." No numbers, no jargon, no names of people.

Also write "summary": the overall verdict for {name} in 3 to 5 plain sentences, same rules.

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
    for spec in models.choose()["chain"]:
        prov, model = spec.split(":", 1)
        try:
            time.sleep(float(os.environ.get("TRI_PAUSE", "4")))
            out = research.parse_json(research.ask(prov, model, prompt))
        except Exception as e:
            print(f"  {spec}: {e}", flush=True); continue
        got, errs, tags = {}, {}, {}
        for t in tests:
            tg = str((out.get("tags") or {}).get(t["key"], "")).strip()
            if tg and not tag_problems(tg):
                tags[t["key"]] = tg
            txt = str((out.get("tests") or {}).get(t["key"], "")).strip()
            e = problems(txt, t["result"], t["reasoning"])
            (errs.__setitem__(t["key"], e) if e else got.__setitem__(t["key"], txt))
        summ = str(out.get("summary", "")).strip()
        overall = "fail" if any(t["result"] == "fail" for t in tests) else "pass"
        se = problems(summ, overall, working_all, max_words=160, sentences=(3, 6))
        actual = research.LAST_MODEL.pop("openrouter", model) if prov == "openrouter" else model
        print(f"  {prov}:{actual}: {len(got)} of {len(tests)} tests clean" + (f"; summary: {se}" if se else ""), flush=True)
        for k, e in errs.items():
            print(f"    {k}: {e}", flush=True)
        if best is None or len(got) > len(best["tests"]):
            best, used = dict(tests=got, tags={k: v for k, v in tags.items() if k in got}, summary=summ if not se else ""), f"{prov}:{actual}"
        if len(got) == len(tests) and len(tags) == len(tests) and not se:
            break
    if not best or not best["tests"]:
        print(f"{path}: no clean plain words from any model; the site shows the full working"); return False
    out_path = re.sub(r"\.json$", "-plain.json", path)
    json.dump(dict(source=os.path.relpath(path, ROOT), model=used, written=time.strftime("%Y-%m-%dT%H:%MZ", time.gmtime()),
                   note="Plain-words retelling of the AI's full working (house style). The verdicts are the research file's.", **best),
              open(out_path, "w"), indent=1, ensure_ascii=False)
    print(f"wrote {os.path.relpath(out_path, ROOT)} ({len(best['tests'])} of {len(tests)} tests)")
    return True


def missing():
    """Research files of recorded verdicts that have no plain-words file yet."""
    out = []
    for f in sorted(glob.glob(os.path.join(ROOT, "research", "CIK*", "*-*.json"))):
        if re.search(r"-(pack|pack-blinded|plain)\.json$", f):
            continue
        if not os.path.exists(re.sub(r"\.json$", "-plain.json", f)):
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
    a = ap.parse_args()
    paths = [p for p in missing() if not a.id or os.path.basename(os.path.dirname(p)) == a.id] if a.missing else [os.path.abspath(a.path)]
    for p in paths:
        write(p, a.name or company_name(p))


if __name__ == "__main__":
    main()
