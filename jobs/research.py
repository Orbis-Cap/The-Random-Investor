"""Warren–Charlie research (RESEARCH-PROTOCOL, version in common.PROTOCOL_VERSION).

The script calculates; the model only judges. Steps:
 1. Evidence pack from SEC EDGAR (point in time: filings on or before the draw date):
    10 years of company facts, ratios, and a peer set (same SIC code, revenue 0.25x–4x)
    with medians and percentiles. Test 7 (valuation) is computed here, not by the model.
 2. Three runs on at least two models (TRI_MODELS), each returns the protocol's JSON.
 3. Schema check, majority vote per test, disagreements listed.
 4. Writes research/<id>/<date>-<kind>.json and an ai_verdict event. The workflow opens a
    pull request; nothing enters the Warren–Charlie Portfolio until the owner records an
    owner_decision (accept, or override with a written reason).

Providers (free first): gemini (Google AI Studio free tier), openrouter (":free" models),
ollama (local), claude (paid, Anthropic SDK). Keys come only from environment secrets.

A run that stops half way keeps every finished part privately until the company is complete (jobs/outside.py); the next run,
or an AI the owner uses, does only what is left.

  python3 jobs/research.py CIK0000320193 [--kind entry|review] [--date YYYY-MM-DD] [--pack-only]
"""
import argparse, collections, datetime as dt, json, os, re, sys, time, urllib.error, urllib.request
from common import ROOT, add, events, company, PROTOCOL_VERSION

PROTOCOL = open(os.path.join(ROOT, "research", "PROTOCOL.md"), encoding="utf-8").read()
LAST_MODEL = {}
TEST_NAMES = ["Understandability", "Durable competitive advantage (moat)", "Business economics", "Management",
              "Balance sheet", "Predictability", "Valuation and margin of safety"]
TEST_KEYS = ["understand", "moat", "economics", "management", "balance", "predict", "valuation"]


# ---------------------------------------------------------------- evidence pack
def evidence_pack(cid, date, price, comp=None):
    """Full protocol evidence pack (jobs/evidence.py, pack 2.0)."""
    import evidence
    c = comp or company(events(), cid)
    return evidence.build(c.get("cik"), date, price, ticker=c.get("ticker"))


# ---------------------------------------------------------------- providers
PATIENT = [None]   # set while asking one of the best models: wait longer for it before falling back


def best_models(chain):
    """The two best models of each provider. At one company a day, they are worth waiting a few minutes for."""
    out = []
    for prov in ("gemini:", "openrouter:", "claude:"):
        out += [c for c in chain if c.startswith(prov)][:2]
    return set(out)


def patient(ask_fn, best):
    """ask_fn, but a busy best model is retried for several minutes (TRI_BEST_TRIES) before the next model is tried."""
    def wrapped(prov, model, prompt):
        PATIENT[0] = int(os.environ.get("TRI_BEST_TRIES", "5")) if f"{prov}:{model}" in best else None
        try:
            return ask_fn(prov, model, prompt)
        finally:
            PATIENT[0] = None
    return wrapped


# Every AI request this process makes, by model and outcome, printed when it ends: the free daily allowances are small, so
# each run's log gives the real count.
REQUESTS = collections.Counter()
_SENT = collections.defaultdict(list)   # (time, estimated tokens) of the last minute's requests, per service with a tpm


def _pace(provider, prompt, tpm):
    """Waits until a request fits the service's tokens-a-minute allowance (question and answer, about 3 characters a token),
    so a free plan's per-minute limit isn't mistaken for its daily one."""
    need = len(prompt) // 3 + 2500
    while True:
        now = time.time()
        _SENT[provider] = [(t, n) for t, n in _SENT[provider] if now - t < 60]
        if not _SENT[provider] or sum(n for _, n in _SENT[provider]) + need <= tpm:
            break
        time.sleep(max(1, 60 - (now - _SENT[provider][0][0])))
    _SENT[provider].append((time.time(), need))


def _report_requests():
    if REQUESTS:
        ok = sum(v for (m, r), v in REQUESTS.items() if r == "answered")
        print(f"AI requests this run: {ok} answered, {sum(REQUESTS.values()) - ok} refused or failed; by model: "
              + "; ".join(f"{m} {r} x{v}" for (m, r), v in sorted(REQUESTS.items())), flush=True)


import atexit as _atexit  # noqa: E402
_atexit.register(_report_requests)


def _post(url, body, headers, tries=None):
    """POST with polite back-off on busy or rate-limited services (429/500/502/503/504)."""
    tries = tries or PATIENT[0] or int(os.environ.get("TRI_BUSY_TRIES", "2"))
    import urllib.error
    who = body.get("model") or url.rsplit("/", 1)[-1].split(":")[0]
    for n in range(tries):
        req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json",
                                     # Groq's front door refuses Python's default User-Agent (403, "error code: 1010", 30 Dec); a plain
                                     # name of our own, never the SEC contact address, goes to the AI services
                                     "User-Agent": "TRI-research/1.0", **headers})
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                out = json.loads(r.read())
            REQUESTS[(who, "answered")] += 1
            return out
        except urllib.error.HTTPError as e:
            REQUESTS[(who, f"HTTP {e.code}")] += 1
            if e.code not in (429, 500, 502, 503, 504) or n == tries - 1:
                raise
            wait = min(120, int(e.headers.get("Retry-After") or 0) or 15 * 2 ** n)
            print(f"  service busy ({e.code}); waiting {wait}s (try {n + 1} of {tries})", flush=True)
            time.sleep(wait)


def ask(provider, model, prompt):
    if provider == "gemini":
        r = _post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                  {"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"temperature": 0, "responseMimeType": "application/json"}},
                  {"x-goog-api-key": os.environ["GEMINI_API_KEY"]})
        return r["candidates"][0]["content"]["parts"][0]["text"]
    if provider == "openrouter":
        r = _post("https://openrouter.ai/api/v1/chat/completions",
                  {"model": model, "temperature": 0, "response_format": {"type": "json_object"}, "messages": [{"role": "user", "content": prompt}]},
                  {"Authorization": "Bearer " + os.environ["OPENROUTER_API_KEY"]})
        LAST_MODEL["openrouter"] = r.get("model", model)   # the free model actually used
        return r["choices"][0]["message"]["content"]
    import models as _models
    if provider in _models.BACKUPS:   # the services after Gemini and OpenRouter, OpenAI chat format (models.BACKUPS)
        b = _models.BACKUPS[provider]
        if not _models.switched_on(provider):
            raise RuntimeError(f"{provider}: switched off (its key isn't saved): 403 Forbidden")
        if b["max_chars"] and len(prompt) > b["max_chars"]:
            raise RuntimeError(f"{provider}: prompt of {len(prompt)} characters is over its free plan's limit; skipped")
        if b.get("tpm"):
            _pace(provider, prompt, b["tpm"])
        body = {"model": model, "temperature": 0, "messages": [{"role": "user", "content": prompt}]}
        if b.get("json", True):
            body["response_format"] = {"type": "json_object"}
        if b.get("max_tokens"):
            body["max_tokens"] = b["max_tokens"]
        r = _post(_models.base_url(provider) + "/chat/completions", body, {"Authorization": "Bearer " + os.environ[b["key"]]})
        return r["choices"][0]["message"]["content"]
    if provider == "ollama":
        r = _post(os.environ.get("OLLAMA_URL", "http://localhost:11434") + "/api/generate",
                  {"model": model, "prompt": prompt, "stream": False, "format": "json", "options": {"temperature": 0}}, {})
        return r["response"]
    if provider == "claude":  # paid option; pip install anthropic; ANTHROPIC_API_KEY
        import anthropic
        client = anthropic.Anthropic()
        with client.messages.stream(model=model or "claude-opus-5-5", max_tokens=32000, thinking={"type": "adaptive"},
                                    messages=[{"role": "user", "content": prompt}]) as s:
            msg = s.get_final_message()
        if msg.stop_reason == "refusal":
            raise RuntimeError("model declined")
        return "".join(b.text for b in msg.content if b.type == "text")
    raise ValueError("unknown provider " + provider)


