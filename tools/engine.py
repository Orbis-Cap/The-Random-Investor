"""TRI portfolio engine: replays the event log day by day and computes both
portfolios with the approved mechanics ("Portfolio mechanics" in the private repo's docs/TODO.md).

- $1,000 per entry, fractional shares. One buy rule for both (jobs/common.buy_session): the first
  U.S. close after the pick or the owner's decision became known.
- A visible Cash line in each portfolio. Cash earns the 3-month T-bill rate
  (daily accrual, actual/365). Dividends are paid into Cash in both portfolios on the ex-dividend date,
  on the shares held at the close before it (GIPS 2.B.3; the S&P total return indices do the same).
- A dividend that reached the record late comes as a `correction` entry. It is paid on the shares held
  before its ex-dividend date, into Cash on the correction's own date: earlier days are never restated
  (S&P Dow Jones Indices' rule for dividend adjustments after the ex-date).
- A split that reached the record late is a `correction` entry too, but it counts from its own ex-date: the closes
  since then are already per new share, so the days in between were worked out on a wrong share count, and a wrong
  figure is corrected (GIPS 1.A.20), not carried. The entries themselves never change.
- Warren–Charlie reviews: an exit sells everything (X1–X4 only). A Hold where
  the business still passes and Test 7 passes at today's price is topped up
  from Cash, up to the whole Cash balance, largest margin of safety first.
- Random yearly review: an unweighted draw; Sell closes the position.
- Corporate events: cash takeover (RW2), stock merger (RW3), spin-off,
  delisting/bankruptcy (RW4). Splits adjust shares.
- Costs: $0 commission; half-spread by market-cap tier on every trade;
  SEC Section 31 fee and FINRA TAF on sales. Taxes are zero.
- Settings (stake, fees, spreads): each config_change applies from its own date, so a new SEC fee rate never
  re-costs an earlier sale.
- Benchmarks: every $1,000 that enters a portfolio also buys SPY and RSP
  (total-return levels, dividends included) on the same day; never sold.

Maintenance notes
- run() is a pure replay: same entries, same price files, same result. Nothing here writes to the record, and no
  result is stored back into it, so a fixed calculation corrects every figure on the next build.
- Order inside a day matters: interest, then who is owed that day's dividends, then the entries in record order,
  then Warren-Charlie reviews (sales first, so their cash can pay for top-ups), then the day's values.
- jobs/common.holdings() replays the same events for the jobs. A change to what opens or closes a holding must be
  made in both; tests/test_core.py (Lineage) and tests/test_backend_edges.py compare them.
"""
import bisect, csv, datetime as dt, math, os
from ledger import RULE_WORDS

D = dt.date.fromisoformat


def add_shares(p, nid, shares, cost, lots, opened):
    """Shares received in a merger or spin-off. If that company is already held, they join the holding,
    which keeps its own opening date (and so its own yearly Random review date)."""
    if nid in p.pos:
        q = p.pos[nid]
        q["shares"] += shares; q["cost"] += cost; q["lots"] = q["lots"] + list(lots)
    else:
        p.pos[nid] = dict(id=nid, shares=shares, cost=cost, lots=list(lots), opened=opened, dividends=0.0, fees=0.0)


def day(s):
    return D(s) if isinstance(s, str) else s


def late_dividend(ev):
    """True for a correction entry that adds a dividend the record missed on its ex-dividend date."""
    return ev["type"] == "correction" and ev.get("adds") == "dividend"


def bill_yield(discount_pct):
    """The 3-month T-bill's investment yield (bond-equivalent, % a year) from its quoted rate. FRED's DTB3 is quoted on
    a discount basis (a 360-day year, the discount taken off the face value), which understates what the bill earns:
    4.00% quoted is about 4.10% earned. Treasury's formula for a 91-day bill: 365 x d / (360 - 91 x d)."""
    d = discount_pct / 100
    return 100 * 365 * d / (360 - 91 * d) if 0 < d < 1 else 0.0


def pending_review(ev):
    """A Warren–Charlie review saved from the desk (it carries decided_at and no price): what it decides happens at the
    first close after it, through an entry of its own. Older reviews carry their price, or sell at their own day's close."""
    return ev.get("type") == "review" and bool(ev.get("decided_at")) and ev.get("price") is None


