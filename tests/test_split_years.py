"""The site's data splits by year (owner, 18 Dec): older companies no longer held keep a short entry in the main
file, and their full entries and closed positions move to that year's file, with nothing lost."""
import copy, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import tri


def site():
    pick = lambda i, d, held: dict(id=f"C{i}", date=d, ticker=f"T{i}", name="Co", held=dict(random=held, wc=False), in_wc=False,
                                   decision="fail", criteria={"moat": ["fail", "x"]}, history=[dict(date=d, event="drawn")],
                                   owner=dict(decision="fail", date=d, reason="long reason"), prices={d: 1.0}, seed={"round": 1},
                                   randomReviews=[dict(date=d, result="exit", price=2.0, seed="s" * 80)])
    pos = lambda i, d, ex: dict(id=f"C{i}", date=d, exit=dict(date=d, rule="RW1") if ex else None)
    return dict(meta={}, benchmark=dict(name="SPY", levels={"2020-01-01": 1}),
                picks=[pick(1, "2020-03-02", False), pick(2, "2020-05-05", True), pick(3, "2025-02-03", False)],
                portfolios=dict(random=dict(positions=[pos(1, "2020-03-03", True), pos(2, "2020-05-06", False), pos(3, "2025-02-04", True)], trades=[1]),
                                wc=dict(positions=[], trades=[])))


def test_split_keeps_everything_somewhere():
    s = site()
    orig = copy.deepcopy(s)
    years = tri.split_years(s, "2026-12-18")
    assert list(years) == ["2020"] and s["meta"]["years_split"] == ["2020"]
    stub = s["picks"][0]
    assert stub["stub"] and "history" not in stub and "criteria" not in stub and stub["owner"] == {"decision": "fail", "date": "2020-03-02"}
    assert stub["randomReviews"] == [{"date": "2020-03-02", "result": "exit", "price": 2.0}]
    full = years["2020"]["picks"][0]
    assert full["history"] == orig["picks"][0]["history"] and full["criteria"] and "prices" not in full
    assert not s["picks"][1].get("stub")            # still held: stays whole in the main file
    assert not s["picks"][2].get("stub")            # last year and this year stay whole
    assert [x["id"] for x in s["portfolios"]["random"]["positions"]] == ["C2", "C3"]
    assert years["2020"]["positions"]["random"][0]["id"] == "C1" and s["portfolios"]["random"]["older"] == {"2020": 1}
    assert "levels" not in s["benchmark"] and "trades" not in s["portfolios"]["random"]


def test_nothing_to_split_early_on():
    s = site()
    for p in s["picks"]:
        p["date"] = "2026-01-05"
    for x in s["portfolios"]["random"]["positions"]:
        x["date"] = "2026-01-06"
    assert tri.split_years(s, "2026-12-18") == {} and s["meta"]["years_split"] == []