def parse_json(text):
    if not text:
        raise ValueError("empty answer (the service returned no text)")
    text = text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1].rsplit("```", 1)[0]
    return json.loads(text[text.find("{"): text.rfind("}") + 1])


# Decision steps per test (PROTOCOL.md section 2). Test 7 is decided by the script.
STEPS = {1: 5, 2: 7, 3: 5, 4: 10, 5: 5, 6: 5}   # protocol 3.2 added Test 6 step 5
METHOD_QS = {1: ["A1", "A2", "A3", "A4"], 2: ["B1", "B2", "B3", "B4", "B5"], 4: ["C1", "C2", "C3", "C4", "C5"]}
MIN_REASONING_WORDS = 250   # section 0a item 9: every step, method question, figure row and lens factor, by name


def failed_steps(t):
    """The step numbers a Fail names, as ints: accepts 2, "2", "4.2" or "step 2"; None when malformed."""
    v = t.get("failed_steps")
    if not isinstance(v, list) or not v:
        return None
    out = []
    for x in v:
        m = re.fullmatch(r"\s*(?:step\s*)?(?:(\d+)\.)?(\d+)\s*", str(x), re.I)
        if not m or (m.group(1) and int(m.group(1)) != t.get("id")):
            return [0]
        out.append(int(m.group(2)))
    return out


def check(run, kind, corpus=None):
    """Protocol shape and house-style checks for one run. corpus: the normalised text the model was
    given (pack and protocol); a quotation found nowhere in it or in the run's evidence is refused."""
    errs = []
    if not isinstance(run, dict) or not isinstance(run.get("tests", []), list) or not all(isinstance(t, dict) for t in run.get("tests", [])):
        return ["the reply is not the protocol's JSON shape (an object with a list of test objects)"]
    tests = run.get("tests", [])
    if len(tests) != (7 if kind == "entry" else 6):
        errs.append(f"expected {7 if kind == 'entry' else 6} tests, got {len(tests)}")
    for t in tests:
        if t.get("result") not in ("pass", "fail"):
            errs.append(f"test {t.get('id')}: result must be pass or fail")
        if t.get("result") == "pass" and not t.get("evidence"):
            errs.append(f"test {t.get('id')}: a pass needs evidence")
        if t.get("result") == "fail" and not (t.get("evidence") or t.get("missing")):
            errs.append(f"test {t.get('id')}: a fail needs evidence or a missing list")
        tid = int(t["id"]) if str(t.get("id", "")).isdigit() else None
        if t.get("result") == "fail" and tid in STEPS:
            fs = failed_steps({**t, "id": tid})
            if not fs:
                errs.append(f"test {t.get('id')}: a fail must name the decision steps that failed (failed_steps)")
            elif any(not 1 <= n <= STEPS[tid] for n in fs):
                errs.append(f"test {tid}: failed_steps {fs} are not steps of this test (it has steps 1 to {STEPS[tid]}); "
                            "only the test's own steps can fail it")
        if len(str(t.get("one_liner", "")).split()) >= 20 or not t.get("one_liner"):
            errs.append(f"test {t.get('id')}: one_liner must be under 20 words")
        import plain   # the one-liner can reach a visitor: no inside words (protocol, pack, step 3, Method C, field_names…)
        for pat in plain.JARGON + plain.INTERNALS:
            if pat in (r"\bfield\b", r"\bobject\b"):   # ordinary words in a company's own business (an oil field)
                continue
            m = re.search(pat, str(t.get("one_liner", "")), re.I)
            if m:
                errs.append(f"test {t.get('id')}: one_liner uses an inside word ({m.group(0)}); say it about the company in plain words")
                break
        if t.get("id") in (1, 2, 4) and not t.get("method_answers"):
            errs.append(f"test {t.get('id')}: method_answers required")
        # Section 0a item 9, exhaustive. Every decision step answered by number, every method question
        # answered, and enough words to cover the figure rows and the lens factors.
        rs = str(t.get("reasoning", ""))
        if tid in STEPS:
            if len(rs.split()) < MIN_REASONING_WORDS:
                errs.append(f"test {tid}: reasoning has {len(rs.split())} words; cover every step, every figure row for this test (value against "
                            f"the peers) and every factor of the company's lens (section 2b), at least {MIN_REASONING_WORDS} words")
            skipped = [n for n in range(1, STEPS[tid] + 1) if not re.search(rf"\bstep\s*{n}\b", rs, re.I)]
            if skipped:
                errs.append(f"test {tid}: reasoning skips step(s) {skipped}; answer every decision step by number, passed ones too")
            ma = t.get("method_answers")
            if tid in METHOD_QS and isinstance(ma, dict):
                gone = [q for q in METHOD_QS[tid] if not any(str(k).upper().startswith(q) for k in ma)]
                if gone:
                    errs.append(f"test {tid}: method_answers lacks {gone}")
            if tid == 1 and not re.search(r"\blens\b|kind of business", rs, re.I):
                errs.append("test 1: name the kind of business and its lens (section 2b) at the start")
        if corpus is not None:
            import style
            for q in style.unsourced_quotes(t, corpus):
                errs.append(f"test {t.get('id')}: quotation found in no source: {q[:40]}")
    return errs


def combine(runs, pack, kind):
    by, lens = collections.defaultdict(list), collections.defaultdict(list)
    for r in runs:
        for t in r["tests"]:
            by[int(t["id"])].append(t)
            lens[int(t["id"])].append(r.get("role"))   # which lens cast each vote (section 0e)
    tests, disagreements = [], []
    for i in range(1, 8 if kind == "entry" else 7):
        votes = [t["result"] for t in by[i]]
        if i == 7:   # the script decides Test 7
            res = pack["test7"]["result"]
        else:
            res = "pass" if votes.count("pass") > len(votes) / 2 else "fail"  # ties fail
        if len(set(votes)) > 1:
            disagreements.append(i)
        best = next((t for t in by[i] if t["result"] == res), by[i][0] if by[i] else {})
        tests.append({**best, "id": i, "name": TEST_NAMES[i - 1], "result": res, "votes": votes,
                      **({"vote_roles": lens[i]} if any(lens[i]) else {})})
    overall = "pass" if all(t["result"] == "pass" for t in tests) else "fail"
    return dict(tests=tests, overall=overall, disagreements=disagreements)


COMMON = set("""business machines general motors american national united first bank financial services energy health healthcare
technology technologies data systems communications media power capital trust royal standard international global holdings group
company corporation incorporated limited industries brands products foods pharmaceuticals therapeutics resources partners realty
properties insurance life mutual home homes car rental motor electric gas water oil petroleum air airlines new old north south east
west pacific atlantic central southern northern western eastern street square digital network networks solutions software
entertainment consumer retail stores markets market international""".split())


