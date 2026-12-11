// Vercel function: the owner desk. There is no /admin and no link to the desk anywhere in the site.
// Every path that matches no file is routed here (vercel.json), and every one of them gets the
// site's ordinary "not found" page, except the secret address in ADMIN_PATH. So a guessed address
// looks exactly like a missing page. At the secret address the owner signs in; the desk page
// (private/admin.html) is sent only after sign-in. Sign-in needs the owner's password AND the 6-digit code from an
// authenticator app. A signed, HttpOnly cookie keeps the owner in for 12 hours.
// Signed in, the desk saves entries straight into inbox/ on GitHub; the "Verify and build" job
// checks each one with the same rules as always, appends it to the record and rebuilds the site.
//
// Vercel env vars (server only):
//   ADMIN_PATH          the secret address, at least 24 letters and digits (the desk is at /<ADMIN_PATH>)
//   ADMIN_PASSWORD      the owner's password, 16 characters or more (a passphrase is best)
//   ADMIN_TOTP_SECRET   authenticator secret, base32. /<ADMIN_PATH>?setup=1 makes a fresh one while it is
//                       unset, or any time while signed in (to change phones). Change any of the three in
//                       Vercel and redeploy; changing the password or secret signs every session out.
//   GITHUB_TOKEN        fine-grained, this repo only: Contents read/write, Issues read/write
//   TRI_REPO            optional, default Orbis-Cap/The-Random-Investor
import { readFile } from "node:fs/promises";
import { createHmac, createHash, randomBytes, timingSafeEqual } from "node:crypto";
import path from "node:path";
import { BRANCH, getFile, writeLines, lines, gh as ghc } from "./comments.js";

const REPO = process.env.TRI_REPO || "Orbis-Cap/The-Random-Investor";
const AUTHOR = { name: "Orbis-Cap", email: "367696448+Orbis-Cap@users.noreply.github.com" };
const HOURS = 12;
const fails = new Map();   // per warm instance: address -> {n, until}
const INBOX_TYPES = new Set(["owner_decision", "review", "corporate", "ticker_change", "chatbot_verdict", "note"]);

// ---------------------------------------------------------------- one-time codes (RFC 6238)
const B32 = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
export function base32(buf) { let bits = "", out = ""; for (const b of buf) bits += b.toString(2).padStart(8, "0"); for (let i = 0; i < bits.length; i += 5) out += B32[parseInt(bits.slice(i, i + 5).padEnd(5, "0"), 2)]; return out; }
function unbase32(s) { const bits = s.toUpperCase().replace(/[^A-Z2-7]/g, "").split("").map(c => B32.indexOf(c).toString(2).padStart(5, "0")).join(""); const out = []; for (let i = 0; i + 8 <= bits.length; i += 8) out.push(parseInt(bits.slice(i, i + 8), 2)); return Buffer.from(out); }
export function totp(secret, t = Date.now(), step = 0) {
  const c = Buffer.alloc(8); c.writeBigUInt64BE(BigInt(Math.floor(t / 30000) + step));
  const h = createHmac("sha1", unbase32(secret)).update(c).digest(); const o = h[h.length - 1] & 15;
  return String(((h.readUInt32BE(o) & 0x7fffffff) % 1e6)).padStart(6, "0");
}
const same = (a, b) => { const x = createHash("sha256").update(String(a)).digest(), y = createHash("sha256").update(String(b)).digest(); return timingSafeEqual(x, y); };
export function codeOk(secret, code, t = Date.now()) { return /^\d{6}$/.test(code) && [-1, 0, 1].some(s => same(totp(secret, t, s), code)); }

