"""Site review, 22 Dec: company names without the share type, the AI-and-me numbers, and split alerts."""
import csv
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "tools"), os.path.join(ROOT, "jobs")]
import prices  # noqa: E402
import tri  # noqa: E402


def test_names_lose_the_share_type_with_or_without_a_dash():
    for listed, shown in {"Lucid Group, Inc. - Common Stock": "Lucid Group, Inc.",
                          "Hubbell Inc Common Stock": "Hubbell Inc",
                          "Bio-Rad Laboratories, Inc. Class B  Common Stock": "Bio-Rad Laboratories, Inc.",
                          "Triple Flag Precious Metals Corp. Common Shares": "Triple Flag Precious Metals Corp.",
                          "Johnson Controls International plc Ordinary Share": "Johnson Controls International plc",
                          "Green Dot Corporation Class A Common Stock, $0.001 par value": "Green Dot Corporation",
                          "Oshkosh Corporation (Holding Company)Common Stock": "Oshkosh Corporation (Holding Company)",
                          "Merck & Company, Inc. Common Stock (new)": "Merck & Company, Inc.",
                          "Seabridge Gold, Inc. Common Shares New": "Seabridge Gold, Inc.",
                          "Common Stock Holdings Inc": "Common Stock Holdings Inc"}.items():
        assert tri.display_name(listed) == shown


def test_a_decision_without_an_ai_verdict_is_not_an_override():
    tests = {k: {"result": "pass"} for k in tri.TEST_KEYS}
    crit = {k: ["pass", ""] for k in tri.TEST_KEYS}
    evs = [dict(type="owner_decision", id="A", date="2026-01-02", decision="fail", reason="mine"),
           dict(type="ai_verdict", id="B", date="2026-01-01", result="pass", tests=tests),
           dict(type="owner_decision", id="B", date="2026-01-02", decision="fail", reason="mine")]
    picks = [dict(id=i, ticker=i, decision="fail", criteria=crit, agreement=a) for i, a in (("A", "owner_only"), ("B", "overridden"))]
    res = dict(portfolios=dict(random=dict(positions=[]), wc=dict(positions=[])))
    s = tri.make_stats(picks, evs, res)
    assert (s["overrides"], s["with_ai"], s["decisions"]) == (1, 1, 2)
    assert [(o["id"], o["ai"], o["flag"]) for o in s["override_list"]] == [("B", "pass", "overridden")]


def test_a_recorded_split_explains_its_price_jump(tmp_path, monkeypatch):
    monkeypatch.setattr(prices, "ROOT", str(tmp_path)); monkeypatch.setattr(prices, "PDIR", str(tmp_path))
    monkeypatch.setattr(prices, "today", lambda: "2026-12-22")
    os.makedirs(tmp_path / "data")
    with open(tmp_path / "X.csv", "w", newline="") as fh:
        csv.writer(fh).writerows([["date", "close"], ["2026-12-18", "0.1171"], ["2026-12-21", "2.72"]])
    opened = []
    monkeypatch.setattr(prices, "issue_once", lambda t, b: opened.append(t) or True)
    buy = dict(type="buy", id="X", date="2026-12-01", portfolio="random")
    split = dict(type="split", id="X", date="2026-12-21", ratio=0.04)
    prices.jump_check([buy, split], {"X"}, {})
    assert not opened
