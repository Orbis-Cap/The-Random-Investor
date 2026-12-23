// Vercel function: self-hosted comments with AI moderation.
//
//   GET  /api/comments?thread=general        approved comments for one thread (newest last), with replies and vote counts
//   GET  /api/comments?counts=1               { counts: {thread: number of comments, replies included} }
//   GET  /api/comments?status=1               { enabled } so the page knows whether to open the form
//   POST /api/comments  {thread, name, body, website, spent, parent?}   a comment, or a reply when parent is set
//   POST /api/comments  {action: "vote", thread, id, v: 1 | -1 | 0}      thumbs up, thumbs down, or take it back
//   POST /api/comments  {action: "report", thread, id}                   flags a comment for the owner to read again
//
// Reports: one per comment per address, kept in comments/reports.json with the hashed address. A reported comment stays
// up until the owner presses Approve again or Remove on the desk, so nobody can hide a comment by reporting it. Its text
// can't change, so once approved again, later reports of it are not listed any more. 20 a day per address, 100 in all.
//
// Votes: one per comment per address (hashed with a server-only salt, never stored plain;
// IPv6 counts by its /64, which is what one home or phone gets); voting again changes or withdraws it.
// 200 votes a day per address, 150 an hour and 2,000 a day in all, one commit per vote, and votes rest
// for 15 minutes if GitHub says slow down, so a vote flood can't eat the write budget that comments,
// counts and the owner desk share. Replies go through the same checks, moderator and limits as
// comments, and sit one level under the comment they answer.
//
// Comments are kept as JSON lines in this repo, on their own branch ("comments", which Vercel never
// deploys, so comments can't use up the deploy allowance): comments/<thread>.jsonl (approved) and
// comments/held/<thread>.jsonl (waiting for the owner). Nothing goes to a third-party comment service.
// Every new comment is read by a free AI moderator first (Gemini, then OpenRouter): sexual or NSFW
// content, hate, harassment, threats, spam and other people's private details are turned away;
// anything the AI isn't sure of, or any comment when no AI answers, waits for the owner.
//
// Vercel env vars (server only, never in the browser):
//   GITHUB_TOKEN        fine-grained token, this repo only, Contents: read and write, Issues: read and write
//   GEMINI_API_KEY      and/or OPENROUTER_API_KEY
//   TRI_REPO            optional, default Orbis-Cap/The-Random-Investor
import { readFile } from "node:fs/promises";
import { createHash, createHmac, randomBytes, createCipheriv, createDecipheriv } from "node:crypto";
import path from "node:path";
import { load as loadPrompt, render } from "./_prompts.js";

const REPO = process.env.TRI_REPO || "Orbis-Cap/The-Random-Investor";            // the public record (issues)
// Comments, votes, held comments and the owner desk's files live in a PRIVATE repository;
// the record's own repository is public.
export const DATA_REPO = process.env.TRI_DATA_REPO || "Orbis-Cap/TRI-private";
const GH = "https://api.github.com";
const AUTHOR = { name: "Orbis-Cap", email: "367696448+Orbis-Cap@users.noreply.github.com" };
export const BRANCH = process.env.TRI_COMMENTS_BRANCH || "comments";
const recent = new Map();   // per warm instance: hashed address -> last post time
// Reads for visitors are kept for 20 seconds in each warm instance, so a flood of page loads (or URLs with junk added
// to skip the CDN cache) can't spend the GitHub token's hourly allowance that comments, votes and the owner desk share.
const memo = new Map();
async function cached(key, fn, ms = 20000) {
  const hit = memo.get(key);
  if (hit && Date.now() - hit.at < ms) return hit.v;
  const v = await fn();
  if (memo.size > 2000) memo.clear();
  memo.set(key, { at: Date.now(), v });
  return v;
}
export const _clearMemo = () => memo.clear();   // tests

