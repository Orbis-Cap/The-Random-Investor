// Prices for the site and the owner desk. Display only: nothing here ever writes to the record.
// Live quotes come from a chain of sources: the first is asked for every ticker, and each next one only for what is
// still missing. In the main session a trade from an earlier day counts as missing (Tiingo's real-time feed is one
// exchange, where a small company may not have traded today); it is kept only if no source has a newer one. The order, and which sources the owner has permission to show in public, are in
// config/price-sources.json. A source without its key, or not signed off, is passed over on the public site; the desk's
// look-up is only for the owner's own eyes, so there every source with a key is used.
// Outside the main session (9:30 to 16:00 New York time) Tiingo, Finnhub and Twelve Data only repeat the official close.
// Alpaca and Yahoo carry the early, late and overnight trades, each with gaps, so both are asked and the newest trade wins.
// Free plans: Tiingo 50 requests an hour, 1,000 a day, 500 different tickers a month, any number of tickers a request.
//   Alpaca 200 a minute, 100 tickers a request here. Yahoo publishes no limit and isn't an official service.
//   Finnhub 60 a minute, one ticker each. Twelve Data 8 tickers a minute, 800 a day.
// Vercel env vars (server only): TIINGO_API_KEY (the same key the nightly job has; the old name
//   PRICE_API_KEY still works), ALPACA_KEY_ID,
//   ALPACA_SECRET_KEY, FINNHUB_API_KEY, TWELVE_DATA_API_KEY, MASSIVE_API_KEY (past dates only).
import { readFile } from "node:fs/promises";
import path from "node:path";
import "../site/js/hours.js";   // sets TRI_HOURS, the market's hours, for this file and the page alike

const OLD_NAME = { TIINGO_API_KEY: "PRICE_API_KEY" };
const env = k => (process.env[k] || process.env[OLD_NAME[k]] || "").trim();
const dash = t => t.replace(/\./g, "-").toUpperCase();   // Tiingo and Yahoo write BRK-B; the site and the others BRK.B
const chunks = (a, n) => Array.from({ length: Math.ceil(a.length / n) }, (_, i) => a.slice(i * n, i * n + n));
const nyDay = ms => new Intl.DateTimeFormat("en-CA", { timeZone: "America/New_York" }).format(new Date(ms));
const plus = (d, n) => new Date(Date.parse(d) + n * 864e5).toISOString().slice(0, 10);

async function ask(get, url, headers = {}) {
  const r = await get(url, { headers, signal: AbortSignal.timeout(8000) });
  if (!r.ok) throw Object.assign(new Error("status " + r.status), { status: r.status });
  return r.json();
}
/** Several requests at once; one that fails loses only its own tickers, and if all fail the source counts as down. */
async function each(parts, fn) {
  const done = await Promise.allSettled(parts.map(fn));
  if (done.length && done.every(x => x.status === "rejected")) throw done[0].reason;
}

