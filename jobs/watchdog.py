"""Watchdog (B9): a failed job or a missed run opens one GitHub issue.

  python3 jobs/watchdog.py failed <workflow name> <run url> <conclusion>
      Called by watchdog.yml when a watched workflow finishes badly. One issue per workflow
      per day; later failures that day are added as comments.
  python3 jobs/watchdog.py missed
      Hourly. For every scheduled job, works out when it last should have run and checks that a
      run of it finished successfully after that. Grace: 3 hours. One issue per missed slot.

Issues carry the label "watchdog", so an issue that was closed is not opened again.
When a workflow's schedule (its cron) changes, change WATCHED with it: tests/test_backend_edges.py compares the two.
"""
import datetime as dt, json, os, sys, urllib.parse
from common import ROOT, get, github, issue_once

GRACE = dt.timedelta(hours=3)
START = dt.datetime(2026, 12, 11, 12, 0, tzinfo=dt.timezone.utc)   # slots before the watchdog existed are not checked
# workflow file -> (name for the issue, slots). A slot is (weekdays 0=Mon, hour, minute) in UTC,
# or ("monthly", day, hour, minute). Only the first daily pass counts: the later passes are top-ups.
WATCHED = {
    "daily.yml": ("Daily record", [((0, 1, 2, 3, 4), 21, 45)]),
    "weekly.yml": ("Weekly universe and draw", [((0, 1, 2, 3, 4, 5, 6), 14, 15)]),
    "archive.yml": ("Monthly archive and mirrors", [("monthly", 1, 6, 0)]),
    "backup.yml": ("Weekly backup", [((6,), 4, 0)]),
    # the safety net for research that stopped when the free AIs ran out: if it stops, nothing else starts that research
    "research-retry.yml": ("Research retry", [((0, 1, 2, 3, 4, 5, 6), 8, 30)]),
}


def last_slot(slots, now):
    """The latest scheduled time at or before now - GRACE."""
    edge, best = now - GRACE, None
    for back in range(0, 40):
        day = (edge - dt.timedelta(days=back)).date()
        for s in slots:
            if s[0] == "monthly":
                if day.day != s[1]:
                    continue
                t = dt.datetime(day.year, day.month, day.day, s[2], s[3], tzinfo=dt.timezone.utc)
            else:
                if day.weekday() not in s[0]:
                    continue
                t = dt.datetime(day.year, day.month, day.day, s[1], s[2], tzinfo=dt.timezone.utc)
            if t <= edge and (best is None or t > best):
                best = t
        if best:
            return best
    return None


WAITING = ("GitHub cancelled it, either by hand or because too many runs were waiting to write to the record. "
           "If you cancelled it yourself, close this issue. Otherwise: ")


def failed(name, url, conclusion):
    day = dt.datetime.now(dt.timezone.utc).date().isoformat()
    title = f"{name} failed on {day} (UTC)"
    body = f"The {name} run ended with **{conclusion}**: {url}\n" + (WAITING if conclusion == "cancelled" else "") + "Read the log, fix the cause, then run it again from the Actions tab. The record is untouched: a failed run never half-writes the log."
    for i in github("issues?labels=watchdog&state=open&per_page=100"):
        if i["title"] == title:
            github(f"issues/{i['number']}/comments", "POST", {"body": f"Failed again ({conclusion}): {url}"})
            print("commented on:", title); return
    issue_once(title, body, "watchdog")


def live_site_behind(now=None, fetch=None):
    """A deploy that Vercel refused (its daily limit) or that failed leaves the live site on an older record while
    every job looks green. The site's data names the record head it was built from; if the live one differs from
    main's for more than the grace time, open one issue."""
    now, fetch = now or dt.datetime.now(dt.timezone.utc), fetch or get
    try:
        ours = json.load(open(os.path.join(ROOT, "site", "data", "site.json")))["meta"]
    except (OSError, ValueError, KeyError):
        return None
    built = dt.datetime.fromisoformat(ours["built"].replace("Z", "+00:00"))
    if now - built < GRACE:
        return None                       # main's newest build may still be deploying
    url = (os.environ.get("SITE_URL") or "https://the-random-investor.vercel.app").rstrip("/") + "/data/site.json?watchdog=" + now.strftime("%Y%m%d%H%M")
    try:
        live = fetch(url)["meta"]
    except Exception as e:
        issue_once("The live site couldn't be reached", label="watchdog", body=f"{url} answered: {str(e)[:300]}")
        return False
    if live.get("head") == ours.get("head"):
        print("ok: the live site shows the record as on main"); return True
    issue_once(f"The live site is behind the record ({live.get('built', '?')[:10]})", label="watchdog",
               body=f"The live site was built {live.get('built')} from record entry {live.get('events')}; main was built {ours['built']} from "
                    f"entry {ours.get('events')}. Most likely Vercel refused or failed the deploy (the free plan allows 100 deploys a day; "
                    "every push to main counts). The Upload retry job sends the newest version again every five minutes; if it failed too, its log says why.")
    return False


def missed(now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    for wf, (name, slots) in WATCHED.items():
        slot = last_slot(slots, now)
        if not slot or slot < START:
            continue
        since = (slot - dt.timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
        runs = github(f"actions/workflows/{wf}/runs?status=success&per_page=5&created=" + urllib.parse.quote(">=" + since))
        if runs.get("total_count", 0):
            print(f"ok: {name} ran after {slot:%Y-%m-%d %H:%M} UTC"); continue
        title = f"{name} missed its {slot:%Y-%m-%d %H:%M} UTC run"
        issue_once(title, label="watchdog", body=f"No successful {name} run since {slot:%Y-%m-%d %H:%M} UTC (3 hours' grace). GitHub sometimes drops scheduled runs, and it pauses them in a repository with no activity for 60 days. Run it from the Actions tab (Run workflow).")


if __name__ == "__main__":
    if sys.argv[1:2] == ["failed"]:
        failed(*sys.argv[2:5])
    else:
        missed()
        live_site_behind()
