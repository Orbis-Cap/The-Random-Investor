import json, os, sys
sys.path.insert(0, "jobs")
import universe

def test_shells_and_funds_are_known_by_their_sec_filings(tmp_path, monkeypatch):
    monkeypatch.setattr(universe, "SEC_KINDS", str(tmp_path / "k.json"))
    monkeypatch.setattr(universe.time, "sleep", lambda s: None)
    tick = {"0": dict(ticker="CEPO", cik_str=1), "1": dict(ticker="PDCC", cik_str=2), "2": dict(ticker="VRSN", cik_str=3),
            "3": dict(ticker="BRK-B", cik_str=4), "4": dict(ticker="ARCC", cik_str=5)}
    subs = {1: dict(sic="6770", filings=dict(recent=dict(form=["10-K"]))), 2: dict(sic="", filings=dict(recent=dict(form=["N-CSR", "NPORT-P"]))),
            3: dict(sic="7370", filings=dict(recent=dict(form=["10-K", "8-K", "N-PX"]))), 4: dict(sic="6331", filings=dict(recent=dict(form=["10-K"]))),
            5: dict(sic="", filings=dict(recent=dict(form=["10-K", "N-2", "N-54A", "40-17G"])))}
    calls = []
    def fetch(url):
        calls.append(url)
        if url.endswith("company_tickers.json"):
            return tick
        return subs[int(url.split("CIK")[1][:10])]
    u = {"CEPO": "Cantor Equity Partners I, Inc.", "PDCC": "Pearl Diver Credit Company Inc. Common Stock", "VRSN": "VeriSign",
         "BRK.B": "Berkshire Hathaway Class B", "ARCC": "Ares Capital Corporation", "NEWX": "New listing"}
    kept, out, note = universe.sec_filter(u, fetch=fetch)
    assert out == {"CEPO": "shell", "PDCC": "fund"}           # a business development company (ARCC) stays in
    assert set(kept) == {"VRSN", "BRK.B", "ARCC", "NEWX"}
    assert json.load(open(universe.SEC_KINDS))["ARCC"]["kind"] == "bdc"
    assert note["shells"] == 1 and note["funds"] == 1 and note["not_checked"] == 0 and note["no_sec_record"] == 1    # NEWX: no SEC record, stays in
    n = len(calls)
    universe.sec_filter(u, fetch=fetch)       # the table is kept: only the ticker list is asked for again
    assert len(calls) == n + 1
    def down(url):
        raise OSError("SEC down")
    kept2, out2, _ = universe.sec_filter(u, fetch=down)    # the SEC can't be reached: the saved table still applies
    assert out2 == out
    assert json.load(open(universe.SEC_KINDS))["BRK.B"]["kind"] == "company"


def test_a_draw_never_uses_a_list_the_check_could_not_cover(tmp_path, monkeypatch):
    monkeypatch.setattr(universe, "SEC_KINDS", str(tmp_path / "k.json"))
    monkeypatch.setattr(universe, "ROOT", str(tmp_path))
    u = {f"T{i}": "Name" for i in range(100)}
    monkeypatch.setattr(universe, "fetch", lambda: (u, "test", {}))
    def down(url, **k):
        raise OSError("SEC down")
    monkeypatch.setattr(universe, "get", down)
    import pytest
    with pytest.raises(RuntimeError, match="unchecked list"):
        universe.freeze(live=True)


def test_an_institutional_manager_is_not_a_fund_and_old_entries_are_read_again(tmp_path, monkeypatch):
    monkeypatch.setattr(universe, "SEC_KINDS", str(tmp_path / "k.json"))
    assert universe.kind_from("5961", ["N-PX"]) == "company"        # Amazon files N-PX as a manager
    assert universe.kind_from("6199", ["N-54A", "N-54C"]) == "company"   # a withdrawn BDC election
    assert universe.kind_from("", ["N-CSR", "NPORT-P"]) == "fund"
    json.dump({"AMZN": dict(cik="1", kind="fund", sic="5961", checked="2026-12-23"),
               "PDCC": dict(cik="2", kind="fund", sic="", forms=["N-CSR"], checked="2026-12-23")}, open(universe.SEC_KINDS, "w"))
    assert universe.load_kinds() == {"PDCC": dict(cik="2", kind="fund", sic="", forms=["N-CSR"], checked="2026-12-23")}
