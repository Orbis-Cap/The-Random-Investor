// Comments: votes (one per address per comment, toggle, own comment refused), replies (one level), counts.
// GitHub's contents API is faked in memory. Run: node tests/comments.mjs
import assert from "node:assert/strict";

process.env.GITHUB_TOKEN = "test-token-123456";
delete process.env.GEMINI_API_KEY; delete process.env.OPENROUTER_API_KEY;
const files = new Map();   // path -> {text, sha}
let n = 0;
globalThis.fetch = async (url, opt = {}) => {
  const u = new URL(url), m = u.pathname.match(/\/contents\/(.+)$/), method = opt.method || "GET";
  const res = (status, body) => ({ ok: status < 300, status, json: async () => body, text: async () => JSON.stringify(body) });
  if (u.pathname.includes("/git/ref/heads/")) return res(200, { object: { sha: "x" } });
  if (u.pathname.endsWith("/issues")) return res(200, []);
  if (!m) return res(404, {});
  const p = decodeURIComponent(m[1]);
  if (method === "GET") {
    if (p === "comments") return res(200, [...files.keys()].filter(k => /^comments\/[^/]+\.jsonl$/.test(k)).map(k => ({ type: "file", name: k.split("/").pop(), path: k })));
    const f = files.get(p);
    return f ? res(200, { content: Buffer.from(f.text).toString("base64"), sha: f.sha }) : res(404, {});
  }
  if (method === "PUT") {
    const b = JSON.parse(opt.body), f = files.get(p);
    if (f && b.sha !== f.sha) return res(409, {});
    files.set(p, { text: Buffer.from(b.content, "base64").toString("utf8"), sha: "s" + (++n) });
    return res(200, { commit: { sha: "c" + n } });
  }
  return res(405, {});
};

const mod = await import("../api/comments.js");
const { default: handler, applyVote } = mod;

// applyVote: toggle and switch
const v = {};
assert.deepEqual(applyVote(v, "a", "p1", 1), { u: 1, d: 0 });
assert.deepEqual(applyVote(v, "a", "p1", 1), { u: 1, d: 0 });      // the same vote twice counts once
assert.deepEqual(applyVote(v, "a", "p1", -1), { u: 0, d: 1 });     // switched
assert.deepEqual(applyVote(v, "a", "p2", -1), { u: 0, d: 2 });
assert.deepEqual(applyVote(v, "a", "p1", 0), { u: 0, d: 1 });      // taken back

const call = async (method, { query = {}, body = null, ip = "1.2.3.4" } = {}) => {
  let code = 0, out = null;
  const res = { status: c => { code = c; return res; }, json: o => { out = o; return res; }, setHeader: () => {} };
  await handler({ method, query, body, headers: { "x-forwarded-for": ip } }, res);
  return { code, out };
};

// An approved comment by someone else, in the general thread
const author = "9.9.9.9";
const crypto = await import("node:crypto");
const hashOf = ip => crypto.createHash("sha256").update(ip + "|" + process.env.GITHUB_TOKEN.slice(-12)).digest("hex").slice(0, 16);
files.set("comments/general.jsonl", { text: JSON.stringify({ id: "abc123def", thread: "general", name: "A", body: "First comment here.", at: "2026-12-12T10:00:00Z", iph: hashOf(author) }) + "\n", sha: "s0" });

let r = await call("POST", { body: { action: "vote", thread: "general", id: "abc123def", v: 1 } });
assert.equal(r.out.status, "voted"); assert.equal(r.out.u, 1);
await new Promise(s => setTimeout(s, 750));
r = await call("POST", { body: { action: "vote", thread: "general", id: "abc123def", v: 1 } });
assert.equal(r.out.u, 1, "one vote per address");
await new Promise(s => setTimeout(s, 750));
r = await call("POST", { body: { action: "vote", thread: "general", id: "abc123def", v: 1 }, ip: "5.5.5.5" });
assert.equal(r.out.u, 2, "another address counts");
r = await call("POST", { body: { action: "vote", thread: "general", id: "abc123def", v: 1 }, ip: author });
assert.equal(r.code, 400, "no voting for your own comment");
r = await call("POST", { body: { action: "vote", thread: "general", id: "nosuch999", v: 1 }, ip: "6.6.6.6" });
assert.equal(r.code, 404);
r = await call("GET", { query: { thread: "general" } });
assert.deepEqual(r.out.votes, { abc123def: { u: 2, d: 0 } });
assert.ok(!JSON.stringify(r.out).includes(hashOf("1.2.3.4")), "who voted never leaves the server");

// Replies: need an existing parent, go through the moderator (none configured here, so held for the owner)
const reply = { thread: "general", name: "Bee", body: "A reply with some substance.", opened: Date.now() - 10000 };
r = await call("POST", { body: { ...reply, parent: "nosuch999" }, ip: "7.7.7.7" });
assert.equal(r.code, 400);
r = await call("POST", { body: { ...reply, parent: "abc123def" }, ip: "8.8.8.8" });
assert.equal(r.out.status, "held");
const held = files.get("comments/held/general.jsonl").text.trim().split("\n").map(JSON.parse);
assert.equal(held.at(-1).parent, "abc123def");

// Counts: rebuilt from the thread files the first time, then bumped
r = await call("GET", { query: { counts: "1" } });
assert.deepEqual(r.out.counts, { general: 1 });
await mod.bumpCount("general");
assert.equal(JSON.parse(files.get("comments/counts.json").text).general, 1 + 0, "a rebuild already holds the new comment");
await mod.bumpCount("general");
assert.equal(JSON.parse(files.get("comments/counts.json").text).general, 2);
console.log("comments: all checks passed");
