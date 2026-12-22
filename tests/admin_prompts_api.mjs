// The desk's prompt editor against an imitation of GitHub: sign-in, the checks on save, conflicts, back to the original,
// and the retry's AI choice. Prompt texts here are stand-ins.
import "./_prompts_stub.mjs";
import assert from "node:assert/strict";
process.env.ADMIN_PASSWORD = "x".repeat(20); process.env.GITHUB_TOKEN = "t";
const files = new Map();   // "repo|ref|path" -> { text, sha }
const put = (repo, ref, p, text) => files.set(`${repo}|${ref}|${p}`, { text, sha: "s" + Math.random().toString(36).slice(2) });
const PRIV = "Orbis-Cap/TRI-private", PUB = "Orbis-Cap/The-Random-Investor";
const index = { fields: { PARTS: "each heading", COMPANY: "name" }, max_chars: 1000,
  prompts: [{ name: "format", title: "Format editor", who: "x", fields: ["COMPANY", "PARTS"], required: ["PARTS"], shape: ['"items"'], verdict: false }] };
put(PRIV, "main", "prompts/index.json", JSON.stringify(index));
put(PRIV, "main", "prompts/format.txt", 'Original {{PARTS}} "items"');
put(PUB, "main", "site/data/site.json", JSON.stringify({ picks: [{ id: "CIK0000000001" }] }));
put(PUB, "main", "research/models-in-use.json", JSON.stringify({ chain: ["gemini:g1", "openrouter:big-70b", "openrouter:openrouter/free"] }));
const log = [];
globalThis.fetch = async (url, opt = {}) => {
  const u = new URL(url), m = u.pathname.match(/^\/repos\/([^/]+\/[^/]+)\/(contents|commits|git\/ref)\/?(.*)$/);
  const json = (s, j) => ({ ok: s < 300, status: s, json: async () => j });
  if (!m) return json(404, {});
  const [, repo, kind, p] = m, ref = u.searchParams.get("ref") || (opt.body ? JSON.parse(opt.body).branch : "main") || "main";
  if (kind === "git/ref") return json(200, {});
  if (kind === "commits") return json(200, log.filter(l => l.path === u.searchParams.get("path")).map(l => ({ sha: l.sha, commit: { message: l.msg, committer: { date: "2026-12-22T15:00:00Z" } } })));
  const key = `${repo}|${ref}|${decodeURIComponent(p)}`, method = opt.method || "GET";
  if (method === "GET") {
    if (files.has(key)) return json(200, { content: Buffer.from(files.get(key).text).toString("base64"), sha: files.get(key).sha });
    const kids = [...files.keys()].filter(k => k.startsWith(key + "/")).map(k => ({ name: k.split("/").pop(), type: "file" }));
    return kids.length ? json(200, kids) : json(404, {});
  }
  const b = JSON.parse(opt.body), cur = files.get(key);
  if ((cur && b.sha !== cur.sha) || (!cur && b.sha)) return json(409, {});
  log.push({ path: decodeURIComponent(p), msg: b.message, sha: "c".repeat(40) });
  if (method === "DELETE") { files.delete(key); return json(200, {}); }
  put(repo, b.branch, decodeURIComponent(p), Buffer.from(b.content, "base64").toString()); return json(201, { commit: { sha: "x" } });
};
const A = await import("../api/admin.js");
const call = async (action, method = "GET", body = null, query = {}) => {
  let code, out; const res = { setHeader() {}, status(c) { code = c; return this; }, json(j) { out = j; return this; }, send(s) { out = s; return this; }, end() { return this; } };
  await A.default({ method, query: { action, ...query }, headers: { host: "h", cookie: "tri_admin=" + A.token(Date.now() + 60000) }, body }, res);
  return [code, out];
};
// signed out: nothing
{ let code; await A.default({ method: "GET", query: { action: "prompts" }, headers: { host: "h" } }, { setHeader() {}, status(c) { code = c; return this; }, json() {}, send() {} }); assert.ok(code === 401 || code === 404); }
let [c, j] = await call("prompts"); assert.equal(c, 200); assert.equal(j.prompts[0].edited, false);
[c, j] = await call("prompt", "GET", null, { name: "format" }); assert.equal(j.original, 'Original {{PARTS}} "items"'); assert.equal(j.edited, null);
[c, j] = await call("prompt-save", "POST", { name: "format", text: "no parts", sha: "" }); assert.equal(c, 400); assert.match(j.error, /\{\{PARTS\}\} is missing/);
[c, j] = await call("prompt-save", "POST", { name: "format", text: 'Mine {{PARTS}} "items"\r\n', sha: "" }); assert.equal(c, 200); assert.equal(j.edited, true);
assert.equal(files.get(`${PRIV}|comments|desk/prompts/format.txt`).text, 'Mine {{PARTS}} "items"\n');   // private repo, desk branch
assert.ok(![...files.keys()].some(k => k.startsWith(PUB) && k.includes("prompt")));                       // nothing in the public repo
[c, j] = await call("prompt-save", "POST", { name: "format", text: 'Again {{PARTS}} "items"', sha: "stale" }); assert.equal(c, 409);
[c, j] = await call("prompt", "GET", null, { name: "format" }); assert.equal(j.history.length, 1);
[c, j] = await call("prompt-save", "POST", { name: "format", text: 'Original {{PARTS}} "items"', sha: j.sha }); assert.equal(j.edited, false);   // same as the original: no copy kept
assert.ok(!files.has(`${PRIV}|comments|desk/prompts/format.txt`));
[c, j] = await call("prompt", "GET", null, { name: "nope" }); assert.equal(c, 404);
// retry: no time limit, the AI choice is checked and passed on
[c, j] = await call("retry", "POST", { id: "CIK0000000001", research_model: "gemini:g1", review_model: "gemini:g1" }); assert.equal(c, 400);
[c, j] = await call("retry", "POST", { id: "CIK0000000001", research_model: "openrouter:openrouter/free" }); assert.equal(c, 400);
[c, j] = await call("retry", "POST", { id: "CIK0000000001", research_model: "gemini:g1", review_model: "openrouter:big-70b" }); assert.equal(c, 200);
const req = JSON.parse(files.get(`${PUB}|main|requests/research/CIK0000000001.json`).text);
assert.equal(req.research_model, "gemini:g1"); assert.equal(req.review_model, "openrouter:big-70b");
[c, j] = await call("retry", "POST", { id: "CIK0000000001" }); assert.equal(c, 409);   // one on its way already
files.delete(`${PUB}|main|requests/research/CIK0000000001.json`);
[c, j] = await call("retry", "POST", { id: "CIK0000000001" }); assert.equal(c, 200);   // pressed again at once: no waiting time
[c, j] = await call("models"); assert.deepEqual(j.research.map(m => m.spec), ["gemini:g1", "openrouter:big-70b"]);
console.log("admin prompts api ok");
