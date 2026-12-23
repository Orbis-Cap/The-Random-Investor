// The market's holidays and short days, as the page works them out, against the exchange's own published calendars.
import assert from "node:assert/strict";
import "../site/js/hours.js";
const { marketHoliday, closeHour, session, afterClose, openedSince } = globalThis.TRI_HOURS;
const iso = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const closed = y => { const out = []; for (let d = new Date(y, 0, 1); d.getFullYear() === y; d.setDate(d.getDate() + 1)) if (marketHoliday(d)) out.push(iso(d).slice(5)); return out.join(" "); };
const short = y => { const out = []; for (let d = new Date(y, 0, 1); d.getFullYear() === y; d.setDate(d.getDate() + 1)) if (closeHour(d) === 13 && !marketHoliday(d)) out.push(iso(d).slice(5)); return out.join(" "); };
assert.equal(closed(2024), "01-01 01-15 02-19 03-29 05-27 06-19 07-04 09-02 11-28 12-25");
assert.equal(closed(2025), "01-01 01-20 02-17 04-18 05-26 06-19 07-04 09-01 11-27 12-25");
assert.equal(closed(2026), "01-01 01-19 02-16 04-03 05-25 06-19 07-03 09-07 11-26 12-25");
assert.equal(closed(2027), "01-01 01-18 02-15 03-26 05-31 06-18 07-05 09-06 11-25 12-24");
assert.equal(closed(2028), "01-17 02-21 04-14 05-29 06-19 07-04 09-04 11-23 12-25");   // New Year's Day is a Saturday: no day off
assert.equal(short(2024), "07-03 11-29 12-24"); assert.equal(short(2025), "07-03 11-28 12-24"); assert.equal(short(2026), "11-27 12-24");
const at = s => { const x = session(new Date(s)); return x.main ? "main" : x.open ? "open" : "closed"; };
assert.equal(at("2026-12-22T14:29:00Z"), "open"); assert.equal(at("2026-12-22T14:30:00Z"), "main"); assert.equal(at("2026-12-22T21:00:00Z"), "open");
assert.equal(at("2026-07-06T19:59:00Z"), "main"); assert.equal(at("2026-07-06T20:00:00Z"), "open");
// every minute of an ordinary week, New York time: shut from Friday 20:00 to Sunday 21:00, and 20:00 to 21:00 Monday to Thursday
for (let i = 0; i < 7 * 1440; i++) {
  const wd = Math.floor(i / 1440), m = i % 1440, want = wd === 0 ? m >= 1260 : wd === 6 ? false : wd === 5 ? m < 1200 : m < 1200 || m >= 1260;
  assert.equal(session(Date.UTC(2026, 11, 13, 5, i)).open, want, `day ${wd} minute ${m}`);
}
// Christmas on a Friday, New Year's Day on a Friday, and a Monday holiday, as in the exchange's own notice
const s = x => { const r = session(new Date(x)); return r.open ? "open" : [r.holiday, r.reopens].filter(Boolean).join("|"); };
assert.equal(s("2026-12-24T21:59:00Z"), "open"); assert.equal(s("2026-12-24T22:00:00Z"), "Sunday, 9 PM ET");
assert.equal(s("2026-12-25T15:00:00Z"), "Christmas Day|Sunday, 9 PM ET"); assert.equal(s("2026-12-28T01:59:00Z"), "9 PM ET"); assert.equal(s("2026-12-28T02:00:00Z"), "open");
assert.equal(s("2027-01-01T00:59:00Z"), "open"); assert.equal(s("2027-01-01T02:30:00Z"), "Sunday, 9 PM ET");
assert.equal(s("2027-01-18T02:30:00Z"), "Monday, 9 PM ET"); assert.equal(s("2027-01-18T15:00:00Z"), "Martin Luther King Jr. Day|9 PM ET"); assert.equal(s("2027-01-19T02:00:00Z"), "open");
assert.equal(s("2026-11-25T03:00:00Z"), "open"); assert.equal(s("2026-11-26T02:30:00Z"), "Thursday, 9 PM ET");
// newer than the official close, with a few minutes for the closing auction's own report
assert.ok(!afterClose(Date.parse("2026-12-22T21:04:00Z"), "2026-12-22")); assert.ok(afterClose(Date.parse("2026-12-22T21:07:00Z"), "2026-12-22"));
assert.ok(afterClose(Date.parse("2026-12-23T09:00:00Z"), "2026-12-22")); assert.ok(!afterClose(Date.parse("2026-12-21T23:00:00Z"), "2026-12-22"));
assert.ok(afterClose(Date.parse("2026-12-24T18:10:00Z"), "2026-12-24"));
// a main session since that close: not overnight, on a weekend or on a holiday, only from 9:30 on the next trading day
for (const [d, t, want] of [["2026-12-22", "2026-12-23T01:00:00Z", false], ["2026-12-22", "2026-12-23T14:29:00Z", false], ["2026-12-22", "2026-12-23T14:30:00Z", true],
  ["2026-12-22", "2026-12-24T03:00:00Z", true], ["2026-12-24", "2026-12-25T18:00:00Z", false], ["2026-12-24", "2026-12-27T18:00:00Z", false], ["2026-12-24", "2026-12-28T14:30:00Z", true], ["2026-12-22", "2026-12-22T20:00:00Z", false]])
  assert.equal(openedSince(d, Date.parse(t)), want, `${d} ${t}`);
console.log("market hours ok");
