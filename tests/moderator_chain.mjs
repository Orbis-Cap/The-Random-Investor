// The moderator tries the whole model chain and rests models that said busy.
// Run: node tests/moderator_chain.mjs
import "./_prompts_stub.mjs";
import assert from "node:assert/strict";
const { moderate, _resetResting } = await import("../api/comments.js");
const busy = Object.assign(new Error("429"), { status: 429 });
let calls = [];
const ask = async spec => { calls.push(spec); if (spec !== "openrouter:d") throw busy; return '{"decision":"approve","why":"fine"}'; };
const specs = ["gemini:a", "gemini:b", "openrouter:c", "openrouter:d", "openrouter:e"];
let m = await moderate({ name: "A", body: "x" }, ask, specs);
assert.equal(m.decision, "approve"); assert.equal(m.model, "openrouter:d");
assert.deepEqual(calls, ["gemini:a", "gemini:b", "openrouter:c", "openrouter:d"]);
calls = [];
m = await moderate({ name: "A", body: "x" }, ask, specs);
assert.deepEqual(calls, ["openrouter:d"], "busy models rest for a while");
_resetResting(); calls = [];
const none = await moderate({ name: "A", body: "x" }, async s => { calls.push(s); throw busy; }, specs);
assert.equal(none.decision, "hold");
assert.equal(calls.length, 5);
console.log("moderator chain: ok");
