"""TEST RECORD ONLY. Adds made-up visitor comments, replies and votes to a checkout of the private data repo's
comments branch, for the long test record (owner's request, 18 Dec 2026: "random comments discussions").

    python3 jobs/testcomments.py <path to a TRI-private checkout on the comments branch>

Each comment is written in the same shape the comment API saves an approved one (comments/<thread>.jsonl), marked
test=true, timed after the event it talks about, and its votes go to comments/votes.json. comments/counts.json is
rebuilt from the thread files. Go live moves the whole comments folder aside (go-live.yml), so none of it carries over.
The text is made up for the test and says nothing true about anyone; the figures in it come from the test record."""
import datetime as dt, json, os, secrets, sys
sys.path.insert(0, os.path.dirname(__file__))
from common import events, staging

rng = secrets.SystemRandom()
NAMES = ["Priya", "Tom from Leeds", "quietcompounder", "Ana", "Dev", "M. Okafor", "Lena", "indexfan", "Rahul K", "Sam",
         "Old Value Guy", "Jules", "Kenji", "bogleheadish", "Marta", "Chris P", "Nadia", "R. Alvarez", "Ollie", "Wen"]
ON_BUY = ["Never heard of {t} before this draw. Off to read the annual report.",
          "{t} at {p}? Chance has odd taste this week.",
          "Curious how {n} does against the S&P over the next few years.",
          "The random side buys everything, which is the whole point. Still, {t} made me laugh.",
          "I hold {t} myself. Nice to have company.",
          "Is there a way to see how many companies were on the list the day {t} was drawn?",
          "Another week, another draw. {t} it is.",
          "Small company, big swings. This one will be fun to watch."]
ON_PASS = ["{t} passing all seven tests is a surprise to me. Would like to read the notes.",
           "A rare pass. Curious whether the margin of safety holds up.",
           "So {t} made the cut. The other portfolio needs every win it can get against chance."]
ON_FAIL = ["Fair call on {t}. Hard to see a lasting edge there.",
           "I'd have failed it on the balance sheet alone.",
           "Interesting that it only fell on {f}. Close one."]
ON_SELL = ["The coin said sell {t} at {p}. Brutal, but those are the rules.",
           "Sold at the yearly review. Would have kept it, personally.",
           "Good to see the review run on a public random number. No second-guessing."]
ON_HOLD = ["Held for another year. Fine by me.", "The draw says hold {t}. Another year on the books."]
GENERAL = ["Love the idea of a record nobody can edit after the fact.",
           "How long until we know if the seven tests beat a coin? Ten years?",
           "First time here. The checking page explained the timestamps well.",
           "Would be nice to see the dividends collected each year in one place.",
           "Chance is winning this month. Let's see next year.",
           "The weekly draws are the best part of my Monday.",
           "Respect for publishing the losers too."]
REPLIES = ["Agreed.", "Same thought here.", "Not sure about that, it's early days.", "Give it a few years before judging.",
           "Ha, fair.", "The record has the details if you open the company.", "Good point.", "Chance doesn't care, that's the fun of it."]


def ts(day, lo=0, hi=20):
    d = dt.datetime.fromisoformat(day) + dt.timedelta(days=rng.randint(lo, hi), hours=rng.randint(13, 23), minutes=rng.randint(0, 59), seconds=rng.randint(0, 59))
    return min(d, dt.datetime.now(dt.timezone.utc).replace(tzinfo=None) - dt.timedelta(hours=1))


def main(repo):
    if not staging():
        sys.exit("The site is live: test comments can't be added.")
    evs = events()
    co = {e["id"]: e for e in evs if e["type"] == "draw" and e.get("test_fixture")}
    by = {}
    for e in evs:
        if e.get("id") in co:
            by.setdefault(e["id"], []).append(e)
    out = {}

    def say(thread, text, at, parent=None):
        c = dict(id=hex(int(at.timestamp() * 1000))[2:] + secrets.token_hex(3), thread=thread, **({"parent": parent} if parent else {}),
                 name=rng.choice(NAMES), body=text, at=at.strftime("%Y-%m-%dT%H:%M:%S.000Z"), iph=secrets.token_hex(8),
                 mod=dict(decision="approve", why="Test comment for the simulated test record.", model="test"), test=True)
        out.setdefault(thread, []).append(c)
        return c

    for cid, d in co.items():
        if rng.random() > 0.4:                                   # about two in five companies get talked about
            continue
        f = dict(t=d["ticker"], n=d.get("name") or d["ticker"])
        for e in by[cid]:
            pick = None
            if e["type"] == "buy" and e["portfolio"] == "random":
                pick = (ON_BUY, dict(f, p=e["price"]))
            elif e["type"] == "owner_decision" and rng.random() < 0.5:
                fails = [k for k, v in e.get("tests", {}).items() if v == "fail"]
                pick = (ON_PASS, f) if e["decision"] == "pass" else (ON_FAIL, dict(f, f=" and ".join(fails) or "one test"))
            elif e["type"] == "random_review" and rng.random() < 0.5:
                pick = (ON_SELL, dict(f, p=e.get("price"))) if e["result"] == "sell" else (ON_HOLD, f)
            if not pick:
                continue
            c = say(cid, rng.choice(pick[0]).format(**pick[1]), ts(e["date"]))
            for _ in range(rng.choice([0, 0, 1, 1, 2])):
                say(cid, rng.choice(REPLIES), ts(c["at"][:10], 0, 6), c["id"])
    start = min(e["date"] for e in co.values())
    for _ in range(60):
        c = say("general", rng.choice(GENERAL), ts(start, 0, (dt.date.today() - dt.date.fromisoformat(start)).days))
        if rng.random() < 0.4:
            say("general", rng.choice(REPLIES), ts(c["at"][:10], 0, 4), c["id"])
    cdir = os.path.join(repo, "comments")
    vp = os.path.join(cdir, "votes.json")
    votes = json.load(open(vp)) if os.path.exists(vp) else {"t": {}, "m": {}}
    for thread, cs in out.items():
        p = os.path.join(cdir, thread + ".jsonl")
        old = [json.loads(l) for l in open(p)] if os.path.exists(p) else []
        rows = sorted(old + cs, key=lambda c: c["at"])
        open(p, "w").write("".join(json.dumps(c, ensure_ascii=False, separators=(",", ":")) + "\n" for c in rows))
        tv = votes["t"].setdefault(thread, {})
        for c in cs:
            u, dn = rng.choice([0, 0, 1, 1, 2, 3, 5, 8]), rng.choice([0, 0, 0, 1, 2])
            if u or dn:
                tv[c["id"]] = dict(u=u, d=dn, by={secrets.token_hex(8): (1 if i < u else -1) for i in range(u + dn)})
    json.dump(votes, open(vp, "w"), separators=(",", ":"))
    counts = {}
    for f in os.listdir(cdir):
        if f.endswith(".jsonl"):
            counts[f[:-6]] = sum(1 for l in open(os.path.join(cdir, f)) if l.strip())
    json.dump(counts, open(os.path.join(cdir, "counts.json"), "w"))
    print(f"{sum(len(v) for v in out.values())} test comments and replies on {len(out)} threads")


if __name__ == "__main__":
    main(sys.argv[1])
