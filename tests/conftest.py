"""The record refuses an entry dated in the future (ledger.new_entry_errors). Most tests write entries dated in 2027 and
later, so their clock stands far ahead; the tests about the rule itself set their own."""
import os, sys
import pytest
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
import ledger


@pytest.fixture(autouse=True)
def far_ahead(monkeypatch):
    monkeypatch.setattr(ledger, "today_utc", lambda: "2099-12-31")
