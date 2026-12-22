"""Email alerts (optional). After each daily/weekly run, sends one short email for
new draws, decisions, buys, sales and reviews through Buttondown (free tier).
Secret BUTTONDOWN_API_KEY; without it, nothing is sent (the RSS feed at /feed.xml
also works with any RSS-to-email service). Remembers what it sent in data/notified.json."""
import json, os, urllib.request
from common import ROOT, ledger, events, company, load_json, save_text, staging

STATE = os.path.join(ROOT, "data", "notified.json")
SHOW = {"draw", "owner_decision", "buy", "random_review", "review", "corporate", "letter"}


def line(e, evs):
    c = company(evs, e.get("id")) if e.get("id") else {}
    t = c.get("ticker", "")
    return {
        "draw": f"Chance picked {t} ({c.get('name', '')}).",
        "owner_decision": f"{t}: {e.get('decision', '').capitalize()}." + ("" if e.get("accepts_ai") else " I overrode the AI."),
        "buy": f"{t} bought for the {'Random' if e.get('portfolio') == 'random' else 'Warren–Charlie'} Portfolio at ${e.get('price', 0):,.2f}.",
        "random_review": f"{t}: the yearly random draw says {e.get('result', '').capitalize()}.",
        "review": f"{t}: Warren–Charlie {e.get('kind')} review, {e.get('result', '').capitalize()}" + (f" ({ledger.RULE_WORDS.get(e['rule'], e['rule'])})." if e.get("rule") else "."),
        "corporate": f"{t}: {e.get('action', '').replace('_', ' ')}.",
        "letter": f"The {e.get('year')} letter is out.",
    }[e["type"]]


def main():
    key = os.environ.get("BUTTONDOWN_API_KEY")
    evs = events()
    # First run, or a memory from before the record started over: begin from now rather than mail the whole history
    newest = evs[-1]["seq"] if evs else -1
    last = min(load_json(STATE, {}).get("seq", newest), newest)
    new = [e for e in evs if e["seq"] > last and e["type"] in SHOW]
    if staging():
        print("test run: no emails are sent until the site goes live")
        new = []
    if new and key:
        body = "\n".join("- " + line(e, evs) for e in new) + "\n\nThe full record: " + os.environ.get("SITE_URL", "")
        req = urllib.request.Request("https://api.buttondown.com/v1/emails", method="POST",
                                     data=json.dumps({"subject": f"TRI: {len(new)} new entr{'y' if len(new) == 1 else 'ies'}", "body": body, "status": "about_to_send"}).encode(),
                                     headers={"Authorization": f"Token {key}", "Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=60)   # a failure raises: STATE stays put, so the next run sends them
        print("sent", len(new))
    if evs:
        save_text(STATE, json.dumps({"seq": newest}))


if __name__ == "__main__":
    main()
