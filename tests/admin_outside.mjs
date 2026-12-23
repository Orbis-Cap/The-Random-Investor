// The desk's "Finish the research with my own AI" card against an imitation of GitHub: only the signed-in owner gets the file,
// a wrong upload is turned away with a plain reason, a right one goes to the private branch, and nothing private to the public repo.
import "./_prompts_stub.mjs";
import assert from "node:assert/strict";
process.env.ADMIN_PASSWORD = "x".repeat(20); process.env.GITHUB_TOKEN = "t";
const PRIV = "Orbis-Cap/TRI-private", PUB = "Orbis-Cap/The-Random-Investor", ID = "CIK0009999999", CODE = "TRI-ABCDEFGH";
const files = new Map([
  [`${PRIV}|main|pending-runs/${ID}-entry.json`, "KEPT RESEARCH"],
  [`${PRIV}|main|pending-runs/${ID}-entry-file.txt`, "TRI PENDING WORK FILE " + CODE + "\n\nPRIVATE PROMPT"],
  [`${PRIV}|main|pending-runs/${ID}-entry-status.json`, JSON.stringify({ id: ID, kind: "entry", since: "2026-12-22T00:00:00Z", done: [], pending: [{ label: "Warren Bot", yours: true }], files: { x: 1 }, codes: [CODE], file: { name: "TRI-unfinished-ABCDEFGH-2026-12-23-0915UTC.txt", code: CODE } })]
]);
globalThis.fetch = async (url, opt = {}) => {
  const u = new URL(url), m = u.pathname.match(/^\/repos\/([^/]+\/[^/]+)\/(contents|git\/ref)\/?(.*)$/);
  const json = (s, j) => ({ ok: s < 300, status: s, json: async () => j, text: async () => typeof j === "string" ? j : JSON.stringify(j) });
  if (!m) return json(404, {});
  if (m[2] === "git/ref") return json(200, {});
  const [, repo, , p] = m, method = opt.method || "GET", b = opt.body ? JSON.parse(opt.body) : {}, key = `${repo}|${b.branch || u.searchParams.get("ref") || "main"}|${decodeURIComponent(p)}`;
  if (method === "PUT") { files.set(key, Buffer.from(b.content, "base64").toString()); return json(201, { commit: { sha: "x" } }); }
  if (files.has(key)) return /raw/.test(opt.headers?.Accept || "") ? json(200, files.get(key)) : json(200, { content: Buffer.from(files.get(key)).toString("base64"), sha: "s" });
  const kids = [...files.keys()].filter(k => k.startsWith(key + "/")).map(k => ({ name: k.split("/").pop(), type: "file" }));
  return kids.length ? json(200, kids) : json(404, {});
};
const A = await import("../api/admin.js");
const call = async (action, body, query = {}, cookie = "tri_admin=" + A.token(Date.now() + 60000), origin) => {
  let code, out; const head = {}, res = { setHeader(k, v) { head[k] = v; }, status(c) { code = c; return this; }, json(j) { out = j; return this; }, send(s) { out = s; return this; }, end() { return this; } };
  await A.default({ method: body ? "POST" : "GET", query: { action, ...query }, headers: { host: "h", cookie, ...(origin ? { origin } : {}) }, body }, res);
  return [code, out, head];
};
for (const [a, b] of [["outside"], ["outside-file"], ["outside-upload", { id: ID }]]) { const [c, o] = await call(a, b, { id: ID, kind: "entry" }, ""); assert.equal(c, 404); assert.ok(!String(o).includes("PRIVATE")); }   // signed out: a missing page
let [c, j, h] = await call("outside"); assert.equal(c, 200); assert.equal(j.jobs.length, 1); assert.equal(j.jobs[0].files, undefined);
[c, j, h] = await call("outside-file", null, { id: ID, kind: "entry" }); assert.equal(c, 200); assert.match(j, /PRIVATE PROMPT/);
assert.equal(h["Content-Disposition"], 'attachment; filename="TRI-unfinished-ABCDEFGH-2026-12-23-0915UTC.txt"'); assert.equal(h["Cache-Control"], "no-store");
[c] = await call("outside-file", null, { id: "../../x", kind: "entry" }); assert.equal(c, 400);
[c] = await call("outside-file", null, { id: ID, kind: "review" }); assert.equal(c, 404);
const good = `Done!\n\`\`\`json\n{"tri_answer": "${CODE}", "parts": {}}\n\`\`\``;
const no = async (b, re) => { const [c, j] = await call("outside-upload", { id: ID, kind: "entry", ai: "Claude Opus 5", texts: [good], ...b }); assert.equal(c, 400); assert.match(j.error, re); };
await no({ ai: "" }, /which AI/); await no({ texts: [] }, /Choose the answer/); await no({ texts: ["hello"] }, /asked format/);
await no({ texts: [files.get(`${PRIV}|main|pending-runs/${ID}-entry-file.txt`)] }, /not the AI's answer/);
await no({ texts: [good.replace(CODE, "TRI-ZZZZZZZZ")] }, /another company/); await no({ texts: ["x".repeat(3600000)] }, /too big/); await no({ kind: "writeups" }, /Nothing is waiting/);
[c] = await call("outside-upload", { id: ID, kind: "entry", ai: "Claude", texts: [good] }, {}, undefined, "https://evil.example"); assert.equal(c, 403);
assert.ok(![...files.keys()].some(k => k.includes("uploads") || k.startsWith(PUB)));
[c, j] = await call("outside-upload", { id: ID, kind: "entry", ai: "Claude Opus 5", texts: [good] }); assert.equal(c, 200); assert.equal(j.started, true);
const up = [...files.keys()].find(k => k.startsWith(`${PRIV}|comments|desk/uploads/${ID}-entry-`)); assert.equal(JSON.parse(files.get(up)).ai, "Claude Opus 5");
const pub = [...files.keys()].filter(k => k.startsWith(PUB)); assert.deepEqual(pub, [`${PUB}|main|requests/research/${ID}-own-entry.json`]);
assert.deepEqual(Object.keys(JSON.parse(files.get(pub[0]))).sort(), ["at", "id", "own"]);   // the public request holds no answer
[c, j] = await call("outside"); assert.equal(j.waiting.length, 1);
console.log("admin_outside ok");