const gh = (p, opt = {}) => fetch(GH + p, { ...opt, headers: { Authorization: `Bearer ${process.env.GITHUB_TOKEN}`, Accept: "application/vnd.github+json",
  "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "tri-comments", ...(opt.headers || {}) } });

async function getFile(p) {
  const r = await gh(`/repos/${DATA_REPO}/contents/${p}?ref=${BRANCH}`);
  if (r.status === 404) return { text: "", sha: null };
  if (!r.ok) throw new Error("storage read " + r.status);
  const j = await r.json();
  if (!j.content && j.size > 0) {                    // over 1 MB the contents API leaves content empty: read it raw
    const raw = await gh(`/repos/${DATA_REPO}/contents/${p}?ref=${BRANCH}`, { headers: { Accept: "application/vnd.github.raw" } });
    if (!raw.ok) throw new Error("storage read " + raw.status);
    return { text: await raw.text(), sha: j.sha };
  }
  return { text: Buffer.from(j.content || "", "base64").toString("utf8"), sha: j.sha };
}

// One person on IPv6 usually holds a whole /64, so limits and votes key on that prefix, not the full address.
export function netKey(ip) {
  ip = String(ip || "").trim().replace(/%.*$/, "").replace(/^\[|\]$/g, "");
  const v4 = ip.match(/^(?:::ffff:)?(\d{1,3}(?:\.\d{1,3}){3})$/i);
  if (v4) return v4[1];
  if (!ip.includes(":")) return ip;
  const [h, t] = ip.includes("::") ? ip.split("::") : [ip, null];
  const a = h ? h.split(":") : [], b = t ? t.split(":") : [];
  const full = t === null ? a : [...a, ...Array(Math.max(0, 8 - a.length - b.length)).fill("0"), ...b];
  return full.slice(0, 4).map(x => (parseInt(x || "0", 16) || 0).toString(16)).join(":") + "::/64";
}

// Salt for the hashed addresses. It must never change, or everyone could vote and report again. It is worked out once from
// the server's GitHub token and then kept in the private repository, never readable there: locked twice, with a key from the
// GitHub token and with the desk's key (or address). Either one opens it, so replacing one of them changes nothing, and the
// lock that no longer fits is made again. Storage that can't be read is an error, never a reason for a new salt.
const SALT_FILE = "comments/voter-salt.json";
const tokenKey = () => createHash("sha256").update("TRI|salt-lock|" + process.env.GITHUB_TOKEN).digest();
let salt = null;
async function voterSalt() {
  if (salt) return salt;
  if (!process.env.GITHUB_TOKEN) throw new Error("no salt");
  const first = createHmac("sha256", process.env.GITHUB_TOKEN).update("TRI|voter-salt").digest("hex");
  for (let i = 0; i < 3; i++) {
    const { text, sha } = await getFile(SALT_FILE);
    let kept = {}; try { kept = JSON.parse(text || "{}"); } catch { /* unreadable: left as it is */ }
    const byToken = openWith(tokenKey(), kept.token), desk = readKeys(), byDesk = desk.map(k => openWith(k, kept.desk)).find(Boolean), v = byToken || byDesk;
    if (text && !v) { console.error("the voter salt can't be opened: both its keys have changed"); return (salt = first); }
    if (v && byToken && (!desk.length || openWith(desk[0], kept.desk))) return (salt = v);
    const now = v || first, body = { message: "Voter salt, locked [skip ci]", branch: BRANCH, author: AUTHOR, committer: AUTHOR, ...(sha ? { sha } : {}),
      content: Buffer.from(JSON.stringify({ token: lockWith(tokenKey(), now), ...(desk.length ? { desk: lockWith(desk[0], now) } : {}) }) + "\n").toString("base64") };
    await ensureBranch();
    const r = await gh(`/repos/${DATA_REPO}/contents/${SALT_FILE}`, { method: "PUT", body: JSON.stringify(body), headers: { "Content-Type": "application/json" } });
    if (r.ok) return (salt = now);
    if (r.status !== 409 && r.status !== 422) return now;   // right for this visitor; saved on a later try
  }
  throw new Error("storage busy");
}
export const _setSalt = v => { salt = v; };   // tests

let branchReady = false;
async function ensureBranch() {                       // made from main the first time a comment arrives
  if (branchReady) return;
  if ((await gh(`/repos/${DATA_REPO}/git/ref/heads/${BRANCH}`)).ok) { branchReady = true; return; }
  const main = await (await gh(`/repos/${DATA_REPO}/git/ref/heads/main`)).json();
  const r = await gh(`/repos/${DATA_REPO}/git/refs`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ref: `refs/heads/${BRANCH}`, sha: main.object.sha }) });
  if (!r.ok && r.status !== 422) throw new Error("branch " + r.status);
  branchReady = true;
}

