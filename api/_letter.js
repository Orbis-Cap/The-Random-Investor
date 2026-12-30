// The first draft of an annual letter, worked out when I open the letter card on the owner desk. It is never a file on the
// site or in the repo, so nobody else can open an unfinished letter. Every number comes from files the site already
// publishes; the words are left to me. Lines in [square brackets] say what to write, and a letter with one left can't be
// published (letterProblem in admin.js, and tools/tri.py again).

const csv = t => { const [head, ...rows] = String(t || "").trim().split("\n").map(l => l.split(",")); return rows.map(r => Object.fromEntries(head.map((h, i) => [h.trim(), r[i]]))); };
const pct = x => !isFinite(x) ? "not known" : (x < 0 ? "−" : "+") + Math.abs(x * 100).toFixed(1) + "%";
const usd = (x, d) => "$" + Number(x).toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d });

/** The finished years that have no published letter, newest first. site: site/data/site.json */
export function letterYears(site, now = new Date()) {
  const first = Math.min(...site.picks.map(p => +p.date.slice(0, 4))), done = new Set((site.letters || []).map(l => String(l.year)));
  const out = [];
  for (let y = now.getUTCFullYear() - 1; y >= first; y--) if (!done.has(String(y))) out.push(String(y));
  return out;
}

/** files: {random: {values, trades}, wc: {values, trades}}, the site's own CSV downloads as text */
export function letterDraft(year, site, files) {
  const y = String(year), inYear = d => String(d).startsWith(y), L = [`# Letter for ${y}`, "", "## The scoreboard", ""], trades = {};
  for (const [k, name] of [["random", "Random Portfolio"], ["wc", "Warren–Charlie Portfolio"]]) {
    const rows = csv(files[k].values), at = day => rows.filter(r => r.date <= day).at(-1);
    trades[k] = csv(files[k].trades);
    const end = at(`${y}-12-31`), start = at(`${y - 1}-12-31`) || { value_per_unit: 1, spy_per_unit: 1 };
    if (!end) { L.push(`- ${name}: it held nothing in ${y}.`); continue; }
    const costs = trades[k].filter(t => inYear(t.date)).reduce((s, t) => s + +t.costs_usd, 0);
    L.push(`- ${name}: ${pct(end.value_per_unit / start.value_per_unit - 1)} in ${y}, against ${pct(end.spy_per_unit / start.spy_per_unit - 1)} for the S&P 500. Since the start: ` +
      `${pct(end.value_per_unit - 1)}, against ${pct(end.spy_per_unit - 1)}. At the end of the year it was worth ${usd(end.value, 0)}, with ${usd(end.cash, 0)} of that in Cash. Trading costs in ${y}: ${usd(costs, 2)}.`);
  }
  // Every draw in the year: a company's first draw and any later one (a company drawn again is judged again)
  const drawn = site.picks.flatMap(p => [{ id: p.id, ticker: p.ticker, date: p.date, decision: p.decision },
    ...(p.redraws || []).map(r => ({ id: p.id, ticker: r.ticker || p.ticker, date: r.date, decision: r.decision, again: true }))]).filter(p => inYear(p.date));
  const passed = drawn.filter(p => p.decision === "pass"), again = drawn.filter(p => p.again);
  L.push("", "## What chance handed me", "", `- Companies drawn in ${y}: ${drawn.length}${again.length ? `, ${again.length} of them drawn before (${again.map(p => p.ticker).join(", ")})` : ""}. Passed all seven tests: ${passed.length}${passed.length ? ` (${passed.map(p => p.ticker).join(", ")})` : ""}.`,
    "", "[Why each Pass passed, in plain words. Verdict first.]", "", "## Sales and mistakes", "");
  const sold = site.stats.mistakes.filter(m => inYear(m.date));
  for (const m of sold) L.push(`- ${m.ticker}, ${m.date}: ${m.text || "sold."}${m.notes.map(n => ` Lesson: ${n.lesson}`).join("")}`);
  if (!sold.length) L.push(`- The Warren–Charlie Portfolio sold nothing in ${y}.`);
  const chance = trades.random.filter(t => t.side === "sell" && t.kind_or_rule === "RW1" && inYear(t.date)).length;
  L.push(`- The yearly random draw sold ${chance} holding${chance === 1 ? "" : "s"} from the Random Portfolio.`, "", "[What I got wrong, and what it cost. No euphemisms.]", "");
  const ids = new Set(drawn.map(p => p.id)), away = site.stats.got_away.filter(g => ids.has(g.id));
  if (away.length) L.push("## The ones that got away", "", ...away.map(g => `- ${g.ticker}, turned down in ${y}: ${pct(g.ret ?? NaN)} since, against ${pct(g.bret ?? NaN)} for the S&P 500.`), "");
  return [...L, "## Looking ahead", "", "[Short. No forecasts of the market; nobody knows.]", ""].join("\n");
}
