"""Backup sources for closes, dividends and splits, used when Tiingo has none (jobs/prices.py) and to check what is
stored (jobs/recheck.py). config/price-sources.json holds their order and which ones the owner may show in public.

Every source gives the same rows Tiingo does, oldest first: {date, close, divCash, splitFactor}, with the RAW close of
that day (never adjusted for later splits or dividends) and the dividend or split whose ex-date is that day.

  python3 jobs/pricesources.py [TICKER ...]    try every source once and compare them (the "Price sources check" workflow)

To add a source: write its function, list it in SOURCES, and put its name in config/price-sources.json."""
import datetime as dt, json, os, sys, time, urllib.parse
from common import ROOT, get, load_json

CONFIG = os.path.join(ROOT, "config", "price-sources.json")
BROWSER = {"User-Agent": "Mozilla/5.0"}
TOL, PENNY = 0.005, 0.0051      # closes agree within 0.5%, or half a cent (penny stocks are quoted to 4 places by some, 2 by others)
_next = {}                      # source -> the earliest time of its next request


def env(name):
    return os.environ.get(name, "").strip()


def paced(source, seconds):
    """Wait until this source's free plan allows the next request."""
    time.sleep(max(0.0, _next.get(source, 0) - time.monotonic()))
    _next[source] = time.monotonic() + seconds


def shift(day, n):
    return (dt.date.fromisoformat(day) + dt.timedelta(days=n)).isoformat()


def rows_of(closes, divs=(), splits=()):
    """Rows from {day: close} and lists of (ex-date, amount or ratio). An ex-date without a close is left out: the
    check against a second source, or the full recheck, then finds it."""
    out = {d: dict(date=d, close=float(c), divCash=0.0, splitFactor=1.0) for d, c in closes.items() if c and float(c) > 0}
    for d, a in divs:
        if d in out:
            out[d]["divCash"] = round(out[d]["divCash"] + float(a), 6)
    for d, r in splits:
        if d in out and r:
            out[d]["splitFactor"] *= float(r)
    return [out[d] for d in sorted(out)]


def alpaca(t, start, end):
    """Free account: 200 requests a minute, whole-market daily bars from 2016 once they are 15 minutes old."""
    head = {"APCA-API-KEY-ID": env("ALPACA_KEY_ID"), "APCA-API-SECRET-KEY": env("ALPACA_SECRET_KEY")}
    def pages(url, key):
        page = ""
        while page is not None:
            j = get(url + (f"&page_token={page}" if page else ""), head)
            yield j.get(key) or {}
            page = j.get("next_page_token")
    q = urllib.parse.quote(t)
    closes = {b["t"][:10]: b["c"] for bars in pages(f"https://data.alpaca.markets/v2/stocks/bars?symbols={q}&timeframe=1Day&adjustment=raw&start={start}&end={end}&limit=10000", "bars")
              for b in bars.get(t, [])}
    divs, splits = [], []
    # Asked by processing day, which can come weeks after the ex-date
    for a in pages(f"https://data.alpaca.markets/v1/corporate-actions?symbols={q}&types=cash_dividend,forward_split,reverse_split,stock_dividend&start={start}&end={shift(end, 90)}&limit=1000", "corporate_actions"):
        divs += [(x["ex_date"], x["rate"]) for x in a.get("cash_dividends", [])]
        splits += [(x["ex_date"], x["new_rate"] / x["old_rate"]) for k in ("forward_splits", "reverse_splits") for x in a.get(k, [])]
        splits += [(x["ex_date"], 1 + x["rate"]) for x in a.get("stock_dividends", [])]
    return rows_of(closes, divs, splits)


_market = {}   # Massive's whole-market answers, kept for the run: one request serves every company


