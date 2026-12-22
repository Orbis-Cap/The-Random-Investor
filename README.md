# The Random Investor (TRI)

A public, lifelong experiment. Chance picks one U.S.-listed company at a time.
The **Random Portfolio** buys every pick. The **Warren–Charlie Portfolio** buys only
companies that pass Buffett and Munger's seven tests. Outcomes are Pass or Fail, nothing else.

Static site (no database), rebuilt from an append-only, hash-chained event log on every change.

```
events/           the record: YYYY.jsonl (real) and sample.jsonl (fictional demo); append-only
config/params.json  stake, fees, spread tiers (changed only by a config_change event)
data/             price, T-bill and universe files written by the jobs (data/sample = demo)
tools/tri.py      verify | add | build | inbox     (Python standard library only)
tools/engine.py   the portfolio engine (cash, fees, dividends, T-bills, top-ups, corporate events)
jobs/             scheduled jobs: draw, prices, random_review, edgar, deadlines, research, watchdog …
docs/BACKEND.md   how the backend fits together, what happens when something fails, and how to change it safely
research/         PROTOCOL.md and every AI memo, kept forever
site/             what Vercel serves: index.html, css/, js/, img/, data/ (built)
api/              Vercel functions: live.js (quotes), comments.js (comments + AI moderation), admin.js (signed-in owner desk)
private/          admin.html, sent only to the signed-in owner by api/admin.js
comments/         approved comments (JSON lines) and held/ for the owner
.github/workflows build, tests, weekly, daily, research, archive, watchdog …
```

The committed `site/data` can lag behind the record: the build job commits it only when the record
changes, because Vercel rebuilds it on every deploy (and every commit to main costs one of Vercel's
about 100 daily deploys).

Until the first real event exists, the site shows the fictional sample, clearly labelled.

## Test run, then Go live

Until the site is declared final, the record is a **test run** (`config/mode.json` says `staging`):
entries go to `events/staging/`, the site shows a "Test run" badge, and there are no Bitcoin
timestamps, archives or emails. Every job, including the draw, runs normally against the test record.

- **Reset the test record:** GitHub → Actions → *Reset the test record* → Run workflow → type `RESET`.
- **Go live:** GitHub → Actions → *Go live* → Run workflow → type `GO LIVE`. The test record is removed,
  the permanent record starts with a timestamped genesis entry and a fresh universe, and from then on
  it is append-only. Go live can't be undone, and the live record can't be reset.

## Run it locally

```
python3 tools/tri.py verify --sample
python3 tools/tri.py build          # writes site/data/
python3 -m http.server -d site 8000 # or just open site/index.html (works offline too)
pip install pytest && python3 -m pytest -q tests
```

## Put it online (GitHub + Vercel + your domain)

1. **GitHub.** Create an empty repository, then push this folder:
   `git init && git add -A && git commit -m "TRI v3" && git branch -M main && git remote add origin https://github.com/YOU/REPO.git && git push -u origin main`
2. **Vercel.** vercel.com → Add New → Project → import the repository. Leave the settings
   as they are: `vercel.json` already sets the output folder (`site`) and the build.
   Framework preset: Other. Deploy.
3. **Domain.** Vercel project → Settings → Domains → add `yourdomain.com` (and `www`).
   At your registrar, set the DNS records Vercel shows (an A record for the apex and a
   CNAME for `www`, or switch nameservers to Vercel). HTTPS is automatic.
4. **Secrets.** GitHub repo → Settings → Secrets and variables → Actions:
   - `SEC_CONTACT` – an email for the SEC's User-Agent rule (required by SEC fair access)
   - `TIINGO_API_KEY` – Tiingo (free; the old name `PRICE_API_KEY` still works) for closes, dividends, splits
   - `FINNHUB_API_KEY` – Finnhub (free) for company profiles
   - `GEMINI_API_KEY` (free tier) and optionally `OPENROUTER_API_KEY`, `ANTHROPIC_API_KEY`
   - optional: `GITLAB_TOKEN` + variable `GITLAB_PROJECT` (e.g. `name/the-random-investor`) for the second archive copy on GitLab.com
   - `OPENROUTER_API_KEY` (free) so OpenRouter's free models step in when Gemini is busy
   - Models are chosen automatically: each run lists Gemini's and OpenRouter's free models and uses the most capable ones first (Gemini, then OpenRouter). The choice is saved in `research/models-in-use.json`, every verdict records the model that answered, and calibration re-runs by itself when the best model changes. To force a model, set variable `TRI_MODELS` to `pin:gemini:MODEL` (any other value is ignored).
   Vercel project → Settings → Environment Variables: `TIINGO_API_KEY` (live prices for every holding) and `FINNHUB_API_KEY` (a backup). More backups, all optional and with the same names in GitHub: `ALPACA_KEY_ID`, `ALPACA_SECRET_KEY`, `MASSIVE_API_KEY`, `TWELVE_DATA_API_KEY`; in GitHub only: `SIMFIN_API_KEY`, `FMP_API_KEY`, `ALPHAVANTAGE_API_KEY` (docs/BACKEND.md, Price sources).
   Keys never go in the code or the browser.
5. Set `site/config.js` → `repo: "YOU/REPO"` so the owner desk can save entries in one click.
6. Settings → Actions → General → Workflow permissions: **Read and write**.

Every push to `main` runs *Verify and build*, which commits the built `site/data`; Vercel
deploys each commit, so the live site updates by itself. The free Vercel plan only deploys
commits by the account owner, so the jobs commit under the owner's GitHub identity
(`Orbis-Cap` noreply address); if the owner account ever changes, update the `git config`
lines in `.github/workflows/`. Bot pushes carry `[skip ci]` so they don't loop.

