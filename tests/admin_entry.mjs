// The desk refuses an entry that could never be recorded, and only offers models it can call. Run: node tests/admin_entry.mjs
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { entryProblem, retest7, storedTest7 } from "../api/admin.js";
import { callable, modelList } from "../api/_ask.js";
const now = new Date("2026-12-22T01:00:00Z"), ok = { type: "corporate", id: "CIK0000000001", date: "2026-12-15" };
assert.equal(entryProblem(ok, now), null);
assert.equal(entryProblem({ ...ok, date: "2026-12-22" }, now), null);
assert.match(entryProblem({ ...ok, date: "2026-12-23" }, now), /future/);
for (const date of ["2026-02-30", "yesterday", ""]) assert.match(entryProblem({ ...ok, date }, now), /real day/);
assert.match(entryProblem({ ...ok, type: "seal" }, now), /type/); assert.match(entryProblem(null, now), /type/);
assert.match(entryProblem({ ...ok, id: "../x" }, now), /company/);
for (const id of ["CIK0001067983-BRK.B", "CIK0001726173-BH.A", "TICKER-BF.B", "CIK0001652044-GOOG"]) assert.equal(entryProblem({ ...ok, id }, now), null, id);   // one kind of share out of several
for (const id of ["..", "...", "a..b", ".CIK1", "CIK1.", "CIK1/x", "CIK1.%2e", "C".repeat(41)]) assert.match(entryProblem({ ...ok, id }, now), /company/, id);
assert.deepEqual(callable(["gemini:a", "mistral:b", "openrouter:c"]), ["gemini:a", "openrouter:c"]);
assert.deepEqual(callable(undefined), []);
assert.equal(modelList(callable(["mistral:b"])).length, 1);
console.log("desk entries: ok");

