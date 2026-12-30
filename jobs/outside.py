"""Finishing a company's research with an AI the owner uses, by file (protocol section 4e).

The free AIs have daily limits, so research can stop half done. This module
- keeps everything that is finished until the company is complete: the evidence pack, each bot's finished tests and each
  finished step of the review (TRI-private main:pending-runs/<id>-<kind>.json);
- writes one text file with only the unfinished parts (<id>-<kind>-file.txt), which the owner downloads from the desk and
  gives to any AI. Its instructions are a prompt like the others (jobs/prompts.py, outside_research and outside_writeup);
- reads the answers the owner uploads (TRI-private comments:desk/uploads/), gives them the same checks as a free AI's
  answer, keeps what passes and says in plain words what didn't (<id>-<kind>-status.json, shown on the desk).

Nothing finished is ever replaced. An answer belongs to one file by its code, and a code to one company, evidence pack and
judging date. The uploaded text is data: it is parsed as JSON and checked, never run and never followed.
None of this is in the public repo until the research is complete, and nothing here prints a prompt or an answer: workflow
logs are public.

An AI of the owner's is written "own:<name>", e.g. "own:Claude Opus 5", wherever a model is named.
"""
import base64, copy, datetime as dt, hashlib, json, os, re, urllib.error, urllib.parse, urllib.request

REPO = "Orbis-Cap/TRI-private"
KEPT = ("main", "pending-runs")          # branch, folder
UPLOADS = ("comments", "desk/uploads")   # written by the desk (api/admin.js outside-upload)
OWN = "own:"
KINDS = ("entry", "review")
ROLES = ("buffett", "munger", "mechanical")
PART = {"buffett": "warren", "munger": "munger", "mechanical": "abacus"}   # a bot's name inside the file
ROLE = {v: k for k, v in PART.items()}
LABEL = {"warren": "Warren Bot", "munger": "Munger Bot", "abacus": "Abacus Bot", "review": "Review Bot",
         "answers": "The research bots' answers to the Review Bot", "short": "The short write-up", "format": "The Review Bot's questions and answers, laid out", "check": "The fact check"}
DOWNLOAD_MARK = "TRI PENDING WORK FILE"


def now():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha(x):
    return hashlib.sha256((x if isinstance(x, str) else json.dumps(x, sort_keys=True, ensure_ascii=False)).encode()).hexdigest()


# ---------------------------------------------------------------- the private repo
class Store:
    """The few GitHub calls this needs. on() is False without the token (nothing is kept then, as before)."""
    def on(self):
        return bool(os.environ.get("TRI_PRIVATE_TOKEN"))

    def _call(self, path, ref=None, method="GET", body=None, raw=False):
        url = f"https://api.github.com/repos/{REPO}/contents/{urllib.parse.quote(path)}" + (f"?ref={ref}" if ref else "")
        req = urllib.request.Request(url, method=method, data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Authorization": "Bearer " + os.environ["TRI_PRIVATE_TOKEN"], "Content-Type": "application/json",
                                              "Accept": "application/vnd.github" + (".raw" if raw else "+json")})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                got = r.read()
                return got.decode("utf-8") if raw else json.loads(got or b"{}")
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            raise

    def read(self, path, ref):
        return self._call(path, ref, raw=True)   # raw: the ordinary answer leaves out a file over 1 MB

    def names(self, folder, ref):
        got = self._call(folder, ref)
        return {f["name"]: f["sha"] for f in got if f.get("type") == "file"} if isinstance(got, list) else {}

    def write(self, path, ref, text, message):
        folder, name = path.rsplit("/", 1)
        for n in range(3):
            body = dict(message=message + " [skip ci]", content=base64.b64encode(text.encode()).decode(), branch=ref)
            old = self.names(folder, ref).get(name)
            if old:
                body["sha"] = old
            try:
                return self._call(path, method="PUT", body=body) is not None
            except urllib.error.HTTPError as e:   # another write landed in between: look again
                if e.code not in (409, 422) or n == 2:
                    raise

    def drop(self, path, ref, message):
        folder, name = path.rsplit("/", 1)
        old = self.names(folder, ref).get(name)
        if old:
            self._call(path, method="DELETE", body=dict(message=message + " [skip ci]", sha=old, branch=ref))


STORE = Store()


def _path(cid, kind, what=""):
    return f"{KEPT[1]}/{cid}-{kind}{what}"


# ---------------------------------------------------------------- who wrote what
MAKERS = [("anthropic", r"claude|anthropic"), ("openai", r"gpt|openai|\bo[134]\b|copilot"), ("google", r"gemini|gemma|google"), ("xai", r"grok"),
          ("deepseek", r"deepseek"), ("alibaba", r"qwen"), ("meta", r"llama|meta"), ("mistral", r"mistral|mixtral|magistral"),
          ("moonshot", r"kimi|moonshot"), ("zhipu", r"glm|zhipu|z\.ai"), ("nvidia", r"nemotron|nvidia"), ("perplexity", r"perplexity|sonar")]


def is_own(spec):
    return str(spec).startswith(OWN)


