// Asks each live price source on its own for every ticker held, and prints how many it has and how old they are.
// Read-only; used by the "Price sources check" workflow. Run it while the U.S. market is open to see real delays.
import { readFile } from "node:fs/promises";
import { config, quotesFor, usable } from "../api/_prices.js";

const site = JSON.parse(await readFile("site/data/site.json", "utf8")), cfg = await config();
const tickers = [...new Set(Object.values(site.portfolios).flatMap(p => p.positions.filter(x => !x.exit).map(x => x.ticker)))].sort();
for (const n of cfg.live) {
  if (!usable({ live: [n] }, true).length) { console.log(`${n}: no key yet`); continue; }
  const now = Date.now(), { quotes } = await quotesFor(tickers, { cfg: { live: [n] }, forOwner: true });
  const ages = Object.values(quotes).map(q => (now / 1000 - q.t) / 60).sort((a, b) => a - b), at = f => ages.length ? ages[Math.floor((ages.length - 1) * f)].toFixed(1) : "-";
  console.log(`${n} (${cfg.signed_off.includes(n) ? "may show on the site" : "desk only"}): ${ages.length} of ${tickers.length} tickers, minutes old: newest ${at(0)}, middle ${at(0.5)}, oldest ${at(1)}`);
}
