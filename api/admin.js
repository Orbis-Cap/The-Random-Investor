// Vercel function: the owner desk. There is no /admin and no link to the desk anywhere in the site.
// Every path that matches no file is routed here (vercel.json), and every one of them gets the
// site's ordinary "not found" page, except the secret address in ADMIN_PATH. So a guessed address
// looks exactly like a missing page. At the secret address the owner signs in; the desk page
// (private/admin.html) is sent only after sign-in. Sign-in is the owner's password alone.
// Three wrong tries in a row lock the desk for an hour, for everyone: the count is kept on
// the comments branch (desk/lock.json), so it survives cold starts and holds across Vercel's instances.
// A signed, HttpOnly cookie keeps the owner in for 12 hours.
// Signed in, the desk saves entries straight into inbox/ on GitHub; the "Verify and build" job
// checks each one with the same rules as always, appends it to the record and rebuilds the site.
//
// Vercel env vars (server only):
//   ADMIN_PATH          the secret address, at least 24 letters and digits (the desk is at /<ADMIN_PATH>)
//   ADMIN_PASSWORD_HASH the owner's password, never in plain form: a salted scrypt hash. Sign-in hashes what
//                       is typed with the same salt and compares the two in constant time. Changing it in
//                       Vercel and redeploying signs every session out.
//   ADMIN_PASSWORD      the old plain form, read only while ADMIN_PASSWORD_HASH is unset or invalid.
//   GITHUB_TOKEN        fine-grained, this repo only: Contents read/write, Issues read/write
//   TIINGO_API_KEY      Tiingo, for the price look-up (also used by live.js)
//   TRI_REPO            optional, default Orbis-Cap/The-Random-Investor
import { readFile } from "node:fs/promises";
import { createHmac, createHash, timingSafeEqual, scryptSync } from "node:crypto";
import path from "node:path";
import { BRANCH, DATA_REPO, getFile, writeLines, lines, locked, gh as ghc, ensureBranch, bumpCount, readReports, editReports } from "./comments.js";
import { letterDraft, letterYears } from "./_letter.js";
import { HEADINGS, STYLES, verdictPrompt, questionPrompt, rephrasePrompt, modelList, modelLabel, askChain, latestBlinded, overallOf, verdictSig, verdictHash, callable, LENSES, packKind } from "./_ask.js";
import { lookup } from "./_prices.js";
import { jobList, runJob, reminders, setReminders } from "./_jobs.js";

const REPO = process.env.TRI_REPO || "Orbis-Cap/The-Random-Investor";
const AUTHOR = { name: "Orbis-Cap", email: "367696448+Orbis-Cap@users.noreply.github.com" };
const HOURS = 12;
export const MAX_TRIES = 3, LOCK_MINUTES = 60;
const LOCK = "desk/lock.json";
const INBOX_TYPES = new Set(["owner_decision", "review", "corporate", "ticker_change", "chatbot_verdict", "note", "post_mortem", "correction", "letter"]);

// ---------------------------------------------------------------- password
// The stored form: scrypt$N$r$p$salt$hash (base64url).
const parseHash = v => {
  const m = /^scrypt\$(\d+)\$(\d+)\$(\d+)\$([A-Za-z0-9_-]{16,})\$([A-Za-z0-9_-]{40,})$/.exec(String(v || "").trim());
  if (!m) return null;
  const [N, r, p] = [+m[1], +m[2], +m[3]];
  if (N < 16384 || N > 1048576 || (N & (N - 1)) || r < 8 || r > 32 || p < 1 || p > 4) return null;
  return { N, r, p, salt: Buffer.from(m[4], "base64url"), hash: Buffer.from(m[5], "base64url") };
};
export function checkPassword(pw, stored) {
  const h = parseHash(stored); if (!h) return false;
  const got = scryptSync(String(pw).normalize("NFC"), h.salt, h.hash.length, { N: h.N, r: h.r, p: h.p, maxmem: 256 * 1024 * 1024 });
  return timingSafeEqual(got, h.hash);
}
const hashSet = () => Boolean(parseHash(process.env.ADMIN_PASSWORD_HASH));
const passwordOk = pw => hashSet() ? checkPassword(pw, process.env.ADMIN_PASSWORD_HASH) : same(pw, process.env.ADMIN_PASSWORD);
const same = (a, b) => { const x = createHash("sha256").update(String(a)).digest(), y = createHash("sha256").update(String(b)).digest(); return timingSafeEqual(x, y); };

