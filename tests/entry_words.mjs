// Every entry of the record reads as plain words: named fields, no raw code. Reads entries as JSON lines from stdin.
import { readFileSync } from "node:fs";
import assert from "node:assert/strict";
globalThis.window = {};
await import("../site/js/entry.js");
const { rows, model } = window.TRI_ENTRY;
const entries = readFileSync(0, "utf8").trim().split("\n").map(l => JSON.parse(l));
for (const e of entries) {
  const html = rows(e), names = [...html.matchAll(/<(?:td|dt)>([^<]*)<\/(?:td|dt)><(?:td|dd)>/g)].map(m => m[1]);
  assert(names.length >= Object.keys(e).length - 1, `entry ${e.seq}: a field is missing`);
  for (const n of names) assert(!/_/.test(n) || /\./.test(n), `entry ${e.seq}: field "${n}" has no plain name`);
  assert(!/\[object Object\]|\{&quot;|undefined|NaN/.test(html), `entry ${e.seq}: raw code in the text`);
}
const bad = rows({ type: "note", seq: 1, date: "2026-01-02", text: "<img src=x onerror=alert(1)>" });
assert(!bad.includes("<img"), "text from the record must be escaped");
assert.equal(model("openrouter:nvidia/nemotron-3-ultra-550b-a55b:free"), "Nemotron 3 Ultra");
console.log(`${entries.length} entries read as plain words`);