// The repo is public, so held comments and the owner's desk files are sealed (AES-256-GCM) before they are
// stored; everything else on the branch is public anyway. The key is DESK_KEY if set, otherwise derived from
// ADMIN_PATH. Rows written before sealing are read as they are. Reading also tries DESK_KEY_OLD (comma-separated
// earlier values of DESK_KEY or ADMIN_PATH), so changing the desk address never loses notes; a row no key opens
// is kept exactly as stored (rewrites carry it along) and the desk counts it, so nothing is dropped silently.
const PRIVATE = p => p.startsWith("comments/held/") || p.startsWith("desk/");
const keyOf = k => createHash("sha256").update("TRI|desk-seal|" + k).digest();
const deskKey = () => {
  const k = process.env.DESK_KEY || process.env.ADMIN_PATH;
  if (!k) throw new Error("no desk key");
  return keyOf(k);
};
const readKeys = () => [process.env.DESK_KEY, process.env.ADMIN_PATH, ...String(process.env.DESK_KEY_OLD || "").split(",")].map(x => (x || "").trim()).filter(Boolean).map(keyOf);
function lockWith(key, text) {
  const iv = randomBytes(12), c = createCipheriv("aes-256-gcm", key, iv), ct = Buffer.concat([c.update(text, "utf8"), c.final()]);
  return "v1." + Buffer.concat([iv, c.getAuthTag(), ct]).toString("base64");
}
function openWith(key, sealed) {   // null if this key doesn't fit
  try {
    const b = Buffer.from(sealed.slice(3), "base64"), d = createDecipheriv("aes-256-gcm", key, b.subarray(0, 12));
    d.setAuthTag(b.subarray(12, 28));
    return Buffer.concat([d.update(b.subarray(28)), d.final()]).toString("utf8");
  } catch { return null; }
}
export const seal = obj => ({ sealed: lockWith(deskKey(), JSON.stringify(obj)) });
export function unseal(row) {
  if (!row || typeof row.sealed !== "string") return row;
  for (const k of readKeys()) { const t = openWith(k, row.sealed); if (t !== null) return JSON.parse(t); }
  return { _locked: true, sealed: row.sealed };
}
export const locked = rows => rows.filter(x => x && x._locked).length;
const store = (p, x) => JSON.stringify(x && x._locked ? { sealed: x.sealed } : PRIVATE(p) ? seal(x) : x);

export async function writeLines(p, rows, sha, message) {
  const body = { message, content: Buffer.from(rows.map(x => store(p, x) + "\n").join("")).toString("base64"), branch: BRANCH, author: AUTHOR, committer: AUTHOR };
  if (sha) body.sha = sha;
  const r = await gh(`/repos/${DATA_REPO}/contents/${p}`, { method: "PUT", body: JSON.stringify(body), headers: { "Content-Type": "application/json" } });
  return r;
}
export { getFile, gh, lines, ensureBranch };

async function appendLine(p, obj, message) {
  await ensureBranch();
  for (let i = 0; i < 4; i++) {                       // another comment may land at the same moment
    const { text, sha } = await getFile(p);
    const body = { message, content: Buffer.from(text + store(p, obj) + "\n").toString("base64"), branch: BRANCH, author: AUTHOR, committer: AUTHOR };
    if (sha) body.sha = sha;
    const r = await gh(`/repos/${DATA_REPO}/contents/${p}`, { method: "PUT", body: JSON.stringify(body), headers: { "Content-Type": "application/json" } });
    if (r.ok) { memo.clear(); return; }
    if (r.status !== 409 && r.status !== 422) throw new Error("storage write " + r.status);
    await new Promise(s => setTimeout(s, 400 * (i + 1)));
  }
  throw new Error("storage busy");
}

function lines(t) { return _lines(t); }
const _lines = t => t.split("\n").filter(Boolean).map(l => { try { return unseal(JSON.parse(l)); } catch { return null; } }).filter(Boolean);
const publicView = c => ({ id: c.id, name: c.name, body: c.body, at: c.at, ...(c.parent ? { parent: c.parent } : {}) });

// A reply is only shown under its comment: one that arrived just as its comment was removed stays off the page.
export const together = rows => { const ids = new Set(rows.map(c => c.id)); return rows.filter(c => !c.parent || ids.has(c.parent)); };

// comments/counts.json: {thread: approved comments, replies included}. Built from the thread files the first time.
export async function bumpCount(thread, by = 1) {
  await ensureBranch();
  for (let i = 0; i < 4; i++) {
    const f = await getFile("comments/counts.json");
    let counts;
    try { counts = f.text ? JSON.parse(f.text) : null; } catch { counts = null; }
    if (!counts) { counts = await rebuildCounts(); if (by) counts[thread] = Math.max(0, (counts[thread] || 0)); by = 0; }  // the rebuild already holds it
    counts[thread] = Math.max(0, (counts[thread] || 0) + by);
    const body = { message: `Comment count ${thread} [skip ci]`, content: Buffer.from(JSON.stringify(counts)).toString("base64"), branch: BRANCH, author: AUTHOR, committer: AUTHOR };
    if (f.sha) body.sha = f.sha;
    const r = await gh(`/repos/${DATA_REPO}/contents/comments/counts.json`, { method: "PUT", body: JSON.stringify(body), headers: { "Content-Type": "application/json" } });
    if (r.ok) { memo.clear(); return counts; }
    if (r.status !== 409 && r.status !== 422) return counts;
    await new Promise(s => setTimeout(s, 300 * (i + 1)));
  }
}
async function rebuildCounts() {
  const r = await gh(`/repos/${DATA_REPO}/contents/comments?ref=${BRANCH}`);
  const out = {};
  if (!r.ok) return out;
  for (const f of (await r.json()).filter(f => f.type === "file" && f.name.endsWith(".jsonl")))
    out[f.name.slice(0, -6)] = together(lines((await getFile(f.path)).text)).length;
  return out;
}
async function readCounts() {
  const f = await getFile("comments/counts.json");
  try { if (f.text) return JSON.parse(f.text); } catch {}
  return rebuildCounts();
}

