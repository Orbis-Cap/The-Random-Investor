import json, os, sys
sys.path.insert(0, "jobs")
import universe

def test_shells_and_funds_are_known_by_their_sec_filings(tmp_path, monkeypatch):
    monkeypatch.setattr(universe, "SEC_KINDS", str(tmp_path / "k.json"))
    monkeypatch.setattr(universe.time, "sleep", lambda s: None)
    tick = {"0": dict(ticker="CEPO", cik_str=1), "1": dict(ticker="PDCC", cik_str=2), "2": dict(ticker="VRSN", cik_str=3),
            "3": dict(ticker="BRK-B", cik_str=4), "4": dict(ticker="ARCC", cik_str=5)}
    subs = {1: dict(sic="6770", filings=dict(recent=dict(form=["10-K"]))), 2: dict(sic="", filings=dict(recent=dict(form=["N-CSR", "NPORT-P"]))),
            3: dict(sic="7370", filings=dict(recent=dict(form=["10-K", "8-K"]))), 4: dict(sic="6331", filings=dict(recent=dict(form=["10-K"]))),
            5: dict(sic="", filings=dict(recent=dict(form=["10-K", "N-2"])))}
    calls = []
    def fetch(url):
        calls.append(url)
        if url.endswith("company_tickers.json"):
            return tick
        return subs[int(url.split("CIK")[1][:10])]
    u = {"CEPO": "Cantor Equity Partners I, Inc.", "PDCC": "Pearl Diver Credit Company Inc. Common Stock", "VRSN": "VeriSign",
         "BRK.B": "Berkshire Hathaway Class B", "ARCC": "Ares Capital Corporation", "NEWX": "New listing"}
    kept, out, note = universe.sec_filter(u, fetch=fetch)
    assert out == {"CEPO": "shell", "PDCC": "fund", "ARCC": "fund"}
    assert set(kept) == {"VRSN", "BRK.B", "NEWX"}
    assert note["shells"] == 1 and note["funds"] == 2 and note["not_checked"] == 1    # NEWX: no SEC record, stays in
    n = len(calls)
    universe.sec_filter(u, fetch=fetch)       # the table is kept: only the ticker list is asked for again
    assert len(calls) == n + 1
    def down(url):
        raise OSError("SEC down")
    kept2, out2, _ = universe.sec_filter(u, fetch=down)    # the SEC can't be reached: the saved table still applies
    assert out2 == out
    assert json.load(open(universe.SEC_KINDS))["BRK.B"]["kind"] == "company"