// The lockout: three wrong tries in a row lock sign-in for an hour; a right one clears the count.
export function lockState(rec, now = Date.now()) {
  const r = rec || {};
  return { fails: +r.fails || 0, until: +r.until || 0, locked: (+r.until || 0) > now };
}
export function afterTry(rec, ok, now = Date.now()) {
  if (ok) return { fails: 0, until: 0 };
  const f = (+(rec || {}).fails || 0) + 1;              // a lock, when set, already reset the count to 0
  return f >= MAX_TRIES ? { fails: 0, until: now + LOCK_MINUTES * 60000 } : { fails: f, until: 0 };
}
async function readLock() {
  const r = await ghc(`/repos/${DATA_REPO}/contents/${LOCK}?ref=${BRANCH}`);
  if (r.status === 404) return { rec: {}, sha: null };
  if (!r.ok) throw new Error("lock read " + r.status);
  const j = await r.json();
  return { rec: JSON.parse(Buffer.from(j.content || "", "base64").toString("utf8") || "{}"), sha: j.sha };
}
async function writeLock(rec, sha) {
  const body = { message: "Desk sign-in count [skip ci]", content: Buffer.from(JSON.stringify(rec) + "\n").toString("base64"), branch: BRANCH, author: AUTHOR, committer: AUTHOR };
  if (sha) body.sha = sha;
  const r = await ghc(`/repos/${DATA_REPO}/contents/${LOCK}`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  if (!r.ok) throw new Error("lock write " + r.status);
  return (await r.json()).content?.sha || null;
}

// ---------------------------------------------------------------- session cookie
const key = () => createHash("sha256").update("tri-admin|" + (hashSet() ? String(process.env.ADMIN_PASSWORD_HASH).trim() : process.env.ADMIN_PASSWORD)).digest();
export function token(exp) { return exp + "." + createHmac("sha256", key()).update(String(exp)).digest("hex"); }
export function valid(tok, now = Date.now()) {
  const [exp, sig] = String(tok || "").split("."); if (!exp || !sig || +exp < now) return false;
  return same(sig, createHmac("sha256", key()).update(exp).digest("hex"));
}
const cookie = req => Object.fromEntries(String(req.headers.cookie || "").split(";").map(x => x.trim().split("=")).filter(x => x[0]));
const signedIn = req => configured() && valid(cookie(req).tri_admin);
// The password stands alone, so it must be long: 16+ characters.
const configured = () => hashSet() || String(process.env.ADMIN_PASSWORD || "").length >= 16;
// The value as typed in Vercel, forgiving stray spaces and slashes ("/my-desk/" is "my-desk").
const rawPath = () => String(process.env.ADMIN_PATH || "").trim().replace(/^\/+|\/+$/g, "");
const secretPath = () => { const k = rawPath(); return /^[A-Za-z0-9_-]{24,}$/.test(k) ? k : null; };
const asked = req => String((req.query || {}).p || "").trim().replace(/^\/+|\/+$/g, "");
const atSecret = req => { const k = secretPath(); return Boolean(k) && same(asked(req), k); };
// ADMIN_PATH is set but breaks the rule: only someone who typed that exact value is told why
// (a stranger can't know it, so this reveals nothing to them).
const atBadSecret = req => { const k = rawPath(); return Boolean(k) && !secretPath() && same(asked(req), k); };
export function pathProblem(k) {
  const bad = [...new Set(k.replace(/[A-Za-z0-9_-]/g, ""))].join(" ");
  return [k.length < 24 ? `it has ${k.length} characters and needs at least 24` : "",
          bad ? `it contains ${bad.replace(/ /g, "") ? `these characters, which aren't allowed: ${bad}` : "spaces"}` : ""].filter(Boolean).join("; ");
}
const sameOrigin = req => { const o = req.headers.origin; if (!o) return true; try { return new URL(o).host === req.headers.host; } catch { return false; } };

// ---------------------------------------------------------------- pages
const SHELL = (title, body) => `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex,nofollow"><title>${title}</title><style>
*,*::before,*::after{box-sizing:border-box}
body{font:16px/1.5 Lato,system-ui,sans-serif;margin:0;padding:16px;min-height:100vh;display:grid;place-items:center;color:#1d2b28;background:#0b322b url(img/sunset.webp) center/cover}
form,.card{background:rgba(250,246,238,.96);padding:28px 30px;border-radius:14px;box-shadow:0 18px 50px rgba(0,0,0,.3);width:min(380px,90vw);display:grid;gap:12px}
h1{font:600 24px Lora,Georgia,serif;margin:0}input{font:inherit;padding:10px;border:1px solid #bbb;border-radius:8px}
button{font:inherit;padding:11px 16px;border-radius:24px;border:0;background:#0f4a40;color:#fff;cursor:pointer}
:focus-visible{outline:3px solid #c8963e;outline-offset:2px}.note{color:#5a6763;font-size:14px;margin:0}.err{color:#a3261b;font-size:14px;margin:0}code{word-break:break-all}a{color:#0f4a40}
</style></head><body>${body}</body></html>`;
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
const LOGIN = msg => SHELL("The Random Investor", `<form method="post" action="/${secretPath()}?action=login">
<h1>Sign in</h1>
<label>Password<br><input type="password" name="password" autocomplete="current-password" required style="width:100%"></label>
${msg ? `<p class="err" role="alert">${esc(msg)}</p>` : ""}<button>Sign in</button><p class="note"><a href="/">Back to the experiment</a></p></form>`);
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
// What waits for the owner: comments the AI moderator held, and published ones that a visitor reported.
async function heldComments() {
  const r = await ghc(`/repos/${DATA_REPO}/contents/comments/held?ref=${BRANCH}`);
  if (!r.ok && r.status !== 404) throw new Error("GitHub said " + r.status);   // never shown as "nothing is waiting"
  const out = [], threads = {}; let n = 0;
  const shownIn = async t => threads[t] ||= lines((await getFile(`comments/${t}.jsonl`)).text);
  for (const f of r.ok ? (await r.json()).filter(f => f.name.endsWith(".jsonl")) : []) {   // 404: nothing has ever been held
    const rows = lines((await getFile(f.path)).text); n += locked(rows);
    for (const c of rows.filter(c => !c._locked)) out.push({ id: c.id, thread: c.thread, name: c.name, body: c.body, at: c.at, why: c.mod?.why || "", reply: Boolean(c.parent),
      ...(c.parent && !(await shownIn(c.thread)).some(p => p.id === c.parent) ? { gone: true } : {}) });   // gone: the comment it answers was removed
  }
  const { all } = await readReports();
  for (const [thread, ids] of Object.entries(all.t)) {
    if (!Object.keys(ids).length) continue;
    const shown = await shownIn(thread);
    for (const [id, e] of Object.entries(ids)) {
      const c = shown.find(c => c.id === id);
      if (c) out.push({ id, thread, name: c.name, body: c.body, at: c.at, reply: Boolean(c.parent), replies: shown.filter(x => x.parent === id).length,
        reported: { times: e.by.length, at: e.at, own: e.by.includes(c.iph), read: c.mod?.owner === "approve" } });   // own: from the writer's own connection
    }
  }
  return { comments: out, locked: n };
}
// The owner's call. On a held comment: approve moves it to the thread, reject deletes it. On a reported one: keep approves it
// again, so later reports of it are not listed, and remove takes it off the page with the replies under it.
async function moderate(thread, id, decision) {
  if (!validId(thread) || !["approve", "reject", "keep", "remove"].includes(decision)) throw new Error("bad request");
  const tp = `comments/${thread}.jsonl`;
  if (decision === "keep" || decision === "remove") {
    const { all } = await readReports();
    if (!Object.hasOwn(all.t[thread] || {}, id)) return "already handled";
    const off = new Set([id]);
    if (decision === "remove") {
      const shown = await getFile(tp), rows = lines(shown.text), rest = rows.filter(c => c.id !== id && c.parent !== id);
      rows.filter(c => c.parent === id).forEach(c => off.add(c.id));
      if (rest.length < rows.length) {
        const w = await writeLines(tp, rest, shown.sha, `Comment removed by the owner (${thread}) [skip ci]`);
        if (!w.ok) throw new Error("GitHub said " + w.status);
        await bumpCount(thread, rest.length - rows.length).catch(() => {});
      }
    }
    await editReports(all => {
      if (!Object.hasOwn(all.t[thread] || {}, id)) return false;
      for (const x of off) delete all.t[thread][x];
      if (!Object.keys(all.t[thread]).length) delete all.t[thread];
      if (decision === "keep") (all.kept[thread] ||= {})[id] = new Date().toISOString();
    }, `Reported comment dealt with: ${decision} (${thread})`);
    return { keep: "kept", remove: "removed" }[decision];
  }
  const hp = `comments/held/${thread}.jsonl`, held = await getFile(hp), rows = lines(held.text), hit = rows.find(c => c.id === id);
  if (!hit) return "already handled";
  if (decision === "approve") {
    const shown = await getFile(tp), posted = lines(shown.text);
    if (hit.parent && !posted.some(c => c.id === hit.parent)) throw new Error("the comment it answers was removed, so this reply can only be rejected");
    if (!posted.some(c => c.id === id)) {   // already there when an earlier Approve posted it but couldn't clear it from the desk
      hit.mod = { ...(hit.mod || {}), owner: "approve", owner_at: new Date().toISOString() };
      const w = await writeLines(tp, [...posted, hit], shown.sha, `Comment approved by the owner (${thread}) [skip ci]`);
      if (!w.ok) throw new Error("GitHub said " + w.status);
      await bumpCount(thread).catch(() => {});
    }
  }
  const rest = rows.filter(c => c.id !== id);
  const w2 = rest.length ? await writeLines(hp, rest, held.sha, `Held comment dealt with: ${decision} (${thread}) [skip ci]`)
    : await ghc(`/repos/${DATA_REPO}/contents/${hp}`, { method: "DELETE", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ message: `Held comment dealt with: ${decision} (${thread}) [skip ci]`, sha: held.sha, branch: BRANCH, author: AUTHOR, committer: AUTHOR }) });
  if (!w2.ok) throw new Error("GitHub said " + w2.status);
  return { approve: "approved", reject: "rejected" }[decision];
}

