"""Monthly AI check (protocol 4b): at each month end one company the Warren-Charlie Portfolio holds is picked at random
(no company twice until every holding has had a turn) and the check waits on the desk. Only when the owner presses its
button do the AIs judge that company again, on the same saved evidence as its verdict on the record, and the two are
compared test by test. It shows whether the AIs judge the same evidence the same way, not whether they are right.
A check never changes a verdict, never trades, and gives way to research and write-ups when they need the free AIs.

  python3 jobs/calibrate.py prepare     (month end: pick the company; the check then waits for the owner)
  python3 jobs/calibrate.py run         (the desk's button: run the check that is waiting, or carry on with it)
  python3 jobs/calibrate.py resume      (daily: carry on with an approved check the free AIs couldn't finish)
"""
import datetime as dt, glob, hashlib, json, os, sys, time
from common import ROOT, PROTOCOL_VERSION

DIR = os.path.join(ROOT, "research", "calibration", "monthly")
MATCH = 0.95       # share of the tests that must come out the same, with the same overall call, for the check to match
MAX_TRIES = 5      # days an approved check may try before it is left unfinished; the owner's button starts it again
TITLE = "AI check waiting for your approval: {ticker} ({month})"


def _files():
    return sorted(glob.glob(os.path.join(DIR, "????-??.json")))


def checks():
    return [json.load(open(f)) for f in _files()]


def _save(c):
    os.makedirs(DIR, exist_ok=True)
    json.dump(c, open(os.path.join(DIR, c["month"] + ".json"), "w"), indent=1, ensure_ascii=False)


def month_end(day):
    return (day + dt.timedelta(days=1)).day == 1


def newest_verdict(evs, cid):
    """The company's newest AI verdict on the record that has its research file, or None."""
    return next((e for e in reversed(evs) if e.get("type") == "ai_verdict" and e.get("id") == cid and e.get("file")
                 and os.path.exists(os.path.join(ROOT, e["file"]))), None)


def pick(evs, month, done):
    """One Warren-Charlie holding with a verdict on file, picked by a formula anyone can redo: the SHA-256 of the month
    and the ids still due a turn, as a number, modulo how many there are. done: ids already checked this round."""
    import common
    pool = sorted(c for c in common.held(evs, "wc") if newest_verdict(evs, c))
    if not pool:
        return None, [], False
    left = [c for c in pool if c not in done]
    new_round = not left
    left = left or pool
    h = hashlib.sha256(f"{month}|{','.join(left)}".encode()).hexdigest()
    return left[int(h, 16) % len(left)], left, new_round


def this_round(past):
    """Ids checked since the last round began (a round ends once every holding has had a turn)."""
    done = []
    for c in past:
        if c.get("new_round"):
            done = []
        if c.get("id"):
            done.append(c["id"])
    return set(done)


def prepare(today=None, evs=None):
    import common
    today = today or dt.date.today()
    if not month_end(today) and os.environ.get("TRI_FORCE_MONTH_END") != "1":
        print(f"{today} is not the last day of the month; nothing to prepare"); return None
    month = today.strftime("%Y-%m")
    if os.path.exists(os.path.join(DIR, month + ".json")):
        print(f"the check for {month} is already prepared"); return None
    evs = common.events() if evs is None else evs
    cid, left, new_round = pick(evs, month, this_round(checks()))
    if not cid:
        c = dict(month=month, prepared=today.isoformat(), status="nothing held",
                 note="The Warren-Charlie Portfolio held no company with a verdict on file, so there was nothing to check.")
        _save(c); print(c["note"]); return c
    v, co = newest_verdict(evs, cid), common.company(evs, cid)
    c = dict(month=month, prepared=today.isoformat(), status="waiting", id=cid, ticker=co.get("ticker"), name=co.get("name"),
             verdict=dict(date=v["date"], kind=v.get("kind"), result=v.get("result"), file=v["file"], protocol=v.get("protocol")),
             picked=dict(formula="SHA-256 of month|ids, as a number, modulo the count", from_ids=left), new_round=new_round)
    _save(c)
    when = dt.date(today.year, today.month, 1).strftime("%B %Y")
    common.issue_once(TITLE.format(ticker=c["ticker"] or cid, month=when),
                      f"This month's AI check is ready: {c['name'] or cid}, judged again on the same evidence as its verdict of "
                      f"{v['date']}, and compared test by test. It starts only when you press Run on the desk's Automation tab "
                      "(Monthly AI check). It never changes a verdict or trades.", label="ai-check", state="open")
    print(f"prepared {month}: {c['ticker']} ({cid}); waiting for the owner's approval"); return c


