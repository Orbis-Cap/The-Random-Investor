// Vercel function: live quotes for every ticker currently held (display only, never in the record).
// The keys stay on the server; see _prices.js for the sources and their limits.
// An answer is kept for 10 minutes, here and in Vercel's CDN, so the price source sees a handful of requests an hour
// however many people have the site open. While the market is closed the page shows the last official close, so
// nothing is asked then (the nightly job needs the same hourly allowance).
import { readFile } from "node:fs/promises";
import path from "node:path";
import { config, quotesFor, usable } from "./_prices.js";

const KEEP = 600;                 // seconds
const kept = new Map();           // what this copy of the function fetched: {tickers asked: {at, body}}

/** NYSE hours, the same test as marketState() in site/js/app.js. Holidays pass: the quotes are then old and the page ignores them. */
export function marketOpen(now = new Date()) {
  const p = Object.fromEntries(new Intl.DateTimeFormat("en-US", { timeZone: "America/New_York", weekday: "short", hour: "numeric", minute: "numeric", hourCycle: "h23" })
    .formatToParts(now).map(x => [x.type, x.value]));
  const mins = +p.hour * 60 + +p.minute;
  return !["Sat", "Sun"].includes(p.weekday) && mins >= 570 && mins < 960;
}

export default async function handler(req, res) {
  const cache = s => res.setHeader("Cache-Control", `public, s-maxage=${s}, stale-while-revalidate=${s < 300 ? 30 : 300}`);
  cache(60);
  const cfg = await config();
  if (!usable(cfg).length) return res.status(200).json({ asOf: null, source: "not configured", quotes: {} });
  let tickers = [];
  try {
    const site = JSON.parse(await readFile(path.join(process.cwd(), "site", "data", "site.json"), "utf8"));
    for (const pf of Object.values(site.portfolios)) for (const p of pf.positions) if (!p.exit && p.ticker) tickers.push(p.ticker);
    if (site.meta.sample) tickers = []; // sample companies are fictional
  } catch { tickers = []; }
  // ?symbols=SPY,RSP  (up to 5, for checking the feed by hand). Only the benchmarks and tickers the site
  // already shows, so the endpoint can't be used as an open price relay (quota and data licence).
  const byHand = Boolean(req.query?.symbols);
  if (byHand) {
    const allowed = new Set(["SPY", "RSP", ...tickers]);
    tickers = String(req.query.symbols).toUpperCase().split(",").map(x => x.trim()).filter(x => allowed.has(x)).slice(0, 5);
  } else if (!marketOpen()) return res.status(200).json({ asOf: null, source: "market closed", quotes: {} });
  tickers = [...new Set(tickers)].sort();
  const key = tickers.join(), now = Date.now();
  let got = kept.get(key);
  if (!got || now - got.at >= KEEP * 1000) {
    const { quotes, source } = await quotesFor(tickers, { cfg });
    got = { at: now, body: { asOf: new Date(now).toISOString(), source: source ? source + " (display only)" : "no answer", quotes } };
    if (kept.size > 50) kept.clear();
    if (source) kept.set(key, got);                 // a failed answer isn't kept: the next visitor, a minute later, tries again
    else return res.status(200).json(got.body);
  }
  cache(Math.max(30, KEEP - Math.floor((now - got.at) / 1000)));
  res.status(200).json(got.body);
}
