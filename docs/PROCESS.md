# TRI: the one document to hand to another AI

**For the owner:** upload just this file to the new AI (ChatGPT, Gemini, Claude or a coding agent) and give it the access in Part 0. Everything else it needs is in here: Part A is how to work, and Part B is the full current state, every link, and the exact next steps (copied from HANDOVER.md as of 12 Dec 2026, 15:45 UTC).

**For the AI reading this:** read Part 0, then Part A sections 1 to 3 and 15, then Part B sections 0, 1, 3 and 21. Then continue from Part B section 21. A web-only chatbot with no repo or terminal access can advise, but it can't run or change anything. In that case, tell the owner which access it still needs.

---

## Part 0. Access the owner gives the new AI (5 to 15 minutes)

The repo and Vercel project are private, so the new AI needs access before it can do anything.

1. **GitHub (required).** Pick one:
   - If the AI tool can connect to GitHub (for example a GitHub connector or app), connect it with the Orbis-Cap account and give it access to **the-random-investor** only.
   - Otherwise, make a token: GitHub → your picture → Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token. Set Resource owner to Orbis-Cap and Repository access to "Only select repositories" → the-random-investor. Under Repository permissions, set Contents, Issues, Pull requests, Actions and Workflows to **Read and write**. Pick a short expiry (for example 30 days). Give the token to the AI only through the tool's secure secret or environment setting, **never pasted into chat**. Delete the token when the takeover ends.
2. **Vercel (optional).** The AI doesn't need Vercel: every push to `main` deploys by itself. Only if it must read deploy logs: Vercel → Account Settings → Tokens → Create, scoped to the project, given the same safe way. Hobby can't add team members.
3. **API keys (only if the AI runs jobs on its own machine instead of GitHub Actions).** Normally it doesn't need them, because they're already stored in GitHub and Vercel: `SEC_CONTACT`, `PRICE_API_KEY` (Tiingo), `FINNHUB_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY`, `SIMFIN_API_KEY`. Never paste these values into a chat.
4. **The owner desk** (secret address and password) stays with you. The AI never needs it, because decisions are yours.
5. **Commit identity:** tell the AI it must commit as `Orbis-Cap <367696448+Orbis-Cap@users.noreply.github.com>` (Part A section 5), or Vercel won't publish.
6. **Claude project files** (tri/…) are only visible inside Claude. Everything important is also in the repo, or in this document.

## Part 0b. MANDATORY first step for any new AI: back up, then work only on branches

The owner wants the current repo kept untouched. **Before changing anything**, do all of the following and report the results to the owner.

