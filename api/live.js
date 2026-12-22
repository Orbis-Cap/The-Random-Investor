// Vercel function: live quotes for the tickers currently held (display only).
// The Finnhub key stays on the server (Vercel env var FINNHUB_API_KEY).
// The CDN caches each answer for 10 minutes, so Finnhub sees at most a few calls an hour.
import { readFile } from "node:fs/promises";
import path from "node:path";

export default async function handler(req, res) {
  const key = process.env.FINNHUB_API_KEY;
  res.setHeader("Cache-Control", "public, s-maxage=600, stale-while-revalidate=300");
  if (!key) return res.status(200).json({ asOf: null, source: "not configured", quotes: {} });
  let tickers = [];
  try {
    const site = JSON.parse(await readFile(path.join(process.cwd(), "site", "data", "site.json"), "utf8"));
    for (const pf of Object.values(site.portfolios)) for (const p of pf.positions) if (!p.exit && p.ticker) tickers.push(p.ticker);
    if (site.meta.sample) tickers = []; // sample companies are fictional
  } catch { tickers = []; }
  // ?symbols=SPY,RSP  (up to 5, for checking the feed by hand). Only the benchmarks and tickers the site
  // already shows, so the endpoint can't be used as an open Finnhub relay (quota and data licence).
  const allowed = new Set(["SPY", "RSP", ...tickers]);
  const ask = String(req.query?.symbols || "").toUpperCase().split(",").map(x => x.trim()).filter(x => /^[A-Z.]{1,6}$/.test(x) && allowed.has(x)).slice(0, 5);
  if (req.query?.symbols) tickers = ask;
  tickers = [...new Set(tickers)].slice(0, 50); // free tier: 60 calls a minute
  const quotes = {};
  await Promise.all(tickers.map(async t => {
    try {
      const r = await fetch(`https://finnhub.io/api/v1/quote?symbol=${encodeURIComponent(t)}&token=${key}`);
      const q = r.ok ? await r.json() : null;
      if (q && q.c) quotes[t] = { p: q.c, t: q.t };
    } catch {}
  }));
  res.status(200).json({ asOf: new Date().toISOString(), source: "Finnhub (display only)", quotes });
}
