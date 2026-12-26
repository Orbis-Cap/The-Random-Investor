// The desk's "Ask the AI" box (owner only; called from api/admin.js after sign-in).
// The owner picks a company, a heading (one of the seven tests, the whole verdict, or a free
// question), types a question and picks a model. The server sends the research rules plus that
// company's BLINDED evidence pack (no name, ticker or price) to the chosen free model and returns
// the answer. "Ask again" asks afresh; "Rephrase" rewrites the last answer without new facts.
// Files starting with "_" in api/ are helpers, not routes, on Vercel.
//
// Rules kept here, not left to the page:
//   - A full verdict gets the prompt one of the three bots gets, word for word (the owner's question
//     box is not added), so it is judged exactly like an automatic one and can go to the queue.
//   - The same prompt can be downloaded for a chatbot the owner uses (askPrompt in api/admin.js).
//   - Answers come only from the blinded pack. The page warns when a question names the company.
//   - Keys stay on the server (GEMINI_API_KEY, OPENROUTER_API_KEY in Vercel).

import { load, render } from "./_prompts.js";

export const HEADINGS = {
  verdict: { title: "All seven tests: a full verdict" },
  understand: { n: 1, title: "Test 1, Understandable business" },
  moat: { n: 2, title: "Test 2, Lasting advantage" },
  economics: { n: 3, title: "Test 3, Good economics" },
  management: { n: 4, title: "Test 4, Honest, able management" },
  balance: { n: 5, title: "Test 5, Sound balance sheet" },
  predict: { n: 6, title: "Test 6, Predictable future" },
  valuation: { n: 7, title: "Test 7, Sensible price (worked out by the script from the price)" },
  nutshell: { title: "The business in a nutshell" },
  other: { title: "Anything else about this company" }
};
// The rephrase choices: their wording is in the private repo (desk_styles.json, api/_prompts.js); only the names are here.
export const STYLES = { tidy: true, plain: true, short: true, wc: true };
const PACK_NOTE = "# Evidence pack (computed by the script; do not recalculate)";
// The evidence file's text as the research jobs send it (Python's json.dumps: ", " and ": ", every number as it was written).
// Worked on the text itself, because reading it into JavaScript would turn 1.0 into 1.
export const asSent = text => String(text).replace(/"(?:[^"\\]|\\.)*"|\s+|[,:]/g, t => t === "," ? ", " : t === ":" ? ": " : t[0] === '"'
  ? t.replace(/[\u0080-\uffff]/g, c => "\\u" + c.charCodeAt(0).toString(16).padStart(4, "0")) : "");
const rulesAndEvidence = (protocol, pack) => protocol + "\n\n" + PACK_NOTE + "\n```json\n" + asSent(pack) + "\n```\n\n";   // jobs/review.py _head

// The prompts themselves are in the private repo (api/_prompts.js); each of these throws if they can't be read.
// pack is always the blinded evidence file's own text. tests/test_same_prompts.py compares them with the jobs' prompts.
export const LENSES = ["buffett", "munger", "mechanical"];   // Warren Bot, Munger Bot, Abacus Bot (jobs/research.py ROLES)
export async function verdictPrompt(protocol, pack, lens = "buffett", kind = "entry") {   // exactly what that bot gets: jobs/research.py build_prompt, then with_role
  const [task, role] = await Promise.all([load("research_task.txt"), load(`lens_${LENSES.includes(lens) ? lens : "buffett"}.txt`)]);
  return render(role, { PROMPT: render(task, { PROTOCOL: protocol, PACK: asSent(pack), KIND: kind }) });
}

export async function questionPrompt(protocol, pack, heading, question) {
  const h = HEADINGS[heading] || HEADINGS.other;
  return render(await load("desk_question.txt"), { RULES_AND_EVIDENCE: rulesAndEvidence(protocol, pack),
    TOPIC: `${h.title}${h.n ? ` (section 2 of the research rules, Test ${h.n})` : ""}`, QUESTION: question });
}

export async function rephrasePrompt(answer, style) {
  const styles = JSON.parse(await load("desk_styles.json"));
  return render(await load("desk_rephrase.txt"), { STYLE: styles[style] || styles.plain, ANSWER: answer });
}

