"""The verify page's stamp details: Bitcoin block heights and calendar servers read from a proof file."""
import os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))
import stamp


def _varuint(n):
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        out.append(b | (0x80 if n else 0))
        if not n:
            return bytes(out)


def test_reads_block_height_and_calendar():
    cal = b"https://alice.btc.calendar.opentimestamps.org"
    pending = stamp.PENDING + _varuint(len(cal) + 1) + _varuint(len(cal)) + cal
    btc = stamp.BITCOIN + _varuint(len(_varuint(979660))) + _varuint(979660)
    with tempfile.NamedTemporaryFile(suffix=".ots", delete=False) as fh:
        fh.write(b"\x00OpenTimestamps\x00\x00Proof\x00\xbf\x89\xe2\xe8\x84\xe8\x92\x94\x01\x08" + b"\x11" * 32 + b"\xff\x00" + pending + b"\x00" + btc)
    try:
        assert stamp.attestations(fh.name) == ([979660], ["alice.btc.calendar.opentimestamps.org"])
        assert stamp.confirmed(fh.name)
    finally:
        os.remove(fh.name)


def test_pending_only_has_no_block():
    with tempfile.NamedTemporaryFile(suffix=".ots", delete=False) as fh:
        fh.write(b"header" + stamp.PENDING + _varuint(5) + _varuint(4) + b"http")   # not https: ignored
    try:
        assert stamp.attestations(fh.name) == ([], [])
    finally:
        os.remove(fh.name)