// One thread's votes: {commentId: {u, d, by: {hashed address: 1 | -1}}}. Only u and d leave the server.
export function applyVote(votes, id, voter, v) {
  const e = votes[id] || (votes[id] = { u: 0, d: 0, by: {} });
  const was = e.by[voter] || 0;
  if (was === 1) e.u--; else if (was === -1) e.d--;
  if (v === 1) e.u++; else if (v === -1) e.d++;
  if (v) e.by[voter] = v; else delete e.by[voter];
  e.u = Math.max(0, e.u); e.d = Math.max(0, e.d);
  return { u: e.u, d: e.d };
}
const tally = votes => Object.fromEntries(Object.entries(votes || {}).map(([k, e]) => [k, { u: e.u || 0, d: e.d || 0 }]));

async function threads() {
  try {
    const site = JSON.parse(await readFile(path.join(process.cwd(), "site", "data", "site.json"), "utf8"));
    return new Set(["general", ...site.picks.map(p => p.id)]);
  } catch { return new Set(["general"]); }
}

async function chain() {
  try {
    const m = JSON.parse(await readFile(path.join(process.cwd(), "research", "models-in-use.json"), "utf8"));
    const c = m.chain || [];
    // Every model in the chain, Gemini first: on a busy day the first few are often out of quota while
    // later ones still answer.
    const can = [...c.filter(x => x.startsWith("gemini:")), ...c.filter(x => x.startsWith("openrouter:"))];
    return can.length ? can : ["openrouter:openrouter/free"];
  } catch { return ["openrouter:openrouter/free"]; }
}

// The moderator's prompt is in the private repo (api/_prompts.js, "moderator"): visitors can't read how it judges. If it
// can't be read, moderate() holds the comment for the owner; it never approves without it.
const PROMPT = (t, c) => render(t, { NAME: tagSafe(c.name), COMMENT: tagSafe(c.body) });
// A comment can't close its own <comment> tag and talk to the moderator as if outside it
const tagSafe = s => String(s ?? "").replace(/</g, "‹").replace(/>/g, "›");

async function ask(spec, prompt) {
  const [prov, model] = [spec.slice(0, spec.indexOf(":")), spec.slice(spec.indexOf(":") + 1)];
  const ctl = AbortSignal.timeout(8000);
  if (prov === "gemini" && process.env.GEMINI_API_KEY) {
    const r = await fetch(`https://generativelanguage.googleapis.com/v1beta/models/${model}:generateContent`, { method: "POST", signal: ctl,
      headers: { "Content-Type": "application/json", "x-goog-api-key": process.env.GEMINI_API_KEY },
      body: JSON.stringify({ contents: [{ parts: [{ text: prompt }] }], generationConfig: { temperature: 0, responseMimeType: "application/json" } }) });
    if (!r.ok) throw Object.assign(new Error(spec + " " + r.status), { status: r.status });
    return (await r.json()).candidates[0].content.parts[0].text;
  }
  if (prov === "openrouter" && process.env.OPENROUTER_API_KEY) {
    const r = await fetch("https://openrouter.ai/api/v1/chat/completions", { method: "POST", signal: ctl,
      headers: { "Content-Type": "application/json", Authorization: "Bearer " + process.env.OPENROUTER_API_KEY },
      body: JSON.stringify({ model, temperature: 0, response_format: { type: "json_object" }, messages: [{ role: "user", content: prompt }] }) });
    if (!r.ok) throw Object.assign(new Error(spec + " " + r.status), { status: r.status });
    return (await r.json()).choices[0].message.content;
  }
  throw new Error(spec + " not configured");
}

