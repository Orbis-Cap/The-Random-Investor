"""Shared helpers for the scheduled jobs (standard library only)."""
import hashlib, json, os, sys, urllib.request, datetime as dt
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


def held(evs, portfolio):
    """Company ids currently held, replaying buys and exits (light version of the engine)."""
    h = set()
    for e in evs:
        if e["type"] == "corporate" and e["id"] in h and e["action"] in ("stock_merger", "spinoff"):
            h.add(e["new_id"])   # the acquirer's or spun-off shares are held from now on (M7)
        if e["type"] == "buy" and e["portfolio"] == portfolio:
            h.add(e["id"])
        elif (e["type"] == "random_review" and portfolio == "random" and e["result"] == "sell") or \
             (e["type"] == "review" and portfolio == "wc" and e["result"] == "exit") or \
             (e["type"] == "corporate" and e["action"] != "spinoff"):
            h.discard(e["id"])
    return h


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
    when 4 July falls Tuesday-Friday."""
    thanks = dt.date(d.year, 11, 1)
    thanks += dt.timedelta(days=(3 - thanks.weekday()) % 7 + 21)       # fourth Thursday of November
    if d == thanks + dt.timedelta(days=1):
        return 13
    if d.month == 12 and d.day == 24 and d.weekday() <= 3:
        return 13
    if d.month == 7 and d.day == 3 and 1 <= dt.date(d.year, 7, 4).weekday() <= 4:
        return 13
    return 16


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
