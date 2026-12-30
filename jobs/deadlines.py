"""Decision reminders.

Each draw waits for the Warren-Charlie decision. The aim is to decide within 30 days, but there is no deadline
(protocol rule 10). This job opens one GitHub issue when 7 of those days are left without an owner decision, and one
when all 30 have passed. Each reminder is sent once; sent ones are remembered in data/alerts.json.

More reminders: a Warren-Charlie holding received in a stock merger, or drawn again (M1), is reviewed within 30 days
(portfolio mechanics, M7); a Warren-Charlie holding that cuts its dividend is due an event review (R2); and the SEC and FINRA fee rates are looked up again each January, April and October, when they
usually change. A key that runs out (KEY_ENDS) is announced two weeks before.
"""
import datetime as dt, json, os
from common import ROOT, company, events, happened, held, issue_once, ledger, load_json, prune_reviews_due, review_due, save_text, today

WINDOW, WARN = 30, 7
# The keys with a last day: (the secret in GitHub Actions, whose it is, where a new one is made, the last day).
# After replacing one, put its new last day here, and the next reminder follows by itself.
KEY_ENDS = [("NVIDIA_API_KEY", "NVIDIA", "https://build.nvidia.com", "2027-06-30")]
KEY_WARN = 15


def pending(evs, on):
    """Draws still waiting for the owner's decision, with the days left of the 30 each one aims for."""
    out = []
    for n, d in enumerate(evs):
        if d["type"] != "draw":
            continue
        later = [e for e in evs[n + 1:] if e.get("id") == d["id"]]
        if any(e["type"] == "owner_decision" for e in later):
            continue
        if any(e["type"] == "draw" for e in later):   # re-drawn later: the newer draw counts
            continue
        if wc_review(evs, n):   # drawn again while held: a review of the holding, not a decision (redraw_reviews)
            continue
        closes = dt.date.fromisoformat(d["date"]) + dt.timedelta(days=WINDOW)
        left = (closes - dt.date.fromisoformat(on)).days
        has_ai = any(e["type"] == "ai_verdict" for e in later)
        out.append(dict(id=d["id"], ticker=d.get("ticker"), name=d.get("name"), drawn=d["date"], closes=closes.isoformat(), left=left, has_ai=has_ai))
    return out


def wc_review(evs, n):
    """True when the draw at evs[n] is of a company the Warren-Charlie Portfolio already holds: under M1 that is a review
    of the holding, with no new money, rather than a new entry decision."""
    return bool(evs[n].get("redraw")) and evs[n]["id"] in held(evs[:n], "wc")


def redraw_reviews(evs, on):
    """Warren-Charlie holdings drawn again and not reviewed since: [{id, drawn, closes, late}]."""
    out = []
    for n, e in enumerate(evs):
        if e["type"] != "draw" or e["date"] > on or not wc_review(evs, n):
            continue
        if any(x["type"] == "review" and x["id"] == e["id"] for x in evs[n + 1:]) or e["id"] not in held(evs, "wc"):
            continue
        closes = dt.date.fromisoformat(e["date"]) + dt.timedelta(days=WINDOW)
        out.append(dict(id=e["id"], drawn=e["date"], closes=closes.isoformat(), late=closes.isoformat() < on))
    return out


def dividend_cuts(evs, on, factor=0.75):
    """Warren-Charlie holdings whose newest dividend is under 75% of the one paid at the same time a year earlier (the
    ex-date nearest a year back, within 45 days): [{id, date, amount, before}]. Comparing the same season means a
    company that pays unevenly (a large final and a small interim, or a variable payout) never has its small payment
    taken for a cut. A special dividend a year ago can still set this off, so the reminder asks the owner to check."""
    out, wc = [], held(evs, "wc")
    for cid in sorted(wc):
        divs = sorted((ledger.ex_date(e, "dividend"), e["amount"]) for e in evs if e.get("id") == cid and ledger.ex_date(e, "dividend")
                      and isinstance(e.get("amount"), (int, float)) and ledger.ex_date(e, "dividend") <= on)
        if len(divs) < 2:
            continue
        d, amt = divs[-1]
        back = dt.date.fromisoformat(d) - dt.timedelta(days=365)
        near = [(abs((dt.date.fromisoformat(x) - back).days), a) for x, a in divs[:-1]]
        near = [n for n in near if n[0] <= 45]
        if not near:
            continue          # nothing paid at that time last year: no like-for-like payment to compare with
        before = min(near)[1]
        if before > 0 and amt < factor * before:
            out.append(dict(id=cid, date=d, amount=amt, before=round(before, 6)))
    return out


def merger_reviews(evs, on):
    """Warren-Charlie holdings that arrived in a stock merger and haven't been reviewed since: [{id, since, closes}].
    evs: the record as things happened."""
    out, now = [], held(evs, "wc")
    for n, e in enumerate(evs):
        if e["type"] != "corporate" or e["action"] != "stock_merger" or e["new_id"] not in now or e["date"] > on:
            continue
        if e["id"] not in held(evs[:n], "wc"):
            continue                              # only the Random Portfolio held it
        if any(x["type"] == "review" and x["id"] == e["new_id"] and x["date"] >= e["date"] for x in evs):
            continue
        closes = dt.date.fromisoformat(e["date"]) + dt.timedelta(days=WINDOW)
        out.append(dict(id=e["new_id"], since=e["date"], closes=closes.isoformat(), late=closes.isoformat() < on))
    return out