// ---------------------------------------------------------------- live: each fills out[ticker] = {p: price, t: unix seconds}
const tiingoHead = () => ({ Authorization: "Token " + env("TIINGO_API_KEY") });   // in a header, so the key can't end up in a log
async function tiingoLive(tickers, out, get) {
  await each(chunks(tickers, 200), async part => {
    const name = new Map(part.map(t => [dash(t), t]));
    const rows = await ask(get, "https://api.tiingo.com/iex/?tickers=" + part.map(t => encodeURIComponent(dash(t))).join(","), tiingoHead());
    if (!Array.isArray(rows)) throw new Error("no prices in the answer");        // a refusal can arrive as {detail: ...} with status 200
    for (const q of rows) {
      const t = name.get(String(q.ticker || "").toUpperCase()), p = Number(q.tngoLast), at = Date.parse(q.timestamp);
      if (t && p > 0 && at) out[t] = { p, t: Math.floor(at / 1000) };
    }
  });
}
async function alpacaLive(tickers, out, get, now, main) {
  const head = { "APCA-API-KEY-ID": env("ALPACA_KEY_ID"), "APCA-API-SECRET-KEY": env("ALPACA_SECRET_KEY") };
  // Free in real time: one exchange (IEX), where a small company may not have traded today. Its last trade there can be
  // days old, which counts as no answer. What is missing is then read from the whole market, 15 minutes late.
  const feed = (name, want) => each(chunks(want, 100), async part => {
    const { trades = {} } = await ask(get, `https://data.alpaca.markets/v2/stocks/trades/latest?feed=${name}&symbols=` + part.map(encodeURIComponent).join(","), head);
    for (const t of part) { const at = Date.parse(trades[t]?.t); if (trades[t]?.p > 0 && at && (main ? nyDay(at) === nyDay(now) : at / 1000 > (out[t]?.t || 0))) out[t] = { p: trades[t].p, t: Math.floor(at / 1000) }; }
  });
  if (!main) {   // overnight: their own night market; delayed_sip: every exchange, 15 minutes late; iex: one exchange, in real time
    let down = 0;
    for (const name of ["iex", "delayed_sip", "overnight"]) try { await feed(name, tickers); } catch (e) { if (++down === 3) throw e; }
    return;
  }
  let failed;
  try { await feed("iex", tickers); } catch (e) { failed = e; }
  const left = tickers.filter(t => !out[t]);
  if (left.length) try { await feed("delayed_sip", left); } catch (e) { throw failed || e; }
}
const BROWSER = { "User-Agent": "Mozilla/5.0" };
async function yahooLive(tickers, out, get, now, main) {
  await each(chunks(tickers, 20), async part => {
    const name = new Map(part.map(t => [dash(t), t]));
    const j = await ask(get, "https://query1.finance.yahoo.com/v7/finance/spark?" + (main ? "range=1d&interval=1d" : "range=2d&interval=1m&includePrePost=true") + "&symbols=" + part.map(t => encodeURIComponent(dash(t))).join(","), BROWSER);
    for (const r of j?.spark?.result || []) {
      const t = name.get(String(r.symbol || "").toUpperCase()), x = r.response?.[0], m = x?.meta;
      if (t && m?.regularMarketPrice > 0 && m.regularMarketTime) out[t] = { p: m.regularMarketPrice, t: m.regularMarketTime };
      if (main || !t) continue;
      const c = x?.indicators?.quote?.[0]?.close || [], at = x?.timestamp || [];
      let i = c.length - 1;
      while (i >= 0 && !(c[i] > 0)) i--;
      if (i >= 0 && at[i] > (out[t]?.t || 0)) out[t] = { p: c[i], t: at[i] };
    }
  });
}
async function finnhubLive(tickers, out, get) {
  await each(tickers.slice(0, 50), async t => {
    const q = await ask(get, `https://finnhub.io/api/v1/quote?symbol=${encodeURIComponent(t)}&token=${env("FINNHUB_API_KEY")}`);
    if (q?.c > 0) out[t] = { p: q.c, t: q.t };
  });
}
async function twelveLive(tickers, out, get) {
  const part = tickers.slice(0, 8);
  const j = await ask(get, "https://api.twelvedata.com/quote?symbol=" + part.map(encodeURIComponent).join(","), { Authorization: "apikey " + env("TWELVE_DATA_API_KEY") });
  for (const t of part) { const q = part.length > 1 ? j?.[t] : j, p = Number(q?.close), at = q?.last_quote_at || q?.timestamp; if (p > 0 && at) out[t] = { p, t: at }; }
}

const LIVE = {
  tiingo: { label: "Tiingo", keys: ["TIINGO_API_KEY"], run: tiingoLive },
  alpaca: { label: "Alpaca", extended: true, keys: ["ALPACA_KEY_ID", "ALPACA_SECRET_KEY"], run: alpacaLive },
  yahoo: { label: "Yahoo Finance", extended: true, keys: [], run: yahooLive },
  finnhub: { label: "Finnhub", keys: ["FINNHUB_API_KEY"], run: finnhubLive },
  twelvedata: { label: "Twelve Data", keys: ["TWELVE_DATA_API_KEY"], run: twelveLive }
};

export async function config() {
  try { return JSON.parse(await readFile(path.join(process.cwd(), "config", "price-sources.json"), "utf8")); }
  catch { return { live: ["tiingo", "finnhub"], history: ["tiingo"], signed_off: ["tiingo", "finnhub"] }; }
}
/** The live sources that can be asked, best first. forOwner: on the desk, where nothing is shown in public. */
export function usable(cfg, forOwner = false) {
  return (cfg.live || []).filter(n => LIVE[n] && LIVE[n].keys.every(env) && (forOwner || (cfg.signed_off || []).includes(n)));
}

