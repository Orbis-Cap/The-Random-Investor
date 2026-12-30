"""Choose the most capable free AI models automatically, every run.

Order of preference (the owner's rule): Google Gemini first, then OpenRouter's free models.
- Gemini: lists the models this key can call (v1beta/models), keeps text models that support
  generateContent, and ranks them by version, then tier (pro > flash > flash-lite), newest first.
  Models that are not free for the key simply fail with a quota error and the next one is tried.
- OpenRouter: lists every model, keeps the ones priced at zero with a context window big enough
  for the protocol plus an evidence pack (100k tokens or more), and ranks them by a capability
  score: known strong families first, then parameter count read from the name, then context.
  "openrouter/free" (OpenRouter's own free router) is the last resort.
The chosen list is written to research/models-in-use.json so every verdict records it, and the
research job re-runs calibration when the top choice changes (protocol 4b drift rule).

To pin models instead, set the repo variable TRI_MODELS to "pin:provider:model,provider:model".
"""
import json, os, re
from common import ROOT, get

MIN_CONTEXT = 100000   # protocol + evidence pack 2.0 is about 40k tokens, plus room for the answer
# Rough capability order of open model families on OpenRouter's free list (higher = stronger).
# Only used to break the tie between free models; reviewed with each calibration run.
FAMILY = [(r"deepseek.*(r1|v3|v4|chat)", 90), (r"qwen3?.*(max|235b|480b|coder)", 88), (r"kimi|moonshot", 87),
          (r"gpt-oss-120b", 86), (r"glm-4\.[5-9]|glm-5", 85), (r"llama-4.*maverick", 84), (r"gemini", 83),
          (r"mistral.*(large|medium)", 80), (r"llama-3\.[13].*(405b|70b)", 78), (r"gpt-oss-20b", 70),
          (r"gemma", 65), (r"llama", 60), (r"mistral|mixtral", 60), (r"qwen", 62)]


def gemini_ranked():
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        return []
    try:
        data = get("https://generativelanguage.googleapis.com/v1beta/models?pageSize=200", headers={"x-goog-api-key": key})
    except Exception as e:
        print("Gemini model list unavailable:", e)
        return []
    out = []
    for m in data.get("models", []):
        name = m["name"].split("/", 1)[1]
        if "generateContent" not in m.get("supportedGenerationMethods", []) or not name.startswith("gemini"):
            continue
        if re.search(r"embed|tts|image|audio|live|vision|aqa|learnlm|robotics|computer", name):
            continue
        ver = re.search(r"gemini-(\d+(?:\.\d+)?)", name)
        v = float(ver.group(1)) if ver else 0
        tier = 3 if "pro" in name else 1 if "lite" in name else 2
        preview = 1 if re.search(r"preview|exp", name) else 0
        out.append(((v, tier, -preview, m.get("inputTokenLimit", 0)), f"gemini:{name}"))
    return [n for _, n in sorted(out, reverse=True)]


def score_openrouter(m):
    mid = m["id"].lower()
    fam = max((s for pat, s in FAMILY if re.search(pat, mid)), default=50)
    size = max((float(x) for x in re.findall(r"(?<![a-z])(\d+(?:\.\d+)?)b\b", mid)), default=0)
    # Size counts as much as the family name: a 550B model with no famous name is not weaker than a 31B one that has one.
    # Active parameters ("a55b") stand for the model's per-word size when it is a mixture of experts.
    active = max((float(x) for x in re.findall(r"\ba(\d+(?:\.\d+)?)b\b", mid)), default=size)
    by_size = 88 if size >= 400 and active >= 30 else 85 if size >= 200 and active >= 20 else 80 if size >= 100 else 0
    return (max(fam, by_size), min(size, 1000), m.get("context_length") or 0)


MIN_PARAMS_B = 20   # a free model smaller than this (by its name) never writes or reviews a verdict
MIN_ACTIVE_B = 10   # mixture-of-experts models: parameters active per word (the "a3b" in a name)


def capable(mid):
    """Big enough to judge a business: a named size of at least MIN_PARAMS_B billion parameters, or, with no size
    in the name, one of the known strong families. A 1.7B model signing off a verdict is no audit."""
    mid = mid.lower()
    # A mixture-of-experts name gives the parameters used per word as "a3b":
    # a 30B model that thinks with 3B at a time is a small model, so the active size must also clear MIN_ACTIVE_B.
    active = [float(x) for x in re.findall(r"\ba(\d+(?:\.\d+)?)b\b", mid)]
    if active and max(active) < MIN_ACTIVE_B:
        return False
    size = max((float(x) for x in re.findall(r"(?<![a-z])(\d+(?:\.\d+)?)b\b", mid)), default=0)
    if size:
        return size >= MIN_PARAMS_B
    return any(re.search(pat, mid) for pat, sc in FAMILY if sc >= 70)


