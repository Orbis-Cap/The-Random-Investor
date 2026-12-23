"""The job that sends a refused upload again: only when the live site is behind, and never the same broken build."""
import os, sys, time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "jobs"))
import vercel_upload as u


def look(live="old", found=(), same=False, answer=(False, "refused")):
    """One step against an imitation of Vercel. Returns (outcome, commits sent)."""
    sent = []

    def ask(path, method="GET"):
        if path.startswith("/v13/"):
            return dict(id="live", projectId="p", meta=dict(githubCommitSha=live))
        return dict(deployments=list(found), pagination={})

    def send(project, sha):
        sent.append(sha)
        return answer
    return u.step(ask, lambda: "new", lambda sha: same, send), sent


def ver(state, age=0):
    return dict(uid="x", created=(time.time() - age) * 1000, readyState=state, target="production", meta=dict(githubCommitSha="new"))


def test_a_refused_upload_is_sent_again_with_the_newest_main():
    assert look() == ("wait", ["new"])


@pytest.mark.parametrize("case, outcome", [
    (dict(live="new"), "done"),                               # already live
    (dict(same=True), "done"),                                # only generated files differ
    (dict(found=[ver("BUILDING")]), "wait"),                  # Vercel took it meanwhile
    (dict(found=[ver("READY")]), "wait"),                     # built, about to go live
    (dict(found=[ver("READY", age=3600)]), "failed"),         # an older version was pinned
    (dict(found=[ver("ERROR")]), "failed"),                   # a broken build is not sent again
    (dict(live=""), "failed"),                                # unknown live version
])
def test_nothing_is_sent_otherwise(case, outcome):
    assert look(**case) == (outcome, [])


def test_it_looks_every_five_minutes_until_done():
    answers, slept = iter(["wait", OSError("cut off"), "wait", "done"]), []

    def step():
        a = next(answers)
        if isinstance(a, Exception):
            raise a
        return a
    assert u.run(step=step, sleep=slept.append, clock=lambda: 0) == "done"
    assert slept == [300, 300, 300]


def test_it_stops_before_github_would_stop_it():
    now = [0]
    assert u.run(step=lambda: "wait", sleep=lambda s: now.__setitem__(0, now[0] + s), clock=lambda: now[0]) == "wait"
    assert now[0] <= u.LASTS