def massive(t, start, end):
    """Free plan: 5 requests a minute, 2 years back. For a few days, the whole market is read one day at a time, so the
    number of companies doesn't matter; for a long stretch, this company alone."""
    def ask(path):
        if path not in _market:
            paced("massive", 12.5)
            _market[path] = get("https://api.massive.com" + path, {"Authorization": "Bearer " + env("MASSIVE_API_KEY")}).get("results") or []
        return _market[path]
    days = [shift(start, i) for i in range((dt.date.fromisoformat(end) - dt.date.fromisoformat(start)).days + 1)]
    days = [d for d in days if dt.date.fromisoformat(d).weekday() < 5]
    if len(days) <= 6:
        closes = {d: r["c"] for d in days for r in ask(f"/v2/aggs/grouped/locale/us/market/stocks/{d}?adjusted=false") if r["T"] == t}
        who = ""
    else:
        closes = {dt.datetime.fromtimestamp(r["t"] / 1000, dt.timezone.utc).date().isoformat(): r["c"]
                  for r in ask(f"/v2/aggs/ticker/{urllib.parse.quote(t)}/range/1/day/{start}/{end}?adjusted=false&limit=50000")}
        who = "&ticker=" + urllib.parse.quote(t)
    divs = [(r["ex_dividend_date"], r["cash_amount"]) for r in ask(f"/stocks/v1/dividends?ex_dividend_date.gte={start}&ex_dividend_date.lte={end}&limit=5000{who}") if r["ticker"] == t]
    splits = [(r["execution_date"], r["split_to"] / r["split_from"]) for r in ask(f"/stocks/v1/splits?execution_date.gte={start}&execution_date.lte={end}&limit=5000{who}") if r["ticker"] == t]
    return rows_of(closes, divs, splits)


def yahoo(t, start, end):
    """No key and no published limit, and not an official service: it can change or stop without notice. Its closes and
    dividends are adjusted for later splits, so it is always read up to today and the splits since each day are undone."""
    paced("yahoo", 0.4)
    secs = lambda d: int(dt.datetime.fromisoformat(d).replace(tzinfo=dt.timezone.utc).timestamp())
    j = get(f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(t.replace('.', '-'))}?period1={secs(start)}&period2={int(time.time())}"
            "&interval=1d&events=div%2Csplit&includeAdjustedClose=false", BROWSER)["chart"]["result"][0]
    off = j["meta"].get("gmtoffset", -18000)
    day = lambda ts: dt.datetime.fromtimestamp(int(ts) + off, dt.timezone.utc).date().isoformat()
    ev = j.get("events", {})
    splits = [(day(v["date"]), v["numerator"] / v["denominator"]) for v in ev.get("splits", {}).values() if v.get("denominator")]
    def raw(d, v):
        for sd, ratio in splits:
            if sd > d:
                v *= ratio
        return float(f"{v:.6g}")
    closes = {day(ts): raw(day(ts), c) for ts, c in zip(j.get("timestamp", []), j["indicators"]["quote"][0].get("close", [])) if c}
    divs = [(day(v["date"]), raw(day(v["date"]), v["amount"])) for v in ev.get("dividends", {}).values()]
    return [r for r in rows_of(closes, divs, splits) if start <= r["date"] <= end]


def fmp(t, start, end):
    """Free plan: 250 requests a day, and only about 90 large companies."""
    ask = lambda path: get(f"https://financialmodelingprep.com/stable/{path}symbol={urllib.parse.quote(t.replace('.', '-'))}", {"apikey": env("FMP_API_KEY")})
    closes = {r["date"][:10]: r.get("adjClose") or r.get("close") for r in ask(f"historical-price-eod/non-split-adjusted?from={start}&to={end}&")}
    return rows_of(closes, [(r["date"][:10], r["dividend"]) for r in ask("dividends?")], [(r["date"][:10], r["numerator"] / r["denominator"]) for r in ask("splits?")])


def alphavantage(t, start, end):
    """Free plan: 25 requests a day, three a company, and closes for the last 100 trading days."""
    def ask(fn, key):
        paced("alphavantage", 1.5)
        j = get(f"https://www.alphavantage.co/query?function={fn}&symbol={urllib.parse.quote(t.replace('.', '-'))}&apikey={env('ALPHAVANTAGE_API_KEY')}")
        if key not in j:
            raise ValueError("no answer (the daily limit, or an unknown ticker)")   # its message can repeat the key, so it isn't shown
        return j[key]
    closes = {d: v["4. close"] for d, v in ask("TIME_SERIES_DAILY", "Time Series (Daily)").items() if start <= d <= end}
    return rows_of(closes, [(r["ex_dividend_date"], r["amount"]) for r in ask("DIVIDENDS", "data")],
                   [(r["effective_date"], r["split_factor"]) for r in ask("SPLITS", "data")])


