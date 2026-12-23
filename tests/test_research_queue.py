"""Research that stopped after a draw is retried once a day, one company at a time, never on a day another research run
already has the free allowance; automatic tries stop after MAX_AUTO_TRIES; the desk's button allows one try per press."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "jobs"))
import research_queue as rq


def evs():
    return [dict(type="draw", id="A", ticker="AAA", name="A Co", date="2026-12-18"),
            dict(type="draw", id="B", ticker="BBB", name="B Co", date="2026-12-19"),
            dict(type="draw", id="T", ticker="TTT", name="Test", date="2026-12-01", test_fixture=True),
            dict(type="draw", id="C", ticker="CCC", name="C Co", date="2026-12-10"),
            dict(type="ai_verdict", id="C", kind="entry"),
            dict(type="draw", id="D", ticker="DDD", name="D Co", date="2026-12-11"),
            dict(type="ai_no_consensus", id="D", kind="entry")]


def test_only_real_draws_without_any_verdict_wait():
    assert [w["id"] for w in rq.waiting(evs())] == ["A", "B"]


def test_one_company_a_day_longest_waiting_first():
    start, _, q = rq.plan({}, rq.waiting(evs()), [], "2026-12-23")
    assert start == ["A"] and q["waiting"][0]["tries"] == ["2026-12-23"] and q["waiting"][0]["next_try"] is None
    assert q["waiting"][1]["next_try"] == "2026-12-24T08:30:00Z"
    start, _, q2 = rq.plan(q, rq.waiting(evs()), [], "2026-12-24")
    assert start == ["B"]                      # never tried goes before the one tried yesterday
    start, _, _ = rq.plan(q2, rq.waiting(evs()), [], "2026-12-25")
    assert start == ["A"]


def test_leaves_the_allowance_to_a_run_already_going_or_started_today():
    start, notes, q = rq.plan({}, rq.waiting(evs()), [("in_progress", "2026-12-22", "Research X (entry)")], "2026-12-23")
    assert start == [] and "already going" in notes[0] and all(r["next_try"] for r in q["waiting"])
    start, notes, _ = rq.plan({}, rq.waiting(evs()), [("completed", "2026-12-23", "Research X")], "2026-12-23")
    assert start == [] and "already started today" in notes[0]


def test_automatic_tries_stop_and_say_so():
    q, days = {}, ["2026-12-%02d" % d for d in range(20, 32)]
    starts = []
    for d in days:
        s, _, q = rq.plan(q, rq.waiting(evs())[:1], [], d)
        starts += s
    assert len(starts) == rq.MAX_AUTO_TRIES
    r = q["waiting"][0]
    assert r["stopped"] and r["next_try"] is None and "stopped" in r["why"]


def test_button_press_one_try_even_past_the_limit_but_not_while_running():
    q = {"waiting": [dict(id="A", tries=["x"] * 5, auto=rq.MAX_AUTO_TRIES, first_seen="2026-12-18")]}
    start, _, q2 = rq.plan(q, rq.waiting(evs())[:1], [], "2026-12-30", asked=["A"], scheduled=False)
    assert start == ["A"] and q2["waiting"][0]["auto"] == rq.MAX_AUTO_TRIES   # a press doesn't use an automatic try
    start, notes, _ = rq.plan(q, rq.waiting(evs())[:1], [("in_progress", "2026-12-30", "Research A (entry)")], "2026-12-30", asked=["A"], scheduled=False)
    assert start == [] and "already running" in notes[0]
    start, notes, _ = rq.plan({}, rq.waiting(evs()), [], "2026-12-30", asked=["C"], scheduled=False)
    assert start == [] and "no longer waiting" in notes[0]


def test_nothing_waiting():
    start, _, q = rq.plan({}, [], [], "2026-12-23")
    assert start == [] and q["waiting"] == []


def test_an_uploaded_answer_starts_its_own_company_or_waits_for_the_run_going(monkeypatch, tmp_path):
    """The desk's upload (requests/research/<id>-own-<kind>.json) starts that company's research, a review too; while it is
    already running the request stays for the next look, and it never uses up an automatic try."""
    import json
    cid, runs, sent = "CIK0009999999", [], []
    monkeypatch.setattr(rq, "events", lambda: []); monkeypatch.setattr(rq, "research_runs", lambda: list(runs))
    monkeypatch.setattr(rq, "github", lambda path, method="GET", body=None: sent.append(body["inputs"]))
    monkeypatch.setattr(rq, "ROOT", str(tmp_path)); monkeypatch.setattr(rq, "REQUESTS", str(tmp_path / "req")); monkeypatch.setattr(rq, "QUEUE", str(tmp_path / "data" / "q.json"))
    monkeypatch.setenv("GITHUB_EVENT_NAME", "push")
    f = tmp_path / "req" / f"{cid}-own-review.json"
    f.parent.mkdir(); f.write_text(json.dumps(dict(id=cid, at="2026-12-23T00:00:00Z", own="review")))
    runs.append(("in_progress", "2026-12-23", f"Research {cid} (review)")); rq.main()
    assert sent == [] and f.exists()
    runs.clear(); rq.main()
    assert sent == [{"id": cid, "kind": "review"}] and not f.exists()