// A model that said "busy" or "out of quota" (429/503) or timed out is skipped for a while on this instance,
// so each comment doesn't wait on the same dead ends. The whole read stops before the function's 30 s limit.
const resting = new Map();   // spec -> until (ms)
export const _resetResting = () => resting.clear();   // tests
export async function moderate(c, askFn = ask, specs = null, budgetMs = 22000) {
  const end = Date.now() + budgetMs;
  let tmpl;
  try { tmpl = await loadPrompt("moderator.txt"); }
  catch { return { decision: "hold", why: "The moderator's instructions couldn't be read, so the owner reads it first.", model: null }; }
  for (const spec of specs || await chain()) {
    if (Date.now() > end) break;
    if ((resting.get(spec) || 0) > Date.now()) continue;
    try {
      let t = String(await askFn(spec, PROMPT(tmpl, c))).trim().replace(/^```(json)?|```$/g, "");
      const j = JSON.parse(t.slice(t.indexOf("{"), t.lastIndexOf("}") + 1));
      if (["approve", "reject", "hold"].includes(j.decision)) return { decision: j.decision, why: String(j.why || "").slice(0, 200), model: spec };
    } catch (e) {   // try the next model
      if (e && (e.status === 429 || e.status === 503 || e.name === "TimeoutError" || e.name === "AbortError")) resting.set(spec, Date.now() + 5 * 60000);
    }
  }
  return { decision: "hold", why: "No moderator answered, so the owner reads it first.", model: null };
}

// Anything that looks like a link: a scheme, www., or a bare domain such as example.com or bit.ly/x.
// Links are never clickable on the site, and a comment with any link waits for the owner (see the handler).
const LINK_SRC = String.raw`(?:\b[a-z][a-z0-9+.-]*:\/\/|\bwww\.|\b[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:com|net|org|io|co|ly|gg|me|xyz|info|biz|ru|cn|tk|top|app|dev|site|online|link|click|shop|live|tv|us|uk|in|gov|edu|ai|eu|de|fr|ca|au|ws|to|cc|pw|su|ml|ga|cf|gq|zip|mov)\b|\b[a-z0-9-]+\.[a-z]{2,6}\/[^\s]*)`;
const LINK = new RegExp(LINK_SRC, "i"), LINK_G = new RegExp(LINK_SRC, "gi");
export function check(b, known) {
  const name = String(b.name || "").replace(/\s+/g, " ").trim(), body = String(b.body || "").replace(/\r/g, "").trim();
  const thread = String(b.thread || "");
  if (!known.has(thread)) return { err: "That thread doesn't exist." };
  if (name.length < 2 || name.length > 40) return { err: "Names run 2 to 40 characters." };
  if (body.length < 10 || body.length > 2000) return { err: "A comment runs 10 to 2,000 characters. Charlie managed in fewer." };
  const both = name + "\n" + body;
  if (/<\/?[a-z][a-z0-9-]*[\s>\/]|<[!?]/i.test(both) || /!\[[^\]]*\]\(|\bdata:[a-z]+\/|\bjavascript:/i.test(both)) return { err: "Plain text only: no HTML, images or embeds." };
  if (/[\u200B\u202A-\u202E\u2060-\u2064\u2066-\u2069\uFEFF]/.test(both)) return { err: "Plain text only: hidden characters aren't allowed." };
  if (LINK.test(name)) return { err: "Names can't contain links." };
  if (!/\p{L}{2,}/u.test(name)) return { err: "A name needs a few letters." };
  // A few real words at least: a lone word or noise never reaches the moderator
  const words = (body.match(/\p{L}{2,}/gu) || []).length;
  if (words < 3) return { err: "Say a little more: a few words at least." };
  const links = (body.match(LINK_G) || []).length;
  // Signs of a bot, which a person can also show (a quick paste, a browser that fills in every field), so these are kept
  // for the owner and never dropped. The page sends how long its form was open (spent): a visitor's clock can be wrong.
  const took = b.spent != null ? Number(b.spent) : b.opened ? Date.now() - Number(b.opened) : NaN;
  const odd = b.website ? "A field that is hidden from people was filled in, so it may be a bot." : !(took >= 4000) ? "It was sent within four seconds of the page opening, so it may be a bot." : "";
  return { name, body, thread, links, odd };
}
const ODD_PER_DAY = 60;   // held without the AI's reading, on a tally of their own, so a bot can't fill the day's 300 for people

