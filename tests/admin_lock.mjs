// Owner desk sign-in: 3 wrong tries lock it, and parallel guesses can't share one counted try.
// Run: node tests/admin_lock.mjs (prints "ok" or throws). GitHub is mocked, with real sha checks.
import assert from "node:assert/strict";
process.env.ADMIN_PASSWORD = "correct horse battery"; process.env.ADMIN_PATH = "a".repeat(24); process.env.GITHUB_TOKEN = "t";
const files = {}; let n = 0, gate = null;
globalThis.fetch = async (url, opt = {}) => {
  const u = new URL(url), res = (status, j = {}) => ({ ok: status < 300, status, json: async () => j });
  if (u.pathname.includes("/git/ref/heads/")) return res(200);
  const p = decodeURIComponent(u.pathname.split("/contents/")[1]);
  if (!opt.method || opt.method === "GET") { const f = files[p]; if (gate) await gate; return f ? res(200, { content: f.content, sha: f.sha }) : res(404); }
  const b = JSON.parse(opt.body), cur = files[p];
  if ((cur && b.sha !== cur.sha) || (!cur && b.sha)) return res(409);
  if (cur === undefined && !b.sha && files[p]) return res(422);
  files[p] = { content: b.content, sha: "s" + ++n }; return res(200, { content: { sha: files[p].sha } });
};
const { default: h } = await import("../api/admin.js");
async function login(pw) {
  const out = {}; const r = { setHeader(k, v) { out[k] = v; }, status(c) { out.code = c; return this; }, send(s) { out.body = s; return this; }, end() { return this; } };
  await h({ method: "POST", query: { p: "a".repeat(24), action: "login" }, headers: { host: "x" }, body: { password: pw } }, r);
  return out;
}
const lock = () => JSON.parse(Buffer.from(files["desk/lock.json"].content, "base64").toString());
assert.equal((await login("no")).code, 401);
assert.equal((await login("no")).code, 401);
assert.equal((await login("correct horse battery")).code, 303);
assert.deepEqual(lock(), { fails: 0, until: 0 });
for (let i = 0; i < 3; i++) await login("no");
assert.ok(lock().until > Date.now());
assert.equal((await login("correct horse battery")).code, 429);
// Parallel guesses on one version: only one is counted, and only that one is compared.
files["desk/lock.json"] = { content: Buffer.from('{"fails":0,"until":0}').toString("base64"), sha: "base" };
let open; gate = new Promise(r => (open = r));
const batch = ["no", "no", "correct horse battery", "no"].map(login);
setTimeout(() => { gate = null; open(); }, 900);   // after every try has read the same version
const codes = (await Promise.all(batch)).map(o => o.code).sort();
assert.equal(codes.filter(c => c === 503).length, 3, "all but one racing try must be refused uncompared: " + codes);
assert.equal(codes.filter(c => c === 401 || c === 303).length, 1);
console.log("ok");
