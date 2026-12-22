"""OpenTimestamps for the permanent log (storage plan, D-series).

Every entry carries the hash of the one before it, so the newest entry's hash vouches for the
whole file. This stamps that head, not the growing file: for each events/YYYY.jsonl whose newest
entry has no proof yet, it writes proofs/YYYY-<seq>-<hash12>.txt (one line naming the file, the
entry number and its hash) and asks the OpenTimestamps calendars for proofs/....txt.ots. A proof
is "pending" until a Bitcoin block confirms it; `upgrade` then adds the Bitcoin attestation.

  python3 tools/stamp.py stamp      stamp heads that have no proof yet (live record only)
  python3 tools/stamp.py stamp --test   rehearsal on the test record, into proofs/test-run/
  python3 tools/stamp.py upgrade    complete pending proofs
  python3 tools/stamp.py status     print the proofs and whether Bitcoin has confirmed each

Check one yourself: `ots verify proofs/<name>.txt.ots` (it reads the .txt beside it), then
check that the hash in the .txt is the hash of entry <seq> in that year's file.
"""
import glob, json, os, re, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PDIR = os.path.join(ROOT, "proofs")
BITCOIN = bytes.fromhex("0588960d73d71901")   # OpenTimestamps BitcoinBlockHeaderAttestation tag
PENDING = bytes.fromhex("83dfe30d2ef90c8e")   # OpenTimestamps PendingAttestation tag (a calendar server's address follows)
BLOCKS = os.path.join(PDIR, "blocks.json")    # Bitcoin block hash and time for each block a proof names (looked up once, kept)
EXPLORERS = ("https://mempool.space/api", "https://blockstream.info/api")   # two independent Bitcoin explorers, same API
NAME = re.compile(r"^(\d{4})-(\d{6})-([0-9a-f]{12})\.txt\.ots$")


def heads(test=False):
    out = []
    import ledger
    d = os.path.join(ROOT, "events", "staging" if test else "")
    for f in sorted((f for f in glob.glob(os.path.join(d, "*.jsonl")) if ledger.log_key(f)), key=ledger.log_key):
        lines = [l for l in open(f, encoding="utf-8").read().split("\n") if l.strip()]
        if lines:
            e = json.loads(lines[-1])
            out.append((os.path.basename(f), int(e["seq"]), e["hash"]))
    return out


def stamp(test=False):
    """test=True: rehearsal on the test record, into proofs/test-run/ (dropped at Go live)."""
    pdir = os.path.join(PDIR, "test-run") if test else PDIR
    os.makedirs(pdir, exist_ok=True)
    for fname, seq, h in heads(test):
        base = os.path.join(pdir, f"{fname[:4]}-{seq:06d}-{h[:12]}.txt")
        if os.path.exists(base + ".ots"):
            continue
        with open(base, "w") as fh:
            fh.write(f"The Random Investor ledger {fname} entry {seq} hash {h}\n")
        r = subprocess.run(["ots", "stamp", base], capture_output=True, text=True)
        print(("stamped " if r.returncode == 0 else "stamp failed (tried again next run): ") + os.path.basename(base), r.stderr.strip()[:200])
        if r.returncode != 0 and os.path.exists(base):
            os.remove(base)


def confirmed(path):
    return BITCOIN in open(path, "rb").read()


def _varuint(b, i):
    n = shift = 0
    while True:
        c = b[i]
        i += 1
        n |= (c & 0x7F) << shift
        shift += 7
        if not c & 0x80:
            return n, i


def attestations(path):
    """(Bitcoin block heights, calendar servers) written in a proof. Each attestation is its 8-byte tag, then
    a length-prefixed payload: for Bitcoin the block height, for a pending one the calendar's address."""
    b, heights, cals = open(path, "rb").read(), set(), set()
    i = b.find(BITCOIN)
    while i >= 0:
        try:
            _, j = _varuint(b, i + 8)
            h, _ = _varuint(b, j)
            if 400_000 < h < 10_000_000:
                heights.add(h)
        except IndexError:
            pass
        i = b.find(BITCOIN, i + 1)
    i = b.find(PENDING)
    while i >= 0:
        try:
            _, j = _varuint(b, i + 8)
            n, k = _varuint(b, j)
            uri = b[k:k + n].decode("ascii")
            if re.fullmatch(r"https://[A-Za-z0-9.-]+(/[\x21-\x7e]*)?", uri):
                cals.add(uri.split("/")[2])
        except (IndexError, UnicodeDecodeError):
            pass
        i = b.find(PENDING, i + 1)
    return sorted(heights), sorted(cals)