## How the record runs

| When | Job | What it writes |
|---|---|---|
| With every draw | universe | the live list of eligible common stocks, fetched when the draw is asked for + `universe` event |
| Whenever the owner asks (desk "Draw now" or Weekly step=draw); Monday 14:15 UTC only if no draw in 7 days | draw | `draw_request` (a drand round ~5 min ahead, pushed first; voided in public if GitHub's push log shows it landed after the round), then the `draw` seeded by that round; CIK is the permanent id; at most one a day |
| Weekdays 21:45 UTC, then four more passes to 01:59 | daily | closes, dividends, splits, T-bill; Random `buy` at the first close after the draw; yearly `random_review`; EDGAR issues for reviews |
| On demand | research | evidence pack (script) → 3 AI runs on 2+ models → `ai_verdict` through `inbox/` and one record job |
| Owner | owner desk | `owner_decision` (accept or override with a written reason); the nightly daily job then makes the W–C `buy` at the first close after the decision; W–C `review` events; held comments |
| Monthly | archive | offline site zip + ledger zip (GitHub release; GitLab package and repo mirror when its token is set), yearly seal |
| Live | api/live.js | quotes for every held ticker (Tiingo, then the backups), cached 5 minutes, market hours only; display only, never in the ledger |

The page reloads its data every 15 minutes and polls live quotes every 10.

## Writing and checking

- **Annual letter:** `python3 tools/letter.py 2027` drafts `letters/2027.md` with every number filled in and gaps for my words. Remove `DRAFT` when done; it shows under Companies → Letters.
- **Mistakes:** every Warren–Charlie sale is listed under Companies → Mistakes until a post-mortem is added: `tri.py add post_mortem '{"id": "...", "lesson": "...", "text": "..."}'`.
- **House style:** `python3 tools/style.py` runs in every build: no hype, no filler, no talking to the visitor, one-liners under 20 words, quotes must be sourced, W–C rules are theirs.
- **Calibration:** `research/calibration/cases.json` holds 12 proposed cases. Once I agree the expected results (set `agreed_by_owner`), run the *Calibration* workflow whenever the model or protocol changes; a model goes live only if it passes the drift rule.
- **Email alerts for followers (ready, switched off on purpose):** nothing on the site mentions them, and nothing is sent until the key below exists and the record is live. To switch them on:
  1. The owner reads and approves the wording, which is in `line()` in `jobs/notify.py`.
  2. Open a free Buttondown account. In the public repo, add its API key as the Actions secret `BUTTONDOWN_API_KEY` and the site's address as the Actions variable `SITE_URL`.
  3. From then on, the daily and weekly jobs send one short email for new entries. Entries from before the switch are not sent.
  4. Only then add a link to Buttondown's sign-up page on the site, so visitors can join.

## Verify page

`/verify` lets anyone re-check the hash chain in their browser, download the ledger, CSVs and OpenTimestamps proofs, and see every monthly archive with its hash (the v2 single-file site is the first entry).

## Owner desk

There is no `/admin` and no link to the desk anywhere. Every path that matches no file goes to
`api/admin.js`, which answers with the site's own 404 page unless the path is the secret
`ADMIN_PATH`. There the owner signs in with a password alone (owner's choice). Three wrong tries in a row
lock sign-in for an hour; the count lives on the `comments` branch (`desk/lock.json`), so it holds across
Vercel's instances and cold starts. The desk
page (`private/admin.html`) is sent only after that. Saving writes a JSON entry into `inbox/` through
the GitHub API; the build workflow checks it, appends it to the chain, deletes the inbox file and
rebuilds. An entry that breaks a rule moves to `inbox/rejected/` with the reason, and an issue tells the owner. The same entry can be added with `tri.py add`.

Set up once in Vercel → Settings → Environment Variables (Production), then redeploy:

| Variable | What |
|---|---|
| `GITHUB_TOKEN` | fine-grained token, this repo only: Contents, Issues and Actions, read and write (Actions lets the desk's Draw now start the draw) |
| `ADMIN_PATH` | the secret address: 24+ letters, digits, `-` or `_` |
| `ADMIN_PASSWORD_HASH` | the desk password as a salted scrypt hash (`scrypt$N$r$p$salt$hash`), never the password itself |
| `GEMINI_API_KEY`, `OPENROUTER_API_KEY` | the comment moderator |

Change any of them in Vercel and redeploy; a new password signs every session out.

## Comments

`api/comments.js`: a free AI moderator reads every comment first (approve, hold for the owner,
or reject). Comments live on the `comments` branch, which Vercel never deploys (see
`comments/README.md`). Honeypot field, 4-second minimum, one a minute and ten a day per hashed
address across all threads, 300 a day in total.

## Integrity

- Each event carries `prev` and `hash` (SHA-256 of its canonical JSON). Editing any line breaks the chain; `tri.py verify` finds it.
- CI refuses any change to an existing line (append-only check). Mistakes are fixed with a `correction` event. A dividend or split
  found after its ex-date is added the same way, automatically, by `jobs/prices.py`.
- Each build stamps the log with OpenTimestamps (Bitcoin); proofs are kept in `proofs/`.
- Monthly archives and mirrors keep copies outside GitHub.

## Notes

- `site/` is the source for the page.
- Free-model names change; the automatic chooser follows them. `TRI_MODELS=pin:...` overrides it.
- Personal use: the free data tiers fit. If the site ever goes commercial, check each provider's terms first.
