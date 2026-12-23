// Comments: votes (one per address per comment, toggle, own comment refused), replies (one level), counts.
// GitHub's contents API is faked in memory. Run: node tests/comments.mjs
import "./_prompts_stub.mjs";
import assert from "node:assert/strict";

process.env.GITHUB_TOKEN = "test-token-123456";
process.env.ADMIN_PATH = "a-long-secret-desk-path-0123";

delete process.env.GEMINI_API_KEY; delete process.env.OPENROUTER_API_KEY;
const files = new Map();   // path -> {text, sha}
let n = 0, puts = [], failNext = 0, failOn = "";
globalThis.fetch = async (url, opt = {}) => {
  const u = new URL(url), m = u.pathname.match(/\/contents\/(.+)$/), method = opt.method || "GET";
  const res = (status, body) => ({ ok: status < 300, status, json: async () => body, text: async () => JSON.stringify(body) });
  if (u.pathname.includes("/git/ref/heads/")) return res(200, { object: { sha: "x" } });
  if (u.pathname.endsWith("/issues")) return res(200, []);
  if (!m) return res(404, {});
  const p = decodeURIComponent(m[1]);
  if (method === "GET") {
    if (p === "comments/held") return res(200, [...files.keys()].filter(k => k.startsWith(p + "/")).map(k => ({ type: "file", name: k.split("/").pop(), path: k })));
    if (p === "comments") return res(200, [...files.keys()].filter(k => /^comments\/[^/]+\.jsonl$/.test(k)).map(k => ({ type: "file", name: k.split("/").pop(), path: k })));
    const f = files.get(p);
    return f ? res(200, { content: Buffer.from(f.text).toString("base64"), sha: f.sha }) : res(404, {});
  }
  if (method === "PUT") {
    puts.push(p);
    if (p === failOn) return res(500, {});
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
// The salt goes into git only locked, and survives a change of the GitHub token or of the desk's address
let r = await call("POST", { body: { action: "vote", thread: "general", id: "nosuch000", v: 1 }, ip: "3.3.3.3" });
assert.equal(r.code, 404);
const SALT = crypto.createHmac("sha256", process.env.GITHUB_TOKEN).update("TRI|voter-salt").digest("hex"), SALT_FILE = "comments/voter-salt.json";
assert.deepEqual([...files.keys()].filter(k => /salt/.test(k)), [SALT_FILE]);
assert.deepEqual(Object.keys(JSON.parse(files.get(SALT_FILE).text)), ["token", "desk"]);
assert.ok(!files.get(SALT_FILE).text.includes(SALT), "the salt is never readable on the branch");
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
// A new GitHub token, then a new desk address, then both at once with the old address kept in DESK_KEY_OLD: still the same voter
{
  const was = { ...process.env }, again = async why => {
    mod._setSalt(null); mod._resetVotes(); await new Promise(s => setTimeout(s, 750));
    const x = await call("POST", { body: { action: "vote", thread: "general", id: "abc123def", v: 1 } }); assert.equal(x.out.u, 2, why);
  };
  process.env.GITHUB_TOKEN = "a-new-token-654321"; await again("same voter after a new GitHub token");
  process.env.ADMIN_PATH = "another-long-secret-desk-path-9"; await again("same voter after a new desk address");
  process.env.GITHUB_TOKEN = "a-third-token-111"; process.env.DESK_KEY_OLD = process.env.ADMIN_PATH; process.env.ADMIN_PATH = "a-third-long-secret-desk-path-7"; await again("same voter after both");
  // Both changed with nothing kept: the stored salt is left as it is, for when the old key is put back
  const file = files.get(SALT_FILE); delete process.env.DESK_KEY_OLD; process.env.GITHUB_TOKEN = "lost"; process.env.ADMIN_PATH = "lost-long-secret-desk-path-00000";
  const err = console.error; console.error = () => {}; mod._setSalt(null); await call("POST", { body: { action: "vote", thread: "general", id: "nosuch000", v: 1 } }); console.error = err;
  assert.equal(files.get(SALT_FILE), file);
  // Storage that can't be read is an error, not a new salt
  const real = globalThis.fetch; globalThis.fetch = async (u, o) => String(u).includes("voter-salt") ? { ok: false, status: 502, json: async () => ({}) } : real(u, o);
  mod._setSalt(null); assert.equal((await call("POST", { body: { action: "vote", thread: "general", id: "abc123def", v: 1 } })).code, 503); globalThis.fetch = real;
  process.env.GITHUB_TOKEN = was.GITHUB_TOKEN; process.env.ADMIN_PATH = was.ADMIN_PATH; mod._setSalt(SALT); mod._resetVotes();
}
// A reply while storage can't be read: told so, not that the comment has gone, and the next try needn't wait
{
  const real = globalThis.fetch, reply = () => call("POST", { body: { thread: "general", name: "Ravi", body: "A reply that waits for storage.", parent: "abc123def", spent: 20000 }, ip: "44.0.0.1" });
  globalThis.fetch = async (u, o = {}) => /contents\/comments\/general\.jsonl/.test(String(u)) && (o.method || "GET") === "GET" ? { ok: false, status: 502, json: async () => ({}) } : real(u, o);
  for (let i = 0; i < 2; i++) { const x = await reply(); assert.equal(x.code, 503); assert.match(x.out.error, /couldn't reach its storage/); }
  globalThis.fetch = real;
}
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

// Nothing a person wrote is dropped behind a "Thanks": a quick send, a page left open for days, a wrong clock or a browser
// that fills in every field all reach the owner's desk or the moderator.
{
  const { default: admin } = await import("../api/admin.js");
  const heldRows = () => (files.get("comments/held/general.jsonl")?.text || "").trim().split("\n").filter(Boolean).map(l => mod.unseal(JSON.parse(l)));
  const post = (b, ip) => call("POST", { body: { thread: "general", name: "Dee", ...b }, ip });
  const last = () => heldRows().at(-1);
  let q = await post({ body: "Sent in a hurry, but real.", spent: 1500 }, "20.0.0.1");
  assert.equal(q.out.status, "held"); assert.equal(last().body, "Sent in a hurry, but real."); assert.match(last().mod.why, /four seconds/);
  q = await post({ body: "The browser filled in every field.", spent: 60000, website: "https://dee.example" }, "20.0.0.2");
  assert.equal(last().body, "The browser filled in every field."); assert.match(last().mod.why, /hidden from people/);
  q = await post({ body: "This page sat open for three days.", spent: 3 * 86400000 }, "20.0.0.3");
  assert.equal(last().body, "This page sat open for three days."); assert.match(last().mod.why, /No moderator answered/, "a page left open goes to the moderator like any other");
  q = await post({ body: "An old page with a clock set wrong.", opened: Date.now() + 3600000 }, "20.0.0.4");
  assert.equal(last().body, "An old page with a clock set wrong.");
  q = await post({ body: "No form at all, perhaps a bot." }, "20.0.0.5");
  assert.equal(last().body, "No form at all, perhaps a bot.");
  // Bot-like comments have their own daily tally, and past it the sender is told the truth
  const day = [...files.keys()].find(k => k.startsWith("comments/daily/")), t0 = JSON.parse(files.get(day).text);
  assert.equal(t0._odd, 4);
  files.set(day, { text: JSON.stringify({ ...t0, _odd: 60 }), sha: "d1" });
  const before = heldRows().length;
  q = await post({ body: "One bot-like comment too many.", spent: 10 }, "20.0.0.6");
  assert.equal(q.code, 429); assert.match(q.out.error, /^Not sent/); assert.equal(heldRows().length, before);
  q = await post({ body: "A person can still post today.", spent: 20000 }, "20.0.0.7");
  assert.equal(q.out.status, "held"); assert.equal(heldRows().length, before + 1);
  // Report: flags a published comment for the desk. It stays up, one report per address, and nothing private leaves the server
  process.env.ADMIN_PASSWORD = "a-long-test-password-123"; delete process.env.ADMIN_PASSWORD_HASH;
  const { token } = await import("../api/admin.js");
  const desk = async (method, action, body) => { let code = 0, out = null; const res = { status: c => { code = c; return res; }, json: o => { out = o; return res; }, setHeader: () => {} };
    await admin({ method, query: { action }, headers: { host: "h", origin: "https://h", cookie: "tri_admin=" + token(Date.now() + 60000) }, body }, res); return { code, out }; };
  const act = (comment, decision) => desk("POST", "moderate", { thread: "general", comment, decision });
  {   // a company with two kinds of share has a dot in its id: its comments are read and approved like any other
    const thread = "CIK0001067983-BRK.B", c = { id: "dot111aaa", thread, name: "Dot", body: "Held on a B share.", at: "2026-12-12T12:00:00Z" };
    files.set(`comments/held/${thread}.jsonl`, { text: JSON.stringify(c) + "\n" + JSON.stringify({ ...c, id: "dot222bbb" }) + "\n", sha: "sd" });
    assert.ok((await desk("GET", "held")).out.comments.some(x => x.thread === thread));
    assert.equal((await desk("POST", "moderate", { thread, comment: c.id, decision: "approve" })).out.result, "approved");
    assert.match(files.get(`comments/${thread}.jsonl`).text, /Held on a B share/);
    for (const bad of ["../desk", "..", "a/b"]) assert.notEqual((await desk("POST", "moderate", { thread: bad, comment: c.id, decision: "approve" })).code, 200);
    files.delete(`comments/held/${thread}.jsonl`); files.delete(`comments/${thread}.jsonl`);
  }
  const rep = (id, ip, thread = "general") => call("POST", { body: { action: "report", thread, id }, ip });
  const reported = async () => (await desk("GET", "held")).out.comments.filter(c => c.reported);
  const reports = () => JSON.parse(files.get("comments/reports.json").text);
  const pub = files.get("comments/general.jsonl"), rowB = { id: "bbb222ccc", thread: "general", parent: "abc123def", name: "B", body: "Second one, a reply.", at: "2026-12-12T11:00:00Z", iph: hashOf("9.9.9.8") };
  files.set("comments/general.jsonl", { text: pub.text + JSON.stringify(rowB) + "\n", sha: "sb" });
  assert.deepEqual(await reported(), [], "no reports file yet");
  assert.equal((await rep("nosuch999", "30.0.0.1")).code, 404);
  assert.equal((await rep("abc123def", "30.0.0.1", "nosuch")).code, 400);
  assert.equal((await rep("__proto__", "30.0.0.1")).code, 400);
  assert.ok(!files.has("comments/reports.json"), "nothing is saved for a comment that isn't there");
  q = await rep("abc123def", "30.0.0.1");
  assert.equal(q.out.status, "reported"); assert.match(q.out.message, /stays up/);
  puts = []; q = await rep("abc123def", "30.0.0.1");
  assert.equal(q.out.status, "reported"); assert.deepEqual(puts, [], "the same address again saves nothing");
  await rep("abc123def", author);
  r = await call("GET", { query: { thread: "general" } });
  assert.ok(r.out.comments.some(c => c.id === "abc123def"), "a reported comment stays up");
  assert.ok(!/report|iph/.test(JSON.stringify(r.out)), "reports never leave the server");
  let list = await reported();
  assert.equal(list.length, 1); assert.equal(list[0].body, "First comment here.");
  assert.equal(list[0].reported.times, 2); assert.equal(list[0].reported.own, true); assert.equal(list[0].reported.read, false);
  assert.ok(!JSON.stringify(list).includes(hashOf("30.0.0.1")));
  // Approve again: off the desk, still on the page, and later reports don't bring it back
  assert.equal((await act("bbb222ccc", "remove")).out.result, "already handled", "a comment nobody reported can't be taken down");
  assert.equal((await act("abc123def", "keep")).out.result, "kept");
  assert.deepEqual(await reported(), []);
  puts = []; q = await rep("abc123def", "30.0.0.2");
  assert.equal(q.out.status, "reported"); assert.match(q.out.message, /already read/); assert.deepEqual(puts, []);
  assert.deepEqual(await reported(), []);
  // Remove: off the page and out of the count; the other comment stays
  await rep("bbb222ccc", "30.0.0.3");
  list = await reported(); assert.equal(list[0].reported.own, false); assert.equal(list[0].reply, true);
  const n0 = JSON.parse(files.get("comments/counts.json").text).general;
  assert.equal((await act("bbb222ccc", "remove")).out.result, "removed");
  assert.ok(!files.get("comments/general.jsonl").text.includes("bbb222ccc") && files.get("comments/general.jsonl").text.includes("abc123def"));
  assert.equal(JSON.parse(files.get("comments/counts.json").text).general, n0 - 1);
  assert.deepEqual(await reported(), []); assert.deepEqual(reports().t, {});
  assert.equal((await act("bbb222ccc", "remove")).out.result, "already handled");
  // Removing a comment takes its replies with it, and their reports; nothing is left standing alone
  {
    const row = (id, parent) => ({ id, thread: "general", ...(parent ? { parent } : {}), name: "N " + id, body: "Words about " + id, at: "2026-12-13T10:00:00Z", iph: "z" });
    const was = files.get("comments/general.jsonl").text;
    files.set("comments/general.jsonl", { text: was + [row("ppp111"), row("rrr111", "ppp111"), row("rrr222", "ppp111")].map(x => JSON.stringify(x) + "\n").join(""), sha: "sp" });
    files.set("comments/counts.json", { text: JSON.stringify({ general: 10 }), sha: "cc" });
    q = await post({ body: "A late reply to that comment.", spent: 20000, parent: "ppp111" }, "31.0.0.1");
    const late = last().id;
    await rep("ppp111", "31.0.0.2"); await rep("rrr111", "31.0.0.2");
    assert.equal((await reported()).find(c => c.id === "ppp111").replies, 2);
    assert.ok(!(await desk("GET", "held")).out.comments.find(c => c.id === late).gone);
    assert.equal((await act("ppp111", "remove")).out.result, "removed");
    assert.equal(files.get("comments/general.jsonl").text, was);
    assert.equal(JSON.parse(files.get("comments/counts.json").text).general, 7);
    assert.deepEqual(await reported(), []); assert.deepEqual(reports().t, {});
    // A held reply to it can only be rejected now, and one that slipped in at the same moment isn't shown
    assert.equal((await desk("GET", "held")).out.comments.find(c => c.id === late).gone, true);
    let a = await act(late, "approve"); assert.equal(a.code, 502); assert.match(a.out.error, /only be rejected/);
    assert.equal((await act(late, "reject")).out.result, "rejected");
    files.set("comments/general.jsonl", { text: was + JSON.stringify(row("rrr333", "ppp111")) + "\n", sha: "sq" }); mod._clearMemo();
    assert.ok(!(await call("GET", { query: { thread: "general" } })).out.comments.some(c => c.id === "rrr333"));
    files.set("comments/general.jsonl", { text: was, sha: "sr" }); mod._clearMemo();
  }
  // Limits: a day's reports per address and in all, and GitHub asking for a rest
  files.set("comments/general.jsonl", { text: files.get("comments/general.jsonl").text + JSON.stringify({ ...rowB, id: "ccc333ddd" }) + "\n", sha: "sc" });
  const lim = { ...mod.REPORT_LIMITS };
  mod.REPORT_LIMITS.day = reports().m.nd; assert.equal((await rep("ccc333ddd", "30.0.0.4")).code, 429);
  mod.REPORT_LIMITS.day = lim.day; mod.REPORT_LIMITS.perVoterDay = 1; assert.equal((await rep("ccc333ddd", "30.0.0.1")).code, 429);
  mod.REPORT_LIMITS.perVoterDay = lim.perVoterDay; assert.deepEqual(await reported(), []);
  failNext = 1; assert.equal((await rep("ccc333ddd", "30.0.0.4")).code, 503);
  puts = []; assert.equal((await rep("ccc333ddd", "30.0.0.4")).code, 503); assert.deepEqual(puts, []);
  mod._resetVotes();
  // A damaged reports file is an error on the desk, never "nothing is waiting"
  const good = files.get("comments/reports.json"); files.set("comments/reports.json", { text: "{oops", sha: "bad" });
  assert.equal((await desk("GET", "held")).code, 502); files.set("comments/reports.json", good);
  // Held comments still work as before
  const h0 = heldRows()[0].id, times = () => files.get("comments/general.jsonl").text.split(h0).length - 1, n1 = JSON.parse(files.get("comments/counts.json").text).general;
  // The comment is posted, then clearing it from the desk fails: a second Approve finishes the job and posts nothing twice
  failOn = "comments/held/general.jsonl";
  assert.equal((await act(h0, "approve")).code, 502); assert.equal(times(), 1); assert.ok(heldRows().some(c => c.id === h0));
  failOn = "";
  assert.equal((await act(h0, "approve")).out.result, "approved"); assert.equal(times(), 1); assert.ok(!heldRows().some(c => c.id === h0));
  assert.equal(JSON.parse(files.get("comments/counts.json").text).general, n1 + 1);
  assert.ok(files.get("comments/general.jsonl").text.includes(h0));
  await rep(h0, "30.0.0.5"); assert.equal((await reported())[0].reported.read, true);
  console.log("comments: nothing is dropped, and reports work");
}
