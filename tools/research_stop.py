"""Save why a research run stopped, for the desk: data/research-stops/<id>.json (research.yml, on failure).
The reason is research.py's own plain sentence (TRI_STOP_FILE); it never contains a prompt."""
import datetime as dt, json, os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

if __name__ == "__main__":
    cid, src = sys.argv[1], sys.argv[2]
    if not re.fullmatch(r"CIK\d{10}(-[A-Z.]{1,8})?", cid):
        sys.exit("not a company id")
    out = os.path.join(ROOT, "data", "research-stops")
    os.makedirs(out, exist_ok=True)
    why = open(src, encoding="utf-8").read().strip()[:1000]
    at = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    json.dump({"id": cid, "at": at, "why": why}, open(os.path.join(out, cid + ".json"), "w"), indent=1)
    print("saved why the research stopped")
