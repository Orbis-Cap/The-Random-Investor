"""Research-window alerts (TODO 3.20).

Each draw opens a 30-day research window for the Warren-Charlie decision. Overrides of the AI
verdict are allowed only inside it (protocol rule 10). This job opens one GitHub issue when
7 days are left without an owner decision, and one when the window has closed. Each alert is
sent once; sent alerts are remembered in data/alerts.json.
"""
import datetime as dt, json, os
from common import ROOT, events, today
from edgar import issue

WINDOW, WARN = 30, 7


def pending(evs, on):
    out = []
    draws = [e for e in evs if e["type"] == "draw"]
    for d in draws:
        later = [e for e in evs if e.get("id") == d["id"] and e["date"] >= d["date"]]
        if any(e["type"] == "owner_decision" for e in later):
            continue
        if any(e["type"] == "draw" and e["date"] > d["date"] for e in later):   # re-drawn later: the newer draw counts
            continue
        closes = dt.date.fromisoformat(d["date"]) + dt.timedelta(days=WINDOW)
        left = (closes - dt.date.fromisoformat(on)).days
        has_ai = any(e["type"] == "ai_verdict" for e in later)
        out.append(dict(id=d["id"], ticker=d.get("ticker"), name=d.get("name"), drawn=d["date"], closes=closes.isoformat(), left=left, has_ai=has_ai))
    return out


def main(on=None):
    on = on or today()
    path = os.path.join(ROOT, "data", "alerts.json")
    sent = json.load(open(path)) if os.path.exists(path) else {}
    for p in pending(events(), on):
        ai = "The AI verdict is in; it needs the owner's Accept or Override." if p["has_ai"] else "No AI verdict yet: run the research job, or use the manual path on /admin."
        if p["left"] < 0:
            key, title = f"missed|{p['id']}|{p['drawn']}", f"Research window closed: {p['ticker']} (drawn {p['drawn']})"
            body = f"The 30-day window for {p['name']} closed on {p['closes']} without an owner decision.\n{ai}\nOverrides are no longer allowed (protocol rule 10). Record the decision as soon as possible."
        elif p["left"] <= WARN:
            key, title = f"warn|{p['id']}|{p['drawn']}", f"{p['left']} days left to decide: {p['ticker']} (drawn {p['drawn']})"
            body = f"The research window for {p['name']} closes on {p['closes']}.\n{ai}"
        else:
            continue
        if key in sent:
            continue
        issue(title, body)
        sent[key] = on
        print("alert:", title)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    json.dump(sent, open(path, "w"), indent=1, sort_keys=True)


if __name__ == "__main__":
    main()