GENERIC_WORDS = set("""a an the of and or for to in on at by with agreement amended amendment restated restatement plan plans rights
agent board closing date exchange act securities business combination meeting information circular notice internet availability
materials options option shares share earnout original proposal transaction transactions financing framework notes note credit
facility facilities loan loans indenture warrants warrant units unit stock common preferred subsidiary subsidiaries merger arrangement
offering registration statement annual report form proxy committee audit compensation trust trustee directors director officers
officer chief executive financial operating accounting principles generally accepted internal control reporting code ethics conduct
policy policies program incentive equity award awards long-term term revolving senior secured convertible debentures bonds purchase
sale sales services service supply offtake royalty stream lease contract contracts project projects mine mines deposit property
properties facility plant refinery field mill site operations operation department bank government federal state county city
fiscal year quarter period effective time record holders holder shareholders stockholders say-on-pay pay vote votes resolution
amendment restatement ltip lti psu rsu shareholder vested sponsor extension assumed equity standby say nobos obos
related person persons party parties approval review""".split())
GENERIC_ACR = set("""SEC GAAP IFRS IRS CEO CFO COO CTO CODM EPS EBITDA MD&A NYSE NASDAQ FASB PCAOB US USA U.S. LLC LP INC ESG EPC
FEED PEA PFS DFS NI SK S-K S-X ESOP RSU PSU LTIP ROU NOL OTC TSX ASX AMEX OSHA MSHA EPA FDA DOE DOD DOJ FTC FCC NRC
COSO ERISA FICA ATM IPO SPAC PIPE NAV AI ML LLM IT IP API APIS SAAS PAAS IAAS CPU GPU IOT B2B B2C DNS BGP TLD TLDS GTLD GTLDS CCTLD CCTLDS
RIR RIRS RPKI DDOS VPN WAN LAN SSL TLS HTTP HTTPS URL URLS EMEA APAC LATAM AMER EU UK UAE OECD GDP CPI HR R&D SG&A M&A ARR MRR KPI KPIS
ROI ROE ROA ROIC FX LIBOR SOFR ESPP PP&E OEM OEMS SKU SKUS QA QC ISO EBIT ERP CRM CAGR YOY B2G NFT ESG IRA DOC ADR ADS""".split())
TAILS = ("Project", "Mine", "Deposit", "Property", "Facility", "Plant", "Refinery", "Field", "Mill", "Site", "Brand", "Platform")


def defined_terms(pack):
    """[(term, label)] for names the pack's own text defines or keeps repeating (see blind)."""
    import re
    text = json.dumps(pack, ensure_ascii=False).replace("\\n", " ").replace('\\"', '"')
    found = set(re.findall(r'[(]\s*(?:the\s+)?[“"]([A-Z][^”"]{1,60})[”"]\s*[)]', text))
    found |= set(re.findall(r'(?:known as|referred to as|called)\s+(?:the\s+)?[“"]([A-Z][^”"]{1,60})[”"]', text))
    tail = "|".join(TAILS)
    for m in re.findall(r"\b((?:[A-Z][a-z]+ ){1,3})(" + tail + r")\b", text):
        phrase = (m[0] + m[1]).strip()
        if text.count(phrase) >= 3:
            found.add(phrase)

    def distinctive(w):
        parts = [x for x in re.split(r"-", w) if x]
        if len(parts) > 1:
            return any(distinctive(x) for x in parts)
        if re.fullmatch(r"[A-Z][A-Za-z&.]*[A-Z][A-Za-z&.]*s?|[A-Z]{2,}", w):      # acronym such as SEG, ECRC, DoW, OTPs
            return w.upper().rstrip("S") not in GENERIC_ACR and w.upper() not in GENERIC_ACR and w.lower() not in GENERIC_WORDS
        return w[:1].isupper() and w.lower().strip(".,") not in GENERIC_WORDS and w.lower().strip(".,") not in COMMON

    out, letter_of = {}, {}
    for term in sorted(found, key=lambda x: (-len(x), x)):   # a fixed order, so the labels are the same in every process
        words = re.split(r"[\s/]+", term.strip())
        if not any(distinctive(w) for w in words):
            continue
        core = words[:]
        while core and not distinctive(core[-1]):
            core.pop()
        while core and not distinctive(core[0]):
            core.pop(0)
        core = " ".join(core)
        if core not in letter_of:
            n = len(letter_of)
            letter_of[core] = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"[n] if n < 26 else str(n)
        L = letter_of[core]
        out.setdefault(term, f"{words[-1]} {L}" if words[-1] in TAILS else f"Name {L}")
        if len(core) >= 3:
            out.setdefault(core, f"Name {L}")
    return sorted(out.items(), key=lambda kv: len(kv[0]), reverse=True)


MARKET = re.compile(r"(?i)share\s*price|stock\s*price|closing\s*price|market\s*capitali[sz]ation|market\s*value\s*of|trading\s*(price|range|volume)|price\s*range|"
                    r"52[- ]week|total\s*shareholder\s*return|\bTSR\b|traded\s*at|per\s*share\s*price|price\s*per\s*(common\s*)?share|enterprise\s*value")


def no_market_data(text):
    """Website documents (annual reports especially) quote the share price; blinding removes every
    line that does, and web addresses (they name the company)."""
    out = [("[market data removed]" if MARKET.search(l) else l) for l in text.split("\n")]
    return re.sub(r"(?i)\b(https?://\S+|www\.\S+)", "[web address]", "\n".join(out))


_WEB = r"(?:https?://|www\.)\S+|[\w.+-]+@[\w-]+(?:\.[\w-]+)+|\b[\w-]+(?:\.[\w-]+)*\.(?:com|net|org|io|co|us|info|biz|ai|tv)\b\S*"


def _ordinary_word(w, pack):
    """The company's name, or its first word, is also an ordinary word in its own filings ("best practices", "target
    customers", "under the agreement"): then it is hidden only where it starts with a capital ("Target", "TARGET"), never
    in lower case (critic 137). Web and email addresses don't count as ordinary use ("verisign.com")."""
    text = re.sub(_WEB, " ", json.dumps(pack, ensure_ascii=False), flags=re.I)
    return w.lower() in COMMON or re.search(r"(?<![\w])" + re.escape(w.lower()) + r"(?![\w])", text) is not None


def _name_pattern(w, ordinary):
    """A name in any capitals ("VeriSign", "Verisign", "VERISIGN"), also as the start of a brand written as one word
    ("AppleCare"), never inside an ordinary word ("Targeted", "Bestow"). An ordinary word is matched only capitalised."""
    out = []
    for k, c in enumerate(w):
        if c.isalpha():
            out.append(c.upper() if ordinary and k == 0 else f"[{c.lower()}{c.upper()}]")
        elif c.isspace():
            out.append(r"\s+")
        else:
            out.append(re.escape(c))
    return re.compile(r"(?<![\w])" + "".join(out) + r"(?![a-z])")


