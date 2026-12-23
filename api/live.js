// Vercel function: live quotes for every ticker currently held (display only, never in the record).
// The keys stay on the server; see _prices.js for the sources and their limits.
// An answer is kept for 5 minutes, here and in Vercel's CDN, so the price source sees a handful of requests an hour
// however many people have the site open. Shares trade 23 hours a day, five days a week. Outside the main session only the
// sources that carry those trades are asked (see _prices.js), so the nightly job keeps Tiingo's hourly allowance; while the
// market is closed the last trades can't change, so an answer is kept longer.
import { readFile } from "node:fs/promises";
import path from "node:path";
import "../site/js/hours.js";   // sets TRI_HOURS, the hours the page uses too
import { config, quotesFor, splitsSince, usable } from "./_prices.js";

const FAR = Math.log(1.15);   // a newest price this far from the record's close is checked for a split (5-for-4 is 20%)

const KEEP = 300, KEEP_CLOSED = 900;   // seconds
const kept = new Map();           // what this copy of the function fetched: {tickers asked: {at, body}}

export default async function handler(req, res) {
  const cache = s => res.setHeader("Cache-Control", `public, s-maxage=${s}, stale-while-revalidate=${s < 300 ? 30 : 300}`);
  cache(60);
  const cfg = await config();
  if (!usable(cfg).length) return res.status(200).json({ asOf: null, source: "not configured", quotes: {} });
  let tickers = [];
  const closes = {};   // ticker -> the record's last close and its date
  try {
    const site = JSON.parse(await readFile(path.join(process.cwd(), "site", "data", "site.json"), "utf8"));
    for (const pf of Object.values(site.portfolios)) for (const p of pf.positions) if (!p.exit && p.ticker) {
      tickers.push(p.ticker);
      if (p.last > 0 && p.priced) closes[p.ticker] = { last: p.last, date: p.priced };
    }
    if (site.meta.sample) tickers = []; // sample companies are fictional
    if (tickers.length) tickers.push("SPY", "RSP");   // the two index funds, so the page compares both sides at the same time
  } catch { tickers = []; }
  // ?symbols=SPY,RSP  (up to 5, for checking the feed by hand). Only the benchmarks and tickers the site
  // already shows, so the endpoint can't be used as an open price relay (quota and data licence).
  const byHand = Boolean(req.query?.symbols);
  if (byHand) {
    const allowed = new Set(["SPY", "RSP", ...tickers]);
    tickers = String(req.query.symbols).toUpperCase().split(",").map(x => x.trim()).filter(x => allowed.has(x)).slice(0, 5);
  }
  tickers = [...new Set(tickers)].sort();
  const now = Date.now(), { open, main } = globalThis.TRI_HOURS.session(now), keep = open ? KEEP : KEEP_CLOSED;
  const key = tickers.join() + (main ? "" : "|extended");   // so the first answer of a session never comes from the one before
  let got = kept.get(key);
  if (!got || now - got.at >= keep * 1000) {
    const { quotes, source } = await quotesFor(tickers, { cfg, main });
    // a holding far from its close may have split this morning, before the nightly update records it
    const far = Object.fromEntries(Object.entries(closes).filter(([t, c]) => quotes[t]?.p > 0 && Math.abs(Math.log(quotes[t].p / c.last)) > FAR));
    const { splits, checked } = Object.keys(far).length ? await splitsSince(far).catch(() => ({ splits: {}, checked: [] })) : { splits: {}, checked: [] };
    got = { at: now, body: { asOf: new Date(now).toISOString(), source: source ? source + " (display only)" : "no answer", quotes, splits, checked } };
    if (kept.size > 50) kept.clear();
    if (source) kept.set(key, got);                 // a failed answer isn't kept: the next visitor, a minute later, tries again
    else return res.status(200).json(got.body);
  }
  cache(Math.max(30, keep - Math.floor((now - got.at) / 1000)));
  res.status(200).json(got.body);
}