def own_spec(name):
    """The owner's name for an AI, made safe to put on the record: letters, digits and simple marks only. None if empty."""
    n = re.sub(r"\s+", " ", re.sub(r"[^A-Za-z0-9 .()+_-]", " ", str(name or ""))).strip()[:60]
    return OWN + n if re.search(r"[A-Za-z]{2}", n) else None


def _maker(spec):
    s = str(spec).lower()
    s = s.split(":", 1)[1] if ":" in s else s
    return next((m for m, p in MAKERS if re.search(p, s)), None)


def _plain_model(spec):
    s = str(spec).lower()
    s = s.split(":", 1)[1] if ":" in s else s
    s = re.sub(r":free$", "", s).split("/")[-1]
    s = re.sub(r"\b(preview|latest|exp|thinking|chatgpt|google|openai|anthropic|on the web|app|free|plus|paid)\b", "", s)
    return re.sub(r"[^a-z0-9]", "", s)


def same_ai(a, b):
    """Could these be one and the same AI? A model can't check its own work, so when a name leaves it open ("Gemini", with no
    version, against a Gemini model), the answer is yes. Two of the free services' own names are compared exactly."""
    if not is_own(a) and not is_own(b):   # one model reached through two services is still one AI
        import models
        return models.base_model(a) == models.base_model(b)
    x, y = _plain_model(a), _plain_model(b)
    if x and y and (x in y or y in x):
        return True
    m = _maker(a)
    return bool(m and m == _maker(b) and not (re.search(r"\d", x) and re.search(r"\d", y)))


def nice(spec):
    """The name shown on the desk."""
    s = str(spec)
    return s[len(OWN):] if is_own(s) else re.sub(r":free$", "", s.split(":", 1)[-1]).split("/")[-1]


# ---------------------------------------------------------------- the kept research
def new_state(kind, date, price, pack, protocol, protocol_version, code):
    st = dict(format=2, kind=kind, date=date, price=price, pack=pack, protocol=protocol, protocol_version=protocol_version,
              code_versions=[code], runs={}, tape=[], files={}, prompt_edits={}, saved_at=now())
    st["state_id"] = sha([kind, date, price, sha(pack), sha(protocol), st["saved_at"]])[:16]
    return st


def load(cid, kind):
    """The research kept for this company, or None. Raises when it exists but can't be read: starting afresh over it would
    throw finished work away."""
    if not STORE.on():
        return None
    text = STORE.read(_path(cid, kind, ".json"), KEPT[0])
    if text is None:
        return None
    st = json.loads(text)
    return st if st.get("format") == 2 and st.get("kind") == kind else None


def keep(cid, st):
    if not STORE.on():
        print("TRI_PRIVATE_TOKEN isn't set, so finished parts can't be kept for a later try.", flush=True)
        return False
    STORE.write(_path(cid, st["kind"], ".json"), KEPT[0], json.dumps(st), f"Research kept: {cid} {st['kind']} {st['date']}")
    return True


REVIEW_DAYS = 90   # a yearly review left unfinished this long is started afresh, with the filings of that day


def outdated(st, evs, cid, today):
    """Why the kept research must not be used any more, or None: it is already on the record, the company was drawn again
    since, or it is a review of filings that are no longer the newest."""
    since = [e for e in evs if e.get("id") == cid]
    if any(e.get("research_state") == st["state_id"] for e in since):
        return "it is on the record already"
    draws = [e.get("date", "") for e in since if e.get("type") == "draw" and not e.get("test_fixture")]
    if st["kind"] == "entry" and draws and draws[-1] > st["date"]:
        return "the company was drawn again since"
    if st["kind"] == "review" and (dt.date.fromisoformat(today) - dt.date.fromisoformat(st["date"])).days > REVIEW_DAYS:
        return f"it is more than {REVIEW_DAYS} days old, so newer filings may be out"
    return None


def finished(cid, kind):
    """The research is recorded: the kept copy, its file and its status aren't needed any more."""
    if not STORE.on():
        return
    for what in (".json", "-file.txt", "-status.json"):
        try:
            STORE.drop(_path(cid, kind, what), KEPT[0], f"Research complete: {cid} {kind}")
        except Exception as e:
            print(f"couldn't remove the kept copy: {type(e).__name__}", flush=True)
    settle([p for p, _ in uploads_for(cid, kind)])   # an answer that came too late: nothing is open any more


def need(kind):
    return list(range(1, 8 if kind == "entry" else 7))


def missing_tests(st, role):
    have = (st["runs"].get(role) or {}).get("tests") or {}
    return [i for i in need(st["kind"]) if str(i) not in have]


def tests_word(ids):
    return ("tests " if len(ids) > 1 else "test ") + ", ".join(map(str, ids))


def missing_roles(st):
    return [r for r in ROLES if missing_tests(st, r)]