def late_split(ev):
    """True for a correction entry that adds a split the record missed on its ex-date."""
    return ev["type"] == "correction" and ev.get("adds") == "split"


class Series:
    """Dated values. Real data: last value on or before the date.
    Sample data (interpolate=True): linear between points."""

    def __init__(self, points, interpolate=False):
        pts = sorted((day(d), float(v)) for d, v in points)
        self.d = [p[0] for p in pts]
        self.v = [p[1] for p in pts]
        self.interp = interpolate

    @classmethod
    def csv(cls, path, interpolate=False, col=1):
        if not os.path.exists(path):
            return cls([], interpolate)
        with open(path) as fh:
            rows = [r for r in csv.reader(fh) if r and r[0][:1].isdigit()]
        return cls([(r[0], r[col]) for r in rows], interpolate)

    def __bool__(self):
        return bool(self.d)

    def date_at(self, t):
        """The date of the point at() uses for t (the last close on or before it)."""
        i = bisect.bisect_right(self.d, day(t))
        return str(self.d[i - 1]) if i else None

    def at(self, t):
        t = day(t)
        i = bisect.bisect_right(self.d, t)
        if i == 0:
            return None
        if not self.interp or i == len(self.d) or self.d[i - 1] == t:
            return self.v[i - 1]
        a, b = self.d[i - 1], self.d[i]
        f = (t - a).days / (b - a).days
        return self.v[i - 1] + (self.v[i] - self.v[i - 1]) * f

    def first(self):
        return self.d[0] if self.d else None


def usd(x):
    """A price a reader can check: cents, and four decimals under a dollar, where cents would hide the price."""
    return f"${x:,.2f}" if abs(x) >= 1 or round(x, 2) == x else f"${x:,.4f}".rstrip("0")


def split_words(ratio):
    """0.04 -> 'every 25 old shares became 1'; 2 -> 'each share became 2'."""
    n = 1 / ratio if ratio else 0
    return f"every {round(n):,} old shares became 1" if ratio < 1 and abs(n - round(n)) < 0.01 * n else f"each share became {ratio:g}"


REVIEW_WORDS = {"annual": "Review after the annual report", "event": "Review after big news", "quarterly": "Quarterly review", "redraw": "Review because chance drew it again"}
NEWS_WORDS = {"cash_takeover": "Bought out for cash", "stock_merger": "Merged into another company", "spinoff": "Split off a new company",
              "delisting": "Stopped trading on the exchange", "bankruptcy": "Went bankrupt, and the shares were cancelled"}


def cents_up(x):
    return math.ceil(round(x * 100, 6)) / 100


def half_spread(params, market_cap):
    """The spread for a company's size. A company with no market value on file pays the costliest tier,
    never the cheapest, so a missing figure can't make a trade look cheaper than it was."""
    if market_cap is None:
        return max(t["half_spread"] for t in params["spread_tiers"])
    for tier in params["spread_tiers"]:
        if market_cap >= tier["min_cap"]:
            return tier["half_spread"]
    return params["spread_tiers"][-1]["half_spread"]


def sale_fees(params, notional, shares):
    sec = cents_up(notional * params["sec_fee_per_million"] / 1e6) if notional > 0 else 0.0
    taf = min(params["taf_max"], max(0.01, cents_up(shares * params["taf_per_share"]))) if shares > 0 else 0.0
    return sec, taf


def yrs(rs):
    return (day(rs[-1]["d"]) - day(rs[0]["d"])).days / 365.25 if len(rs) > 1 else 0.0


def annual(rs, key):
    """Return per year on the unit index; only once a full year is on record, since a few weeks annualised mislead."""
    y = yrs(rs)
    return rs[-1][key] ** (1 / y) - 1 if y >= 1 and rs[-1][key] > 0 else None


def xirr(rs, key):
    """Money-weighted return per year: every deposit is money in, today's value is money out. A full year at least."""
    if yrs(rs) < 1:
        return None
    flows, prev = [], 0.0
    for r in rs:
        if r["dep"] - prev > 0.005:
            flows.append((day(r["d"]), -(r["dep"] - prev)))
            prev = r["dep"]
    flows.append((day(rs[-1]["d"]), rs[-1][key]))
    t0 = flows[0][0]
    npv = lambda x: sum(a / (1 + x) ** ((t - t0).days / 365.25) for t, a in flows)
    lo, hi = -0.99, 10.0
    if npv(lo) * npv(hi) > 0:
        return None
    for _ in range(200):
        mid = (lo + hi) / 2
        if npv(lo) * npv(mid) <= 0:
            hi = mid
        else:
            lo = mid
    return (lo + hi) / 2


