// Prices for the site and the owner desk. Display only: nothing here ever writes to the record.
// Tiingo first: one request answers for every ticker at once, so the number of holdings doesn't matter
// (free plan: 50 requests an hour, 1,000 a day, 500 different tickers a month). Finnhub is the backup:
// one request a ticker, 60 a minute, so it covers at most 50.
// Vercel env vars (server only): PRICE_API_KEY (Tiingo, the same key the nightly job has), FINNHUB_API_KEY.
const TIINGO = "https://api.tiingo.com";
export const FINNHUB_MAX = 50, BATCH = 200;

// Tiingo writes share classes with a dash (BRK-B); the site and Finnhub use a dot (BRK.B).
const dash = t => t.replace(/\./g, "-").toUpperCase();

async function tiingo(path, get = fetch) {
  // The key goes in a header, never in the address, so it can't end up in a log.
  const r = await get(TIINGO + path, { headers: { Authorization: "Token " + process.env.PRICE_API_KEY }, signal: AbortSignal.timeout(8000) });
  if (!r.ok) throw Object.assign(new Error("Tiingo said " + r.status), { status: r.status });
  const rows = await r.json();
  if (!Array.isArray(rows)) throw new Error("Tiingo sent no prices");   // a refusal can arrive as {detail: ...} with status 200
  return rows;
}

/** {ticker: {p: price, t: unix seconds}} for as many of the tickers as Tiingo knows. */
export async function tiingoQuotes(tickers, get = fetch) {
  const out = {};
  for (let i = 0; i < tickers.length; i += BATCH) {
    const part = tickers.slice(i, i + BATCH), name = new Map(part.map(t => [dash(t), t]));
    for (const q of await tiingo("/iex/?tickers=" + part.map(t => encodeURIComponent(dash(t))).join(","), get)) {
      const t = name.get(String(q.ticker || "").toUpperCase()), p = Number(q.tngoLast), at = Date.parse(q.timestamp);
      if (t && p > 0 && at) out[t] = { p, t: Math.floor(at / 1000) };
    }
  }
  return out;
}

async function finnhubQuotes(tickers, get = fetch) {
  const out = {};
  await Promise.all(tickers.slice(0, FINNHUB_MAX).map(async t => {
    try {
      const r = await get(`https://finnhub.io/api/v1/quote?symbol=${encodeURIComponent(t)}&token=${process.env.FINNHUB_API_KEY}`, { signal: AbortSignal.timeout(8000) });
      const q = r.ok ? await r.json() : null;
      if (q && q.c) out[t] = { p: q.c, t: q.t };
    } catch {}
  }));
  return out;
}

/** Live quotes: Tiingo for all of them, then Finnhub for whatever is missing (all of it when Tiingo is down). */
export async function quotesFor(tickers, get = fetch) {
  const quotes = {}, used = [];
  if (process.env.PRICE_API_KEY && tickers.length) {
    try { Object.assign(quotes, await tiingoQuotes(tickers, get)); if (Object.keys(quotes).length) used.push("Tiingo"); }
    catch (e) { console.error("live prices:", e.message); }
  }
  const missing = tickers.filter(t => !quotes[t]);
  if (process.env.FINNHUB_API_KEY && missing.length) {
    const more = await finnhubQuotes(missing, get);
    if (Object.keys(more).length) { Object.assign(quotes, more); used.push("Finnhub"); }
  }
  return { quotes, source: used.join(" and ") || null };
}

const say = (code, message) => Object.assign(new Error(message), { code });
const isDate = d => /^\d{4}-\d\d-\d\d$/.test(d) && !Number.isNaN(Date.parse(d)) && new Date(d).toISOString().slice(0, 10) === d;

/** The desk's price look-up for any U.S. ticker: the price now (no date), or the official close on a past date.
 *  On a weekend or holiday it is the last close before that date, and `date` says which day it is from. */
export async function lookup(ticker, date = "", get = fetch, now = new Date()) {
  const t = String(ticker || "").trim().toUpperCase();
  if (!/^[A-Z0-9]{1,6}([.-][A-Z0-9]{1,3})?$/.test(t)) throw say(400, "Type a ticker, for example KO.");
  if (!process.env.PRICE_API_KEY) throw say(503, "PRICE_API_KEY isn't set in Vercel.");
  const today = new Intl.DateTimeFormat("en-CA", { timeZone: "America/New_York" }).format(now);
  if (date && (!isDate(date) || date > today)) throw say(400, "Pick a date up to today.");
  try {
    if (!date) {
      const q = (await tiingoQuotes([t], get))[t];
      if (!q) throw say(404, `No price found for ${t}.`);
      return { ticker: t, price: q.p, at: new Date(q.t * 1000).toISOString(), source: "Tiingo" };
    }
    const from = new Date(Date.parse(date) - 10 * 864e5).toISOString().slice(0, 10);   // the longest market closures are shorter than this
    const rows = await tiingo(`/tiingo/daily/${encodeURIComponent(dash(t))}/prices?startDate=${from}&endDate=${date}`, get);
    const r = rows.filter(x => x.close > 0 && String(x.date).slice(0, 10) <= date).pop();
    if (!r) throw say(404, `${t} has no closing price on or just before that date. It may not have been trading yet.`);
    return { ticker: t, price: r.close, date: String(r.date).slice(0, 10), asked: date, source: "Tiingo" };
  } catch (e) {
    if (e.code >= 400) throw e;
    if (e.status === 404) throw say(404, `Tiingo doesn't know the ticker ${t}.`);
    if (e.status === 429) throw say(503, "The free plan's hourly limit is used up. Try again in an hour.");
    throw say(502, "The price source didn't answer. Try again in a minute.");
  }
}