// Post-mortems, corrections, notes and letters: the desk says at once what the record would refuse
import { letterProblem } from "../api/admin.js";
const id = "CIK0000000001", words = "I trusted a debt schedule I hadn't read to the end, and it cost half.";
const pm = { type: "post_mortem", id, date: "2026-12-21", sale_date: "2026-09-29", lesson: "Read the debt note first.", text: words };
assert.equal(entryProblem(pm, now), null);
assert.match(entryProblem({ ...pm, sale_date: "" }, now), /sale/); assert.match(entryProblem({ ...pm, lesson: "No" }, now), /lesson/);
assert.match(entryProblem({ ...pm, text: "Bad." }, now), /too short/); assert.match(entryProblem({ ...pm, id: undefined }, now), /company/);
assert.equal(entryProblem({ type: "correction", target_seq: 0, reason: words }, now), null);
assert.match(entryProblem({ type: "correction", target_seq: "7", reason: words }, now), /Pick the entry/);
const fix = r => entryProblem({ type: "correction", target_seq: 7, reason: words, ...r }, now);
assert.equal(fix({ replaces: { price: 54.3, date: "2026-12-01" } }), null);
assert.equal(fix({ cancels: true }), null);
assert.match(fix({ replaces: {} }), /figure that is wrong/);
assert.match(fix({ replaces: { result: "pass" } }), /can't be put right/);
assert.match(fix({ replaces: { price: "54.3" } }), /as a number/);
assert.match(fix({ replaces: { date: "2099-01-01" } }), /has happened/);
assert.match(fix({ replaces: { price: 1 }, cancels: true }), /not both/);
const late = { type: "correction", adds: "dividend", id, amount: 0.24, ex_date: "2026-12-18" };
assert.equal(entryProblem(late, now), null); assert.match(entryProblem({ ...late, amount: "0.24" }, now), /dividend per share/);
assert.match(entryProblem({ ...late, id: undefined }, now), /company/); assert.match(entryProblem({ ...late, ex_date: "2027-01-05" }, now), /future/);
assert.match(entryProblem({ ...late, adds: "price" }, now), /nothing else/);
assert.equal(entryProblem({ type: "note", text: "The site moved house today." }, now), null);
// A review: nothing is assumed, and no typed price or price test gets through
const review = x => entryProblem({ type: "review", id, date: "2026-12-21", portfolio: "wc", kind: "annual", note: "Still the same business.", ...x }, now);
assert.equal(review({ result: "hold", topup_max: 0 }), null); assert.equal(review({ result: "hold", topup_max: 412.5 }), null); assert.equal(review({ result: "exit", rule: "X2" }), null);
assert.match(review({}), /Keep or Sell/); assert.match(review({ result: "exit" }), /four reasons/); assert.match(review({ result: "hold" }), /how much Cash/);
for (const topup_max of [-1, "all", null, Infinity]) assert.match(review({ result: "hold", topup_max }), /how much Cash/);
for (const x of [{ price: 1 }, { test7: "pass" }, { margin_of_safety: 0.3 }]) assert.match(review({ result: "hold", topup_max: 0, ...x }), /Reload/);
assert.match(review({ result: "hold", topup_max: 0, note: "ok" }), /too short/);
// My own call on each test is optional; a note needs its call, and a Fail rules out buying more
assert.equal(review({ result: "hold", topup_max: 0, tests: { moat: "pass", predict: "fail" }, test_notes: { predict: "Too hard to say." } }), null);
assert.equal(review({ result: "exit", rule: "X2", tests: { moat: "fail" } }), null); assert.equal(review({ result: "hold", topup_max: 9, tests: { moat: "pass" } }), null);
for (const tests of [{ luck: "pass" }, { moat: "maybe" }, { moat: true }, ["pass"], "pass"]) assert.match(review({ result: "hold", topup_max: 0, tests }), /Pass or Fail/);
for (const test_notes of [{ moat: "No call here." }, { predict: 5 }, "x"]) assert.match(review({ result: "hold", topup_max: 0, tests: { predict: "pass" }, test_notes }), /needs a call/);
assert.match(review({ result: "hold", topup_max: 9, tests: { predict: "fail" } }), /No Cash/);
// The price test on the desk gives what the nightly job's own gives (jobs/evidence.py retest7)
{
  const t7 = { conservative_value_per_share: 284.09, base_owner_earnings: 783500000, diluted_shares: 93800000, peer_multiple_p25: 21.4 };
  const cases = [[t7, 337.92, 1], [t7, 170, 1], [t7, 200, 1], [t7, 84, 2], [{ ...t7, peer_multiple_p25: null }, 100, 1], [{ ...t7, base_owner_earnings: -5 }, 100, 1], [{ ...t7, diluted_shares: null }, 100, 1]];
  const py = JSON.parse(execFileSync("python3", ["-c", "import json,sys; sys.path.insert(0,'jobs'); import evidence; print(json.dumps([evidence.retest7(*c) for c in json.loads(sys.argv[1])]))", JSON.stringify(cases)], { encoding: "utf8" }));
  assert.deepEqual(cases.map(c => retest7(...c)), py); assert.deepEqual(py.map(x => x.result), ["fail", "pass", "fail", "pass", "fail", "fail", "fail"]);
  const rec = [{ seq: 1, type: "ai_verdict", id, date: "2026-01-05", test7: { conservative_value_per_share: 9 } }, { seq: 2, type: "ai_verdict", id, date: "2026-03-01", test7: t7 },
    { seq: 3, type: "split", id, date: "2026-02-01", ratio: 7 }, { seq: 4, type: "split", id, date: "2026-04-01", ratio: 2 }, { seq: 5, type: "split", id, date: "2026-05-01", ratio: 5 }, { seq: 6, type: "correction", target_seq: 5, cancels: true },
    { seq: 7, type: "correction", adds: "split", id, ex_date: "2026-06-01", ratio: 3 }, { seq: 8, type: "split", id: "CIK0000000002", date: "2026-06-02", ratio: 11 }, { seq: 9, type: "correction", target_seq: 4, replaces: { ratio: 4 } }];
  assert.deepEqual(storedTest7(rec, id), { t7, split: 12, researched: "2026-03-01" });
  assert.equal(storedTest7([...rec, { seq: 10, type: "ai_verdict", id, date: "2026-07-01", test7: { conservative_value_per_share: null } }], id), null); assert.equal(storedTest7([], id), null);
}
const letter = { type: "letter", year: 2025, text: "# Letter for 2025\n\n" + words.repeat(4) };
assert.equal(entryProblem(letter, now), null); assert.match(entryProblem({ ...letter, year: 2026 }, now), /finished/);
assert.match(letterProblem("Fine.\n\n[Say what went wrong.]\n"), /fill in/); assert.match(letterProblem("What your money did"), /your/);
assert.equal(letterProblem("Buffett said “your goal” once. See [1] too."), null);
console.log("desk writing: ok");
