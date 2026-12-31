"""Research that stopped after a draw is tried again by itself.

A draw starts the Warren-Charlie research at once. When the free AI services are out of allowance, that run ends with
no verdict (the bots' finished work is kept privately, see research.py pending_save) and nothing would start it again.
This job runs once a day, just after the free allowances reset, and:

- lists drawn companies (not test entries) that have no AI verdict, no stalemate and no owner decision;
- starts the research for ONE of them, the longest waiting, so a day's free allowance is never split between companies;
- does nothing on a day when any research run is already going or has already started (e.g. a run started by hand),
  so that run keeps the whole allowance;
- writes data/research-queue.json, which the desk shows as a plain line (what is waiting, why, when it tries again);
- stops trying a company by itself after MAX_AUTO_TRIES automatic tries (never an endless loop): the desk then says
  so plainly and one GitHub issue is opened;
- starts at once a retry the owner asked for with the desk's "Retry now" button (a file in requests/research/, written
  by api/admin.js after its own sign-in check). Each press allows one try, even past MAX_AUTO_TRIES. A press for a
  company whose research is already running is dropped. A press may name the AI for the research bots and for the
  Review Bot (passed to research.yml as research_model / review_model; blank = automatic). The reviewer must be a
  different AI from the researchers, so a press naming the same one for both is dropped;
- does the same when the owner uploads an answer from their own AI (the request then says "own": entry or review; see
  jobs/outside.py). If that company's research is already running, the request waits for the next run of this job.

It never changes a prompt, a test or the record: it only starts the same research job the draw starts."""
import datetime as dt, glob, json, os, re, sys
sys.path.insert(0, os.path.dirname(__file__))
from common import ROOT, events, github, held, issue_once

QUEUE = os.path.join(ROOT, "data", "research-queue.json")
RETRY_UTC = "08:30"   # the daily run (research-retry.yml): Gemini's free allowance resets 08:00 UTC, OpenRouter's at 00:00 UTC
MAX_AUTO_TRIES = 5   # automatic tries per company; after that only the desk's button starts one
REQUESTS = os.path.join(ROOT, "requests", "research")
ACTIVE = ("queued", "in_progress", "waiting", "requested", "pending")
# Every service that can take a whole research request (Groq takes 16,000 characters a request, so never a whole company)
SPEC = re.compile(r"(gemini|openrouter|nvidia|cloudflare):[A-Za-z0-9._/:@-]{1,120}")


def model_choice(req):
    """The AIs a press asked for: {"research_model": spec or "", "review_model": spec or ""}, or None when the choice can't be
    used (not a model name, or the same model for both)."""
    out = {}
    for k in ("research_model", "review_model"):
        v = str(req.get(k) or "").strip()
        if v in ("", "auto", "automatic"):
            v = ""
        elif not SPEC.fullmatch(v):
            return None
        out[k] = v
    import models   # one model through two services is one model (critic 148 recheck: Cloudflare and Groq gpt-oss-120b)
    if out["research_model"] and out["review_model"] and models.base_model(out["research_model"]) == models.base_model(out["review_model"]):
        return None
    return out


def waiting(evs):
    """Drawn companies whose entry research never produced a verdict, a stalemate or an owner decision since their latest
    draw, oldest first. A company drawn again gets a fresh entry review (M1), unless the Warren-Charlie Portfolio holds
    it: that draw is a review of the holding, which this job doesn't start (jobs/deadlines.py reminds the owner)."""
    last = {}
    for n, e in enumerate(evs):
        if e.get("type") == "draw" and not e.get("test_fixture"):
            last[e["id"]] = n
    wc = held(evs, "wc")
    out = []
    for cid, n in sorted(last.items(), key=lambda kv: kv[1]):
        e = evs[n]
        if e.get("redraw") and cid in held(evs[:n], "wc"):
            continue
        done = any(x.get("id") == cid and (x.get("type") == "owner_decision" or
                   (x.get("type") in ("ai_verdict", "ai_no_consensus") and x.get("kind", "entry") == "entry")) for x in evs[n + 1:])
        if not done and cid not in wc:
            out.append(dict(id=cid, ticker=e.get("ticker"), name=e.get("name"), drawn=e.get("date")))
    return out


def research_runs(with_id=False):
    """Recent runs of research.yml: [(status, created date, title)] (with_id: and the run's id last); the title names the
    company (research.yml run-name)."""
    got = github("actions/workflows/research.yml/runs?per_page=30")
    return [(r["status"], r["created_at"][:10], r.get("display_title") or "") + ((r.get("id"),) if with_id else ())
            for r in got.get("workflow_runs", [])]


def running_for(runs, cid):
    return any(r[0] in ACTIVE and cid in r[2] for r in runs)


def next_try(today):
    return f"{(dt.date.fromisoformat(today) + dt.timedelta(days=1)).isoformat()}T{RETRY_UTC}:00Z"


