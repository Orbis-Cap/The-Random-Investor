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


def upgrade():
    for p in sorted(glob.glob(os.path.join(PDIR, "*.ots")) + glob.glob(os.path.join(PDIR, "test-run", "*.ots"))):
        if not confirmed(p):
            subprocess.run(["ots", "upgrade", p], capture_output=True)
            if os.path.exists(p + ".bak"):
                os.remove(p + ".bak")
            print(("confirmed " if confirmed(p) else "still pending ") + os.path.basename(p))


def status(test=False):
    """For the verify page: head proofs of the permanent log (old-style proofs left out). test=True: the test
    record's proofs in proofs/test-run/, so the whole path (stamp, Bitcoin, page match) runs before Go live."""
    out = []
    for p in sorted(glob.glob(os.path.join(PDIR, "test-run" if test else "", "*.txt.ots"))):
        m = NAME.match(os.path.basename(p))
        if m:
            out.append(dict(year=int(m[1]), seq=int(m[2]), hash12=m[3], proof=os.path.basename(p), dir="proofs/test-run" if test else "proofs",
                            text=os.path.basename(p)[:-4], bitcoin=confirmed(p)))
    return out


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "stamp":
        stamp(test="--test" in sys.argv)
    elif cmd == "upgrade":
        upgrade()
    else:
        for s in status():
            print(s)
