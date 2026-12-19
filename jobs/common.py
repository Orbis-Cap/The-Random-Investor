"""Shared helpers for the scheduled jobs (standard library only)."""
import hashlib, json, os, sys, urllib.request, datetime as dt
PROTOCOL_VERSION = "3.2"   # research/PROTOCOL.md; a changed rule is a new major version (section 5)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import ledger  # noqa: E402

UA = "TRI-experiment/1.0 (" + os.environ.get("SEC_CONTACT", "contact-not-set") + ")"


def get(url, headers=None, raw=False, timeout=60):
    req = urllib.request.Request(url, headers={"User-Agent": UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        body = r.read()
    return body if raw else json.loads(body)


def events():
    return [{k: v for k, v in e.items() if not k.startswith("_")} for e in ledger.load(ROOT)]


def add(ev):
    e = ledger.append(ROOT, ev)
    print("added", e["type"], e.get("id", ""), e["date"])
    return e


def staging():
    return ledger.mode(ROOT) == "staging"


def today():
    return dt.date.today().isoformat()


def is_weekday(d):
    return dt.date.fromisoformat(d).weekday() < 5


def drand_at(when_utc):
    """drand mainnet (quicknet, 3 s rounds) randomness for the first round at or after a time."""
    chain = "52db9ba70e0cc0f6eaf7803dd07447a1f5477735fd3f661792ba94600c84e971"
    info = get(f"https://api.drand.sh/{chain}/info")
    rnd = max(1, int((when_utc.timestamp() - info["genesis_time"]) // info["period"]) + 1)
    r = get(f"https://api.drand.sh/{chain}/public/{rnd}")
    return dict(chain=chain, round=r["round"], randomness=r["randomness"])


def holdings(evs, portfolio, lineage=False):
    """Company id -> opening date of the current holding, replaying buys, exits and corporate events
    the same way the engine does. A repeat lot keeps the opening date; a holding sold and bought
    again starts a new one; acquirer and spun-off shares carry the parent's date unless that company
    is already held, which keeps its own (M3, M7). With lineage=True, also id -> the ids whose
    reviews count for it, as (id, until): itself with until None, plus each parent it inherited its
    date from, up to the day of the merger or spin-off."""
    h, line = {}, {}
    for e in evs:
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
             (t == "review" and portfolio == "wc" and e["result"] == "exit") or \
             (t == "exit" and e.get("portfolio") == portfolio):
            h.pop(e["id"], None); line.pop(e["id"], None)
    return (h, line) if lineage else h


def held(evs, portfolio):
    """Company ids currently held."""
    return set(holdings(evs, portfolio))


def company(evs, cid):
    c = {}
    for e in evs:
        if e.get("id") == cid and e["type"] in ("draw", "ticker_change"):
            c.update({k: v for k, v in e.items() if k in ("ticker", "name", "cik", "market_cap", "sector")})
        elif e["type"] == "corporate" and e.get("new_id") == cid:   # shares received in a merger or spin-off
            c.update({k[4:]: v for k, v in e.items() if k in ("new_ticker", "new_name", "new_cik") and v})
    return c


def sha(s):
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


def buy_session(e):
    """The one buy rule for both portfolios (owner, 18 Dec): the first U.S. market close after the moment the pick
    or decision became known, so nobody could have seen that price. Known before the close on a trading day: that
    day's close. Otherwise: the next trading day's close (a holiday has no close, so the first close on or after
    that date is used). A draw is known when its drand round is published; an owner decision when it is recorded.
    An entry with a date but no time (older and backdated test entries) counts as known after that day's close."""
    when = (e.get("timing") or {}).get("round_published_at") or e.get("decided_at")
    if when:
        return first_session_after(when)
    d = dt.date.fromisoformat(e["date"]) + dt.timedelta(days=1)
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
    import hashlib
    return hashlib.sha256(open(os.path.join(ROOT, "research", "PROTOCOL.md"), "rb").read()).hexdigest()
