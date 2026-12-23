"""Foreign companies: figures are read in the currency of the latest annual report and turned into U.S. dollars (a
year's amounts at its average rate, a balance at its date's rate; a few "convenience" dollar lines are never mixed in),
and a share receipt's price is compared with value per receipt, using the ratio the company states."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "jobs"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import evidence, tri


def row(val, end, start=None, form="20-F", filed="2025-06-20", accn="a1"):
    r = dict(val=val, end=end, form=form, filed=filed, accn=accn)
    if start:
        r["start"] = start
    return r


def facts():
    yen = [row(48_000e9, "2025-03-31", "2024-04-01"), row(45_000e9, "2024-03-31", "2023-04-01")]
    convenience = [row(320e9, "2025-03-31", "2024-04-01")]          # one dollar line at a single year-end rate
    return {"ifrs-full": {"Revenue": {"units": {"JPY": yen, "USD": convenience}},
                          "Assets": {"units": {"JPY": [row(90_000e9, "2025-03-31")]}},
                          "DilutedEarningsLossPerShare": {"units": {"JPY/shares": [row(360.0, "2025-03-31", "2024-04-01")]}},
                          "AdjustedWeightedAverageShares": {"units": {"shares": [row(13_000e6, "2025-03-31", "2024-04-01")]}}}}


def fake_fx(monkeypatch):
    def rate(cur, start, end):
        assert cur == "JPY"
        return 0.0065 if start else 0.0067       # average over the year, rate on the date
    monkeypatch.setattr(evidence, "fx_rate", rate)


def test_figures_are_translated_from_the_reporting_currency(monkeypatch):
    fake_fx(monkeypatch)
    f = facts()
    assert evidence.reporting_currency(f, "2026-01-01") == "JPY"
    rev = evidence.yearly(f, "revenue", "2026-01-01")
    assert round(rev[2024]) == round(48_000e9 * 0.0065) and round(rev[2023]) == round(45_000e9 * 0.0065)
    assert round(evidence.yearly(f, "assets", "2026-01-01")[2024]) == round(90_000e9 * 0.0067)
    assert round(evidence.yearly(f, "eps_diluted", "2026-01-01")[2024], 3) == round(360 * 0.0065, 3)
    assert evidence.yearly(f, "diluted_shares", "2026-01-01")[2024] == 13_000e6     # share counts are never translated


def test_a_year_without_a_rate_is_missing_not_guessed(monkeypatch):
    monkeypatch.setattr(evidence, "fx_rate", lambda cur, start, end: None)
    assert evidence.yearly(facts(), "revenue", "2026-01-01") == {}


def test_a_us_filer_is_unchanged():
    f = {"us-gaap": {"Revenues": {"units": {"USD": [row(5e9, "2025-12-31", "2025-01-01", form="10-K", filed="2026-02-20")]}}}}
    assert evidence.reporting_currency(f, "2026-06-01") == "USD"
    assert evidence.yearly(f, "revenue", "2026-06-01") == {2025: 5e9}


def test_receipt_ratio_wording():
    cases = {
        "Vodafone Group Plc - American Depositary Shares each representing ten Ordinary Shares": 10,
        "Evotec SE - American Depositary Shares each representing 1/2 of one ordinary share": 0.5,
        "ZKH Group Limited American Depositary Shares, each representing thirty-five (35) Class A Ordinary Shares": 35,
        "* Each American Depositary Share representing ten shares of the registrant's Common Stock": 10,
        "Evidenced by American Depositary Receipts. Each American Depositary Receipt represents two ordinary shares of BHP": 2,
        "American Depositary Shares each represented by one Equity Share, par value": 1,
        "ADSs representing our ordinary shares, our shareholders may | ADS represents one ordinary share": 1,
        "Nokia Corporation Sponsored American Depositary Shares": None,
    }
    for text, want in cases.items():
        assert evidence.parse_ratio(text) == want, text


def test_receipt_ratio_sources(monkeypatch):
    monkeypatch.setattr(evidence, "receipt_text", lambda cik, filed: "")
    filed = dict(receipt_ratio_filed=[("2023-04-01", 8.0), ("2025-07-01", 4.0)])
    assert evidence.receipt_ratio(filed, "X", "2024-06-01") == (8.0, "the ratio the company files in its reports")
    monkeypatch.setattr(evidence, "listed_name", lambda t: "Acme plc - American Depositary Shares each representing five Ordinary Shares")
    assert evidence.receipt_ratio({}, "ACME", "2025-01-01")[0] == 5
    monkeypatch.setattr(evidence, "listed_name", lambda t: "Acme plc - American Depositary Shares")
    assert evidence.receipt_ratio({}, "ACME", "2025-01-01")[0] is None          # unknown ratio: Test 7 lacks the share count
    monkeypatch.setattr(evidence, "listed_name", lambda t: "Acme Inc. - Common Stock")
    assert evidence.receipt_ratio({}, "ACME", "2025-01-01")[0] == 1.0
    monkeypatch.setattr(evidence, "receipt_text", lambda cik, filed: "American Depositary Shares * TM | * Each American Depositary Share representing ten shares of Common Stock")
    monkeypatch.setattr(evidence, "listed_name", lambda t: "Toyota Motor Corporation Common Stock")
    assert evidence.receipt_ratio(dict(foreign_filer=True), "TM", "2025-06-20", cik="1094517")[0] == 10   # the 20-F cover wins


def test_display_names_drop_the_receipt_wording():
    assert tri.display_name("Vodafone Group Plc - American Depositary Shares each representing ten Ordinary Shares") == "Vodafone Group Plc"
    assert tri.display_name("Nokia Corporation Sponsored American Depositary Shares") == "Nokia Corporation"
    assert tri.display_name("Energy Transfer LP Common Units") == "Energy Transfer LP"
    assert tri.display_name("VOC Energy Trust Units of Beneficial Interest") == "VOC Energy Trust"
    assert tri.display_name("UnitedHealth Group Incorporated Common Stock (DE)") == "UnitedHealth Group Incorporated"


INSTANCE = b"""<?xml version="1.0"?>
<xbrl xmlns="http://www.xbrl.org/2003/instance" xmlns:xbrldi="http://xbrl.org/2006/xbrldi"
      xmlns:ifrs-full="https://xbrl.ifrs.org/taxonomy/2025-03-27/ifrs-full" xmlns:tm="http://www.toyota.example/2026"
      xmlns:iso4217="http://www.xbrl.org/2003/iso4217">
  <context id="FY25"><entity><identifier scheme="x">1</identifier></entity><period><startDate>2025-04-01</startDate><endDate>2026-03-31</endDate></period></context>
  <context id="FY24"><entity><identifier scheme="x">1</identifier></entity><period><startDate>2024-04-01</startDate><endDate>2025-03-31</endDate></period></context>
  <context id="FY25seg"><entity><identifier scheme="x">1</identifier><segment><xbrldi:explicitMember dimension="a">b</xbrldi:explicitMember></segment></entity><period><startDate>2025-04-01</startDate><endDate>2026-03-31</endDate></period></context>
  <unit id="JPY"><measure>iso4217:JPY</measure></unit>
  <ifrs-full:Revenue contextRef="FY25" unitRef="JPY" decimals="-6">50684952000000</ifrs-full:Revenue>
  <ifrs-full:Revenue contextRef="FY25seg" unitRef="JPY" decimals="-6">1000</ifrs-full:Revenue>
  <tm:PurchaseOfPropertyPlantAndEquipmentExcludingEquipmentLeasedToOthersClassifiedAsInvestingActivities contextRef="FY25" unitRef="JPY">-2148192000000</tm:PurchaseOfPropertyPlantAndEquipmentExcludingEquipmentLeasedToOthersClassifiedAsInvestingActivities>
  <tm:PurchaseOfEquipmentLeasedToOthersClassifiedAsInvestingActivities contextRef="FY25" unitRef="JPY">-2766352000000</tm:PurchaseOfEquipmentLeasedToOthersClassifiedAsInvestingActivities>
  <tm:ProceedsFromSalesOfPropertyPlantAndEquipmentExcludingEquipmentLeasedToOthersClassifiedAsInvestingActivities contextRef="FY25" unitRef="JPY">50000000000</tm:ProceedsFromSalesOfPropertyPlantAndEquipmentExcludingEquipmentLeasedToOthersClassifiedAsInvestingActivities>