def _busy():
    """Why the free AIs should go to real work instead, or None. Research running or waiting for a retry, or a
    write-up run going, comes first (the owner's rule: a check never takes free AI from research or write-ups)."""
    import common, research_queue
    if research_queue.waiting(common.events()):
        return "a company's research is waiting for the free AIs"
    if not (os.environ.get("GITHUB_REPOSITORY") and os.environ.get("GITHUB_TOKEN")):
        return None
    today = dt.date.today().isoformat()
    for wf in ("research.yml", "plain.yml"):
        try:
            runs = common.github(f"actions/workflows/{wf}/runs?per_page=20").get("workflow_runs", [])
        except (OSError, ValueError) as e:
            return f"couldn't see whether {wf} is running ({e})"
        if any(r["status"] in research_queue.ACTIVE for r in runs):
            return "research is running" if wf == "research.yml" else "the write-ups are being written"
        if wf == "research.yml" and any(r["created_at"][:10] == today for r in runs):
            return "a research run already used today's free allowance"
    return None


def compare(record, combo):
    """Test by test: the verdict on the record against the check's. Returns (tests, same overall call, share the same)."""
    import research
    keys = research.TEST_KEYS
    rec = {keys[t["id"] - 1]: t["result"] for t in record["combined"]["tests"]}
    got = {keys[t["id"] - 1]: t["result"] for t in combo["tests"]}
    tests = {k: dict(record=rec[k], check=got.get(k), same=rec[k] == got.get(k)) for k in rec}
    share = sum(t["same"] for t in tests.values()) / len(tests) if tests else 0
    return tests, record["combined"]["overall"] == combo["overall"], round(share, 3)


def _state_path(c):
    return os.path.join(DIR, c["month"] + "-state.json")


def _load_state(c, pack):
    """The check's finished parts from earlier days (the bots' tests and the review's steps), or None. The pack and the
    rules are left out of the file (the pack is saved beside the verdict) and put back here."""
    import research
    f = _state_path(c)
    if not os.path.exists(f):
        return None
    st = json.load(open(f))
    import models
    if st.get("code_versions") != [models.code_version()]:   # the rules, code or a prompt changed: parts judged under the old
        print("the rules or code changed since the check began; it starts afresh")   # version can't vouch for the new one
        return None
    return dict(st, pack=pack, protocol=research.PROTOCOL)


def _keep_state(c, st):
    os.makedirs(DIR, exist_ok=True)
    json.dump({k: v for k, v in st.items() if k not in ("pack", "protocol")}, open(_state_path(c), "w"), indent=1, ensure_ascii=False)