class Portfolio:
    def __init__(self, key, params):
        self.key, self.p = key, params
        self.cash = 0.0
        self.deposits = 0.0
        self.pos = {}       # id -> dict(shares, cost, lots, opened, closed …)
        self.closed = []    # closed position records
        self.trades = []
        self.totals = dict(fees=0.0, spread=0.0, sec=0.0, taf=0.0, dividends=0.0, interest=0.0)
        self.bench_units = {"SPY": 0.0, "RSP": 0.0}

    # -- trading ---------------------------------------------------------
    def buy(self, d, cid, price, amount, meta, kind, deposit):
        if amount <= 0.005 or not price:
            return
        if deposit:
            self.deposits += amount
            self.cash += amount
        hs = half_spread(self.p, meta.get("market_cap"))
        amount = min(amount, self.cash)
        shares = amount / (price * (1 + hs))
        spread = amount - shares * price
        self.cash -= amount
        self.totals["spread"] += spread
        self.totals["fees"] += spread
        pos = self.pos.get(cid)
        if pos is None:
            pos = self.pos[cid] = dict(id=cid, shares=0.0, cost=0.0, lots=[], opened=str(d), dividends=0.0, fees=0.0)
        pos["shares"] += shares
        pos["cost"] += amount
        pos["fees"] += spread
        pos["lots"].append(dict(date=str(d), kind=kind, amount=round(amount, 2), price=price, shares=round(shares, 6)))
        self.trades.append(dict(date=str(d), side="buy", id=cid, kind=kind, price=price, shares=shares, amount=amount, cost=spread))

    def sell(self, d, cid, price, rule, meta, market=True):
        pos = self.pos.pop(cid, None)
        if pos is None:
            return None
        gross = pos["shares"] * price
        spread = sec = taf = 0.0
        if market and gross > 0:
            spread = gross * half_spread(self.p, meta.get("market_cap"))
            sec, taf = sale_fees(self.p, gross, pos["shares"])
        net = gross - spread - sec - taf
        self.cash += net
        for k, v in (("spread", spread), ("sec", sec), ("taf", taf)):
            self.totals[k] += v
        self.totals["fees"] += spread + sec + taf
        pos["fees"] += spread + sec + taf
        pos.update(exit=dict(date=str(d), price=price, rule=rule, proceeds=round(net, 2)))
        self.closed.append(pos)
        self.trades.append(dict(date=str(d), side="sell", id=cid, kind=rule, price=price, shares=pos["shares"], amount=net, cost=spread + sec + taf))
        return pos

    def value(self, prices, d):
        v = self.cash
        for cid, pos in self.pos.items():
            px = prices(cid, d)
            v += pos["shares"] * (px if px is not None else pos["cost"] / max(pos["shares"], 1e-12))
        return v


