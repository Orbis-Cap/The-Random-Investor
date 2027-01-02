"""The monthly AI check (jobs/calibrate.py, protocol 4b): the month-end pick from the Warren-Charlie holdings, no company
twice in a round, the owner's approval before any AI is asked, giving way to research, the test-by-test comparison,
and the "checked" mark. No AI and no network is asked."""
import datetime as dt, json, os
import pytest
import calibrate, common, models


def verdict(cid, file):
    return dict(type="ai_verdict", id=cid, date="2026-12-30", kind="review", result="hold", file=file, protocol="6.5")


@pytest.fixture
def world(tmp_path, monkeypatch):
    """Three Warren-Charlie holdings with a verdict file each, in a throwaway folder."""
    ids = ["CIK0000000001", "CIK0000000002", "CIK0000000003"]
    evs = []
    for cid in ids:
        d = tmp_path / "research" / cid; d.mkdir(parents=True)
        (d / "2026-12-30-review.json").write_text("{}")
        evs.append(verdict(cid, f"research/{cid}/2026-12-30-review.json"))
    monkeypatch.setattr(calibrate, "ROOT", str(tmp_path))
    monkeypatch.setattr(calibrate, "DIR", str(tmp_path / "research" / "calibration" / "monthly"))
    monkeypatch.setattr(common, "held", lambda e, p: set(ids) if p == "wc" else set())
    monkeypatch.setattr(common, "company", lambda e, cid: dict(ticker="T" + cid[-1], name="Company " + cid[-1]))
    monkeypatch.setattr(common, "issue_once", lambda *a, **k: True)
    return evs, ids


def test_prepared_only_on_the_last_day_and_once(world):
    evs, ids = world
    assert calibrate.prepare(dt.date(2027, 1, 30), evs) is None
    c = calibrate.prepare(dt.date(2027, 1, 31), evs)
    assert c["status"] == "waiting" and c["id"] in ids and c["verdict"]["file"].endswith("2026-12-30-review.json")
    assert calibrate.prepare(dt.date(2027, 1, 31), evs) is None          # one check a month
    assert calibrate.prepare(dt.date(2028, 2, 29), evs)["month"] == "2028-02"   # a leap year's month end


def test_every_holding_has_a_turn_before_any_repeats(world):
    evs, ids = world
    days = [dt.date(2027, m, 1) - dt.timedelta(days=1) for m in range(2, 8)]   # six month ends
    got = [calibrate.prepare(d, evs)["id"] for d in days]
    assert sorted(got[:3]) == ids and sorted(got[3:]) == ids
    assert calibrate.checks()[3]["new_round"] is True


def test_the_pick_can_be_redone_by_anyone(world):
    import hashlib
    evs, ids = world
    c = calibrate.prepare(dt.date(2027, 1, 31), evs)
    h = int(hashlib.sha256(("2027-01|" + ",".join(ids)).encode()).hexdigest(), 16)
    assert c["id"] == ids[h % 3] and c["picked"]["from_ids"] == ids


def test_nothing_held_means_no_check(world, monkeypatch):
    evs, _ = world
    monkeypatch.setattr(common, "held", lambda e, p: set())
    assert calibrate.prepare(dt.date(2027, 1, 31), evs)["status"] == "nothing held"


def test_the_daily_pass_never_starts_a_check_the_owner_has_not_approved(world, monkeypatch):
    evs, _ = world
    calibrate.prepare(dt.date(2027, 1, 31), evs)
    monkeypatch.setattr(calibrate, "_busy", lambda: pytest.fail("an AI check was started without the owner's approval"))
    calibrate.run(scheduled=True)
    assert calibrate.checks()[0]["status"] == "waiting"


def test_approval_waits_while_research_needs_the_free_ais(world, monkeypatch):
    evs, _ = world
    calibrate.prepare(dt.date(2027, 1, 31), evs)
    monkeypatch.setattr(calibrate, "_busy", lambda: "research is running")
    calibrate.run()
    c = calibrate.checks()[0]
    assert c["status"] == "approved" and "research is running" in c["last_note"] and not c.get("tries")


def test_compared_test_by_test_and_never_recorded(world, monkeypatch, tmp_path):
    import research
    evs, _ = world
    c = calibrate.prepare(dt.date(2027, 1, 31), evs)
    keys = research.TEST_KEYS[:6]
    rec = dict(kind="review", pack_file="2026-12-30-pack.json",
               combined=dict(overall="hold", tests=[dict(id=i + 1, result="pass") for i in range(6)]))
    d = tmp_path / "research" / c["id"]
    (d / "2026-12-30-review.json").write_text(json.dumps(rec)); (d / "2026-12-30-pack.json").write_text("{}")
    got = dict(overall="exit", tests=[dict(id=i + 1, result="fail" if i == 5 else "pass", one_liner="x") for i in range(6)])
    import prompts
    monkeypatch.setattr(calibrate, "_busy", lambda: None)
    monkeypatch.setattr(prompts, "ready", lambda: None)
    monkeypatch.setattr(models, "choose", lambda: dict(top_gemini="g", top_openrouter="o", chain=[]))
    monkeypatch.setattr(research, "build_prompt", lambda pack, kind: "prompt")
    import outside
    monkeypatch.setattr(research, "run_models", lambda *a, **k: None)
    monkeypatch.setattr(outside, "runs_of", lambda st: ([{}, {}, {}], ["gemini:g"], ["gemini:g"]))
    monkeypatch.setattr(research, "combine", lambda runs, pack, kind: got)
    monkeypatch.setattr(research, "reviewed", lambda *a, **k: (got, dict(outcome="agreed")))
    monkeypatch.setattr(research, "review_summary", lambda rev: dict(outcome="agreed"))
    monkeypatch.setattr(common, "add", lambda *a, **k: pytest.fail("a check wrote to the record"))
    calibrate.run()
    c = calibrate.checks()[0]
    assert c["status"] == "done" and c["matched"] is False and c["same_share"] == round(5 / 6, 3)
    assert c["tests"][keys[5]] == dict(record="pass", check="fail", same=False)
    assert c["overall"] == dict(record="hold", check="exit")
    assert not os.path.exists(calibrate._state_path(c))     # the kept parts go once the check is done