def run(scheduled=False):
    """The owner's button (scheduled=False) approves the check that waits, or starts again one left unfinished; the daily
    pass (scheduled=True) only carries on with approved ones. The oldest approved check runs first."""
    import models, outside, prompts, research, review
    today = dt.date.today().isoformat()
    past = checks()
    if not scheduled:
        c = next((c for c in reversed(past) if c["status"] == "waiting"), None) or \
            next((c for c in reversed(past) if c["status"] == "not finished"), None)
        if c:
            c.update(status="approved", approved=today, tries=[]); _save(c)
            _close_reminder(c)
    c = next((c for c in checks() if c["status"] == "approved"), None)
    if not c:
        waiting = any(x["status"] == "waiting" for x in past)
        print("the check waits for the owner's approval" if waiting else "no AI check is waiting"); return
    why = _busy()
    if why:
        c["last_note"] = f"{today}: not started, {why}; it tries again tomorrow"; _save(c); print(c["last_note"]); return
    try:
        prompts.ready()
    except prompts.Unavailable as e:
        c["last_note"] = f"{today}: {e}"; _save(c); sys.exit(str(e))
    c["tries"] = c.get("tries", []) + [today]
    record = json.load(open(os.path.join(ROOT, c["verdict"]["file"])))
    pack = json.load(open(os.path.join(os.path.dirname(os.path.join(ROOT, c["verdict"]["file"])), record["pack_file"])))
    kind = record.get("kind") or c["verdict"]["kind"]
    info, t0 = models.choose(), time.time()
    prompt = research.build_prompt(pack, kind)
    judged = record.get("judged_at") or {}
    st = _load_state(c, pack) or outside.new_state(kind, judged.get("date") or c["verdict"]["date"], judged.get("price"), pack,
                                                   research.PROTOCOL, PROTOCOL_VERSION, models.code_version())
    combo = rev = None
    try:
        research.run_models(prompt, kind, st=st)   # tests finished on an earlier day are kept and never asked again
        runs, used, writers = outside.runs_of(st)
        if len(runs) >= 3:
            first = research.combine(runs, pack, kind)
            combo, rev = research.reviewed(pack, first, used, kind, prompt, runs, tape=st["tape"], writers=writers)
    except (RuntimeError, review.Incomplete) as e:
        print("the check could not finish:", e)
    finally:
        _keep_state(c, st)
    if not combo:
        c["last_note"] = f"{today}: the free AIs stopped before the check was finished; the finished parts are kept"
        if len(c["tries"]) >= MAX_TRIES:
            c.update(status="not finished", last_note=c["last_note"] + f"; {MAX_TRIES} days tried, so it waits for the button again")
        _save(c); print(c["last_note"]); return
    tests, same_call, share = compare(record, combo)
    consensus = rev["outcome"] == "agreed"
    c.update(status="done", finished=today, minutes=round((time.time() - t0) / 60, 1), protocol=PROTOCOL_VERSION, code=models.code_version(),
             top_gemini=info.get("top_gemini"), top_openrouter=info.get("top_openrouter"), answered_by=used, written_by=writers,
             review=research.review_summary(rev), consensus=consensus, overall=dict(record=record["combined"]["overall"], check=combo["overall"]),
             tests=tests, same_share=share, matched=consensus and same_call and share >= MATCH,
             one_liners={research.TEST_KEYS[t["id"] - 1]: t.get("one_liner", "") for t in combo["tests"]})
    c.pop("last_note", None)
    _save(c)
    os.remove(_state_path(c))
    print(f"{c['month']} {c['ticker']}: record {c['overall']['record']}, check {c['overall']['check']}, "
          f"{sum(t['same'] for t in tests.values())} of {len(tests)} tests the same: {'MATCHED' if c['matched'] else 'DIFFERED'}")


def _close_reminder(c):
    import common
    if not (os.environ.get("GITHUB_REPOSITORY") and os.environ.get("GITHUB_TOKEN")):
        return
    try:
        for i in common.github("issues?labels=ai-check&state=open&per_page=100"):
            if i["title"].startswith("AI check waiting for your approval:"):
                common.github(f"issues/{i['number']}", "PATCH", {"state": "closed", "state_reason": "completed"})
    except (OSError, ValueError) as e:
        print("couldn't close the reminder:", e)


def latest():
    """The newest finished check, or None."""
    return next((c for c in reversed(checks()) if c["status"] == "done"), None)


if __name__ == "__main__":
    step = (sys.argv[1:] or ["prepare"])[0]
    {"prepare": prepare, "run": run, "resume": lambda: run(scheduled=True)}[step]()