def run(events, data, params, as_of):
    """events: verified event dicts in the order things happened (ledger.effective). data: dict with price series.
    params: config/params.json, used only for settings the record doesn't name.
    Returns the build output consumed by the site."""
    as_of = day(as_of)
    # The settings at the start are the first full set on the record; later changes apply from their own dates below.
    first = next((ev["params"] for ev in events if ev["type"] == "config_change" and ev["params"]), {})
    params = {**params, **first}
    companies, decisions, verdicts = {}, {}, {}
    by_day = {}
    for ev in events:
        by_day.setdefault(day(ev["date"]), []).append(ev)

    # A late split counts from its ex-date, ahead of that day's own entries: a buy at that day's close already paid
    # the new price. Its correction entry stays where it is in the record and only says so in the company's history.
    for ev in events:
        if late_split(ev):
            by_day.setdefault(day(ev["ex_date"]), []).insert(0, dict(type="split", date=ev["ex_date"], id=ev["id"], ratio=ev["ratio"]))

    px_series = data["prices"]
    spy, rsp, tbill = data["SPY"], data["RSP"], data["TBILL"]

    def prices(cid, d):
        s = px_series.get(cid)
        return s.at(d) if s else None

    def sale_price(ev, p, d):
        """The price of a sale: the one recorded with it, else that day's close, else (shares that never had a close)
        the average cost, the same stand-in value() uses, so one missing price can't stop every later build."""
        pos = p.pos[ev["id"]]
        px = ev.get("price") if ev.get("price") is not None else prices(ev["id"], d)
        return px if px is not None else pos["cost"] / max(pos["shares"], 1e-12)

    pf = {"random": Portfolio("random", params), "wc": Portfolio("wc", params)}
    rows = {"random": [], "wc": []}
    units = {k: dict(dep=0.0, u=1.0, ub=1.0, ur=1.0, nu=0.0, nub=0.0, nur=0.0) for k in rows}   # unit-value index per portfolio
    history, now, asked = {}, {}, {}
    random_reviews = {}
    reviews = {}
    corporate = {}
    dividends = {}

    def hist(cid, d, text):
        if now.get("corrected"):   # the entry being worked on: its figure was put right later
            text += f" (put right on {now['corrected']})"
        history.setdefault(cid, []).append(dict(date=str(d), event=text))

    def issue_units(p, d, fresh):
        """New money buys units at the value per unit just before it arrives (today's closes, before today's purchase),
        like a fund's price, so new money never moves the return, and each purchase's costs fall on every unit."""
        ut = units[p.key]
        before = {"u": p.value(prices, d), "ub": p.bench_units["SPY"] * (spy.at(d) or 0), "ur": p.bench_units["RSP"] * (rsp.at(d) or 0)}
        for key, val in before.items():
            if ut["n" + key] > 0:
                # a wiped-out portfolio (nothing left, no cash) keeps its -100%: new money buys units at a near-zero
                # price and its gains compound from there, never at the stale price from before the loss
                ut[key] = max(val, 0.0) / ut["n" + key] or 1e-12
            ut["n" + key] += fresh / ut[key]

    def bench_buy(p, d, amount):
        for k, s in (("SPY", spy), ("RSP", rsp)):
            lvl = s.at(d)
            if lvl:
                p.bench_units[k] += amount * (1 - params["benchmark_half_spread"]) / lvl

    # Who is owed a dividend: the shares held at the close before its ex-dividend date. A buy at that day's close
    # comes too late for it; a sale at that day's close still gets it. Kept only for the ex-dates needed.
    ex_dates = {day(e["date"]) for e in events if e["type"] == "dividend"} | {day(e["ex_date"]) for e in events if late_dividend(e)}
    entitled = {}

    def pay_dividend(cid, ex, amount):
        for k, p in pf.items():
            pos, shares = entitled.get(ex, {}).get(k, {}).get(cid, (None, 0.0))
            if pos:
                amt = shares * amount
                p.cash += amt
                pos["dividends"] += amt
                p.totals["dividends"] += amt

    start = min(by_day) if by_day else as_of
    sessions = set(spy.d)
    d = start
    while d <= as_of:
        # 1) interest on yesterday's cash
        rate = bill_yield(tbill.at(d) or 0.0)
        for p in pf.values():
            if p.cash > 0:
                i = p.cash * rate / 100 / 365
                p.cash += i
                p.totals["interest"] += i
        todays = by_day.get(d, [])
        if d in ex_dates:
            entitled[d] = {k: {cid: (pos, pos["shares"]) for cid, pos in p.pos.items()} for k, p in pf.items()}
        # events are processed in log order; buys carry their recorded close
        topups = []
        for ev in todays:
            t, now = ev["type"], ev
            cid = ev.get("id")
            meta = companies.get(cid, {})
            if t == "config_change":
                params = {**params, **ev["params"]}
                for p in pf.values():
                    p.p = params
            elif t == "draw":
                first = cid not in companies
                old = companies.get(cid, {})
                companies[cid] = {k: ev.get(k) for k in ("id", "cik", "ticker", "name", "sector", "exchange", "market_cap")}
                companies[cid]["draws"] = old.get("draws", []) + [dict(date=str(d), seed=ev["seed"])]
                if first:
                    hist(cid, d, "Drawn by chance")
                elif cid in pf["wc"].pos:
                    hist(cid, d, "Drawn by chance again (new Random lot; a review of the Warren–Charlie holding, no new money)")
                else:
                    # M1: not held by Warren–Charlie, so this draw gets a fresh entry review. The earlier verdict and
                    # decision answered the earlier draw; they stay in the history, and the new draw waits for its own.
                    decisions.pop(cid, None)
                    verdicts.pop(cid, None)
                    hist(cid, d, "Drawn by chance again (new Random lot; a fresh Warren–Charlie entry review)")
            elif t == "buy":
                p = pf[ev["portfolio"]]
                kind = ev.get("kind", "entry")
                new_money = kind in ("entry", "redraw")
                fresh = 0.0
                if new_money:
                    # Cash first: a new position is paid from Cash, and fresh money comes in
                    # only for what Cash can't cover. The benchmarks get exactly the fresh money, on the same day.
                    stake = params["stake"]
                    fresh = round(max(0.0, stake - p.cash), 2) if params.get("entry_funding") == "cash_first" else stake
                    if fresh > 0:
                        issue_units(p, d, fresh)
                        p.deposits += fresh
                        p.cash += fresh
                        bench_buy(p, d, fresh)
                    p.buy(d, cid, ev["price"], stake, meta, kind, deposit=False)
                elif kind == "topup" and ev.get("review_seq") is not None:
                    topups.append(ev)   # after the day's sales, whose cash can pay for it
                    continue
                else:
                    p.buy(d, cid, ev["price"], params["stake"], meta, kind, deposit=False)
                paid = "" if not new_money or fresh >= params["stake"] - 0.005 else (
                    ", paid from Cash" if fresh == 0 else f", with {usd(params['stake'] - fresh)} from Cash and {usd(fresh)} of new money")
                hist(cid, d, f"Bought for the {'Random' if p.key == 'random' else 'Warren–Charlie'} Portfolio at {usd(ev['price'])} a share{paid}"
                     + ("" if p.key == "random" else " (the first close after my decision, with the price test run again at that price)"))
            elif t == "ai_verdict":
                verdicts[cid] = ev
                kind = ev.get("kind", "entry")
                again, asked[cid, kind] = asked.get((cid, kind)), True
                hist(cid, d, (("The AI reviewed this holding" if kind == "review" else "The AI's verdict") + (", in a new run of the research" if again else "")
                              + f": {({'pass': 'Keep', 'fail': 'Sell'}.get(ev['result'], ev['result'].capitalize()) if kind == 'review' else ev['result'].capitalize())}"
                              + ". This is advice; my decision is final"))
            elif t == "ai_no_consensus":
                if ev.get("kind", "entry") == "entry":   # no AI verdict stands after a stalemate (section 4d)
                    verdicts.pop(cid, None)
                hist(cid, d, "The two AIs couldn't agree, so no AI verdict was posted")
            elif t == "owner_decision":
                decisions[cid] = ev
                word = "Pass" if ev["decision"] == "pass" else "Fail"
                v = verdicts.get(cid)
                how = ("" if ev.get("accepts_ai") else
                       ". Decided without an AI verdict: " + ev["reason"] if not v else
                       f". I overrode the AI's {v['result'].capitalize()}: " + ev["reason"] if v and v.get("result") != ev["decision"] else
                       ". Same result as the AI, but I see at least one test differently: " + ev["reason"])
                hist(cid, d, f"My decision (final): {word}" + how)
            elif t == "dividend":
                pay_dividend(cid, d, ev["amount"])
                dividends.setdefault(cid, []).append(dict(date=str(d), amount=ev["amount"]))
            elif late_dividend(ev):
                pay_dividend(cid, day(ev["ex_date"]), ev["amount"])
                dividends.setdefault(cid, []).append(dict(date=ev["ex_date"], amount=ev["amount"], recorded=str(d)))
                hist(cid, d, f"A dividend that reached the record late was added to Cash: ${ev['amount']:g} a share, for holders before {ev['ex_date']}")
            elif late_split(ev):
                hist(cid, d, f"A stock split that reached the record late was added: {split_words(ev['ratio'])}, counted from {ev['ex_date']}")
            elif t == "correction" and (ev.get("topic") != "price_check" or ev.get("replaces")):
                hist(cid, d, f"Put right (entry {ev['target_seq']} on the record): {ev['reason']}")
            elif t == "note" and not ev.get("topic"):
                hist(cid, d, f"Note: {ev['text']}")
            elif t == "post_mortem":
                hist(cid, d, f"Post-mortem written. Lesson: {ev['lesson']}")
            elif t == "split":
                for p in pf.values():
                    if cid in p.pos:
                        p.pos[cid]["shares"] *= ev["ratio"]
                hist(cid, d, f"Stock split: {split_words(ev['ratio'])}")
            elif t == "ticker_change":
                companies.setdefault(cid, {})["ticker"] = ev["ticker"]
                hist(cid, d, f"Ticker changed to {ev['ticker']}")
            elif t == "corporate":
                a = ev["action"]
                corporate.setdefault(cid, []).append(ev)
                for p in pf.values():
                    if cid not in p.pos:
                        continue
                    if a in ("cash_takeover", "delisting", "bankruptcy"):
                        price = 0.0 if a == "bankruptcy" else ev.get("price", 0.0)
                        p.sell(d, cid, price, "RW2" if a == "cash_takeover" else "RW4", meta, market=(a == "delisting" and price > 0))
                    elif a == "stock_merger":
                        # Stock part rolls into the acquirer (RW3); a cash part, if any, goes to Cash with no
                        # market fees. The cost is split by value on the effective date (acquirer close new_price).
                        old = p.pos.pop(cid)
                        nid = ev["new_id"]
                        companies.setdefault(nid, {"id": nid, "ticker": ev.get("new_ticker"), "name": ev.get("new_name")})
                        cash = old["shares"] * ev.get("cash_per_share", 0.0)
                        cost = old["cost"]
                        npx = ev.get("new_price") or prices(nid, d)       # the acquirer's close that day
                        stock = old["shares"] * ev["ratio"] * npx if npx else None
                        if cash:
                            p.cash += cash
                            cost = old["cost"] * stock / (stock + cash)
                            p.trades.append(dict(date=str(d), side="sell", id=cid, kind="RW3 cash part", price=ev["cash_per_share"], shares=old["shares"], amount=cash, cost=0.0))
                        # What the holding turned into on the day (cash part + acquirer shares at that close), so its line
                        # shows its real result instead of a -100% loss. The shares carry on as the acquirer holding.
                        rolled = (cash or 0.0) + (stock or 0.0)
                        old.update(exit=dict(date=str(d), price=None, rule="RW3", proceeds=round(rolled, 2) if (cash or stock) else None,
                                             rolled_into=nid))
                        p.closed.append(old)
                        # each purchase keeps its own price, and says which company's shares it bought
                        lots = [{**l, "of": l.get("of") or companies[cid].get("ticker")} for l in old["lots"]]
                        add_shares(p, nid, old["shares"] * ev["ratio"], cost, lots, old["opened"])
                    elif a == "spinoff":
                        # The spin-off is a separate holding. The parent's cost is split by the issuer's
                        # published basis allocation (cost_share, Form 8937); its yearly review counts from
                        # the parent's opening date.
                        nid, par = ev["new_id"], p.pos[cid]
                        companies.setdefault(nid, {"id": nid, "ticker": ev.get("new_ticker"), "name": ev.get("new_name")})
                        moved = par["cost"] * ev["cost_share"]
                        par["cost"] -= moved
                        lots = [dict(date=l["date"], kind="spinoff", amount=round(l["amount"] * ev["cost_share"], 2), price=None, shares=0.0) for l in par["lots"]]
                        add_shares(p, nid, par["shares"] * ev["ratio"], moved, lots, par["opened"])
                hist(cid, d, ev.get("note") or NEWS_WORDS.get(a, a.replace("_", " ").capitalize()))
            elif t == "random_review":
                p = pf["random"]
                random_reviews.setdefault(cid, []).append(dict(date=str(d), result="exit" if ev["result"] == "sell" else "hold",
                                                               seed=ev["seed"], digest=ev["digest"], source=ev.get("source", "")))
                if ev["result"] == "sell" and cid in p.pos:
                    price = sale_price(ev, p, d)
                    random_reviews[cid][-1]["price"] = price
                    p.sell(d, cid, price, "RW1", meta)
                    hist(cid, d, f"Random yearly review: the random draw said Sell. Sold at {usd(price)} a share")
                elif ev["result"] == "sell":   # it left the portfolio some other way first (a takeover entered late, say)
                    hist(cid, d, "Random yearly review: the random draw said Sell, but the shares had already gone")
                else:
                    hist(cid, d, "Random yearly review: the random draw said Hold")
            elif t == "exit":                  # a sale entered on its own rather than through a review
                p = pf[ev["portfolio"]]
                if cid in p.pos:
                    price = sale_price(ev, p, d)
                    p.sell(d, cid, price, ev["rule"], meta)
                    hist(cid, d, f"Sold from the {'Random' if p.key == 'random' else 'Warren–Charlie'} Portfolio at {usd(price)} a share, because {RULE_WORDS.get(ev['rule'], ev['rule'])}")
        # Warren–Charlie reviews: exits first, then top-ups by margin of safety
        revs = [ev for ev in todays if ev["type"] == "review"]
        p = pf["wc"]
        for ev in revs:
            cid, now = ev["id"], ev
            reviews.setdefault(cid, []).append(ev)
            if pending_review(ev):
                # saved from the desk: sold, or topped up, at the first close after it was saved, by the entry the price
                # job writes then (an exit, or a buy with review_seq), never at a close already known when it was saved
                if cid in p.pos:
                    hist(cid, d, f"{REVIEW_WORDS.get(ev['kind'], 'Review')}: " + (
                        "to be sold from the Warren–Charlie Portfolio at the first close after this review, because "
                        f"{RULE_WORDS.get(ev['rule'], ev['rule'])}" if ev["result"] == "exit" else
                        "kept" + (f"; up to {usd(ev['topup_max'])} more is bought at the first close after it if the price "
                                  "test still passes then" if (ev.get("topup_max") or 0) > 0 else "")))
                continue
            if ev["result"] == "exit" and cid in p.pos:
                price = sale_price(ev, p, d)
                p.sell(d, cid, price, ev["rule"], companies.get(cid, {}))
                hist(cid, d, f"{REVIEW_WORDS.get(ev['kind'], 'Review')}: sold from the Warren–Charlie Portfolio at {usd(price)} a share, because {RULE_WORDS.get(ev['rule'], ev['rule'])}")
        for ev in sorted(topups, key=lambda e: -float(e.get("margin_of_safety") or 0)):   # largest margin of safety first
            cid, now = ev["id"], ev
            if cid in p.pos and p.cash > 1:
                amt = min(p.cash, ev["topup_max"])
                p.buy(d, cid, ev["price"], amt, companies.get(cid, {}), "topup", deposit=False)
                hist(cid, d, f"Top-up after the review: {usd(amt)} more bought from Cash at {usd(ev['price'])} a share, the first close "
                             "after the review, with the price test run again at that price")
            elif cid in p.pos:
                hist(cid, d, "Top-up after the review: none, as there was no Cash")
        for ev in sorted([e for e in revs if e["result"] == "hold" and not pending_review(e)], key=lambda e: -float(e.get("margin_of_safety") or 0)):
            cid, now = ev["id"], ev
            if cid in p.pos and ev.get("test7") == "pass" and p.cash > 1:
                price = ev.get("price") or prices(cid, d)
                amt = p.cash if ev.get("topup_max") is None else min(p.cash, ev["topup_max"])
                p.buy(d, cid, price, amt, companies.get(cid, {}), "topup", deposit=False)
                hist(cid, d, f"{REVIEW_WORDS.get(ev['kind'], 'Review')}: kept. It still passes, and so does its price, so {usd(amt)} more was bought from Cash")
            elif cid in p.pos:
                hist(cid, d, f"{REVIEW_WORDS.get(ev['kind'], 'Review')}: kept")
        # 3) record values: every trading day (a day SPY has a close), so the largest fall misses none, and every event day
        #    and the last day, which can fall on a weekend
        if todays or d in sessions or d == as_of:
            for k, p in pf.items():
                if p.deposits <= 0:
                    continue
                v, b, r = p.value(prices, d), p.bench_units["SPY"] * (spy.at(d) or 0), p.bench_units["RSP"] * (rsp.at(d) or 0)
                ut = units[k]
                for key, val in (("u", v), ("ub", b), ("ur", r)):
                    if ut["n" + key] > 0 and val > 0:
                        ut[key] = val / ut["n" + key]
                rows[k].append(dict(d=str(d), v=round(v, 2), cash=round(p.cash, 2), dep=round(p.deposits, 2), b=round(b, 2), r=round(r, 2),
                                    u=round(ut["u"], 6), ub=round(ut["ub"], 6), ur=round(ut["ur"], 6)))
        d += dt.timedelta(days=1)

    out = {}
    for k, p in pf.items():
        rs = rows[k]
        peak, mdd = -1e9, 0.0
        for r in rs:          # the largest fall in value per unit, so new money can't hide a fall
            peak = max(peak, r["u"])
            mdd = min(mdd, r["u"] / peak - 1)
        positions = []
        for pos, open_ in [(x, True) for x in p.pos.values()] + [(x, False) for x in p.closed]:
            c = companies.get(pos["id"], {})
            ex = pos.get("exit")
            end = day(ex["date"]) if ex else as_of
            last = ex["price"] if ex and ex["price"] is not None else prices(pos["id"], end)
            ser = px_series.get(pos["id"])
            priced = (ex["date"] if ex and ex["price"] is not None else ser.date_at(end) if ser else None)
            value = pos["shares"] * (last or 0) if open_ else (ex["proceeds"] or 0)
            first_lot = pos["lots"][0] if pos["lots"] else dict(date=pos["opened"], price=None)
            # the S&P 500 bought with the same dollars on the same days as each lot, so a holding bought more than once is
            # measured against the market from each purchase, not from the first one only
            s1 = spy.at(end)
            lots_in = [(lt["amount"], spy.at(lt["date"])) for lt in pos["lots"] if lt.get("amount")]
            same = sum(a / s0 for a, s0 in lots_in if s0) if s1 and lots_in and all(s0 for _, s0 in lots_in) else None
            put_in = sum(a for a, _ in lots_in)
            positions.append(dict(id=pos["id"], ticker=c.get("ticker"), name=c.get("name"), date=first_lot["date"],
                                  entry=first_lot["price"], avg_cost=round(pos["cost"] / pos["shares"], 4) if pos["shares"] else None,
                                  shares=round(pos["shares"], 6), invested=round(pos["cost"], 2), last=last,
                                  value=round(value, 2), dividends=round(pos["dividends"], 2), fees=round(pos["fees"], 2),
                                  ret=(value + pos["dividends"]) / pos["cost"] - 1 if pos["cost"] else None,
                                  bret=(same * s1 / put_in - 1) if same and put_in else None, lots=pos["lots"], exit=ex, opened=pos["opened"], priced=priced))
        positions.sort(key=lambda x: x["date"])
        last = rs[-1] if rs else dict(v=0, b=0, r=0, dep=0, cash=0)
        out[k] = dict(rows=rs, positions=positions, cash=round(p.cash, 2), deposits=round(p.deposits, 2),
                      value=last["v"], bench=last["b"], bench_rsp=last["r"],
                      ret=last["u"] - 1 if rs else None, bret=last["ub"] - 1 if rs else None, rret=last["ur"] - 1 if rs else None,
                      gain=last["v"] / last["dep"] - 1 if last["dep"] else None,
                      bgain=last["b"] / last["dep"] - 1 if last["dep"] else None,
                      rgain=last["r"] / last["dep"] - 1 if last["dep"] else None,
                      years=yrs(rs), ann=annual(rs, "u"), bann=annual(rs, "ub"), rann=annual(rs, "ur"),
                      xirr=xirr(rs, "v"), bxirr=xirr(rs, "b"), rxirr=xirr(rs, "r"),
                      mdd=mdd, totals={kk: round(v, 2) for kk, v in p.totals.items()},
                      trades=[{**t, "shares": round(t["shares"], 6), "amount": round(t["amount"], 2), "cost": round(t["cost"], 2)} for t in p.trades])
    return dict(portfolios=out, companies=companies, decisions=decisions, verdicts=verdicts, history=history,
                random_reviews=random_reviews, reviews=reviews, corporate=corporate, dividends=dividends)
