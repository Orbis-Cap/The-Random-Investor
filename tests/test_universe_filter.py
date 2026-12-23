"""The draw list holds every listed share and nothing else: the exchanges' files also carry ADRs (spelt two ways),
preferreds (a "$" in the symbol), bonds, ETNs and structured products, which are left out. Closed-end funds, shells
(SPACs) and trusts whose shares are "of beneficial interest" are listed shares, so they stay in."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "jobs"))
import universe

HEAD = "ACT Symbol|Security Name|Exchange|CIK Symbol|ETF|Round Lot Size|Test Issue|NASDAQ Symbol"
NHEAD = "Symbol|Security Name|Market Category|Test Issue|Financial Status|Round Lot Size|ETF|NextShares"

OUT = {
    "AAPG": "Ascentage Pharma Group International - American Depository Shares",
    "LPL": "LG Display Co, Ltd AMERICAN DEPOSITORY SHARES",
    "NBTX": "Nanobiotix S.A. - ADSs",
    "AGMB": "AgomAb Therapeutics NV - ADRs representing one common share.",
    "PAC": "Grupo Aeroportuario Del Pacifico, S.A. de C.V. (each representing 10 Series B shares)",
    "MS$F": "Morgan Stanley Dep Shs Rpstg 1/1000th Int Prd Ser F Fxd to Flag",
    "SCE$L": "SCE TRUST VI",
    "FNGD": "MicroSectors FANG  Index -3X Inverse Leveraged ETNs due January 8, 2038",
    "ELC": "Entergy Louisiana, Inc. Collateral Trust Mortgage Bonds, 4.875 % Series due September 1, 2066",
    "GJR": "Synthetic Fixed-Income Securities, Inc. STRATS Trust for Procter&Gamble Securities, Series 2006-1",
    "CCZ": "Comcast Holdings ZONES",
    "DDT": "Dillard's Capital Trust I",
}
IN = {
    "TFPM": "Triple Flag Precious Metals Corp. Common Shares",
    "NTRS": "Northern Trust Corporation - Common Stock",
    "UHT": "Universal Health Realty Income Trust Common Stock",
    "STWD": "STARWOOD PROPERTY TRUST, INC. Starwood Property Trust Inc.",
    "SJT": "San Juan Basin Royalty Trust Common Stock",
    "BLK": "BlackRock, Inc. Common Stock",
    "BEN": "Franklin Resources, Inc. Common Stock",
    "GRNQ": "Greenpro Capital Corp. - Common Stock",
    "WASH": "Washington Trust Bancorp, Inc. - Common Stock",
    "BRK.B": "Berkshire Hathaway Inc. Class B Common Stock",
    "AVD": "American Vanguard Corporation Common Stock ($0.10 Par Value)",
    "OBAI": "Our Bond, Inc. - Common Stock",
    "BHV": "BlackRock Virginia Municipal Bond Trust",                  # closed-end funds
    "GAB": "Gabelli Equity Trust, Inc. (The) Common Stock",
    "SOR": "Source Capital, Inc. Cmn Shs of BI",
    "LEGO": "Legato Merger Corp. IV Ordinary Shares",                   # blank-check shells
    "CXII": "Churchill Capital Corp XII - Class A Ordinary Shares",
    "AMH": "American Homes 4 Rent Common Shares of Beneficial Interest",  # a REIT the old fund filter dropped
    "PEB": "Pebblebrook Hotel Trust Common Shares of Beneficial Interest",
}


def other_file(rows):
    return "\n".join([HEAD] + [f"{s}|{n}|N|{s}|N|100|N|{s}" for s, n in rows.items()] + ["File Creation Time: 1218202609:00||||||"])


def test_only_common_stocks_survive():
    got = universe.parse(NHEAD + "\n", other_file({**OUT, **IN}))
    assert set(got) == set(IN)


def test_adrs_both_spellings_kept_only_when_asked():
    got = universe.parse(NHEAD + "\n", other_file({"AAPG": OUT["AAPG"], "IVA": "Inventiva S.A. - American Depositary Shares"}), include_adr=True)
    assert set(got) == {"AAPG", "IVA"}


def test_finnhub_path_uses_the_same_rules():
    rows = [dict(symbol=s, description=n, mic="XNYS", type="Common Stock") for s, n in {**OUT, **IN}.items()]
    assert set(universe.parse_finnhub(rows)) == set(IN)
