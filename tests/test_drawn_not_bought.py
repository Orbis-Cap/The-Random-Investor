"""A company drawn but not bought yet says when its buy comes, not that it was sold (the first live draw, on a Saturday)."""
import json, os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "tools"), os.path.join(ROOT, "jobs")]
import engine, ledger, tri


def test_a_saturday_draw_buys_on_monday():
    chain = [json.loads(l) for l in open(os.path.join(ROOT, "events", "2027.jsonl")) if l.strip()][:4]   # the permanent record's first four entries
    assert chain[3]["type"] == "draw" and chain[3]["ticker"] == "HTH"
    evs = ledger.effective(chain)
    params = json.load(open(os.path.join(ROOT, "config", "params.json")))
    data = tri.load_data()
    site = tri.to_site(engine.run(evs, data, params, "2027-01-02"), evs, "2027-01-02", chain[-1]["hash"], data)
    p = site["picks"][0]
    assert p["held"]["random"] is False and p["buys_on"] == "2027-01-04"
    assert p["entry"]["price"] is None and p["entry"]["asOf"] == "2027-01-04 close"
    app = open(os.path.join(ROOT, "site", "js", "app.js"), encoding="utf-8").read()
    assert 'p.buys_on ? `to be bought at the close on' in app
