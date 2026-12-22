"""Check each backup AI service whose key is saved (models.BACKUPS): does the key work, which strong models it lists,
and does the best one answer a one-line question and a prompt the size of a research prompt? Never prints a key."""
import json, os, sys, time, urllib.error, urllib.request
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "jobs"))
import models

SIZE = int(os.environ.get("TRI_CHECK_CHARS", "260000"))   # about the size of PROTOCOL.md + a blinded evidence pack
bad = False


def post(base, key, body):
    req = urllib.request.Request(base + "/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"})
    t = time.time()
    with urllib.request.urlopen(req, timeout=600) as r:
        out = json.loads(r.read())
    return out, time.time() - t


for prov, b in models.BACKUPS.items():
    key = os.environ.get(b["key"])
    if not key:
        print(f"{prov}: no {b['key']} saved; skipped"); continue
    picked = models.backups_ranked()
    picked = [p.split(":", 1)[1] for p in picked if p.startswith(prov + ":")]
    print(f"{prov}: key found; strongest models chosen: {picked}")
    if not picked:
        bad = True; continue
    m = picked[0]
    for label, text in (("one-line question", 'Reply with the JSON object {"ok": true} and nothing else.'),
                        (f"{SIZE:,}-character prompt", ("Filing text. " * (SIZE // 13)) + '\nReply with the JSON object {"ok": true} and nothing else.')):
        try:
            out, secs = post(b["base"], key, {"model": m, "temperature": 0, "response_format": {"type": "json_object"},
                                              "messages": [{"role": "user", "content": text}]})
            u = out.get("usage", {})
            print(f"  {m}, {label}: answered in {secs:.0f}s, {u.get('prompt_tokens')} prompt tokens; reply {out['choices'][0]['message']['content'][:40]!r}")
        except urllib.error.HTTPError as e:
            bad = True
            print(f"  {m}, {label}: HTTP {e.code} {e.read()[:300].decode(errors='replace')}")
        except Exception as e:
            bad = True
            print(f"  {m}, {label}: {str(e)[:200]}")
        time.sleep(2)
sys.exit(1 if bad else 0)