def openrouter_ranked():
    if not os.environ.get("OPENROUTER_API_KEY"):
        return []
    try:
        data = get("https://openrouter.ai/api/v1/models")["data"]
    except Exception as e:
        print("OpenRouter model list unavailable:", e)
        return ["openrouter:openrouter/free"]
    free = [m for m in data if str(m.get("pricing", {}).get("prompt")) in ("0", "0.0") and str(m.get("pricing", {}).get("completion")) in ("0", "0.0")
            and (m.get("context_length") or 0) >= MIN_CONTEXT and m["id"] != "openrouter/free"
            and "text" in (m.get("architecture", {}).get("output_modalities") or ["text"]) and capable(m["id"])]
    ranked = sorted(free, key=score_openrouter, reverse=True)
    return [f"openrouter:{m['id']}" for m in ranked[:6]] + ["openrouter:openrouter/free"]


# The services after Gemini and OpenRouter, in the owner's order (26 Dec 2026): NVIDIA, Cloudflare, Groq. Each switches on only
# when its key is saved as a GitHub Actions secret; all speak the OpenAI chat format.
# - NVIDIA (build.nvidia.com): its trial terms allow development and testing only. The owner keeps it on (26 Dec 2026: "Don't
#   switch off anything") and decides at GO LIVE; deleting the NVIDIA_API_KEY secret turns it off. It gets only filing
#   evidence and the prompts (the desk and the comment moderator never use it: api/_ask.js callable).
# - Cloudflare Workers AI: 10,000 free "neurons" a day (an error, not a bill, when used up), 128k-token context.
# - Groq: about 8,000 tokens a minute, question and answer together, so it takes only a request that fits whole (one heading
#   of a write-up); tpm paces the requests.
# max_chars: the largest prompt a service takes in one request (None = no limit). A bigger request is never cut to fit; it is
# left to the other services. json: the service takes response_format json_object. max_tokens: room for a long answer where
# the service's default is short. list: the service lists its models at base/models.
# Mistral (its API wants a paid plan), SambaNova and Grok (xAI, no free use) were left out at the owner's word; don't add
# other services without it.
BACKUPS = {
    "nvidia": dict(key="NVIDIA_API_KEY", base="https://integrate.api.nvidia.com/v1", max_chars=None, json=False,
                   max_tokens=16000, list=True,
                   prefer=[r"kimi", r"deepseek-(v3|v4|r1)", r"qwen3.*(235b|480b|coder)", r"nemotron.*(super|ultra)", r"gpt-oss-120b", r"glm-5", r"llama-4-maverick"],
                   fallback=["openai/gpt-oss-120b"]),
    "cloudflare": dict(key="CLOUDFLARE_API_TOKEN", needs=["CLOUDFLARE_ACCOUNT_ID"], json=False, max_tokens=16000, list=False,
                       base="https://api.cloudflare.com/client/v4/accounts/{CLOUDFLARE_ACCOUNT_ID}/ai/v1", max_chars=360000,
                       prefer=[], fallback=["@cf/openai/gpt-oss-120b"]),   # @cf/nvidia/nemotron-3-120b-a12b: 410 Gone, 30 Dec
    "groq": dict(key="GROQ_API_KEY", base="https://api.groq.com/openai/v1", max_chars=16000, tpm=8000, json=True, list=True,
                 prefer=[r"gpt-oss-120b", r"qwen3", r"llama-4-maverick", r"kimi"], fallback=["openai/gpt-oss-120b"]),
}


def switched_on(prov):
    """A backup service is used only with its key (and any other setting it needs); deleting the key turns it off."""
    b = BACKUPS[prov]
    return bool(os.environ.get(b["key"])) and all(os.environ.get(n) for n in b.get("needs", []))


def base_url(prov):
    b = BACKUPS[prov]
    return b["base"].format(**{n: os.environ.get(n, "") for n in b.get("needs", [])})


def base_model(spec):
    """The model under a service's name, so one model reached through two services counts once ("groq:openai/gpt-oss-120b",
    "cloudflare:@cf/openai/gpt-oss-120b" and "openrouter:openai/gpt-oss-120b:free" are all gpt-oss-120b)."""
    m = str(spec or "").split(":", 1)[-1] if re.match(r"^[a-z]+:", str(spec or "")) else str(spec or "")
    return re.sub(r":free$", "", m).rsplit("/", 1)[-1].lower()


