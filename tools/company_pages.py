"""One page per company, at /company/<ticker>, so a shared link shows the company's name and result, and a search
engine can list it. tri.py build writes them all from the record each time, so a new pick gets its page by itself.
They are made files, never committed: Vercel, the monthly copy and any local build make them again.

A company keeps its first address for good: the ticker it was drawn under. A later ticker gets a copy that names the
first address as the original. If another company already has the address, the SEC company number is added.
While the record is a test run, the pages ask search engines not to list them.
"""
import datetime as dt
import html
import os
import re
import shutil

from engine import usd
from ledger import RULE_WORDS

TESTS = [("understand", "Understandability"), ("moat", "Durable advantage"), ("economics", "Business economics"),
         ("management", "Management"), ("balance", "Balance sheet"), ("predict", "Predictability"), ("valuation", "Valuation")]
WORD = {"pass": "Pass", "fail": "Fail", "pending": "Not decided yet"}
ABOUT = ("The Random Investor: chance picks one U.S.-listed company at a time, AI does the research, and I decide whether it "
         "also earns a place in the Warren–Charlie Portfolio. Virtual money only; nothing here is investment advice. "
         "Not affiliated with or endorsed by Warren Buffett, Charlie Munger or Berkshire Hathaway.")
PALM = ('<svg viewBox="0 0 64 64" aria-hidden="true"><g fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"><path d="M33 26c-2-8-9-13-18-12 7 2 11 6 13 11-7-4-15-3-21 3 8-1 15 0 20 4-6 2-10 8-11 15 5-6 10-10 15-12"/><path d="M33 26c3-8 11-12 20-10-7 1-12 5-14 10 7-3 14-1 19 4-7-2-14-1-19 3 6 2 10 7 11 13-5-5-9-8-14-10"/><path d="M33 27c-1 9-1 18 1 27M23 56h20"/></g></svg>')
esc = lambda x: html.escape(str(x if x is not None else ""), quote=True)


def _slug(ticker):
    return re.sub(r"[^a-z0-9]+", "-", str(ticker or "").lower()).strip("-")


def addresses(evs):
    """{company id: [first address, later ones]}, in the order things were recorded, so an address never changes hands."""
    taken, out = {}, {}
    for e in sorted((e for e in evs if e["type"] in ("draw", "ticker_change") and e.get("id") and e.get("ticker")), key=lambda e: e["seq"]):
        cid = e["id"]
        if e["type"] == "ticker_change" and cid not in out:
            continue   # never drawn: it has no page of its own
        s = _slug(e["ticker"])
        if not s or taken.get(s, cid) != cid:
            s = "-".join(x for x in (s, _slug(re.sub(r"^CIK0*", "", cid))) if x)
        taken[s] = cid
        if s not in out.setdefault(cid, []):
            out[cid].append(s)
    return out


def _day(d):
    try:
        x = dt.date.fromisoformat(str(d)[:10])
    except ValueError:
        return str(d or "")
    return f"{x:%b} {x.day}, {x.year}"


def _dates(t):
    return re.sub(r"\b\d{4}-\d\d-\d\d\b", lambda m: _day(m.group(0)), str(t or ""))


def _and(l):
    return ", ".join(l[:-1]) + " and " + l[-1] if len(l) > 1 else "".join(l)


def standing(p):
    """What happened after my decision and is newer than it: a sale from the Warren–Charlie Portfolio, my own later review,
    or a later AI review. {"word": for the title, "line": the sentence that opens the page}, or None when my decision is
    still the newest word. A company drawn again since starts over, so nothing older than its newest draw counts."""
    own = p.get("owner")
    if not own:
        return None
    since = max([own["date"], p["date"]] + [r["date"] for r in p.get("redraws") or []])
    held, out = (p.get("held") or {}).get("wc"), []
    x = p.get("exit")
    if x and not held and x["date"] >= since:
        why = RULE_WORDS.get(x.get("rule"), "")
        chosen = str(x.get("rule", "")).startswith("X")
        out.append((x["date"], 3, "Sold" if chosen else "Closed", (f"I sold it from the Warren–Charlie Portfolio on {_day(x['date'])}" if chosen else
                    f"It left the Warren–Charlie Portfolio on {_day(x['date'])}") + (f" because {why}." if why else ".")))
    for r in p.get("reviews") or []:
        if r["result"] != "exit" and r["date"] > since:
            out.append((r["date"], 2, "", f"My latest review, on {_day(r['date'])}: I kept it."))
    v = p.get("ai_review")
    if v and v.get("result") in ("pass", "fail") and v["date"] >= since:
        # A review judges the business; price is never a reason to sell (protocol section 3). So it says Keep or Sell, never
        # "Pass, on valuation", and names a high price only as a reason not to buy more (critic 125)
        price = (v.get("tests") or {}).get("valuation")
        said = "Keep" if v["result"] == "pass" else "Sell"
        failed = [n.lower() for k, n in TESTS if k != "valuation" and (v.get("tests") or {}).get(k) == "fail"]
        same = v["result"] == own["decision"]
        why = (f", because of {_and(failed)}." if failed and v["result"] == "fail" else
               ", though the price is too high to buy more today." if price == "fail" and v["result"] == "pass" else ".")
        out.append((v["date"], 1, "" if same else f"{WORD[own['decision']]}, but the latest AI review says {said}",
                    f"The latest AI review, on {_day(v['date'])}, says {said}" + why + ("" if same else " My own decision has not changed.")))
    if not out:
        return None
    _, _, word, line = max(out)
    return dict(word=word, line=line)


