// The first draft of a letter: numbers from the site's own downloads, worked out only behind the desk's sign-in
import assert from "node:assert/strict";
import { letterDraft, letterYears } from "../api/_letter.js";
import handler, { letterProblem } from "../api/admin.js";

const site = { picks: [{ id: "A", ticker: "AAA", date: "2024-02-01", decision: "pass" }, { id: "B", ticker: "BBB", date: "2025-02-03", decision: "fail" }], letters: [{ year: "2024" }],
  stats: { mistakes: [{ ticker: "AAA", date: "2025-06-02", text: "Sold because the balance sheet put survival in doubt.", notes: [{ lesson: "Read the debt note." }] }], got_away: [{ id: "B", ticker: "BBB", ret: 0.5, bret: null }] } };
const V = "date,value,cash,capital_in,spy_same_dollars,rsp_same_dollars,value_per_unit,spy_per_unit,rsp_per_unit\n", T = "date,side,company_id,kind_or_rule,price,shares,amount_usd,costs_usd\n";
const files = { random: { values: V + "2024-12-31,1100,0,1000,1,1,1.1,1.2,1\n2025-12-31,990.4,10.6,1000,1,1,0.99,1.32,1\n2026-01-02,5,5,5,5,5,5,5,5\n", trades: T + "2024-02-01,buy,A,entry,1,1,1000,9\n2025-02-03,sell,A,RW1,1,1,1000,1.25\n" }, wc: { values: V, trades: T } };
const d = letterDraft(2025, site, files);
assert.match(d, /Random Portfolio: −10\.0% in 2025, against \+10\.0% for the S&P 500\. Since the start: −1\.0%, against \+32\.0%\. At the end of the year it was worth \$990, with \$11 of that in Cash\. Trading costs in 2025: \$1\.25\./);
assert.match(d, /Warren–Charlie Portfolio: it held nothing in 2025/); assert.match(d, /Companies drawn in 2025: 1\. Passed all seven tests: 0\./);
assert.match(d, /AAA, 2025-06-02: Sold because .* Lesson: Read the debt note\./); assert.match(d, /sold 1 holding from/); assert.match(d, /BBB, turned down in 2025: \+50\.0% since, against not known/);
assert.match(letterProblem(d), /fill in/);
// A company drawn a second time is in that year's letter too
const again = { ...site, picks: [{ ...site.picks[0], redraws: [{ date: "2025-09-01", ticker: "AAA", decision: "pass" }] }, site.picks[1]] };
assert.match(letterDraft(2025, again, files), /Companies drawn in 2025: 2, 1 of them drawn before \(AAA\)\. Passed all seven tests: 1 \(AAA\)\./);
assert.deepEqual(letterYears(site, new Date("2026-12-22T00:00:00Z")), ["2025"]);

// Without the sign-in, neither the list of years nor a draft is given out
for (const action of ["letters", "letter"]) {
  const got = { code: 200, body: "" }, res = { setHeader() { return res; }, status(c) { got.code = c; return res; }, json(b) { got.body = JSON.stringify(b); return res; }, send(b) { got.body = String(b); return res; }, end(b) { got.body = String(b || ""); return res; }, writeHead(c) { got.code = c; return res; } };
  await handler({ method: "GET", url: `/api/admin?action=${action}&year=2025`, query: { action, year: "2025" }, headers: {} }, res);
  assert.ok(got.code >= 400, action + " " + got.code); assert.doesNotMatch(got.body, /Letter for|years/);
}
console.log("letter draft: ok");
