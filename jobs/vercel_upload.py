"""Sends the newest main to Vercel again when Vercel refused it (vercel-retry.yml).

  python3 jobs/vercel_upload.py          try every five minutes until the live site matches main
  python3 jobs/vercel_upload.py --once   one try

The free plan allows 100 uploads a day and refuses the rest. A refused upload is never tried again by Vercel itself, so
without this the site would stay behind until the next change. A place frees up about every quarter of an hour, and a
refused try takes none. Only the newest main is sent, and only when the live version differs from it in something
Vercel would build (tools/vercel_ignore.sh decides, as for every other upload). A build that failed is not sent again:
the job fails instead, and the watchdog opens an issue.
"""
import json, os, subprocess, sys, time, urllib.error, urllib.request

from common import ROOT
from vercel_tidy import API, UNFINISHED, ask, host, versions

EVERY = 300
LASTS = 5.5 * 3600   # GitHub stops a job after six hours; the hourly run carries on


def newest_main():
    subprocess.run(["git", "fetch", "-q", "origin", "main"], cwd=ROOT, check=True)
    subprocess.run(["git", "checkout", "-q", "--detach", "FETCH_HEAD"], cwd=ROOT, check=True)
    return subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, check=True, capture_output=True, text=True).stdout.strip()


def nothing_new(live_sha):
    """True when Vercel itself would skip this commit after the live one."""
    return subprocess.run(["sh", "tools/vercel_ignore.sh"], cwd=ROOT, env={**os.environ, "VERCEL_GIT_PREVIOUS_SHA": live_sha}).returncode == 0


def sha_of(d):
    return (d.get("meta") or {}).get("githubCommitSha") or (d.get("gitSource") or {}).get("sha") or ""


def upload(project, sha):
    """Ask for one production upload of this commit. Returns (accepted, what Vercel said)."""
    body = dict(name="the-random-investor", project=project, target="production",
                gitSource=dict(type="github", repoId=int(os.environ["GITHUB_REPOSITORY_ID"]), ref="main", sha=sha))
    req = urllib.request.Request(API + "/v13/deployments", method="POST", data=json.dumps(body).encode(),
                                 headers={"Authorization": "Bearer " + os.environ["VERCEL_TOKEN"], "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return True, json.load(r)["id"]
    except urllib.error.HTTPError as e:
        said = e.read().decode("utf-8", "replace")[:400]
        if e.code != 429 and "api-deployments" not in said:
            raise SystemExit(f"Vercel answered {e.code}: {said}")
        return False, said


def step(ask=ask, main=newest_main, same=nothing_new, send=upload):
    """One look: "done", "failed", or "wait" (building, refused, or just sent)."""
    sha, live = main(), ask(f"/v13/deployments/{host()}")
    if not sha_of(live):   # sending without knowing what is live could send the same commit again and again
        print("Vercel doesn't say which commit is live, so nothing was sent"); return "failed"
    if sha_of(live) == sha or same(sha_of(live)):
        print("The live site matches main", sha[:7]); return "done"
    mine = [d for d in versions(live["projectId"], ask) if sha_of(d) == sha]
    if any(d["readyState"] in UNFINISHED for d in mine):
        print("Vercel is building", sha[:7]); return "wait"
    ready = [d for d in mine if d["readyState"] == "READY" and d.get("target") == "production"]
    if ready:   # it becomes the live version within a minute, unless someone pinned an older one on Vercel
        print(sha[:7], "is built but isn't the live version yet")
        return "failed" if time.time() - ready[0]["created"] / 1000 > 900 else "wait"
    if any(d["readyState"] == "ERROR" for d in mine):
        print("Vercel's build of", sha[:7], "failed: see its log on Vercel"); return "failed"
    ok, said = send(live["projectId"], sha)
    print(time.strftime("%H:%M", time.gmtime()), "sent" if ok else "refused", sha[:7], said, flush=True)
    return "wait"


def run(once=False, step=step, sleep=time.sleep, clock=time.time):
    end, last = clock() + LASTS, None
    while True:
        try:
            last = step()
        except (OSError, ValueError) as e:   # a dropped connection: the next look tries again
            print("no answer:", e, flush=True); last = "wait"
        if last != "wait" or once or clock() + EVERY > end:
            return last
        sleep(EVERY)


if __name__ == "__main__":
    if not os.environ.get("VERCEL_TOKEN"):
        print("No VERCEL_TOKEN secret: nothing to do."); sys.exit()
    sys.exit(run("--once" in sys.argv) == "failed")
