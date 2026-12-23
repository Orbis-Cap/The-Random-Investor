// The desk refuses an entry that could never be recorded, and only offers models it can call. Run: node tests/admin_entry.mjs
import assert from "node:assert/strict";
import { entryProblem } from "../api/admin.js";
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
const letter = { type: "letter", year: 2025, text: "# Letter for 2025\n\n" + words.repeat(4) };
assert.equal(entryProblem(letter, now), null); assert.match(entryProblem({ ...letter, year: 2026 }, now), /finished/);
assert.match(letterProblem("Fine.\n\n[Say what went wrong.]\n"), /fill in/); assert.match(letterProblem("What your money did"), /your/);
assert.equal(letterProblem("Buffett said “your goal” once. See [1] too."), null);
console.log("desk writing: ok");