def add_tests(st, role, run, spec, check, corpus):
    """Keep each test of an answer that passes the checks and isn't finished yet. Returns (ids kept, {id: why refused}).
    A finished test is never replaced. Each test keeps the name of the AI that wrote it."""
    import style
    kept, refused = [], {}
    tests = run.get("tests") if isinstance(run, dict) else None
    todo = missing_tests(st, role)
    seen = set()
    for t in tests if isinstance(tests, list) else []:
        m = re.fullmatch(r"\s*(?:test\s*)?(\d)\s*", str(t.get("id", "")), re.I) if isinstance(t, dict) else None
        tid = int(m.group(1)) if m else None
        if tid not in todo or tid in seen:
            continue
        seen.add(tid)
        t = {**t, "id": tid}
        try:
            errs = [e.split(": ", 1)[1] for e in check({"tests": [t]}, st["kind"], corpus) if e.startswith(f"test {tid}:")]
            if is_own(spec):   # the site's own house-style check would otherwise stop every later build over one word
                style.check_text("text", f"{t.get('one_liner', '')} {t.get('reasoning', '')}", errs, visitor=False)
        except Exception as e:   # a test of the wrong shape (a list where words belong)
            errs = [f"it isn't in the asked format ({type(e).__name__})"]
        if errs:
            refused[tid] = "; ".join(errs[:3])
            continue
        r = st["runs"].setdefault(role, dict(base={k: v for k, v in run.items() if k not in ("tests", "role")}, tests={}, by={}, at={}))
        r["tests"][str(tid)], r["by"][str(tid)], r["at"][str(tid)] = t, spec, now()
        kept.append(tid)
    return kept, refused


def runs_of(st):
    """(finished runs, the AI that speaks for each, every AI that wrote any part of them). A run whose tests came from more
    than one AI names each test's writer (tests_by); the one with the most tests speaks for it."""
    runs, used, writers = [], [], []
    for role in ROLES:
        if missing_tests(st, role):
            continue
        r = st["runs"][role]
        by = [r["by"][str(i)] for i in need(st["kind"])]
        run = {**copy.deepcopy(r["base"]), "tests": [copy.deepcopy(r["tests"][str(i)]) for i in need(st["kind"])], "role": role}
        if len(set(by)) > 1:
            run["tests_by"] = dict(r["by"])
        runs.append(run)
        used.append(max(dict.fromkeys(by), key=by.count))
        writers += [b for b in by if b not in writers]
    return runs, used, writers


def done_by(st):
    """Which AI did each part, the same way for every AI (protocol 4e): [{"part": "Warren Bot", "by": [models]}, ...]."""
    out = []
    for role in ROLES:
        by = (st["runs"].get(role) or {}).get("by") or {}
        if not missing_tests(st, role):
            out.append(dict(part=LABEL[PART[role]], by=list(dict.fromkeys(by[str(i)] for i in need(st["kind"])))))
    for who, label in (("reviewer", "Review Bot"), ("researcher", "Answers to the Review Bot")):
        by = list(dict.fromkeys(x["spec"] for x in st["tape"] if x["who"] == who))
        if by:
            out.append(dict(part=label, by=by))
    return out


# ---------------------------------------------------------------- the file
LINE = "=" * 100


def _file(prompt, code, parts, material, edits):
    import prompts
    listing = "\n".join(f'- "{p["id"]}": {p["label"]}' for p in parts)
    tasks = "\n\n".join(f'{LINE}\nPART "{p["id"]}": {p["label"]}\n{LINE}\n{p["ask"]}' for p in parts)
    text = prompts.render(prompt, CODE=code, PART_LIST=listing, PART_NAMES=", ".join(f'"{p["id"]}": {{...}}' for p in parts), MATERIAL=material, TASKS=tasks)
    if prompt in prompts.edits_used():
        edits[prompt] = prompts.edits_used()[prompt]
    return DOWNLOAD_MARK + f" {code}\n\n" + text


def _code(*what):
    return "TRI-" + base64.b32encode(bytes.fromhex(sha(list(what)))).decode()[:8]


ABOVE = "(The research rules and the evidence are at the top of this file, under RESEARCH RULES AND EVIDENCE.)"


def research_parts(st, pending, protocol, build_prompt, with_role):
    """(the unfinished parts, the shared rules and evidence). pending: the review step that couldn't be answered
    (review.Incomplete), or None while the bots aren't finished."""
    import research, review
    blinded = research.blind(st["pack"])
    if pending is None:
        parts = []
        for role in missing_roles(st):
            left = missing_tests(st, role)
            whole = len(left) == len(need(st["kind"]))
            only = "" if whole else ("\n\nThe other tests of this part are finished. Write only these, and put only these in \"tests\": "
                                     + ", ".join(f"Test {i}" for i in left) + ".")
            parts.append(dict(id=PART[role], key=PART[role], label=LABEL[PART[role]] + (f", all {len(left)} tests" if whole else ", " + tests_word(left)),
                              ask=with_role(ABOVE, role) + only))
        return parts, build_prompt(st["pack"], st["kind"])
    pid = "review" if pending.who == "reviewer" else "answers"
    label = LABEL[pid] + (": final look" if pending.final else f": round {pending.rnd}")
    return [dict(id=pid, key=pending.key, label=label, ask=pending.prompt(ABOVE + "\n\n"))], review._head(protocol, blinded)


def file_code(st, parts):
    return _code(st["state_id"], [(p["id"], p["key"], p["label"]) for p in parts])


