"""The record refuses an entry dated in the future (ledger.new_entry_errors). Most tests write entries dated in 2027 and
later, so their clock stands far ahead; the tests about the rule itself set their own."""
import os, sys
import pytest
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "jobs"))
import ledger, pricesources


@pytest.fixture(autouse=True)
def far_ahead(monkeypatch):
    monkeypatch.setattr(ledger, "today_utc", lambda: "2099-12-31")


@pytest.fixture(autouse=True)
def no_backup_sources(monkeypatch):
    """Tests never ask a real price source: the backups are off unless a test switches them on."""
    monkeypatch.setattr(pricesources, "ready", lambda: [])
