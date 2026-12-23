"""The draw list holds every listed share and nothing else. Preferreds (a "$" in the symbol or "Depositary Shares each
representing 1/1,000th" of one), bonds, ETNs, structured products, warrants, rights and shells' units are left out.
Closed-end funds, shells (SPACs), trusts whose shares are "of beneficial interest", partnerships' common units and
foreign companies' American depositary shares (spelt both ways) are listed shares, so they stay in, and a company
whose name merely starts with "Unit" or "Right" is never mistaken for a unit or a right."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "jobs"))
import universe

HEAD = "ACT Symbol|Security Name|Exchange|CIK Symbol|ETF|Round Lot Size|Test Issue|NASDAQ Symbol"
NHEAD = "Symbol|Security Name|Market Category|Test Issue|Financial Status|Round Lot Size|ETF|NextShares"

OUT = {
    "MS$F": "Morgan Stanley Dep Shs Rpstg 1/1000th Int Prd Ser F Fxd to Flag",
    "SCE$L": "SCE TRUST VI",
    "FNGD": "MicroSectors FANG  Index -3X Inverse Leveraged ETNs due January 8, 2038",
    "ELC": "Entergy Louisiana, Inc. Collateral Trust Mortgage Bonds, 4.875 % Series due September 1, 2066",
    "GJR": "Synthetic Fixed-Income Securities, Inc. STRATS Trust for Procter&Gamble Securities, Series 2006-1",
    "CCZ": "Comcast Holdings ZONES",
    "DDT": "Dillard's Capital Trust I",
    "ACGLO": "Arch Capital Group Ltd. - Depositary Shares Each Representing 1/1,000th Interest in a Share of5.45% Non-Cumulative Preferred Shares, Series F",
    "IQMXW": "IQM Quantum Computers Oyj - Warrants to purchase American Depositary Shares",
    "RAC.U": "Rithm Acquisition Corp. Units (each consists of one Class A Ordinary Share and one-third of one redeemable Warrant)",
    "EVAC.U": "EQV Ventures Acquisition Corp. II Units, each unit consists of one Class A ordinary share and one-third of one redeemable warrant",
    "ABCR": "ABC Acquisition Corp - Rights",
    "TVC": "Tennessee Valley Authority Common Stock",                    # a federal corporation's power bonds
    "TVE": "Tennessee Valley Authority",
    "ABCW": "ABC Acquisition Corp - Warrants to purchase Common Stock",
    "ABCU": "ABC Acquisition Corp - Units, each consisting of one share of Common Stock and one Right",
    "SNDK": "Sandisk Corporation - Common Stock When-Issued",
    "CHSCN": "CHS Inc - Preferred Class B Series 2 Reset Rate",
    "GJT": "Synthetic Fixed-Income Securities, Inc. Floating Rate Structured Repackaged Asset-Backed Trust Securities Certificates, Series 2006-3",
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
    "AAPG": "Ascentage Pharma Group International - American Depository Shares",   # foreign companies' receipts
    "LPL": "LG Display Co, Ltd AMERICAN DEPOSITORY SHARES",
    "NBTX": "Nanobiotix S.A. - ADSs",
    "AGMB": "AgomAb Therapeutics NV - ADRs representing one common share.",
    "PAC": "Grupo Aeroportuario Del Pacifico, S.A. de C.V. (each representing 10 Series B shares)",
    "VOD": "Vodafone Group Plc - American Depositary Shares each representing ten Ordinary Shares",
    "KOF": "Coca Cola Femsa S.A.B. de C.V.  American Depositary Shares, each representing 10 Units (each Unit consists of 3 Series B Shares and 5 Series L Shares)",
    "VLRS": "Controladora Vuela Compania de Aviacion, S.A.B. de C.V. American Depositary Shares, each representing ten (10) Ordinary Participation Certificates",
    "IRS": "IRSA Inversiones Y Representaciones S.A. Global Depositary Shares (Each representing ten shares of Common Stock)",
    "ET": "Energy Transfer LP Common Units",                                # partnerships' and trusts' own units
    "PAA": "Plains All American Pipeline, L.P. - Common Units representing Limited Partner Interests",
    "PRT": "PermRock Royalty Trust Units of Beneficial Interest",
    "IEP": "Icahn Enterprises L.P. - Depositary Units representing Limited Partner Interests",
    "GHI": "Greystone Housing Impact Investors LP Beneficial Unit Certificates representing assignments of limited partnership interests",
    "UNH": "UnitedHealth Group Incorporated Common Stock (DE)",            # "Unit..." and "Right..." in a company's name
    "UPS": "United Parcel Service, Inc. Common Stock",
    "U": "Unity Software Inc. Common Stock",
    "RMV": "Rightmove Holdings Inc. - Common Stock",
    "PFBC": "Preferred Bank - Common Stock",                               # a word in the company's own name never decides it
    "UNT": "Unit Corporation Common Stock",
    "JPC": "Nuveen Preferred & Income Opportunities Fund",
    "PTA": "Cohen & Steers Tax-Advantaged Preferred Securities and Income Fund Common Shares of Beneficial Interest",
    "VBF": "Invesco Bond Fund Common Stock",
    "ITUB": "Itau Unibanco Banco Holding SA American Depositary Shares (Each repstg 500 Preferred shares)",
    "SUNC": "SunocoCorp LLC Common Units, representing limited liability company interests",
}


def other_file(rows):
    return "\n".join([HEAD] + [f"{s}|{n}|N|{s}|N|100|N|{s}" for s, n in rows.items()] + ["File Creation Time: 1218202609:00||||||"])


def test_only_common_stocks_survive():
    got = universe.parse(NHEAD + "\n", other_file({**OUT, **IN}))
    assert set(got) == set(IN)


def test_adrs_both_spellings_kept():
    got = universe.parse(NHEAD + "\n", other_file({"AAPG": IN["AAPG"], "IVA": "Inventiva S.A. - American Depositary Shares"}))
    assert set(got) == {"AAPG", "IVA"}


def test_finnhub_path_uses_the_same_rules():
    rows = [dict(symbol=s, description=n, mic="XNYS", type="Common Stock") for s, n in {**OUT, **IN}.items()]
    assert set(universe.parse_finnhub(rows)) == set(IN)