def blind(pack):
    """Protocol rule 6: the researcher sees no name, ticker, price or market data.
    Names become "the Company" / "Peer n"; the price and every price-based number are removed and
    only the script's Test 7 result is passed on. The full pack is kept on file for audit."""
    import re
    co = pack.get("company") or {}
    names = [n for n in [co.get("name")] + list(co.get("former_names") or []) if n]
    phrases = set()
    for n in names:
        base = n.strip()
        for _ in range(3):   # "Best Buy Co., Inc." -> "Best Buy"
            base = re.sub(r"[,.]?\s+(inc|corp|corporation|co|company|ltd|limited|plc|n\.?v|s\.?a|holdings?|group|/\w+/?)\.?$", "", base, flags=re.I)
        base = re.sub(r"\s*/\w+/?$", "", base)
        phrases.update({n.strip(), base.strip()})
        first = re.split(r"[\s,.&-]+", base.strip())[0]
        if len(first) > 3 and first.lower() not in COMMON:
            phrases.add(first)
    tickers = {t for t in ([co.get("ticker")] + list(co.get("tickers") or [])) if t and len(t) >= 3}
    b = json.loads(json.dumps(pack))
    b["company"] = dict(label="the Company", sic=co.get("sic"), sic_description=co.get("sic_description"), bank_or_insurer=co.get("bank_or_insurer"))
    b.pop("price", None)
    b.pop("audit", None)   # SimFin cross-check: for people only (today's restated data could carry hindsight)
    t7 = pack.get("test7") or {}
    b["test7"] = {k: t7.get(k) for k in ("rule", "result", "reason", "price_at_or_below_value", "multiple_at_or_below_peer_p25", "missing", "data_gap",
                                         "growth_used", "growth_note", "discount_rate", "peer_multiples_n") if k in t7}
    b["test7"]["note"] = "Decided by the script from the price; the price and every price-based number are withheld."
    ps = b.get("peer_set") or {}
    ps["members"] = [dict(label=f"Peer {i + 1}", revenue=m.get("revenue")) for i, m in enumerate(ps.get("members") or [])]
    ms = b.get("market_share")
    if isinstance(ms, dict) and ms.get("largest_competitors"):   # rivals by label, like peers
        ms["largest_competitors"] = [dict(label=f"Competitor {i + 1}", revenue=c.get("revenue"), share=c.get("share"))
                                     for i, c in enumerate(ms["largest_competitors"])]
    ins = (b.get("documents") or {}).get("insider_trades_24m")
    if isinstance(ins, dict):   # names become roles; trade values carry the share price, so only share counts stay
        for k in [k for k in ins if k.endswith("_value")]:
            ins.pop(k)
        ins["by_person"] = [dict(label=f"Insider {i + 1}", title=v.get("title"),
                                 **{a: c for a, c in v.items() if a != "title" and not a.endswith("_value")})
                            for i, v in enumerate((ins.get("by_person") or {}).values())]
        ins["large_holders_not_officers"] = [dict(label=f"Large holder {i + 1}", **v)
                                             for i, v in enumerate((ins.get("large_holders_not_officers") or {}).values())]
    web = (b.get("documents") or {}).get("company_website")
    if isinstance(web, dict):   # protocol 1e: ids, kinds and dates only (titles and addresses name the company)
        b["documents"]["company_website"] = {k: v for k, v in dict(
            source=web.get("source"), why=web.get("why"), note=web.get("note"), error=web.get("error"), skipped=web.get("skipped"),
            documents=[dict(id=d["id"], type=d["type"], year=d.get("year"), published=d.get("published"), pages=d.get("pages"))
                       for d in web.get("documents") or []],
            sections={k: [dict(doc=x["doc"], type=x["type"], year=x.get("year"), text=no_market_data(x["text"])) for x in v]
                      for k, v in (web.get("sections") or {}).items()}).items() if v}
    if "filings" in b:   # pack 1.x
        b["filings"] = [dict(doc=f["doc"], date=f["date"]) for f in b.get("filings") or []]
    pats = []
    phrases = {w for w in phrases if w}
    # A web or email address that holds the name goes whole ("www.verisign.com", "ir@apple.com")
    stems = sorted({re.sub(r"[^a-z0-9]", "", w.lower()) for w in phrases if len(re.sub(r"[^a-z0-9]", "", w.lower())) >= 4}, key=len, reverse=True)
    if stems:
        labels = {t.lower() for t in [co.get("ticker")] + list(co.get("tickers") or []) if t}   # "gm.com": a host named by the ticker
        hit = lambda u: any(x in re.sub(r"[^a-z0-9]", "", u.lower()) for x in stems) or bool(labels & set(re.split(r"[^a-z0-9-]+", u.lower())))
        pats.append((re.compile(r"(?:" + _WEB + r")", re.I), lambda m: "[web address]" if hit(m.group(0)) else m.group(0)))
    for w in sorted(phrases, key=len, reverse=True):
        pats.append(_name_pattern(w, not re.search(r"\s", w) and _ordinary_word(w, pack)))
    for t in sorted(tickers, key=len, reverse=True):
        pats.append(re.compile(r"(?<![\w$])" + re.escape(t) + r"(?![\w])"))
    # Short tickers too (GE, F, T): whole word, case-sensitive.
    for t in {t for t in ([co.get("ticker")] + list(co.get("tickers") or [])) if t and len(t) < 3}:
        pats.append(re.compile(r"(?<![\w$&-])" + re.escape(t) + r"(?![\w&-])"))
    # Brand-like names the filings define (P7): “Elk Creek Project”, (“SEG”), known as the “X”,
    # and capitalised names of a project, mine or plant that recur. Each becomes a neutral label
    # ("Project A"); its distinctive part ("Elk Creek") is hidden everywhere too. Geography and the
    # commodity stay, since the business has to be understood (protocol, "what can't be fully blinded").
    for term, label in defined_terms(pack):
        pats.append((re.compile(r"(?<![\w])" + re.escape(term) + r"(?![\w])"), label))
    def scrub(o):        # on each string value, so JSON escapes such as \n never hide a word boundary
        if isinstance(o, str):
            for p in pats:
                o = p[0].sub(p[1], o) if isinstance(p, tuple) else p.sub("the Company", o)
            return re.sub(r"\b([Tt])he the Company\b", r"\1he Company", o)   # "The Home Depot" -> "The Company"
        if isinstance(o, dict):
            return {k: scrub(v) for k, v in o.items()}
        if isinstance(o, list):
            return [scrub(v) for v in o]
        return o
    return scrub(b)


# ---- Unblinding for readers ---------------------------------------------------------------------------------------------
# The researcher works blind (rule 6). A visitor reads the write-ups with the real names back: "the Company", "Peer n",
# "Competitor n", "Insider n", "Large holder n" and the defined-term labels ("Name J", "Project A") are mapped back from the
# full pack. Anything that still looks like a label after that is refused by the write-up checks and never shown.
PLACEHOLDER = re.compile(r"\b(?:Name|" + "|".join(TAILS) + r") (?:[A-Z]|\d{2})\b|\b(?:Peer|Competitor|Insider|Large holder) \d+\b")


def nice_name(n, person=False):
    """'COGNIZANT TECHNOLOGY SOLUTIONS CORP' -> 'Cognizant Technology Solutions'; Form 4 'CALYS JOHN' -> 'John Calys'."""
    import html as _h
    n = re.sub(r"\s+", " ", _h.unescape(str(n or ""))).strip()
    if person and re.search(r"(?i)\b(inc|corp|corporation|llc|l\.?p|ltd|plc|trust|fund|funds|capital|holdings?|partners|management|group|bank|co)\b\.?", n):
        person = False
    if person:
        parts = n.replace(",", " ").split()
        if len(parts) >= 2:
            n = " ".join(parts[1:] + parts[:1])
    else:
        n = re.sub(r"\s*/\w+/?\s*$", "", n)
        for _ in range(2):
            n = re.sub(r"[,.]?\s+(inc|corp|corporation|co|company|ltd|limited|plc|n\.?v|s\.?a|l\.?p|llc|holdings?)\.?$", "", n, flags=re.I).strip()
    if n.isupper() or n.islower():
        small = {"and", "of", "the", "for", "&"}
        n = " ".join(w.lower() if w.lower() in small and i else (w if len(w) <= 3 and not person and w.lower() not in {"the", "new", "one", "red", "big", "sun", "box", "fox"} else w.capitalize()) for i, w in enumerate(n.split()))
    return n