const voted = new Map();   // per warm instance: voter -> last vote time
let restUntil = 0;          // per warm instance: GitHub said slow down, so votes rest and the budget stays with comments and the desk
export const VOTE_LIMITS = { perVoterDay: 200, hour: 150, day: 2000, restMs: 15 * 60000 };
export const _resetVotes = () => { voted.clear(); restUntil = 0; };   // tests
// comments/votes.json: {t: {thread: {id: {u, d, by}}}, m: {day, nd, per: {voter: n}, hour, nh}}. One file, so a vote is one commit.
async function readVotes() {
  const f = await getFile("comments/votes.json");
  let all = {}; try { all = JSON.parse(f.text || "{}"); } catch {}
  all.t = all.t || {}; all.m = all.m || {};
  return { all, sha: f.sha };
}
async function vote(req, res, b, voter) {
  const thread = String(b.thread || ""), id = String(b.id || ""), v = Number(b.v);
  if (![1, -1, 0].includes(v) || !/^[a-z0-9]{6,30}$/.test(id) || !(await threads()).has(thread)) return res.status(400).json({ error: "That vote didn't make sense." });
  const now = Date.now();
  if (now < restUntil) return res.status(503).json({ error: "Voting is resting for a few minutes. Comments come first." });
  if (now - (voted.get(voter) || 0) < 700) return res.status(429).json({ error: "Too fast. The thumbs need a breather." });
  voted.set(voter, now);
  try {
    const shown = lines((await getFile(`comments/${thread}.jsonl`)).text);
    if (!shown.some(x => x.id === id)) return res.status(404).json({ error: "That comment isn't there." });
    if (shown.some(x => x.id === id && x.iph === voter) && v) return res.status(400).json({ error: "Votes for one's own comment don't count." });
    const day = new Date(now).toISOString().slice(0, 10), hour = new Date(now).toISOString().slice(0, 13);
    await ensureBranch();
    for (let i = 0; i < 4; i++) {                       // two votes at once: re-read and try again
      const { all, sha } = await readVotes();
      const m = all.m.day === day ? all.m : { day, nd: 0, per: {} };
      if (all.m.hour !== hour) { m.hour = hour; m.nh = 0; } else { m.hour = hour; m.nh = all.m.nh || 0; }
      if ((m.per[voter] || 0) >= VOTE_LIMITS.perVoterDay) return res.status(429).json({ error: "That's 200 votes today. Tomorrow is another day." });
      if (m.nd >= VOTE_LIMITS.day) return res.status(429).json({ error: "Voting is full for today. It reopens tomorrow." });
      if (m.nh >= VOTE_LIMITS.hour) return res.status(429).json({ error: "Voting is full for this hour. It reopens on the hour." });
      const tv = all.t[thread] = all.t[thread] || {};
      const t = applyVote(tv, id, voter, v);
      m.per[voter] = (m.per[voter] || 0) + 1; m.nd++; m.nh++; all.m = m;
      const body = { message: `Vote on ${thread} [skip ci]`, content: Buffer.from(JSON.stringify(all)).toString("base64"), branch: BRANCH, author: AUTHOR, committer: AUTHOR };
      if (sha) body.sha = sha;
      const r = await gh(`/repos/${DATA_REPO}/contents/comments/votes.json`, { method: "PUT", body: JSON.stringify(body), headers: { "Content-Type": "application/json" } });
      if (r.ok) { memo.clear(); return res.status(200).json({ status: "voted", id, ...t, v }); }
      if (r.status === 403 || r.status === 429) { restUntil = Date.now() + VOTE_LIMITS.restMs; throw new Error("rate " + r.status); }
      if (r.status !== 409 && r.status !== 422) throw new Error("storage " + r.status);
      await new Promise(s => setTimeout(s, 300 * (i + 1)));
    }
    throw new Error("busy");
  } catch { return res.status(503).json({ error: "The vote didn't go through. It usually clears in a minute." }); }
}