def backups_ranked():
    """[provider:model] for each backup service that is switched on: its strongest capable models (listed live, else the
    fallback names), at most two per service."""
    out = []
    for prov, b in BACKUPS.items():
        if not switched_on(prov):
            continue
        key = os.environ.get(b["key"])
        ids = []
        if b.get("list", True):
            try:
                data = get(base_url(prov) + "/models", headers={"Authorization": "Bearer " + key})
                ids = [m["id"] for m in data.get("data", []) if isinstance(m, dict) and m.get("id")]
            except Exception as e:
                print(f"{prov} model list unavailable:", e)
        picked = []
        for pat in b["prefer"]:
            picked += [i for i in ids if re.search(pat, i.lower()) and i not in picked and capable(i) and not re.search(r"embed|guard|whisper|tts|vision|ocr|reward|safety", i.lower())]
        out += [f"{prov}:{m}" for m in (picked or b["fallback"])[:2]]
    return out


def choose():
    pin = os.environ.get("TRI_MODELS", "")
    if pin.startswith("pin:"):
        chain = [x.strip() for x in pin[4:].split(",") if x.strip()]
        source = "pinned"
    else:
        g, o = gemini_ranked()[:4], openrouter_ranked()
        source = "auto"
        prev = os.path.join(ROOT, "research", "models-in-use.json")
        if os.path.exists(prev):  # a failed model list keeps the last good choice, so calibration does not flap
            old = json.load(open(prev)).get("chain", [])
            if not g and os.environ.get("GEMINI_API_KEY"):
                g = [c for c in old if c.startswith("gemini:")]
            if o == ["openrouter:openrouter/free"]:
                o = [c for c in old if c.startswith("openrouter:") and (c.endswith("openrouter/free") or capable(c.split(":", 1)[1]))] or o
        chain = g + o + backups_ranked()
    prev = os.path.join(ROOT, "research", "models-in-use.json")
    if not chain:   # no key or no list here (a test, a build with no secrets): the saved list stands, untouched
        try:
            old = json.load(open(prev))
            if old.get("chain"):
                return old
        except (OSError, ValueError):
            pass
        chain = ["gemini:gemini-2.5-flash"]
    info = dict(source=source, chain=chain, top_gemini=next((c for c in chain if c.startswith("gemini:")), None),
                top_openrouter=next((c for c in chain if c.startswith("openrouter:") and not c.endswith("openrouter/free")), None))
    # Only a real job with real keys writes the list the site and every verdict read; tests and keyless runs never do.
    if not os.environ.get("PYTEST_CURRENT_TEST") and (source == "pinned" or os.environ.get("GEMINI_API_KEY") or os.environ.get("OPENROUTER_API_KEY")):
        os.makedirs(os.path.join(ROOT, "research"), exist_ok=True)
        json.dump(info, open(prev, "w"), indent=1)
    return info


def code_version():
    """Hash of the code and protocol that build a research pack and judge it, and of any research or review prompt edited
    on the desk. Calibration certifies this version only: a change to any of these needs a new calibration."""
    import hashlib
    h = hashlib.sha256()
    for f in ("jobs/evidence.py", "jobs/backfill.py", "jobs/research.py", "jobs/review.py", "jobs/prompts.py", "jobs/irsite.py", "tools/style.py", "research/PROTOCOL.md"):
        h.update(open(os.path.join(ROOT, f), "rb").read())
    import prompts   # a research or review prompt edited on the desk is new code too: it needs its own calibration
    for name, v in prompts.verdict_edits().items():
        h.update(f"edited prompt {name} {v}".encode())
    return h.hexdigest()[:12]


def latest_calibration():
    """The newest joined calibration summary (calibrate.py --summary)."""
    import glob
    files = sorted(glob.glob(os.path.join(ROOT, "research", "calibration", "summary-*.json")))
    return json.load(open(files[-1])) if files else None


def calibrated(info, used=None):
    """True when the newest calibration passed the drift rule for the current code version and the same
    top models, and (when given) every model that answered was one of those that answered all 12 cases."""
    c = latest_calibration()
    if not (c and c.get("drift_rule_passed") and c.get("code") == code_version()
            and c.get("top_gemini") == info.get("top_gemini") and c.get("top_openrouter") == info.get("top_openrouter")):
        return False
    return all(u in (c.get("calibrated_models") or []) for u in (used or []))


if __name__ == "__main__":
    import sys
    info = choose()
    if "--needs-calibration" in sys.argv:
        c = latest_calibration()
        same = c and c.get("code") == code_version() and c.get("top_gemini") == info["top_gemini"] and c.get("top_openrouter") == info["top_openrouter"]
        print("no" if same else "yes")
    else:
        print(json.dumps(info, indent=1))