def summary(p, staging):
    """The sentence shown under the title when the link is shared: the newest thing first."""
    now = standing(p)
    s = (now["line"] + " " if now else "") + f"Chance picked {p['name']} on {_and([_day(d['date']) for d in [p] + (p.get('redraws') or [])])}. "
    mine = f"My decision{' on ' + _day(p['owner']['date']) if now else ''}:"
    crit = p.get("criteria") or {}
    failed = [n for k, n in TESTS if (crit.get(k) or [None])[0] == "fail"]
    if p["decision"] == "pending":
        before = [d.get("decision") for d in (p.get("redraws") or [])[:-1]] + [p.get("first_decision")] if p.get("redraws") else []
        before = next((x for x in before if x in ("pass", "fail")), None)
        s += (f"My decision on the earlier draw was {WORD[before]}. For the new draw, the research and my decision are still to come." if before else
              "The research and my decision are still to come.")
    elif p["decision"] == "pass":
        s += f"{mine} Pass. It met all seven of Buffett and Munger’s tests."
    else:
        s += f"{mine} Fail." + (" It failed all seven of Buffett and Munger’s tests." if len(failed) == 7 else
                                     f" It failed Buffett and Munger’s {'test' if len(failed) == 1 else 'tests'} on {_and([f.lower() for f in failed])}." if failed else "")
    return ("Test run, not a real verdict. " if staging else "") + s


def review_chip(r):
    """A review judges the business only (price is never a reason to sell, protocol section 3): Keep or Sell, never Pass."""
    return {"pass": '<span class="chip pass">Keep</span>', "fail": '<span class="chip fail">Sell</span>'}.get(r, "")


def old_rules_note(ai):
    """The same note as the full record: this research used older rules, so a heading may rest on a rule since dropped."""
    o = (ai or {}).get("old_rules")
    if not o:
        return ""
    return (f'<p class="note">This research used an earlier version of my research rules ({esc(o["version"])}; today’s is '
            f'{esc(o["now"])}). Some rules have changed since, so a heading may rest on a rule that no longer applies. '
            f'It will be researched again under today’s rules.</p>')