def twelvedata(t, start, end):
    """Free plan: 8 requests a minute, 800 a day, closes only (dividends and splits are paid), so it can only check."""
    paced("twelvedata", 8)
    j = get(f"https://api.twelvedata.com/time_series?symbol={urllib.parse.quote(t)}&interval=1day&adjust=none&start_date={start}&end_date={shift(end, 1)}&outputsize=5000",
            {"Authorization": "apikey " + env("TWELVE_DATA_API_KEY")})
    if "values" not in j:
        raise ValueError("no answer")
    return [r for r in rows_of({v["datetime"][:10]: v["close"] for v in j["values"]}) if start <= r["date"] <= end]


def simfin(t, start, end):
    """Free plan: 2 requests a second, U.S. companies from late 2019, up to the day before. It gives dividends but never
    says when a stock split: its older closes are simply restated. backup() has the rules that follow from that."""
    paced("simfin", 0.6)
    j = get(f"https://backend.simfin.com/api/v3/companies/prices/compact?ticker={urllib.parse.quote(t)}&start={start}&end={end}",
            {"Authorization": "api-key " + env("SIMFIN_API_KEY"), "Accept": "application/json"})
    closes, divs = {}, []
    for c in j:
        if c.get("ticker") == t:
            day, close, div = (c["columns"].index(x) for x in ("Date", "Last Closing Price", "Dividend Paid"))
            for r in c["data"]:
                closes[r[day]] = r[close]
                if r[div]:
                    divs.append((r[day], r[div]))
    return [r for r in rows_of(closes, divs) if start <= r["date"] <= end]


# name -> (how it is written on the record, the secrets it needs, what it gives besides closes, function)
# what it gives: True = dividends and splits, "dividends" = no splits, False = neither
SOURCES = {
    "alpaca": ("Alpaca", ("ALPACA_KEY_ID", "ALPACA_SECRET_KEY"), True, alpaca),
    "massive": ("Massive", ("MASSIVE_API_KEY",), True, massive),
    "simfin": ("SimFin", ("SIMFIN_API_KEY",), "dividends", simfin),
    "yahoo": ("Yahoo Finance", (), True, yahoo),
    "fmp": ("Financial Modeling Prep", ("FMP_API_KEY",), True, fmp),
    "alphavantage": ("Alpha Vantage", ("ALPHAVANTAGE_API_KEY",), True, alphavantage),
    "twelvedata": ("Twelve Data", ("TWELVE_DATA_API_KEY",), False, twelvedata),
}
label = lambda name: SOURCES[name][0]
gives_events = lambda name: SOURCES[name][2] is True


def ready():
    """The backups that can be asked now, best first: listed in the config, with their keys set."""
    return [n for n in load_json(CONFIG, {}).get("history", []) if n in SOURCES and all(env(k) for k in SOURCES[n][1])]


def signed_off():
    return set(load_json(CONFIG, {}).get("signed_off", []))


def fetch(name, ticker, start, end):
    """The source's rows, or None if it has no answer. A failure is printed, never raised: the next source is asked."""
    try:
        return SOURCES[name][3](ticker, start, end) or None
    except Exception as ex:   # noqa: BLE001 (any trouble with one source only means asking the next)
        print(f"  {label(name)} has no answer for {ticker} ({type(ex).__name__}: {getattr(ex, 'code', '') or str(ex)[:80]})")
        return None


def close_enough(a, b):
    return abs(a - b) <= max(TOL * max(abs(a), abs(b)), PENNY)


def difference(a, b, events=True):
    """The first thing two sets of rows disagree on over the days both have, in words, or None.
    events: what both give besides closes, as in SOURCES."""
    A, B = ({r["date"]: r for r in rows} for rows in (a, b))
    for d in sorted(set(A) & set(B)):
        x, y = A[d], B[d]
        if not close_enough(x["close"], y["close"]):
            return f"close on {d}: {x['close']:g} against {y['close']:g}"
        if events is True and abs(x["splitFactor"] / y["splitFactor"] - 1) > 0.01:
            return f"split on {d}: {x['splitFactor']:g} against {y['splitFactor']:g}"
        if events and abs(x["divCash"] - y["divCash"]) > max(0.02 * max(x["divCash"], y["divCash"]), 0.0011):
            return f"dividend on {d}: {x['divCash']:g} against {y['divCash']:g}"
    return None


