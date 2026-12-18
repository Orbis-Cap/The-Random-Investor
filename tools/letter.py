#!/usr/bin/env python3
"""Draft the annual letter (TODO: annual shareholder-style letter).
The script writes every number; the owner writes the words. The draft is saved as
letters/YYYY.md with DRAFT at the top and placeholders where judgement goes.
When finished, remove DRAFT, then record:  tri.py add letter '{"year": YYYY, "file": "letters/YYYY.md"}'
  python3 tools/letter.py 2027 [--sample]
"""
import glob, json, os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def pct(x):
    return "n/a" if x is None else f"{x * 100:+.1f}%"


def main():
    year = sys.argv[1]
    d = json.load(open(os.path.join(ROOT, "site", "data", "site.json")))
    # Older years live in site/data/years/YYYY.json (tri.py split_years): fold them back in for the letter
    for f in sorted(glob.glob(os.path.join(ROOT, "site", "data", "years", "*.json"))):
        y = json.load(open(f))
        full = {p["id"]: p for p in y["picks"]}
        d["picks"] = [full.get(p["id"], p) if p.get("stub") else p for p in d["picks"]]
        for k in ("random", "wc"):
            d["portfolios"][k]["positions"] += y["positions"][k]
    R, W, S = d["portfolios"]["random"], d["portfolios"]["wc"], d["stats"]
    drawn = [p for p in d["picks"] if p["date"].startswith(year)]
    passed = [p for p in drawn if p["decision"] == "pass"]
    exits = [(k, x) for k in ("random", "wc") for x in d["portfolios"][k]["positions"] if x["exit"] and x["exit"]["date"].startswith(year)]
    jvc = (W["ret"] or 0) - (R["ret"] or 0)
    lines = [
        f"DRAFT (numbers by script, words by me; delete this line when done)",
        "",
        f"# Letter for {year}",
        "",
        "## The scoreboard",
        "",
        f"- Random Portfolio: {pct(R['ret'])} on ${R['deposits']:,.0f} put in. The S&P 500, same dollars and dates: {pct(R['bret'])}. Equal-weight S&P: {pct(R['rret'])}.",
        f"- Warren–Charlie Portfolio: {pct(W['ret'])} on ${W['deposits']:,.0f}. The S&P 500, same dollars and dates: {pct(W['bret'])}.",
        f"- Judgment vs Chance: {jvc * 100:+.1f} points.",
        f"- Cash at year end: Random ${R['cash']:,.2f}, Warren–Charlie ${W['cash']:,.2f}.",
        f"- Costs paid: Random ${R['totals']['fees']:,.2f}, Warren–Charlie ${W['totals']['fees']:,.2f}. Dividends received: ${R['totals']['dividends'] + W['totals']['dividends']:,.2f}.",
        "",
        "## What chance handed me",
        "",
        f"- {len(drawn)} companies drawn in {year}; {len(passed)} passed all seven tests: " + (", ".join(p["ticker"] for p in passed) or "none") + ".",
        f"- Owner overrides of the AI verdict, all years: {S['overrides']} of {S['decisions']}.",
        "",
        "[One paragraph per Pass: why it passed, in plain words. Verdict first.]",
        "",
        "## Sales and mistakes",
        "",
    ] + [f"- {x['ticker']} left the {'Random' if k == 'random' else 'Warren–Charlie'} Portfolio on {x['exit']['date']} ({x['exit']['rule']}), return {pct(x['ret'])}." for k, x in exits] + [
        "",
        "[What I got wrong, and what it cost. No euphemisms.]",
        "",
        "## The ones that got away",
        "",
    ] + [f"- {g['ticker']}: rejected on {', '.join(g['failed'])}, then {pct(g['ret'])} against the S&P's {pct(g['bret'])}." for g in S["got_away"]] + [
        "",
        "## Looking ahead",
        "",
        "[Short. No forecasts of the market; nobody knows.]",
        "",
    ]
    path = os.path.join(ROOT, "letters", "sample" if d["meta"]["sample"] else "", f"{year}.md")
    if os.path.exists(path):
        sys.exit(f"{path} exists; not overwriting a letter.")
    open(path, "w", encoding="utf-8").write("\n".join(lines))
    print("draft written:", path)


if __name__ == "__main__":
    main()
