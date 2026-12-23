/* When U.S. shares trade, for the page (app.js) and for the price service (api/live.js), so both go by the same hours.
   Nasdaq and NYSE Arca trade from Sunday 21:00 to Friday 20:00 New York time, with a break from 20:00 to 21:00. Before a
   weekday holiday trading stops at 20:00 the evening before and starts again at 21:00 on the holiday itself; on a short day
   it stops at 17:00. The main session, 9:30 to 16:00, is the one that sets the official close. */
globalThis.TRI_HOURS = (() => {
/* The New York Stock Exchange's yearly holidays, by its own rule: one that falls on a Saturday is kept the Friday before
   (New Year's Day is not), one on a Sunday the Monday after. A day it closes without warning isn't here: no
   trade is then recent, so nothing is called live. */
function marketHoliday(d) {
  const y = d.getFullYear(), m = d.getMonth() + 1, n = d.getDate(), wd = d.getDay(), week = Math.ceil(n / 7);
  if (wd === 1 && week === 3 && m === 1) return "Martin Luther King Jr. Day";
  if (wd === 1 && week === 3 && m === 2) return "Presidents’ Day";
  if (wd === 1 && m === 5 && n > 24) return "Memorial Day";
  if (wd === 1 && m === 9 && n < 8) return "Labor Day";
  if (wd === 4 && week === 4 && m === 11) return "Thanksgiving";
  for (const [hm, hn, name] of [[1, 1, "New Year’s Day"], [6, 19, "Juneteenth"], [7, 4, "Independence Day"], [12, 25, "Christmas Day"]]) {
    const off = {0: 1, 6: hm === 1 ? 0 : -1}[new Date(y, hm - 1, hn).getDay()] || 0;
    if (m === hm && n === hn + off && wd % 6) return name;
  }
  const g = y % 19, c = Math.floor(y / 100), h = (c - (c >> 2) - Math.floor((8 * c + 13) / 25) + 19 * g + 15) % 30;   // Easter Sunday, less two days
  const i = h - Math.floor(h / 28) * (1 - Math.floor(29 / (h + 1)) * Math.floor((21 - g) / 11));
  const j = (y + (y >> 2) + i + 2 - c + (c >> 2)) % 7, em = 3 + Math.floor((i - j + 40) / 44);
  const good = new Date(y, em - 1, i - j + 28 - 31 * (em >> 2) - 2);
  return good.getMonth() === d.getMonth() && good.getDate() === n ? "Good Friday" : "";
}
// 13:00 on the regular short days, the same days as close_hour in jobs/common.py
function closeHour(d) {
  const m = d.getMonth() + 1, n = d.getDate(), wd = d.getDay();
  return (m === 11 && wd === 5 && n >= 23 && n <= 29) || (m === 12 && n === 24 && wd >= 1 && wd <= 4) || (m === 7 && n === 3 && wd >= 1 && wd <= 4) ? 13 : 16;
}
const ny = t => new Date(new Date(t).toLocaleString("en-US", {timeZone: "America/New_York"}));   // New York's clock and date, read as local time
const day = (d, n) => new Date(d.getFullYear(), d.getMonth(), d.getDate() + n);
const trades = d => d.getDay() % 6 !== 0 && !marketHoliday(d);
const mins = d => d.getHours() * 60 + d.getMinutes();
/** {open: shares can trade now, main: the main session is on, holiday: today's holiday if it is why trading is off, reopens: when it starts again} */
function session(now = Date.now()) {
  const d = ny(now), m = mins(d), end = closeHour(d) === 13 ? 1020 : 1200;
  const open = m >= 1260 ? trades(day(d, 1)) : trades(d) && m < end;
  const main = trades(d) && m >= 570 && m < closeHour(d) * 60;
  if (open) return {open, main, holiday: "", reopens: null};
  let r = m < 1260 ? 0 : 1;
  while (!trades(day(d, r + 1))) r++;
  return {open, main, holiday: marketHoliday(d), reopens: r === 0 ? "9 PM ET" : `${day(d, r).toLocaleDateString("en-US", {weekday: "long"})}, 9 PM ET`};
}
/** Was this trade made after the official close of `date` (YYYY-MM-DD)? The closing auction itself is reported a few minutes late. */
function afterClose(t, date) {
  const d = ny(t), [y, m, n] = date.split("-").map(Number), c = new Date(y, m - 1, n);
  return d >= day(c, 1) || (d >= c && mins(d) > closeHour(c) * 60 + 5);
}
/** Has a main session started by `t` since the official close of `date` (YYYY-MM-DD)? */
function openedSince(date, t = Date.now()) {
  const now = ny(t), [y, m, n] = date.split("-").map(Number);
  for (let d = new Date(y, m - 1, n + 1); d <= now; d = day(d, 1)) if (trades(d) && (day(d, 1) <= now || mins(now) >= 570)) return true;
  return false;
}
return {marketHoliday, closeHour, session, afterClose, openedSince, ny};
})();
