// The market's holidays and short days, as the page works them out, against the exchange's own published calendars.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
const app = readFileSync(new URL("../site/js/app.js", import.meta.url), "utf8");
const cut = app.slice(app.indexOf("function marketHoliday"), app.indexOf("let liveFails"));
const iso = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const { marketHoliday, closeHour, marketState } = new Function("iso", cut + "; return { marketHoliday, closeHour, marketState };")(iso);
const closed = y => { const out = []; for (let d = new Date(y, 0, 1); d.getFullYear() === y; d.setDate(d.getDate() + 1)) if (marketHoliday(d)) out.push(iso(d).slice(5)); return out.join(" "); };
const short = y => { const out = []; for (let d = new Date(y, 0, 1); d.getFullYear() === y; d.setDate(d.getDate() + 1)) if (closeHour(d) === 13 && !marketHoliday(d)) out.push(iso(d).slice(5)); return out.join(" "); };
assert.equal(closed(2024), "01-01 01-15 02-19 03-29 05-27 06-19 07-04 09-02 11-28 12-25");
assert.equal(closed(2025), "01-01 01-20 02-17 04-18 05-26 06-19 07-04 09-01 11-27 12-25");
assert.equal(closed(2026), "01-01 01-19 02-16 04-03 05-25 06-19 07-03 09-07 11-26 12-25");
assert.equal(closed(2027), "01-01 01-18 02-15 03-26 05-31 06-18 07-05 09-06 11-25 12-24");
assert.equal(closed(2028), "01-17 02-21 04-14 05-29 06-19 07-04 09-04 11-23 12-25");   // New Year's Day is a Saturday: no day off
assert.equal(short(2024), "07-03 11-29 12-24"); assert.equal(short(2025), "07-03 11-28 12-24"); assert.equal(short(2026), "11-27 12-24");
const at = s => marketState(new Date(s));
assert.equal(at("2026-12-22T15:00:00Z"), "open"); assert.equal(at("2026-12-25T15:00:00Z"), "closed");
assert.equal(at("2026-12-24T17:59:00Z"), "open"); assert.equal(at("2026-12-24T18:00:00Z"), "closed");
assert.equal(at("2026-07-06T19:59:00Z"), "open"); assert.equal(at("2026-07-06T20:00:00Z"), "closed"); assert.equal(at("2026-12-26T15:00:00Z"), "closed");
console.log("market hours ok");
