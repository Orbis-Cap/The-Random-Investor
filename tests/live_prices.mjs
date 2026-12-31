// Live quotes and the desk's price look-up: Tiingo in one request, Finnhub for what is missing. Run: node tests/live_prices.mjs
import assert from "node:assert/strict";
import { quotesFor, lookup, usable, splitsSince } from "../api/_prices.js";
import live from "../api/live.js";
import { cpSync, mkdirSync, mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";

process.env.TIINGO_API_KEY = "tiingo-key"; process.env.FINNHUB_API_KEY = "finnhub-key";
const names = Array.from({ length: 450 }, (_, i) => "T" + String.fromCharCode(65 + i % 26, 65 + Math.floor(i / 26))).concat("BRK.B");
const res = (status, body) => ({ ok: status < 300, status, json: async () => body });
const asked = [];
let refuse = false, unknown = new Set();
const net = async (url, opt = {}) => {
  asked.push(url);
  if (url.startsWith("https://finnhub.io")) return res(200, { c: 7, t: 1797890000 });
  assert.equal(opt.headers.Authorization, "Token tiingo-key"); assert.ok(!url.includes("tiingo-key"));
  if (refuse) return res(200, { detail: "Please upgrade" });
  return res(200, new URL(url).searchParams.get("tickers").split(",").filter(t => !unknown.has(t)).map(t => ({ ticker: t.toLowerCase(), tngoLast: 12.5, timestamp: "2026-12-22T15:00:00+00:00" })));
};

// every holding, in a few requests, class shares included
const noon = Date.parse("2026-12-22T17:00:00Z");
const cfg = { live: ["tiingo", "finnhub"], history: ["tiingo"], signed_off: ["tiingo", "finnhub"] };
let r = await quotesFor(names, { get: net, cfg, now: noon });
assert.equal(Object.keys(r.quotes).length, 451); assert.equal(asked.length, 3); assert.equal(r.source, "Tiingo");
assert.deepEqual(r.quotes["BRK.B"], { p: 12.5, t: 1797951600 });
// what Tiingo leaves out comes from Finnhub
unknown = new Set([names[0], "BRK-B"]); asked.length = 0;
r = await quotesFor(names, { get: net, cfg, now: noon });
assert.equal(r.quotes["BRK.B"].p, 7); assert.equal(asked.length, 5); assert.equal(r.source, "Tiingo, Finnhub");
// Tiingo refuses: Finnhub alone, never more than 50 requests
refuse = true; asked.length = 0; console.error = () => {};
r = await quotesFor(names, { get: net, cfg, now: noon });
assert.equal(Object.keys(r.quotes).length, 50); assert.equal(asked.filter(u => u.includes("finnhub")).length, 50);
refuse = false; unknown = new Set();

// the endpoint: kept for 5 minutes, longer while the market is closed; only tickers the site shows
const RealDate = Date; let clock;
globalThis.Date = class extends RealDate { constructor(...a) { super(...(a.length ? a : [clock])); } static now() { return clock; } };
globalThis.fetch = net;
const call = async (query = {}) => { const o = { h: {} }; await live({ query }, { setHeader: (k, v) => { o.h[k] = v; }, status: () => ({ json: b => { o.body = b; } }) }); return o; };
// a made-up site with 60 holdings, so the check doesn't depend on how many the record has today
const home = process.cwd(), made = mkdtempSync(path.join(tmpdir(), "live-"));
cpSync("config", path.join(made, "config"), { recursive: true }); mkdirSync(path.join(made, "site", "data"), { recursive: true });
writeFileSync(path.join(made, "site", "data", "site.json"), JSON.stringify({ meta: {}, portfolios: { random: { positions: names.slice(0, 60).map(ticker => ({ ticker })) } } }));
process.chdir(made);
clock = RealDate.parse("2026-12-22T15:00:00Z"); asked.length = 0;
let a = await call(); const first = asked.length;
assert.ok(Object.keys(a.body.quotes).length > 50, "past the old limit of 50"); assert.ok(first <= 2);
assert.ok(a.body.quotes.SPY && a.body.quotes.RSP, "the index funds come with the holdings, so both sides can be compared at the same time");
clock += 150e3; a = await call(); assert.equal(asked.length, first); assert.match(a.h["Cache-Control"], /s-maxage=150,/);
clock += 151e3; await call(); assert.equal(asked.length, 2 * first);
a = await call({ symbols: "SPY,ZZZZQ" }); assert.deepEqual(Object.keys(a.body.quotes), ["SPY"]);
const tiingo = () => asked.filter(u => u.includes("tiingo")).length;
clock = RealDate.parse("2026-12-27T22:00:00Z"); asked.length = 0;      // a Sunday: the last trades, kept for 15 minutes
a = await call(); assert.ok(Object.keys(a.body.quotes).length); assert.match(a.h["Cache-Control"], /s-maxage=900,/);
const once = asked.length; clock += 600e3; await call(); assert.equal(asked.length, once);
assert.ok(tiingo() <= 1);
a = await call({ symbols: "SPY" }); assert.ok(a.body.quotes.SPY.p);         // the by-hand check answers at any hour
globalThis.Date = RealDate; process.chdir(home);

// the key's old name still works, and the new one wins (both names cleared first: the rehearsal runs with the real keys set)
delete process.env.TIINGO_API_KEY; delete process.env.PRICE_API_KEY; assert.deepEqual(usable({ ...cfg, live: ["tiingo"] }), []);
process.env.PRICE_API_KEY = "tiingo-key"; assert.deepEqual(usable({ ...cfg, live: ["tiingo"] }), ["tiingo"]);
process.env.TIINGO_API_KEY = "tiingo-key"; process.env.PRICE_API_KEY = "old";
await quotesFor(["KO"], { get: net, cfg });   // net checks the key it is sent

// ---------- the whole chain, each source switched off in turn. Answers have the shape each service really sends.
Object.assign(process.env, { ALPACA_KEY_ID: "ak", ALPACA_SECRET_KEY: "as", TWELVE_DATA_API_KEY: "tk", MASSIVE_API_KEY: "mk" });
const all = { live: ["tiingo", "alpaca", "finnhub", "twelvedata", "yahoo"], history: ["tiingo", "alpaca", "massive", "fmp", "alphavantage", "twelvedata", "yahoo"],
  signed_off: ["tiingo", "alpaca", "yahoo", "finnhub", "twelvedata"] };
const now = new Date("2026-12-22T15:00:00Z"), sec = now / 1000 - 60, iso = new Date(sec * 1000).toISOString();
const HOST = { tiingo: "api.tiingo.com", alpaca: "data.alpaca.markets", yahoo: "query1.finance.yahoo.com", finnhub: "finnhub.io", twelvedata: "api.twelvedata.com", massive: "api.massive.com" };
const PRICE = { tiingo: 1, alpaca: 2, yahoo: 3, finnhub: 4, twelvedata: 5, massive: 6 };
let off = new Set(), delayed = false;
const world = async url => {
  const u = new URL(url), n = Object.keys(HOST).find(k => HOST[k] === u.host), s = (u.searchParams.get("tickers") || u.searchParams.get("symbols") || u.searchParams.get("symbol") || "").split(","), p = PRICE[n];
  if (off.has(n)) return res(503, {});
  const past = u.pathname.includes("/daily/") || u.pathname.includes("/bars") || u.pathname.includes("/aggs/") || u.pathname.includes("/chart/") || u.pathname.includes("time_series");
  const d1 = "2026-12-17", d2 = "2026-12-18";
  if (n === "tiingo") return res(200, past ? [d1, d2].map(d => ({ date: d + "T00:00:00.000Z", close: p })) : s.map(t => ({ ticker: t.toLowerCase(), tngoLast: p, timestamp: iso })));
  if (n === "alpaca") return res(200, past ? { bars: { [s[0]]: [d1, d2].map(d => ({ t: d + "T05:00:00Z", c: p })) }, next_page_token: null }
    : { trades: Object.fromEntries(s.map(t => [t, { p, t: t === "THIN" && !(delayed && u.searchParams.get("feed") === "delayed_sip") ? "2026-12-15T15:00:00Z" : iso }])) });
  if (n === "yahoo") return res(200, past ? { chart: { result: [{ meta: { gmtoffset: -18000 }, timestamp: [d1, d2].map(d => Date.parse(d + "T14:30:00Z") / 1000), indicators: { quote: [{ close: [p / 2, p / 2] }] },
      events: { splits: { x: { date: Date.parse("2026-12-21T14:30:00Z") / 1000, numerator: 2, denominator: 1 } } } }] } }
    : { spark: { result: s.map(t => ({ symbol: t, response: [{ meta: { regularMarketPrice: p, regularMarketTime: sec } }] })) } });
  if (n === "finnhub") return res(200, { c: p, t: sec });
  if (n === "massive") return res(200, { results: [d1, d2].map(d => ({ t: Date.parse(d + "T05:00:00Z"), c: p })) });
  if (past) return res(200, { values: [d2, d1].map(d => ({ datetime: d, close: String(p) })) });
  const q = { close: String(p), last_quote_at: sec };
  return res(200, s.length > 1 ? Object.fromEntries(s.map(t => [t, q])) : q);
};
const chain = async (opts = {}) => quotesFor(["KO", "BRK.B", "THIN"], { get: world, cfg: all, now: +now, ...opts });
for (const [i, n] of all.live.entries()) {
  off = new Set(all.live.slice(0, i));
  r = await chain();
  assert.equal(r.quotes["KO"].p, PRICE[n], n); assert.equal(r.quotes["BRK.B"].p, PRICE[n], n);
  assert.ok(r.source.startsWith({ tiingo: "Tiingo", alpaca: "Alpaca", yahoo: "Yahoo", finnhub: "Finnhub", twelvedata: "Twelve" }[n]));
}
off = new Set(all.live); assert.deepEqual(await chain(), { quotes: {}, source: null });
off = new Set(["tiingo"]); r = await chain();
assert.equal(r.quotes.THIN.p, PRICE.finnhub, "a week-old trade isn't a live price"); assert.equal(r.source, "Alpaca, Finnhub");
delayed = true; r = await chain(); delayed = false;
assert.equal(r.source, "Alpaca", "what one exchange lacks is read from Alpaca's 15-minute whole-market feed");
// a small company whose last trade on Tiingo's one exchange is from an earlier day: the next sources are asked for it, and
// that old trade is kept only when nobody has a newer one
{
  const old = { ticker: "thin", tngoLast: 8, timestamp: "2026-12-21T21:00:00+00:00" }, want = [];
  const at = async (url, o) => {
    if (new URL(url).host !== HOST.tiingo) { want.push(url); return world(url, o); }
    return res(200, [old, { ticker: "ko", tngoLast: 1, timestamp: iso }, { ticker: "brk-b", tngoLast: 1, timestamp: iso }]);
  };
  delayed = true; let g = await chain({ get: at }); delayed = false;
  assert.deepEqual(g.quotes, { KO: { p: 1, t: sec }, "BRK.B": { p: 1, t: sec }, THIN: { p: PRICE.alpaca, t: sec } });
  assert.equal(g.source, "Tiingo, Alpaca"); assert.ok(want.every(u => !u.includes("KO")), "the others are not asked for again");
  off = new Set(["alpaca", "finnhub", "twelvedata", "yahoo"]); g = await chain({ get: at }); off = new Set(["tiingo"]);
  assert.deepEqual(g.quotes.THIN, { p: 8, t: Date.parse(old.timestamp) / 1000 }); assert.equal(g.source, "Tiingo");
}
// outside the main session the newest trade among the sources that carry those hours wins; the rest only fill gaps
{
  const night = +new Date("2026-12-23T03:00:00Z") / 1000, T = { iex: 5000, delayed_sip: 1000, overnight: 3000 }, want = [];   // seconds ago
  const at = async url => {
    const u = new URL(url); want.push(u.host);
    if (u.host === HOST.alpaca) return res(200, { trades: { KO: { p: { iex: 11, delayed_sip: 12, overnight: 13 }[u.searchParams.get("feed")], t: new Date((night - T[u.searchParams.get("feed")]) * 1000).toISOString() } } });
    if (u.host === HOST.yahoo) return res(200, { spark: { result: [{ symbol: "KO", response: [{ meta: { regularMarketPrice: 10, regularMarketTime: night - 18000 }, timestamp: [night - 2000, night - 60], indicators: { quote: [{ close: [21, null] }] } }] },
      { symbol: "THIN", response: [{ meta: { regularMarketPrice: 9, regularMarketTime: night - 18000 } }] }] } });
    if (u.host === HOST.tiingo) return res(200, [{ ticker: "brk-b", tngoLast: 7, timestamp: new Date((night - 18000) * 1000).toISOString() }]);
    return res(503, {});
  };
  const q = async () => (await quotesFor(["KO", "THIN", "BRK.B"], { get: at, cfg: all, now: night * 1000 }));
  let g = await q();
  assert.deepEqual(g.quotes, { KO: { p: 12, t: night - 1000 }, THIN: { p: 9, t: night - 18000 }, "BRK.B": { p: 7, t: night - 18000 } });
  assert.equal(g.source, "Alpaca, Yahoo Finance, Tiingo");
  T.delayed_sip = 9000; T.overnight = 9000; T.iex = 9000; g = await q(); assert.deepEqual(g.quotes.KO, { p: 21, t: night - 2000 });
}
// not signed off: passed over in public, used on the desk
r = await chain({ cfg: { ...all, signed_off: ["tiingo", "finnhub"] } }); assert.equal(r.source, "Finnhub");
r = await chain({ cfg: { ...all, signed_off: ["tiingo", "finnhub"] }, forOwner: true }); assert.equal(r.quotes.KO.p, PRICE.alpaca);

// ---------- the desk's look-up: past dates, each source switched off in turn
const look = (t, d, opts = {}) => lookup(t, d, { get: world, cfg: all, now, ...opts });
const past = ["tiingo", "alpaca", "massive", "twelvedata", "yahoo"];
for (const [i, n] of past.entries()) {
  off = new Set(past.slice(0, i));
  const p = await look("ko", "2026-12-20");                                  // a Sunday: Friday's close. Yahoo's later split is undone
  assert.deepEqual([p.ticker, p.price, p.date, p.asked], ["KO", PRICE[n], "2026-12-18", "2026-12-20"], n);
}
off = new Set(past); await assert.rejects(look("KO", "2026-12-18"), /None of the price sources answered/);
off = new Set();
assert.equal((await look("brk-b", "")).price, 1);
await assert.rejects(look("AAPL", "2026-12-24"), /up to today/);
await assert.rejects(look("AAPL", "2026-02-31"), /up to today/);
await assert.rejects(look("../x", ""), /Type a ticker/);
await assert.rejects(lookup("QQQQQ", "2020-01-02", { get: async () => res(404, {}), cfg: all, now }), /Check the ticker/);
await assert.rejects(lookup("NEWCO", "2020-01-02", { get: async () => res(200, []), cfg: { ...all, history: ["tiingo"] }, now }), /may not have been trading/);
console.log("live prices: ok");


// a holding far from its close: a split since that close is found on Yahoo; an answer with none means a real move
{
  const yahoo = async url => {
    const t = decodeURIComponent(url.split("/chart/")[1].split("?")[0]);
    if (t === "DOWN") return res(500, {});
    const ev = t === "LIN" ? { splits: { a: { date: Date.parse("2026-12-23T14:30:00Z") / 1000, numerator: 2, denominator: 1 } } } : {};
    return res(200, { chart: { result: [{ meta: { gmtoffset: -18000 }, events: ev }] } });
  };
  const got = await splitsSince({ LIN: { date: "2026-12-22" }, ACME: { date: "2026-12-22" }, DOWN: { date: "2026-12-22" } }, { get: yahoo });
  assert.deepEqual(got, { splits: { LIN: { ratio: 2, date: "2026-12-23" } }, checked: ["ACME", "LIN"] });
  const old = await splitsSince({ LIN: { date: "2026-12-23" } }, { get: yahoo });   // already on the record: nothing to add
  assert.deepEqual(old, { splits: {}, checked: ["LIN"] });
  console.log("splits since the close: ok");
}