def backup(ticker, last, close, start, end):
    """(rows, supplier, checker, trouble) for a company Tiingo has no prices for.
    last, close: its last stored day and close (None for a company with nothing stored); start: the day to read from.
    Two things must agree before anything is used: the supplier's close on the last stored day with the stored one, and
    the supplier with a second source on every day both have. With no second source, the match with the stored close is
    enough; a company with nothing stored yet waits for two sources. trouble: what disagreed, for the owner.
    SimFin doesn't report splits, so it supplies only next to a source that does, and is passed over when its close on
    the last stored day differs: a split since then restates that close, so the difference proves nothing wrong."""
    allowed, supplier, answers = signed_off(), None, []
    for name in ready():
        rows = fetch(name, ticker, last or start, end)
        if not rows:
            continue
        if last:
            same = next((r for r in rows if r["date"] == last), None)
            if not same or not close_enough(same["close"], close):
                if SOURCES[name][2] == "dividends":
                    continue
                return None, None, None, f"{label(name)} has {same['close'] if same else 'no close'} on {last}, and the stored close is {close:g}"
            if SOURCES[name][2] == "dividends":
                rows = [r for r in rows if r["date"] > last]      # a split on the last stored day itself is already dealt with
                if not rows:
                    continue
        answers.append((name, rows))
        if supplier is None and name in allowed and SOURCES[name][2]:
            supplier = (name, rows)
        if supplier and len(answers) > 1 and any(gives_events(n) for n, _ in answers):
            break
    if not supplier:
        return None, None, None, None
    name, rows = supplier
    other = next((a for a in answers if a[0] != name and (gives_events(name) or gives_events(a[0]))), None)
    if not other and not gives_events(name):
        return None, None, None, None
    if other:
        gap = difference(rows, other[1], events=gives_events(other[0]) or gives_events(name) and SOURCES[other[0]][2])
        if gap:
            return None, None, None, f"{label(name)} and {label(other[0])} disagree on the {gap}"
        shared = {r["date"] for r in rows} & {r["date"] for r in other[1]}
        rows = [r for r in rows if r["date"] in shared]        # a day only one of them has waits for the next run
    elif not last:
        return None, None, None, None
    return rows, name, other[0] if other else None, None


def main(tickers):
    """Every source, one answer a ticker, side by side. Prints no keys. Used after a key is added."""
    import prices
    end = shift(dt.date.today().isoformat(), -1)
    start, bad = shift(end, -20), 0
    allowed = signed_off()
    for t in tickers:
        try:
            base = [dict(date=r["date"][:10], close=r["close"], divCash=r.get("divCash") or 0, splitFactor=r.get("splitFactor") or 1) for r in prices.tiingo(t, start) if r["date"][:10] <= end]
            print(f"{t}: Tiingo {len(base)} days, last {base[-1]['date']} {base[-1]['close']}")
        except Exception as ex:   # noqa: BLE001
            base = None
            print(f"{t}: Tiingo has no answer ({type(ex).__name__})")
        for name, (text, keys, events, _) in SOURCES.items():
            state = "may supply prices" if name in allowed and events else "checks only"
            if not all(env(k) for k in keys):
                print(f"  {text}: no key yet ({', '.join(k for k in keys if not env(k))})")
                continue
            rows = fetch(name, t, start, end)
            gap = difference(base, rows, events) if rows and base else None
            bad += bool(gap)
            if rows:
                print(f"  {text} ({state}): {len(rows)} days, last {rows[-1]['date']} {rows[-1]['close']:g}; " + (f"DIFFERS from Tiingo on the {gap}" if gap else "agrees with Tiingo" if base else "not compared"))
    return bad


if __name__ == "__main__":
    sys.exit(1 if main(sys.argv[1:] or ["KO", "AAPL"]) else 0)
