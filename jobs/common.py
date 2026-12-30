"""Shared helpers for the scheduled jobs (standard library only).

Maintenance notes
- Read the record with events() (as written) or happened() (as things happened: a late entry sits on the day it
  counts from). Anything about who held what, and when, uses happened(); anything about the chain uses events().
- Write to the record only with add() or add_all(). Both date a late entry so it can't stop the record.
- Tell the owner something with issue_once(). It never raises and never opens the same issue twice."""
import csv, hashlib, json, os, sys, time, urllib.error, urllib.request, datetime as dt
PROTOCOL_VERSION = "6.4"   # research/PROTOCOL.md; a changed rule is a new major version (section 5)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import ledger  # noqa: E402

UA = "TRI-experiment/1.0 (" + os.environ.get("SEC_CONTACT", "contact-not-set") + ")"


def get(url, headers=None, raw=False, timeout=60, tries=3):
    """Fetch a URL (JSON unless raw). A dropped connection, a timeout or a server error (5xx) is tried again after a
    few seconds. A refusal (4xx, including 429 "too many requests") is not: asking again at once only makes it worse."""
    req = urllib.request.Request(url, headers={"User-Agent": UA, **(headers or {})})
    for n in range(1, tries + 1):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                body = r.read()
            return body if raw else json.loads(body)
        except (OSError, ValueError) as ex:   # URLError and timeouts are OSErrors; a cut-off JSON body is a ValueError
            if n == tries or (isinstance(ex, urllib.error.HTTPError) and ex.code < 500):
                raise
            time.sleep(3 * n)


