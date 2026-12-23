"""The job that deletes old site versions on Vercel: it never touches the live one, and keeps the newest six."""
import os, sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "jobs"))
import vercel_tidy as v


def ver(n, state="READY", target="production"):
    return dict(uid=f"d{n}", created=n, readyState=state, target=target)


def ids(rows):
    return [d["uid"] for d in rows]


NEWEST_FIRST = [ver(n) for n in range(10, 0, -1)]


def test_the_newest_six_stay():
    assert ids(v.to_delete(NEWEST_FIRST, "d10")) == ["d1", "d2", "d3", "d4"]


def test_an_older_live_version_is_never_deleted():
    assert ids(v.to_delete(NEWEST_FIRST, "d2")) == ["d1", "d3", "d4", "d5"]


def test_failed_and_preview_versions_go_and_unfinished_ones_stay():
    found = [ver(9, "BUILDING"), ver(8, "ERROR"), ver(7, "CANCELED"), ver(6, target=None), ver(5)]
    assert ids(v.to_delete(found, "d5")) == ["d6", "d7", "d8"]


def test_nothing_goes_when_the_live_version_is_unknown():
    with pytest.raises(SystemExit):
        v.to_delete(NEWEST_FIRST, "other")


def fake(calls):
    def ask(path, method="GET"):
        calls.append((method, path))
        if method == "DELETE":
            return {}
        if path.startswith("/v13/deployments/"):
            return dict(id="d10", projectId="p")
        if "until=" in path:
            return dict(deployments=NEWEST_FIRST[4:], pagination=dict(next=None))
        return dict(deployments=NEWEST_FIRST[:5], pagination=dict(next=6))   # d6 is on both pages
    return ask


def test_every_page_is_read_and_only_the_old_ones_are_deleted(monkeypatch):
    monkeypatch.delenv("SITE_URL", raising=False)
    calls = []
    v.main(fake(calls))
    assert calls[0] == ("GET", "/v13/deployments/the-random-investor.vercel.app")
    assert [p.rsplit("/", 1)[1] for m, p in calls if m == "DELETE"] == ["d1", "d2", "d3", "d4"]


def test_listing_deletes_nothing():
    calls = []
    v.main(fake(calls), only_list=True)
    assert not [c for c in calls if c[0] == "DELETE"]