export const REPORT_LIMITS = { perVoterDay: 20, day: 100 };
// comments/reports.json: {t: {thread: {id: {at, by: [hashed address]}}}, kept: {thread: {id: when approved again}}, m: {day, nd, per}}
export async function readReports() {
  const f = await getFile("comments/reports.json");
  const all = f.text ? JSON.parse(f.text) : {};       // a damaged file is an error, never "nothing was reported"
  all.t = all.t || {}; all.kept = all.kept || {}; all.m = all.m || {};
  return { all, sha: f.sha };
}
// Changes the reports file, reading it again if something else was saved meanwhile. change(all) returns false for "nothing to save".
export async function editReports(change, message) {
  await ensureBranch();
  for (let i = 0; i < 4; i++) {
    const { all, sha } = await readReports();
    if (change(all) === false) return;
    const body = { message: message + " [skip ci]", content: Buffer.from(JSON.stringify(all)).toString("base64"), branch: BRANCH, author: AUTHOR, committer: AUTHOR };
    if (sha) body.sha = sha;
    const r = await gh(`/repos/${DATA_REPO}/contents/comments/reports.json`, { method: "PUT", body: JSON.stringify(body), headers: { "Content-Type": "application/json" } });
    if (r.ok) return;
    if (r.status === 403 || r.status === 429) restUntil = Date.now() + VOTE_LIMITS.restMs;
    if (r.status !== 409 && r.status !== 422) throw new Error("GitHub said " + r.status);
    await new Promise(s => setTimeout(s, 300 * (i + 1)));
  }
  throw new Error("storage busy");
}
async function report(req, res, b, voter) {
  const thread = String(b.thread || ""), id = String(b.id || "");
  if (!/^[a-z0-9]{6,30}$/.test(id) || !(await threads()).has(thread)) return res.status(400).json({ error: "That report didn't make sense." });
  if (Date.now() < restUntil) return res.status(503).json({ error: "Reports are resting for a few minutes." });
  try {
    if (!lines((await getFile(`comments/${thread}.jsonl`)).text).some(x => x.id === id)) return res.status(404).json({ error: "That comment isn't there." });
    let full = "", first = false, kept = false;
    await editReports(all => {
      full = ""; first = false; kept = Boolean(all.kept[thread]?.[id]);
      const e = all.t[thread]?.[id];
      if (kept || e?.by.includes(voter)) return false;
      const day = new Date().toISOString().slice(0, 10), m = all.m = all.m.day === day ? all.m : { day, nd: 0, per: {} };
      if ((m.per[voter] || 0) >= REPORT_LIMITS.perVoterDay) full = "That's 20 reports today, which is the limit. It reopens tomorrow.";
      else if (m.nd >= REPORT_LIMITS.day) full = "Reports are full for today. They reopen tomorrow.";
      if (full) return false;
      m.per[voter] = (m.per[voter] || 0) + 1; m.nd++;
      first = !e;
      if (e) e.by.push(voter); else (all.t[thread] ||= {})[id] = { at: new Date().toISOString(), by: [voter] };
    }, `Comment reported on ${thread}`);
    if (full) return res.status(429).json({ error: full });
    if (first) await tellOwner();
    return res.status(200).json({ status: "reported", id, message: kept ? "I have already read this one again and kept it." : "Thanks. It stays up until I have read it." });
  } catch { return res.status(503).json({ error: "The report didn't go through. It usually clears in a minute." }); }
}
// One open "comments are waiting" issue at a time: the owner gets one email, not one per comment.
async function tellOwner() {
  const open = await gh(`/repos/${REPO}/issues?state=open&labels=comment-held&per_page=1`).then(r => r.ok ? r.json() : []).catch(() => []);
  if (!open.length) await gh(`/repos/${REPO}/issues`, { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ title: "Comments are waiting for the owner", labels: ["comment-held"],
      body: "The AI moderator held at least one comment, or a visitor reported one. They are listed on the owner desk, under Comments. Close this issue once the desk is clear; the next one opens a new issue." }) }).catch(() => {});
}