// What stops a letter from being published, or null: a line still to fill in, or words the site never uses. The words are
// those of tools/style.py, which refuses the letter for good; checking here says so before it is sent.
export const LETTER_STYLE = {
  "it speaks to the visitor": /\b(you|your|you're|yourself)\b/i,
  "a hype word": /\b(game[- ]changer|revolutionary|skyrocket\w*|to the moon|massive upside|can't lose|guaranteed|no[- ]brainer|explosive growth|unstoppable|once[- ]in[- ]a[- ]lifetime|incredible|amazing|huge win|crush(?:ing|ed)? it)\b/i,
  "a filler phrase": /\b(it is important to note|it's worth noting|in today's fast-paced|delve into|navigate the landscape|robust synergies|leverage synergies)\b/i,
  "it narrates the page": /\b(click here|scroll down to|tap here)\b/i,
  "the rules and tests are theirs, not mine": /\b(my|our) (seven )?(rules|tests|exit rules|criteria)\b/i,
};
export function letterProblem(text) {
  const left = /^\s*\[.*\]\s*$/m.exec(text);
  if (left) return `There is still a line to fill in or delete: ${left[0].trim()}`;
  if (String(text).trim().slice(0, 200).includes("DRAFT")) return "The letter still says DRAFT at the top.";
  const own = String(text).replace(/“[^”]*”/g, " ");   // quoted words are someone else's
  for (const [why, re] of Object.entries(LETTER_STYLE)) { const m = re.exec(own); if (m) return `House style, ${why}: “${m[0]}”. Change it, or put it in “curly quotes” if it is a quotation.`; }
  return null;
}

const FIGURES = new Set(["price", "ratio", "cash_per_share", "new_price", "cost_share", "amount", "date"]);   // as REPLACEABLE in tools/ledger.py
// Why an entry can't be saved, or null. The record's full checks run in the build job (tools/ledger.py); this catches
// the slips that can be told apart here, so the owner sees them at once instead of in an issue minutes later.
const TEST_KEYS = new Set(["understand", "moat", "economics", "management", "balance", "predict", "valuation"]);
export function entryProblem(e, now = new Date()) {
  if (!e || typeof e !== "object" || !INBOX_TYPES.has(e.type)) return "That entry type can't be saved from the desk.";
  const free = ["note", "correction", "letter"].includes(e.type) && !e.adds;   // these can be about the record itself
  if (!(free && e.id === undefined) && !validId(String(e.id || ""))) return "bad company";
  const words = (k, min, max, what) => { const s = String(e[k] ?? "").trim(); return s.length < min ? `${what} is too short: at least ${min} characters.` : s.length > max ? `${what} is too long: at most ${max.toLocaleString("en-US")} characters.` : null; };
  if (e.type === "post_mortem") {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(String(e.sale_date || ""))) return "Pick the sale this is about.";
    const why = words("lesson", 10, 300, "The lesson") || words("text", 40, 20000, "The post-mortem"); if (why) return why;
  }
  if (e.type === "note") { const why = words("text", 10, 5000, "The note"); if (why) return why; }
  if (e.type === "review") {   // the price and the price test are the nightly job's to work out, at the first close after this is saved
    if (!["hold", "exit"].includes(e.result)) return "Choose Keep or Sell.";
    if (["price", "test7", "margin_of_safety"].some(k => e[k] !== undefined)) return "The desk has changed since this page was opened: the price test is worked out for me now. Reload the page.";
    if (e.result === "exit" && !/^X[1-4]$/.test(String(e.rule || ""))) return "A sale needs one of the four reasons.";
    if (e.result === "exit" ? e.topup_max !== undefined : !(typeof e.topup_max === "number" && isFinite(e.topup_max) && e.topup_max >= 0)) return "Choose how much Cash may be added.";
    const why = words("note", 10, 20000, "The note"); if (why) return why;
    const map = x => x && typeof x === "object" && !Array.isArray(x), tests = e.tests ?? {}, notes = e.test_notes ?? {};   // my own call on each test, all optional
    if (!map(tests) || Object.entries(tests).some(([k, v]) => !TEST_KEYS.has(k) || !["pass", "fail"].includes(v))) return "A call on a test is Pass or Fail.";
    if (!map(notes) || Object.entries(notes).some(([k, v]) => !(k in tests) || typeof v !== "string" || v.length > 20000)) return "A note on a test needs a call on it, and at most 20,000 characters.";
    if (Object.values(tests).includes("fail") && e.topup_max > 0) return "No Cash can be added while a test fails.";
  }
  if (e.type === "correction" && e.adds) {
    const f = { dividend: "amount", split: "ratio" }[e.adds];
    if (!f) return "A correction can add a dividend or a split, nothing else.";
    if (!(typeof e[f] === "number" && e[f] > 0 && isFinite(e[f]))) return f === "amount" ? "Give the dividend per share." : "Give how many shares each old share became.";
    const x = String(e.ex_date || ""), t = new Date(x + "T00:00:00Z");
    if (!/^\d{4}-\d{2}-\d{2}$/.test(x) || isNaN(t) || t.toISOString().slice(0, 10) !== x) return "Give the day it took effect.";
    if (x > now.toISOString().slice(0, 10)) return "That date is in the future. Record it once it has happened.";
  } else if (e.type === "correction") {
    if (!Number.isInteger(e.target_seq) || e.target_seq < 0) return "Pick the entry to put right.";
    const why = words("reason", 20, 5000, "The correction"); if (why) return why;
    if (e.cancels !== undefined && (e.cancels !== true || e.replaces !== undefined)) return "Either put a figure right or cancel the entry, not both.";
    if (e.replaces !== undefined) {   // the record checks each one against the entry itself (figure_errors in tools/ledger.py)
      const r = e.replaces, ks = r && typeof r === "object" && !Array.isArray(r) ? Object.keys(r) : [];
      if (!ks.length) return "Give the figure that is wrong, and the right one.";
      for (const k of ks) {
        if (!FIGURES.has(k)) return "That figure can't be put right from the desk.";
        if (k === "date" ? !/^\d{4}-\d{2}-\d{2}$/.test(String(r[k])) || r[k] > now.toISOString().slice(0, 10) : !(typeof r[k] === "number" && isFinite(r[k]) && r[k] >= 0)) return k === "date" ? "Give a day that has happened." : "Give the right figure as a number.";
      }
    }
  }
  if (e.type === "letter") {
    if (!Number.isInteger(e.year) || e.year >= now.getUTCFullYear()) return "A letter is for a year that has finished.";
    const why = words("text", 200, 200000, "The letter") || letterProblem(e.text); if (why) return why;
  }
  if (e.date !== undefined) {
    const d = String(e.date), t = new Date(d + "T00:00:00Z");
    if (!/^\d{4}-\d{2}-\d{2}$/.test(d) || isNaN(t) || t.toISOString().slice(0, 10) !== d) return "That date isn't a real day.";
    if (d > now.toISOString().slice(0, 10)) return "That date is in the future. Record it once it has happened.";
  }
  return null;
}

// ---------------------------------------------------------------- the "Ask the AI" box (see _ask.js)
async function readMain(p) {
  const r = await gh(`/repos/${REPO}/contents/${p}?ref=main`);
  if (r.status === 404) return null;
  if (!r.ok) throw new Error(`GitHub said ${r.status}`);
  const j = await r.json();
  if (!Array.isArray(j) && !j.content && j.size > 0) {   // over 1 MB (site.json is) the contents API leaves content empty: read it raw
    const raw = await gh(`/repos/${REPO}/contents/${p}?ref=main`, { headers: { Accept: "application/vnd.github.raw" } });
    if (!raw.ok) throw new Error(`GitHub said ${raw.status}`);
    return raw.text();
  }
  return Array.isArray(j) ? j : Buffer.from(j.content || "", "base64").toString("utf8");
}
async function modelChain() {
  try { const m = JSON.parse(await readMain("research/models-in-use.json") || "{}"); const c = callable(m.chain); if (c.length) return c; } catch {}
  return ["openrouter:openrouter/free"];
}
const isLive = async () => JSON.parse(await readMain("config/mode.json") || "{}").mode === "live";   // or still the test record
// ---------------------------------------------------------------- the price test on a review (Test 7), at today's price
/** The same sums as retest7 in jobs/evidence.py, which decides at the close: the stored value per share, owner earnings,
 *  shares and comparison multiple at a new price, with any split since (new shares per old share) applied. */
export function retest7(t7, price, split = 1) {
  const cents = n => Math.round(n * 100) / 100, value = cents(t7.conservative_value_per_share / split), shares = (t7.diluted_shares || 0) * split, p25 = t7.peer_multiple_p25 || null;
  const each = t7.base_owner_earnings && shares ? t7.base_owner_earnings / shares : 0, multiple = each > 0 ? price / each : null;
  return { result: price <= value && multiple && p25 && multiple <= p25 ? "pass" : "fail", price, conservative_value_per_share: value,
    price_multiple: multiple && cents(multiple), peer_multiple_p25: p25, margin_of_safety: Math.round((1 - price / value) * 1000) / 1000 };
}
/** What the record holds for a company's price test: its newest verdict's figures, and the splits since. */
export function storedTest7(events, id) {
  const fixes = events.filter(e => e.type === "correction" && Number.isInteger(e.target_seq)), gone = new Set(fixes.filter(e => e.cancels).map(e => e.target_seq));
  const v = events.filter(e => e.type === "ai_verdict" && e.id === id).at(-1), t7 = v && v.test7;
  if (!(t7 && t7.conservative_value_per_share)) return null;
  const since = t7.as_of || v.date, seen = new Set(); let split = 1;
  for (const e of events) {
    const kind = e.type === "split" || (e.type === "correction" && e.adds === "split"); if (!kind || e.id !== id || gone.has(e.seq)) continue;
    const r = { ...e, ...Object.assign({}, ...fixes.filter(f => f.target_seq === e.seq && f.replaces).map(f => f.replaces)) }, day = e.type === "split" ? r.date : r.ex_date;
    if (day > since && !seen.has(day + "|" + r.ratio)) { seen.add(day + "|" + r.ratio); split *= r.ratio || 1; }
  }
  return { t7, split, researched: v.date };
}
async function priceTest(id) {
  const [site, record] = await Promise.all([readMain("site/data/site.json"), readMain("site/data/ledger.jsonl")]);
  if (!site || !record) throw new Error("the record couldn't be read");
  const wc = JSON.parse(site).portfolios.wc, h = wc.positions.find(p => p.id === id && !p.exit), cash = wc.cash || 0;
  if (!h) return { cash, test7: null, why: "The Warren–Charlie Portfolio doesn't hold this company." };
  const s = storedTest7(record.split("\n").filter(Boolean).map(l => JSON.parse(l)), id);
  if (!s) return { cash, test7: null, why: "It can't be worked out: the record holds no value per share from the research. Have the AIs read its newest filings first." };
  let price = h.last, live = false;
  try { price = (await lookup(h.ticker)).price; live = true; } catch { /* the last close on the record will do for a preview */ }
  return { cash, test7: retest7(s.t7, price, s.split), researched: s.researched, live, priced: h.priced };
}
// A dot only between letters: a second kind of share has its ticker in its id (CIK0001067983-BRK.B); ".." stays out of paths
const validId = id => /^(?=.{3,40}$)[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*$/.test(id);
// ---------------------------------------------------------------- the AI for a retry (research.yml research_model / review_model)
// The research job's own list of free models (research/models-in-use.json), not the "any free model" router. A chosen model is
// used alone: if it is out of allowance the job stops and the desk says so; it never quietly uses another.
// Every service that can take a whole research request (critic 148); Groq takes 16,000 characters a request, so it is left off
const SPEC = /^(gemini|openrouter|nvidia|cloudflare):[A-Za-z0-9._/:@-]{1,120}$/;
async function researchModels() {
  try { const m = JSON.parse(await readMain("research/models-in-use.json") || "{}"); return (m.chain || []).filter(c => SPEC.test(c) && !c.endsWith("openrouter/free")); }
  catch { return []; }
}
// The model itself, whichever service reaches it ("openrouter:x/y:free" and "nvidia:x/y" are one model, as models.base_model)
const modelOf = spec => String(spec || "").split(":").slice(1).join(":").replace(/:free$/, "").replace(/^@cf\//, "").split("/").pop().toLowerCase();
export function retryChoice(b, list) {
  const pick = v => { v = String(v || "").trim(); return !v || v === "auto" ? "" : v; };
  const research_model = pick(b.research_model), review_model = pick(b.review_model);
  for (const v of [research_model, review_model])
    if (v && !(SPEC.test(v) && list.includes(v))) return { error: "That AI isn't on the research list any more. Reload the desk to see the current list." };
  if (research_model && review_model && modelOf(research_model) === modelOf(review_model))
    return { error: "The Review Bot has to be a different AI from the one the research bots use: a model can't check its own work. Pick another for one of them." };
  return { research_model, review_model };
}

// ---------------------------------------------------------------- the prompts (private repo only; see jobs/prompts.py)
// The originals are in TRI-private main:prompts/, the owner's edits in TRI-private comments:desk/prompts/ (their history is the
// list of versions). Nothing about them is in the public repo, the site or its data. Every action below is behind the sign-in.
const PROMPT_MAIN = "main", PROMPT_ORIG = "prompts", PROMPT_EDIT = "desk/prompts";
async function privateFile(p, ref) {
  const r = await ghc(`/repos/${DATA_REPO}/contents/${p}?ref=${encodeURIComponent(ref)}`);
  if (r.status === 404) return null;
  if (!r.ok) throw new Error(`GitHub said ${r.status}`);
  const j = await r.json();
  return Array.isArray(j) ? j : { text: Buffer.from(j.content || "", "base64").toString("utf8"), sha: j.sha };
}
async function promptIndex() {
  const f = await privateFile(`${PROMPT_ORIG}/index.json`, PROMPT_MAIN);
  if (!f) throw new Error("the list of prompts is missing from the private repo");
  return JSON.parse(f.text);
}
// The same rules as jobs/prompts.py validate(): what an edited copy lacks, in plain words.
export function promptProblems(p, fields, max, text) {
  const errs = [], have = new Set([...text.matchAll(/\{\{([A-Z_]+)\}\}/g)].map(m => m[1]));
  if (!text.trim()) errs.push("it is empty");
  if (text.length > max) errs.push(`it is ${text.length} characters long; the limit is ${max}`);
  for (const f of p.required) if (!text.includes(`{{${f}}}`)) errs.push(`the part {{${f}}} is missing (${fields[f]})`);
  for (const w of p.shape) if (!text.includes(w)) errs.push(`the answer format must still name ${w}, or the script can't read the reply`);
  for (const f of [...have].sort()) if (!p.fields.includes(f)) errs.push(`{{${f}}} isn't a part this prompt can fill`);
  return errs;
}
async function promptHistory(name) {
  const r = await ghc(`/repos/${DATA_REPO}/commits?sha=${BRANCH}&path=${encodeURIComponent(`${PROMPT_EDIT}/${name}.txt`)}&per_page=30`);
  if (!r.ok) throw new Error(`GitHub said ${r.status}`);
  return (await r.json()).map(c => ({ sha: c.sha, at: c.commit?.committer?.date || c.commit?.author?.date, what: String(c.commit?.message || "").replace(/ \[skip ci\]$/, "") }));
}
async function writePrivate(p, text, sha, message) {
  await ensureBranch();
  const body = { message, branch: BRANCH, author: AUTHOR, committer: AUTHOR, ...(sha ? { sha } : {}) };
  const r = text === null
    ? await ghc(`/repos/${DATA_REPO}/contents/${p}`, { method: "DELETE", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })
    : await ghc(`/repos/${DATA_REPO}/contents/${p}`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ...body, content: Buffer.from(text).toString("base64") }) });
  if (r.status === 409 || r.status === 422) throw Object.assign(new Error("The prompt was changed elsewhere since you opened it. Reload it, then save again."), { code: 409 });
  if (!r.ok) throw new Error(`GitHub said ${r.status}`);
}
export async function askAI(b, deps = {}) {
  const read = deps.read || readMain, run = deps.askChain || askChain, chain = deps.chain || await modelChain();
  const mode = ["ask", "again", "rephrase"].includes(b.mode) ? b.mode : "ask";
  const specs = b.model === "auto" || !b.model ? chain : chain.includes(b.model) ? [b.model] : null;
  if (!specs) throw Object.assign(new Error("That model isn't on the list any more. Reload the desk to see the current list."), { code: 400 });
  if (mode === "rephrase") {
    const answer = String(b.answer || "").trim();
    if (answer.length < 20) throw Object.assign(new Error("There is no answer to rephrase yet."), { code: 400 });
    const out = await run(specs, await rephrasePrompt(answer.slice(0, 20000), STYLES[b.style] ? b.style : "plain"), { temperature: 0.4 });
    return { answer: out.text.trim(), model: out.model, tried: out.tried };
  }
  const { prompt, heading, id, name } = await askPrompt(b, read);
  // A full verdict is asked exactly as the research job asks it (temperature 0), and every ask is logged
  // so the record can say how many times it was asked and what each answer said (P8).
  const verdict = heading === "verdict";
  const out = await run(specs, prompt, { json: verdict, temperature: verdict ? 0 : mode === "again" ? 0.7 : 0.2 });
  const res = { answer: out.text.trim(), model: out.model, tried: out.tried, pack: name.slice(0, 10) };
  if (verdict) {
    const entry = { ask: Date.now().toString(36) + Math.random().toString(36).slice(2, 6), at: new Date().toISOString(), model: out.model, result: overallOf(out.text), sig: verdictSig(out.text), hash: verdictHash(out.text) };
    await (deps.logAsk || logAsk)(id, entry);
    res.ask = entry.ask;
  }
  return res;
}
// The prompt one ask sends. The desk also gives it to me as a file (action ask-prompt), for a chatbot I use myself.
export async function askPrompt(b, read = readMain) {
  const id = String(b.id || ""), heading = HEADINGS[b.heading] ? b.heading : "other", question = String(b.question || "").trim();
  if (!validId(id)) throw Object.assign(new Error("Pick a company first."), { code: 400 });
  if (heading !== "verdict" && question.length < 5) throw Object.assign(new Error("Type a question first."), { code: 400 });
  const names = (await read(`research/${id}`) || []).map(f => f.name), name = latestBlinded(names), lens = LENSES.includes(b.lens) ? b.lens : "buffett";
  if (!name) throw Object.assign(new Error("This company has no evidence file yet. Run the research job with 'pack only' first; it takes a few minutes."), { code: 404 });
  const [pack, protocol] = await Promise.all([read(`research/${id}/${name}`), read("research/PROTOCOL.md")]);
  const prompt = heading === "verdict" ? await verdictPrompt(protocol, pack, lens, packKind(names, name)) : await questionPrompt(protocol, pack, heading, question.slice(0, 4000));
  return { prompt, heading, id, name, lens };
}
async function appendTo(p, row, message) {
  await ensureBranch();
  for (let i = 0; i < 4; i++) {
    const f = await getFile(p), w = await writeLines(p, [...lines(f.text), row], f.sha, message);
    if (w.ok) return;
    if (w.status !== 409 && w.status !== 422) throw new Error("GitHub said " + w.status);
    await new Promise(s => setTimeout(s, 400 * (i + 1)));
  }
  throw new Error("storage busy");
}
const logAsk = (id, entry) => appendTo(`desk/asks/${id}.jsonl`, entry, `Desk: full verdict asked (${id}) [skip ci]`);
// A verdict asked from the desk must be, call for call, the answer the AI gave (pasted ones are the owner's outside path)
export function sameAnswer(asks, e) {
  if (e.pasted) return null;
  const hit = asks.find(r => r.ask === String(e.ask || ""));
  if (!hit) return "That answer isn't in the log of answers the AI gave. Ask again, or save it to my notes";
  if (!hit.sig || hit.sig !== verdictSig(e.verdict)) return "This isn't the answer the AI gave. Save it to my notes instead";
  if (!hit.hash || hit.hash !== verdictHash(e.verdict)) return "The AI's wording has been changed since it answered. Only its own words can be queued; save this to my notes instead";
  return null;
}
// What the record says about the desk asks behind a queued verdict: how many, each result, which one was put forward
export function asksSummary(rows, askId) {
  const i = rows.findIndex(r => r.ask === askId);
  return { count: rows.length, results: rows.map(r => r.result), chosen: i >= 0 ? i + 1 : null };
}
// Private notes: kept on the comments branch (desk/notes/<id>.jsonl), sealed with the desk key (the repo is public).
async function notesFor(id) { const rows = lines((await getFile(`desk/notes/${id}.jsonl`)).text); return { notes: rows.filter(x => !x._locked).reverse(), locked: locked(rows) }; }
// The annual letter while I write it: one locked file per year in the private repo, seen only here until I publish it.
const letterPath = y => `desk/letters/${y}.jsonl`;
const validYear = y => /^(19|20|21)\d\d$/.test(String(y));
const addNote = n => appendTo(`desk/notes/${n.id}.jsonl`, n, `Desk note (${n.id}) [skip ci]`);