def _term_labels(pack, blinded=None):
    """{label: real words} for the defined-term labels. The blinded pack on file is the truth: each label is read back
    from the words that stand just before it in both texts. Without it, the labels are worked out again (a fixed order)."""
    terms = defined_terms(pack)
    if blinded is not None:
        try:
            if blind(pack) == blinded:   # made with today's fixed order: the worked-out labels are exact and complete
                blinded = None
        except Exception:
            pass
    if blinded is None:
        by = {}
        text = json.dumps(pack, ensure_ascii=False)
        for t, l in terms:
            by.setdefault(l, []).append(t)
        return {l: max(ts, key=lambda t: (len(re.findall(r"(?<![\w])" + re.escape(t) + r"(?![\w])", text)), len(t))) for l, ts in by.items()}
    votes = {}
    by_len = sorted({t for t, _ in terms}, key=len, reverse=True)
    lab = re.compile(r"\b(?:Name|" + "|".join(TAILS) + r") (?:[A-Z]|\d{2})\b")
    dirty = re.compile(r"\b(?:Name|" + "|".join(TAILS) + r") (?:[A-Z]|\d{2})\b|the Company")

    def walk(f, b):
        if isinstance(f, dict) and isinstance(b, dict):
            for k in f:
                if k in b:
                    walk(f[k], b[k])
        elif isinstance(f, list) and isinstance(b, list) and len(f) == len(b):
            for x, y in zip(f, b):
                walk(x, y)
        elif isinstance(f, str) and isinstance(b, str) and f != b:
            for m in lab.finditer(b):
                ctx = b[max(0, m.start() - 40):m.start()]
                cut = list(dirty.finditer(ctx))
                if cut:
                    ctx = ctx[cut[-1].end():]
                if len(ctx) < 12:
                    continue
                after = b[m.end():m.end() + 40]
                cut = list(dirty.finditer(after))
                if cut:
                    after = after[:cut[0].start()]
                for at in [i.start() for i in re.finditer(re.escape(ctx), f)][:3]:
                    rest = f[at + len(ctx):at + len(ctx) + 200]
                    end = rest.find(after) if len(after) >= 3 else -1
                    hit = rest[:end].strip() if end > 0 else next((t for t in by_len if rest.startswith(t)), None)
                    if hit and len(hit) <= 80 and not dirty.search(hit):
                        votes.setdefault(m.group(0), {}).setdefault(hit, 0)
                        votes[m.group(0)][hit] += 1
                        break
    walk(pack, blinded)
    out = {l: max(v.items(), key=lambda kv: (kv[1], len(kv[0])))[0] for l, v in votes.items()}
    return out


def unblind_map(pack, blinded=None, name=None):
    """[(pattern, real words)], longest label first, for unblind()."""
    pack = pack or {}
    co = pack.get("company") or {}
    pairs = []
    if name or co.get("name"):
        pairs.append((r"\b[Tt]he Company\b", nice_name(name or co.get("name"))))
    for i, m in enumerate((pack.get("peer_set") or {}).get("members") or []):
        pairs.append((rf"\bPeer {i + 1}\b(?!\d)", nice_name(m.get("name") or m.get("label") or "")))
    for i, c in enumerate((pack.get("market_share") or {}).get("largest_competitors") or [] if isinstance(pack.get("market_share"), dict) else []):
        pairs.append((rf"\bCompetitor {i + 1}\b(?!\d)", nice_name(c.get("name") or "")))
    ins = (pack.get("documents") or {}).get("insider_trades_24m") or {}
    if isinstance(ins, dict):
        import html as _h
        for i, (who, v) in enumerate((ins.get("by_person") or {}).items() if isinstance(ins.get("by_person"), dict) else []):
            title = _h.unescape(str((v or {}).get("title") or "")).strip()
            pairs.append((rf"\bInsider {i + 1}\b(?!\d)", nice_name(who, person=True) + (f" ({title})" if title else "")))
        for i, who in enumerate((ins.get("large_holders_not_officers") or {}).keys() if isinstance(ins.get("large_holders_not_officers"), dict) else []):
            pairs.append((rf"\bLarge holder {i + 1}\b(?!\d)", nice_name(who)))
    for l, t in _term_labels(pack, blinded).items():
        pairs.append((r"\b" + re.escape(l) + r"\b", t))
    pairs = [(p, r) for p, r in pairs if r]
    pairs.sort(key=lambda pr: -len(pr[0]))
    return [(re.compile(p), r) for p, r in pairs]


def clean_text(s):
    """Markdown never reaches a reader: bold/italic marks, code ticks and heading hashes go."""
    if not isinstance(s, str) or re.match(r"https?://", s):
        return s
    s = s.replace("**", "").replace("__", "").replace("`", "")
    s = re.sub(r"(?m)^[ \t]{0,3}#{1,6}[ \t]+", "", s)
    return round_numbers(s)


def round_numbers(s):
    """House style: numbers a reader sees are rounded. A figure written with three or more
    decimals (1.5414 years, 14.5584 times) shows one (1.5, 14.6); a percentage with two or more shows one (85.54% -> 85.5%)."""
    s = re.sub(r"(?<![\w.,/-])(-?\d+\.\d{2,})%", lambda m: f"{float(m.group(1)):.1f}%", s)
    return re.sub(r"(?<![\w.,/$-])(-?\d+\.\d{3,})(?![\d.%])", lambda m: (f"{float(m.group(1)):.2g}" if abs(float(m.group(1))) < 1 else f"{float(m.group(1)):.1f}"), s)


def unblind(o, maps):
    """Every string in o with the real names back and markdown removed (keys and web addresses stay as they are)."""
    if isinstance(o, str):
        if re.match(r"https?://", o):
            return o
        for p, r in maps:
            o = p.sub(lambda _m, r=r: r, o)
        return clean_text(o)
    if isinstance(o, dict):
        return {k: unblind(v, maps) for k, v in o.items()}
    if isinstance(o, list):
        return [unblind(v, maps) for v in o]
    return o


def pack_names(outdir, date):
    """(pack, blinded pack) file names for this run. A pack that a verdict cites (its pack_file) is never
    overwritten: a later run the same day writes <date>-2-pack.json, <date>-3-pack.json, and so on (P8)."""
    import glob as _g
    cited = set()
    for f in _g.glob(os.path.join(outdir, "*.json")):
        if f.endswith("pack.json") or f.endswith("pack-blinded.json"):
            continue
        try:
            pf = json.load(open(f, encoding="utf-8")).get("pack_file")
        except Exception:
            continue
        if pf:
            cited.add(pf)
    n = 1
    while True:
        name = f"{date}-pack.json" if n == 1 else f"{date}-{n}-pack.json"
        if name not in cited:
            return name, name.replace("-pack.json", "-pack-blinded.json")
        n += 1


def pack_order(path):
    """Sort key for pack files: by date, then by run number (<date>-pack.json is run 1)."""
    import re as _re
    m = _re.match(r"(\d{4}-\d{2}-\d{2})(?:-(\d+))?-pack", os.path.basename(path))
    return (m.group(1), int(m.group(2) or 1)) if m else (os.path.basename(path), 0)