def reminders(on, params):
    """[(key, title, body)] due on a day besides the open decisions."""
    out, evs = [], happened()
    for m in merger_reviews(evs, on):
        t = company(evs, m["id"]).get("ticker", m["id"])
        review_due("merger", m["id"], m["since"], "Received in a stock merger")
        out.append((f"merger|{m['id']}|{m['since']}" + ("|late" if m["late"] else ""),
                    f"Merger review {'overdue' if m['late'] else 'due'}: {t} (by {m['closes']})",
                    f"The Warren–Charlie Portfolio received {t} in a stock merger on {m['since']}. It is reviewed within {WINDOW} days, by "
                    f"{m['closes']}. Run the research job for {m['id']} (kind: review), then record the review on the owner desk."))
    for c in dividend_cuts(evs, on):
        t = company(evs, c["id"]).get("ticker", c["id"])
        why = f"Dividend of ${c['amount']:g} a share (ex-date {c['date']}), against ${c['before']:g} at the same time last year"
        review_due("event", c["id"], c["date"], why)
        out.append((f"divcut|{c['id']}|{c['date']}", f"Event review due: {t} cut its dividend ({c['date']})",
                    f"{why}. A dividend cut is material news (rule R2): look at why, then record a review on the owner desk. "
                    "If the earlier figure was a one-off special dividend, close this issue."))
    for r in redraw_reviews(evs, on):
        t = company(evs, r["id"]).get("ticker", r["id"])
        review_due("redraw", r["id"], r["drawn"], "Drawn again by chance")
        out.append((f"redraw|{r['id']}|{r['drawn']}" + ("|late" if r["late"] else ""),
                    f"Review {'overdue' if r['late'] else 'due'}: {t} was drawn again (by {r['closes']})",
                    f"Chance drew {t} again on {r['drawn']}. The Warren–Charlie Portfolio already holds it, so this draw is a review of "
                    f"the holding with no new money (M1), not a new decision. Run the research job for {r['id']} (kind: review) if you "
                    "want the AIs' view, then record the review on the owner desk with \"Chance drew it again\"."))
    d = dt.date.fromisoformat(on)
    for secret, name, where, last in KEY_ENDS:
        end = dt.date.fromisoformat(last)
        if (end - d).days <= KEY_WARN:
            out.append((f"key|{secret}|{last}", f"Replace the {name} key: it ends on {end.day} {end:%B %Y}",
                        f"1. Make a new key at {where}.\n2. Save it as the secret {secret} at "
                        f"https://github.com/Orbis-Cap/The-Random-Investor/settings/secrets/actions (open {secret}, Update).\n"
                        "3. Ask Claude to put the new last day in jobs/deadlines.py, so that the next reminder comes in time.\n"
                        f"Until it is replaced, the jobs skip {name} and go on with the other AI services."))
    quarter = {1: "January", 4: "April", 10: "October"}.get(d.month)
    if quarter:
        out.append((f"fees|{d.year}-{d.month:02d}", f"Check the SEC and FINRA fee rates ({quarter} {d.year})",
                    f"The engine uses an SEC fee of ${params['sec_fee_per_million']:g} per $1 million sold and a FINRA fee of "
                    f"${params['taf_per_share']:g} a share, at most ${params['taf_max']:g}. Compare them with sec.gov (Section 31 fee rate "
                    "advisories) and finra.org (Trading Activity Fee). If one has changed, add a config_change entry (its date is the "
                    "day the new rate started) and change config/params.json to match: earlier sales keep the old rate. If not, close this issue."))
    return out


def main(on=None):
    on = on or today()
    path = os.path.join(ROOT, "data", "alerts.json")
    sent = load_json(path, {})
    params = ledger.params_in_force(events(), load_json(os.path.join(ROOT, "config", "params.json"), {}))
    for key, title, body in reminders(on, params):
        if key not in sent and issue_once(title, body):
            sent[key] = on
    for p in pending(happened(), on):
        ai = "The AI verdict is in; it needs the owner's Accept or Override." if p["has_ai"] else "No AI verdict yet: run the research job, or use the manual path on the owner desk."
        if p["left"] < 0:
            key, title = f"missed|{p['id']}|{p['drawn']}", f"Decision still open after {WINDOW} days: {p['ticker']} (drawn {p['drawn']})"
            body = f"{p['name']} has no owner decision yet; the {WINDOW} days ended on {p['closes']}.\n{ai}\nYou can still accept or override. The decision counts from the day you record it."
        elif p["left"] <= WARN:
            key, title = f"warn|{p['id']}|{p['drawn']}", f"{p['left']} of {WINDOW} days left to decide: {p['ticker']} (drawn {p['drawn']})"
            body = f"The {WINDOW} days for {p['name']} end on {p['closes']}. This is a reminder, not a deadline.\n{ai}"
        else:
            continue
        if key in sent:
            continue
        if issue_once(title, body):
            sent[key] = on
    save_text(path, json.dumps(sent, indent=1, sort_keys=True))
    prune_reviews_due(happened())


if __name__ == "__main__":
    main()