def write_file(cid, st, parts, material, prompt="outside_research"):
    """Save the download and its code; the same unfinished parts keep the same code, so nothing is written twice."""
    code = file_code(st, parts)
    st["files"][code] = {p["id"]: p["key"] for p in parts}
    text = _file(prompt, code, parts, material, st["prompt_edits"])
    path = _path(cid, st["kind"], "-file.txt")
    new = STORE.read(path, KEPT[0]) != text
    if new:
        STORE.write(path, KEPT[0], text, f"File of the unfinished parts: {cid} {st['kind']}")
    # The name says nothing about the company: the AI that gets the file must not know it (rule 6)
    return dict(code=code, name=f"TRI-{'write-ups' if st['kind'] == 'writeups' else 'unfinished'}-{code[4:]}-{dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%d-%H%M')}UTC.txt", at=now(), kb=round(len(text.encode()) / 1024), new=new)


# ---------------------------------------------------------------- the status the desk shows
def save_status(cid, kind, done, pending, file=None, note="", not_ai=(), last=None, since=None, files=None, codes=(), notes=()):
    """pending: [{"label", "yours": can the owner's AI do it}]. Each keeps the day it was first seen waiting."""
    path = _path(cid, kind, "-status.json")
    try:
        old = json.loads(STORE.read(path, KEPT[0]) or "{}")
    except ValueError:
        old = {}
    first = {p["label"].split(",")[0]: p.get("since") for p in old.get("pending") or []}
    for p in pending:
        p["since"] = first.get(p["label"].split(",")[0]) or now()
    new = file.pop("new", True) if file else False
    st = dict(id=cid, kind=kind, since=since or old.get("since") or now(), updated=now(), done=done, pending=pending, file=file, note=note,
              not_ai=sorted({nice(x) for x in not_ai}), last_upload=last or old.get("last_upload"))
    st["codes"] = sorted(files or codes)   # every file given out for this work; the desk turns away an answer to any other
    if notes:
        st["notes"] = notes   # why parts of the last upload were refused, for the next file
    if files:
        st["files"] = files   # write-ups only: which codes were given out, and for what
    if file and not new and (old.get("file") or {}).get("code") == file["code"]:
        st["file"] = old["file"]   # the same text: the same file, with the day it was made
    same = {k: v for k, v in old.items() if k != "updated"}
    if json.dumps({k: v for k, v in st.items() if k != "updated"}, sort_keys=True) != json.dumps(same, sort_keys=True):
        STORE.write(path, KEPT[0], json.dumps(st, indent=1), f"Research status: {cid} {kind}")
    return st


def research_status(cid, st, pending=None, file=None, note="", last=None):
    done, wait = [], []
    n = len(need(st["kind"]))
    for role in ROLES:
        left = missing_tests(st, role)
        r = st["runs"].get(role) or {}
        have = [i for i in need(st["kind"]) if i not in left]
        if have:
            done.append(dict(label=LABEL[PART[role]] + (f", all {n} tests" if not left else ", " + tests_word(have)),
                             by=[nice(x) for x in dict.fromkeys(r["by"][str(i)] for i in have)], at=max(r["at"][str(i)] for i in have)))
        if left and pending is None:
            wait.append(dict(label=LABEL[PART[role]] + (f", all {n} tests" if not have else ", " + tests_word(left)), yours=True))
    rounds = [x for x in st["tape"] if x["who"] == "reviewer"]
    if rounds:
        done.append(dict(label=f"Review Bot, {len(rounds)} round{'s' if len(rounds) != 1 else ''}", by=[nice(x) for x in dict.fromkeys(r["spec"] for r in rounds)], at=rounds[-1]["at"]))
    _, used, writers = runs_of(st)
    if pending is None:
        wait.append(dict(label="Review Bot", yours=False, why="it starts once the bots are finished"))
    elif pending.who == "reviewer":
        wait.append(dict(label="Review Bot" + (", final look" if pending.final else f", round {pending.rnd}"), yours=True))
    else:
        mine = bool(used) and is_own(used[0])
        wait.append(dict(label=f"Answers to the Review Bot, round {pending.rnd}", yours=mine,
                         why="" if mine else f"only {nice(used[0]) if used else 'the AI that wrote them'} can answer for its own work; it is tried again by itself"))
    return save_status(cid, st["kind"], done, wait, file, note, writers if pending is not None and pending.who == "reviewer" else (), last, since=st["saved_at"], codes=st["files"])


# ---------------------------------------------------------------- reading an uploaded answer
_DEC = json.JSONDecoder(strict=False)   # strict=False: a real line break inside a sentence is accepted


def _loose(s):
    """The usual slips of a chat app: commas before a closing bracket, and no-break or zero-width characters."""
    return re.sub(r",(\s*[}\]])", r"\1", s.replace("\u200b", "").replace("\ufeff", "").replace("\u00a0", " "))


