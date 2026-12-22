// Live quotes and the desk's price look-up: Tiingo in one request, Finnhub for what is missing. Run: node tests/live_prices.mjs
import assert from "node:assert/strict";
import { quotesFor, lookup } from "../api/_prices.js";
import live, { marketOpen } from "../api/live.js";

process.env.PRICE_API_KEY = "tiingo-key"; process.env.FINNHUB_API_KEY = "finnhub-key";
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
let r = await quotesFor(names, net);
assert.equal(Object.keys(r.quotes).length, 451); assert.equal(asked.length, 3); assert.equal(r.source, "Tiingo");
assert.deepEqual(r.quotes["BRK.B"], { p: 12.5, t: 1797951600 });
// what Tiingo leaves out comes from Finnhub
unknown = new Set([names[0], "BRK-B"]); asked.length = 0;
r = await quotesFor(names, net);
assert.equal(r.quotes["BRK.B"].p, 7); assert.equal(asked.length, 5); assert.equal(r.source, "Tiingo and Finnhub");
// Tiingo refuses: Finnhub alone, never more than 50 requests
refuse = true; asked.length = 0; console.error = () => {};
r = await quotesFor(names, net);
assert.equal(Object.keys(r.quotes).length, 50); assert.equal(asked.filter(u => u.includes("finnhub")).length, 50);
refuse = false; unknown = new Set();

// market hours, in both halves of the year
assert.ok(marketOpen(new Date("2026-12-22T14:30:00Z")) && !marketOpen(new Date("2026-12-22T14:29:00Z")) && !marketOpen(new Date("2026-12-22T21:00:00Z")));
assert.ok(marketOpen(new Date("2026-07-07T13:30:00Z")) && !marketOpen(new Date("2026-07-05T15:00:00Z")));

// the endpoint: kept for 10 minutes; only tickers the site shows; closed market asks nothing
const RealDate = Date; let clock;
globalThis.Date = class extends RealDate { constructor(...a) { super(...(a.length ? a : [clock])); } static now() { return clock; } };
globalThis.fetch = net;
const call = async (query = {}) => { const o = { h: {} }; await live({ query }, { setHeader: (k, v) => { o.h[k] = v; }, status: () => ({ json: b => { o.body = b; } }) }); return o; };
clock = RealDate.parse("2026-12-22T15:00:00Z"); asked.length = 0;
let a = await call(); const first = asked.length;
assert.ok(Object.keys(a.body.quotes).length > 50, "past the old limit of 50"); assert.ok(first <= 2);
clock += 300e3; a = await call(); assert.equal(asked.length, first); assert.match(a.h["Cache-Control"], /s-maxage=300,/);
clock += 301e3; await call(); assert.equal(asked.length, 2 * first);
a = await call({ symbols: "SPY,ZZZZQ" }); assert.deepEqual(Object.keys(a.body.quotes), ["SPY"]);
clock = RealDate.parse("2026-12-22T22:00:00Z"); asked.length = 0;
a = await call(); assert.equal(asked.length, 0); assert.deepEqual(a.body.quotes, {});
a = await call({ symbols: "SPY" }); assert.ok(a.body.quotes.SPY.p);         // the by-hand check answers at any hour
globalThis.Date = RealDate;

// the desk's look-up
const now = new Date("2026-12-22T15:00:00Z");
const daily = rows => async url => { asked.push(url); return rows ? res(200, rows) : res(404, {}); };
const bars = [{ date: "2015-06-04T00:00:00.000Z", close: 129.36 }, { date: "2015-06-05T00:00:00.000Z", close: 128.65 }];
let p = await lookup("aapl", "2015-06-07", daily(bars), now);                // a Sunday: Friday's close
assert.deepEqual([p.ticker, p.price, p.date, p.asked], ["AAPL", 128.65, "2015-06-05", "2015-06-07"]);
assert.equal((await lookup("brk.b", "", net, now)).price, 12.5);
await assert.rejects(lookup("AAPL", "2026-12-24", daily(bars), now), /up to today/);
await assert.rejects(lookup("AAPL", "2026-02-31", daily(bars), now), /up to today/);
await assert.rejects(lookup("../x", "", net, now), /Type a ticker/);
await assert.rejects(lookup("QQQQQ", "2020-01-02", daily(null), now), /doesn't know/);
await assert.rejects(lookup("NEWCO", "2020-01-02", daily([]), now), /may not have been trading/);
delete process.env.PRICE_API_KEY;
await assert.rejects(lookup("KO", "", net, now), /PRICE_API_KEY/);
console.log("live prices: ok");
