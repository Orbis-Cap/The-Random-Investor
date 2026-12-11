#!/usr/bin/env python3
"""House-style checker (RESEARCH-PROTOCOL 0d, TODO 4.19).
Checks site copy, letters and research output for the rules a script can check:
  - one-liners under 20 words
  - no hype words; no hedging filler
  - site copy never addresses the visitor ("you", "your") or narrates the UI ("click here")
  - every quotation in research has a source (a doc/location next to it)
  - Warren–Charlie rules are "their rules", never "my rules"
Wit can't be checked by a script; the owner judges that. Exit code 1 on any error.
  python3 tools/style.py            (checks site/index.html, letters/, research/**/*.json)
"""
import glob, html, json, os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HYPE = r"\b(game[- ]changer|revolutionary|skyrocket\w*|to the moon|massive upside|can't lose|guaranteed|no[- ]brainer|explosive growth|unstoppable|once[- ]in[- ]a[- ]lifetime|incredible|amazing|huge win|crush(?:ing|ed)? it)\b"
FILLER = r"\b(it is important to note|it's worth noting|in today's fast-paced|delve into|navigate the landscape|robust synergies|leverage synergies)\b"
VISITOR = r"\b(you|your|you're|yourself)\b"
UI = r"\b(click here|scroll down to|tap here)\b"
IMPERATIVE_HEAD = r"<h[1-4][^>]*>\s*(Check|See|Read|Click|Tap|Try|Join|Learn|Discover|Find|Explore|Start|Get|Watch|Follow|Subscribe|Sign up)\b[^<]*"
MINE = r"\b(my|our) (seven )?(rules|tests|exit rules|criteria)\b"


def text_of_html(path):
    s = open(path, encoding="utf-8").read()
    s = re.sub(r"<(script|style)\b.*?</\1>", " ", s, flags=re.S)
    s = re.sub(r"<[^>]+>", " ", s)
    s = re.sub(r"“[^”]*”|\"[^\"]*\"", " ", html.unescape(s))   # quoted words are Buffett's, not site copy
    return s


def check_text(name, s, errs, visitor=True):
    for pat, why in ((HYPE, "hype word"), (FILLER, "filler phrase"), (UI, "UI narration"), (MINE, "W–C rules are theirs, not mine")):
        for m in re.finditer(pat, s, re.I):
            errs.append(f"{name}: {why}: “{m.group(0)}”")
    if visitor:
        for m in re.finditer(VISITOR, s, re.I):
            ctx = s[max(0, m.start() - 30): m.end() + 30].replace("\n", " ")
            errs.append(f"{name}: addresses the visitor: …{ctx.strip()}…")


def main():
    errs = []
    for page in ("index.html", "verify.html", "tribute.html"):   # every public page (the owner desk is private)
        path = os.path.join(ROOT, "site", page)
        check_text(f"site/{page}", text_of_html(path), errs)
        for m in re.finditer(IMPERATIVE_HEAD, open(path, encoding="utf-8").read()):
            errs.append(f"site/{page}: heading tells the visitor what to do: “{re.sub(r'<[^>]+>', '', m.group(0)).strip()}”")
    # text the site writes from JavaScript (template and string literals)
    js = open(os.path.join(ROOT, "site", "js", "app.js"), encoding="utf-8").read()
    lits = " ".join(re.findall(r"`([^`]*)`|\"([^\"\n]*)\"", js) and [a or b for a, b in re.findall(r"`([^`]*)`|\"([^\"\n]*)\"", js)])
    check_text("site/js/app.js", re.sub(r"\$\{[^}]*\}|<[^>]+>", " ", lits), errs)
    for f in glob.glob(os.path.join(ROOT, "letters", "*.md")):
        check_text(os.path.relpath(f, ROOT), re.sub(r"“[^”]*”", " ", open(f, encoding="utf-8").read()), errs)
    for f in glob.glob(os.path.join(ROOT, "research", "*", "*-entry.json")) + glob.glob(os.path.join(ROOT, "research", "*", "*-review.json")):
        rec = json.load(open(f))
        for t in rec.get("combined", {}).get("tests", []):
            name = f"{os.path.relpath(f, ROOT)} test {t.get('id')}"
            ol = t.get("one_liner", "")
            if not ol or len(ol.split()) >= 20:
                errs.append(f"{name}: one-liner must be under 20 words")
            check_text(name, ol + " " + t.get("reasoning", ""), errs, visitor=False)
            for q in re.findall(r"“([^”]{8,})”|\"([^\"]{8,})\"", t.get("reasoning", "")):
                quote = q[0] or q[1]
                if not any(quote[:30] in (e.get("quote") or "") for e in t.get("evidence", [])):
                    errs.append(f"{name}: quotation without a cited source: “{quote[:50]}”")
    for e in errs:
        print(e)
    print(f"style: {len(errs)} problem(s)")
    sys.exit(1 if errs else 0)


if __name__ == "__main__":
    main()