def plan(queue, wait, runs, today, asked=(), scheduled=True):
    """Decide what to do now. asked: company ids the owner pressed "Retry now" for. scheduled: the daily run (it may
    start one automatic try). Returns (ids to start, notes, new queue)."""
    old = {q["id"]: q for q in queue.get("waiting", [])}
    rows = []
    for w in wait:
        q = old.get(w["id"], {})
        rows.append(dict(w, tries=q.get("tries", []), auto=q.get("auto", 0), first_seen=q.get("first_seen", today), asked_at=q.get("asked_at")))
    by_id = {r["id"]: r for r in rows}
    start, notes = [], []
    for cid in asked:   # the owner's presses: one try each, even past the automatic limit
        r = by_id.get(cid)
        if not r:
            notes.append(f"{cid}: retry asked, but it is no longer waiting (it has a verdict or a decision)")
        elif running_for(runs, cid):
            notes.append(f"{cid}: retry asked, but its research is already running; the press is dropped")
        else:
            start.append(cid); r["tries"] = r["tries"] + [today]
    busy = any(r[0] in ACTIVE for r in runs)
    auto = [r for r in rows if r["auto"] < MAX_AUTO_TRIES and r["id"] not in start]
    if scheduled:
        if not auto:
            notes.append("nothing waiting for an automatic try")
        elif busy or start:
            notes.append("a research run is already going; it keeps today's free allowance")
        elif any(r[1] == today for r in runs):
            notes.append("a research run already started today; it keeps today's free allowance")
        else:
            auto.sort(key=lambda r: (r["tries"][-1] if r["tries"] else "", r["drawn"] or ""))   # never tried, then longest since a try
            r = auto[0]
            start.append(r["id"]); r["tries"] = r["tries"] + [today]; r["auto"] += 1
    for r in rows:
        r["stopped"] = r["auto"] >= MAX_AUTO_TRIES
        r["next_try"] = None if (r["id"] in start or r["stopped"]) else next_try(today)
        if r["stopped"]:
            r["why"] = (f"The research was tried {len(r['tries'])} times and each try stopped before a verdict, so automatic tries "
                        "have stopped. The reason the last one stopped is shown with it. Press Retry now to try again.")
        elif r["tries"] or (r["drawn"] or "") < today:
            r["why"] = ("The research after the draw stopped before a verdict. Any part the AIs finished is kept, so a later try "
                        "picks up from there.")
        else:
            r["why"] = "The research started after the draw and is still running."
    return start, notes, dict(updated=today, retry_utc=RETRY_UTC, max_auto_tries=MAX_AUTO_TRIES, waiting=rows)


def main():
    today = dt.date.today().isoformat()
    scheduled = os.environ.get("GITHUB_EVENT_NAME", "schedule") in ("schedule", "workflow_dispatch")
    evs = events()
    queue = json.load(open(QUEUE)) if os.path.exists(QUEUE) else {}
    req_files = sorted(glob.glob(os.path.join(REQUESTS, "*.json")))
    asked, asked_at, choice = [], {}, {}
    uploads = []   # (request file, company, kind): an answer from the owner's own AI is waiting to be read
    for f in req_files:
        try:
            req = json.load(open(f))
        except Exception:
            req = {}
        cid = req.get("id")
        if isinstance(cid, str) and re.fullmatch(r"CIK\d{10}(-[A-Z.]{1,8})?", cid) and req.get("own") in ("entry", "review"):
            uploads.append((f, cid, req["own"]))
            continue
        if isinstance(cid, str) and re.fullmatch(r"(CIK\d{10}(-[A-Z.]{1,8})?|TICKER-[A-Z.]{1,10})", cid) and cid not in asked:
            ch = model_choice(req)
            if ch is None:
                print(f"{cid}: the press named an AI that can't be used (or the same AI for the bots and the Review Bot); dropped")
                continue
            asked.append(cid); asked_at[cid] = str(req.get("at") or "")[:30]; choice[cid] = ch
    try:
        runs = research_runs()
    except Exception as e:
        print("couldn't list research runs:", e)
        runs = [("in_progress", today, "unknown")]   # unsure: start nothing automatic; presses wait for the next run
        asked = []
        req_files, uploads = [], []
    for f, cid, kind in uploads:
        if running_for(runs, cid) or cid in asked:
            print(f"{cid}: an uploaded answer is waiting, and its research is running or about to; that run reads it")
            if cid not in asked:
                req_files.remove(f)   # looked at again next time, in case that run ended before the upload
            continue
        github("actions/workflows/research.yml/dispatches", "POST", {"ref": "main", "inputs": {"id": cid, "kind": kind}})
        print("research started for", cid, "to read an uploaded answer")
        runs.append(("queued", today, cid))   # the day's automatic try leaves the allowance to it
    start, notes, new = plan(queue, waiting(evs), runs, today, asked, scheduled)
    for r in new["waiting"]:
        if r["id"] in asked_at:
            r["asked_at"] = asked_at[r["id"]]
            ch = choice.get(r["id"]) or {}
            r["chosen"] = {"research": ch.get("research_model") or "automatic", "review": ch.get("review_model") or "automatic"}
    for cid in start:
        inputs = {"id": cid, "kind": "entry"}
        inputs.update({k: v for k, v in (choice.get(cid) or {}).items() if v})   # only when the owner chose one
        github("actions/workflows/research.yml/dispatches", "POST", {"ref": "main", "inputs": inputs})
        print("research started for", cid, "with the AIs chosen on the desk" if len(inputs) > 2 else "")
    for n in notes:
        print(n)
    for f in req_files:   # every press is answered (started or dropped) and removed
        os.remove(f)
    for r in new["waiting"]:
        if r["stopped"]:
            issue_once(f"Research for {r['ticker'] or r['id']} stopped after {MAX_AUTO_TRIES} automatic tries",
                       f"{r['name']} ({r['id']}) was drawn on {r['drawn']}. The research was tried on {', '.join(r['tries'])} without a "
                       "verdict, usually because the free AI services were out of allowance. Automatic tries have stopped; press "
                       "Retry now on the desk to try again, and check the research job logs.", label="research")
    still = {r["id"] for r in new["waiting"]}
    for f in glob.glob(os.path.join(ROOT, "data", "research-stops", "*.json")):   # a company that got its verdict needs no reason
        if os.path.basename(f)[:-5] not in still:
            os.remove(f)
    os.makedirs(os.path.dirname(QUEUE), exist_ok=True)
    json.dump(new, open(QUEUE, "w"), indent=1)


if __name__ == "__main__":
    main()
