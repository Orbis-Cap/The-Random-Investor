// The desk's Automation tab and its reminders (used only by api/admin.js, after sign-in).
// JOBS lists every automatic job. Its times and its title (the workflow's own name, which the watchdog's reminders use) are
// copied from .github/workflows/*.yml; tests/admin_jobs.mjs fails if the two ever differ or a workflow is missing here. GO LIVE and Reset are left out of
// the runnable jobs on purpose: they are started on GitHub with a typed word, never from a button.
//
// run(live, body) gives the inputs a press sends, or an { error }. A job without run can't be started from here.

const CASES = Array.from({ length: 12 }, (_, i) => String(i + 1));
export const JOBS = [
  { key: "daily", file: "daily.yml", title: "Daily record", group: "record", name: "Nightly record", crons: ["45 21 * * 1-5", "50 22 * * 1-5", "55 23 * * 1-5", "58 0 * * 2-6", "59 1 * * 2-6"], times: "Five passes every weekday night, after the U.S. close",
    does: "Records closing prices, dividends, splits and the buys that are due, holds the yearly random reviews, looks for new SEC filings, and stamps the record.", run: () => ({}) },
  { key: "weekly", file: "weekly.yml", title: "Weekly universe and draw", group: "record", name: "Weekly draw", crons: ["15 14 * * *"], times: "Every day",
    does: "Draws a company, but only if none was drawn in the past seven days.", label: "Try it without drawing", ask: "Run a trial of the draw? It checks the list of stocks and the random number, and records nothing.", run: () => ({ step: "check" }) },
  { key: "sweep", file: "draw-sweep.yml", title: "Draw safety net", group: "record", name: "Draw safety net", crons: ["7,22,37,52 * * * *"], times: "Every 15 minutes",
    does: "Finishes a draw that was asked for and never completed. It can only bring the same company.", run: () => ({}) },
  { key: "build", file: "build.yml", title: "Verify and build", group: "record", name: "Check and rebuild", crons: [], times: "After every change",
    does: "Checks what I save here, adds it to the record and rebuilds the site.", run: () => ({}) },
  { key: "archive", file: "archive.yml", title: "Monthly archive and mirrors", group: "record", name: "Monthly copy", crons: ["0 6 1 * *"], times: "On the 1st of each month", testNote: "Until the site goes live it only rehearses.",
    does: "Makes a downloadable copy of the whole site and record, and seals a finished year.", label: "Rehearse", liveLabel: "Make this month's copy", ask: "Rehearse the monthly copy? Nothing is recorded or published.",
    liveAsk: "Make this month's copy now? It is added to the record, once a month at most.", run: live => ({ rehearse: live ? "false" : "true" }) },
  { key: "research", file: "research.yml", title: "Warren–Charlie research", group: "ai", name: "Research on a company", crons: [], times: "After each draw, or when I ask for it on the Decide or Holdings tab",
    does: "The research bots judge the seven tests, and the Review Bot questions them." },
  { key: "retry", file: "research-retry.yml", title: "Research retry (once a day, after the free AI allowances reset)", group: "ai", name: "Research retry", crons: ["30 8 * * *"], times: "Every day",
    does: "Starts again the research that stopped when the free AIs ran out, one company a day.", ask: "Look for waiting research now? If one company is waiting and none was tried today, its research starts and uses the free AI allowance.", run: () => ({}) },
  { key: "plain", file: "plain.yml", title: "Plain words for AI verdicts", group: "ai", name: "Plain-words write-ups", crons: ["5 * * * *"], times: "Every hour, until every write-up is written and fact-checked; an hour with nothing to do ends at once",
    does: "Retells the AI verdicts in plain words for the company pages, for any that still lack it.", ask: "Write the missing write-ups now? It uses the free AI allowance, which research may need today.", run: () => ({}) },
  { key: "ownfiles", file: "own-ai-files.yml", title: "Files for my own AI", group: "ai", name: "Files for my own AI", crons: [], times: "After each write-up run, and whenever a prompt or the code changes",
    does: "Makes the downloads for my own AI again, so they carry the prompts the free AIs get now. It asks no AI.", run: () => ({}) },
  { key: "calibrate", file: "calibrate.yml", title: "Calibration (drift check)", group: "ai", name: "Calibration", crons: ["0 12 15 1 *"], times: "Every year on 15 January",
    does: "Tests the AIs on past companies whose right answer is known. Worth running after an AI, the rules or a research prompt changes.", choose: { cases: CASES }, chooseLabel: "Case",
    ask: "Run this calibration case now? It can take over an hour and uses much of the day's free AI allowance.",
    run: (live, b) => CASES.includes(String(b.cases || "")) ? { cases: String(b.cases) } : { error: "Pick one of the 12 cases." } },
  { key: "crosscheck", file: "crosscheck.yml", title: "Price cross-check", group: "checks", name: "Price cross-check", crons: ["30 15 * * 6"], times: "Every Saturday",
    does: "Compares every holding's price move with a second source and opens a reminder when they differ.", run: () => ({}) },
  { key: "live", file: "live-check.yml", title: "Live price check", group: "checks", name: "Live price check", crons: ["15 14,17,20 * * 1-5"], times: "Three times on each trading day",
    does: "Asks the site for a live price, and reports it after three failures in a row.", run: () => ({}) },
  { key: "sources", file: "price-sources.yml", title: "Price sources check", group: "checks", name: "Price sources check", crons: [], times: "Only when I run it",
    does: "Asks every price source for the same two stocks and compares the answers. Useful after adding a key.", run: () => ({ tickers: "KO AAPL" }) },
  { key: "watchdog", file: "watchdog.yml", title: "Watchdog", group: "checks", name: "Watchdog", crons: ["7 1,7,13,19 * * *"], times: "Four times a day, and after any job fails",
    does: "Opens a reminder when a job fails, misses its time, or the live site falls behind the record.", run: () => ({}) },
  { key: "upload", file: "vercel-retry.yml", title: "Upload retry", group: "checks", name: "Upload retry", crons: ["41 * * * *"], times: "When Vercel refuses an upload, and every hour",
    does: "Sends the newest version of the site to Vercel again every five minutes until it is live.", run: () => ({}) },
  { key: "versions", file: "vercel-tidy.yml", title: "Old site versions", group: "checks", name: "Old site versions", crons: [], times: "After every upload to Vercel",
    does: "Keeps the live version of the site and one backup on Vercel, and deletes the rest.", run: () => ({}) },
  { key: "backup", file: "backup.yml", title: "Weekly backup", group: "checks", name: "Weekly backup", crons: ["0 4 * * 0"], times: "Every Sunday", testNote: "It starts by itself once the site is live.",
    does: "Backs up both repositories, proves the copy restores, and keeps the newest three.", label: "Rehearse", liveLabel: "Run now", ask: "Rehearse the backup? The trial copy is deleted at the end.", run: live => ({ rehearse: live ? "false" : "true" }) },
];
// Workflows that are not automatic jobs, so the tab leaves them out (the test checks that none is forgotten)
export const NOT_JOBS = ["go-live.yml", "go-live-rehearsal.yml", "reset-test.yml", "site-check.yml", "test-companies.yml", "tests.yml"];