def _members(s, i):
    """{name: value} of the object that opens at s[i], as far as it can be read. An answer cut off half way keeps every
    member that is whole; a cut-off "parts" or "tests" is opened and its whole members kept too."""
    out, i = {}, i + 1
    ws = re.compile(r"[\s,]*")
    while i < len(s):
        i = ws.match(s, i).end()
        if i >= len(s) or s[i] != '"':
            break
        try:
            k, i = _DEC.raw_decode(s, i)
            i = re.compile(r"\s*:\s*").match(s, i).end()
        except (ValueError, AttributeError):
            break
        try:
            out[k], i = _DEC.raw_decode(s, i)
        except ValueError:
            if s[i:i + 1] == "{":
                out[k] = _members(s, i)
            elif s[i:i + 1] == "[":
                items, j = [], i + 1
                while True:
                    j = ws.match(s, j).end()
                    try:
                        v, j = _DEC.raw_decode(s, j)
                    except ValueError:
                        break
                    items.append(v)
                out[k] = items
            break
    return out


def read_answer(text):
    """{"tri_answer": code, "parts": {...}} from one uploaded text, with any words, code fences or comments around it.
    None when there is no such object in it."""
    s = _loose(str(text))
    m = re.search(r'\{\s*(?:"ai"\s*:\s*"[^"]*"\s*,\s*)?"tri_answer"\s*:', s)
    if not m:
        return None
    try:
        got = _DEC.raw_decode(s, m.start())[0]
    except ValueError:
        got = _members(s, m.start())
    if not isinstance(got, dict) or not isinstance(got.get("parts"), dict):
        return None
    return got


def uploads_for(cid, kind):
    """[(path, upload)] waiting for this company, oldest first."""
    if not STORE.on():
        return []
    out = []
    for n in sorted(STORE.names(UPLOADS[1], UPLOADS[0])):
        if n.startswith(f"{cid}-{kind}-") and n.endswith(".json"):
            p = f"{UPLOADS[1]}/{n}"
            try:
                up = json.loads(STORE.read(p, UPLOADS[0]) or "{}")
            except ValueError:
                up = {}
            out.append((p, up if isinstance(up, dict) else {}))
    return out


def open_upload(up, files):
    """(own spec, {part id: [answers]}, [(what, why)]) of one upload; files: {code: {part id: key}} of this company."""
    spec, parts, bad = own_spec(up.get("ai")), {}, []
    if not spec:
        return None, {}, [("The upload", "it doesn't say which AI wrote it")]
    for text in up.get("texts") or []:
        got = read_answer(text)
        if not got:
            bad.append(("One of the files", "it has no answer in the asked format in it"))
            continue
        code = str(got.get("tri_answer", "")).strip().upper()
        if code not in files:
            bad.append(("One of the files", f"its code ({code[:20]}) isn't one of this company's files"))
            continue
        for pid, ans in got["parts"].items():
            if pid in files[code]:
                parts.setdefault(pid, []).append((files[code][pid], ans))
            else:
                bad.append((f"A part called {str(pid)[:30]}", "the file didn't ask for it"))
    return spec, parts, bad


def _review_problem(ans, kind):
    """Why the Review Bot's seat can't take this answer, or None."""
    tests = ans.get("tests") if isinstance(ans, dict) else None
    if not isinstance(tests, list):
        return "it isn't in the asked format"
    got = {}
    for t in tests:
        if isinstance(t, dict) and str(t.get("id", "")).isdigit():
            got[int(t["id"])] = t
    gone = [i for i in need(kind) if i not in got]
    if gone:
        return "it leaves out " + tests_word(gone) + "; a review covers them all"
    for i, t in got.items():
        if not isinstance(t.get("agree"), bool):
            return f"test {i} doesn't say whether the reviewer agrees"
        if not isinstance(t.get("objections") or [], list) or not isinstance(t.get("checked") or [], list):
            return f"test {i} isn't in the asked format"
        if not t["agree"] and not any(isinstance(o, dict) and str(o.get("detail", "")).strip() for o in t.get("objections") or []):
            return f"test {i} disagrees but gives no objection"
        if t["agree"] and any(isinstance(o, dict) and str(o.get("detail", "")).strip() for o in t.get("objections") or []):
            return f"test {i} says it agrees but lists an objection"   # critic 136 recheck: the objection was dropped
        if len(str(t.get("assessment", "")).split()) < 30:
            return f"test {i} has no written assessment"
    return None


def apply_uploads(cid, st, check, corpus, pending=None):
    """Put every waiting upload's valid parts into the kept research. pending: the review step that is open, if known.
    Returns the plain summary of the newest upload (for the desk), or None when nothing was waiting.
    The upload is removed only after the kept research is saved (settle)."""
    last, paths = None, []
    for path, up in uploads_for(cid, st["kind"]):
        spec, parts, bad = open_upload(up, st["files"])
        good, refused = [], [dict(what=a, why=b) for a, b in bad]
        for pid, answers in parts.items():
            for key, ans in answers:
                if pid in ROLE:
                    if not missing_tests(st, ROLE[pid]):
                        refused.append(dict(what=LABEL[pid], why="it was already finished, so it was left as it is"))
                        continue
                    kept, no = add_tests(st, ROLE[pid], ans, spec, check, corpus)
                    if kept:
                        good.append(LABEL[pid] + ", " + tests_word(sorted(kept)))
                    for tid, why in sorted(no.items()):
                        refused.append(dict(what=f"{LABEL[pid]}, test {tid}", why=why))
                    if not kept and not no:
                        refused.append(dict(what=LABEL[pid], why="none of the asked tests were in it"))
                else:
                    why = _step_problem(st, pid, key, ans, spec, pending)
                    if why:
                        refused.append(dict(what=LABEL[pid], why=why))
                    else:
                        st["tape"].append(dict(who="reviewer" if pid == "review" else "researcher", key=key, spec=spec, reply=ans, at=now()))
                        good.append(LABEL[pid])
        last = dict(at=up.get("at") or now(), ai=nice(spec) if spec else "", accepted=good, refused=refused[:40])
        paths.append(path)
    if last:
        print(f"uploaded answer read: {len(last['accepted'])} part(s) kept, {len(last['refused'])} refused", flush=True)
    return last, paths