def reviewed(pack, combo, used, kind, prompt, runs=None, tape=None, writers=None, nobody=False):
    """Section 4d: a second model questions the verdict, up to review.MAX_ROUNDS rounds, before it is posted.
    Returns (final combo, review record); raises review.Incomplete (a RuntimeError) when either AI can't be reached.
    tape, writers: see review.review. nobody: no free reviewer is answering, so only finished steps are read."""
    import models, review, style
    corpus = style._norm(prompt.replace("\\n", " "))
    chain = [c for c in models.choose()["chain"] if c not in DEAD]
    if chosen("TRI_REVIEW_MODEL"):
        chain = [chosen("TRI_REVIEW_MODEL")]   # chosen on the desk: that model alone
    if nobody:
        chain = []
    return review.review(PROTOCOL, blind(pack), combo, used, kind, chain, patient(ask, best_models(chain)), parse_json, check, corpus,
                         pause=float(os.environ.get("TRI_PAUSE", "4")), runs=runs, tape=tape, writers=writers)


def _rounds(rec):
    import review
    return review.rounds_of_questions(rec)


def review_summary(rec):
    """The short form of the review that goes on the ai_verdict event and the company page."""
    return dict(reviewer=rec["reviewer"], reviewers=rec.get("reviewers") or [rec["reviewer"]], rounds=_rounds(rec), outcome=rec["outcome"],
                disputed=[TEST_KEYS[i - 1] for i in rec["disputed"]], changed=[TEST_KEYS[i - 1] for i in rec["changed"]],
                objections=sum(len(o["objections"]) for r in rec["rounds"] for o in r["objections"]),
                overall_before=rec["overall_before"])


def build_prompt(pack, kind):
    import prompts
    return prompts.render("research_task", PROTOCOL=PROTOCOL, PACK=json.dumps(blind(pack)), KIND=kind)


# Section 0e: run 1 reads as Warren Buffett, run 2 as Charlie Munger, run 3 as the mechanical judge.
# The lens text lives in the protocol (so it is fingerprinted with it); the prompt only names the lens (jobs/prompts.py).
ROLES = ("buffett", "munger", "mechanical")


# ---- The AI chosen on the desk for a retry (research.yml inputs research_model / review_model). Blank = automatic.
# A chosen model is used alone: if it doesn't answer, the job says so and stops; it never quietly uses another one.
def chosen(var):
    import re
    spec = os.environ.get(var, "").strip()
    return spec if re.fullmatch(r"(gemini|openrouter|nvidia|cloudflare):[A-Za-z0-9._/:@-]{1,120}", spec) else None   # critic 148 (no Groq: 16k a request)


def _model(spec):
    """The model itself, whichever service reached it (models.base_model): a writer and its reviewer must differ in the model."""
    import models
    return models.base_model(spec) if spec else None


def with_role(prompt, role):
    """The run's prompt: the shared prompt plus one line naming its lens (section 0e). The rules stay the same."""
    import prompts
    return prompts.render("lens_" + role, PROMPT=prompt)


DEAD = set()   # models that refused this job for good (no access, not found); skipped for the rest of the job
BUSY = set()   # models that were busy (429) during the runs: skipped for the later runs, but the reviewer may still try them
SLOW = {}   # model -> reads that timed out this job; two and it is skipped like a busy one


def run_models(prompt, kind, with_specs=False, st=None):
    """Three independent runs, one per lens (section 0e: Buffett, Munger, mechanical). Each walks the chain of
    free models in the same order, best first (Gemini, then OpenRouter), so the other provider's strong models
    stay free to review: the reviewer must be a different strong model (section 4d item 1).
    st: the kept research of a live run (jobs/outside.py). Finished tests are never asked for again or replaced, and when no
    model gives a bot a clean answer to every test, the tests that did pass are kept for the next try."""
    import models, outside
    # the best free models only: no small model, and not the "any free model" router
    chain = [c for c in models.choose()["chain"] if not c.endswith("openrouter/free")
             and (not c.startswith("openrouter:") or models.capable(c.split(":", 1)[1]))]
    rm, vm = chosen("TRI_RESEARCH_MODEL"), chosen("TRI_REVIEW_MODEL")
    if rm:
        chain = [rm]   # chosen on the desk: that model alone
    elif vm:
        chain = [c for c in chain if _model(c) != _model(vm)]   # keep the chosen reviewer free to review
    asker = patient(ask, best_models(chain))
    import style
    corpus = style._norm(prompt.replace("\\n", " "))
    runs, used = [], []
    # Free models can be slow. The whole job gets TRI_RESEARCH_MINUTES (default 75); when it runs
    # out, the runs that answered are used and the rest count as missing (fewer than 2 = no verdict).
    stop = time.time() + 60 * float(os.environ.get("TRI_RESEARCH_MINUTES", "75"))
    for n in range(3):
        role = ROLES[n]
        if st is not None and not outside.missing_tests(st, role):
            continue
        role_prompt = with_role(prompt, role)
        partial = []   # answers with some faulty tests: (answer, model)
        for spec in chain:
            if spec in DEAD or spec in BUSY:
                continue
            if time.time() > stop:
                print(f"  time budget used up; run {n + 1} skipped", flush=True); break
            prov, model = spec.split(":", 1)
            ok = False
            for attempt in range(2):
                try:
                    time.sleep(float(os.environ.get("TRI_PAUSE", "4")))   # stay under free-tier requests-per-minute
                    run = parse_json(asker(prov, model, role_prompt))
                    actual = LAST_MODEL.pop("openrouter", model) if prov == "openrouter" else model
                    errs = check(run, kind, corpus)
                    if errs and st is not None:
                        partial.append((run, f"{prov}:{actual}"))
                    if errs:
                        raise ValueError("; ".join(errs))
                    if st is not None:   # fills in what is still missing (everything, on a first try)
                        outside.add_tests(st, role, run, f"{prov}:{actual}", check, corpus)
                    run["role"] = role   # set by the script, never by the model
                    runs.append(run); used.append(f"{prov}:{actual}"); ok = True
                    print(f"  run {n + 1} ({role}) answered by {prov}:{actual}", flush=True)
                    break
                except urllib.error.HTTPError as e:
                    print(f"  {spec}: HTTP {e.code}", flush=True)
                    if e.code in (400, 401, 402, 403, 404):   # not available to this key (402: the service wants a paid plan)
                        DEAD.add(spec); break
                    if e.code == 429:   # busy or out of free quota for now; minutes later, at review time, it may answer
                        BUSY.add(spec); break
                except Exception as e:
                    print(f"  {spec} attempt {attempt + 1} failed: {e}", flush=True)
                    # a read that timed out twice (5 minutes each) won't answer the next bot either: it is skipped for the rest
                    # of this run (VeriSign, 30 Dec: one model's 6 timeouts cost 30 of the run's 75 minutes)
                    if re.search(r"timed out", str(e)):
                        SLOW[spec] = SLOW.get(spec, 0) + 1
                        if SLOW[spec] >= 2:
                            BUSY.add(spec); break
            if ok:
                break
        for run, spec in (partial if st is not None and outside.missing_tests(st, role) else []):
            outside.add_tests(st, role, run, spec, check, corpus)
    return (runs, used) if with_specs else runs




# ---- The early check: which free models are answering at all, before anything long is asked. ----
PING = 'Reply with the JSON object {"ok": true} and nothing else.'


