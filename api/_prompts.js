// The prompts the site's server code uses (the comment moderator and the desk's Ask the AI box). Like the research jobs'
// prompts (jobs/prompts.py) they are not in this public repo: the owner doesn't want visitors to read them.
// They live in the private repo, read with the same GITHUB_TOKEN as the comments:
//   main:prompts/<name>         the originals, each checked against its fingerprint below (the same as jobs/prompts.py PINS)
//   comments:desk/prompts/<name>.txt   the owner's edited copy, saved from the desk; used instead of the original
// If they can't be read, or an original doesn't match, load() throws: the moderator then holds the comment for the owner
// and the desk says why. Nothing here logs a prompt's text.
// Files starting with "_" in api/ are helpers, not routes, on Vercel.
import { createHash } from "node:crypto";

const REPO = process.env.TRI_DATA_REPO || "Orbis-Cap/TRI-private";
const EDIT_BRANCH = process.env.TRI_COMMENTS_BRANCH || "comments";
export const PINS = {
  "research_task.txt": "8d04fb3cc5ccbd975e4933ac89835650142018e95d01ab9dfeb0493aa946bbbd",
  "lens_buffett.txt": "4fadbc9e51931ac9b52fcf2272a8882fc318caacfe39e0ccab6bcffdc7a7ace5",
  "lens_munger.txt": "58b31ae1528c6fc75dddee6b3277ef72755b561cf32b80a23f1cb066e867b8c2",
  "lens_mechanical.txt": "27faec02bd59a0235e2566facc5ee907dbbf73697c6fb009897587a9d1bc27a2",
  "moderator.txt": "cc60c92b462a1debfd318b82815be3fd1676f647b3c1662c97c08e59ace2a0db",
  "desk_question.txt": "2202da4ead5413e1324fb92de681ad47466a036099dffc2157f8b34b6ea41464",
  "desk_rephrase.txt": "5b4841432589b70c718773d5b14e3af946270f38bbfd63b12014d168e2efc1a9",
  "desk_styles.json": "e18c1dce9ccd80979a88a43252ec7006a9227425498bd0e39e2b583821555fbc"
};
const KEEP_MS = 5 * 60000;   // an instance re-reads after five minutes, so a desk edit is used within minutes
const cache = new Map();     // file -> { text, at }
let stub = null;
export const _setPromptsForTest = m => { stub = m; cache.clear(); };

async function fetchText(path, ref) {
  const r = await fetch(`https://api.github.com/repos/${REPO}/contents/${path}?ref=${ref}`, { signal: AbortSignal.timeout(6000),
    headers: { Authorization: `Bearer ${process.env.GITHUB_TOKEN}`, Accept: "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "tri-prompts" } });
  if (r.status === 404) return null;
  if (!r.ok) throw new Error(`GitHub said ${r.status}`);
  return Buffer.from((await r.json()).content || "", "base64").toString("utf8");
}

// The text to use for one file: the edited copy (for a .txt prompt) when there is one, else the checked original.
export async function load(file) {
  if (!PINS[file]) throw new Error("unknown prompt " + file);
  if (stub) { if (!(file in stub)) throw new Error("prompt not available"); return stub[file]; }
  const hit = cache.get(file);
  if (hit && Date.now() - hit.at < KEEP_MS) return hit.text;
  if (!process.env.GITHUB_TOKEN) throw new Error("GITHUB_TOKEN isn't set, so the prompts in the private repo can't be read");
  const [orig, edit] = await Promise.all([fetchText(`prompts/${file}`, "main"),
    file.endsWith(".txt") ? fetchText(`desk/prompts/${file}`, EDIT_BRANCH) : Promise.resolve(null)]);
  if (orig === null) throw new Error("the original prompt is missing from the private repo");
  if (createHash("sha256").update(orig, "utf8").digest("hex") !== PINS[file]) throw new Error("the original prompt in the private repo differs from the reviewed one");
  const text = edit ?? orig;
  cache.set(file, { text, at: Date.now() });
  return text;
}

// Fill {{PARTS}} in one pass: text put in is never scanned again; a part with no value stays as written.
export const render = (t, values) => t.replace(/\{\{([A-Z_]+)\}\}/g, (m, k) => Object.prototype.hasOwnProperty.call(values, k) ? String(values[k]) : m);