</xbrl>"""


def fake_sec(monkeypatch):
    evidence._INST.clear(); evidence._OWN.clear()
    monkeypatch.setattr(evidence, "sec", lambda url, raw=False: INSTANCE)
    monkeypatch.setattr(evidence, "instance_url", lambda cik, f: "https://example/x_htm.xml")
    monkeypatch.setattr(evidence, "all_filings", lambda cik: [dict(form="20-F", filingDate="2026-06-10", accessionNumber="0001-26-1")])


def test_a_report_missing_from_companyfacts_is_read_from_its_own_xbrl(monkeypatch):
    fake_sec(monkeypatch)
    f = {"ifrs-full": {"Revenue": {"units": {"JPY": [row(48_000e9, "2025-03-31", "2024-04-01", accn="old")]}}}}
    assert evidence.add_missing_reports("1", f, "2026-12-18") == ["20-F filed 2026-06-10 (1 figures)"]
    rows = f["ifrs-full"]["Revenue"]["units"]["JPY"]
    assert [r["val"] for r in rows if r["end"] == "2026-03-31"] == [50684952000000.0]     # the segment line is not taken
    assert "tm" not in f and "own" not in f                                              # own names never mix with standard ones


def test_spending_under_the_companys_own_label(monkeypatch):
    fake_sec(monkeypatch)
    monkeypatch.setattr(evidence, "fx_rate", lambda cur, start, end: 0.0065)
    got = evidence.own_label_capex("1", "2026-12-18", "JPY")
    v, label = got[2025]
    assert round(v) == round((2148192e6 + 2766352e6) * 0.0065)     # the "excluding" total plus the part it excludes
    assert "Proceeds" not in label
