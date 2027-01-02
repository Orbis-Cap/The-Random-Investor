"""TRI event log: append-only JSONL files, hash-chained, schema-checked.

Every line is one event. `hash` = SHA-256 of the canonical JSON of the event
without its `hash` field; `prev` = hash of the previous event (genesis: 64 zeros).
The chain runs across the log files in order: one file per year (events/2026.jsonl, events/2027.jsonl …),
and a year that grows past PART_BYTES carries on in numbered parts (events/2027-p002.jsonl, -p003 …), so no
file ever gets too big to store, copy or open, however long the record runs. The full format is written up
in events/FORMAT.md, so anyone can check the record without this code.
Standard library only, so it runs anywhere for decades.

Maintenance notes
- append() is the only way into the record. It refuses anything that verify() would later reject: one bad line in
  an append-only log can't be taken back, and it would stop every entry after it.
- `date` never goes backwards: an entry takes its own day or, if a newer entry is already there, that entry's date.
  When something happened earlier than that (a buy whose close arrived a night late, a takeover typed in a week later),
  the entry also carries `counts_from`, the day it really happened: see place() (writing) and effective() (reading).
- Never tighten validate() or context_errors() in a way an entry already on the record would fail. Rules that only
  new entries must meet belong in new_entry_errors().
"""
import datetime as dt, glob, hashlib, json, math, os, re

SCHEMA_VERSION = 1
GENESIS = "0" * 64
PART_BYTES = 25 * 1024 * 1024          # a new part once a file reaches 25 MB (GitHub warns at 50 MB, refuses 100 MB)
LOG_NAME = re.compile(r"^(\d{4})(?:-p(\d{3}))?\.jsonl$")
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}\Z")

# type -> required fields (beyond v, seq, type, date, prev, hash)
REQUIRED = {
    "config_change": ["params"],
    "universe": ["file_sha256", "count", "source"],
    "draw_request": ["requested_at", "round", "kind"],
    "draw_void": ["request_seq", "reason"],
    "draw": ["id", "ticker", "name", "seed"],
    "buy": ["portfolio", "id", "price"],
    "ai_verdict": ["id", "model", "protocol", "result", "tests"],
    "owner_decision": ["id", "decision", "accepts_ai", "reason"],
    "ai_no_consensus": ["id", "file", "disputed", "rounds"],
    "review": ["portfolio", "id", "kind", "result"],
    "random_review": ["id", "seed", "digest", "result"],
    "exit": ["portfolio", "id", "rule"],
    "corporate": ["id", "action"],
    "dividend": ["id", "amount"],
    "split": ["id", "ratio"],
    "ticker_change": ["id", "ticker"],
    "note": ["text"],
    "post_mortem": ["id", "lesson", "text"],
    "correction": ["target_seq", "reason"],
    "archive": ["file", "sha256"],
    "letter": ["year", "file"],
    "seal": ["year", "head"],
}
ENUMS = {
    ("draw_request", "kind"): {"owner", "weekly"},
    ("buy", "portfolio"): {"random", "wc"},
    ("review", "portfolio"): {"wc"},
    ("review", "kind"): {"annual", "event", "quarterly", "redraw"},
    ("review", "result"): {"hold", "exit"},
    ("random_review", "result"): {"hold", "sell"},
    ("exit", "portfolio"): {"random", "wc"},
    ("owner_decision", "decision"): {"pass", "fail"},
    ("ai_verdict", "result"): {"pass", "fail"},
    ("correction", "adds"): {"dividend", "split"},
    ("corporate", "action"): {"cash_takeover", "stock_merger", "spinoff", "delisting", "bankruptcy"},
}
LATE = {"dividend": "amount", "split": "ratio"}   # what a correction can add, and the figure it must carry
# The figures a correction may put right (`replaces`), per kind of entry: what was paid, received or converted, never a
# judgement. For company news also `date`, the day it took effect. effective() applies them.
REPLACEABLE = {"buy": {"price"}, "review": {"price"}, "exit": {"price"}, "random_review": {"price"},
               "corporate": {"price", "ratio", "cash_per_share", "new_price", "cost_share", "date"},
               "dividend": {"amount"}, "split": {"ratio"}, "correction": {"amount", "ratio"}}