// ---------------------------------------------------------------- finishing research with my own AI, by file (jobs/outside.py)
// The research and write-up jobs keep each company's unfinished work in TRI-private main:pending-runs/: a status (what is
// done, what is waiting, the newest upload's result) and one text file with only the unfinished parts. The desk lists them,
// sends the file, and puts an uploaded answer on the private desk branch; a small request file on main starts the job that
// checks it. The file holds the prompts, so it is sent only to the signed-in owner and never stored in the public repo.
const PENDING = "pending-runs", UPLOADS = "desk/uploads", WORK = ["entry", "review", "writeups"], MAX_UPLOAD = 3500000;
async function privateText(p, ref) {   // raw, because GitHub's ordinary answer leaves out a file over 1 MB
  const r = await ghc(`/repos/${DATA_REPO}/contents/${p}?ref=${encodeURIComponent(ref)}`, { headers: { Accept: "application/vnd.github.raw+json" } });
  if (r.status === 404) return null;
  if (!r.ok) throw new Error(`GitHub said ${r.status}`);
  return r.text();
}
async function unfinished() {
  const [files, ups] = await Promise.all([privateFile(PENDING, PROMPT_MAIN), privateFile(UPLOADS, BRANCH)]);
  const names = (Array.isArray(files) ? files : []).map(f => f.name).filter(n => /^CIK\d{10}(?:-[A-Z.]{1,8})?-(entry|review|writeups)-status\.json$/.test(n));
  const jobs = await Promise.all(names.map(async n => { const { files: _codes, notes: _notes, ...j } = JSON.parse(await privateText(`${PENDING}/${n}`, PROMPT_MAIN) || "{}"); return j; }));
  const waiting = (Array.isArray(ups) ? ups : []).map(f => /^(CIK\d{10}(?:-[A-Z.]{1,8})?)-(entry|review|writeups)-(\d+)\.json$/.exec(f.name)).filter(Boolean).map(m => ({ id: m[1], kind: m[2], at: +m[3] }));
  return { jobs: jobs.filter(j => j.id), waiting };
}
// What is wrong with an upload that can be told at once, or null. The job checks the answers themselves (jobs/outside.py).
export function uploadProblem(b, st) {
  const ai = String(b.ai || "").trim(), texts = Array.isArray(b.texts) ? b.texts.map(String).filter(t => t.trim()) : [];
  if (!/[A-Za-z]{2}/.test(ai) || ai.length > 60) return "Say which AI wrote the answer, for example Claude Opus 5.";
  if (!texts.length) return "Choose the answer file, or paste the answer.";
  if (texts.reduce((n, t) => n + t.length, 0) > MAX_UPLOAD) return "That is too big for an answer (the limit is 3.5 MB).";
  if (!st) return "Nothing is waiting for this company any more.";
  const codes = [...new Set(texts.flatMap(t => [...t.matchAll(/"tri_answer"\s*:\s*"\s*(TRI-[A-Z2-7]{8})\s*"/gi)].map(m => m[1].toUpperCase())))];
  if (texts.some(t => t.trimStart().startsWith("TRI PENDING WORK FILE"))) return "That is the file I downloaded, not the AI's answer. Give that file to the AI, then upload what it gives back.";
  if (!codes.length) return "There is no answer in the asked format in it. The AI's answer has to hold \"tri_answer\" and the file's code. Ask the AI: \"Give the answer exactly as HOW TO ANSWER in the file says.\"";
  if (!codes.some(c => (st.codes || []).includes(c))) return `This answer (${codes[0]}) belongs to another company's file or to one that is no longer open.`;
  return null;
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
  if (req.method === "GET" && atBadSecret(req))
    return html(200, SHELL("Set up sign-in", `<div class="card"><h1>Almost there</h1><p>ADMIN_PATH in Vercel can't be used yet: ${esc(pathProblem(rawPath()))}. Use only letters, digits, - and _, 24 or more of them. Change it in Vercel (Settings, Environment Variables), then redeploy.</p></div>`));
  if (!atSecret(req) && !signedIn(req)) return notFound(res);
  if (req.method === "GET" && !action) {
    if (!atSecret(req)) return notFound(res);
    if (!configured()) return html(200, LOGIN("Sign-in isn't set up yet: ADMIN_PASSWORD_HASH in Vercel is missing or not a valid hash, then a redeploy."));
    if (!signedIn(req)) return html(200, LOGIN(""));
    return html(200, await readFile(path.join(process.cwd(), "private", "admin.html"), "utf8"));
  }
  if (action === "login" && req.method === "POST") {
    const b = await body(req);
    await new Promise(s => setTimeout(s, 400));                         // slow every try a little
    if (!configured() || !sameOrigin(req)) return html(401, LOGIN("That password didn't match."));
    let lock;
    try { await ensureBranch(); lock = await readLock(); }
    catch { return html(503, LOGIN("Sign-in can't check its lock right now (GitHub didn't answer). Try again in a minute.")); }
    const st = lockState(lock.rec);
    if (st.locked) return html(429, LOGIN(`Locked after ${MAX_TRIES} wrong tries. Try again after ${new Date(st.until).toISOString().slice(11, 16)} UTC.`));
    // Reserve the try BEFORE looking at the password: the wrong-try count is written first, against the
    // version just read, and only a try whose write landed is compared. Tries racing on one version get a
    // conflict and are refused uncompared, so parallel guesses can't share one counted try.
    const reserved = afterTry(lock.rec, false);
    let sha;
    try { sha = await writeLock(reserved, lock.sha); }
    catch { return html(503, LOGIN("Sign-in is busy (another try is being recorded). Try again in a minute.")); }
    const ok = passwordOk(b.password || "");
    if (!ok) {
      const left = MAX_TRIES - reserved.fails;
      return html(401, LOGIN(reserved.until ? `Wrong password. Sign-in is locked for ${LOCK_MINUTES} minutes.`
        : `Wrong password. ${left} ${left === 1 ? "try" : "tries"} left before a ${LOCK_MINUTES}-minute lock.`));
    }
    try { await writeLock(afterTry(reserved, true), sha); } catch { /* the try was counted; a stale count only costs tries */ }
    res.setHeader("Set-Cookie", `tri_admin=${token(Date.now() + HOURS * 3600000)}; Path=/; HttpOnly; Secure; SameSite=Strict; Max-Age=${HOURS * 3600}`);
    res.setHeader("Location", "/" + secretPath()); return res.status(303).end();
  }
  if (action === "logout") {
    // Only a POST from the desk itself signs out, so another site can't sign the owner out with a link or image.
    if (req.method !== "POST" || !sameOrigin(req)) { res.setHeader("Location", "/"); return res.status(303).end(); }
    res.setHeader("Set-Cookie", "tri_admin=; Path=/; HttpOnly; Secure; SameSite=Strict; Max-Age=0");
    res.setHeader("Location", "/"); return res.status(303).end();
  }

  // Everything below is for the signed-in owner only.
  if (!signedIn(req)) return res.status(401).json({ error: "Signed out. Sign in again at the desk's address." });
  if (req.method === "GET" && action === "held") {
    try { return res.status(200).json(await heldComments()); }
    catch (e) { return res.status(502).json({ error: "Couldn't read the held comments: " + e.message }); }
  }
  if (req.method === "GET" && action === "price") {   // the price look-up: any U.S. ticker, now or on a past date
    try { return res.status(200).json(await lookup(q.ticker, String(q.date || ""))); }
    catch (e) { return res.status(e.code || 502).json({ error: e.message }); }
  }
  if (req.method === "GET" && action === "price-test") {   // for a review: Test 7 at today's price, and the Cash it could use
    if (!validId(String(q.id || ""))) return res.status(400).json({ error: "bad company" });
    try { return res.status(200).json(await priceTest(String(q.id))); }
    catch (e) { return res.status(502).json({ error: "The record couldn't be read (" + e.message + ")." }); }
  }
  // The automatic jobs (how they did, when they run next, a button for each) and the reminders they open (see _jobs.js)
  if (req.method === "GET" && action === "jobs") {
    try { return res.status(200).json({ jobs: await jobList(gh, REPO, await isLive()) }); }
    catch (e) { return res.status(502).json({ error: "Couldn't read the jobs: " + e.message }); }
  }
  if (req.method === "GET" && action === "reminders") {
    try { return res.status(200).json({ reminders: await reminders(gh, REPO) }); }
    catch (e) { return res.status(502).json({ error: "Couldn't read the reminders: " + e.message }); }
  }
  if (req.method === "POST" && (action === "job-run" || action === "reminders-set")) {
    if (!sameOrigin(req)) return res.status(403).json({ error: "Wrong origin." });
    if (!process.env.GITHUB_TOKEN) return res.status(503).json({ error: "GITHUB_TOKEN isn't set in Vercel." });
    const b = await body(req);
    try {
      if (action === "job-run") { await runJob(gh, REPO, await isLive(), b); return res.status(200).json({ ok: true }); }
      return res.status(200).json({ ok: true, ...await setReminders(gh, REPO, b) });
    } catch (e) { return res.status(+e.code || 502).json({ error: e.message }); }
  }
  if (req.method === "POST" && action === "moderate") {
    if (!sameOrigin(req)) return res.status(403).json({ error: "Wrong origin." });
    const b = await body(req);
    try { return res.status(200).json({ ok: true, result: await moderate(String(b.thread || ""), String(b.comment || ""), b.decision) }); }
    catch (e) { return res.status(502).json({ error: "Couldn't save: " + e.message }); }
  }
  if (req.method === "GET" && action === "models") return res.status(200).json({ models: modelList(await modelChain()), headings: Object.entries(HEADINGS).map(([k, h]) => ({ key: k, title: h.title })),
    research: (await researchModels()).map(spec => ({ spec, label: modelLabel(spec) })) });
  if (req.method === "GET" && action === "prompts") {
    try {
      const [idx, edits] = await Promise.all([promptIndex(), privateFile(PROMPT_EDIT, BRANCH)]);
      const edited = new Set((Array.isArray(edits) ? edits : []).filter(f => f.name.endsWith(".txt")).map(f => f.name.slice(0, -4)));
      return res.status(200).json({ fields: idx.fields, max_chars: idx.max_chars, prompts: idx.prompts.map(p => ({ ...p, edited: edited.has(p.name) })) });
    } catch (e) { return res.status(502).json({ error: "Couldn't read the prompts from the private repo: " + e.message }); }
  }
  if (req.method === "GET" && action === "prompt") {
    const name = String(q.name || "");
    try {
      const idx = await promptIndex(), p = idx.prompts.find(x => x.name === name);
      if (!p) return res.status(404).json({ error: "There is no prompt by that name." });
      const ref = String(q.ref || "");
      if (ref) {   // one earlier version, to load into the editor
        if (!/^[0-9a-f]{40}$/.test(ref)) return res.status(400).json({ error: "bad version" });
        const f = await privateFile(`${PROMPT_EDIT}/${name}.txt`, ref);
        return res.status(200).json({ text: f ? f.text : null });
      }
      const [orig, edit, history] = await Promise.all([privateFile(`${PROMPT_ORIG}/${name}.txt`, PROMPT_MAIN), privateFile(`${PROMPT_EDIT}/${name}.txt`, BRANCH), promptHistory(name)]);
      if (!orig) return res.status(502).json({ error: "The original of this prompt is missing from the private repo." });
      return res.status(200).json({ ...p, original: orig.text, edited: edit ? edit.text : null, sha: edit ? edit.sha : null, history });
    } catch (e) { return res.status(502).json({ error: "Couldn't read the prompt: " + e.message }); }
  }
  if (req.method === "POST" && (action === "prompt-save" || action === "prompt-reset")) {
    if (!sameOrigin(req)) return res.status(403).json({ error: "Wrong origin." });
    if (!process.env.GITHUB_TOKEN) return res.status(503).json({ error: "GITHUB_TOKEN isn't set in Vercel." });
    const b = await body(req), name = String(b.name || "");
    const saved = async edited => {   // the files for my own AI carry these prompts: made again now, else by the next write-up run
      const files = await gh(`/repos/${REPO}/actions/workflows/own-ai-files.yml/dispatches`, { method: "POST", body: JSON.stringify({ ref: "main" }) }).then(r => r.ok, () => false);
      return res.status(200).json({ ok: true, edited, files });
    };
    try {
      const idx = await promptIndex(), p = idx.prompts.find(x => x.name === name);
      if (!p) return res.status(404).json({ error: "There is no prompt by that name." });
      const cur = await privateFile(`${PROMPT_EDIT}/${name}.txt`, BRANCH);
      if (String(b.sha || "") !== String(cur ? cur.sha : "")) return res.status(409).json({ error: "The prompt was changed elsewhere since you opened it. Reload it, then save again." });
      if (action === "prompt-reset") {
        if (!cur) return res.status(200).json({ ok: true, edited: false });
        await writePrivate(`${PROMPT_EDIT}/${name}.txt`, null, cur.sha, `Desk: prompt "${p.title}" back to the original [skip ci]`);
        return saved(false);
      }
      const text = String(b.text ?? "").replace(/\r\n?/g, "\n");
      const errs = promptProblems(p, idx.fields, idx.max_chars, text);
      if (errs.length) return res.status(400).json({ error: "Not saved: " + errs.join("; ") + "." });
      const orig = await privateFile(`${PROMPT_ORIG}/${name}.txt`, PROMPT_MAIN);
      if (orig && orig.text === text) {   // the same as the original: keep no edited copy
        if (cur) await writePrivate(`${PROMPT_EDIT}/${name}.txt`, null, cur.sha, `Desk: prompt "${p.title}" back to the original [skip ci]`);
        return saved(false);
      }
      await writePrivate(`${PROMPT_EDIT}/${name}.txt`, text, cur ? cur.sha : null, `Desk: prompt "${p.title}" edited [skip ci]`);
      return saved(true);
    } catch (e) { return res.status(e.code || 502).json({ error: e.code ? e.message : "Couldn't save: " + e.message }); }
  }
  if (req.method === "GET" && action === "outside") {
    try { return res.status(200).json(await unfinished()); }
    catch (e) { return res.status(502).json({ error: "Couldn't read the unfinished work: " + e.message }); }
  }
  if (req.method === "GET" && action === "outside-file") {
    const id = String(q.id || ""), kind = String(q.kind || "");
    if (!/^CIK\d{10}(?:-[A-Z.]{1,8})?$/.test(id) || !WORK.includes(kind)) return res.status(400).json({ error: "bad company" });
    try {
      const [st, text] = await Promise.all([privateText(`${PENDING}/${id}-${kind}-status.json`, PROMPT_MAIN), privateText(`${PENDING}/${id}-${kind}-file.txt`, PROMPT_MAIN)]);
      const file = JSON.parse(st || "{}").file;
      if (!text || !file) return res.status(404).json({ error: "There is no file for this company right now." });
      res.setHeader("Content-Type", "text/plain; charset=utf-8");
      res.setHeader("Content-Disposition", `attachment; filename="${String(file.name).replace(/[^A-Za-z0-9._-]/g, "-")}"`);
      return res.status(200).send(text);
    } catch (e) { return res.status(502).json({ error: "Couldn't read the file: " + e.message }); }
  }
  if (req.method === "POST" && action === "outside-upload") {
    if (!sameOrigin(req)) return res.status(403).json({ error: "Wrong origin." });
    if (!process.env.GITHUB_TOKEN) return res.status(503).json({ error: "GITHUB_TOKEN isn't set in Vercel." });
    const b = await body(req), id = String(b.id || ""), kind = String(b.kind || "");
    if (!/^CIK\d{10}(?:-[A-Z.]{1,8})?$/.test(id) || !WORK.includes(kind)) return res.status(400).json({ error: "bad company" });
    try {
      const st = JSON.parse(await privateText(`${PENDING}/${id}-${kind}-status.json`, PROMPT_MAIN) || "null");
      const why = uploadProblem(b, st);
      if (why) return res.status(400).json({ error: why });
      const at = new Date();
      await writePrivate(`${UPLOADS}/${id}-${kind}-${at.getTime()}.json`, JSON.stringify({ ai: String(b.ai).trim(), at: at.toISOString(), texts: b.texts.map(String).filter(t => t.trim()) }), null, `Desk: answer uploaded (${id} ${kind}) [skip ci]`);
      const ask = kind === "writeups" ? `requests/plain/${id}.json` : `requests/research/${id}-own-${kind}.json`;
      let started = true;   // a request already there starts the job, which reads every waiting upload
      if (!await readMain(ask).catch(() => null)) {
        try { await putNew(ask, JSON.stringify({ id, at: at.toISOString(), ...(kind === "writeups" ? {} : { own: kind }) }) + "\n", `Desk: an answer to read (${id})`); }
        catch { started = false; }
      }
      return res.status(200).json({ ok: true, started });
    } catch (e) { return res.status(502).json({ error: "Couldn't save the answer: " + e.message }); }
  }
  if (req.method === "POST" && action === "ask") {
    if (!sameOrigin(req)) return res.status(403).json({ error: "Wrong origin." });
    if (!process.env.GITHUB_TOKEN) return res.status(503).json({ error: "GITHUB_TOKEN isn't set in Vercel." });
    try { return res.status(200).json(await askAI(await body(req))); }
    catch (e) { return res.status(e.code || 502).json({ error: e.message, tried: e.tried || [] }); }
  }
  if (req.method === "POST" && action === "ask-prompt") {   // the file name says nothing about the company: the AI must not know it
    if (!sameOrigin(req)) return res.status(403).json({ error: "Wrong origin." });
    if (!process.env.GITHUB_TOKEN) return res.status(503).json({ error: "GITHUB_TOKEN isn't set in Vercel." });
    try {
      const p = await askPrompt(await body(req)), at = new Date().toISOString();
      const what = p.heading === "verdict" ? "verdict-" + { buffett: "Warren", munger: "Munger", mechanical: "Abacus" }[p.lens] : "question";
      return res.status(200).json({ text: p.prompt, name: `TRI-prompt-${what}-${at.slice(0, 10)}-${at.slice(11, 16).replace(":", "")}UTC.txt` });
    } catch (e) { return res.status(e.code || 502).json({ error: e.message }); }
  }
  if (req.method === "GET" && action === "notes") {
    const id = String(q.id || "");
    if (!validId(id)) return res.status(400).json({ error: "bad company" });
    try { return res.status(200).json(await notesFor(id)); } catch (e) { return res.status(502).json({ error: e.message }); }
  }
  if (req.method === "POST" && action === "note") {
    if (!sameOrigin(req)) return res.status(403).json({ error: "Wrong origin." });
    const b = await body(req), id = String(b.id || ""), answer = String(b.answer || "").trim();
    if (!validId(id) || answer.length < 10) return res.status(400).json({ error: "There is nothing to save yet." });
    const n = { at: new Date().toISOString(), id, heading: HEADINGS[b.heading] ? b.heading : "other", question: String(b.question || "").slice(0, 4000),
      model: String(b.model || "").slice(0, 120), answer: answer.slice(0, 30000), names_company: Boolean(b.names_company), pasted: Boolean(b.pasted) };
    try { await addNote(n); return res.status(200).json({ ok: true }); } catch (e) { return res.status(502).json({ error: "Couldn't save: " + e.message }); }
  }
  if (req.method === "GET" && action === "letters") {   // the finished years still without a letter
    try { return res.status(200).json({ years: letterYears(JSON.parse(await readMain("site/data/site.json"))) }); }
    catch (e) { return res.status(502).json({ error: "Couldn't read the record: " + e.message }); }
  }
  if (req.method === "GET" && action === "letter") {
    if (!validYear(q.year)) return res.status(400).json({ error: "bad year" });
    try {
      const f = await getFile(letterPath(q.year)), rows = lines(f.text);
      if (locked(rows)) return res.status(409).json({ error: "The saved draft was locked with a different key. Put the old key in the Vercel variable DESK_KEY_OLD and reload" });
      const [site, rv, rt, wv, wt] = await Promise.all(["site.json", "values-random.csv", "trades-random.csv", "values-wc.csv", "trades-wc.csv"].map(n => readMain("site/data/" + n)));
      const fresh = letterDraft(+q.year, JSON.parse(site), { random: { values: rv, trades: rt }, wc: { values: wv, trades: wt } });
      return res.status(200).json({ draft: rows.at(-1) || null, sha: f.sha || null, fresh });
    } catch (e) { return res.status(502).json({ error: "Couldn't read the draft: " + e.message }); }
  }
  if (req.method === "POST" && action === "letter-draft") {
    if (!sameOrigin(req)) return res.status(403).json({ error: "Wrong origin." });
    const b = await body(req), text = String(b.text ?? "");
    if (!validYear(b.year) || !text.trim() || text.length > 200000) return res.status(400).json({ error: "There is nothing to save, or it is too long" });
    try {
      await ensureBranch();
      const f = await getFile(letterPath(b.year));
      if (String(f.sha || "") !== String(b.sha || "")) return res.status(409).json({ error: "This draft was changed in another window since it was opened here. Copy my text, reload, then save again" });
      const at = new Date().toISOString(), w = await writeLines(letterPath(b.year), [{ at, text }], f.sha, `Desk: letter draft for ${b.year} [skip ci]`);
      if (!w.ok) throw new Error("GitHub said " + w.status);
      return res.status(200).json({ ok: true, at, sha: (await getFile(letterPath(b.year))).sha || null });
    } catch (e) { return res.status(502).json({ error: "Couldn't save: " + e.message }); }
  }
  if (req.method === "POST" && action === "review-research") {   // the AIs read a holding's newest filings before I review it
    if (!sameOrigin(req)) return res.status(403).json({ error: "Wrong origin." });
    if (!process.env.GITHUB_TOKEN) return res.status(503).json({ error: "GITHUB_TOKEN isn't set in Vercel." });
    const id = String((await body(req)).id || "");
    if (!validId(id)) return res.status(400).json({ error: "bad company" });
    let site;
    try { site = JSON.parse(await readMain("site/data/site.json") || "{}"); }
    catch { return res.status(503).json({ error: "Couldn't check the record (GitHub didn't answer). Try again in a minute" }); }
    if (!(site.portfolios?.wc?.positions || []).some(x => x.id === id && !x.exit)) return res.status(409).json({ error: "The Warren–Charlie Portfolio doesn't hold this company" });
    const r = await gh(`/repos/${REPO}/actions/workflows/research.yml/dispatches`, { method: "POST", body: JSON.stringify({ ref: "main", inputs: { id, kind: "review", pack_only: "no" } }) });
    if (r.status === 204) return res.status(200).json({ ok: true });
    return res.status(502).json({ error: r.status === 403 || r.status === 404 ? "The GitHub token can't start jobs. Give it Actions: Read and write" : `GitHub said ${r.status}` });
  }
  if (req.method === "POST" && action === "research") {   // "Run the research again" after the two AIs couldn't agree
    if (!sameOrigin(req)) return res.status(403).json({ error: "Wrong origin." });
    if (!process.env.GITHUB_TOKEN) return res.status(503).json({ error: "GITHUB_TOKEN isn't set in Vercel." });
    const id = String((await body(req)).id || "");
    if (!validId(id)) return res.status(400).json({ error: "bad company" });
    // Only after a stalemate, before the owner decides. The reason is built here from the record, so a
    // re-run that sets an earlier verdict aside always says why (P8)
    let pk;
    try { pk = (JSON.parse(await readMain("site/data/site.json") || "{}").picks || []).find(p => p.id === id); }
    catch { return res.status(503).json({ error: "Couldn't check the record (GitHub didn't answer). Try again in a minute" }); }
    const st = pk && (pk.stalemates || []).slice(-1)[0];
    if (!st || pk.ai || pk.owner) return res.status(409).json({ error: "The research is run again from here only after the two AIs couldn't agree, and before I decide." });
    const rerun_reason = `The two AIs couldn't agree on the research of ${st.date}`;
    const r = await gh(`/repos/${REPO}/actions/workflows/research.yml/dispatches`, { method: "POST",
      body: JSON.stringify({ ref: "main", inputs: { id, kind: "entry", pack_only: "no", rerun_reason } }) });
    if (r.status === 204) return res.status(200).json({ ok: true });
    return res.status(502).json({ error: r.status === 403 || r.status === 404 ? "The GitHub token can't start jobs. Give it Actions: Read and write." : `GitHub said ${r.status}` });
  }
  if (req.method === "POST" && action === "retry") {   // "Retry now": research that stopped because the free AIs were out
    // Signed in is checked above for every action. This writes requests/research/<id>.json to main (Contents access
    // only); the push starts research-retry.yml, which starts the research unless it is already running.
    if (!sameOrigin(req)) return res.status(403).json({ error: "Wrong origin." });
    if (!process.env.GITHUB_TOKEN) return res.status(503).json({ error: "GITHUB_TOKEN isn't set in Vercel." });
    const b = await body(req), id = String(b.id || "");
    if (!validId(id)) return res.status(400).json({ error: "bad company" });
    let site;
    try { site = await readMain("site/data/site.json"); }
    catch { return res.status(503).json({ error: "Couldn't check the record (GitHub didn't answer). Try again in a minute" }); }
    const pk = (JSON.parse(site || "{}").picks || []).find(p => p.id === id);
    if (!pk || pk.ai || pk.owner || (pk.stalemates || []).length) return res.status(409).json({ error: "This company isn't waiting for research: it already has a verdict or a decision." });
    if (await readMain(`requests/research/${id}.json`).catch(() => null)) return res.status(409).json({ error: "A retry for this company is already on its way. It starts within a few minutes." });
    // No time limit: a press is turned away only while one for this company is on its way (above); research-retry.yml drops
    // it if that company's research is already running.
    const ch = retryChoice(b, await researchModels());
    if (ch.error) return res.status(400).json({ error: ch.error });
    try { await putNew(`requests/research/${id}.json`, JSON.stringify({ id, at: new Date().toISOString(), ...ch }) + "\n", `Desk: retry research (${id})`); }
    catch (e) { return res.status(502).json({ error: String(e.message || e) }); }
    return res.status(200).json({ ok: true });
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
    if (!items.length) return res.status(400).json({ error: "There is nothing to save." });
    for (const e of items) { const why = entryProblem(e); if (why) return res.status(400).json({ error: why }); }
    for (const e of items.filter(e => e.type === "review")) e.decided_at = new Date().toISOString();   // the server's clock: a sale or top-up uses the first close after it
    for (const e of items.filter(e => e.type === "chatbot_verdict")) {
      // P8: the first AI verdict stands; a hand-asked one can't replace it
      try {
        const site = JSON.parse(await readMain("site/data/site.json") || "{}"), pk = (site.picks || []).find(p => p.id === e.id);
        if (pk && (pk.ai || (pk.stalemates || []).length)) return res.status(409).json({ error: pk.ai ? "This company already has an AI verdict, and the first one stands. Save this answer to my notes instead" : "The two AIs couldn't agree on this company, and a pasted verdict can't stand in for theirs. Save this answer to my notes instead" });
      } catch { return res.status(503).json({ error: "Couldn't check the record (GitHub didn't answer). Try again in a minute" }); }
      // Every full verdict asked from the desk for this company goes on the record with it, pasted or not
      e.pasted = Boolean(e.pasted);
      let asks;
      try { asks = lines((await getFile(`desk/asks/${e.id}.jsonl`)).text); }
      catch { return res.status(503).json({ error: "Couldn't check the log of answers (GitHub didn't answer). Try again in a minute" }); }
      const bad = sameAnswer(asks, e);
      if (bad) return res.status(409).json({ error: bad });
      e.desk_asks = asksSummary(asks, e.pasted ? "" : String(e.ask || ""));
      delete e.ask;
    }
    const name = String(b.name || `${items[0].type}-${Date.now()}.json`).replace(/[^A-Za-z0-9._-]/g, "-").slice(0, 100);
    try {
      const sha = await putNew(`inbox/${Date.now().toString(36)}-${name}`, JSON.stringify(items.length === 1 ? items[0] : items, null, 2) + "\n", `Owner desk: ${items[0].type} ${items[0].id || ""}`.trim());
      return res.status(200).json({ ok: true, commit: sha });
    } catch (e) { return res.status(502).json({ error: "Couldn't save: " + e.message }); }
  }
  return notFound(res);
}