def _blocks():
    try:
        return json.load(open(BLOCKS))
    except (OSError, ValueError):
        return {}


def lookup_blocks():
    """Note the hash and time of every block a confirmed proof names, from a Bitcoin explorer (the second if
    the first fails). Only for the verify page's links and dates: the proof itself needs no explorer."""
    import urllib.request
    known, changed = _blocks(), False
    for p in sorted(glob.glob(os.path.join(PDIR, "*.ots")) + glob.glob(os.path.join(PDIR, "test-run", "*.ots"))):
        for h in attestations(p)[0]:
            if str(h) in known:
                continue
            for api in EXPLORERS:
                try:
                    get = lambda u: urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "tri-stamp"}), timeout=20).read().decode()
                    bh = get(f"{api}/block-height/{h}").strip()
                    if not re.fullmatch(r"[0-9a-f]{64}", bh):
                        continue
                    info = json.loads(get(f"{api}/block/{bh}"))
                    if info.get("height") != h or info.get("id") != bh:
                        continue
                    import datetime as _dt
                    known[str(h)] = dict(hash=bh, time=_dt.datetime.fromtimestamp(info["timestamp"], _dt.timezone.utc).isoformat().replace("+00:00", "Z"))
                    changed = True
                    print(f"block {h}: {bh[:16]}… {known[str(h)]['time']}")
                    break
                except Exception as e:   # tried again next run
                    print(f"block {h}: {api} failed ({str(e)[:80]})")
    if changed:
        with open(BLOCKS, "w") as fh:
            json.dump(dict(sorted(known.items(), key=lambda kv: int(kv[0]))), fh, indent=1)
            fh.write("\n")


def upgrade():
    for p in sorted(glob.glob(os.path.join(PDIR, "*.ots")) + glob.glob(os.path.join(PDIR, "test-run", "*.ots"))):
        if not confirmed(p):
            subprocess.run(["ots", "upgrade", p], capture_output=True)
            if os.path.exists(p + ".bak"):
                os.remove(p + ".bak")
            print(("confirmed " if confirmed(p) else "still pending ") + os.path.basename(p))
    lookup_blocks()


def status(test=False):
    """For the verify page: head proofs of the permanent log (old-style proofs left out). test=True: the test
    record's proofs in proofs/test-run/, so the whole path (stamp, Bitcoin, page match) runs before Go live."""
    out, blocks = [], _blocks()
    for p in sorted(glob.glob(os.path.join(PDIR, "test-run" if test else "", "*.txt.ots"))):
        m = NAME.match(os.path.basename(p))
        if m:
            txt = p[:-4]
            full = re.search(r"hash ([0-9a-f]{64})", open(txt).read()) if os.path.exists(txt) else None
            heights, cals = attestations(p)
            blk = blocks.get(str(heights[0]), {}) if heights else {}
            out.append(dict(year=int(m[1]), seq=int(m[2]), hash12=m[3], hash=full[1] if full else None,
                            proof=os.path.basename(p), dir="proofs/test-run" if test else "proofs",
                            text=os.path.basename(p)[:-4], bitcoin=confirmed(p),
                            block=heights[0] if heights else None, block_hash=blk.get("hash"), block_time=blk.get("time"),
                            calendars=cals))
            out[-1]["save_as"] = save_name(out[-1])
    return out


def save_name(p):
    """The name a visitor's browser saves the stamped text under (its proof adds .ots, so the pair still checks together):
    the entry it covers and when Bitcoin confirmed it."""
    when = p["block_time"]
    return (f"TRI-stamp_entry-{p['seq']}_{p['hash12']}_"
            + (f"{when[:10]}_{when[11:13]}{when[14:16]}-UTC" if when else "confirmed" if p["bitcoin"] else "waiting-for-Bitcoin") + ".txt")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "stamp":
        stamp(test="--test" in sys.argv)
    elif cmd == "upgrade":
        upgrade()
    elif cmd == "blocks":
        lookup_blocks()
    else:
        for s in status():
            print(s)
