"""Backdated test entries are for the test record only: verify accepts them there, and append refuses them once live."""
import json, os, tempfile, pytest
from test_core import chain, ledger


def test_backdated_test_entry_verifies():
    evs = chain([dict(type="note", date="2026-12-10", text="a"), dict(type="note", date="2026-06-01", text="b", test_fixture=True)])
    assert ledger.verify(evs)[0]
    evs = chain([dict(type="note", date="2026-12-10", text="a"), dict(type="note", date="2026-06-01", text="b")])
    assert not ledger.verify(evs)[0]


def test_live_record_refuses_test_entries():
    with tempfile.TemporaryDirectory() as root:
        os.makedirs(os.path.join(root, "config"))
        json.dump({"mode": "live"}, open(os.path.join(root, "config", "mode.json"), "w"))
        with pytest.raises(SystemExit):
            ledger.append(root, dict(type="note", date="2026-06-01", text="b", test_fixture=True))