// ---------------------------------------------------------------- when a job runs next
const field = (s, lo, hi) => {
  const out = new Set();
  for (const part of s.split(",")) {
    const m = /^(?:\*|(\d+)(?:-(\d+))?)$/.exec(part);
    if (!m) throw new Error("schedule not understood: " + s);
    const a = m[1] === undefined ? lo : +m[1], b = m[1] === undefined ? hi : m[2] === undefined ? a : +m[2];
    for (let i = a; i <= b; i++) out.add(i);
  }
  return out;
};
// The next time (UTC) one of the schedules comes up, or null. As in cron: minute hour day month weekday (0 = Sunday).
export function nextRun(crons, now = new Date()) {
  let best = null;
  for (const c of crons) {
    const [mi, h, d, mo, w] = c.trim().split(/\s+/);
    const M = field(mi, 0, 59), H = field(h, 0, 23), D = field(d, 1, 31), O = field(mo, 1, 12), W = field(w, 0, 6);
    days: for (let i = 0; i <= 366; i++) {
      const day = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate() + i));
      if (!O.has(day.getUTCMonth() + 1) || !D.has(day.getUTCDate()) || !W.has(day.getUTCDay())) continue;
      for (const hh of [...H].sort((a, b) => a - b)) for (const mm of [...M].sort((a, b) => a - b)) {
        const t = day.getTime() + (hh * 60 + mm) * 60000;
        if (t <= now.getTime()) continue;
        if (best === null || t < best) best = t;
        break days;
      }
    }
  }
  return best === null ? null : new Date(best).toISOString();
}

// ---------------------------------------------------------------- how the jobs did
const ACTIVE = new Set(["queued", "in_progress", "waiting", "requested", "pending"]);
const brief = r => ({ state: ACTIVE.has(r.status) ? (r.status === "in_progress" ? "running" : "waiting") : r.conclusion === "success" ? "ok" : r.conclusion === "cancelled" ? "cancelled" : r.conclusion === "skipped" ? "skipped" : "failed",
  at: r.run_started_at || r.created_at, ended: ACTIVE.has(r.status) ? null : r.updated_at, by: r.event === "schedule" ? "itself" : r.event === "workflow_dispatch" ? "hand" : "change", url: r.html_url });
