"""Keeps two versions of the site on Vercel, the live one and one backup, and deletes the rest (vercel-tidy.yml, after every upload).

  python3 jobs/vercel_tidy.py          delete
  python3 jobs/vercel_tidy.py --list   only say what would go

Kept: the version visitors see now, whatever its age, the newest other finished one as its backup, and any still being built.
Everything else goes: older, failed, blocked, cancelled and preview versions. Nothing is deleted unless Vercel first says which
version is live and that version is on the list read here.
Vercel keeps a deleted version restorable for a day or more (Settings, Security, Recently Deleted Deployments).
VERCEL_TOKEN is an Actions secret that reaches this one project. Without it the job does nothing.
"""
import json, os, sys, time, urllib.error, urllib.parse, urllib.request

API = "https://api.vercel.com"
KEEP = 2   # the live version and one backup
UNFINISHED = {"BUILDING", "INITIALIZING", "QUEUED"}
PAUSE, WAITS = 60, 12   # Vercel allows 200 deletions in ten minutes: when it says no, wait up to 12 minutes in all


def host():
    return urllib.parse.urlparse(os.environ.get("SITE_URL") or "https://the-random-investor.vercel.app").netloc


def ask(path, method="GET", sleep=time.sleep):
    for n in range(WAITS + 1):
        req = urllib.request.Request(API + path, method=method, headers={"Authorization": "Bearer " + os.environ["VERCEL_TOKEN"]})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code != 429 or n == WAITS:
                raise
            sleep(PAUSE)


def versions(project, ask=ask):
    out, until = {}, ""
    while True:
        got = ask(f"/v7/deployments?projectId={project}&limit=100{until}")
        fresh = [d for d in got["deployments"] if d["uid"] not in out]
        out.update({d["uid"]: d for d in fresh})
        after = (got.get("pagination") or {}).get("next")
        if not after or not fresh:
            return sorted(out.values(), key=lambda d: -d["created"])
        until = f"&until={after}"


def to_delete(found, live):
    """The versions that go, oldest first."""
    if live not in {d["uid"] for d in found}:
        raise SystemExit("The live version isn't on Vercel's list, so nothing was deleted.")
    ready = [d["uid"] for d in found if d["readyState"] == "READY" and d.get("target") == "production"]
    keep = {live, *([live] + [u for u in ready if u != live])[:KEEP]}
    return [d for d in reversed(found) if d["uid"] not in keep and d["readyState"] not in UNFINISHED]


def line(d):
    return " ".join([d["uid"], d["readyState"], time.strftime("%Y-%m-%d %H:%M", time.gmtime(d["created"] / 1000)), (d.get("meta") or {}).get("githubCommitSha", "")[:7]])


def main(ask=ask, only_list=False):
    live = ask(f"/v13/deployments/{host()}")
    found = versions(live["projectId"], ask)
    gone = to_delete(found, live["id"])
    print(f"{len(found)} versions, {len(gone)} to delete, {len(found) - len(gone)} stay")
    going = {d["uid"] for d in gone}
    for d in found:
        if d["uid"] not in going:
            print("stays:", line(d), "(live)" if d["uid"] == live["id"] else "")
    for d in gone:
        if not only_list:
            try:
                ask(f"/v13/deployments/{d['uid']}", "DELETE")
            except urllib.error.HTTPError as e:
                if e.code not in (404, 410):   # already gone
                    raise
        print("would go:" if only_list else "deleted:", line(d))


if __name__ == "__main__":
    if not os.environ.get("VERCEL_TOKEN"):
        print("No VERCEL_TOKEN secret: nothing to do.")
    else:
        main(only_list="--list" in sys.argv)