/** {quotes: {ticker: {p, t}}, source} from the chain. main: is the main session on? If not, the newest trade among the
 *  sources that carry the other hours comes first, and the rest of the chain only fills what they lack. */
export async function quotesFor(tickers, { get = fetch, cfg, forOwner = false, now = Date.now(), main = globalThis.TRI_HOURS.session(+now).main } = {}) {
  const quotes = {}, used = [], chain = usable(cfg || await config(), forOwner);
  const wide = main ? [] : chain.filter(n => LIVE[n].extended);
  const got = await Promise.all(wide.map(async n => {
    const out = {};
    try { await LIVE[n].run(tickers, out, get, now, false); }
    catch (e) { console.error(`live prices: ${LIVE[n].label} has no answer (${e.status || e.name})`); }
    return [n, out];
  }));
  for (const [n, out] of got) for (const t of Object.keys(out)) if (!(quotes[t]?.t >= out[t].t)) quotes[t] = { ...out[t], from: n };
  for (const n of wide) if (Object.values(quotes).some(q => q.from === n)) used.push(LIVE[n].label);
  for (const q of Object.values(quotes)) delete q.from;
  const done = t => quotes[t] && (!main || nyDay(quotes[t].t * 1000) === nyDay(now));
  for (const n of chain.filter(n => !wide.includes(n))) {
    const missing = tickers.filter(t => !done(t)), out = {};
    if (!missing.length) break;
    try { await LIVE[n].run(missing, out, get, now, true); }
    catch (e) { console.error(`live prices: ${LIVE[n].label} has no answer (${e.status || e.name})`); }   // never the address: it can hold a key
    const newer = Object.keys(out).filter(t => !(quotes[t]?.t >= out[t].t));
    for (const t of newer) quotes[t] = out[t];
    if (newer.length) used.push(LIVE[n].label);
  }
  return { quotes, source: used.join(", ") || null };
}

// ---------------------------------------------------------------- one ticker's raw closes, [[day, close]], oldest first
const PAST = {
  async tiingo(t, a, b, get) {
    const rows = await ask(get, `https://api.tiingo.com/tiingo/daily/${encodeURIComponent(dash(t))}/prices?startDate=${a}&endDate=${b}`, tiingoHead());
    return rows.map(r => [r.date.slice(0, 10), r.close]);
  },
  async alpaca(t, a, b, get) {
    const j = await ask(get, `https://data.alpaca.markets/v2/stocks/bars?symbols=${encodeURIComponent(t)}&timeframe=1Day&adjustment=raw&start=${a}&end=${b}`, { "APCA-API-KEY-ID": env("ALPACA_KEY_ID"), "APCA-API-SECRET-KEY": env("ALPACA_SECRET_KEY") });
    return (j.bars?.[t] || []).map(r => [r.t.slice(0, 10), r.c]);
  },
  async massive(t, a, b, get) {
    const j = await ask(get, `https://api.massive.com/v2/aggs/ticker/${encodeURIComponent(t)}/range/1/day/${a}/${b}?adjusted=false`, { Authorization: "Bearer " + env("MASSIVE_API_KEY") });
    return (j.results || []).map(r => [new Date(r.t).toISOString().slice(0, 10), r.c]);
  },
  async yahoo(t, a, b, get) {   // adjusted for every later split, so it is read up to now and those splits are undone
    const j = await ask(get, `https://query1.finance.yahoo.com/v8/finance/chart/${encodeURIComponent(dash(t))}?period1=${Date.parse(a) / 1000}&period2=${Math.floor(Date.now() / 1000)}&interval=1d&events=split`, BROWSER);
    const r = j.chart.result[0], day = s => new Date((s + (r.meta.gmtoffset || -18000)) * 1000).toISOString().slice(0, 10);
    const splits = Object.values(r.events?.splits || {}).filter(s => s.denominator).map(s => [day(s.date), s.numerator / s.denominator]);
    return (r.timestamp || []).map((s, i) => [day(s), r.indicators.quote[0].close[i]]).filter(([d, c]) => c && d <= b)
      .map(([d, c]) => [d, +splits.reduce((v, [sd, f]) => sd > d ? v * f : v, c).toPrecision(6)]);
  },
  async twelvedata(t, a, b, get) {
    const j = await ask(get, `https://api.twelvedata.com/time_series?symbol=${encodeURIComponent(t)}&interval=1day&adjust=none&start_date=${a}&end_date=${plus(b, 1)}`, { Authorization: "apikey " + env("TWELVE_DATA_API_KEY") });
    return (j.values || []).map(v => [v.datetime.slice(0, 10), Number(v.close)]).reverse();
  }
};
const PAST_KEYS = { ...Object.fromEntries(Object.entries(LIVE).map(([n, s]) => [n, s.keys])), massive: ["MASSIVE_API_KEY"] };
const PAST_LABEL = { ...Object.fromEntries(Object.entries(LIVE).map(([n, s]) => [n, s.label])), massive: "Massive" };