// ---------------------------------------------------------------- session cookie
const key = () => createHash("sha256").update("tri-admin|" + process.env.ADMIN_PASSWORD + "|" + process.env.ADMIN_TOTP_SECRET).digest();
export function token(exp) { return exp + "." + createHmac("sha256", key()).update(String(exp)).digest("hex"); }
export function valid(tok, now = Date.now()) {
  const [exp, sig] = String(tok || "").split("."); if (!exp || !sig || +exp < now) return false;
  return same(sig, createHmac("sha256", key()).update(exp).digest("hex"));
}
const cookie = req => Object.fromEntries(String(req.headers.cookie || "").split(";").map(x => x.trim().split("=")).filter(x => x[0]));
const signedIn = req => configured() && valid(cookie(req).tri_admin);
// A cold start forgets the lockout counter, so the password must stand on its own: 16+ characters.
const configured = () => String(process.env.ADMIN_PASSWORD || "").length >= 16 && Boolean(process.env.ADMIN_TOTP_SECRET);
const secretPath = () => { const k = process.env.ADMIN_PATH || ""; return /^[A-Za-z0-9_-]{24,}$/.test(k) ? k : null; };
const atSecret = req => { const k = secretPath(); return Boolean(k) && same(String((req.query || {}).p || "").replace(/^\/+|\/+$/g, ""), k); };
const sameOrigin = req => { const o = req.headers.origin; if (!o) return true; try { return new URL(o).host === req.headers.host; } catch { return false; } };

// ---------------------------------------------------------------- pages
const SHELL = (title, body) => `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex,nofollow"><title>${title}</title><style>
body{font:16px/1.5 Lato,system-ui,sans-serif;margin:0;min-height:100vh;display:grid;place-items:center;color:#1d2b28;background:#0b322b url(img/tribute.webp) center/cover}
form,.card{background:rgba(250,246,238,.96);padding:28px 30px;border-radius:14px;box-shadow:0 18px 50px rgba(0,0,0,.3);width:min(380px,90vw);display:grid;gap:12px}
h1{font:600 24px Lora,Georgia,serif;margin:0}input{font:inherit;padding:10px;border:1px solid #bbb;border-radius:8px}
button{font:inherit;padding:11px 16px;border-radius:24px;border:0;background:#0f4a40;color:#fff;cursor:pointer}
:focus-visible{outline:3px solid #c8963e;outline-offset:2px}.note{color:#5a6763;font-size:14px;margin:0}.err{color:#a3261b;font-size:14px;margin:0}code{word-break:break-all}
</style></head><body>${body}</body></html>`;
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
const LOGIN = msg => SHELL("The Random Investor", `<form method="post" action="/${secretPath()}?action=login">
<h1>Sign in</h1>
<label>Password<br><input type="password" name="password" autocomplete="current-password" required style="width:100%"></label>
<label>Code from the authenticator app<br><input name="code" inputmode="numeric" pattern="[0-9]{6}" maxlength="6" autocomplete="one-time-code" required style="width:100%"></label>
${msg ? `<p class="err" role="alert">${esc(msg)}</p>` : ""}<button>Sign in</button><p class="note"><a href="/">Back to the experiment</a></p></form>`);
const SETUP = () => { const s = base32(randomBytes(20)); const uri = `otpauth://totp/The%20Random%20Investor:owner?secret=${s}&issuer=The%20Random%20Investor`;
  return SHELL("Set up sign-in", `<div class="card"><h1>Set up sign-in</h1>
<p class="note">Sign-in is off until two values are saved in Vercel. This page makes a fresh authenticator key on every visit; only the one you save in Vercel ever works.</p>
<p><b>1.</b> In the authenticator app, add an account by setup key. Name: The Random Investor. Key:</p><p><code>${s}</code></p>
<p class="note">On a phone, this link may open the app directly: <a href="${uri}">add to authenticator</a></p>
<p><b>2.</b> In Vercel, set <code>ADMIN_TOTP_SECRET</code> to that same key (and <code>ADMIN_PASSWORD</code>, if not set yet). Then redeploy. The old code stops working at once.</p></div>`); };
let NOT_FOUND = null;
async function notFound(res) {
  NOT_FOUND ??= await readFile(path.join(process.cwd(), "site", "404.html"), "utf8").catch(() => "<!doctype html><title>Not found</title><h1>Nothing here</h1>");
  res.setHeader("Content-Type", "text/html; charset=utf-8"); res.setHeader("Cache-Control", "public, max-age=0, s-maxage=3600");
  return res.status(404).send(NOT_FOUND);
}