def load_json(path, default):
    """A job's own small state file, or the default when it is missing or unreadable (these files only remember what
    was already sent or seen; the record never depends on them)."""
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def save_text(path, text):
    """Write a file whole or not at all, so a job stopped half-way never leaves a cut-off file behind."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(path + ".tmp", path)


def closes(path):
    """[(date, value)] of a stored daily file (data/prices, data/rates), oldest first; [] when there is none."""
    if not os.path.exists(path):
        return []
    with open(path) as fh:
        return [(r[0], float(r[1])) for r in csv.reader(fh) if r and r[0][:1].isdigit()]


# ---------------------------------------------------------------- telling the owner (GitHub issues)
_titles = {}   # (label, state) -> titles already on GitHub, read once per run


def github(path, method="GET", body=None):
    """One call to this repository's GitHub API, with the token Actions gives each run."""
    req = urllib.request.Request(f"https://api.github.com/repos/{os.environ['GITHUB_REPOSITORY']}/{path}", method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def issue_titles(label, state):
    if (label, state) not in _titles:
        out = set()
        for page in range(1, 51):
            got = github(f"issues?labels={label}&state={state}&per_page=100&page={page}")
            out |= {i["title"] for i in got}
            if len(got) < 100:
                break
        _titles[(label, state)] = out
    return _titles[(label, state)]


def issue_once(title, body, label="review", state="all"):
    """Open one GitHub issue, unless one with this title exists. A run that opens an issue and then fails to save its
    own notes would otherwise open it again on every later run. state="open" allows a new one after the old one is closed.
    Returns True when the owner has been told (now or before). A failure is printed, never raised: an alert that can't
    be sent must not stop the record from being saved, and the caller tries again on the next run."""
    if not (os.environ.get("GITHUB_REPOSITORY") and os.environ.get("GITHUB_TOKEN")):
        print("ISSUE:", title)
        return True
    try:
        if title in issue_titles(label, state):
            print("already reported:", title)
            return True
        github("issues", "POST", {"title": title, "body": body, "labels": [label]})
        issue_titles(label, state).add(title)
        print("opened issue:", title)
        return True
    except (OSError, ValueError) as ex:
        print(f"could not open the issue {title!r}: {ex}")
        return False


# ---------------------------------------------------------------- the record

def events():
    """The record as written, oldest first."""
    return [{k: v for k, v in e.items() if not k.startswith("_")} for e in ledger.load(ROOT)]


def happened():
    """The record as things happened (ledger.effective)."""
    return ledger.effective(events())


def add(ev):
    return add_all([ev])[0]


def add_all(evs):
    """Append entries in one go (the record is verified once). One dated before the record's newest entry joins it
    today and counts from its own day (ledger.place)."""
    if not evs:
        return []
    known, placed = events(), []
    for ev in evs:
        ev = ledger.place(known + placed, ev)
        placed.append(ev)
    out = ledger.append_many(ROOT, placed)
    for e in out:
        print("added", e["type"], e.get("id", ""), e["date"], *(["counts from", e["counts_from"]] if e.get("counts_from") else []))
    return out


def staging():
    return ledger.mode(ROOT) == "staging"


def today():
    return dt.date.today().isoformat()


# drand quicknet: one fixed network, named by its chain hash. Its public key never changes, so it is written here
# rather than taken from whichever relay answers.
DRAND = "52db9ba70e0cc0f6eaf7803dd07447a1f5477735fd3f661792ba94600c84e971"
DRAND_KEY = ("83cf0f2896adee7eb8b5f01fcad3912212c437e0073e911fb90022d3e760183c8c4b450b6a0a6c3ac6a5776a2d106451"
             "0d1fec758c921cc22b0e17e63aaf4bcb5ed66304de9cf809bd274ca73bab4af5a6e9c76a4bc09e76eae8991ef5ece45a")
DRAND_RELAYS = ("https://api.drand.sh", "https://api2.drand.sh", "https://api3.drand.sh", "https://drand.cloudflare.com")


def drand(path, fetch=None):
    """Ask the drand network, trying its public relays in turn. Every relay serves the same numbers."""
    err = None
    for base in DRAND_RELAYS:
        try:
            return (fetch or get)(f"{base}/{DRAND}/{path}")
        except (OSError, ValueError) as ex:
            err = ex
            print(f"{base} did not answer: {ex}")
    raise err


def drand_at(when_utc):
    """drand mainnet (quicknet, 3 s rounds) randomness for the first round after a time."""
    info = drand("info")
    rnd = max(1, int((when_utc.timestamp() - info["genesis_time"]) // info["period"]) + 1)
    r = drand(f"public/{rnd}")
    if r["round"] != rnd:
        raise ValueError(f"asked drand for round {rnd} and got {r['round']}")
    return dict(chain=DRAND, round=r["round"], randomness=r["randomness"])


def holdings(evs, portfolio, lineage=False):
    """Company id -> opening date of the current holding, replaying buys, exits and corporate events
    the same way the engine does. A repeat lot keeps the opening date; a holding sold and bought
    again starts a new one; acquirer and spun-off shares carry the parent's date unless that company
    is already held, which keeps its own (M3, M7). With lineage=True, also id -> the ids whose
    reviews count for it, as (id, until): itself with until None, plus each parent it inherited its
    date from, up to the day of the merger or spin-off."""
    h, line = {}, {}
    for e in ledger.effective(evs):
        t = e["type"]
        if t == "buy" and e["portfolio"] == portfolio:
            if e["id"] not in h:
                h[e["id"]], line[e["id"]] = e["date"], [(e["id"], None)]
        elif t == "corporate" and e["id"] in h:
            if e["action"] in ("stock_merger", "spinoff") and e["new_id"] not in h:
                h[e["new_id"]] = h[e["id"]]
                line[e["new_id"]] = [(e["new_id"], None)] + [(i, min(u or e["date"], e["date"])) for i, u in line[e["id"]]]
            if e["action"] != "spinoff":
                h.pop(e["id"]); line.pop(e["id"])
        elif (t == "random_review" and portfolio == "random" and e["result"] == "sell") or \
             (t == "review" and portfolio == "wc" and e["result"] == "exit" and not (e.get("decided_at") and e.get("price") is None)) or \
             (t == "exit" and e.get("portfolio") == portfolio):
            h.pop(e["id"], None); line.pop(e["id"], None)
    return (h, line) if lineage else h


REVIEWS_DUE = os.path.join(ROOT, "data", "reviews-due.json")   # Warren-Charlie reviews waiting: the desk lists them


def review_due(kind, cid, date, why, url=""):
    """Note that a Warren-Charlie holding is due a review (kind: annual, event, quarterly, redraw or merger). The list is
    data/reviews-due.json; an item drops off once a review of that company dated on or after it is on the record, or the
    holding is gone (prune_reviews_due). Kept beside the GitHub issue, which may be closed or never seen."""
    due = load_json(REVIEWS_DUE, [])
    key = f"{kind}|{cid}|{date}"
    if not any(d.get("key") == key for d in due):
        due.append(dict(key=key, kind=kind, id=cid, date=date, why=why, url=url))
        save_text(REVIEWS_DUE, json.dumps(sorted(due, key=lambda d: (d["date"], d["key"])), indent=1, ensure_ascii=False))


def reviews_still_due(evs, due):
    """The items of the reviews-due list not yet answered: the company is still held by Warren-Charlie and has no review
    dated on or after the item. evs: the record."""
    wc = held(evs, "wc")
    done = {}
    for e in evs:
        if e.get("type") == "review":
            done[e["id"]] = max(done.get(e["id"], ""), e["date"])
    return [d for d in due if d.get("id") in wc and done.get(d["id"], "") < d.get("date", "")]


def prune_reviews_due(evs):
    """Drop answered items from data/reviews-due.json."""
    due = load_json(REVIEWS_DUE, [])
    left = reviews_still_due(evs, due)
    if len(left) != len(due):
        save_text(REVIEWS_DUE, json.dumps(left, indent=1, ensure_ascii=False))


def held(evs, portfolio):
    """Company ids currently held."""
    return set(holdings(evs, portfolio))


def company(evs, cid):
    c = {}
    for e in ledger.effective(evs):
        if e.get("id") == cid and e["type"] in ("draw", "ticker_change"):
            c.update({k: v for k, v in e.items() if k in ("ticker", "name", "cik", "market_cap", "sector")})
        elif e["type"] == "corporate" and e.get("new_id") == cid:   # shares received in a merger or spin-off
            c.update({k[4:]: v for k, v in e.items() if k in ("new_ticker", "new_name", "new_cik") and v})
    return c


def sha(s):
    """SHA-256 of a text, in hex."""
    return hashlib.sha256(s.encode()).hexdigest()


def close_hour(d):
    """NYSE closing hour (New York time) on day d: 13:00 on the regular half days, else 16:00.
    Half days: the day after Thanksgiving; 24 December when it falls Monday-Thursday; 3 July
    when 4 July falls Tuesday-Friday. Coded from the NYSE calendar as of Dec 2026: if NYSE changes its half days,
    update this function and add a config_change entry to the record saying from which date the new hours apply."""
    thanks = dt.date(d.year, 11, 1)
    thanks += dt.timedelta(days=(3 - thanks.weekday()) % 7 + 21)       # fourth Thursday of November
    if d == thanks + dt.timedelta(days=1):
        return 13
    if d.month == 12 and d.day == 24 and d.weekday() <= 3:
        return 13
    if d.month == 7 and d.day == 3 and 1 <= dt.date(d.year, 7, 4).weekday() <= 4:
        return 13
    return 16


CLOSED_ONCE = {"2018-12-05", "2025-01-09"}   # days of mourning: closings outside the yearly rule. Add a new one here


def trading_day(day):
    """Was the exchange open on this day (YYYY-MM-DD)? A price source can send a row for a holiday that only repeats the
    close before it, and a row stored for it would pass as a close. The same rule as marketHoliday in site/js/hours.js."""
    d = dt.date.fromisoformat(day)
    y, wd, week = d.year, d.weekday(), (d.day + 6) // 7
    if wd > 4 or day in CLOSED_ONCE:
        return False
    if wd == 0 and ((d.month, week) in ((1, 3), (2, 3), (9, 1)) or (d.month == 5 and d.day > 24)):
        return False                                   # Martin Luther King Jr., Presidents', Labor and Memorial Day
    if (d.month, wd, week) == (11, 3, 4):
        return False                                   # Thanksgiving
    for m, n in ((1, 1), (6, 19), (7, 4), (12, 25)):
        h = dt.date(y, m, n)                           # on a Sunday it is kept on Monday, on a Saturday on Friday (not New Year's Day)
        h += dt.timedelta(days={6: 1, 5: 0 if m == 1 else -1}.get(h.weekday(), 0))
        if d == h and not (m == 6 and y < 2022):       # the exchange has kept Juneteenth since 2022
            return False
    a, b, c = y % 19, y // 100, y % 100                # Easter Sunday; Good Friday is two days before
    k = (19 * a + b - b // 4 - (b - (b + 8) // 25 + 1) // 3 + 15) % 30
    q = (32 + 2 * (b % 4) + 2 * (c // 4) - k - c % 4) % 7
    e = k + q - 7 * ((a + 11 * k + 22 * q) // 451) + 114
    return d != dt.date(y, e // 31, e % 31 + 1) - dt.timedelta(days=2)


def buy_session(e):
    """The one buy rule for both portfolios: the first U.S. market close after the moment the pick
    or decision became known, so nobody could have seen that price. Known before the close on a trading day: that
    day's close. Otherwise: the next trading day's close (a holiday has no close, so the first close on or after
    that date is used). A draw is known when its drand round is published; an owner decision when it is recorded.
    An entry with a date but no time (older and backdated test entries) counts as known after that day's close."""
    when = (e.get("timing") or {}).get("round_published_at") or e.get("decided_at")
    if when:
        return first_session_after(when)
    d = dt.date.fromisoformat(e.get("counts_from") or e["date"]) + dt.timedelta(days=1)
    while d.weekday() >= 5:
        d += dt.timedelta(days=1)
    return d.isoformat()


def first_session_after(decided_at):
    """The trading day whose close the owner could not yet have seen when deciding (P5).
    decided_at is an ISO time with a zone (the owner desk records UTC). Before 16:00 New York
    time on a weekday: that day. Otherwise: the next weekday (a holiday simply has no close,
    so the first close on or after this date is used)."""
    from zoneinfo import ZoneInfo
    t = dt.datetime.fromisoformat(decided_at.replace("Z", "+00:00")).astimezone(ZoneInfo("America/New_York"))
    d = t.date()
    if t.weekday() >= 5 or t.hour >= close_hour(d):
        d += dt.timedelta(days=1)
    while d.weekday() >= 5:
        d += dt.timedelta(days=1)
    return d.isoformat()


def protocol_sha256():
    """SHA-256 of research/PROTOCOL.md exactly as read for this run (section 5: every verdict names its text)."""
    return hashlib.sha256(open(os.path.join(ROOT, "research", "PROTOCOL.md"), "rb").read()).hexdigest()