def _step_problem(st, pid, key, ans, spec, pending):
    """Why an uploaded review step can't be used, or None. The step must be the one still open."""
    _, used, writers = runs_of(st)
    if any(x["key"] == key for x in st["tape"]):
        return "it was already finished, so it was left as it is"
    if (st.get("open") or {}).get("key") != key and (pending is None or pending.key != key):
        return "the review has moved on since that file was made; download the new one"
    if pid == "review":
        clash = next((w for w in writers if same_ai(spec, w)), None)
        if clash:
            return (f"the Review Bot has to be a different AI from the ones that wrote the research, and {nice(clash)} wrote some of it. "
                    "Use another AI, or name the exact model if it really is a different one")
        return _review_problem(ans, st["kind"])
    if not used or not is_own(used[0]) or _plain_model(spec) != _plain_model(used[0]):
        return f"only {nice(used[0]) if used else 'the AI that wrote the research'} can answer for its own work"
    if not isinstance(ans, dict) or not isinstance(ans.get("answers"), list) or not ans["answers"]:
        return "it isn't in the asked format"
    return None


def settle(paths):
    """The uploads are in the kept research now: remove them (the private repo's history still has them)."""
    for p in paths:
        STORE.drop(p, UPLOADS[0], "Upload read")


# ---------------------------------------------------------------- write-ups (jobs/plain.py)
# After the verdict is on the record, the plain-words texts can still be missing headings. One file covers the newest research
# file of a company that lacks any. The status file also holds the codes, since there is no kept research here.
def asked_writeups():
    """The companies the desk asked for in requests/plain/; each request is removed (the job commits that)."""
    import glob
    from common import ROOT
    ids = set()
    for f in glob.glob(os.path.join(ROOT, "requests", "plain", "*.json")):
        try:
            cid = str(json.load(open(f)).get("id"))
        except (OSError, ValueError, AttributeError):
            cid = ""
        if re.fullmatch(r"CIK\d{10}(-[A-Z.]{1,8})?", cid):
            ids.add(cid)
        os.remove(f)
    return ids


def _writeups_left(path):
    """(done, left) of one research file: [(part, [heading keys] or [text keys])]."""
    import plain
    read = lambda f: json.load(open(f, encoding="utf-8")) if os.path.exists(f) else {}
    done, left = [], []
    tests, _ = plain.load(path)
    d = read(re.sub(r"\.json$", "-plain.json", path))
    stock = set(d.get("tags_fallback") or [])
    held = plain.stuck(path)   # headings the fact check still holds back when its tries are used up
    gone = [t["key"] for t in tests if not (t["key"] in (d.get("tests") or {}) and t["key"] in (d.get("long") or {}) and t["key"] in (d.get("tags") or {})) or t["key"] in stock or ("plain", t["key"]) in held]
    have = [t["key"] for t in tests if t["key"] not in gone]
    if tests:
        (have if d.get("summary") and ("plain", "summary") not in held else gone).append("summary")
    (left if gone else done).append(("short", gone or have, d.get("model", "")))
    if gone and have:
        done.append(("short", have, d.get("model", "")))
    for who in plain.bots_needed(path):
        d = read(plain.bot_file(path, who))
        keys = [t["key"] for t in plain.bot_tests(path, who)]
        gone = [k for k in keys if k not in (d.get("tests") or {}) or k not in (d.get("long") or {}) or (who, k) in held]
        if gone:
            left.append((who, gone, ""))
        if len(gone) < len(keys):
            done.append((who, [k for k in keys if k not in gone], d.get("model", "")))
    blocks = read(plain.format_file(path)).get("blocks") or {}
    gone = [x["key"] for x in plain.raw_texts(path) if x["key"] not in blocks and x["who"] not in ROLES]   # a bot's own working needs no layout once its write-up is there
    if gone:
        left.append(("format", gone, ""))
    if not left and plain.check_state(path) == "unchecked" and plain.statements(path):   # it reads the finished texts, so it comes last
        left.append(("check", [plain.check_key(path)], ""))
    return done, left


def _headings(part, keys):
    import plain
    if part == "check":
        return ""
    if part == "format":
        return f"{len(keys)} text" + ("s" if len(keys) != 1 else "")
    names = [plain.NAMES[plain.TESTS.index(k)] for k in keys if k in plain.TESTS]
    return ", ".join(([f"all {len(names)} headings"] if len(names) > 5 else names) + (["the overall summary"] if "summary" in keys else []))


