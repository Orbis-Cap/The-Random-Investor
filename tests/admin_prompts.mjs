// The desk's retry AI choice and prompt checks (api/admin.js). No prompt text is involved.
import "./_prompts_stub.mjs";
import assert from "node:assert/strict";
process.env.ADMIN_PASSWORD = "x".repeat(20);
const { retryChoice, promptProblems } = await import("../api/admin.js");
const list = ["gemini:g1", "openrouter:big-70b"];
assert.deepEqual(retryChoice({}, list), { research_model: "", review_model: "" });
assert.deepEqual(retryChoice({ research_model: "auto", review_model: "openrouter:big-70b" }, list), { research_model: "", review_model: "openrouter:big-70b" });
assert.match(retryChoice({ research_model: "gemini:g1", review_model: "gemini:g1" }, list).error, /different AI/);
assert.match(retryChoice({ research_model: "gemini:other" }, list).error, /isn't on the research list/);
assert.match(retryChoice({ review_model: "x; rm" }, list).error, /isn't on the research list/);
const p = { required: ["PARTS"], shape: ['"items"'], fields: ["PARTS", "COMPANY"] };
const fields = { PARTS: "each heading", COMPANY: "the name" };
assert.deepEqual(promptProblems(p, fields, 100, 'Edit {{PARTS}} {{COMPANY}} "items"'), []);
const errs = promptProblems(p, fields, 20, "{{NOPE}} " + "x".repeat(30));
assert.ok(errs.some(e => e.includes("{{PARTS}} is missing")) && errs.some(e => e.includes('"items"')) && errs.some(e => e.includes("{{NOPE}} isn't")) && errs.some(e => e.includes("limit")));
console.log("admin prompts ok");