CANCELLABLE = {"corporate", "dividend", "split", "correction"}   # `cancels`: the thing never happened (a correction: only one with `adds`)
RULES = {"X1", "X2", "X3", "X4", "RW1", "RW2", "RW3", "RW4"}
# Each rule's reason to sell in plain words, for every sentence a visitor reads. site/js/app.js has the same list.
RULE_WORDS = {"X1": "the original reasoning was wrong", "X2": "the moat or the business economics wore away",
              "X3": "management could no longer be trusted", "X4": "the balance sheet put survival in doubt",
              "RW1": "the yearly random draw said Sell", "RW2": "the company was bought out for cash",
              "RW3": "it merged into another company", "RW4": "it was delisted or went bankrupt"}
# Entries that can count from an earlier day than the one they were recorded on. Judgements (a verdict, a decision, a
# Warren-Charlie review) can't: they count from the day they are on the record, so nobody can pick a known price.
CAN_COUNT_EARLIER = {"config_change", "draw", "buy", "random_review", "corporate", "ticker_change"}


def canon(obj):
    """The one written form of an entry (FORMAT.md): changing it would change every fingerprint."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def ev_hash(ev):
    return hashlib.sha256(canon({k: v for k, v in ev.items() if k != "hash"}).encode()).hexdigest()


def validate(ev):
    errs = []
    t = ev.get("type")
    if t not in REQUIRED:
        return [f"unknown type {t!r}"]
    if not DATE.match(str(ev.get("date", ""))):
        errs.append("date must be YYYY-MM-DD")
    for f in REQUIRED[t]:
        if f not in ev or ev[f] in (None, ""):
            errs.append(f"{t}: missing {f}")
    for (tt, f), allowed in ENUMS.items():
        if t == tt and f in ev and ev[f] not in allowed:
            errs.append(f"{t}.{f} must be one of {sorted(allowed)}")
    if t in ("review", "exit") and ev.get("result", "exit") == "exit" and ev.get("rule") not in RULES:
        errs.append(f"{t}: an exit needs a rule from {sorted(RULES)}")
    if t == "post_mortem":
        for f in ("lesson", "text"):
            if not isinstance(ev.get(f), str) or not ev[f].strip():
                errs.append(f"post_mortem: {f} must be text")
        if "sale_date" in ev and not real_date(ev["sale_date"]):
            errs.append("post_mortem: sale_date must be the day of the sale (YYYY-MM-DD)")
        d = ev.get("drafted_with_ai", {})
        if not isinstance(d, dict) or set(d) - {"lesson", "text"} or not all(isinstance(v, str) and v for v in d.values()):
            errs.append("post_mortem: drafted_with_ai must map lesson or text to the model that drafted it")
    if t == "review" and ev.get("result") == "exit" and ev.get("rule") not in {"X1", "X2", "X3", "X4"}:
        errs.append("review: Warren–Charlie exits only under X1–X4 (price alone is never a reason)")
    if t == "owner_decision" and not ev.get("accepts_ai") and len(str(ev.get("reason", ""))) < 20:
        errs.append("owner_decision: an override needs a written reason (20+ characters)")
    if t == "owner_decision":
        keys = {"understand", "moat", "economics", "management", "balance", "predict", "valuation"}
        if not isinstance(ev.get("commentary", ""), str):
            errs.append("owner_decision: commentary must be text")
        notes = ev.get("test_notes", {})
        if not isinstance(notes, dict) or set(notes) - keys or not all(isinstance(v, str) for v in notes.values()):
            errs.append("owner_decision: test_notes must map test names to text")
        drafted = ev.get("drafted_with_ai", {})
        if not isinstance(drafted, dict) or set(drafted) - keys - {"commentary", "reason"} or not all(isinstance(v, str) and v for v in drafted.values()):
            errs.append("owner_decision: drafted_with_ai must map commentary, reason or test names to the model that drafted them")
        tests = ev.get("tests", {})
        if not isinstance(tests, dict) or set(tests) - keys or set(tests.values()) - {"pass", "fail"}:
            errs.append("owner_decision: tests must map test names to pass or fail")
        elif ev.get("decision") == "pass" and any(v == "fail" for v in tests.values()):
            errs.append("owner_decision: a Pass needs every test to pass (one fatal weakness is a Fail)")
    if t == "review" and ("tests" in ev or "test_notes" in ev):   # the owner's own call on each test, all optional
        keys = {"understand", "moat", "economics", "management", "balance", "predict", "valuation"}
        tests, notes = ev.get("tests", {}), ev.get("test_notes", {})
        if not isinstance(tests, dict) or set(tests) - keys or not all(v in ("pass", "fail") for v in tests.values()):
            errs.append("review: tests must map test names to pass or fail")
        elif not isinstance(notes, dict) or set(notes) - set(tests) or not all(isinstance(v, str) for v in notes.values()):
            errs.append("review: test_notes must map tests called in this review to text")
        elif "fail" in tests.values() and (ev.get("topup_max") or 0) > 0:
            errs.append("review: nothing more is bought while a test fails (M4)")
    if t == "correction" and ev.get("adds") in LATE:   # a dividend or split that reached the record after its ex-date
        for f in ("id", LATE[ev["adds"]], "ex_date"):
            if ev.get(f) in (None, "", 0):
                errs.append(f"correction: a late {ev['adds']} needs {f}")
        if ev.get("ex_date") and not (DATE.match(str(ev["ex_date"])) and str(ev["ex_date"]) <= str(ev.get("date", ""))):
            errs.append("correction: ex_date must be YYYY-MM-DD, on or before the entry's own date")
    if t == "correction" and ("replaces" in ev or "cancels" in ev):
        r = ev.get("replaces")
        if ev.get("adds") or ("replaces" in ev and "cancels" in ev):
            errs.append("correction: it adds something, replaces a figure or cancels an entry, one at a time")
        elif "cancels" in ev and ev["cancels"] is not True:
            errs.append("correction: cancels must be true")
        elif "replaces" in ev and not (isinstance(r, dict) and r):
            errs.append("correction: replaces must name each figure and its right value")
    for f in ("price", "amount", "ratio"):
        if f in ev and not (isinstance(ev[f], (int, float)) and ev[f] >= 0):
            errs.append(f"{f} must be a non-negative number")
    if "counts_from" in ev:
        if t not in CAN_COUNT_EARLIER:
            errs.append(f"{t}: counts_from is only for {sorted(CAN_COUNT_EARLIER)}")
        if not (DATE.match(str(ev["counts_from"])) and str(ev["counts_from"]) < str(ev.get("date", ""))):
            errs.append("counts_from must be YYYY-MM-DD, before the entry's own date")
    return errs


def real_date(s):
    """True for a day that exists (2027-02-30 has the right shape but isn't one)."""
    try:
        return bool(DATE.match(str(s))) and bool(dt.date.fromisoformat(str(s)))
    except ValueError:
        return False


def today_utc():
    """The latest day an entry may carry (UTC; the desk's New York date is never ahead of it)."""
    return dt.datetime.now(dt.timezone.utc).date().isoformat()


def new_entry_errors(prev_events, ev):
    """Checks for an entry about to be written, beyond the ones every stored entry must pass. Each stops a line that
    could never be taken back: verify() or the build would trip over it for good."""
    errs, t, today = [], ev.get("type"), today_utc()
    for f in ("date", "counts_from", "ex_date"):
        if f in ev and not real_date(ev[f]):
            errs.append(f"{f} {ev[f]!r} is not a real day (YYYY-MM-DD)")
    if errs:
        return errs
    if ev["date"] > today:   # it would hold every later entry back until that day came
        errs.append(f"{t}: the date {ev['date']} is in the future (today is {today})")
    newest = max((e.get("date", "") for e in prev_events), default="")
    if ev["date"] < newest and t != "correction" and not ev.get("test_fixture"):
        errs.append(f"{t}: dated {ev['date']}, before the record's newest entry ({newest}); use ledger.place() to date it")
    for f in ("price", "amount", "ratio"):
        if isinstance(ev.get(f), bool) or (isinstance(ev.get(f), float) and not math.isfinite(ev[f])):
            errs.append(f"{f} must be an ordinary number")
    if t == "buy" and not ev.get("price"):
        errs.append("buy: the price must be above 0")
    if t == "split" and not ev.get("ratio"):
        errs.append("split: the ratio must be above 0")
    if (t in ("exit", "review", "corporate", "ticker_change", "dividend", "split", "random_review", "post_mortem") or (t == "note" and ev.get("id"))) and \
            not any(ev["id"] in (e.get("id"), e.get("new_id")) for e in prev_events):
        errs.append(f"{t}: {ev['id']} is not a company on the record")
    if t == "post_mortem" and not any(wc_sale(e) and e["id"] == ev["id"] and e["date"] == ev.get("sale_date") for e in effective(prev_events)):
        errs.append(f"post_mortem: the Warren–Charlie Portfolio did not sell {ev['id']} on {ev.get('sale_date')}")
    if t == "correction":
        n = ev.get("target_seq")
        if isinstance(n, bool) or not isinstance(n, int) or not 0 <= n < len(prev_events):
            errs.append(f"correction: there is no entry {n!r} on the record")
        elif "replaces" in ev or "cancels" in ev:
            errs += figure_errors(prev_events, ev)
    if t == "letter":
        y = ev.get("year")
        if isinstance(y, bool) or not isinstance(y, int) or y >= int(today[:4]):
            errs.append("letter: the year must be one that has finished")
        elif not any(e.get("type") == "draw" and int(e["date"][:4]) <= y for e in effective(prev_events)):
            errs.append(f"letter: the record has no draw in {y} or before it")
        elif any(e.get("type") == "letter" and int(e["year"]) == y for e in prev_events):
            errs.append(f"letter: the {y} letter is already published, and a published letter never changes; add a correction to it instead")
    return errs


def figure_errors(prev_events, ev):
    """Why a correction can't put this figure right or cancel this entry. The entry with its new figures must pass every
    check a new entry of its kind passes, so a correction can't bring in what the record would have refused."""
    raw = prev_events[ev["target_seq"]]
    t, n, now = raw["type"], raw["seq"], corrected(prev_events).get(raw["seq"], raw)
    if now is None:
        return [f"correction: entry {n} was already cancelled"]
    if t == "correction" and raw.get("adds") not in LATE:
        return [f"correction: entry {n} is itself a correction with no figure of its own; correct the entry it is about"]
    if ev.get("cancels"):
        return [] if t in CANCELLABLE else [f"correction: a {t} entry can't be cancelled"]
    errs, new = [], ev["replaces"]
    may = {LATE[raw["adds"]]} if t == "correction" else REPLACEABLE.get(t, set())
    for f, v in new.items():
        if f not in may or (f != "date" and f not in raw and not (t in ("review", "exit") and f == "price")):
            errs.append(f"correction: entry {n} ({t}) has no figure {f!r} to put right")
        elif f == "date":
            if not real_date(v) or v > today_utc():
                errs.append(f"correction: {v!r} is not a day that has happened")
            elif not any(e["date"] <= v and (e["type"] == "buy" and e["id"] == raw["id"] or e["type"] == "corporate" and e.get("new_id") == raw["id"])
                         for e in effective(prev_events)):   # news dated before the shares arrived would never reach the holding
                errs.append(f"correction: on {v} no shares of {raw['id']} had been bought or received yet")
        elif isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0 or (v == 0 and raw.get("action") != "delisting"):
            errs.append(f"correction: the right {f} must be a number above 0")
    if errs:
        return errs
    if all((now.get("counts_from") or now["date"]) == v if f == "date" else now.get(f) == v for f, v in new.items()):
        return [f"correction: entry {n} already counts with that figure"]
    return corporate_errors({**now, **new}) if t == "corporate" else []


def wc_sale(e):
    """True for a sale the Warren–Charlie Portfolio chose to make (a takeover or a delisting is not one). Each gets a
    post-mortem."""
    return e.get("rule") in ("X1", "X2", "X3", "X4") and \
        (e.get("type") == "review" and e.get("result") == "exit" or e.get("type") == "exit" and e.get("portfolio") == "wc")


def place(prev_events, ev):
    """The entry, dated so it can join the record. If something newer is already there, it takes the newest entry's
    date, and an entry that can count earlier keeps its real day in `counts_from` (effective() puts it back there)."""
    newest = max((e.get("date", "") for e in prev_events), default="")
    if str(ev.get("date", "")) >= newest or ev.get("test_fixture"):   # test entries may be dated in the past
        return ev
    moved = {**ev, "date": newest}
    if ev.get("type") in CAN_COUNT_EARLIER:
        moved["counts_from"] = ev["date"]
    return moved


def corrected(events):
    """{seq: the entry with its right figures} for each entry a later correction put right, or None if it was cancelled.
    `corrected` on the entry is the day of the newest correction. A right effective day goes into `counts_from`."""
    fixes = [c for c in events if c["type"] == "correction" and (c.get("replaces") or c.get("cancels"))]
    if not fixes:
        return {}
    out, by_seq = {}, {e.get("seq"): e for e in events}   # by seq, not position: the list may have been through effective() already
    for c in fixes:
        n = c["target_seq"]
        e = out.get(n, by_seq.get(n))
        if e is None:
            continue
        new = dict(c.get("replaces") or {})
        if "date" in new:
            new["counts_from"] = new.pop("date")
        out[n] = None if c.get("cancels") else {**e, **new, "corrected": c["date"]}
    return out


def effective(events):
    """The entries as things happened, for working out holdings and values: an entry with `counts_from` moves to that
    day, after the entries already there, so arriving late gives the same result as arriving on time. `date` becomes the
    day it counts from and `recorded` the day it was written. An entry a later correction put right has its right
    figures from the start, and a cancelled one is left out (corrected()). The record itself is never changed or
    reordered: use the plain list for anything about the chain, fingerprints or proofs."""
    fixed = corrected(events)
    if fixed:
        events = [e for e in (fixed.get(e["seq"], e) for e in events) if e is not None]
    late = [e for e in events if e.get("counts_from")]
    if not late:
        return market_first(events)
    out = [e for e in events if not e.get("counts_from")]
    for e in late:
        # A day put right can be later than the day the entry was written: then it goes after everything up to that day
        wrote = e.get("recorded") or e["date"]
        i = max((n for n, x in enumerate(out) if x["date"] <= e["counts_from"] and (x["seq"] < e["seq"] or e["counts_from"] > wrote)), default=-1) + 1
        out.insert(i, {**e, "date": e["counts_from"], "recorded": wrote})
    return market_first(out)


MARKET = ("split", "dividend", "corporate")


def market_first(events):
    """Within each day, splits, dividends and mergers or spin-offs come before everything else, in record order among
    themselves. They take effect when the market opens, so that day's close (and any purchase at it) is already on the
    new basis: a purchase written to the record first must not value the other holdings at a post-split price with the
    pre-split share count, which would issue new money's units at a false low and spoil the return for good."""
    out, i = [], 0
    while i < len(events):
        j = i
        while j < len(events) and str(events[j].get("date"))[:10] == str(events[i].get("date"))[:10]:
            j += 1
        run = events[i:j]
        out += [e for e in run if e.get("type") in MARKET] + [e for e in run if e.get("type") not in MARKET]
        i = j
    return events if all(a is b for a, b in zip(out, events)) else out


def params_in_force(events, params):
    """The settings after every config_change so far; `params` (config/params.json) fills in keys never recorded."""
    for e in events:
        if e["type"] == "config_change":
            params = {**params, **e["params"]}
    return params


def ex_date(ev, kind):
    """The ex-date of a dividend or split (kind) on the record, on time or added later as a correction; else None."""
    if ev.get("type") == kind:
        return ev.get("date")
    return ev.get("ex_date") if ev.get("type") == "correction" and ev.get("adds") == kind else None


def since_last_draw(prev_events, cid):
    """The entries after a company's latest draw (all of them if it was never drawn). A company drawn again while the
    Warren-Charlie Portfolio doesn't hold it gets a fresh entry review (M1): the verdicts and the decision that answered
    an earlier draw don't stand in the way of the new one, and the record keeps them."""
    last = max((n for n, e in enumerate(prev_events) if e.get("type") == "draw" and e.get("id") == cid), default=-1)
    return prev_events[last + 1:]


def context_errors(prev_events, ev):
    """Rules that depend on earlier events (P8, M1, M2)."""
    errs, t, cid = [], ev.get("type"), ev.get("id")
    if t in ("ai_verdict", "ai_no_consensus", "owner_decision"):
        prev_events = since_last_draw(prev_events, cid)   # each draw is judged on its own (M1)
    if t == "corporate":
        return corporate_errors(ev)
    if t == "correction" and ev.get("adds") in LATE:
        if any(e.get("id") == cid and ex_date(e, ev["adds"]) == ev.get("ex_date") for e in prev_events):
            errs.append(f"correction: this {ev['adds']} is already on the record")
        return errs
    if t == "ai_verdict" and ev.get("source") == "chatbot":
        # P8: a hand-asked verdict may not replace one already on record, or the owner could re-ask until
        # a verdict agreed with them and turn an override into "Agreed". The first verdict stands.
        if any(e.get("type") in ("ai_verdict", "ai_no_consensus") and e.get("id") == cid for e in prev_events):
            errs.append("ai_verdict: this company already has an AI verdict (or the two AIs couldn't agree); a chatbot verdict can't replace it")
        return errs
    if t in ("ai_verdict", "ai_no_consensus") and ev.get("kind", "entry") == "entry":
        # P8: a re-run is allowed only to fix data or code, before the owner decides, and says so on the record.
        # A re-run that ends in a stalemate sets the earlier verdict aside, so it follows the same rules.
        earlier = [e for e in prev_events if e.get("type") == "ai_verdict" and e.get("id") == cid and e.get("kind", "entry") == "entry"]
        if earlier:
            if len(str(ev.get("rerun_reason", "")).strip()) < 20:
                errs.append(f"{t}: a re-run needs rerun_reason (20+ characters: the data or code fix behind it)")
            sup = ev.get("supersedes")
            if not isinstance(sup, dict) or sup.get("file") != earlier[-1].get("file") or sup.get("date") != earlier[-1].get("date"):
                errs.append(f"{t}: a re-run must name the verdict it replaces in supersedes (its date and file)")
            if any(e.get("type") == "owner_decision" and e.get("id") == cid for e in prev_events):
                errs.append(f"{t}: the owner has already decided; a re-run can't replace the verdict they answered")
        return errs
    if t == "owner_decision" and ev.get("accepts_ai"):
        # No AI verdict stands after a stalemate (section 4d), so there is nothing to accept
        ai = [e for e in prev_events if e.get("type") in ("ai_verdict", "ai_no_consensus") and e.get("id") == cid
              and e.get("kind", "entry") == "entry" and e.get("source") != "chatbot"]
        if ai and ai[-1].get("type") == "ai_no_consensus":
            errs.append("owner_decision: the two AIs couldn't agree, so there is no AI verdict to accept; decide on your own (accepts_ai false, with a reason)")
            return errs
        # "Accept" must mean the same result and the same call on every test as the verdict it answers
        vs = [e for e in prev_events if e.get("type") == "ai_verdict" and e.get("id") == cid and e.get("date", "") <= ev.get("date", "")]
        if vs:
            v = vs[-1]
            changed = [k for k, r in (ev.get("tests") or {}).items() if k in v.get("tests", {}) and v["tests"][k].get("result") != r]
            if ev.get("decision") != v.get("result") or changed:
                errs.append("owner_decision: marked as accepting the AI but differs from its verdict"
                            + (f" on {', '.join(changed)}" if changed else "") + "; record it as an override with a reason")
        return errs
    if t != "buy":
        return errs
    gone = {e["target_seq"] for e in prev_events if e.get("type") == "correction" and e.get("cancels")}   # these never happened
    mine = [e for e in prev_events if e.get("id") == cid and e.get("seq") not in gone]
    draws = [e for e in mine if e.get("type") == "draw"]
    if ev.get("kind", "entry") in ("entry", "redraw") and not draws:
        errs.append("buy: no draw of this company before it")
    if ev.get("portfolio") == "wc" and ev.get("kind", "entry") in ("entry", "redraw"):
        last_draw = draws[-1]["date"] if draws else ""
        ok = [e for e in mine if e.get("type") == "owner_decision" and e.get("decision") == "pass" and e.get("date", "") >= last_draw]
        if not ok:
            errs.append("buy: a Warren–Charlie buy needs the owner's Pass decision after the latest draw")
        held = False
        for e in mine:
            if e.get("type") == "buy" and e.get("portfolio") == "wc":
                held = True
            elif (e.get("type") == "review" and e.get("result") == "exit") or (e.get("type") == "exit" and e.get("portfolio") == "wc") or \
                    (e.get("type") == "corporate" and e.get("action") != "spinoff"):
                held = False
        if held:
            errs.append("buy: already held in the Warren–Charlie Portfolio; a re-draw is a review with no new money")
        if ok and any(e.get("type") == "buy" and e.get("portfolio") == "wc" and e.get("date", "") >= ok[-1]["date"] for e in mine):
            errs.append("buy: this Pass decision was already used for a buy")
    return errs


def corporate_errors(ev):
    """M7: each corporate action carries what the engine needs, so nothing defaults to zero by accident."""
    a, errs = ev.get("action"), []
    num = lambda k: isinstance(ev.get(k), (int, float)) and not isinstance(ev.get(k), bool)
    if a == "cash_takeover" and not (num("price") and ev["price"] > 0):
        errs.append("corporate: a cash takeover needs the deal price per share")
    if a == "delisting" and not (num("price") and ev["price"] >= 0):
        errs.append("corporate: a delisting needs the last trade price (0 if none)")
    if a in ("stock_merger", "spinoff"):
        if not ev.get("new_id") or not ev.get("new_ticker"):
            errs.append(f"corporate: a {a.replace('_', ' ')} needs new_id and new_ticker for the new shares")
        if not (num("ratio") and ev["ratio"] > 0):
            errs.append(f"corporate: a {a.replace('_', ' ')} needs the ratio of new shares per old share")
    if a == "spinoff" and not (num("cost_share") and 0 < ev["cost_share"] < 1):
        errs.append("corporate: a spin-off needs cost_share, the fraction of the parent's cost that moves to it (issuer's Form 8937)")
    if a == "stock_merger" and "cash_per_share" in ev:
        if not (num("cash_per_share") and ev["cash_per_share"] > 0):
            errs.append("corporate: cash_per_share must be above 0 (leave it out for an all-stock deal)")
        if not (num("new_price") and ev["new_price"] > 0):
            errs.append("corporate: a cash-and-stock deal needs new_price, the acquirer's close on the effective date, to split the cost")
    return errs


def mode(root):
    """'staging' (resettable test record in events/staging/) or 'live' (permanent, events/YYYY.jsonl)."""
    try:
        return json.load(open(os.path.join(root, "config", "mode.json")))["mode"]
    except (OSError, ValueError, KeyError):
        return "live"


def event_dir(root):
    return os.path.join(root, "events", "staging") if mode(root) == "staging" else os.path.join(root, "events")


def log_key(path):
    """(year, part) for a log file name, or None if it isn't one. YYYY.jsonl is part 1."""
    m = LOG_NAME.match(os.path.basename(path))
    return (int(m[1]), int(m[2] or 1)) if m else None


def files(root):
    """The log files in chain order: by year, then part."""
    return sorted((f for f in glob.glob(os.path.join(event_dir(root), "*.jsonl")) if log_key(f)), key=log_key)


def target_file(root, date, existing, limit=None):
    """Where the next entry goes: the year of its date (never an earlier file than the newest, so file order
    always follows the chain), in the year's last part, or a new part once that one reaches the limit."""
    limit = limit or PART_BYTES
    last = log_key(existing[-1]) if existing else None
    year = max(int(str(date)[:4]), last[0] if last else 0)
    parts = [f for f in existing if log_key(f)[0] == year]
    if not parts:
        return os.path.join(event_dir(root), f"{year}.jsonl")
    cur = parts[-1]
    if os.path.getsize(cur) < limit:
        return cur
    return os.path.join(event_dir(root), f"{year}-p{log_key(cur)[1] + 1:03d}.jsonl")


def attachments(root, events):
    """Files the record points to with a fingerprint ("file" + "file_sha256"): each must still exist and
    match. Returns (checked, problems). Files without a fingerprint in the entry are not counted."""
    checked, probs = 0, []
    for e in events:
        f, h = e.get("file"), e.get("file_sha256")
        if not (f and h):
            continue
        path = os.path.join(root, f)
        if not os.path.exists(path):
            probs.append(f"entry {e.get('seq')}: {f} is missing")
            continue
        checked += 1
        if hashlib.sha256(open(path, "rb").read()).hexdigest() != h:
            probs.append(f"entry {e.get('seq')}: {f} no longer matches its fingerprint in the record")
    return checked, probs


def year_head(root, year):
    """The hash of the last entry dated in a year's files (for the yearly seal), or None."""
    fs = [f for f in files(root) if log_key(f)[0] == int(year)]
    for f in reversed(fs):
        lines = [l for l in open(f, encoding="utf-8").read().split("\n") if l.strip()]
        if lines:
            return json.loads(lines[-1])["hash"]
    return None


def unsealed_years(root, this_year):
    """[(year, head)] for every finished year on the record without its yearly seal. Asking the record, rather than
    only sealing in January, means a January archive that never ran is made up for by the next one."""
    years = sorted({log_key(f)[0] for f in files(root)})
    sealed = {int(e["year"]) for e in load(root) if e["type"] == "seal"}
    return [(y, year_head(root, y)) for y in years if y < int(this_year) and y not in sealed]


def load(root):
    out = []
    for f in files(root):
        with open(f, encoding="utf-8") as fh:
            for n, line in enumerate(fh, 1):
                if line.strip():
                    ev = json.loads(line)
                    ev["_file"], ev["_line"] = os.path.basename(f), n
                    out.append(ev)
    return out


def verify(events):
    """Return (ok, problems, head_hash)."""
    probs, prev, last_date = [], GENESIS, ""
    for i, ev in enumerate(events):
        where = f"{ev.get('_file')}:{ev.get('_line')}"
        clean = {k: v for k, v in ev.items() if not k.startswith("_")}
        if clean.get("seq") != i:
            probs.append(f"{where}: seq {clean.get('seq')} should be {i}")
        if clean.get("prev") != prev:
            probs.append(f"{where}: prev does not match the hash of the event before (chain broken)")
        if ev_hash(clean) != clean.get("hash"):
            probs.append(f"{where}: hash mismatch (the line was edited after it was written)")
        # Test entries (test record only: append() refuses them once live) may be dated in the past
        if clean.get("date", "") < last_date and clean.get("type") != "correction" and not clean.get("test_fixture"):
            probs.append(f"{where}: date goes backwards ({clean.get('date')} after {last_date})")
        last_date = max(last_date, clean.get("date", ""))
        probs += [f"{where}: {e}" for e in validate(clean)]
        probs += [f"{where}: {e}" for e in context_errors(events[:i], clean)]
        prev = clean.get("hash")
    return (not probs, probs, prev)


def make_event(prev_events, ev):
    ev = dict(ev)
    ev.setdefault("v", SCHEMA_VERSION)
    ev["seq"] = len(prev_events)
    ev["prev"] = prev_events[-1]["hash"] if prev_events else GENESIS
    errs = validate(ev) + context_errors(prev_events, ev)
    if errs:
        raise ValueError("; ".join(errs))
    ev.pop("hash", None)
    ev["hash"] = ev_hash(ev)
    return ev


def append(root, ev):
    """Check one entry against the whole record and write it. The only door into the record."""
    return append_many(root, [ev])[0]


def append_many(root, evs):
    """append() for several entries: the record is read and verified once, not once per entry. Each entry is checked
    against those before it, and nothing is written unless all of them pass."""
    events = load(root)
    ok, probs, _ = verify(events)
    if not ok:
        raise SystemExit("Refusing to append: the existing log fails verification:\n" + "\n".join(probs[:20]))
    chain, out = [{k: v for k, v in e.items() if not k.startswith("_")} for e in events], []
    for ev in evs:
        if ev.get("test_fixture") and mode(root) != "staging":
            raise SystemExit("Refusing to append: test entries belong only in the test record, never in the permanent one.")
        sealed = {int(e["year"]) for e in chain if e.get("type") == "seal"}
        if ev.get("type") != "seal" and sealed and int(str(ev.get("date", "0"))[:4]) <= max(sealed):
            raise SystemExit(f"Refusing to append: {max(sealed)} is sealed. Date the entry in the current year (use a correction event).")
        new = make_event(chain, ev)
        errs = new_entry_errors(chain, new)
        if errs:
            raise ValueError("; ".join(errs))
        chain.append(new)
        out.append(new)
    os.makedirs(event_dir(root), exist_ok=True)
    for new in out:
        path = target_file(root, new["date"], files(root))
        # A file whose last line lost its line break (a hand edit, an interrupted copy) gets it back first, or the
        # new entry would be glued to the old line and neither could be read.
        torn = os.path.exists(path) and os.path.getsize(path) and open(path, "rb").read()[-1:] != b"\n"
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(("\n" if torn else "") + canon(new) + "\n")
    return out


def append_only(old_text, new_text):
    """True when the new file only adds lines at the end of the old one."""
    return new_text.startswith(old_text)


def protocol_entry(root, ev):
    """Research protocol section 5: before the first verdict made under a protocol text the record hasn't named yet,
    append a config_change naming its version and SHA-256, so the text is chained and stamped before it is used.
    Returns the new entry, or None when the text is already named (or the verdict carries no SHA-256)."""
    sha = ev.get("protocol_sha256")
    if not sha or any(e["type"] == "config_change" and e.get("protocol_sha256") == sha for e in load(root)):
        return None
    evs = load(root)
    # The settings in force, unchanged: a config/params.json edited without its own entry must not slip in here
    params = params_in_force(evs, json.load(open(os.path.join(root, "config", "params.json"))))
    return append(root, dict(type="config_change", date=max([ev["date"]] + [e["date"] for e in evs]), params=params, protocol=ev.get("protocol"), protocol_sha256=sha,
                             note=f"The research rules, version {ev.get('protocol')}, are used from here on. Their exact text has the fingerprint "
                                  f"{sha}; what changed is listed in the rules' own changelog."))
