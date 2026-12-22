"""Calibration, Visa 2011 (22 Dec): Item 3 that only points to a note must bring the note itself, and a one-segment
company's segment sentence must be kept."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "jobs"))
import evidence


def test_item_3_follows_its_note_and_one_segment_is_kept(monkeypatch):
    text = ("ITEM 1. Business\nWe run a network.\nITEM 1A. Risk Factors\nRisks. See Note 22\u2014Legal Matters.\n"
            "ITEM 3. Legal Proceedings\nRefer to Note\n22\u2014Legal Matters to our consolidated financial statements.\n"
            "ITEM 4. Removed\nITEM 7. Management's Discussion\nGrowth.\nITEM 8. Financial Statements\n"
            "Note 1\u2014Summary\nThe Company has one reportable segment, \u201cPayment Services\u201d.\n"
            "Note 22\u2014Legal Matters\nThe Company is party to the interchange litigation.\nNote 23\u2014Subsequent Events\nNone.\n"
            "ITEM 9A. Controls\nEffective.\n")
    monkeypatch.setattr(evidence, "filing_text", lambda cik, f: text)
    r = evidence.ten_k_sections("1", {"form": "10-K", "filingDate": "2010-11-19", "reportDate": "2010-09-30"})
    assert "interchange litigation" in r["sections"]["item_3"]
    assert "Subsequent Events" not in r["sections"]["item_3"]
    assert "one reportable segment" in r["segment_note"]