def writeup_label(part, keys=None):
    who, what = PART.get(part, part), _headings(part, keys) if keys else ""
    return LABEL[who] + ("'s write-up" if part in ROLES or part == "review" else "") + (", " + what if what else "")


def writeup_parts(path, name, left, faults=None):
    """The unfinished parts with their requests, which are the ones jobs/plain.py sends to the free AIs. faults: what the
    checks refused in the last upload, {part: [text]}; a free AI is told its own in the same words."""
    import plain
    raw = {x["key"]: x for x in plain.raw_texts(path)}
    ask = lambda part, keys: (plain.short_request(path, name, keys) if part == "short" else plain.check_request(path, name) if part == "check" else
                              plain.format_request(name, [raw[k] for k in keys]) if part == "format" else plain.bot_request(path, part, name, keys))
    return [dict(id=PART.get(part, part), key=keys, label=writeup_label(part, keys),
                 ask=ask(part, keys) + (plain.retry_text((faults or {})[part]) if (faults or {}).get(part) else "")) for part, keys, _ in left]


def writeup_uploads(cid):
    """The uploaded write-ups of one company, ready for plain.py: {"parts": {(research file, part): {spec, reply}}, ...}."""
    from common import ROOT
    ups = uploads_for(cid, "writeups")
    if not ups:
        return None
    files = json.loads(STORE.read(_path(cid, "writeups", "-status.json"), KEPT[0]) or "{}").get("files") or {}
    out, refused, last, given = {}, [], {}, []
    for path, up in ups:
        spec, parts, bad = open_upload(up, {c: f["parts"] for c, f in files.items()})
        refused += [dict(what=a, why=b) for a, b in bad]
        last = dict(at=up.get("at") or now(), ai=nice(spec) if spec else "")
        for pid, answers in parts.items():
            part = ROLE.get(pid, pid)
            for key, ans in answers:
                src = next((os.path.join(ROOT, f["file"]) for f in files.values() if f["parts"].get(pid) == key), None)
                if not isinstance(ans, dict) or not src:
                    refused.append(dict(what=writeup_label(part), why="it isn't in the asked format")); continue
                if part == "format":   # numbered in the file, named by its text here
                    items = ans.get("items") if isinstance(ans.get("items"), dict) else {}
                    ans = {k: items.get(str(i)) for i, k in enumerate(key) if items.get(str(i))}
                old = out.get((src, part))   # an answer that came in two files
                if old:
                    for k, v in ans.items():
                        was = old["reply"].get(k)
                        old["reply"][k] = {**was, **v} if isinstance(v, dict) and isinstance(was, dict) else was + v if isinstance(v, list) and isinstance(was, list) else v
                else:
                    out[(src, part)] = dict(spec=spec, reply=ans, key=key)
                given.append((src, part, key))
    return dict(parts=out, refused=refused, last=last, given=given, paths=[p for p, _ in ups])


