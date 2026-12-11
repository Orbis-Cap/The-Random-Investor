"""Watchdog (REQUIREMENTS B9): a failed job or a missed run opens one GitHub issue.

  python3 jobs/watchdog.py failed <workflow name> <run url> <conclusion>
      Called by watchdog.yml when a watched workflow finishes badly. One issue per workflow
      per day; later failures that day are added as comments.
  python3 jobs/watchdog.py missed
      Hourly. For every scheduled job, works out when it last should have run and checks that a
      run of it finished successfully after that. Grace: 3 hours. One issue per missed slot.

Issues carry the label "watchdog", so an issue that was closed is not opened again.
"""
import datetime as dt, json, os, sys, urllib.parse, urllib.request

GRACE = dt.timedelta(hours=3)
START = dt.datetime(2026, 12, 11, 12, 0, tzinfo=dt.timezone.utc)   # slots before the watchdog existed are not checked
# workflow file -> (name for the issue, slots). A slot is (weekdays 0=Mon, hour, minute) in UTC,
# or ("monthly", day, hour, minute). Only the first daily pass counts: the later passes are top-ups.
WATCHED = {
    "daily.yml": ("Daily record", [((0, 1, 2, 3, 4), 21, 45)]),
    "weekly.yml": ("Weekly universe and draw", [((4,), 22, 30), ((0,), 14, 15)]),
    "archive.yml": ("Monthly archive and mirrors", [("monthly", 1, 6, 0)]),
}


def api(path, method="GET", body=None):
    repo, tok = os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_TOKEN"]
    req = urllib.request.Request(f"https://api.github.com/repos/{repo}/{path}", method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": f"Bearer {tok}", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req) as r:
        return json.load(r)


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


def watchdog_titles():
    out = set()
    for page in range(1, 6):
        got = api(f"issues?labels=watchdog&state=all&per_page=100&page={page}")
        out |= {i["title"] for i in got}
        if len(got) < 100:
            break
    return out


def open_issue(title, body):
    if title in watchdog_titles():
        print("already reported:", title); return None
    print("opening:", title)
    return api("issues", "POST", {"title": title, "body": body, "labels": ["watchdog"]})


def failed(name, url, conclusion):
    day = dt.datetime.now(dt.timezone.utc).date().isoformat()
    title = f"{name} failed on {day} (UTC)"
    body = f"The {name} run ended with **{conclusion}**: {url}\nRead the log, fix the cause, then run it again from the Actions tab. The record is untouched: a failed run never half-writes the log."
    for i in api("issues?labels=watchdog&state=open&per_page=100"):
        if i["title"] == title:
            api(f"issues/{i['number']}/comments", "POST", {"body": f"Failed again ({conclusion}): {url}"})
            print("commented on:", title); return
    open_issue(title, body)


def missed(now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    for wf, (name, slots) in WATCHED.items():
        slot = last_slot(slots, now)
        if not slot or slot < START:
            continue
        since = (slot - dt.timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
        runs = api(f"actions/workflows/{wf}/runs?status=success&per_page=5&created=" + urllib.parse.quote(">=" + since))
        if runs.get("total_count", 0):
            print(f"ok: {name} ran after {slot:%Y-%m-%d %H:%M} UTC"); continue
        title = f"{name} missed its {slot:%Y-%m-%d %H:%M} UTC run"
        open_issue(title, f"No successful {name} run since {slot:%Y-%m-%d %H:%M} UTC (3 hours' grace). GitHub sometimes drops scheduled runs, and it pauses them in a repository with no activity for 60 days. Run it from the Actions tab (Run workflow).")


if __name__ == "__main__":
    if sys.argv[1:2] == ["failed"]:
        failed(*sys.argv[2:5])
    else:
        missed()