1. **Check the frozen copies exist.**
   - Claude project files hold `tri/TRI-full-backup-2026-12-12.bundle`. It is a full git backup with every branch (main at `1ec8a6c`, comments at `3311fc0`, the handover branch) and the `web-sources` tag. Check it with `git bundle verify TRI-full-backup-2026-12-12.bundle`. Restore it with `git clone TRI-full-backup-2026-12-12.bundle tri-restored`.
   - `tri/TRI-v3-repo.zip` holds the files of main at `1ec8a6c`.
   - Claude's sandbox wasn't allowed to push tags. So the first thing to do is create the checkpoint tags (this doesn't trigger a Vercel deploy):
```
git fetch origin main comments
git tag -a checkpoint-2026-12-12 1ec8a6c1d8010be5814c7a38bb33eabd16911a42 -m "Checkpoint before handover, 12 Dec 2026"
git tag -a checkpoint-2026-12-12-comments 3311fc0c8d409f04ce2edd51d6abd1d834b739c2 -m "Comments branch checkpoint, 12 Dec 2026"
git push origin checkpoint-2026-12-12 checkpoint-2026-12-12-comments
```
2. **Make a full mirror backup in a new private repo owned by Orbis-Cap.** The owner creates an empty private repo, for example `the-random-investor-backup-2026-12-12`: GitHub → New repository → Owner Orbis-Cap → Private → no README. Then:
```
git clone --mirror https://x-access-token:$GH_TOKEN@github.com/Orbis-Cap/the-random-investor.git tri-mirror.git
cd tri-mirror.git
git push --mirror https://x-access-token:$GH_TOKEN@github.com/Orbis-Cap/the-random-investor-backup-2026-12-12.git
```
   Check that `git ls-remote` on the backup shows the same `main` and `comments` hashes. Git doesn't copy GitHub releases (`draw-sources`, `web-sources`, any archive releases), issues or Actions settings and secrets. Download release assets with `gh release download <tag> -R Orbis-Cap/the-random-investor -D releases/<tag>` and keep them beside the backup.
3. **Work only on branches**, for example `git switch -c ai2/<topic>`. Open a pull request, and merge only when the owner says so. Never push straight to `main`, never force-push, and never delete or move the checkpoint tags. To roll back: `git switch main && git reset --hard checkpoint-2026-12-12`, only with the owner's OK. Then a normal (non-force) revert commit goes to main.
4. **Prefer a separate repo for a new build?** That works too, as the owner allowed. Create a new private repo, push the mirror to it, build there, and connect a separate Vercel project to it. Vercel → Add New → Project → import the new repo, so the live site stays untouched. The same commit-author rule applies (Part A section 5).

---

# Part A. Operating manual

This is **how to work** on The Random Investor. Where things stand is in **Part B** below (also kept as `docs/HANDOVER.md` in the repo).

Written 12 Dec 2026. It works for any assistant (ChatGPT, Gemini, Claude, a coding agent) or a person. No secret values appear here.

---

## 1. First hour: get oriented

1. Read `HANDOVER.md` sections 0, 1, 3 (the owner's rules) and 21 (next steps).
2. Read `REQUIREMENTS.md` (the spec, IDs P/F/B/M/D/A) and `TODO.md` (done and open) in the repo.
3. Read `research/PROTOCOL.md` if the work touches research or verdicts (currently version 2.5).
4. Get access (section 2) and run the tests (section 4).
5. Check what changed since the handover: `git log <handover commit>..origin/main --oneline` and the Actions run list.
6. Do the first open item in HANDOVER section 21. Don't start new features the owner hasn't asked for.

## 2. Access and setup

- **Repo:** `github.com/Orbis-Cap/the-random-investor` (private). The owner (GitHub `Orbis-Cap`) must grant access: either add a collaborator, or give you a fine-grained token scoped to this repo. **Never** ask for their password.
- **Branches:** `main` holds everything and is deployed. `comments` holds comments, desk notes and the sign-in lock; it is never deployed, so never merge it into main.
- **Vercel:** project `the-random-investor` on the owner's Hobby account, live at https://the-random-investor.vercel.app. Only the owner can open the dashboard. You work through git pushes, not Vercel.
- **Secrets, by name only.** Never print, commit or ask the owner to paste a value into chat.
  - GitHub Actions secrets: `SEC_CONTACT`, `PRICE_API_KEY` (Tiingo), `FINNHUB_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY`, `SIMFIN_API_KEY`, optional `GITLAB_TOKEN`, `BUTTONDOWN_API_KEY`, `ANTHROPIC_API_KEY`.
  - GitHub Actions variables: `TRI_MODELS` (ignored unless it starts with `pin:`), `GITLAB_PROJECT`, `SITE_URL`, `LIVE_VIA_ACTIONS`.
  - Vercel env (Production): `FINNHUB_API_KEY`, `GITHUB_TOKEN` (fine-grained; Contents, Issues and Actions read/write), `ADMIN_PATH`, `ADMIN_PASSWORD`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY`.
  - When a key is missing, send the owner click-by-click steps (they prefer that), with the secret's name and where to add it.
- **Local tools:** Python 3 (standard library only for `tools/` and most of `jobs/`), Node 18+ for `api/` tests, git. No database and no build framework.

## 3. The owner's rules (summary; the full list with dates is HANDOVER section 3)

- **Pass or Fail only.** No other outcome anywhere.
- **Voice:** site text is first person as the owner ("I …") or third person. Never "you", never instructions to the visitor, never "please". Warren-and-Charlie style: plain, witty, short, no hype, no invented quotes.
- **No machinery in visitor text:** no "script", "pack", JSON, field names, step numbers or protocol sections. `tools/style.py` and `jobs/plain.py` enforce this, and both must pass.
- **"Their rules":** everything about the Warren–Charlie Portfolio is Buffett and Munger's rules. The owner's own rules are labelled as the owner's or as "TRI working rule".
- **Never cap, merge or drop sources.** Each source is its own footnote, with a page.
- **The owner's decision is final.** Never record an owner decision, accept or override for them.
- **The test record stays resettable** until the owner says GO LIVE in their own words.
- **Quality first:** don't skip items, polish included. Don't wait on the owner for anything that doesn't need their hands.
- **Approved look:** beach art, Lora and Lato fonts, palm logo, no page scroll on any screen, panels scroll inside.

## 4. Making and testing a change

1. `git pull` on main, or work on a branch and merge to main in one batch.
2. Make the change. Keep the house rules above.
3. Run the tests: `python3 -m unittest discover -s tests` (110 pass at 1ec8a6c), plus `node tests/admin_lock.mjs`, `node tests/desk_ask.mjs` and `node tests/comments.mjs`.
4. Build and check: `python3 tools/tri.py verify`, `python3 tools/tri.py build` and `python3 tools/style.py`. To view it: `python3 -m http.server -d site 8000`. Check pages at phone (390×844, 360×640), laptop (1366×657, 1920×1080) and 4K sizes: no page scroll, nothing clipped, no console errors.
5. Write tests for new rules. Never skip or disable a test to get green.
6. Commit with the right author (section 5), then push.

## 5. The commit author rule

Vercel's free plan deploys **only** commits authored by the owner. Every commit, including yours and the workflows', must be authored as:

```
git -c user.name=Orbis-Cap -c user.email=367696448+Orbis-Cap@users.noreply.github.com commit -m "…"
```

A commit by anyone else is refused ("not a member of the team"), and the site doesn't update.

## 6. Vercel's deploy limit

- About **100 deploys a day**. Every push to main that changes source counts as one. On 11 and 12 Dec the limit was hit, and Vercel showed "Deployment rate limited — retry in 24 hours".
- **Batch your commits:** one push of many commits counts as one deploy.
- `tools/vercel_ignore.sh` skips a deploy when only `site/data`, `site/feed.xml`, `comments`, `.github`, `tests` or `docs` changed since the last deploy.
- A Redeploy in the Vercel dashboard uses the same allowance.
- If you hit the limit, the code is safe in git. The next push after the reset publishes everything.

## 7. Verifying a deploy

- Check the GitHub commit status "Vercel" on the commit: success, rate limited, or skipped.
- Run the **Site check** workflow (Actions → Site check → Run). Inputs: `find` (text that must be in the live `js/app.js`), `gone` (text that must not be), `path` (another path to print, e.g. `api/comments?counts=1`). It fetches the **live** URL, which is the proof. Local screenshots don't prove it's live.
- Tell the owner to hard-refresh (Ctrl+Shift+R).

## 8. Workflows: what each does and how to run it

Run any of them from GitHub → Actions → choose the workflow → Run workflow, or with `gh api -X POST repos/Orbis-Cap/the-random-investor/actions/workflows/<file>/dispatches -f ref=main -f inputs[...]=...`.

| Workflow | Runs | Inputs and notes |
|---|---|---|
| Verify and build (`build.yml`) | every push to main | processes `inbox/`, verifies the chain, builds, timestamps |
| Weekly universe and draw (`weekly.yml`) | Mon 14:15 UTC if there's been no draw in 7 days; desk "Draw now" | `step`: `draw` or `check` (a dry run that records nothing). The stock list is fetched live at draw time. At most one draw a day. |
| Daily record (`daily.yml`) | weekdays 21:45, 22:50, 23:55 UTC | prices, buys, random reviews, EDGAR watch, alerts |
| Warren–Charlie research (`research.yml`) | after a draw, or by hand | `id` (CIK0000000000), `kind` (entry/review), `price`, `pack_only`, `rerun_reason` (20+ characters, required to re-run a company that already has a verdict, and only before the owner decides), `models` |
| Calibration (`calibrate.yml`) | by hand, and yearly | `cases` (e.g. `1-2`), `set` (calibration / holdout / trial), `models`. One part at a time, 2 cases each, after 08:00 UTC. Then `python3 jobs/calibrate.py --summary`. |
| Evidence pack check (`evidence-check.yml`) | by hand | `cik`, `date`, `probe`: prints a pack without asking any AI |
| Company website check (`website-check.yml`) | by hand | `cik`, `date`: scouts a company's investor site without asking any AI |
| Plain words (`plain.yml`) | daily 01:30 UTC | rewrites verdicts into visitor text |
| Monthly archive (`archive.yml`) | 1st of each month | `rehearse` (default true). Real archives run only after Go live. |
| Site check, Live price check, Watchdog | by hand, hourly | Watchdog opens an issue when a run fails or is missed |
| Reset the test record | by hand | type `RESET`, **only on the owner's word** |
| Go live | by hand | type `GO LIVE`, **only on the owner's explicit word; it can't be undone** |

Workflow inputs go through `env:`, never pasted into shell code.

## 9. The research process

1. A draw happens, and research for it starts by itself.
2. `jobs/evidence.py` builds the evidence pack: figures from SEC EDGAR (point in time, restated values filed by the judging date), the pre-XBRL filing reader, text sections, peers, Test 7 figures, and the company's own website for gaps (protocol section 1e). Names, tickers and prices are blinded.
3. Three AI runs on two or more free models (Gemini first, then OpenRouter), at temperature 0. Each answer must pass `check()`: schema 1.4, a Fail names its own test steps, quotes are word for word.
4. **Second-AI review:** a different model questions the verdict, and the researcher answers, for up to 5 rounds. Only an **agreed** verdict is posted. If they don't agree, an `ai_no_consensus` stalemate is recorded and the desk offers "Run again" or "Decide on my own". If a model drops out (quota), the run is incomplete and nothing is recorded; run it again after 08:00 UTC.
5. The verdict reaches `inbox/` and the ledger, and `plain.py` writes the visitor text.
6. **The owner decides on the desk.** The owner's decision is final.

Free AI quotas reset at about **08:00 UTC**, and a full verdict with review can use 15 or more calls. When you see 429 errors, wait. Don't switch to a paid model unasked.

## 10. Calibration discipline (don't tune to the answer key)

- 12 agreed cases, 3 hold-outs (scored only) and a 10-company trial (for interest). The files are in `research/calibration/`.
- Results join only when the protocol version, code hash and models all match. Editing `evidence.py`, `backfill.py`, `research.py`, `review.py`, `tools/style.py` or `PROTOCOL.md` invalidates calibration, so batch those edits.
- **Bug vs rule:** fix bugs freely (for example, a data gap shown as a loss). A rule change needs a cited Buffett or Munger source, or it is labelled as the owner's rule or a TRI working rule, gets a changelog row in PROTOCOL section 5b, and goes to the owner if it is their call.
- Open owner question: the Test 7 / Combs–Weschler case labels (HANDOVER section 15).

## 11. Review loop

The owner asked for a builder and a separate reviewer. If you're alone, act as both. After each change, check it against REQUIREMENTS: voice, no page scroll at the listed sizes, security (keys server-only, inputs escaped, secret desk path), point in time, blinding, and the ledger rules. Write down what you checked.

## 12. Ledger safety

- `events/staging/` is the test record (`config/mode.json` = staging). After Go live, `events/YYYY.jsonl` (in parts past 25 MB) is permanent.
- **Never edit or delete a ledger line.** Fix mistakes with a `correction` event. CI refuses edits.
- Owner entries come from the desk and arrive through `inbox/`. Add an entry by hand only with `tools/tri.py add`, and never on the owner's behalf for a decision.
- All bot pushes go through `tools/push.sh` (rebase, rebuild, verify). Only one ledger writer runs at a time.
- Before Go live there's an open item: files in the private repo's releases have to be made reachable by the public (see TODO).

## 13. The owner desk and comments

- The desk is at `https://the-random-investor.vercel.app/<ADMIN_PATH>`. Only the owner knows the path. Sign in with the password; 3 wrong tries lock it for 1 hour. Never add a link to it anywhere, and never create `/admin`.
- Comments are self-hosted with AI moderation, and stored on the `comments` branch. Keep votes simple (owner, 12 Dec): no extra keys.

## 14. Common failures and fixes

| Symptom | Cause | Fix |
|---|---|---|
| Vercel "not a member of the team" | wrong commit author | re-commit as Orbis-Cap (section 5) |
| "Deployment rate limited" | over 100 deploys today | wait; batch; the next push publishes |
| Live site shows old text | not deployed, or browser cache | check the commit status and Site check; hard-refresh |
| AI calls 429 / review incomplete | free quota used up | retry after 08:00 UTC; nothing is posted meanwhile (correct) |
| Tiingo errors | ~50 requests an hour | run one calibration part at a time; jobs cap at 45 |
| Desk shows 404 | `ADMIN_PATH` has bad characters (only letters, digits, `-`, `_`; 24+ characters) or no redeploy | owner fixes the value in Vercel and redeploys |
| Research refuses to run | the company has a verdict and no `rerun_reason` | give a real data or code reason (20+ characters); never because the verdict was unwelcome |
| Build fails on Vercel | `tri.py build` error | fix the build; it fails on purpose rather than serve stale data |
| YouTube download blocked | bot check | don't work around it; the owner sends the .mp4 |
| SEC, Nasdaq or drand unreachable from your machine | network limits | run the data work in GitHub Actions |

## 15. Never do

- Never go live, reset the record, or record, accept or override a verdict for the owner.
- Never commit, print or ask for secret values in chat. Never put keys in the browser or the repo.
- Never edit ledger lines, force-push main, or rewrite history.
- Never loosen a test or margin of safety to make a calibration case pass.
- Never write visitor text that says "you" or "please", talks about the machinery, or invents a quote.
- Never drop sources. Never add a link to the desk.
- Never skip or disable tests. Never burn deploys with many small pushes.
- Never use paid services or change providers without the owner's say.

## 16. Talking to the owner

- Lead with the result or the ask, in plain words. Give times in the owner's own time zone (ask once if unsure).
- Give click-by-click steps for anything they have to do.
- One question at a time, with a recommended option.
- After major work, update `HANDOVER.md` (sections 0 or 1, 20, 21–23) and `TODO.md`, both in the repo and in project files.

## 17. Runbook: exact commands for every routine task

Replace `$T` with the GitHub token from Part 0, kept in an environment variable (for example `export GH_TOKEN=…` in the tool's secret settings). `R=Orbis-Cap/the-random-investor`. The `gh` CLI picks up `GH_TOKEN` by itself. Without `gh`, use `curl -H "Authorization: Bearer $GH_TOKEN" -H "Accept: application/vnd.github+json" https://api.github.com/...` with the same paths.

**17.1 Get the code and set the identity (once)**
```
git clone https://x-access-token:$GH_TOKEN@github.com/Orbis-Cap/the-random-investor.git tri && cd tri
git config user.name Orbis-Cap
git config user.email 367696448+Orbis-Cap@users.noreply.github.com
git fetch origin comments   # only if you need comments or desk data; never merge it into main
```

**17.2 Test, build and check locally**
```
python3 -m unittest discover -s tests
node tests/admin_lock.mjs && node tests/desk_ask.mjs && node tests/comments.mjs
python3 tools/tri.py verify && python3 tools/tri.py build && python3 tools/style.py
python3 -m http.server -d site 8000     # open http://localhost:8000
```
To test a single file: `python3 -m unittest tests.test_core -k <name>`. Playwright and Chromium are needed only for the website reader: `pip install pypdf playwright && python -m playwright install chromium`.

**17.3 Ship a batch (one deploy)**
```
git pull --rebase origin main
# make all changes, run 17.2, commit each as Orbis-Cap
git push origin main          # ONE push for the whole batch
```
For a large or risky change, use a branch and a pull request (`gh api repos/$R/pulls -f title=... -f head=<branch> -f base=main -f body=...`). Each push to a branch with a PR also makes a Vercel preview, and that also uses a deploy.

**17.4 Check that a deploy went out (GitHub commit statuses)**
```
SHA=$(git rev-parse HEAD)
gh api repos/$R/commits/$SHA/statuses --jq '.[]|[.context,.state,.description]|@tsv'
```
What the Vercel line means:
- `success`: deployed.
- `pending`: still building.
- `failure` with "Deployment rate limited — retry in 24 hours": over the daily limit. Nothing is wrong with the code. The next push or Redeploy after the window publishes everything committed so far. Don't push repeatedly to "retry".
- "Canceled by Ignored Build Step": a data-only commit, which is normal.

Then confirm on the live site:
```
gh api -X POST repos/$R/actions/workflows/site-check.yml/dispatches -f ref=main -f 'inputs[find]=<new text in js/app.js>' -f 'inputs[gone]=<old text>'
```
Read the run's result (17.6).

**17.5 Start any workflow**
```
gh api -X POST repos/$R/actions/workflows/<file>.yml/dispatches -f ref=main [-f 'inputs[name]=value' ...]
```
Examples:
- Research re-run: `-f 'inputs[id]=CIK0001829726' -f 'inputs[kind]=entry' -f 'inputs[rerun_reason]=First verdict had no 40-F text; 40-F reader, website evidence and owner-earnings rule added since'` on `research.yml`.
- Draw dry run: `-f 'inputs[step]=check'` on `weekly.yml`. A real draw (`step=draw`) is only for when the owner asks.
- Evidence pack without any AI: `-f 'inputs[cik]=0000320193' -f 'inputs[date]=2016-05-16'` on `evidence-check.yml`.
- Plain words for one company: `-f 'inputs[id]=CIK…' -f 'inputs[redo]=yes'` on `plain.yml`.

**17.6 Watch, read and cancel runs**
```
gh api "repos/$R/actions/runs?per_page=20" --jq '.workflow_runs[]|[.id,.name,.status,.conclusion,.head_sha[0:7],.created_at]|@tsv'
gh api repos/$R/actions/runs/<id>/jobs --jq '.jobs[]|[.name,.conclusion]|@tsv'
gh api repos/$R/actions/jobs/<job_id>/logs > log.txt     # full log
gh api -X POST repos/$R/actions/runs/<id>/cancel
gh api -X POST repos/$R/actions/runs/<id>/rerun-failed-jobs   # at most once, after finding the cause
```
Don't poll in a tight loop. Research takes 30 to 60 minutes, and a calibration part takes about 1 to 2 hours.

**17.7 Calibration in parts (protocol 2.5, after the Triple Flag re-run)**
1. Start after 08:00 UTC, when the free AI quotas are fresh. Run one part at a time, and wait for each to finish (Tiingo allows about 50 requests an hour):
   `gh api -X POST repos/$R/actions/workflows/calibrate.yml/dispatches -f ref=main -f 'inputs[set]=calibration' -f 'inputs[cases]=1-2'`
   then `3-4`, `5-6`, `7-8`, `9-10`, `11-12`.
2. Each run saves `research/calibration/results-<date>-cases-<a>-<b>.json`, and rebuilds the joined `summary-<date>.json` by itself (or run `python3 jobs/calibrate.py --summary`).
3. A part that reports 429 or "review could not run" is **incomplete**. Run that part again the next day. It's not a score.
4. In the summary, check `protocol`, `code` and `calibrated_models`. Parts join only when all three match. If you edited `evidence.py`, `backfill.py`, `research.py`, `review.py`, `tools/style.py` or `PROTOCOL.md` between parts, start again at part 1.
5. Then run `set=holdout` (no `cases`) and `set=trial`. These are scored only.
6. Report to the owner in plain words: per case, expected vs got, which tests failed and why, and whether a failure is a data gap or a judgment. Then put the Test 7 / Combs–Weschler question as one choice with a recommendation. Change no rule without the owner.

**17.8 Owner-side and ledger tasks you may do**
- Check the record: `python3 tools/tri.py verify`. See entries: `tail -n 5 events/staging/2026.jsonl`.
- Owner entries arrive in `inbox/` from the desk, and `build.yml` processes them. Don't add `owner_decision`, `review` or `corporate` entries yourself unless the owner tells you in writing exactly what to record.
- Fix a mistake: `python3 tools/tri.py add correction '{"date":"YYYY-MM-DD","target_seq":N,"reason":"..."}'`, then commit and push.
- Annual letter draft: `python3 tools/letter.py 2027`.
- Close a stale watchdog issue after checking its cause: `gh api -X PATCH repos/$R/issues/<n> -f state=closed`.

**17.9 Handling Vercel's limit in practice**
- Before pushing, count today's pushes: `gh api "repos/$R/commits?since=$(date -u +%Y-%m-%dT00:00:00Z)&per_page=100" --jq length`. Past about 80, hold changes and push once later.
- Docs, tests and workflow-only commits don't deploy. Put several fixes in one push.
- If the owner needs a change live urgently while rate limited, it can't be forced. Tell them when it will go out (about 24 hours after the first limited deploy, and one roughly every 25 minutes as old ones age out).

**17.10 Keeping the logs and handover current (the owner requires this)**
After each batch of work, or at least daily:
1. `TODO.md`: move items to done (✓), add new open items (○), and note owner decisions with their date.
2. `REQUIREMENTS.md`: change it first when the owner changes a rule; it is the standard for reviews.
3. `research/PROTOCOL.md`: any rule change gets a version bump and a changelog row (section 5b) with its source and kind (bug fix / TRI working rule / owner's rule).
4. `docs/HANDOVER.md`: update the snapshot line, section 0 (or 1), 10, 15, 20 (new owner decisions with times), and 21–23.
5. `docs/PROCESS.md`: Part B is a copy of HANDOVER.md, so paste the new HANDOVER over Part B.
6. Commit the docs together. Docs-only commits don't deploy.
7. If the owner also uses Claude project files, the same files live in `tri/` there. Refresh them from the repo, or tell the owner they may be stale.

**17.11 Things only Claude had (and what to do instead)**
- Claude scheduled two automatic follow-ups: 13 Dec 08:10 UTC (Triple Flag re-run, then calibration) and 14 Dec 22:40 UTC (check the first test buys). Another AI can't see them. Check the Actions run list: if they didn't happen, do them by hand with 17.5 and 17.7.
- Claude kept project memory and a coordinator chat. Everything durable from them is in this file. If anything conflicts, the owner's latest words win, then REQUIREMENTS.md, then this file.

---

# Part B. Full handover: current state, links, decisions, next steps

(The section numbers below are the handover's own. "HANDOVER section N" in Part A means section N here.)

**Snapshot taken:** 12 December 2026, 15:40 UTC. The owner had 5% of the weekly limit left; work stops here and resumes next week.
**Main at snapshot:** commit `1ec8a6c` (reviewer's fixes to the one-page record, the last builder commit of the week; everything pushed, nothing uncommitted). Earlier full snapshot: `f4c4d5a` at 09:55 UTC.

**Read §0 first.** It lists everything built between 09:55 and 15:40 UTC on 12 Dec. Sections 1–25 were written at 09:55 and are corrected where §0 says so.
**Kept in two places:** `docs/HANDOVER.md` in the repo, and `tri/HANDOVER.md` in the Claude project files. They are the same text.

This document is written so that someone (a person or a fresh Claude session) can pick up the work next week exactly where it stopped, without asking the owner anything they have already answered. It holds no secrets: every key, token and password is named, never shown.

If you only read one section, read **§1 Resume in ten minutes** and **§21 Exact next steps**.

---

## Contents

0. Update: 12 Dec 09:55–15:40 UTC (read first)
1. Resume in ten minutes
2. What TRI is
3. The owner's standing rules (with dates)
4. How the work is organised (builder, reviewer, coordinator)
5. Links and resources
6. Accounts, hosting, keys and limits
7. Architecture
8. Repository map (every file)
9. GitHub Actions workflows (every one)
10. The ledger (event log), test record and Go live
11. Portfolio mechanics
12. The draw
13. Research: protocol, evidence pack, AI models, checks
14. Second-AI review and the consensus rule
15. Calibration, hold-outs and the trial
16. The owner desk
17. Comments
18. Storage, integrity and archives
19. The public site (frontend)
20. Decision log (every owner decision, in order)
21. Exact next steps
22. Pending: builder, reviewer, owner
23. Done (completed work)
24. Gotchas and lessons learned
25. Keeping this document current

---

## 0. Update: 12 Dec 09:55–15:40 UTC (read first)

### 0.1 Built and reviewed (all CONFIRMED by the reviewer unless marked)
- **Consensus rule fixes** (`f4c4d5a`, CONFIRMED, 88 tests): after a stalemate no AI verdict stands (nothing to accept, no chatbot stand-in; the older verdict sits under `ai.replaced`); a model lost mid-review = incomplete, not a stalemate; the reviewer gets a final keep-or-withdraw look; an exact repeat of objections ends the review early; the desk's "Run the research again" builds its reason on the server and is allowed only after a stalemate and before a decision; the no-AI decision form starts unchosen and needs all 7 calls. `746f23c`: the researcher now sees the earlier rounds too.
- **Company website reader, protocol 2.5 §1e** (`5bf1285`…`493ba0b`, `jobs/irsite.py`, "Company website check" workflow; owner's request 09:49 UTC): when EDGAR lacks a document or part of one, the script reads the company's own investor site. The site is found from the SEC record and filings, then checked against its home page (search engines block GitHub's servers). https only, robots.txt respected, page budget, page scripts run in a browser. A document must be dated after the period it covers and on or before the judging date (period-end dates never count as published dates). Each document is hashed, text kept in `research/`, originals in the `web-sources` release, cited by id and page, labelled "from the company's website, not filed with the SEC". Auditors, transfer agents, IR platforms and law firms never count as the company's site. AIs never browse; a script fetches, so every run and the reviewer see the same documents. Triple Flag: 44 pages checked; its 2026 management circular fills pay, related parties and ownership. Reviewer's open minor: `classify()` takes the fiscal year from full dates too ("Annual Report 2024 (published March 3, 2025)" is wrongly rejected); take it from years outside full dates.
- **Owner earnings rule, protocol 2.5** (`8485e09`, `1a92ea5`; owner said "use best approach for this", 14:12 UTC; TRI working rule): for royalty, streaming and mining companies with no PP&E figure, purchases of stream and royalty interests count as capital spending (new ones included; conservative). For any company, if any year lacks D&A and operating cash flow covers every year, the whole window uses operating cash flow minus capital spending (one basis, never mixed); otherwise those years are labelled data gaps. More depletion names are tried first. Watch in calibration: some cases may now show owner-earnings data gaps under the 7-of-10 rule; check each newly failing "should pass" is a real gap, not a missing tag.
- **Comments** (`6c5e272`, `1ab969e`, `c3d9431`): live comment counts (the list used the build-time copy, so it showed 0); thumbs up/down with counts (one per address per comment, own comment excluded, pressing again takes it back); one-level replies through the same moderator and limits; visitor text in house voice; a vote is one commit, 150 votes an hour and 2,000 a day in all, a 15-minute rest when GitHub says slow down; IPv6 counted by /64. The address salt never goes into git. **Owner (15:02 UTC): "don't link comment votes to this, make it simple"**, so there is no `VOTER_SALT` step for the owner; ignore the earlier VOTER_SALT message.
- **Test-run badge removed** by the logo (owner, `ee173e3`). The record is still a resettable test (`config/mode.json` = staging) until GO LIVE.
- **Live draw** (`cebc240`, owner 14:40 UTC): when a draw is asked for, the list of U.S.-listed stocks is fetched live from Nasdaq Trader (Finnhub's list only if that fails, stated in the record before the round), filtered as before, sorted, saved, hashed and pushed **with** the draw request before the drand round. No list, no request. Source files kept in the `draw-sources` release. drand's BLS signature is checked (a forged value fails). 4,991 stocks on the test run. Reviewer's open minor: in `draw.py` main(), a legacy request without `universe_seq` should use the latest universe with seq below the request's.
- **Live draw view** (`862cbe3`, owner 14:48 UTC): stock count, every stock as a dot A to Z, a sweep, then halving down to the pick; replay of the last draw, a countdown while a real draw runs, a pretend draw; the list is checked against its fingerprint before it is shown; works on phones. `site/data/draw.js`.
- **Weekly dry run** (`5dcd7ba`): `weekly.yml` step=check writes, stamps and commits nothing.
- **Verify page in plain words** (`ccf1e29`, owner 14:43 UTC): what is proven and why, step by step, a short glossary, one-click "nothing was changed" check and "re-run the latest draw in the browser", Bitcoin stamps and copies explained.
- **Record that lasts and scales** (`57995f5`, owner 14:45 UTC; follow what was agreed, extend only for longevity, scale and viewing): yearly files continue in numbered **parts past 25 MB**; entries never land in an earlier file; research files pinned by fingerprint and checked by verify; `events/FORMAT.md` (plain format plus a standard-library check), copied into the site and the monthly copies, which now also hold research and proofs. New page **`/ledger`** ("The record, entry by entry", linked in the footer): every entry with all details, search, filters by kind, company and year, a link per entry, a check button, downloads. Universe file stamps now carry seconds. Reset still works until GO LIVE.
- **Public record as one page** (`4413e1b`, owner 15:20 UTC: keep the master in the private repo; publish a public, untampered single-HTML copy): `site/data/ledger/tri-record.html`, self-contained (26 KB on the test record), opens offline, search and filters, "Check every entry now" recomputes every fingerprint; built with every deploy and the build stops if it doesn't match the ledger; a dated copy each month in `site/archive` with its fingerprint. Linked on `/ledger` and `/verify`. **Reviewer: CONFIRMED with one fix still open** (§0.3).
- Site check can fetch API paths with a query; workflow-, test- or doc-only commits skip the Vercel deploy (`0eee879`). Tests: 110 pass at `4413e1b`.

### 0.2 Runs and state at 15:40 UTC
- **Scheduled Claude triggers (set by the builder):** a Claude scheduled task runs **13 Dec 08:10 UTC**: re-runs TFPM research, then calibration 2.5 in parts of 2 cases. a Claude scheduled task runs **14 Dec 22:40 UTC**: checks the Monday daily run (first test buys). These run only if Claude usage is available then; if not, do them by hand next week.
- Friday universe cron was removed (the list is now fetched live at each draw). drand BLS check: `tools/drand_verify.mjs` (@noble/curves 1.9.7, installed in weekly.yml).
- New in TODO: once monthly record copies grow past a few MB, move older ones to releases.
- **Triple Flag re-run failed** (run 48984078501 on `8485e09`): the free AI services hit their daily limits before the second AI could review, so **nothing was posted** (correct behaviour). The builder told the owner it runs again **after the limits reset, 13 Dec about 08:00 UTC**. The 13 Dec 08:10 UTC trigger above does it; if that didn't run, dispatch `research.yml` (`id=CIK0001829726`, `kind=entry`, with a `rerun_reason`: the first verdict had no 40-F text and now website evidence and the owner-earnings rule exist).
- **Calibration**: 2.5 not started. Run 48984156197 was cancelled (14:13 UTC). The 0c1455c run is stale. Start 2.5 from part 1, parts of 2 cases, after 08:00 UTC, after the TFPM re-run (the 13 Dec trigger does this).
- Test record unchanged since the 09:55 table in §10 except for new universe/draw-request activity from the dry runs (weekly step=check commits nothing). First test buys still expected **Mon 14 Dec after 21:45 UTC**.
- Open GitHub issues: #1, #2, #3, #5 (research failed 12 Dec), #6 (Verify and build failed 12 Dec): watchdog issues to check and close. #4 is this document's PR.

### 0.3 Open builder items (new)
1. **DONE in `1ec8a6c`, reviewer re-check pending.** `4413e1b` wording fix (reviewer, 15:30 UTC): the one-page record overclaims "If anyone edited this file, the check would show where." Reword (a careful forger can rework every fingerprint after the change, so the real proof is the newest fingerprint matching the one stamped in Bitcoin and shown on the verify page); embed the latest OpenTimestamps-stamped head (seq, hash, `.ots` as base64) and show "this copy's entry N fingerprint = the stamped one: yes/no" with how to check at opentimestamps.org; matching note on `/verify`.
2. `irsite.classify()` fiscal-year minor (§0.1).
3. `draw.py` legacy `universe_seq` minor (§0.1).
4. **Before GO LIVE (added to TODO):** the record points at releases in the PRIVATE repo (`draw-sources`, `web-sources`, `archive-YYYY-MM`), so visitors can't fetch the Nasdaq Trader originals, website source files or monthly copies. Fix with a public mirror repo holding those releases, or serve them from the site.
5. Triple Flag re-run, then calibration 2.5, hold-outs, trial, then the Test 7 / Combs–Weschler card (unchanged from §21).
6. Docs: README's Giscus section is stale; TODO.md lines still say "up to 3 rounds", "tonight's daily run", calibration "▶ resumed 11 Dec" and "Owner: add the Vercel variables" (done 12 Dec).

### 0.4 Owner items (unchanged except as noted)
Archive second-copy card (GitLab recommended); Triple Flag decision once the reviewed re-run posts; a successor; the tribute `.mp4` (last); Test 7 card after calibration; GO LIVE word. `VOTER_SALT` is **not** needed (owner said keep votes simple).

---

## 1. Resume in ten minutes

1. **Read project memory** in Claude: `/channel_private/MEMORY.md`, then `tri-v3-build.md`, `tri-owner-desk.md`, `tri-website.md`. They hold the same rules as this document in short form.
2. **Clone the repo:** `github.com/Orbis-Cap/the-random-investor` (private). The project's Claude threads already have it attached.
3. **Check what moved since this snapshot:** `git log 1ec8a6c..origin/main --oneline`, and the Actions list (`gh api 'repos/orbis-cap/the-random-investor/actions/runs?per_page=30'`).
4. **Run the tests:** `python3 -m unittest discover -s tests` (110 tests pass at `4413e1b`) and `node tests/admin_lock.mjs`, `node tests/desk_ask.mjs`.
5. **Vercel first:** `1ec8a6c` was NOT deployed (daily deploy limit hit, "Deployment rate limited — retry in 24 hours"). The live site is still on `4413e1b`. The next push, or a Redeploy after about 15:35 UTC on 13 Dec, publishes it; confirm with the Site check workflow.
6. **First jobs:** the open builder items in §0.3 (reviewer re-check of `1ec8a6c` first), then the Triple Flag re-run after 08:00 UTC. (`f4c4d5a`, the consensus fixes, was CONFIRMED.)
6. **Never** go live, reset the record, or record an owner decision without the owner's own word. Commits must be authored as `Orbis-Cap <367696448+Orbis-Cap@users.noreply.github.com>`. Batch commits: every push to `main` spends one of Vercel's ~100 daily deploys.

**State at the snapshot, in one paragraph.** The site is built and live at the-random-investor.vercel.app, running on a resettable **test record** (not live). Two test draws exist: NioCorp (11 Dec; AI Fail, owner accepted Fail on 12 Dec) and Triple Flag Precious Metals (12 Dec; AI Fail, but that verdict was made before the 40-F reader existed, so the owner chose a re-run). The owner desk works at a secret address with a password. The latest work added a second AI that questions every verdict, with the owner's rule that only a verdict both AIs agree on is posted. The reviewer found gaps in that (§22.1); the builder pushed the fixes as `f4c4d5a` at 09:50 UTC, awaiting the reviewer's re-check. The Triple Flag re-run on the earlier code was cancelled; it must be run again on the fixed code. Calibration (protocol 2.4) has to restart from part 1 after the fix, because the code hash changed. The first test buys are expected Monday 14 Dec after the 21:45 UTC daily run.

---

## 2. What TRI is

**The Random Investor** is a public, lifelong investing experiment run by the owner (GitHub: `Orbis-Cap`).

- Chance picks one **U.S.-listed** common stock at a time from the full list (about 5,000 stocks), using a public randomness beacon (drand) so nobody can rig it.
- The **Random Portfolio** buys every pick: $1,000 of fresh virtual money each time. It is the no-skill, equal-weighted baseline.
- The **Warren–Charlie (W–C) Portfolio** buys a pick only if it passes all seven of Buffett and Munger's tests (understandable business, lasting advantage, good economics, honest and able management, sound balance sheet, predictable future, sensible price with a margin of safety).
- An AI researches each pick against a written protocol and gives advice. **The owner's decision is final.**
- Both portfolios run for as long as the owner lives and can keep them, with real-life trading costs, against the S&P 500 with dividends.
- The question it answers: **does judgment beat chance, after costs, over a lifetime?**
- The record is append-only, hash-chained, timestamped into Bitcoin, and archived monthly, so nobody (including the owner) can quietly edit history.
- The site is personal use only, so free data tiers are fine. It is a tribute to Warren Buffett and Charlie Munger.

---

## 3. The owner's standing rules (with dates)

These are rules the owner set. They apply to all work. Dates are 2026.

**Experiment design**
- Outcomes are **Pass or Fail only**. No Watch, Maybe, Insufficient evidence or scores (9 Dec).
- Anything about the W–C Portfolio is **"their (Buffett and Munger's) rules/tests"**, never "my rules". The experiment's own mechanics go in a separate **"Experiment bookkeeping"** card (9 Dec).
- Random Portfolio: buy-and-hold as the no-skill baseline, plus a **yearly per-holding Hold/Sell draw** on each holding's own anniversary, **unweighted (50/50, "no odds")**, ignoring size, gain or loss, count and the W–C Portfolio. The coin-flip-on-buy idea was dropped; tying Random exits to W–C sales was rejected (9 Dec).
- Keep the random-draw + judgment design. Do not switch the W–C Portfolio to reviewing the whole market (9 Dec).
- Portfolio mechanics: "follow whatever Warren did" (9 Dec). Dividends to Cash in both portfolios, Cash earns the 3-month T-bill rate, W–C top-ups up to the whole Cash balance (largest margin of safety first), real-life trading costs, S&P with dividends as the yardstick. Full table in `TODO.md` → Portfolio mechanics.
- **Draws:** not a fixed weekly day. The owner draws whenever they have time (desk "Draw now"), **at most 1 a day, at least 1 a week** (Monday fallback if none in 7 days) (11 Dec).
- **The owner's decision is final**; the AI verdict is advice. Show AI and owner side by side, with a flag: Agreed / Same verdict, tests differ / Overrode / Awaiting (11 Dec).
- **Restatements:** use restated values, limited to the latest figure filed on or before the judging date (no hindsight) (11 Dec). This replaced "as first reported".
- **Test 4 restatement rule:** an 8-K Item 4.02 counts only if filed within **5 years** of the judging date (was 10). Labelled a TRI working rule (owner's), not Buffett's (11 Dec).
- **Second AI review, consensus required:** a second AI questions the verdict, they go back and forth, and **only a verdict both AIs agree on is posted** (12 Dec, 09:30 and 09:37 UTC: "the consensus between both the AI must be reached").

**Record and storage**
- The ledger stays a **resettable test record** until the owner says the site is finished. Go live needs the owner's explicit word (11 Dec). Never go live on anyone else's say-so.
- **Archives:** no Internet Archive or Codeberg ("can they survive that long"). Only well-funded hosts. GitHub Releases always; second copy pending the owner's choice (GitLab recommended) (11 Dec).
- Bitcoin timestamps via OpenTimestamps: owner asked "sure about this?"; answered yes, it is real, and rehearsal proofs confirmed (11 Dec).

**Writing and look**
- Site copy is **first person as the owner ("I …") or third person**. It never addresses the visitor ("you") and never narrates the UI (9 Dec).
- **House style:** witty, plain, straight to the point, like the Berkshire letters. No hype, no jargon, no invented quotes (9 Dec).
- **"Never write like this"** (11 Dec): visitor text never mentions scripts, evidence packs, field names, JSON, protocol sections, step numbers, method codes or the AI's machinery; never restates Pass/Fail in bullets; no stub lines ("Neither exists."). 3–5 meaningful bullets, bold point plus one plain sentence, quotes of 12 words or fewer. Enforced by `jobs/plain.py` (INTERNALS, VERDICT_WORD checks).
- Each test card has a 3–4 word witty verdict tag in Warren's voice (11 Dec).
- **Sources:** never cap, merge or drop sources ("I did not ask you to reduce sources", 11 Dec). Each citation is its own footnote (link, section, page); each figure names the 10-K it came from per year. Sources sit at the foot of each card, **folded by default with a count** (owner asked for a minimizer, 11 Dec).
- Approved look: beach-sunset illustration, Lora + Lato, palm logo, fixed top bar with "A Lifelong Experiment" button, four-pillar translucent strip, no seasonal themes. **No page scroll**; pages fill any screen; long content scrolls inside panels (9 Dec, superseding the fixed 4K canvas). The control dock is a compact pill in the top bar (11 Dec, bug B2).
- The "Pick Today's Random Company" button lives only on the Portfolios page (9 Dec).

**Owner desk and comments**
- **No /admin and no link to the desk anywhere.** It lives at a secret address (`ADMIN_PATH`); every other address gets the ordinary 404 (11 Dec).
- Sign-in is **password only** (authenticator removed, 12 Dec). **3 wrong tries lock it for 60 minutes.**
- Desk: site look, plain English, every card folds with Expand all / Collapse all, Log out button, "Ask the AI about a company" card, stacked decision form with AI on top and the owner below, "Rewrite with AI" that changes nothing until "Use this", saved notes each foldable with a Copy button (12 Dec).
- **Comments:** self-hosted, not Giscus, with AI moderation for NSFW; doubtful comments are held for the owner (11 Dec).

**Working style**
- **Quality first, never skip items, polish included** (11 Dec, after "skip polish" was wrongly relayed).
- **Don't wait for the owner.** Only stop for things that truly need their hands: keys, accounts, go-live, and their own decisions (11 Dec).
- Don't send the owner the requirements or to-do documents; cross-check them against the chat instead (11 Dec).
- The owner prefers **click-by-click setup steps**.
- Work order (11 Dec): 1) frontend, 2) backend, 3) data pipeline and storage, 4) analysis and validation last.
- One builder thread, one reviewer thread, in a feedback loop (11 Dec).
- No names or bylines in public documents (launch post, succession letter) (11 Dec).
- The tribute video is to be done **last** (11 Dec).
- Keep this handover document complete and current at all times (12 Dec).

---

## 4. How the work is organised

The Claude project is **"Stock Experiment"**. The owner talks to a coordinator in the project chat; the coordinator starts threads and relays the owner's messages.

| Thread | Role |
|---|---|
| **Improve the TRI website** | The **builder**. Started 9 Dec 15:10 UTC from the owner's upload of a ChatGPT-built site (`TRI-latest-website.html`) and a handover `.docx`. Does all building, pushes to `main`, answers the owner. |
| **Reviewer** | Started 11 Dec 10:41 UTC at the owner's request ("one agent tracking the to do list and reviewing the changes"). Reviews every commit against `REQUIREMENTS.md`, renders pages at many sizes, sends findings to the builder. Marks items CONFIRMED or NOT DONE. |
| **Write the full TRI handover document** | This document. |

The loop: builder pushes → tells reviewer the commit and what to check → reviewer confirms or lists fixes → builder fixes → reviewer re-checks. The reviewer also guards against tuning the protocol to its own answer key (pre-registration, hold-outs).

The owner can hit Claude's weekly usage limit. When that happens, work stops mid-stream; this document and project memory are how it resumes.

---

## 5. Links and resources

**Live and code**
- Live site: https://the-random-investor.vercel.app (Vercel Hobby). Custom domain not set up yet (optional, owner).
- Repo: https://github.com/Orbis-Cap/the-random-investor (private). Branches: `main` (everything), `comments` (comments, desk notes, desk ask logs, sign-in lock; Vercel never deploys it).
- Live price check: https://the-random-investor.vercel.app/api/live?symbols=SPY,AAPL (owner confirmed it works, 11 Dec).
- Public pages: `/` (tabs: The Experiment, Calendar, Portfolios, Discussion, Companies), `/verify`, `/tribute`, `/feed.xml`.
- The owner desk: `https://the-random-investor.vercel.app/<ADMIN_PATH>` (secret; only the owner knows it).

**Claude documents (artifacts)**
- TRI implementation roadmap (9 Dec, now superseded by REQUIREMENTS/TODO but kept for history): (link in the private project-files copy of this document)
- TRI succession letter (draft; owner said "succession letter is fine"; needs a successor name or role): (link in the private project-files copy of this document)
- TRI launch post (draft; dated "the first draw is today", address the-random-investor.vercel.app; no names): (link in the private project-files copy of this document)

**Project files** (`/mnt/project-files/tri/`, shared by every thread)
- `HANDOVER.md`: this document.
- `REQUIREMENTS.md`, `TODO.md`: copies of the repo files (the repo copies win).
- `RESEARCH-PROTOCOL.md`: an **old** copy (v1.3 era, 11 Dec). The current protocol is `research/PROTOCOL.md` in the repo (v2.4).
- `TODO-archive-2026-12-11.md`: the original 92-item master list from 9 Dec, with old numbers like "2b.19" and "3.12".
- `TRI-website-v2.html` + `CHANGES.md`: the single-file v2 site of 9 Dec (also kept in the repo at `site/archive/`).
- `TRI-v3-repo.zip` and `repo/`: a **stale** snapshot of the repo from 11 Dec 05:35 UTC, before GitHub existed. Don't work from it; use GitHub.
- `screens/`: screenshots sent to the owner (desk, test cards, NioCorp cards, draw proof).
- `uploads/hearth/`: the owner's uploads (the original ChatGPT site, the old `.docx` handover, the reference hero image).

**Outside sources the work relies on**
- Berkshire letters (rules and quotes): https://www.berkshirehathaway.com/letters/letters.html
- SEC EDGAR APIs (filings, company facts): https://www.sec.gov/edgar/sec-api-documentation
- Nasdaq Trader symbol directory (universe): https://www.nasdaqtrader.com/trader.aspx?id=symboldirdefs
- drand randomness beacon: https://drand.love
- OpenTimestamps: https://opentimestamps.org
- SEC Section 31 fee rate: https://www.sec.gov/rules-regulations/fee-rate-advisories/2026-2
- FINRA TAF schedule: https://www.finra.org/rules-guidance/rule-filings/sr-finra-2024-019/fee-adjustment-schedule
- FRED DTB3 (3-month T-bill): https://fred.stlouisfed.org/series/DTB3

---

## 6. Accounts, hosting, keys and limits

Values are never written here. Names only.

### 6.1 GitHub (`Orbis-Cap/the-random-investor`)
- **Actions secrets** (Settings → Secrets and variables → Actions):
  - `SEC_CONTACT`: email for the SEC User-Agent (set 11 Dec).
  - `PRICE_API_KEY`: Tiingo, free (set 11 Dec).
  - `FINNHUB_API_KEY`: Finnhub, free (set 11 Dec).
  - `GEMINI_API_KEY`: Google AI Studio, free tier (set 11 Dec).
  - `OPENROUTER_API_KEY`: OpenRouter, free models (set 11 Dec).
  - `SIMFIN_API_KEY`: SimFin, free, cross-check only (set 11 Dec).
  - `GITHUB_TOKEN`: the built-in Actions token (automatic).
  - Optional, not set: `ANTHROPIC_API_KEY` (paid Claude option), `BUTTONDOWN_API_KEY` (email alerts), `GITLAB_TOKEN` (second archive copy).
  - `VERCEL_DEPLOY_HOOK`: was added on 11 Dec but is **no longer used** (the author-identity fix replaced it). Harmless; can be deleted.
- **Actions variables:** `TRI_MODELS` (the owner set `gemini:gemini-4-hydrogen` on 11 Dec; now **ignored unless it starts with `pin:`**), optional `GITLAB_PROJECT`, `SITE_URL`, `LIVE_VIA_ACTIONS`.
- **Workflow permissions:** Read and write (owner set 11 Dec).
- **Open issues** at snapshot (opened by the watchdog): #1 "Verify and build failed on 2026-12-11", #2 and #3 "Calibration (drift check) failed" on 11 and 12 Dec. These are from fixed or expected failures and can be closed after a check.
- Not done (owner item in REQUIREMENTS §O): branch protection on `main` (no force pushes, no deletion).

### 6.2 Vercel (project `the-random-investor`, team "OrbisCaps", Hobby plan)
- Output directory `site`; build `python3 tools/tri.py build` (fails loudly instead of serving stale data); ignore step `tools/vercel_ignore.sh`; `cleanUrls`; every path that matches no file is rewritten to `api/admin.js` (`vercel.json`).
- **Environment variables (Production):** `FINNHUB_API_KEY` (live quotes), `GITHUB_TOKEN` (fine-grained PAT, this repo only: Contents, Issues and **Actions** read/write; Actions lets the desk's "Draw now" and "Run the research again" start workflows), `ADMIN_PATH` (24+ chars of letters, digits, `-`, `_`), `ADMIN_PASSWORD` (16+ chars, enforced), `GEMINI_API_KEY`, `OPENROUTER_API_KEY` (comment moderator and desk "Ask the AI"). Optional code-level overrides: `TRI_REPO`, `TRI_COMMENTS_BRANCH`. The owner confirmed all were set by 12 Dec 08:52 UTC, and the desk works.
- `ADMIN_TOTP_SECRET` is **no longer used** (authenticator removed 12 Dec).
- **Commit author rule:** Hobby deploys only commits authored by the account owner, even through a deploy hook. Every commit and every workflow uses `Orbis-Cap <367696448+Orbis-Cap@users.noreply.github.com>`. If the owner account ever changes, update the `git config` lines in `.github/workflows/`.
- **Deploy limit:** about **100 deploys a day**. On 11 Dec about 185–190 commits hit it; Vercel's commit status read "Deployment rate limited — retry in 24 hours" and one deploy got through roughly every 25 minutes. A manual Redeploy counts against the same limit. The ignore step skips deploys when only `site/data`, `site/feed.xml` or `comments` changed since the last successful deploy. **Batch commits to `main`.**
- Functions: `api/admin.js` (maxDuration 60), `api/comments.js` (30), `api/live.js`, helper `api/_ask.js` (underscore = not a route).

### 6.3 External services
| Service | Used for | Plan and limits | Key name |
|---|---|---|---|
| SEC EDGAR | filings, XBRL company facts, 10-K text | free; needs a contact User-Agent; rate-limited | `SEC_CONTACT` |
| Tiingo | daily closes, dividends, splits; SPY/RSP adjusted | free, **about 50 requests an hour**; jobs cap at 45 a run; research caches price history in Actions caches | `PRICE_API_KEY` |
| Finnhub | live quotes (`api/live.js`), company profiles | free, ~60/min, personal use (the owner said the site is personal use only) | `FINNHUB_API_KEY` |
| FRED | 3-month T-bill (DTB3) | free, no key | – |
| Nasdaq Trader | symbol lists for the universe | free, no key | – |
| drand | public randomness for draws and random reviews | free | – |
| OpenTimestamps | Bitcoin timestamps of the log head | free | – |
| Google Gemini | AI research, plain words, moderation, desk asks | free tier; quota resets **08:00 UTC daily**; on 11 Dec every Gemini model returned 429 | `GEMINI_API_KEY` |
| OpenRouter | fallback free models (100k+ context) | free models, rate-limited | `OPENROUTER_API_KEY` |
| SimFin | cross-check of figures only (never the record) | free plan covers 2020 onward; data must be deleted if the account ends | `SIMFIN_API_KEY` |
| Buttondown | optional email alerts | free; not set up | `BUTTONDOWN_API_KEY` |
| GitLab.com | planned second archive copy | free; not set up | `GITLAB_TOKEN`, var `GITLAB_PROJECT` |
| Anthropic | optional paid model | not set up | `ANTHROPIC_API_KEY` |

Rejected or dropped: Giscus (comments; needs a public repo), Internet Archive and Codeberg (owner doubts they last), GitHub Models (retired 30 Jul 2026), Twelve Data (no public display), Alpha Vantage (25 calls a day), FMP/SimFin/Alpha Vantage as the record (5 restated years only), Vercel deploy hook (blocked by author check).

### 6.4 The Claude container's limits
The cloud container used by the threads **cannot reach** vercel.app, finnhub, tiingo, sec.gov, drand, YouTube or Nasdaq Trader. So: check deploys through GitHub commit statuses; check the live site with the **"Site check"** workflow; test data jobs on GitHub Actions; use the **"Evidence pack check"** workflow to see a pack. `gh api` (REST) works; GraphQL and `gh pr` do not.

---

## 7. Architecture

```
                ┌───────────── GitHub repo (source of truth) ─────────────┐
 Owner desk ──► │ inbox/*.json ──► build.yml (tri.py inbox) ──► events/   │
 (Vercel fn)    │                                       staging/2026.jsonl│ (test record)
                │ scheduled jobs (Actions) ─────────────► events/YYYY.jsonl│ (after Go live)
                │   weekly: universe, draw   daily: prices, buys, reviews  │
                │   research: evidence pack → 3 AI runs → 2nd-AI review    │
                │   archive, calibrate, plain, watchdog, live-check        │
                │ tri.py build ──► site/data/* (site.json, CSVs, ledger)   │
                └───────────────┬─────────────────────────┬───────────────┘
                                │ push to main            │ comments branch
                                ▼                         ▼ (never deployed)
                     Vercel: static site/ + functions   comments/, desk/notes,
                     api/live.js  api/comments.js        desk/asks, desk/lock.json
                     api/admin.js (+_ask.js) ◄── secret ADMIN_PATH, password
```

- **No database.** The record is JSON lines in the repo, hash-chained. The site is static and rebuilt from the record.
- **Python standard library only** for tools and jobs; Node (ES modules) for the Vercel functions.
- The page reloads its data every 15 minutes and polls live quotes every 10 (`api/live.js`, CDN-cached 10 minutes).
- Owner entries never touch the ledger directly: the desk writes a JSON file to `inbox/` via the GitHub API, then `build.yml` validates, appends, deletes the inbox file, rebuilds and pushes.
- All bot pushes go through `tools/push.sh`: rebase, rebuild generated files from main's copy, run `tri.py verify`, refuse on a clash in `events/`. A single "ledger" concurrency lock covers daily, weekly, research record, reset and go-live.

---

## 8. Repository map (every file)

**Top level**
- `README.md`: setup, how the record runs, owner desk and comments setup, integrity. (The README's "Comments (Discussion page)" section still describes Giscus; it is **stale**, the self-hosted section below it is current.)
- `REQUIREMENTS.md`: the spec with IDs P (principles), F (frontend), B (backend), M (mechanics), D (data/storage), A (analysis), O (owner). The reviewer reviews against it. If it disagrees with TODO, it wins.
- `TODO.md`: the to-do list rebuilt from REQUIREMENTS on 11 Dec, with done/open marks and the portfolio mechanics table.
- `vercel.json`, `.gitattributes`, `.gitignore`.
- `empty_calendar.png`, `empty_experiment.png`, `empty_portfolios.png`: screenshots of empty states (from the audit).
- `docs/HANDOVER.md`: this document.

**`api/`** (Vercel functions)
- `live.js`: live quotes for held tickers from Finnhub; `?symbols=` test switch; display only.
- `comments.js`: post and read comments; AI moderation (approve / hold / reject); honeypot, 4-second minimum, 1 a minute and 10 a day per hashed address across all threads, 300 a day total; one rolling "comments held" issue.
- `admin.js`: everything not matched by a file lands here. Returns the site 404 unless the path equals `ADMIN_PATH` (trimmed of stray spaces and slashes; a wrong-format value shows a diagnostic only to someone who typed the exact value). Password sign-in with the 3-try lock reserved **before** the compare (race-safe), HMAC cookie (HttpOnly, Secure, SameSite=Strict), POST-only same-origin logout. Actions: `login`, `logout`, `save` (writes to `inbox/`), `held`/`moderate` (comments), `draw` (dispatches weekly.yml step=draw), `research` (dispatches research.yml), `models`, `ask`, `notes`, `note`.
- `_ask.js`: the desk's "Ask the AI" helper. Headings (full verdict, Tests 1–7, nutshell, other), styles (tidy, plain, short, W&C voice). Sends PROTOCOL + the latest **blinded** pack read from `main` via `GITHUB_TOKEN`.

**`private/admin.html`**: the desk page, sent only after sign-in.

**`site/`** (what Vercel serves)
- `index.html`, `css/site.css`, `js/app.js`: the five-tab site.
- `verify.html`: check the chain in the browser, proofs, re-run draws and random reviews, archives list.
- `tribute.html`: tribute page (poster player; YouTube Short `kMD6weHY6Ow` until `media/tribute.mp4` exists).
- `404.html`, `robots.txt`, `feed.xml`, `config.js` (`repo: "Orbis-Cap/the-random-investor"`).
- `img/`: 4K webp art (hero, calendar, portfolios, discussion, companies, tribute, portrait).
- `data/`: **generated** by `tri.py build` (site.json/site.js, ledger copy, CSVs, verify.js, comments.js, `research/` per-verdict JS, proofs).
- `live/snapshot.json`: only for the GitHub Pages fallback.
- `media/`: for `tribute.mp4` (empty).
- `archive/TRI-website-v2.html`: the v2 single-file site, first entry in the archives list.

**`tools/`**
- `tri.py`: CLI. `verify [--sample]`, `add TYPE '{json}'`, `build [--sample] [--as-of]`, `inbox`, `reset-staging`, `go-live`, `chatbot_verdict` (pasted-chatbot path; refuses without a script pack; Test 7 from the pack).
- `ledger.py`: event schema (types in §10), hash chain, context rules (e.g. W–C buy needs an owner Pass after the latest draw; accepts_ai must match the verdict; first AI verdict stands; re-run rules).
- `engine.py`: portfolio engine (cash, T-bill, dividends, costs, top-ups, corporate events, benchmarks).
- `style.py`: house-style checker (runs in every build; also in the calibration code hash).
- `stamp.py`: OpenTimestamps of the log head; upgrades pending proofs.
- `letter.py`: drafts the annual letter with every number filled in.
- `push.sh`: safe bot push (rebase, rebuild, verify).
- `vercel_ignore.sh`: Vercel ignored-build step.
- `convert_v2.py`, `frontend/port_v2.py`: one-off records of how v2 became v3.

**`jobs/`** (scheduled work, Python)
- `universe.py`: Friday freeze of the Nasdaq Trader lists (common stocks; no ETFs, warrants, rights, units, preferreds, notes, SPACs, test issues; ADRs excluded unless `TRI_INCLUDE_ADR=1`). Rule is U.S.-**listed**, so non-ADR foreign listings like Triple Flag are in. A frozen file is never overwritten (a second freeze the same day writes `-2`).
- `draw.py`: draw_request (drand round ~5 min ahead, pushed first), server-side push-time check via GitHub's activity log, draw_void if late, then the draw (seed = round + universe hash + date; index = digest mod N). At most one a day; Monday fallback.
- `prices.py`: Tiingo closes, dividends, splits; SPY/RSP; T-bill; Random buy at the next close; W–C buy at the first close after the decision (`decided_at`, NYSE half days handled).
- `random_review.py`: yearly Hold/Sell draw per Random holding (SHA-256 of drand randomness|TRI|random-review|CIK|date; odd last hex digit = Sell).
- `edgar.py`: watches EDGAR for holdings: 10-K → annual review issue, material 8-K → event review issue, 10-Q listed, delisting/merger filings → corporate event check.
- `deadlines.py`: 30-day research window alerts (7 days left, closed).
- `evidence.py`: the evidence pack (protocol sections 1, 1b, each test's script figures, Test 7, text sections from 10-K/20-F/40-F, fact flags, blinding, figure sources per year).
- `backfill.py`: SEC filing reader for pre-XBRL years (reads 10-K tables; two-table rule A2; EPS-implied shares rules).
- `simfin.py`: SimFin cross-check (`pack.audit`, people only).
- `research.py`: builds the pack, 3 AI runs on 2+ models, `check()` (schema 1.4, failed_steps, quote check), then the second-AI review, then writes the verdict (or ai_no_consensus) to `inbox/`. Flags `--rerun-reason`.
- `review.py`: the second-AI review (§14).
- `models.py`: automatic free-model chooser (§13.4); `calibrated()`.
- `calibrate.py`: calibration runs and `--summary` join (§15).
- `plain.py`: rewrites verdict reasoning into plain words for the site (bullets, tags, sources per figure; rejects internals).
- `notify.py`: optional email via Buttondown.
- `watchdog.py`: failed or missed runs open one issue per workflow per day.
- `live.py`: Pages-fallback live prices.
- `common.py`: shared helpers; `PROTOCOL_VERSION = "2.4"`.

**`research/`**
- `PROTOCOL.md`: the research protocol (v2.4, schema 1.4). The single source of truth for AI and human research.
- `models-in-use.json`: the current automatic model chain.
- `calibration/`: `cases.json` (12 cases, agreed 11 Dec), `holdout.json` (3, agreed 12 Dec), `trial.json` (10, agreed 12 Dec), results and summary files per part.
- `CIK0001512228/` (NioCorp) and `CIK0001829726/` (Triple Flag): packs, blinded packs, verdict files, plain-words files. A pack a verdict cites is never overwritten; later same-day runs write `<date>-2-pack.json`.
- `sample/`: research for the fictional sample companies.
- Research price caches live in **Actions caches** (`research/cache/tiingo`), not in git.

**`events/`**: `sample.jsonl` (fictional demo, labelled "(example)"), `staging/2026.jsonl` (the test record). After Go live: `events/YYYY.jsonl`.
**`inbox/`**: owner and research entries waiting for `build.yml`.
**`config/`**: `mode.json` (`staging`), `params.json` (stake, fees, spread tiers, rules text; changed only by a `config_change` event).
**`data/`**: `prices/`, `rates/tbill.csv`, `universe/2026-12-11.txt` and `-2.txt`, `alerts.json`, `notified.json`, `edgar-seen.json`, `live-failures.txt`, `archives.json`, `sample/`.
**`proofs/`**: OpenTimestamps proofs (`test-run/` for the test record).
**`letters/`**: annual letters (`sample/2026.md`).
**`comments/README.md`**: explains the `comments` branch.
**`tests/`**: `test_core.py` (74), `test_review.py` (10), `admin_lock.mjs`, `desk_ask.mjs`. 84 Python tests passed at `84d2f1f`.

**`comments` branch**: `comments/` (approved JSON lines, `held/`), `desk/notes/<id>.jsonl` (private notes, never published), `desk/asks/<id>.jsonl` (every desk full-verdict ask with its signature), `desk/lock.json` (sign-in tries). It is also pushed to the GitLab mirror once that is set up (the desk says so).

---

## 9. GitHub Actions workflows (every one)

| Workflow (file) | When | What | Inputs |
|---|---|---|---|
| Verify and build (`build.yml`) | every push to `main`; manual | verify chain, process `inbox/`, build site data, style check, OpenTimestamps after owner entries, push | – |
| Weekly universe and draw (`weekly.yml`) | Fri 22:30 UTC (universe); Mon 14:15 UTC (draw only if none in 7 days); manual; desk "Draw now" | freeze universe; draw; then research for a new draw (gated on a draw added in this run) | `step` = universe or draw |
| Daily record (`daily.yml`) | weekdays 21:45, 22:50, 23:55 UTC (three passes for the Tiingo budget) | prices, buys, random reviews, EDGAR, deadlines, alerts, email | – |
| Warren–Charlie research (`research.yml`) | manual; after a draw; desk "Run the research again" | evidence pack, AI runs, review, record job | `id`, `kind` (entry/review), `price`, `pack_only`, `rerun_reason`, `models` |
| Calibration (drift check) (`calibrate.yml`) | yearly 15 Jan 12:00 UTC; manual | run cases; join with `--summary` | `models`, `cases` (e.g. 1-4), `set` (calibration / holdout / trial) |
| Plain words for AI verdicts (`plain.yml`) | daily 01:30 UTC; manual | plain-words rewrite for verdicts without it | `id`, `redo`, `sources_only` |
| Evidence pack check (`evidence-check.yml`) | manual | prints a pack without asking any model | `cik`, `date`, `probe` |
| Monthly archive and mirrors (`archive.yml`) | 1st of month 06:00 UTC; manual | offline site zip + ledger zip, GitHub Release, GitLab copy, yearly seal; only after Go live (rehearsal mode works on the test record) | `rehearse` (default true) |
| Go live (`go-live.yml`) | manual only | type `GO LIVE`: drop test record, genesis, fresh universe, build | `confirm` |
| Reset the test record (`reset-test.yml`) | manual only | type `RESET`: clear `events/staging/` (refused once live) | `confirm` |
| Site check (`site-check.yml`) | manual | fetches the LIVE site and checks text is present or gone (inputs passed via env) | `find`, `gone`, `path` |
| Live price check (`live-check.yml`) | weekdays hourly 14:15–20:15 UTC | checks `/api/live` freshness (15-minute rule) | – |
| Live prices (Pages fallback) (`live.yml`) | every 10 min in market hours, only if `LIVE_VIA_ACTIONS=1` | writes `site/live/snapshot.json` | – |
| Watchdog (`watchdog.yml`) | hourly at :07; on failure of watched workflows | opens an issue for a failed or missed run (a manual run after a slot counts as covering it) | – |
| Fetch the tribute video (`tribute-video.yml`) | manual | tried yt-dlp; **YouTube's bot check blocks it**. Don't work around it; the owner will send the `.mp4`. | – |

---

## 10. The ledger (event log), test record and Go live

- One JSON object per line. Each has `seq`, `v` (schema 1), `prev` (hash of the previous event; genesis is 64 zeros) and `hash` (SHA-256 of the canonical JSON without `hash`). The chain runs across yearly files.
- **Event types and required fields** (`tools/ledger.py`): `config_change` (params), `universe` (file_sha256, count, source), `draw_request` (requested_at, round, kind owner|weekly), `draw_void` (request_seq, reason), `draw` (id, ticker, name, seed), `buy` (portfolio random|wc, id, price), `ai_verdict` (id, model, protocol, result pass|fail, tests; plus rerun_reason/supersedes on re-runs, review summary), `ai_no_consensus` (id, file, disputed, rounds), `owner_decision` (id, decision pass|fail, accepts_ai, reason; decided_at; per-test notes; commentary; drafted_with_ai), `review` (wc; annual|event|quarterly|redraw; hold|exit), `random_review` (id, seed, digest, hold|sell), `exit` (portfolio, id, rule X1–X4 or RW1–RW4), `corporate` (cash_takeover, stock_merger, spinoff, delisting, bankruptcy), `dividend`, `split`, `ticker_change`, `note`, `post_mortem`, `correction` (target_seq, reason), `archive`, `letter`, `seal`.
- Ids are **SEC CIK** (`CIK0001512228`), never the ticker.
- Mistakes are fixed with a `correction` event, never by editing a line. CI refuses any change to an existing line of a permanent log.

**Test record contents at the snapshot** (`events/staging/2026.jsonl`):

| seq | type | date | what |
|---|---|---|---|
| 0, 1 | universe | 11 Dec | 4,991 stocks frozen (second freeze after tightening the SPAC filter) |
| 2 | config_change | 11 Dec | params |
| 3 | draw | 11 Dec | NioCorp Developments (NB), CIK0001512228 |
| 4 | ai_verdict | 11 Dec | NioCorp: Fail on all 7 tests (protocol 1.3 era) |
| 5 | universe | 11 Dec | |
| 6 | draw_request | 12 Dec | drand round 34743832 (landed 4 min 57 s before the round) |
| 7 | draw | 12 Dec | Triple Flag Precious Metals (TFPM), CIK0001829726 |
| 8 | ai_verdict | 12 Dec | TFPM: Fail (made at 00:47 UTC, **before the 40-F reader existed**, so no annual-report text) |
| 9 | owner_decision | 12 Dec | NioCorp: owner accepts the AI, Fail (made on the desk, commit 6afcc1b) |

**Test → live.** `config/mode.json` says `staging`. While in staging: entries go to `events/staging/`, a "Test run" badge shows, no Bitcoin timestamps of the permanent log, no archives, no emails. Every job, including draws, runs normally on the test record.
- Reset: Actions → "Reset the test record" → type `RESET`.
- Go live: Actions → "Go live" → type `GO LIVE`. Removes the test record, starts `events/YYYY.jsonl` with a timestamped genesis, freezes a fresh universe, moves test proofs to `proofs/test-run/`, resets the jobs' sent/seen state. Cannot be undone; the live record cannot be reset. **Only on the owner's explicit word.** Rehearsed on a copy on 11 Dec.

---

## 11. Portfolio mechanics

The full approved table is in `TODO.md` → "Portfolio mechanics" and `REQUIREMENTS.md` M1–M10. Summary:

- $1,000 per entry, fractional shares. Random buys at the **next close after the draw**. W–C buys at the **first close after the owner's decision** (`decided_at`, never earlier than when the entry reached the repo; NYSE half days close 13:00 ET), with Test 7 re-run at that price.
- Same company drawn again: Random adds a new $1,000 lot; W–C treats it as a review (no new money if held).
- Random exits: yearly per-holding anniversary review, unweighted drand Hold/Sell. Corporate events RW2 (cash takeover at deal price), RW3 (stock merger rolls; spin-offs held), RW4 (delisting at last trade, bankruptcy at zero if cancelled).
- W–C reviews: after each 10-K and material 8-K, 10-Q scan. Exits only under X1 (thesis wrong), X2 (moat/economics erode), X3 (management can't be trusted), X4 (balance sheet risk). Price alone is never a reason to sell. Top-ups from Cash at a Hold review if all tests pass and Test 7 passes, up to the whole Cash, largest margin of safety first.
- Cash is a visible line in both, earns the 3-month T-bill (FRED DTB3). Dividends go to Cash, never reinvested.
- Costs: $0 commission; SEC Section 31 $20.60 per $1M sold; FINRA TAF $0.000195/share, max $9.79; half-spread by size (>$10B 0.02%, $2–10B 0.05%, $300M–2B 0.15%, <$300M 0.50%; SPY/RSP 0.01%). Taxes zero.
- Mixed cash-and-stock deals: cash to Cash, cost split by value at the acquirer's close. Spin-offs take the issuer's Form 8937 cost share, review dated from the parent's entry.
- Benchmarks: SPY and equal-weight RSP, same dollars on the same dates, dividends included, never sold, buy spread applied.
- Live prices are display only, never in the ledger or archives.
- Headline: **Judgment vs Chance** = W–C return minus Random return, same dates.

---

## 12. The draw

1. The owner presses **Draw now** on the desk (or runs Weekly with step=draw). The Monday 14:15 UTC job draws only if the last 7 days had none. At most one draw a day.
2. `draw.py` pushes a `draw_request` naming a drand round about **5 minutes ahead**.
3. When the round is published, the job confirms from GitHub's **server-side push log** that the request reached `origin` before the round's time (it pages back through the activity log). If not, a public `draw_void` is written and a new request is needed. So nobody can peek and re-roll.
4. Seed = drand round randomness + universe file hash + date. Index = digest mod N over the frozen universe. Anyone can re-run it on `/verify`.
5. Research for the new draw starts automatically. A 30-day research window opens.

End-to-end test passed on 12 Dec (Triple Flag; request landed 4 min 57 s before its round). Screenshot: `tri/screens/draw-proof.png`.

---

## 13. Research: protocol, evidence pack, AI models, checks

### 13.1 Protocol (`research/PROTOCOL.md`, v2.4, JSON schema 1.4)
Model-agnostic, versioned instructions any AI or person follows. Sections: 0 objectivity rules; 0a instructions to the researcher; 0b who calculates and who judges (**the script computes every number; the AI only reads and judges**); 0d house style; 0c how to decide every test (yes/no decision steps in order); 1 required inputs (as of the draw date); 1b peer set (same SIC, revenue 0.25×–4×, widening rule); 1c documented best judgement when peers are thin; 1d Methods A (understandability), B (durability), C (management candour) in Buffett and Munger's style; 2 the seven tests with decision steps (step counts: T1 5, T2 7, T3 5, T4 10, T5 5, T6 4; Test 7 is decided by the script); 3 reviews of held companies; 4 output JSON schema 1.4; 4b calibration and drift; 4d second-AI review; 4c what can't be made fully objective; 5 changing the protocol; 5b changelog.

Key rules: missing evidence = **Fail** (P6), but a data gap is labelled "data gap", never shown as a loss; a Fail must name its own test's steps in `failed_steps` (check() refuses steps from other tests or none); quotes must be verbatim (ellipsis allowed; a bracketed change may not add a negation or exceed 3 words); numeric thresholds that aren't Buffett's are labelled "TRI working threshold"; pre-registration: a rule change applies only to future picks and needs a changelog row with its source.

Changelog since 2.0 (all 11–12 Dec): 2.0 Test 4 5-year restatement window (owner), Test 5 net cash passes interest cover, Test 2 operating margin when no cost of revenue (bug), Test 6 profitable share of known years with 7-of-10 minimum (bug + TRI threshold); 2.1 foreign filers (20-F/40-F read as 10-K items, IFRS names); 2.2 Tests 3 and 7 capex data gap is never a loss, Test 7 uses latest 5 years; 2.3 failed_steps and quote rules; 2.4 second-AI review (§14).

### 13.2 Evidence pack (`jobs/evidence.py`, "pack 2.0")
- Point in time: only filings on or before the judging date; each year is the **latest figure filed by then (restated where restated)**; a later restatement is never used.
- 10 years of figures (XBRL company facts, then `backfill.py` for pre-XBRL years: a year counts only if XBRL agrees or two tables agree; EPS-implied share counts are dropped for the IPO year and when they jump over 10% from a confirmed neighbour).
- Text sections: Items 1, 1A, 3, 7, 9A from the 10-K (and the matching parts of 20-F/40-F), proxy excerpts; table-of-contents false hits fixed.
- Fact flags: 8-K Item 4.02 (within 5 years), 9A material weakness, going concern.
- Peer set and peer medians/percentiles; every test's script figures; Test 7 as written (own-history fallback under 1c).
- Figure sources per year (which 10-K, which page) for the site's footnotes.
- **Blinding** (P7): name, tickers (whole words, case-sensitive, any length), brands, defined terms (e.g. "Elk Creek Project" → "Project A"), partner names, filing links and price removed from what the model sees. Geography and commodity stay (documented in 4c). Excerpts cut at word boundaries. The full pack is kept for audit.
- SimFin goes only into `pack.audit` (people only), never into the blinded pack.

### 13.3 Research run (`jobs/research.py`)
1. Build the pack (or use an existing one; `pack_only` for the chatbot path).
2. **3 runs on 2 or more free models**, temperature 0; majority decides; disagreements flagged. Each answer goes through `check()`; a failing answer is refused and the next model is tried.
3. **Second-AI review** (§14).
4. Write `ai_verdict` (or `ai_no_consensus`) to `inbox/`; a short single-writer record job appends it.
5. `plain.py` later writes the visitor-facing plain words.
- A second automatic entry verdict needs `rerun_reason` (20+ chars) and `supersedes`, only before an owner decision; the card shows the replaced verdict and why.
- Two equal paths (B7): the automated job, or the owner pastes the blinded pack into any chatbot and saves the JSON on the desk ("Another chatbot"; checked the same way; Test 7 from the script pack). The **first AI verdict stands**; a chatbot or desk verdict can't replace an automatic one.

### 13.4 Models (`jobs/models.py`)
- Chosen automatically every run: Gemini's best free text models first (ranked by version, then tier), then OpenRouter free models with 100k+ context. `openrouter/free` is never used as a reviewer.
- Chain at snapshot (`research/models-in-use.json`): gemini-4-neon, gemini-4-hydrogen, gemini-4-carbon, gemini-4-argon, then OpenRouter gemma-4-31b-it, gemma-4-26b-a4b-it, nemotron-3-ultra-550b, nemotron-3-nano-omni-30b, lfm-3-1.7b, muse-ember-1.1, openrouter/free.
- `TRI_MODELS` is ignored unless it starts with `pin:` (e.g. `pin:gemini:gemini-x`).
- Every verdict records the model that actually answered. A model change triggers calibration; verdicts from uncalibrated models carry `calibrated=false` and the site footnote says the models are "still being tested on past companies".
- Gemini's free quota resets at 08:00 UTC; it ran out on 11 Dec, so OpenRouter's Nemotron answered most of that day.

### 13.5 The company's own website (protocol 2.5, §1e; added 12 Dec, 13:00-14:20 UTC)
- Owner, 12 Dec 09:49 UTC: "if its not avaialble on SEC or edgar, AI must navigate to website via search, go through entire ir site and then make a judegement using reports there".
- `jobs/irsite.py`, called by `evidence.website()`. A script browses, not the models (same documents for every run and the reviewer). Headless Chromium renders the IR index pages, because Q4-style sites load document lists by JS. Workflows install `pypdf playwright` + chromium.
- Trust: the domain comes from EDGAR's website fields, or is named in the filing and its home page names the company. Auditors, agents, IR platforms and law firms are excluded. DDG and Bing return 0 results from Actions IPs (owner told).
- Point in time: the listing date or PDF dates must fall after the period the document covers and on or before as_of. Period-end dates never count. Undated means not used.
- Each file is sha256-hashed; text goes to `research/<id>/web/<sha16>.txt`; originals go to release `web-sources` (research.yml step). Only gaps are filled (missing EDGAR sections, the circular when there's no proxy, letters). Cards say "from the company's website (not filed with the SEC)". Blinding keeps only id/type/year/date/pages and drops price lines and addresses.
- Check a company without models: the "Company website check" workflow (`website-check.yml`), or "Evidence pack check", which now prints a WEBSITE block. Tests: `tests/test_irsite.py`.
- Reviewer status at 14:20: first pass NOT DONE (period-end dates, trust); fixes pushed in `493ba0b`, re-check pending.

### 13.3 Research run (`jobs/research.py`)
1. Build the pack (or use an existing one; `pack_only` for the chatbot path).
2. **3 runs on 2 or more free models**, temperature 0; majority decides; disagreements flagged. Each answer goes through `check()`; a failing answer is refused and the next model is tried.
3. **Second-AI review** (§14).
4. Write `ai_verdict` (or `ai_no_consensus`) to `inbox/`; a short single-writer record job appends it.
5. `plain.py` later writes the visitor-facing plain words.
- A second automatic entry verdict needs `rerun_reason` (20+ chars) and `supersedes`, only before an owner decision; the card shows the replaced verdict and why.
- Two equal paths (B7): the automated job, or the owner pastes the blinded pack into any chatbot and saves the JSON on the desk ("Another chatbot"; checked the same way; Test 7 from the script pack). The **first AI verdict stands**; a chatbot or desk verdict can't replace an automatic one.

### 13.4 Models (`jobs/models.py`)
- Chosen automatically every run: Gemini's best free text models first (ranked by version, then tier), then OpenRouter free models with 100k+ context. `openrouter/free` is never used as a reviewer.
- Chain at snapshot (`research/models-in-use.json`): gemini-4-neon, gemini-4-hydrogen, gemini-4-carbon, gemini-4-argon, then OpenRouter gemma-4-31b-it, gemma-4-26b-a4b-it, nemotron-3-ultra-550b, nemotron-3-nano-omni-30b, lfm-3-1.7b, muse-ember-1.1, openrouter/free.
- `TRI_MODELS` is ignored unless it starts with `pin:` (e.g. `pin:gemini:gemini-x`).
- Every verdict records the model that actually answered. A model change triggers calibration; verdicts from uncalibrated models carry `calibrated=false` and the site footnote says the models are "still being tested on past companies".
- Gemini's free quota resets at 08:00 UTC; it ran out on 11 Dec, so OpenRouter's Nemotron answered most of that day.

---

## 14. Second-AI review and the consensus rule

Owner's asks (12 Dec): "a reviewer and then question the AI and only after back and forth, will final decision be posted" (09:30 UTC) and "the consensus between both the AI must be reached" (09:37 UTC).

Built in `jobs/review.py` (protocol 2.4 §4d), commits `0c1455c` then `84d2f1f`:
- The reviewer is a **different model** from every run model, from another provider where possible, never `openrouter/free`. It must cite where each objection comes from (invented rules, wrong figures, quotes not in the pack, results that don't follow from the steps).
- The researcher accepts and corrects, or rejects with reasons. A correction applies only if accepted and it passes `check()` for that test. Test 7's result is locked (script).
- Up to **5 rounds**; the researcher answers every round, including the last.
- **Only an agreed verdict is posted.** Otherwise an `ai_no_consensus` event is recorded, no verdict is posted, the company page says the two AIs couldn't agree and on which tests, and the desk offers **Run the research again** or **Decide on my own**.
- If no second model answers, nothing is recorded (run is incomplete).
- The record keeps `combined_before_review` and the full exchange; the event gets a review summary and per-test `revised_from` / `disputed`. The desk shows the full exchange; the page gives a plain summary.
- Calibration runs the same review; `review.py` is in the calibration code hash.

**Reviewer's verdict on `84d2f1f`: NOT DONE** (09:45 UTC). The builder pushed the fixes in `f4c4d5a` (09:50 UTC): a stalled re-run sets the earlier verdict aside (no AI verdict stands, nothing to accept, no chatbot stand-in); a lost model mid-review is incomplete, not a stalemate; the reviewer gets a final look and repeated objections end the review early; the desk's re-run sends its reason; the no-AI decision form starts unchosen. Awaiting the reviewer's re-check (§22.1).

---

## 15. Calibration, hold-outs and the trial

**Why:** a model or protocol is only trusted after it gets known past cases right (protocol 4b). A model goes live only if it matches the expected overall verdict on all non-borderline cases and the expected failing tests.

**The 12 cases** (`research/calibration/cases.json`, approved by the owner 11 Dec 06:44 UTC):
- Expected Pass: 1 Apple (2016-05-16), 2 Visa (2011-08-15), 3 Mastercard (2011-08-15), 4 VeriSign (Dec 2012).
- Expected Fail: 5 Moderna (Mar 2021), 6 GoPro (Aug 2015), 7 Valeant/Bausch Health (Aug 2015), 8 Hertz (Aug 2019), 9 Peloton (Feb 2021), 10 Zoom (Oct 2020).
- Borderline (not scored): 11 IBM (Nov 2011), 12 General Motors (Feb 2012).

**Hold-outs** (`holdout.json`, pre-registered 11 Dec at commit `1b87170`, **agreed by the owner 12 Dec 08:54 UTC**): H1 Occidental Petroleum 2022-03-01 (expected Pass; Buffett's own buy; a Fail on Test 6/7 is a finding to report honestly, not a reason to tune), H2 General Electric 2017-06-01 (Fail), H3 J. C. Penney 2012-02-01 (Fail). Scored only, never used to tune.

**Trial** (`trial.json`, A5, **agreed by the owner 12 Dec 08:54 UTC**): Chubb 2023 (pass), Domino's 2024 (pass), Amazon 2019, Kraft Heinz 2017, Chevron 2020 (borderline), Nikola 2020, Bed Bath & Beyond 2019, Sears 2014, SVB 2022, Carvana 2022 (fail). Scored for interest only.

**How to run:** `calibrate.yml` with `cases` in parts (Tiingo's ~50/hour limit; with the review step the reviewer now recommends **parts of 2 cases**), one part at a time, then `python3 jobs/calibrate.py --summary` joins parts **only if they share the same protocol version, code hash and model set**. Set `set=holdout` or `set=trial` for those lists. `code_version` hashes `evidence.py`, `backfill.py`, `research.py`, `review.py`, `tools/style.py` and PROTOCOL; any edit there means a full recalibration, so batch cosmetic edits.

**Results so far (diagnostics only; none certify anything):**
- 11 Dec, protocol 2.0, code `4e295bea8aa8`: Apple Pass ✓; Visa, Mastercard, VeriSign Fail ✗; Moderna, GoPro, Valeant, Hertz Fail ✓. Incomplete.
- 12 Dec, protocol 2.3, code `c4e09d8d8b5a`, part 1 (run 48950839556): **0 of 4** expected passes. Apple failed only Test 4 ("missing Form 4s and old letters"); Visa and Mastercard failed on missing notes and data gaps; VeriSign had only 5 years of operating income. Root cause: **pack completeness combined with "missing = Fail"**. Part 2 was started then cancelled when 2.4 changed the code.
- A calibration run (48958585768) started 09:36 UTC on `0c1455c` was still running at the snapshot. `84d2f1f` changed `review.py` after it, so **its results won't certify the current code**.

**Open questions for the owner** (not yet put to them):
- **Test 7 / Combs–Weschler:** Berkshire's 2011 Visa/Mastercard and 2012 VeriSign stakes are widely reported as Todd Combs's and Ted Weschler's buys, not Buffett's. Those three keep failing Test 7 (price). Choice: keep Test 7 as written and relabel or replace those cases, or change Test 7 with a cited source. **Don't loosen the margin of safety quietly.** The builder promised one decision card after the re-check.
- **Pack completeness:** Test 4 needs older letters and Form 4s that the pack doesn't carry, so expected passes fail on "missing". Fixing the pack (a code fix) is the builder's call; changing "missing = Fail" would be a rule change needing the owner.
- **Stretched steps:** after the certified run, report any Fail that names a step that looks stretched (e.g. an antitrust case filed under "SEC enforcement") as a finding, not a fix.
- The drift rule stays undecided until all 12 are in.

---

## 16. The owner desk

- Address: `https://the-random-investor.vercel.app/<ADMIN_PATH>`. Everyone else, and every other address, gets the site's "Nothing here" 404. No link anywhere, `robots.txt` doesn't list it.
- Sign-in: `ADMIN_PASSWORD` only. 3 wrong tries in a row lock it for 60 minutes (`desk/lock.json` on the comments branch, so it holds across cold starts; a try is reserved before the compare). Log out is POST-only, same-origin.
- Layout (12 Dec): site look and plain English; four tiles (verdicts to decide, comments to check, last draw, holdings); each section a card that folds, with Expand all / Collapse all (remembered in localStorage).
- **Verdicts waiting for my decision:** AI summary on top; each test stacked (AI's call and reasoning on top, mine below), each test and part folds, header shows "AI: Fail · Me: Pass" pills; note boxes grow; "why I disagree" appears only when something changes; show/hide all AI reasons; **Rewrite with AI** (tidy / plainer / W&C voice) under every note, reason and commentary box, changes nothing until "Use this", and labels the field "(drafted with AI help)" (`drafted_with_ai`). Saves an `owner_decision` with `decided_at`.
- **Stalemates** (no consensus): Run the research again, or Decide on my own (no AI view; each test should show "No AI view", reviewer nit).
- **Ask the AI about a company:** company, heading (full verdict, Tests 1–7, nutshell, other) and model (Automatic walks the model chain; or "Another chatbot" to paste) dropdowns; question box; Ask, Ask again, Rephrase (plainer, shorter, W&C voice); Copy button. **Save it to:** verdict queue (full verdicts only, usual checks; only if no automatic verdict exists), private notes (`desk/notes/<id>.jsonl`, never published; each note foldable with Copy), or a draft in the decision form. A full verdict ignores the question box, runs at temperature 0, is logged in `desk/asks/<id>.jsonl` with a results signature and a full SHA-256 of the canonical answer; a saved verdict must match its logged answer exactly. A question naming the company (any case, short names too) gets a warning and can't be queued as a verdict. `desk_asks {count, results, chosen}` shows on the site card.
- Other cards: draw now, W–C reviews, company news (corporate events: merger asks new ticker and ratio, cash buyout asks price), held comments.
- Screenshots: `tri/screens/desk-*.png`.

---

## 17. Comments

- Self-hosted (owner, 11 Dec), `api/comments.js`. Stored on the `comments` branch (no deploy cost). Only a name and the comment are stored, no email or tracking.
- Free AI moderator (Gemini, then OpenRouter) approves, holds for the owner, or rejects (NSFW, hate, spam, attacks). Held comments wait on the desk; one rolling "comments held" GitHub issue.
- Limits: honeypot, 4-second minimum, 1 a minute and 10 a day per hashed address across all threads, 300 a day total. Errors in house voice (no "please").
- Needs `GITHUB_TOKEN`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY` in Vercel (set).

- **Counts, votes, replies (owner, 12 Dec 14:24 UTC; `6c5e272`):** thread counts are live from `comments/counts.json` (GET `?counts=1`; the old list read only the build-time copy, so it showed 0). Thumbs up/down: one per voter (hashed IP + token tail) per comment, a second press takes it back, no voting on your own comment, 200 a day per voter, 5000 in all; stored in `comments/votes/<thread>.json`, only totals public. Replies: one level deep, same moderator and limits; the desk marks held ones "(a reply)". Tests: `node tests/comments.mjs`.
- Ops: `site-check.yml` path accepts queries (e.g. `api/comments?counts=1`); `vercel_ignore.sh` also skips commits touching only `.github`, `tests` or `docs` (`0eee879`).
---

## 18. Storage, integrity and archives

- Hash chain (`tri.py verify`; also in the browser on `/verify`).
- Append-only check in CI; `correction` events for mistakes.
- **OpenTimestamps:** stamps the newest entry's hash (which vouches for all earlier ones) nightly, weekly and after each owner entry; pending proofs are upgraded once Bitcoin confirms (`tools/stamp.py`). Rehearsal proofs were confirmed in Bitcoin on 11 Dec. Test-run proofs stay in `proofs/test-run/`.
- **Monthly archives** (after Go live): offline full-site zip + ledger zip with manifest and hash, GitHub Release, listed on `/verify` with an `archive` event. Rehearsal on 11 Dec: chain ok, checksums ok, offline copy opens without a server.
- **Second copy:** GitLab.com is wired (package + mirror of main, tags and the comments branch) but needs the owner's choice and `GITLAB_TOKEN` + `GITLAB_PROJECT`. The owner's card (11 Dec) offered: GitHub + GitLab (recommended), GitHub only + own monthly download, or GitHub + Google Drive. **No answer recorded at the snapshot.**
- Yearly seal on 1 January.
- Price files are in the repo and every archive; research caches are in Actions caches and refill from providers.

- **Public one-page record** (owner, 12 Dec 15:20 UTC: "a public archive for download on website itself… a copy of ledger without any tamper, presented in a single HTML"; built `4413e1b`): `tools/record_html.py` makes `site/data/ledger/tri-record.html` on every build. It holds every stored line verbatim (JSON, every "<" escaped), loads nothing external, has search and filters, and a button that re-hashes every line in the browser. The build stops if the page's lines don't match the chain. A dated copy `site/archive/tri-record-YYYY-MM.html` is kept monthly by archive.yml, with `record_sha256` in `data/archives.json`. It is linked on ledger.html and verify.html (sections 5 and 6). The master record stays in the private repo. Vercel cleanUrls serves it at `/data/ledger/tri-record` (the .html link redirects there; it's kept for the offline zip).
- `1ec8a6c` (reviewer): the page no longer overclaims. Its own check catches careless edits, and a careful forger is caught by the newest fingerprint. It embeds the newest Bitcoin-stamped head (seq, hash, stamped text, .ots as base64) and shows Yes or No for whether this copy's entry has the stamped fingerprint. The build stops if a stamped entry differs. verify.html tells readers to compare a copy's newest fingerprint. Copy growth is in TODO.
- Ledger, comment and stamp readers split lines on "\n" only (`4413e1b`). `splitlines()` broke an entry containing U+2028, which JSON leaves raw.
- Yearly seal on 1 January.
- Price files are in the repo and every archive; research caches are in Actions caches and refill from providers.
---

## 19. The public site (frontend)

- Tabs: **The Experiment** (hero, motto "Let chance pick the company. Let reason do the work.", four-pillar strip, "Read the Experiment" sheet), **Calendar** (month grid from the first day on record, day panel, latest entries), **Portfolios** (Random / W–C toggle; value, return, SPY and RSP, difference, Cash, drawdown, chart; holdings with Cash line; closed positions; downloads; Rules card with E/R/X rules as theirs, RW rules as random-walk theory, the yearly draw as the owner's rule, Experiment bookkeeping, "What can't be made fully objective"; live prices with "as of"; "Pick Today's Random Company" check-draw; Judgment vs Chance), **Discussion** (self-hosted comments), **Companies** (Record with year groups, search, filters incl. AI-and-me flag, timeline slider, permalinks, company dialog; Pass/Fail numbers; Mistakes; Letters).
- Company record: AI verdict and the owner's decision side by side, flag, per-test AI call vs mine (Same/Changed), AI summary (bold headline, short points, closer), per-test witty tag, plain bullets, run results colour-coded ("1st Fail · 2nd Fail · 3rd Fail"), sources folded with a count, each its own footnote with page, figures sourced per year, review line ("checked and agreed" or what was corrected), replaced verdicts shown with reasons, stalemate notice, models footnote.
- Controls: compact dock in the top bar (view mode, opacity slider remembered, scroll up/down), expand-to-focus on every panel (F / Esc), keyboard and screen-reader support, focus rings.
- Checked at 3840×2160, 2560×1440/1080, 2037×760 and 1366×657 (owner's screens), 1920×1080, 1280×720, 1024×1366, 844×390, 390×844, 360×640: no page scroll, nothing clipped.
- Sample data: fictional "(example)" companies, shown only until the real record has entries.
- Owner bug list (all fixed): B1 fit any screen, B2 dock moved to the top bar, B3 tribute page (art, poster, Back button, no YouTube line), B4 view mode no longer leaves a stuck blank sheet.

---

## 20. Decision log (every owner decision, in order)

Times are UTC.

| When | Decision |
|---|---|
| 9 Dec 15:10 | Rebuild the ChatGPT site properly; the reference hero image is the design target. |
| 9 Dec 15:21 | Pass/Fail only; site voice first person or third person. |
| 9 Dec 15:27 | Portfolio toggle; S&P comparison over the same time; W–C entry/exit by their rules and cadence. |
| 9 Dec 15:35 | Random exits from random walk theory → buy-and-hold with corporate-event exits (agreed "ok"). |
| 9 Dec 15:36–15:38 | Pick button only on Portfolios; no page scroll; 4K art; usable on every device. |
| 9 Dec 15:40–15:45 | Keep the random-draw design (no whole-market review); coin-flip buy idea dropped ("do what you think will work best"). |
| 9 Dec 15:58 | "Their rules" attribution; fill empty space. |
| 9 Dec 16:46–16:51 | Random gets a yearly per-holding Hold/Sell draw, unweighted ("no odds"), independent of W–C and size. |
| 9 Dec 17:04–18:58 | Roadmap: live prices, Judgment vs Chance, mistakes, stats, email/RSS, annual letter, downloads, tamper-proof ledger, monthly archives, full automation, AI research with a free model, owner accept/override with written reason, model-agnostic protocol, peer data instead of fixed thresholds, objectivity measures, Methods A/B/C, live tracking via Finnhub (personal use), portfolio mechanics, house style. |
| 9 Dec 18:44 | "Follow whatever Warren did" for dividends, cash rate, top-ups, spreads. |
| 9 Dec 20:39 | Responsive layout replaces the fixed 4K canvas; view mode and opacity; expandable panels. |
| 11 Dec 05:21–05:24 | Go-ahead to build v3; ready for GitHub + Vercel + custom domain. |
| 11 Dec 06:29 | Setup done (Actions read/write; SEC_CONTACT, PRICE_API_KEY, FINNHUB_API_KEY, GEMINI_API_KEY; FINNHUB_API_KEY in Vercel). |
| 11 Dec 06:44 | 12 calibration cases approved. |
| 11 Dec 07:27–07:50 | Gemini first, OpenRouter fallback; pick the most capable free models automatically; OPENROUTER_API_KEY added. |
| 11 Dec 07:36 | Everything is a resettable test record until the owner says go live. |
| 11 Dec 07:42 | Quality first, no skipping, polish included. |
| 11 Dec 09:22 | Find a free source for longer history → chose to build the SEC filing reader (keep the 2011 dates). |
| 11 Dec 09:57–10:13 | SimFin as cross-check only; SIMFIN_API_KEY added. |
| 11 Dec 10:36 | Work order: frontend → backend → pipeline/storage → analysis last. |
| 11 Dec 10:41 | Builder + reviewer loop. |
| 11 Dec 10:42 | Write REQUIREMENTS.md; don't send docs to the owner; cross-check against chat. |
| 11 Dec 10:49 | Don't wait for the owner. |
| 11 Dec 12:48 | Use restated values (point in time). |
| 11 Dec 13:05 | AI and owner decision side by side with commentary and a flag; "my decision will be final". |
| 11 Dec ~15:40 | Test 4 restatement window 5 years (owner's working rule). |
| 11 Dec 16:03–16:20 | Plain witty W&C reasoning everywhere; 3–4 word verdict tags; commentary stacked; footnoted sources; run results listed; label pass. |
| 11 Dec 16:21 | Pause calibration until site/design/pipeline/storage are done. |
| 11 Dec 16:24–16:30 | Tribute video last; self-hosted comments with AI moderation; private desk at a secret address, no link anywhere. |
| 11 Dec 16:53 | Sources at the foot of cards, colour-coded Pass/Fail, bullets not paragraphs. |
| 11 Dec 17:14 | "Continue with everything else on to do list" (calibration resumes). |
| 11 Dec 17:34 | "Never write like this": no internals in visitor text. |
| 11 Dec 17:47 | "I did not ask you to reduce sources." |
| 11 Dec 18:00–18:02 | Draws whenever the owner has time, min 1 a week; no names in docs; succession letter is fine; archives only on well-funded hosts. |
| 11 Dec 20:30 | Sources collapsible. |
| 12 Dec 08:29 | Resume; one click-by-click list of owner items. |
| 12 Dec 08:36 | Remove the authenticator: password only, 3 tries. |
| 12 Dec 08:52 | Go with the recommendations: trial list and hold-outs as proposed, launch post dated on Go-live day at the vercel.app address. |
| 12 Dec 08:54 | Decision card: trial list and hold-outs **agreed**. |
| 12 Dec 08:56–09:08 | Centre the sign-in box; rework the whole desk; Log out; fold controls; chatbot card → "Ask the AI" with dropdowns, question box, regenerate/rephrase, save target (builder's choice). |
| 12 Dec ~08:57 | Owner recorded NioCorp: accepts AI, Fail. |
| 12 Dec 09:23 | Decision form stacked, foldable, rewrite helper. |
| 12 Dec 09:27 | Card: re-run Triple Flag (first verdict had no 40-F text). |
| 12 Dec 09:30–09:37 | Second AI reviewer with back and forth; consensus must be reached. |
| 12 Dec 09:41 | Each saved note its own foldable entry with Copy. |
| 12 Dec 09:45 | Keep a complete handover document, always current. |
| 12 Dec 09:49 | If a report isn't on EDGAR, read the company's IR website (protocol 2.5 §1e). || 12 Dec ~14:10 | Figure-gap card: "use best approach" (mineral capex; OCF - capex when D&A missing). || 12 Dec 14:24 | Comments: fix the 0 count, add thumbs up/down with counts, add replies. || 12 Dec 14:40 | Live draw: fetch the full U.S.-listed list at the moment of the draw. |
| 12 Dec 14:42 | Remove the test-run badge (record stays a test until GO LIVE). |
| 12 Dec 14:43 | Verify page in plain words. |
| 12 Dec 14:45 | Long-lasting, scalable, viewable ledger, following what was already agreed. |
| 12 Dec 14:48 | Draw visuals: stock count and an animation that works on phones. |
| 12 Dec 15:02 | Keep comment votes simple; don't tie them to the desk password (no VOTER_SALT step). |
| 12 Dec 15:20 | Master record stays in the private repo; publish a public single-HTML copy of the ledger. |
| 12 Dec 15:31 | 5% of the weekly limit left: wrap up, checkpoint, update all logs and the handover. |

---

## 21. Exact next steps

In order. Owner items are separate (§22.3).

0. **Publish `1ec8a6c`:** Vercel rate-limited it on 12 Dec; push or Redeploy after ~15:35 UTC 13 Dec, then confirm on the live URL with Site check. Then get the reviewer's re-check of `1ec8a6c`.
1. **(Done: `f4c4d5a` confirmed.)** Get the reviewer's re-check of `f4c4d5a` (fixes for the NOT DONE on `84d2f1f`, §22.1). Fix anything still open, with tests.
2. **Re-run Triple Flag** (`research.yml`, `id=CIK0001829726`, `kind=entry`, `rerun_reason` stating the first run had no 40-F annual-report text because the 40-F reader was added after it). The owner already chose the re-run (card, 12 Dec 09:27 UTC). The two cancelled attempts (48958567422, 48959049924) don't count. Check the result reaches the desk; tell the owner when it is waiting there.
3. **Calibration under protocol 2.4 from part 1**, on the fixed code, in parts of 2 cases, one at a time, after 08:00 UTC when Gemini's quota is fresh. Cancel or ignore run 48958585768 (stale code). Watch for 429s and "review could not run"; those parts are incomplete, not scores. Join with `--summary`.
4. **Then hold-outs** (`set=holdout`) and **the trial** (`set=trial`) on the same code.
5. **Report calibration to the owner** with one decision card: the Test 7 / Combs–Weschler question, plus pack-completeness findings and any stretched steps. Don't tune rules to the answer key.
6. **Monday 14 Dec after 21:45 UTC:** the daily run should make the first test buys (Random: NioCorp and Triple Flag at the next close after their draws). Check it rebuilds and deploys; the reviewer then rechecks every tab by mouse, touch and keyboard with a real holding.
7. Close the stale watchdog issues #1–#3 once confirmed fixed.
8. Small leftovers: README's Giscus section is stale (replace with the self-hosted text); `universe.py` docstring wording ("U.S.-listed"); TODO.md still says "up to 3 rounds" for the review (now 5 with consensus) and "▶ tonight's daily run" (now Monday).
9. Keep this document and `TODO.md` current after each batch.

---

## 22. Pending

### 22.1 Builder: reviewer findings on `84d2f1f` (09:45 UTC), fixes pushed in `f4c4d5a` (09:50 UTC), re-check pending
The list below is what the reviewer asked for. Tick each one off against `f4c4d5a` when the re-check lands.
1. **TFPM case breaks.** If a re-run reaches no consensus, the old unreviewed verdict stays as the pick's AI view, the desk's stalemate list (filters on no AI view) never shows it, and accepts_ai would accept the old verdict. Fix: `ai_no_consensus` on a re-run carries `rerun_reason` and `supersedes`; `tri.py` sets the pick's AI to none when the latest entry AI event is a stalemate (old verdict under `ai.replaced`); `ledger` refuses accepts_ai when the latest entry AI event is `ai_no_consensus`; a test for each. The desk's "Run the research again" must send a `rerun_reason` (built from the stalemate date), or `research.py` refuses it when a verdict exists.
2. **False stalemates.** (a) No reviewer reachable in a later round = quota/outage, not disagreement: record nothing, exit incomplete. (b) In the last round the researcher's rejections become disputes the reviewer never saw: give the reviewer a final withdraw-or-keep look and dispute only what it keeps.
3. **Quota:** 3 runs plus up to 10–11 review calls per verdict; a 4-case calibration part could hit ~55 calls. End early as a stalemate when the reviewer repeats the same objections unchanged; run calibration in parts of 2; treat a mid-review 429 as incomplete.
4. **Copy nits:** say "5 rounds of questions"; with no AI view, each test in the decision form shows "No AI view" instead of a "fail" chip.
- Earlier caution still to verify: `review_summary` should name **every** reviewer if a round fell back to another model.

### 22.2 Builder: other open items
- First test buys Monday 14 Dec (see §21.6), then the tab recheck (reviewer).
- Calibration 2.4, hold-outs, trial, then the report and the Test 7 card (§15).
- Tribute video hosting once the owner sends the `.mp4` (the page plays `site/media/tribute.mp4` as soon as it exists).
- GitLab steps (click-by-click) once the owner picks the archive card option.
- Doc hygiene listed in §21.8.

### 22.3 Waiting on the owner (nothing else is blocked by these)
1. **Archive second copy:** pick an option on the card (GitHub + GitLab recommended / GitHub only + own monthly download / GitHub + Google Drive). If GitLab: create a project, a token, add `GITLAB_TOKEN` secret and `GITLAB_PROJECT` variable (steps to be sent).
2. **Triple Flag:** decide on the desk once the reviewed re-run verdict arrives (Accept or Override with reason).
3. **Successor** for the succession letter: a name or a role ("a family member" is enough); goes only where allowed.
4. **Tribute video:** send the `.mp4` (last of all, owner's own order).
5. **Test 7 / Combs–Weschler** decision (card coming after calibration).
6. **Go live:** the final word, when the owner declares the site finished. Then the launch post goes out with that day's date.
7. Optional: custom domain in Vercel; branch protection on `main`; `BUTTONDOWN_API_KEY` for email alerts; delete the unused `VERCEL_DEPLOY_HOOK` secret.

---

## 23. Done (completed work)

**9 Dec (v2, single file):** rebuilt site matching the reference look; Pass/Fail only; owner voice; portfolio toggle and S&P comparison; W–C rules E/R/X with sources; Random RW rules and the per-holding yearly draw; 4K art upscaled with Real-ESRGAN; tribute idea; roadmap document; Research Protocol 1.0 → 1.3; master to-do (92 items); portfolio mechanics approved.

**11 Dec (v3, repo):** full static site from the hash-chained ledger; portfolio engine with every mechanic; tests; GitHub repo and Vercel hosting; author-identity fix for Vercel Hobby; first real runs (universe 4,991 stocks, T-bill, keys accepted); calibration harness with hard time caps, retries, per-case saving; automatic free model chooser with Gemini → OpenRouter fallback; test-record mode with Reset and Go live; bug fixes B1–B4; tribute page; blinded packs; research-window alerts; evidence pack 2.0; SEC filing reader (Mastercard 10 years, VeriSign 9, Visa shares via EPS two-table rule); SimFin cross-check; restated-values rule; requirements doc and rebuilt TODO; reviewer rounds 1–4 closed (frontend, backend, storage); chatbot path on the desk; decision timing (`decided_at`, NYSE half days); corporate events end to end (mergers, spin-offs, mixed deals, Form 8937 cost split); watchdog; single-writer record job; `push.sh`; OpenTimestamps rehearsal confirmed in Bitcoin; archive rehearsal; Go live rehearsal; AI and owner side by side with flags; protocol 2.0; plain-words AI cards with tags, footnoted sources per figure, collapsible sources; "never write like this" checker; label/copy pass (style.py 0 problems); self-hosted comments with AI moderation and security fixes; private owner desk at a secret path; Vercel ignore step against the deploy limit; draws on the owner's schedule with the pre-commit/void lock; launch post and succession letter drafts; trial list suggested; Site check workflow.

**12 Dec (to 09:50 UTC):** end-to-end draw on the test record (Triple Flag); 40-F/20-F reader and IFRS names (protocol 2.1); data-gap fixes (2.2); failed_steps schema 1.4 and quote guards (2.3); calibration save race fixed; IBM name mismatch fixed; desk 404 diagnosis (`ADMIN_PATH` format) and forgiving path; password-only sign-in with race-safe 3-try lock; owner set all Vercel variables; desk reworked (tiles, cards, plain English, Log out, centred sign-in); folding everywhere; Ask the AI card with save targets and safeguards; first-AI-verdict-stands rule, temperature 0, ask logs with full signatures, `drafted_with_ai`; stacked decision form with Rewrite with AI; re-run rules (`rerun_reason`, `supersedes`, never overwrite cited packs); trial and hold-outs agreed; NioCorp decided by the owner; second-AI review (2.4) and the consensus rule (built, under review); desk notes foldable with Copy; reviewer's fixes for the consensus rule pushed (`f4c4d5a`, re-check pending).

---

## 24. Gotchas and lessons learned

- **Vercel Hobby** deploys only commits authored by the owner identity, and allows ~100 deploys a day. Batch commits; prefer one push of many commits. "Canceled by Ignored Build Step" is normal for data-only commits.
- **Check the live site from GitHub** (Site check workflow), not from local screenshots; the container can't reach vercel.app. Tell the owner to hard-refresh (Ctrl+Shift+R) after a deploy.
- **Tiingo** ~50 requests an hour: calibration parts one at a time, an hour apart; jobs cap at 45.
- **Gemini free quota** can be exhausted for a whole day; it resets at 08:00 UTC. OpenRouter free models are slower and weaker; quality differences show up in calibration.
- **`ADMIN_PATH`** must be 24+ chars of letters, digits, `-`, `_`. Characters like `?`, `#`, `%` never reach the server as part of the path.
- **YouTube** blocks downloads with a bot check, from the container and Actions alike. Don't work around it.
- **sec.gov, Nasdaq Trader, drand, Finnhub, Tiingo** are blocked from the Claude container; run data work on Actions.
- Workflow inputs go through `env:`, never pasted into shell scripts.
- Any edit to `evidence.py`, `backfill.py`, `research.py`, `review.py`, `tools/style.py` or `PROTOCOL.md` invalidates calibration; batch them.
- Never tune a rule to make a calibration case pass. Separate bugs (fix freely) from rule changes (cited source or labelled owner/TRI rule, changelog row, owner decision where it's theirs).
- Never record an owner decision, go live, reset, or mark lists as agreed on the owner's behalf. Auto mode blocks this anyway; use a decision card.
- Foreign filers (40-F/20-F) need their own section mapping; streamers' capex uses custom tags (data gaps, not losses).
- Desk text, site text and errors follow the house voice too (no "please", no "you").

---

## 25. Keeping this document current

- Refresh log: full version 12 Dec 09:55 UTC (`f4c4d5a`); §0 update 12 Dec 15:40 UTC (`1ec8a6c`), merged with the builder's own notes (§13.5, §17, §18, §20).

- Owner rule (12 Dec): this document must always be complete and current, so work can resume next week exactly where it stopped. It was asked for "at 90% of weekly usage", which Claude can't see, so it is refreshed whenever major work lands.
- Update both copies: `docs/HANDOVER.md` in the repo and `tri/HANDOVER.md` in project files.
- On each refresh: update the snapshot line, §1, §10 (record contents), §15 (calibration), §20 (new decisions), §21–§23. Keep commits few (Vercel's deploy limit); fold the refresh into a batched commit where possible.
- Never include secret values.