// ---------------------------------------------------------------- GitHub
const gh = (p, opt = {}) => fetch("https://api.github.com" + p, { ...opt, headers: { Authorization: `Bearer ${process.env.GITHUB_TOKEN}`, Accept: "application/vnd.github+json",
  "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "tri-admin", "Content-Type": "application/json", ...(opt.headers || {}) } });
async function putNew(p, text, message) {
  const r = await gh(`/repos/${REPO}/contents/${p}`, { method: "PUT", body: JSON.stringify({ message, content: Buffer.from(text).toString("base64"), branch: "main", author: AUTHOR, committer: AUTHOR }) });
  if (!r.ok) throw new Error(`GitHub said ${r.status}`);
  return (await r.json()).commit?.sha;
}
async function heldComments() {
  const r = await ghc(`/repos/${REPO}/contents/comments/held?ref=${BRANCH}`);
  if (!r.ok) return [];
  const out = [];
  for (const f of (await r.json()).filter(f => f.name.endsWith(".jsonl"))) {
    for (const c of lines((await getFile(f.path)).text)) out.push({ id: c.id, thread: c.thread, name: c.name, body: c.body, at: c.at, why: c.mod?.why || "" });
  }
  return out;
}
// The owner's call on a held comment: approve moves it to the thread, reject deletes it.
async function moderate(thread, id, decision) {
  if (!/^[A-Za-z0-9_-]{1,40}$/.test(thread) || !["approve", "reject"].includes(decision)) throw new Error("bad request");
  const hp = `comments/held/${thread}.jsonl`, held = await getFile(hp), rows = lines(held.text), hit = rows.find(c => c.id === id);
  if (!hit) return "already handled";
  if (decision === "approve") {
    const tp = `comments/${thread}.jsonl`, shown = await getFile(tp);
    hit.mod = { ...(hit.mod || {}), owner: "approve", owner_at: new Date().toISOString() };
    const w = await writeLines(tp, [...lines(shown.text), hit], shown.sha, `Comment approved by the owner (${thread}) [skip ci]`);
    if (!w.ok) throw new Error("GitHub said " + w.status);
  }
  const rest = rows.filter(c => c.id !== id);
  const w2 = rest.length ? await writeLines(hp, rest, held.sha, `Held comment ${decision}d (${thread}) [skip ci]`)
    : await ghc(`/repos/${REPO}/contents/${hp}`, { method: "DELETE", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ message: `Held comment ${decision}d (${thread}) [skip ci]`, sha: held.sha, branch: BRANCH, author: AUTHOR, committer: AUTHOR }) });
  if (!w2.ok) throw new Error("GitHub said " + w2.status);
  return decision === "approve" ? "approved" : "rejected";
}

async function body(req) {
  if (req.body && typeof req.body === "object") return req.body;
  const s = typeof req.body === "string" ? req.body : "";
  try { return JSON.parse(s); } catch { return Object.fromEntries(new URLSearchParams(s)); }
}

export default async function handler(req, res) {
  res.setHeader("Cache-Control", "no-store");
  res.setHeader("X-Robots-Tag", "noindex, nofollow");
  const q = req.query || {}, action = q.action || "";
  const html = (code, s) => { res.setHeader("Content-Type", "text/html; charset=utf-8"); return res.status(code).send(s); };

  // A stranger sees a missing page, wherever they knock: no sign-in box, no hint a desk exists.
  if (!atSecret(req) && !signedIn(req)) return notFound(res);
  if (req.method === "GET" && !action) {
    if (!atSecret(req)) return notFound(res);
    if (q.setup && (!configured() || signedIn(req))) return html(200, SETUP());
    if (!configured()) return html(200, LOGIN("Sign-in isn't set up yet (the password needs 16+ characters). Add ?setup=1 to this address for the steps."));
    if (!signedIn(req)) return html(200, LOGIN(""));
    return html(200, await readFile(path.join(process.cwd(), "private", "admin.html"), "utf8"));
  }
  if (action === "login" && req.method === "POST") {
    const ip = String(req.headers["x-forwarded-for"] || "").split(",")[0].trim();
    const f = fails.get(ip) || { n: 0, until: 0 };
    if (Date.now() < f.until) return html(429, LOGIN("Too many wrong tries. Wait fifteen minutes."));
    const b = await body(req);
    await new Promise(s => setTimeout(s, 400));                         // slow every try a little
    if (!configured() || !sameOrigin(req) || !same(b.password || "", process.env.ADMIN_PASSWORD) || !codeOk(process.env.ADMIN_TOTP_SECRET, String(b.code || "").trim())) {
      f.n += 1; if (f.n >= 5) { f.until = Date.now() + 15 * 60000; f.n = 0; } fails.set(ip, f);
      return html(401, LOGIN("That password and code didn't match."));
    }
    fails.delete(ip);
    res.setHeader("Set-Cookie", `tri_admin=${token(Date.now() + HOURS * 3600000)}; Path=/; HttpOnly; Secure; SameSite=Strict; Max-Age=${HOURS * 3600}`);
    res.setHeader("Location", "/" + secretPath()); return res.status(303).end();
  }
  if (action === "logout") {
    res.setHeader("Set-Cookie", "tri_admin=; Path=/; HttpOnly; Secure; SameSite=Strict; Max-Age=0");
    res.setHeader("Location", "/"); return res.status(303).end();
  }

  // Everything below is for the signed-in owner only.
  if (!signedIn(req)) return res.status(401).json({ error: "Signed out. Sign in again at the desk's address." });
  if (req.method === "GET" && action === "held") return res.status(200).json({ comments: await heldComments() });
  if (req.method === "POST" && action === "moderate") {
    if (!sameOrigin(req)) return res.status(403).json({ error: "Wrong origin." });
    const b = await body(req);
    try { return res.status(200).json({ ok: true, result: await moderate(String(b.thread || ""), String(b.comment || ""), b.decision) }); }
    catch (e) { return res.status(502).json({ error: "Couldn't save: " + e.message }); }
  }
  if (req.method === "POST" && action === "draw") {   // "Draw now": starts the draw job; the job records the request first
    if (!sameOrigin(req)) return res.status(403).json({ error: "Wrong origin." });
    if (!process.env.GITHUB_TOKEN) return res.status(503).json({ error: "GITHUB_TOKEN isn't set in Vercel." });
    const r = await gh(`/repos/${REPO}/actions/workflows/weekly.yml/dispatches`, { method: "POST", body: JSON.stringify({ ref: "main", inputs: { step: "draw" } }) });
    if (r.status === 204) return res.status(200).json({ ok: true });
    return res.status(502).json({ error: r.status === 403 || r.status === 404 ? "The GitHub token can't start jobs. Give it Actions: Read and write." : `GitHub said ${r.status}` });
  }
  if (req.method === "POST" && action === "save") {
    if (!sameOrigin(req)) return res.status(403).json({ error: "Wrong origin." });
    if (!process.env.GITHUB_TOKEN) return res.status(503).json({ error: "GITHUB_TOKEN isn't set in Vercel." });
    const b = await body(req), items = Array.isArray(b.entry) ? b.entry : [b.entry];
    if (!items.length || items.some(e => !e || !INBOX_TYPES.has(e.type))) return res.status(400).json({ error: "That entry type can't be saved from the desk." });
    const name = String(b.name || `${items[0].type}-${Date.now()}.json`).replace(/[^A-Za-z0-9._-]/g, "-").slice(0, 100);
    try {
      const sha = await putNew(`inbox/${Date.now().toString(36)}-${name}`, JSON.stringify(items.length === 1 ? items[0] : items, null, 2) + "\n", `Owner desk: ${items[0].type} ${items[0].id || ""}`.trim());
      return res.status(200).json({ ok: true, commit: sha });
    } catch (e) { return res.status(502).json({ error: "Couldn't save: " + e.message }); }
  }
  return notFound(res);
}