def ready_models(chain, need, exclude_models=()):
    """Ask each model a one-line question, best first, until `need` different models answer. Costs one tiny request per
    model tried, and saves the hour a job used to spend before learning that no reviewer had allowance left."""
    got = []
    for spec in chain:
        prov, model = spec.split(":", 1)
        if _model(spec) in exclude_models or _model(spec) in {_model(g) for g in got} or spec.endswith("openrouter/free"):
            continue
        try:
            ask(prov, model, PING)
            got.append(spec)
        except Exception as e:
            print(f"  check {spec}: {str(e)[:120]}", flush=True)
        if len(got) >= need:
            break
    return got


def stop(msg):
    """End the job with a plain reason. In CI the reason is also written to TRI_STOP_FILE, and research.yml puts it in
    data/research-stops/<id>.json so the desk can say why the last try stopped."""
    f = os.environ.get("TRI_STOP_FILE")
    if f:
        with open(f, "w") as fh:
            fh.write(str(msg)[:1000])
    sys.exit(msg)


def main():
    global PROTOCOL
    ap = argparse.ArgumentParser()
    ap.add_argument("id"); ap.add_argument("--kind", default="entry"); ap.add_argument("--date", default=dt.date.today().isoformat())
    ap.add_argument("--price", type=lambda v: float(v) if str(v).strip() else None); ap.add_argument("--pack-only", action="store_true")
    ap.add_argument("--fresh", action="store_true", help="start again with new evidence; the parts kept from an earlier try are dropped")
    ap.add_argument("--rerun-reason", default=os.environ.get("TRI_RERUN_REASON", ""))
    a = ap.parse_args()
    # A company that already has an entry verdict is researched again only to fix data or code (P8), before the owner
    # decides. Only the entries since its latest draw count: a company drawn again gets a fresh entry review (M1).
    from common import events as _evs, ledger as _ledger
    since = _ledger.since_last_draw(_evs(), a.id)
    earlier = [e for e in since if e.get("type") == "ai_verdict" and e.get("id") == a.id and e.get("kind", "entry") == a.kind == "entry"]
    if earlier and not a.pack_only:
        if len(a.rerun_reason.strip()) < 20:
            stop("This company already has an AI verdict. A re-run needs a reason of 20+ characters naming the data or code fix (rerun_reason).")
        if any(e.get("type") == "owner_decision" and e.get("id") == a.id for e in since):
            stop("The owner has already decided on this company, so its verdict can't be re-run.")
    import review
    if not a.pack_only:   # the prompts are read from the private repo; stop now, with the reason, if they can't be used
        import prompts
        try:
            prompts.ready()
        except prompts.Unavailable as e:
            stop(str(e))
    import models as _m
    rm, vm = chosen("TRI_RESEARCH_MODEL"), chosen("TRI_REVIEW_MODEL")
    if rm and vm and _model(rm) == _model(vm):
        stop(f"The research bots and the Review Bot were both set to {rm}. The reviewer has to be a different AI from the one "
                 "that wrote the verdict (section 4d), so nothing was started. Pick another model for one of them.")
    for who, spec in (("research bots", rm), ("Review Bot", vm)):
        if spec and (spec.endswith("openrouter/free") or (spec.startswith("openrouter:") and not _m.capable(_model(spec)))):
            stop(f"The AI chosen for the {who}, {spec}, is too small to write or check a verdict under the rules (section 4d), "
                 "so nothing was started. Pick a larger model or Automatic.")
    import irsite, outside
    st = None
    if not a.pack_only and not a.fresh:
        try:
            st = outside.load(a.id, a.kind)
        except Exception as e:
            stop(f"The finished parts of this research couldn't be read from the private repo ({type(e).__name__}), so nothing was started: "
                 "starting afresh would throw them away. Run it again once GitHub answers.")
    old = outside.outdated(st, _evs(), a.id, dt.date.today().isoformat()) if st else None
    if old:
        print(f"The research kept from {st['date']} is not used: {old}. Starting with new evidence.", flush=True)
        st = None
    outdir = os.path.join(ROOT, "research", a.id)
    os.makedirs(outdir, exist_ok=True)
    if st:
        # Everything stays as it was on the first try: the evidence, the judging date, the price and the research rules
        pack, a.date, a.price = st["pack"], st["date"], st["price"]
        PROTOCOL = st["protocol"]
        try:
            outside.restore_web(a.id, pack, outdir)
        except Exception as e:
            stop(f"The company's website documents couldn't be read back ({e if isinstance(e, RuntimeError) else type(e).__name__}). Nothing recorded.")
        print(f"Going on from the research kept on {st['saved_at'][:10]}: same evidence, judging date and rules.", flush=True)
    else:
        if a.price is None:   # automatic runs: the last close on or before the research date (raw, as traded)
            import evidence
            from common import company, events as _events
            a.price = evidence.close_price(company(_events(), a.id).get("ticker"), a.date)
            print("price for Test 7: last close", a.price)
        pack = evidence_pack(a.id, a.date, a.price)
        irsite.save(outdir)   # the website documents read for the pack: text kept here, originals to the release
    pack_f, blind_f = pack_names(outdir, a.date)
    json.dump(pack, open(os.path.join(outdir, pack_f), "w"), indent=1)
    json.dump(blind(pack), open(os.path.join(outdir, blind_f), "w"), indent=1)   # the one to paste into a chatbot
    if a.pack_only:
        print("packs written; paste PROTOCOL.md + the BLINDED pack into any chatbot (manual path)"); return
    import prompts, style
    if not st:
        st = outside.new_state(a.kind, a.date, a.price, pack, PROTOCOL, PROTOCOL_VERSION, _m.code_version())
    elif _m.code_version() not in st["code_versions"]:
        st["code_versions"].append(_m.code_version())
    prompt = build_prompt(pack, a.kind)
    corpus = style._norm(prompt.replace("\\n", " "))
    shown = [None]   # the newest upload's result, for the desk

    def take(pending=None):
        """Read any answers the owner uploaded; True when one added something."""
        last, paths = outside.apply_uploads(a.id, st, check, corpus, pending) or (None, [])
        if not last:
            return False
        outside.keep(a.id, st)
        outside.settle(paths)
        shown[0] = last
        return bool(last["accepted"])

    def keep_and_stop(why, pending=None):
        """Nothing can go on now: keep what is finished, write the file of what isn't, and say why."""
        st["prompt_edits"].update(prompts.verdict_edits())
        st["open"] = {"key": pending.key} if pending else {}
        file = None
        try:
            if pending is None or pending.who == "reviewer" or outside.is_own(outside.runs_of(st)[1][0]):
                file = outside.write_file(a.id, st, *outside.research_parts(st, pending, PROTOCOL, build_prompt, with_role)) if outside.STORE.on() else None
            if outside.keep(a.id, st):
                outside.research_status(a.id, st, pending, file, why, shown[0])
        except Exception as e:
            print("couldn't keep the finished parts:", type(e).__name__, getattr(e, "code", ""), flush=True)
        stop(why)

    take()
    chain0 = [c for c in _m.choose()["chain"] if not c.endswith("openrouter/free")
              and (not c.startswith("openrouter:") or _m.capable(c.split(":", 1)[1]))]
    busy = ("isn't answering right now: its free allowance is probably used up (it resets daily), or it isn't available "
            "to this key. No other AI was used in its place. Pick another model or Automatic.")
    nobody = False   # no free AI is answering for the review
    if outside.missing_roles(st):
        # Early check: the bots need one model and the review a second, different one. The bots can still run and be kept
        # when only one answers; the review then waits.
        first_ok = ready_models([rm] if rm else [c for c in chain0 if not vm or _model(c) != _model(vm)], 1)
        if first_ok:
            nobody = not ready_models([vm] if vm else chain0, 1, exclude_models={_model(first_ok[0])})
            if vm and nobody:
                keep_and_stop(f"The Review Bot's chosen AI, {vm}, {busy}")
            run_models(prompt, a.kind, st=st)
            take()
        runs, used, writers = outside.runs_of(st)
        if len(runs) < 3:   # all three lenses (section 0e): a verdict without one bot left its write-ups empty (VeriSign, 23 Dec)
            why = (f"The research bots' chosen AI, {rm}, {busy}" if rm and not first_ok else
                   "No free AI is answering for the research bots right now." if not first_ok else
                   "The free AIs stopped answering before the research bots were finished."
                   + (f" The chosen AI, {rm}, stopped part way; no other AI was used in its place." if rm else ""))
            keep_and_stop(why + " Nothing is recorded yet; every finished part is kept for the next try.")
    runs, used, writers = outside.runs_of(st)
    outside.keep(a.id, st)   # the bots' work is safe before the review starts
    if len({_model(u) for u in writers}) < 2:
        print("Note: all runs used one model; the reviewer is a different model, from another provider when one answers (section 4d).")
    first = combine(runs, pack, a.kind)
    if vm and any(outside.same_ai(vm, u) for u in writers):
        keep_and_stop(f"The Review Bot's chosen AI, {vm}, wrote some of the research, and a model can't check its own work. Pick another for the review.")
    if not nobody:
        nobody = not ready_models([vm] if vm else chain0, 1, exclude_models={_model(u) for u in writers})
    while True:
        try:
            combo, rev = reviewed(pack, first, used, a.kind, prompt, runs, tape=st["tape"], writers=writers, nobody=nobody)
            break
        except review.Incomplete as e:
            if take(e):   # an answer arrived meanwhile
                continue
            who = ("No second free AI is answering for the Review Bot right now." if e.who == "reviewer" else
                   f"The Review Bot has questions, and {outside.nice(used[0])}, which wrote the research, has to answer them"
                   + (" by file." if outside.is_own(used[0]) else " but isn't answering right now."))
            if vm and e.who == "reviewer":
                who = f"The Review Bot's chosen AI, {vm}, {busy}"
            keep_and_stop(who + " Nothing is recorded yet; every finished part is kept for the next try.", e)
    in_use = json.load(open(os.path.join(ROOT, "research", "models-in-use.json")))
    rules = dict(protocol=st["protocol_version"], protocol_sha256=outside.sha(st["protocol"]))   # the rules it was judged under
    edits = {**st["prompt_edits"], **prompts.edits_used()}
    rec = dict(models_chain=in_use, schema_version="1.4", protocol_version=rules["protocol"], protocol_sha256=rules["protocol_sha256"], kind=a.kind, judged_at=dict(date=a.date, price=a.price),
               models=used, runs=runs, combined=combo, combined_before_review=first, review=rev, consensus=rev["outcome"] == "agreed", pack_file=pack_f,
               parts_kept_from=(st["saved_at"] if st["saved_at"][:10] != dt.date.today().isoformat() else None))   # parts finished on an earlier day
    rec["done_by"] = parts = outside.done_by(st)   # section 4e: the AI behind each part, named on the record
    if rm or vm:   # chosen on the desk for this retry (only written when chosen, so other records keep their shape)
        rec["chosen_models"] = {"research": rm or "automatic", "review": vm or "automatic"}
    if edits:   # the version (a fingerprint) of each edited prompt used; the text stays private
        rec["prompt_edits"] = edits
    fname = f"{a.date}-{a.kind}.json"
    n = 2
    while os.path.exists(os.path.join(outdir, fname)):   # never overwrite an earlier verdict's research file
        fname = f"{a.date}-{a.kind}-{n}.json"; n += 1
    json.dump(rec, open(os.path.join(outdir, fname), "w"), indent=1)
    import hashlib
    rec_sha = hashlib.sha256(open(os.path.join(outdir, fname), "rb").read()).hexdigest()   # the record pins the research file
    if rev["outcome"] != "agreed":   # the owner's rule: no consensus, no verdict (section 4d)
        ev = dict(type="ai_no_consensus", date=a.date, id=a.id, kind=a.kind, **rules, model=",".join(used), research_state=st["state_id"], done_by=parts,
                  file=f"research/{a.id}/{fname}", file_sha256=rec_sha, disputed=[TEST_KEYS[i - 1] for i in rev["disputed"]],
                  reviewers=rev.get("reviewers") or [rev["reviewer"]], rounds=_rounds(rev))
        if earlier and a.kind == "entry":   # a re-run that stalls sets the earlier verdict aside too (the owner sees no AI verdict)
            ev.update(rerun_reason=a.rerun_reason.strip(), supersedes=dict(date=earlier[-1]["date"], file=earlier[-1].get("file"), result=earlier[-1].get("result")))
        if os.environ.get("TRI_INBOX") == "1":
            os.makedirs(os.path.join(ROOT, "inbox"), exist_ok=True)
            json.dump(ev, open(os.path.join(ROOT, "inbox", f"ai-{a.id}-{a.date}-no-consensus.json"), "w"), indent=1)
        else:
            protocol_entry(ev)
            add(ev)
        print(f"No consensus after {_rounds(rev)} rounds of questions on {ev['disputed']}: no verdict posted; the stalemate is recorded.")
        return
    ev = dict(type="ai_verdict", date=a.date, id=a.id, model=",".join(used), calibrated=len(st["code_versions"]) == 1 and _m.calibrated(in_use, writers), **rules, research_state=st["state_id"], kind=a.kind, result=combo["overall"],
             tests={TEST_KEYS[t["id"] - 1]: {"result": t["result"], "one_liner": t.get("one_liner", ""), "votes": t["votes"],
                                            **({"revised_from": t["revised_from"]} if t.get("revised_from") else {}), **({"disputed": True} if t.get("disputed") else {})}
                    for t in combo["tests"]},
             disagreements=combo["disagreements"], test7=pack["test7"], file=f"research/{a.id}/{fname}", file_sha256=rec_sha, review=review_summary(rev), done_by=parts)
    vedits = {n: v for n, v in {**edits, **prompts.verdict_edits()}.items() if prompts.PROMPTS[n]["verdict"]}
    if vedits:
        ev["prompt_edits"] = vedits   # versions only (the text stays private); part of the calibrated code version
    if earlier and a.kind == "entry":
        ev.update(rerun_reason=a.rerun_reason.strip(), supersedes=dict(date=earlier[-1]["date"], file=earlier[-1].get("file"), result=earlier[-1].get("result")))
    if os.environ.get("TRI_INBOX") == "1":   # CI: the workflow appends it after pulling the latest log (no chain conflicts)
        os.makedirs(os.path.join(ROOT, "inbox"), exist_ok=True)
        json.dump(ev, open(os.path.join(ROOT, "inbox", f"ai-{a.id}-{a.date}.json"), "w"), indent=1)
        print("verdict saved to inbox/")
    else:
        protocol_entry(ev)
        add(ev)


def protocol_entry(ev):
    import ledger
    e = ledger.protocol_entry(ROOT, ev)
    if e:
        print("added config_change: protocol", e["protocol"], e["protocol_sha256"][:16])


if __name__ == "__main__":
    main()
