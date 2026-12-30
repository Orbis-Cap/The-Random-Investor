// The desk's retry AI choice and prompt checks (api/admin.js). No prompt text is involved.
import "./_prompts_stub.mjs";
import assert from "node:assert/strict";
process.env.ADMIN_PASSWORD = "x".repeat(20);
const { retryChoice, promptProblems } = await import("../api/admin.js");
const list = ["gemini:g1", "openrouter:big-70b"];
assert.deepEqual(retryChoice({}, list), { research_model: "", review_model: "" });
// critic 148: NVIDIA, Cloudflare and Groq can be chosen too; one model through two services is still one model
assert.deepEqual(retryChoice({ research_model: "nvidia:a/b", review_model: "cloudflare:@cf/x/y" }, ["nvidia:a/b", "cloudflare:@cf/x/y"]),
  { research_model: "nvidia:a/b", review_model: "cloudflare:@cf/x/y" });
assert.ok(retryChoice({ research_model: "nvidia:a/b", review_model: "openrouter:a/b:free" }, ["nvidia:a/b", "openrouter:a/b:free"]).error);
assert.ok(retryChoice({ research_model: "cloudflare:@cf/openai/gpt-oss-120b", review_model: "nvidia:openai/gpt-oss-120b" }, ["cloudflare:@cf/openai/gpt-oss-120b", "nvidia:openai/gpt-oss-120b"]).error);
assert.ok(retryChoice({ research_model: "groq:openai/gpt-oss-120b" }, ["groq:openai/gpt-oss-120b"]).error);   // never a whole company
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
