// Comments: votes (one per address per comment, toggle, own comment refused), replies (one level), counts.
// GitHub's contents API is faked in memory. Run: node tests/comments.mjs
import "./_prompts_stub.mjs";
import assert from "node:assert/strict";

process.env.GITHUB_TOKEN = "test-token-123456";
process.env.ADMIN_PATH = "a-long-secret-desk-path-0123";

delete process.env.GEMINI_API_KEY; delete process.env.OPENROUTER_API_KEY;
const files = new Map();   // path -> {text, sha}
let n = 0, puts = [], failNext = 0;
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
    puts.push(p);
    if (failNext) { failNext--; return res(403, { message: "secondary rate limit" }); }
    const b = JSON.parse(opt.body), f = files.get(p);
    if (f && b.sha !== f.sha) return res(409, {});
    files.set(p, { text: Buffer.from(b.content, "base64").toString("utf8"), sha: "s" + (++n) });
    return res(200, { commit: { sha: "c" + n } });
  }
  return res(405, {});
};

const crypto = await import("node:crypto");
const mod = await import("../api/comments.js");
const { default: handler, applyVote, netKey } = mod;

// IPv6 keys on the /64 one household gets; IPv4 and mapped IPv4 stay as they are
assert.equal(netKey("2001:db8:1:2:3:4:5:6"), netKey("2001:0db8:0001:0002::9"));
assert.equal(netKey("2001:db8:1:2::9"), "2001:db8:1:2::/64");
assert.notEqual(netKey("2001:db8:1:3::9"), netKey("2001:db8:1:2::9"));
assert.equal(netKey("::ffff:1.2.3.4"), "1.2.3.4");
assert.equal(netKey(" 1.2.3.4 "), "1.2.3.4");
assert.equal(netKey("fe80::1%eth0"), "fe80:0:0:0::/64");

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
// The salt never goes into git: an HMAC of the server's GitHub token
let r = await call("POST", { body: { action: "vote", thread: "general", id: "nosuch000", v: 1 }, ip: "3.3.3.3" });
assert.equal(r.code, 404);
assert.ok(![...files.keys()].some(k => /salt/.test(k)), "no salt file on the branch");
const SALT = crypto.createHmac("sha256", process.env.GITHUB_TOKEN).update("TRI|voter-salt").digest("hex");
const hashOf = ip => crypto.createHash("sha256").update(mod.netKey(ip) + "|" + SALT).digest("hex").slice(0, 16);
files.set("comments/general.jsonl", { text: JSON.stringify({ id: "abc123def", thread: "general", name: "A", body: "First comment here.", at: "2026-12-12T10:00:00Z", iph: hashOf(author) }) + "\n", sha: "s0" });

puts = [];
r = await call("POST", { body: { action: "vote", thread: "general", id: "abc123def", v: 1 } });
assert.equal(r.out.status, "voted"); assert.equal(r.out.u, 1);
assert.deepEqual(puts, ["comments/votes.json"], "a vote is one commit");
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
// A cold start doesn't reset who has voted
mod._setSalt(null); mod._resetVotes();
r = await call("POST", { body: { action: "vote", thread: "general", id: "abc123def", v: 1 } });
assert.equal(r.out.u, 2, "same voter after a cold start");
// Two addresses in the same IPv6 /64 are one voter
r = await call("POST", { body: { action: "vote", thread: "general", id: "abc123def", v: 1 }, ip: "2001:db8:aa:bb::1" });
assert.equal(r.out.u, 3);
await new Promise(s => setTimeout(s, 750));
r = await call("POST", { body: { action: "vote", thread: "general", id: "abc123def", v: 1 }, ip: "2001:db8:aa:bb:ffff::2" });
assert.equal(r.out.u, 3, "same /64, same voter");
await new Promise(s => setTimeout(s, 750));
r = await call("POST", { body: { action: "vote", thread: "general", id: "abc123def", v: 0 }, ip: "2001:db8:aa:bb::3" });
assert.equal(r.out.u, 2, "and it can take the vote back from another address in the /64");
// The hourly cap keeps the write budget for comments and the desk
const nh = JSON.parse(files.get("comments/votes.json").text).m.nh;
const cap = mod.VOTE_LIMITS.hour; mod.VOTE_LIMITS.hour = nh;
r = await call("POST", { body: { action: "vote", thread: "general", id: "abc123def", v: -1 }, ip: "4.4.4.4" });
assert.equal(r.code, 429); assert.match(r.out.error, /this hour/);
mod.VOTE_LIMITS.hour = cap;
// GitHub says slow down: votes rest instead of hammering it
failNext = 1;
r = await call("POST", { body: { action: "vote", thread: "general", id: "abc123def", v: -1 }, ip: "4.4.4.5" });
assert.equal(r.code, 503);
puts = [];
r = await call("POST", { body: { action: "vote", thread: "general", id: "abc123def", v: -1 }, ip: "4.4.4.6" });
assert.equal(r.code, 503); assert.match(r.out.error, /resting/); assert.deepEqual(puts, [], "no write while resting");
mod._resetVotes();
// Visitor text never addresses the visitor
const src = (await import("node:fs")).readFileSync(new URL("../api/comments.js", import.meta.url), "utf8");
for (const m of src.matchAll(/error: "([^"]+)"/g)) assert.ok(!/\b(you|your|you're|please)\b|try again/i.test(m[1]), "voice: " + m[1]);
r = await call("GET", { query: { thread: "general" } });
assert.deepEqual(r.out.votes, { abc123def: { u: 2, d: 0 } });
assert.ok(!JSON.stringify(r.out).includes(hashOf("1.2.3.4")), "who voted never leaves the server");