def writeup_status(cid, paths, name, upload=None):
    """Once the free models had their turn: what is still missing, the file for it, and what became of an upload."""
    if not STORE.on():
        return
    import plain
    last, notes = None, None
    if upload:
        notes = [list(n) for n in plain.OWN_NOTES]
        good, refused = [], list(upload["refused"])
        for src, part, keys in upload["given"]:
            _, left = _writeups_left(src)
            still = set(next((k for p, k, _ in left if p == part), []))
            ok = [k for k in keys if k not in still] if part != "check" or not any(n[0] == "check" for n in plain.OWN_NOTES) else []
            if ok:
                good.append(writeup_label(part, ok))
        names = dict(zip(plain.TESTS, plain.NAMES), summary="the overall summary")
        asked = {(part, k) for _, part, keys in upload["given"] for k in keys}
        still = {(p, k) for src in {g[0] for g in upload["given"]} for p, keys, _ in _writeups_left(src)[1] for k in keys}
        for part, key, why in plain.OWN_NOTES:   # only what was asked for and is still missing
            k = key.replace(" long", "")
            if part not in ("format", "check") and (part, k) not in asked & still:
                continue
            refused.append(dict(what=writeup_label(part) if part == "check" else f"{writeup_label(part)}, {names.get(k, k)}" + (" (long version)" if key.endswith(" long") else ""), why=why))
        told = {(part, key.replace(" long", "")) for part, key, _ in plain.OWN_NOTES}
        for part, k in sorted(asked & still - told, key=str):
            if part != "format":
                refused.append(dict(what=writeup_label(part) if part == "check" else f"{writeup_label(part)}, {names.get(k, k)}", why="it wasn't in the answer"))
        last = dict(upload["last"], accepted=list(dict.fromkeys(good)), refused=refused[:40])
        plain.OWN_NOTES.clear()
    def age(p):   # "…-review-2.json" was written after "…-review.json", though it sorts before it
        m = re.match(r"(\d{4}-\d\d-\d\d)-([a-z]+)(?:-(\d+))?\.json$", os.path.basename(p))
        return (m.group(1), int(m.group(3) or 1)) if m else ("", 0)
    waits = lambda p: plain.check_state(p) == "unchecked"   # written, but no AI has fact-checked it yet: the page holds it back
    path = next((p for p in sorted(paths, key=age, reverse=True) if _writeups_left(p)[1] or waits(p)), None)
    if not path:
        for what in ("-file.txt", "-status.json"):
            STORE.drop(_path(cid, "writeups", what), KEPT[0], f"Write-ups complete: {cid}")
    else:
        from common import ROOT
        done, left = _writeups_left(path)
        rel = os.path.relpath(path, ROOT)
        old = json.loads(STORE.read(_path(cid, "writeups", "-status.json"), KEPT[0]) or "{}")
        notes, faults, heads = notes if upload else old.get("notes") or [], {}, {x["key"]: x["heading"] for x in plain.raw_texts(path)}
        still = {p: {heads.get(k) for k in keys} if p == "format" else set(keys) for p, keys, _ in left}
        notes = [n for n in notes if n[0] != "check" and n[1].replace(" long", "") in still.get(n[0], ())]
        for p, k, why in notes:
            faults.setdefault(p, []).append(f"{k}: {why}")
        parts = writeup_parts(path, name, left, faults)
        st = dict(state_id=sha([cid, rel]), kind="writeups", files={}, prompt_edits={})
        file = write_file(cid, st, parts, "", "outside_writeup") if parts else None
        check = [dict(label="The fact check", yours=False, why="it reads the finished texts, so it comes once the parts above are done")] if waits(path) and left and left[0][0] != "check" else []
        files = {**(old.get("files") or {}), **({file["code"]: dict(file=rel, parts=st["files"][file["code"]])} if file else {})}
        save_status(cid, "writeups", [dict(label=writeup_label(p, k), by=[nice(m.strip()) for m in by.split(",") if m.strip()]) for p, k, by in done],
                    [dict(label=writeup_label(p, k), yours=True) for p, k, _ in left] + check, file, "", (), last, files=files, notes=notes)
    if upload:
        settle(upload["paths"])


def refresh_research():
    """Make the files of unfinished research again from the prompts as they are now (an edit on the desk, a new version of the
    code), for the same unfinished parts. Nothing kept is changed and no AI is asked."""
    if not STORE.on():
        return
    import research, review
    for n in sorted(STORE.names(KEPT[1], KEPT[0])):
        m = re.fullmatch(r"(CIK\d{10}(?:-[A-Z.]{1,8})?)-(entry|review)-status\.json", n)
        if not m:
            continue
        cid, kind = m.groups()
        rules = research.PROTOCOL
        try:
            st, status = load(cid, kind), json.loads(STORE.read(f"{KEPT[1]}/{n}", KEPT[0]))
            if not st or not status.get("file"):
                continue
            research.PROTOCOL, pending = st["protocol"], None
            if (st.get("open") or {}).get("key"):
                runs, used, writers = runs_of(st)
                try:
                    research.reviewed(st["pack"], research.combine(runs, st["pack"], kind), used, kind, research.build_prompt(st["pack"], kind), runs,
                                      tape=st["tape"], writers=writers, nobody=True)
                    continue
                except review.Incomplete as e:
                    pending = e
            parts, material = research_parts(st, pending, st["protocol"], research.build_prompt, research.with_role)
            if file_code(st, parts) != status["file"]["code"]:   # other parts are open by now: the research job writes that file itself
                continue
            file = write_file(cid, st, parts, material)
            if file.pop("new"):
                STORE.write(f"{KEPT[1]}/{n}", KEPT[0], json.dumps({**status, "file": file, "updated": now()}, indent=1), f"Research status: {cid} {kind}")
        except Exception as e:
            print(f"  {cid} {kind}: the desk's file couldn't be made again ({type(e).__name__})", flush=True)
        finally:
            research.PROTOCOL = rules


# ---------------------------------------------------------------- the company's website documents (protocol 1e)
def restore_web(cid, pack, outdir):
    """A later try reads the same website documents the first one kept (TRI-private web-sources). Raises when one is missing:
    a verdict never cites a document that wasn't kept."""
    docs = ((pack.get("documents") or {}).get("company_website") or {}).get("documents") or []
    for d in docs:
        out = os.path.join(outdir, d["text_file"])
        if os.path.exists(out):
            continue
        text = STORE.read(f"{cid}/{os.path.basename(d['text_file'])}", "web-sources")
        if text is None:
            raise RuntimeError(f"the company website document {d.get('id')} that the evidence cites wasn't kept")
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with open(out, "w", encoding="utf-8") as fh:
            fh.write(text)


if __name__ == "__main__":
    import sys
    if len(sys.argv) == 4 and sys.argv[1] == "--finished" and re.fullmatch(r"CIK\d{10}(-[A-Z.]{1,8})?", sys.argv[2]) and sys.argv[3] in KINDS:
        finished(sys.argv[2], sys.argv[3])   # research.yml, once the verdict is on the record
    else:
        sys.exit("usage: python3 jobs/outside.py --finished <company id> entry|review")