def _ready(world, monkeypatch, tmp_path):
    import models as m, prompts, research
    evs, _ = world
    c = calibrate.prepare(dt.date(2027, 1, 31), evs)
    rec = dict(kind="review", pack_file="p.json", judged_at=dict(date="2026-12-30", price=342.0),
               combined=dict(overall="hold", tests=[dict(id=i + 1, result="pass") for i in range(6)]))
    d = tmp_path / "research" / c["id"]
    (d / "2026-12-30-review.json").write_text(json.dumps(rec)); (d / "p.json").write_text("{}")
    monkeypatch.setattr(calibrate, "_busy", lambda: None)
    monkeypatch.setattr(prompts, "ready", lambda: None)
    monkeypatch.setattr(m, "choose", lambda: dict(top_gemini="g", top_openrouter="o", chain=[]))
    monkeypatch.setattr(m, "code_version", lambda: "abc")
    monkeypatch.setattr(research, "build_prompt", lambda pack, kind: "prompt")
    return c


def test_an_unfinished_check_keeps_its_finished_parts_for_the_next_day(world, monkeypatch, tmp_path):
    import outside, research
    _ready(world, monkeypatch, tmp_path)
    seen = []

    def bots(prompt, kind, st=None):   # each day one more bot finishes; what earlier days finished must be there
        seen.append(sorted(st["runs"]))
        st["runs"][f"bot{len(st['runs'])}"] = {"done": True}
    monkeypatch.setattr(research, "run_models", bots)
    monkeypatch.setattr(outside, "runs_of", lambda st: ([{}] * len(st["runs"]), ["gemini:g"], ["gemini:g"]) if len(st["runs"]) < 3 else
                        pytest.fail("not reached"))
    calibrate.run(); calibrate.run(scheduled=True)
    assert seen == [[], ["bot0"]]
    c = calibrate.checks()[0]
    assert c["status"] == "approved" and len(c["tries"]) == 2 and "kept" in c["last_note"]
    kept = json.load(open(calibrate._state_path(c)))
    assert sorted(kept["runs"]) == ["bot0", "bot1"] and "pack" not in kept and "protocol" not in kept


def test_the_button_starts_again_a_check_left_unfinished(world, monkeypatch, tmp_path):
    import outside, research
    _ready(world, monkeypatch, tmp_path)
    monkeypatch.setattr(research, "run_models", lambda *a, **k: None)
    monkeypatch.setattr(outside, "runs_of", lambda st: ([], [], []))
    for _ in range(calibrate.MAX_TRIES):
        calibrate.run(scheduled=True) if calibrate.checks()[0]["status"] == "approved" else calibrate.run()
    assert calibrate.checks()[0]["status"] == "not finished"
    calibrate.run(scheduled=True)                          # the daily pass leaves it alone
    assert calibrate.checks()[0]["status"] == "not finished"
    calibrate.run()                                        # the owner's button takes it up again, with fresh tries
    c = calibrate.checks()[0]
    assert c["status"] == "approved" and len(c["tries"]) == 1


def test_an_older_approved_check_runs_before_a_newer_one(world, monkeypatch, tmp_path):
    import outside, research
    c = _ready(world, monkeypatch, tmp_path)
    c.update(status="approved", tries=[]); calibrate._save(c)
    evs, _ = world
    calibrate.prepare(dt.date(2027, 2, 28), evs)
    ran = []
    monkeypatch.setattr(research, "run_models", lambda *a, **k: None)
    monkeypatch.setattr(outside, "runs_of", lambda st: ran.append(1) or ([], [], []))
    calibrate.run(scheduled=True)
    got = {x["month"]: x for x in calibrate.checks()}
    assert ran and got["2027-01"]["tries"] and got["2027-02"]["status"] == "waiting"


def test_the_mark_needs_a_matching_check_on_todays_code(monkeypatch):
    info = dict(top_gemini="g", top_openrouter="o")
    monkeypatch.setattr(models, "code_version", lambda: "abc")
    for check, want in [(None, False), (dict(matched=True, code="abc", top_gemini="g", top_openrouter="o"), True),
                        (dict(matched=False, code="abc", top_gemini="g", top_openrouter="o"), False),
                        (dict(matched=True, code="old", top_gemini="g", top_openrouter="o"), False),
                        (dict(matched=True, code="abc", top_gemini="other", top_openrouter="o"), False)]:
        monkeypatch.setattr(calibrate, "latest", lambda c=check: c)
        assert models.calibrated(info) is want


def test_a_change_of_rules_or_code_starts_an_unfinished_check_afresh(world, monkeypatch, tmp_path):
    import models as m, outside, research
    _ready(world, monkeypatch, tmp_path)
    seen = []

    def bots(prompt, kind, st=None):
        seen.append(sorted(st["runs"]))
        st["runs"][f"bot{len(st['runs'])}"] = {"done": True}
    monkeypatch.setattr(research, "run_models", bots)
    monkeypatch.setattr(outside, "runs_of", lambda st: ([], [], []))
    calibrate.run()
    monkeypatch.setattr(m, "code_version", lambda: "new")
    calibrate.run(scheduled=True)
    assert seen == [[], []]
    assert json.load(open(calibrate._state_path(calibrate.checks()[0])))["code_versions"] == ["new"]