// Replies: need an existing parent, go through the moderator (none configured here, so held for the owner)
const reply = { thread: "general", name: "Bee", body: "A reply with some substance.", opened: Date.now() - 10000 };
r = await call("POST", { body: { ...reply, parent: "nosuch999" }, ip: "7.7.7.7" });
assert.equal(r.code, 400);
r = await call("POST", { body: { ...reply, parent: "abc123def" }, ip: "8.8.8.8" });
assert.equal(r.out.status, "held");
// Held comments are sealed at rest (the repo is public): nothing readable in the file, but the desk reads it back
const heldText = files.get("comments/held/general.jsonl").text;
assert.ok(!heldText.includes("substance") && !heldText.includes("Bee") && heldText.includes('"sealed":"v1.'));
const { unseal } = await import("../api/comments.js");
const held = heldText.trim().split("\n").map(l => unseal(JSON.parse(l)));
assert.equal(held.at(-1).parent, "abc123def");
assert.equal(held.at(-1).body, reply.body);
assert.equal(unseal({ sealed: "v1." + Buffer.from("x".repeat(40)).toString("base64") })._locked, true);   // tampered or wrong key: kept, marked locked, not a crash
// A changed desk address: rows stay locked (kept, never dropped) until the old one is given in DESK_KEY_OLD
const row0 = JSON.parse(heldText.trim().split("\n").at(-1)), oldPath = process.env.ADMIN_PATH;
process.env.ADMIN_PATH = "a-brand-new-desk-path-9876543";
assert.equal(unseal(row0)._locked, true);
process.env.DESK_KEY_OLD = oldPath;
assert.equal(unseal(row0).body, reply.body);
process.env.ADMIN_PATH = oldPath; delete process.env.DESK_KEY_OLD;

// Counts: rebuilt from the thread files the first time, then bumped
r = await call("GET", { query: { counts: "1" } });
assert.deepEqual(r.out.counts, { general: 1 });
await mod.bumpCount("general");
assert.equal(JSON.parse(files.get("comments/counts.json").text).general, 1 + 0, "a rebuild already holds the new comment");
await mod.bumpCount("general");
assert.equal(JSON.parse(files.get("comments/counts.json").text).general, 2);
console.log("comments: all checks passed");

// Text only: no HTML, images, embeds or hidden characters; any link sends the comment to the owner
{
  const k = new Set(["general"]), c = (body, name = "Ann Lee") => mod.check({ thread: "general", name, body, opened: Date.now() - 10000 }, k);
  for (const bad of ["see <b>this</b> now please", "look ![x](http://a/b.png) now", "<img src=x onerror=alert(1)>", "javascript:alert(1) in text", "data:image/png;base64,AAAA here", "hi\u200bthere hidden text", "flip \u2066this\u2069 around", "<!-- note --> hidden"])
    assert.ok(c(bad).err, bad);
  assert.ok(c("normal comment text", "www.spam.com").err);
  for (const ok of ["A < B and 3 > 2 is true", "Price was $3.50. Fine.", "Family \u{1F468}\u200D\u{1F469} emoji ok", "price<100 and debt<2x are fine", "\u0645\u06cc\u200c\u062e\u0648\u0627\u0647\u0645 text in Persian"]) assert.equal(c(ok).err, undefined, ok);
  assert.equal(c("see bit.ly/abc for gains").links, 1);
  assert.equal(c("visit https://example.org today").links >= 1, true);
  assert.equal(c("no links in this one at all").links, 0);
  assert.ok(c("Prepeepoopoo").err);                                  // a lone word never reaches the moderator
  assert.ok(c("A real comment about the moat", "1234").err);          // a name needs letters
  assert.equal(c("I like their moat here", "Ann").err, undefined);
  console.log("comments: text-only checks passed");
}