// The services the desk and the comment moderator can call. The research jobs' list (research/models-in-use.json) may
// also name others, whose keys live only in GitHub Actions; those are left out here rather than tried and failed.
export const callable = chain => (chain || []).filter(x => /^(gemini|openrouter):/.test(x));

// The names shown on the desk: "openrouter:nvidia/nemotron-3-ultra-550b-a55b:free" is "Nemotron 3 Ultra (NVIDIA)".
// niceAi in private/admin.html does the same for names already on the record.
const MAKERS = { google: "Google", nvidia: "NVIDIA", "z-ai": "Z.ai", openai: "OpenAI", meta: "Meta", "meta-llama": "Meta", mistralai: "Mistral", deepseek: "DeepSeek", qwen: "Qwen" };
export function modelLabel(spec) {
  const m = /^(gemini|openrouter|groq|nvidia|cloudflare):(.+)$/.exec(String(spec || "").trim());
  if (!m) return String(spec || "");
  if (m[2] === "openrouter/free") return "Any free AI (OpenRouter picks)";
  const [maker, id] = m[1] === "gemini" ? ["google", m[2]] : m[2].replace(/:free$/, "").replace(/^@cf\//, "").split("/");
  const name = String(id || maker).split("-").filter(w => !/^(a?\d+(\.\d+)?[bm]|reasoning|instruct|it|preview|latest|exp|\d{3,})$/i.test(w))
    .map(w => /^(glm|gpt)$/i.test(w) ? w.toUpperCase() : w.charAt(0).toUpperCase() + w.slice(1)).join(" ");
  return `${name} (${MAKERS[maker] || maker}${{groq: ", via Groq", nvidia: ", via NVIDIA", cloudflare: ", via Cloudflare"}[m[1]] || ""})`;
}
export function modelList(chain) {
  return [{ spec: "auto", label: "Automatic (best free model)" }, ...chain.map(spec => ({ spec, label: modelLabel(spec) }))];
}

const textOf = j => ((j.candidates || [])[0]?.content?.parts || []).filter(p => !p.thought && p.text).map(p => p.text).join("");

// One model, one try. Returns { text, model } (model = the one that actually answered).
export async function callModel(spec, prompt, { json = false, temperature = 0.2, ms = 45000 } = {}) {
  const i = spec.indexOf(":"), prov = spec.slice(0, i), model = spec.slice(i + 1);
  const signal = AbortSignal.timeout(ms);
  if (prov === "gemini") {
    if (!process.env.GEMINI_API_KEY) throw new Error("GEMINI_API_KEY isn't set in Vercel");
    const r = await fetch(`https://generativelanguage.googleapis.com/v1beta/models/${encodeURIComponent(model)}:generateContent`, { method: "POST", signal,
      headers: { "Content-Type": "application/json", "x-goog-api-key": process.env.GEMINI_API_KEY },
      body: JSON.stringify({ contents: [{ parts: [{ text: prompt }] }], generationConfig: { temperature, ...(json ? { responseMimeType: "application/json" } : {}) } }) });
    if (!r.ok) throw Object.assign(new Error(`${modelLabel(spec)} said ${r.status}${r.status === 429 ? " (its free quota is used up for now)" : ""}`), { status: r.status });
    const t = textOf(await r.json());
    if (!t.trim()) throw new Error(modelLabel(spec) + " gave an empty answer");
    return { text: t, model: spec };
  }
  if (prov === "openrouter") {
    if (!process.env.OPENROUTER_API_KEY) throw new Error("OPENROUTER_API_KEY isn't set in Vercel");
    const r = await fetch("https://openrouter.ai/api/v1/chat/completions", { method: "POST", signal,
      headers: { "Content-Type": "application/json", Authorization: "Bearer " + process.env.OPENROUTER_API_KEY },
      body: JSON.stringify({ model, temperature, ...(json ? { response_format: { type: "json_object" } } : {}), messages: [{ role: "user", content: prompt }] }) });
    if (!r.ok) throw Object.assign(new Error(`${modelLabel(spec)} said ${r.status}${r.status === 429 ? " (busy or out of free quota)" : ""}`), { status: r.status });
    const j = await r.json(), t = j.choices?.[0]?.message?.content || "";
    if (!t.trim()) throw new Error(modelLabel(spec) + " gave an empty answer");
    return { text: t, model: "openrouter:" + (j.model || model) };
  }
  throw new Error("unknown model " + spec);
}

// "auto" walks the chain, best first, inside one time budget (the desk call must finish in time).
export async function askChain(specs, prompt, opts = {}, call = callModel, budgetMs = 52000) {
  const stop = Date.now() + budgetMs, tried = [];
  for (const spec of specs) {
    const left = stop - Date.now();
    if (left < 5000) break;
    try { return { ...(await call(spec, prompt, { ...opts, ms: Math.min(45000, left) })), tried }; }
    catch (e) { tried.push(e.name === "TimeoutError" ? modelLabel(spec) + " took too long" : e.message); }
  }
  const err = new Error(tried.length ? "No model answered. " + tried.join("; ") + "." : "No model was tried in the time allowed.");
  err.tried = tried; throw err;
}

// The overall result of a full-verdict answer, for the log of every ask ("unreadable" when it isn't the JSON shape)
export function overallOf(text) {
  try { const t = String(text).replace(/^\s*```(json)?/, "").replace(/```\s*$/, ""); const v = JSON.parse(t.slice(t.indexOf("{"), t.lastIndexOf("}") + 1));
    if (["pass", "fail"].includes(v.overall)) return v.overall;
    const r = (v.tests || []).map(x => x.result); return r.length >= 6 ? (r.every(x => x === "pass") ? "pass" : "fail") : "unreadable"; }
  catch { return "unreadable"; }
}

// A fingerprint of a full verdict's calls (overall and every test), so a saved verdict can be matched to
// the answer the AI actually gave. null when the text isn't a verdict.
export function verdictSig(v) {
  try {
    if (typeof v === "string") { const t = v.replace(/^\s*```(json)?/, "").replace(/```\s*$/, ""); v = JSON.parse(t.slice(t.indexOf("{"), t.lastIndexOf("}") + 1)); }
    const tests = (v.tests || []).map(t => `${+t.id}:${t.result}`).sort();
    return tests.length ? `${v.overall || "-"}|${tests.join(",")}` : null;
  } catch { return null; }
}

// A fingerprint of the WHOLE verdict (every word of the reasoning too): sha256 of canonical JSON (sorted keys, no spaces)
import { createHash } from "node:crypto";
const canon = v => Array.isArray(v) ? "[" + v.map(canon).join(",") + "]"
  : v && typeof v === "object" ? "{" + Object.keys(v).sort().map(k => JSON.stringify(k) + ":" + canon(v[k])).join(",") + "}" : JSON.stringify(v);
export function verdictHash(v) {
  try {
    if (typeof v === "string") { const t = v.replace(/^\s*```(json)?/, "").replace(/```\s*$/, ""); v = JSON.parse(t.slice(t.indexOf("{"), t.lastIndexOf("}") + 1)); }
    return createHash("sha256").update(canon(v)).digest("hex");
  } catch { return null; }
}

// What the research on that evidence file was: a yearly review, or a new company (the evidence alone counts as new)
export const packKind = (names, pack) => { const day = pack.slice(0, 10), has = k => names.some(n => new RegExp(`^${day}-${k}(-\\d+)?\\.json$`).test(n)); return has("review") && !has("entry") ? "review" : "entry"; };

// The latest blinded pack file name in a directory listing
export function latestBlinded(names) {
  // <date>-pack-blinded.json is run 1 of that day; <date>-2-pack-blinded.json is run 2, and so on
  const key = n => { const m = n.match(/^(\d{4}-\d{2}-\d{2})(?:-(\d+))?-pack-blinded\.json$/); return m ? [m[1], +(m[2] || 1)] : null; };
  return names.filter(key).sort((a, b) => { const x = key(a), y = key(b); return x[0] < y[0] ? -1 : x[0] > y[0] ? 1 : x[1] - y[1]; }).pop() || null;
}
