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

# The prompts live in the private repo (jobs/prompts.py). Tests use public stand-ins with the same parts, so no test needs
# the private repo and no test log can show a real prompt. TRI_PROMPTS_DIR=<folder with original/> runs them on another set.
os.environ.setdefault("TRI_PROMPTS_DIR", os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "prompts"))


@pytest.fixture(autouse=True)
def no_live_research_queue(monkeypatch):
    """Tests never ask GitHub whether a research run is going (plain.research_due does on Actions); the tests about that
    rule set GITHUB_REPOSITORY and a fake run list themselves."""
    monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)