export default async function handler(req, res) {
  const on = Boolean(process.env.GITHUB_TOKEN);
  if (req.method === "GET") {
    if (req.query?.status) { res.setHeader("Cache-Control", "public, s-maxage=300"); return res.status(200).json({ enabled: on }); }
    if (req.query?.counts) {
      if (!on) return res.status(200).json({ counts: {} });
      res.setHeader("Cache-Control", "public, s-maxage=30, stale-while-revalidate=60");
      try { return res.status(200).json({ counts: await cached("counts", readCounts) }); } catch { return res.status(200).json({ counts: {}, note: "storage unavailable" }); }
    }
    const thread = String(req.query?.thread || "general");
    if (!on || !(await threads()).has(thread)) return res.status(200).json({ comments: [], note: "no thread to read" });
    res.setHeader("Cache-Control", "public, s-maxage=15, stale-while-revalidate=30");
    try {
      const [cs, vf] = await cached("t|" + thread, () => Promise.all([getFile(`comments/${thread}.jsonl`), readVotes()]));
      return res.status(200).json({ comments: together(lines(cs.text)).map(publicView), votes: tally(vf.all.t[thread] || {}) });
    } catch { return res.status(200).json({ comments: [], note: "storage unavailable" }); }
  }
  if (req.method !== "POST") return res.status(405).json({ error: "GET or POST" });
  res.setHeader("Cache-Control", "no-store");
  if (!on) return res.status(503).json({ error: "Comments aren't switched on yet." });
  let b;
  try { b = typeof req.body === "string" ? JSON.parse(req.body || "{}") : (req.body || {}); } catch { return res.status(400).json({ error: "That didn't arrive as a comment." }); }
  const ip0 = netKey(String(req.headers["x-forwarded-for"] || "").split(",")[0]);
  let voter;
  try { voter = createHash("sha256").update(ip0 + "|" + await voterSalt()).digest("hex").slice(0, 16); }
  catch { return res.status(503).json({ error: "The comment box couldn't reach its storage. It usually clears in a minute." }); }
  if (!b || typeof b !== "object") return res.status(400).json({ error: "That didn't arrive as a comment." });
  if (b.action === "vote") return vote(req, res, b, voter);
  if (b.action === "report") return report(req, res, b, voter);
  const c = check(b, await threads());
  if (c.err) return res.status(400).json({ error: c.err });

  const iph = voter;
  const now = Date.now();
  if (now - (recent.get(iph) || 0) < 60000) return res.status(429).json({ error: "One comment a minute. Good thoughts keep." });
  const day = new Date(now).toISOString().slice(0, 10), dayPath = `comments/daily/${day}.json`;
  const daily = await getFile(dayPath).catch(() => ({ text: "", sha: null }));
  let counts = {}; try { counts = JSON.parse(daily.text || "{}"); } catch {}
  if ((counts[iph] || 0) >= 10) return res.status(429).json({ error: "Ten comments a day is the limit, across all threads. Even Charlie stopped talking eventually." });
  if (c.odd && (counts._odd || 0) >= ODD_PER_DAY) return res.status(429).json({ error: "Not sent. Too many comments that look automatic came in today, and this one looked like them. It reopens tomorrow." });
  if (!c.odd && (counts._all || 0) >= 300) return res.status(429).json({ error: "The comment box is full for today. It reopens tomorrow." });
  recent.set(iph, now);
  const count = async () => {                         // one small file a day: hashed address -> comments sent
    counts[iph] = (counts[iph] || 0) + 1; const k = c.odd ? "_odd" : "_all"; counts[k] = (counts[k] || 0) + 1;
    await ensureBranch();
    const body = { message: `Comment count ${day} [skip ci]`, content: Buffer.from(JSON.stringify(counts)).toString("base64"), branch: BRANCH, author: AUTHOR, committer: AUTHOR };
    if (daily.sha) body.sha = daily.sha;
    await gh(`/repos/${DATA_REPO}/contents/${dayPath}`, { method: "PUT", body: JSON.stringify(body), headers: { "Content-Type": "application/json" } }).catch(() => {});
  };
  await count().catch(() => {});                      // the tally is a limit, not the comment: storage trouble shows below

  // A reply answers an approved comment in the same thread, one level deep (a reply to a reply joins its comment)
  let parent = null;
  if (b.parent) {
    let shown;
    try { shown = lines((await getFile(`comments/${c.thread}.jsonl`)).text); }
    catch { recent.delete(iph); return res.status(503).json({ error: "Not sent: the comment box couldn't reach its storage. It usually clears in a minute." }); }
    const p = shown.find(x => x.id === String(b.parent));
    if (!p) return res.status(400).json({ error: "That comment has gone, so the reply has nowhere to sit." });
    parent = p.parent || p.id;
  }
  // Every comment is read by the AI moderator. One with a link is never posted straight away: if the
  // moderator lets it through, it still waits for the owner, so no unsafe link reaches the page unseen.
  let mod = c.odd ? { decision: "hold", why: c.odd, model: null } : await moderate(c);
  if (c.links && mod.decision === "approve") mod = { ...mod, decision: "hold", why: "It has a link, so the owner reads it first." };
  if (mod.decision === "reject") return res.status(422).json({ status: "rejected", error: "Not posted: the moderator read it as breaking the house rules. " + mod.why });
  const entry = { id: now.toString(36) + randomBytes(3).toString("hex"), thread: c.thread, ...(parent ? { parent } : {}), name: c.name, body: c.body, at: new Date(now).toISOString(), iph,
                  mod: { decision: mod.decision, why: mod.why, model: mod.model } };
  try {
    if (mod.decision === "approve") {
      await appendLine(`comments/${c.thread}.jsonl`, entry, `${parent ? "Reply" : "Comment"} on ${c.thread} [skip ci]`);
      await bumpCount(c.thread).catch(() => {});
      return res.status(200).json({ status: "posted", comment: publicView(entry) });
    }
    await appendLine(`comments/held/${c.thread}.jsonl`, entry, `Comment held for the owner (${c.thread}) [skip ci]`);
    await tellOwner();
    return res.status(200).json({ status: "held", message: "Thanks. It's waiting for me to read, and appears here if I approve it." });
  } catch (e) {
    recent.delete(iph);   // nothing was kept, so the next try needn't wait a minute
    return res.status(503).json({ error: "Not sent: the comment box jammed. It usually clears in a minute." });
  }
}