def page(p, slug, base, staging):
    name, tick, url = p["name"], p["ticker"], f"{base}/company/{slug}"
    title = f"{name} ({tick}): {(standing(p) or {}).get('word') or WORD[p['decision']]}"
    desc = summary(p, staging)
    crit, ai, own = p.get("criteria") or {}, p.get("ai") or {}, p.get("owner") or {}
    chip = lambda r: f'<span class="chip {esc(r)}">{esc(WORD.get(r, r))}</span>'
    rows = []
    for k, n in TESTS:
        r, line = (crit.get(k) or [None, ""])[:2]
        if not r:
            continue
        said = (ai.get("tests") or {}).get(k)
        mine = (own.get("test_notes") or {}).get(k) or own.get("reason") or "not written down"
        note = f"My reason: {mine}" if said and said != r else line   # the line is the AI's, so where I differ it gives way to mine
        differ = f' <span class="note">(the AI said {WORD.get(said, said)})</span>' if said and said != r else ""
        new = (p.get("my_calls") or {}).get(k)   # my call at a later review of the holding, beside the AI's newest
        if new:
            said, r = ((p.get("ai_review") or {}).get("tests") or {}).get(k) or said, new["result"]
            note = f"My call at my review on {_day(new['date'])}." + (f" {new['note']}" if new.get("note") else "")
            differ = f' <span class="note">(the AI said {WORD.get(said, said)})</span>' if said and said != r else ""
        rows.append(f"<li><b>{esc(n)}</b> {chip(r)}{differ}{f'<p>{esc(note)}</p>' if note else ''}</li>")
    held = p.get("held") or {}
    where = _and([n for k, n in (("random", "the Random Portfolio"), ("wc", "the Warren–Charlie Portfolio")) if held.get(k)])
    lots = [p] + (p.get("redraws") or [])
    paid = lambda e: f"{usd(e['price'])}, {esc(_dates(e.get('asOf')))}" if (e or {}).get("price") else ""
    first = lambda w, n: w if len(lots) == 1 else f"{w}, draw {n}"
    facts = [x for n, d in enumerate(lots, 1) for x in ((first("Drawn", n), _day(d["date"])), (first("Entry price", n), paid(d.get("entry")) or ("waiting for the first close after the draw" if n > 1 else
                                                                  f"to be bought at the close on {_day(p['buys_on'])}" if p.get("buys_on") else "")))]
    late = p.get("ai_review") if standing(p) else None
    facts += [("My decision", chip(p["decision"])),
             ("The AI’s advice then" if late else "The AI’s advice", chip(ai["result"]) if ai.get("result") else ""),
             ("Latest AI review", f"{review_chip(late['result'])} {_day(late['date'])}" if late and late.get("result") else ""),
             ("Sector", esc(p.get("sector"))), ("Listed on", esc(p.get("exchange"))), ("Held now in", esc(where) or "neither portfolio")]
    words = [] if p.get("test_entry") else [w for w in (own.get("commentary"), own.get("reason")) if w]
    words = list(dict.fromkeys(words))
    hist = "".join(f"<li><time>{esc(_day(h['date']))}</time> {esc(_dates(h['event']))}</li>" for h in reversed(p.get("history") or []))
    robots = '<meta name="robots" content="noindex">\n' if staging else ""
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(title)} · The Random Investor</title>
<meta name="description" content="{esc(desc)}">
{robots}<link rel="canonical" href="{esc(url)}">
<meta property="og:type" content="article"><meta property="og:site_name" content="The Random Investor">
<meta property="og:title" content="{esc(title)}"><meta property="og:description" content="{esc(desc)}">
<meta property="og:url" content="{esc(url)}"><meta property="og:image" content="{esc(base)}/img/share.jpg">
<meta property="og:image:width" content="1200"><meta property="og:image:height" content="630"><meta name="twitter:card" content="summary_large_image">
<meta name="theme-color" content="#0f3f37"><link rel="apple-touch-icon" href="../img/icon-180.png"><link rel="icon" href="../img/icon-180.png">
<link href="https://fonts.googleapis.com/css2?family=Lato:wght@400;700;900&family=Lora:wght@600&display=swap" rel="stylesheet">
<link rel="stylesheet" href="../css/company.css">
</head><body><div class="art" aria-hidden="true"></div>
<header class="top"><a class="brand" href="../index.html">{PALM}<span>The Random Investor</span></a><a class="back" href="../index.html#companies">All companies</a></header>
<main>
<h1>{esc(name)} <small>({esc(tick)})</small></h1>
{'<p class="test">This is a test run: the draw and the decision are a rehearsal, not a judgement of the company.</p>' if staging else ''}
<section><p class="lead">{esc(summary(p, False))}</p>
<dl>{''.join(f'<div><dt>{esc(a)}</dt><dd>{b}</dd></div>' for a, b in facts if b)}</dl>
<p><a class="btn" href="../index.html#co/{esc(p['id'])}">The full record, with the reasoning and sources</a></p></section>
{f'<section><h2>Buffett and Munger’s seven tests</h2>{old_rules_note(ai)}<ol class="tests">{"".join(rows)}</ol></section>' if rows else ''}
{f'<section><h2>My words</h2>{"".join(f"<p>{esc(w)}</p>" for w in words)}</section>' if words else ''}
<section><h2>Record history</h2><ol class="log">{hist}</ol></section>
<p class="about">{esc(ABOUT)}</p>
</main></body></html>
"""


def write(site, evs, out, base, staging):
    """Adds each company's address to the site data and writes the pages. Returns how many were written."""
    addr = addresses(evs)
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    n, urls = 0, []
    for p in site["picks"]:
        own = addr.get(p["id"])
        if not own:
            continue
        p["page"] = own[0]
        now = standing(p)
        if now:
            p["now"] = now
        text = page(p, own[0], base, staging)
        for s in own:
            with open(os.path.join(out, s + ".html"), "w", encoding="utf-8") as fh:
                fh.write(text)
            n += 1
        urls.append(f"{base}/company/{own[0]}")
    listed = [f"{base}/"] if staging else urls or [f"{base}/"]
    with open(os.path.join(out, "sitemap.xml"), "w", encoding="utf-8") as fh:
        fh.write('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
                 + "".join(f"  <url><loc>{esc(u)}</loc></url>\n" for u in listed) + "</urlset>\n")
    return n
