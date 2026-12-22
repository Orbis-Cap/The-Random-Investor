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
assert.deepEqual(callable(["gemini:a", "mistral:b", "openrouter:c"]), ["gemini:a", "openrouter:c"]);
assert.deepEqual(callable(undefined), []);
assert.equal(modelList(callable(["mistral:b"])).length, 1);
console.log("desk entries: ok");