const say = (code, message) => Object.assign(new Error(message), { code });
const isDate = d => /^\d{4}-\d\d-\d\d$/.test(d) && !Number.isNaN(Date.parse(d)) && new Date(d).toISOString().slice(0, 10) === d;

/** The desk's price look-up for any U.S. ticker: the price now (no date), or the official close on a past date.
 *  On a weekend or holiday it is the last close before that date, and `date` says which day it is from. */
/** Splits that took effect after the record's close, for the holdings whose newest price is far from that close
 *  ({ticker: last close on the record, with its date}). Yahoo lists a split on its ex-date, the morning it starts:
 *  {splits: {ticker: {ratio, date}}, checked: [tickers whose answer came back]}. A ticker that is not in `checked`
 *  could not be looked at, so the page holds it at its close; one checked with no split moved for real. */
export async function splitsSince(closes, { get = fetch } = {}) {
  const splits = {}, checked = [];
  await Promise.allSettled(Object.entries(closes).slice(0, 20).map(async ([t, { date }]) => {
    const j = await ask(get, `https://query1.finance.yahoo.com/v8/finance/chart/${encodeURIComponent(dash(t))}?range=1mo&interval=1d&events=split`, BROWSER);
    const r = j?.chart?.result?.[0];
    if (!r) return;
    const day = s => new Date((s + (r.meta?.gmtoffset ?? -18000)) * 1000).toISOString().slice(0, 10);
    let ratio = 1, at = null;
    for (const x of Object.values(r.events?.splits || {})) {
      if (x.numerator > 0 && x.denominator > 0 && day(x.date) > date) { ratio *= x.numerator / x.denominator; at = day(x.date); }
    }
    if (ratio !== 1) splits[t] = { ratio, date: at };
    checked.push(t);
  }));
  return { splits, checked: checked.sort() };
}

export async function lookup(ticker, date = "", { get = fetch, cfg, now = new Date() } = {}) {
  const t = String(ticker || "").trim().toUpperCase().replace("-", ".");
  if (!/^[A-Z0-9]{1,6}(\.[A-Z0-9]{1,3})?$/.test(t)) throw say(400, "Type a ticker, for example KO.");
  if (date && (!isDate(date) || date > nyDay(now))) throw say(400, "Pick a date up to today.");
  cfg = cfg || await config();
  if (!date) {
    const { quotes, source } = await quotesFor([t], { get, cfg, forOwner: true, now });
    if (!quotes[t]) throw say(404, `No source has a price for ${t}. Check the ticker, or try again in a minute.`);
    return { ticker: t, price: quotes[t].p, at: new Date(quotes[t].t * 1000).toISOString(), source };
  }
  let empty = false;
  for (const n of (cfg.history || []).filter(n => PAST[n] && PAST_KEYS[n].every(env))) {
    try {
      const rows = (await PAST[n](t, plus(date, -10), date, get)).filter(([d, c]) => c > 0 && d <= date);   // 10 days back: longer than any market closure
      if (rows.length) { const [d, c] = rows[rows.length - 1]; return { ticker: t, price: c, date: d, asked: date, source: PAST_LABEL[n] }; }
      empty = true;
    } catch (e) { empty ||= e.status === 404; console.error(`price look-up: ${PAST_LABEL[n]} has no answer (${e.status || e.name})`); }
  }
  throw empty ? say(404, `No source has a close for ${t} on or just before that date. Check the ticker, or it may not have been trading yet.`)
    : say(502, "None of the price sources answered. Try again in a minute.");
}
