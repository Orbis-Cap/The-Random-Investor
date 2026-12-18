// Owner desk sign-in with ADMIN_PASSWORD_HASH (owner, 18 Dec: never hold or compare the password in plain form).
// Run: node tests/admin_hash.mjs (prints "ok" or throws). GitHub is mocked.
import assert from "node:assert/strict";
const { hashPassword, checkPassword } = await import("../api/admin.js");
const pw = "correct horse battery staple";
const h = hashPassword(pw);
assert.match(h, /^scrypt\$32768\$8\$1\$[A-Za-z0-9_-]{22}\$[A-Za-z0-9_-]{86}$/);
assert.ok(!h.includes(pw));
assert.notEqual(hashPassword(pw), h, "each hash gets its own salt");
assert.ok(checkPassword(pw, h));
assert.ok(!checkPassword(pw + "x", h));
assert.ok(!checkPassword(pw, "scrypt$1024$1$1$" + h.split("$").slice(4).join("$")), "weak settings are refused");
assert.ok(!checkPassword(pw, "not a hash"));

// Sign-in uses the hash, and the plain ADMIN_PASSWORD is ignored once the hash is set.
process.env.ADMIN_PASSWORD_HASH = h; process.env.ADMIN_PASSWORD = "an old plain password, ignored";
process.env.ADMIN_PATH = "a".repeat(24); process.env.GITHUB_TOKEN = "t";
const files = {}; let n = 0;
globalThis.fetch = async (url, opt = {}) => {
  const u = new URL(url), res = (status, j = {}) => ({ ok: status < 300, status, json: async () => j });
  if (u.pathname.includes("/git/ref/heads/")) return res(200);
  const p = decodeURIComponent(u.pathname.split("/contents/")[1]);
  if (!opt.method || opt.method === "GET") { const f = files[p]; return f ? res(200, { content: f.content, sha: f.sha }) : res(404); }
  const b = JSON.parse(opt.body); files[p] = { content: b.content, sha: "s" + ++n }; return res(200, { content: { sha: files[p].sha } });
};
const { default: handler } = await import("../api/admin.js");
async function call(query, body, cookie) {
  const out = { headers: {} };
  const r = { setHeader(k, v) { out.headers[k] = v; }, status(c) { out.code = c; return this; }, send(s) { out.body = s; return this; }, json(j) { out.body = j; return this; }, end() { return this; } };
  await handler({ method: body ? "POST" : "GET", query: { p: "a".repeat(24), ...query }, headers: { host: "x", cookie: cookie || "" }, body }, r);
  return out;
}
assert.equal((await call({ action: "login" }, { password: "an old plain password, ignored" })).code, 401);
const ok = await call({ action: "login" }, { password: pw });
assert.equal(ok.code, 303);
const cookie = ok.headers["Set-Cookie"].split(";")[0];
const made = await call({ action: "makehash" }, { password: "a brand new long passphrase" }, cookie);
assert.equal(made.code, 200);
const newHash = /<code>([^<]+)<\/code>/.exec(made.body)[1];
assert.ok(checkPassword("a brand new long passphrase", newHash));
assert.ok(!made.body.includes("a brand new long passphrase"), "the page never shows the password back");
assert.equal(made.headers["Cache-Control"], "no-store");
assert.equal((await call({ action: "makehash" }, { password: "x".repeat(20) })).code, 401, "signed out can't use it");
console.log("ok");
