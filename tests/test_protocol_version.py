"""Protocol section 5: the text is never edited in place, every verdict names its text, and the record names it first."""
import json, os, sys, tempfile, shutil
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "tools"), os.path.join(ROOT, "jobs")]
import common, ledger


def test_protocol_text_matches_its_listed_version():
    v = json.load(open(os.path.join(ROOT, "research", "protocol-versions.json")))["versions"][-1]
    assert v["version"] == common.PROTOCOL_VERSION, "PROTOCOL_VERSION must be the newest listed version"
    assert v["sha256"] == common.protocol_sha256(), ("research/PROTOCOL.md changed but its version didn't: make a new version "
                                                    "(changelog line, PROTOCOL_VERSION, protocol-versions.json), never edit in place")
    assert f"Protocol version: {common.PROTOCOL_VERSION} " in open(os.path.join(ROOT, "research", "PROTOCOL.md")).read()


def test_config_change_named_once_before_first_verdict():
    d = tempfile.mkdtemp()
    try:
        os.makedirs(os.path.join(d, "config")); os.makedirs(os.path.join(d, "events"))
        json.dump({"mode": "live"}, open(os.path.join(d, "config", "mode.json"), "w"))
        json.dump({"cost": 1}, open(os.path.join(d, "config", "params.json"), "w"))
        ev = {"type": "ai_verdict", "date": "2026-12-18", "protocol": "2.6", "protocol_sha256": "ab" * 32}
        first = ledger.protocol_entry(d, ev)
        assert first["type"] == "config_change" and first["protocol_sha256"] == "ab" * 32 and first["params"] == {"cost": 1}
        assert ledger.protocol_entry(d, ev) is None            # named once only
        assert ledger.protocol_entry(d, {**ev, "protocol_sha256": None}) is None
    finally:
        shutil.rmtree(d)
