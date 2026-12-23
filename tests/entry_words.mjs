// Every entry of the record reads as plain words: named fields, no raw code.
import { readFileSync, readdirSync } from "node:fs";
import assert from "node:assert/strict";
globalThis.window = {};
await import("../site/js/entry.js");
const { rows, model } = window.TRI_ENTRY;
const files = ["events", "events/staging"].flatMap(d => { try { return readdirSync(d).filter(f => f.endsWith(".jsonl")).map(f => `${d}/${f}`); } catch { return []; } });
const entries = files.flatMap(f => readFileSync(f, "utf8").trim().split("\n").filter(Boolean).map(l => JSON.parse(l)));
assert(entries.length, "no entries found");
for (const e of entries) {
  const html = rows(e), names = [...html.matchAll(/<(?:td|dt)>([^<]*)<\/(?:td|dt)><(?:td|dd)>/g)].map(m => m[1]);
  assert(names.length >= Object.keys(e).length - 1, `entry ${e.seq}: a field is missing`);
  for (const n of names) assert(!/_/.test(n) || /\./.test(n), `entry ${e.seq}: field "${n}" has no plain name`);
  const text = html.replace(/<[^>]+>/g, " ");
  assert(!/&lt;=|&gt;=|\d\.\d{3,}%|\$[\d,]*[1-9][\d,]*\.\d{3,}/.test(text), `entry ${e.seq}: a raw figure or a line of code`);
  assert(!/\[object Object\]|\{&quot;|undefined|NaN/.test(html), `entry ${e.seq}: raw code in the text`);
}
const bad = rows({ type: "note", seq: 1, date: "2026-01-02", text: "<img src=x onerror=alert(1)>" });
assert(!bad.includes("<img"), "text from the record must be escaped");
assert.equal(model("openrouter:nvidia/nemotron-3-ultra-550b-a55b:free"), "Nemotron 3 Ultra");
const { money } = window.TRI_ENTRY;
assert.equal(money(7771091555.999999), "$7,771,091,556"); assert.equal(money(0.530001), "$0.53"); assert.equal(money(0.045), "$0.045");
assert.match(rows({ type: "x", growth_peer_median: 0.114671, taf_per_share: 0.000195 }), /11\.5%[^]*0\.000195/);
console.log(`${entries.length} entries read as plain words`);