async function runsOf(gh, repo, file) {
  const r = await gh(`/repos/${repo}/actions/workflows/${file}/runs?branch=main&per_page=20`);
  if (!r.ok) throw new Error(`GitHub said ${r.status}`);
  return ((await r.json()).workflow_runs || []).map(brief);
}
export async function jobList(gh, repo, live, now = new Date()) {
  // null when GitHub didn't say: a schedule that may be switched off must never pass for one that is on
  const states = await gh(`/repos/${repo}/actions/workflows?per_page=100`).then(async r => r.ok ? Object.fromEntries(((await r.json()).workflows || []).map(w => [w.path.split("/").pop(), w.state])) : null).catch(() => null);
  return Promise.all(JOBS.map(async j => {
    const { run, file, crons, liveLabel, liveAsk, testNote, ...show } = j;
    const out = { ...show, note: live ? "" : testNote || "", next: nextRun(crons, now), off: Boolean(states?.[file]) && states[file] !== "active", unsure: !states?.[file], can: Boolean(run),
      label: run ? (live && liveLabel) || j.label || "Run now" : "", ask: live && liveLabel ? liveAsk || "" : j.ask || "" };
    try {
      const runs = (await runsOf(gh, repo, file)).filter(r => r.state !== "skipped");
      out.last = runs[0] || null;
      out.good = runs.find(r => r.state === "ok") || null;
    } catch (e) { out.error = String(e.message || e); }
    return out;
  }));
}
// One press of a job's button. Resolves to nothing, or throws with the reason and a status code.
const refuse = (code, message) => Object.assign(new Error(message), { code });
export async function runJob(gh, repo, live, b) {
  const j = JOBS.find(x => x.key === String(b.job || ""));
  if (!j || !j.run) throw refuse(400, "That job can't be started from the desk.");
  const inputs = j.run(live, b);
  if (inputs.error) throw refuse(400, inputs.error);
  let runs;
  try { runs = await runsOf(gh, repo, j.file); } catch { throw refuse(503, "Couldn't see whether it is already running (GitHub didn't answer). Try again in a minute."); }
  if (runs.some(r => r.state === "running" || r.state === "waiting")) throw refuse(409, "It is already running, or waiting for its turn.");
  const start = () => gh(`/repos/${repo}/actions/workflows/${j.file}/dispatches`, { method: "POST", body: JSON.stringify({ ref: "main", inputs }) });
  let r = await start();
  if (r.status === 422) {   // GitHub switches schedules off after 60 quiet days; a press switches the job back on first
    const on = await gh(`/repos/${repo}/actions/workflows/${j.file}/enable`, { method: "PUT" });
    if (on.ok) r = await start();
  }
  if (!r.ok) throw refuse(502, r.status === 403 || r.status === 404 ? "The GitHub token can't start jobs. Give it Actions: Read and write." : `GitHub said ${r.status}`);
}

// ---------------------------------------------------------------- the jobs' reminders (GitHub issues)
export async function reminders(gh, repo) {
  const out = [];
  for (let page = 1; page <= 5; page++) {
    const r = await gh(`/repos/${repo}/issues?state=open&per_page=100&page=${page}`);
    if (!r.ok) throw new Error(`GitHub said ${r.status}`);
    const rows = await r.json();
    out.push(...rows.filter(i => !i.pull_request).map(i => ({ n: i.number, title: i.title, at: i.created_at, url: i.html_url, body: String(i.body || "").replace(/\n+---\n_Generated by [\s\S]*$/, "").trim().slice(0, 6000) })));
    if (rows.length < 100) break;
  }
  return out;
}
// Marks reminders as dealt with (closed on GitHub), or puts them back. Returns the numbers that changed.
export async function setReminders(gh, repo, b) {
  const nums = [...new Set(Array.isArray(b.numbers) ? b.numbers : [])], state = b.open === true ? "open" : "closed";
  if (!nums.length || nums.length > 100 || nums.some(n => !Number.isInteger(n) || n < 1)) throw refuse(400, "Pick the reminders first.");
  const done = [];
  let why = "";
  for (let i = 0; i < nums.length && !why; i += 5) await Promise.all(nums.slice(i, i + 5).map(async n => {
    const got = await gh(`/repos/${repo}/issues/${n}`), issue = got.ok ? await got.json() : null;
    if (!issue || issue.pull_request) { why ||= issue ? "That isn't a reminder" : `GitHub said ${got.status}`; return; }
    if (issue.state !== state) {
      const r = await gh(`/repos/${repo}/issues/${n}`, { method: "PATCH", body: JSON.stringify(state === "open" ? { state } : { state, state_reason: "completed" }) });
      if (!r.ok) { why ||= r.status === 403 ? "The GitHub token can't change reminders. Give it Issues: Read and write" : `GitHub said ${r.status}`; return; }
    }
    done.push(n);
  }));
  if (!done.length) throw refuse(502, why);
  return { done, why };
}
