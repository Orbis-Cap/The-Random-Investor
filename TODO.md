# TRI to-do list (rebuilt 11 Dec 2026, checked line by line 22 Dec 2026)

Requirements: [REQUIREMENTS.md](REQUIREMENTS.md) (IDs referenced below). Work order set by the owner on 11 Dec: **1. site frontend → 2. backend → 3. data pipeline and storage → 4. data analysis and validation.** Each section lists what is done (✓), what is being worked on now (▶) and what is still open (○). "Owner" marks the steps only the owner can take. The full earlier list, with its original numbers, is kept in the project's files as TODO-archive-2026-12-11.md; what was still open there is folded in below.

Standing rules, checked in every section:
- Pass or Fail are the only outcomes.
- The site speaks as the owner ("I"), never to the visitor.
- Anything about the Warren–Charlie Portfolio is "their (Buffett and Munger's) rules and tests". The experiment's own mechanics sit in the separate "Experiment bookkeeping" card.
- House style: witty, plain, no hype, no invented quotes.
- Figures are point in time: the latest values filed by the judging date, restated where restated (owner, 11 Dec). Research packs are blinded. Missing evidence counts as a Fail.
- The approved look stays: beach art, Lora and Lato, palm logo, four-pillar strip, no page scroll, panels fill the screen.
- The ledger stays a resettable test record until the owner says the site is finished (Go live needs the owner's word).

## Requirements check, 22 Dec 2026

All 75 numbered requirements, against the code on main, the site in a browser (a local copy of main) and spot checks of the live site. Updated the same day after the backend fixes (PR 90).

**Built and checked (66)**

| ID | Evidence |
|---|---|
| P1–P11 | Page scan finds no “you”, style check 0 problems, ledger and secret-scan tests pass, art and fonts seen on every page |
| F1.1–F1.9 | Every page opened at the 12 sizes in F1.2: no page scroll, nothing cut off (one fault found and fixed: the numbers table on company records). View, opacity, expand, keyboard and labels tried on desktop, tablet and phone |
| F2.1–F2.3, F3.1–F3.2 | Opened and clicked through; calendar keys, picker and month ends tried |
| F4.1–F4.4, F4.6, F4.7 | Figures match the build, the chain check passes in the browser, a draw replays to the same company |
| F5.1 | Self-hosted comments replaced Giscus (owner, 11 Dec); posting, replying and voting tried against a stand-in service, moderator tests pass |
| F6.1–F6.3, F7.1, F7.3 | Search, filters, slider, older years, checking page and record viewer tried; the owner recorded decisions from the desk on 12 and 18 Dec |
| B1–B5, B3a, B8–B10 | 225 Python tests and 6 Node test files pass; the false missed-run alert on Fridays is fixed; the build and deploy ran after every merge today |
| M1–M6, M8–M10 | Unit tests; a fee change now applies from its own date and leaves earlier sales alone; an independent recount matched to the cent on 18 Dec |
| D1–D6, D8, D9 | Draws, nightly runs, the filing reader and the Go live rehearsal all ran on Actions (rehearsal 19 Dec) |
| A1, A2, A4 | Unit tests, and the packs of the three researched companies |

**Built, with a gap or a step not yet seen for real (7)**

| ID | Evidence |
|---|---|
| F4.5 | Live quotes cover every holding once `PRICE_API_KEY` is set in Vercel (Tiingo). Without it, or when Tiingo is down, Finnhub covers 50 and the rest show the last close, with its date (`docs/BACKEND.md`) |
| F4.8 | RSS works. Email alerts are written but off until there is a newsletter key |
| F7.2 | The page and its YouTube player are built; the owner's own video file is awaited |
| B6 | The monthly copy is only rehearsed (first real run after Go live) and the yearly seal is only unit tested |
| B7 | Every researched company so far was a Fail, so a real Pass followed by a buy hasn't happened yet |
| M7 | Takeovers, mergers, spin-offs and delistings are unit tested only, as is the reminder to review a holding within 30 days of a stock merger |
| D7 | Stamping runs on the test record; permanent archives start at Go live |

**Not done (2)**

| ID | Evidence |
|---|---|
| A3 | Calibration has not passed: the last run (19 Dec, Visa) gave Fail where Pass was expected |
| A5 | The trial on 10 companies was agreed by the owner on 12 Dec and has not been run |

Protocol rule 10: the ledger does not refuse an owner override recorded after the 30-day research window. The owner decided on 22 Dec 2026 to leave that limit out.

## 1. Site frontend

Done
- ✓ Responsive layout that fills any screen with no page scroll (B1), compact dock in the top bar (B2), view mode, opacity slider, expand-to-focus.
- ✓ The view fix (B4): view mode hides every panel; Esc, a tap on the art or a tab change exits it; it is never restored on load.
- ✓ Tribute page with art, poster player and Back button (B3).
- ✓ Lists that scale (year groups, search, filters, timeline slider, permalinks), downloads, RSS, the Judgment-vs-Chance score, Pass/Fail numbers, mistakes, letters, live prices with a fallback to the last close.
- ✓ Audit of 11 Dec:
  - The site's text for the random review formula now matches the code (drand beacon, SEC number).
  - Calendar range: the calendar now starts on the first day of the record, instead of two years back and a hundred ahead.
  - Empty states are written in the owner's voice.
  - A hidden "Jump to" slider no longer shows.
  - Tab headings are readable over busy art.
  - The verify page and the owner desk now have the site's look, with the top bar and Back button.

  - Calendar day chips are readable and never clipped; tribute art is 4K.
  - Clipping check at 3840x2160, 2560x1440, 1920x1080, 2037x760, 1366x657, 1024x1366, 844x390 and 360x780: nothing clipped (the 360 px expand "overlap" is the heading's padding, not text).
  - Keyboard and labels: every control has a name; scrolling panels show a focus ring.
  - The owner desk has an "Ask the AI about a company" box: company, heading (a test, the full verdict, or anything else) and model dropdowns, a question box, Ask again and Rephrase, and "Save it to" (the verdict queue for full verdicts only, private notes on the comments branch, or a draft in the decision form). It sends only the blinded pack; a full verdict uses the protocol's own instruction unchanged. Pasting another chatbot's answer (the second research path) still works.

Now and open
- ✓ Check every tab again once the first test buy lands (reviewer, 18 Dec: mouse and layout at 9 sizes and both company dialogs after the 14 Dec buys; keyboard and touch unchanged since the last a11y pass).
- ✓ Site review of 22 Dec: every tab, dialog and page at 6 sizes, plus the empty day-one site; regression tests in tests/test_site_fixes_22dec.py.
- ✓ House-style pass over all copy (old 4.18): every label rewritten plainly in the owner's voice; tools/style.py reports 0 problems (11 Dec).
- ○ Tribute video file: the owner sends the .mp4 for `site/media/tribute.mp4`. The page plays it as soon as it exists.
- ✓ Comments: self-hosted with AI moderation (owner chose, 11 Dec; Giscus dropped). Stored on the `comments` branch, which Vercel never deploys.
- ✓ Owner desk: secret address + password; every other address is a plain 404 (owner, 11 Dec). Authenticator removed and a 3-try lock (1 hour) added (owner, 12 Dec).
- ✓ Vercel variables added by the owner (GITHUB_TOKEN, ADMIN_PATH, ADMIN_PASSWORD, GEMINI_API_KEY, OPENROUTER_API_KEY); comments and the desk work (18 Dec).

## 2. Backend (jobs, workflows, engine, build)

Done
- ✓ Hash-chained ledger, append-only check, `tri.py` (add, verify, build, inbox, reset-staging, go-live), private owner desk that saves to `inbox/`.
- ✓ Portfolio engine with every approved mechanic:
  - Cash, earning the T-bill rate.
  - Dividends paid to Cash on the ex-dividend date; late ones added as a dated correction.
  - Costs: spread tiers, the SEC fee and the FINRA fee.
  - Warren–Charlie top-ups from Cash, largest margin of safety first.
  - Takeovers, mergers, spin-offs, delistings and bankruptcies.
  - SPY and RSP benchmarks with dividends included, never sold.
  - All of these are unit tested.
- ✓ The ledger enforces the rules: a Warren–Charlie buy waits for `owner_decision`, an override needs a written reason, exits only under X1 to X4.
- ✓ AI verdict and owner decision side by side (owner, 11 Dec): the owner's decision is final; AI reasoning and commentary, owner commentary and per-test notes, and an agreement flag (agreed / same verdict, tests differ / overrode / awaiting) on the company record, owner desk, archive filter and Pass/Fail numbers. The AI's full reasoning loads per company from `site/data/research/`.
- ✓ Fixes from 11 Dec:
  - The yearly random review moves to the next trading day for a weekend, holiday, missed run or New Year, and is never skipped. Its date and beacon no longer depend on when the job runs.
  - A frozen universe file is never overwritten.
  - Only one draw can happen a day.
  - ✓ Draw timing (owner, 11 Dec): whenever the owner has time (desk Draw now), at least one a week (Monday fallback). Request pushed first naming a drand round 5 min ahead; voided in public if GitHub's push log shows it landed late. Tested end to end on 18 Dec (LCID: request, list hash, drand round, signature, draw).
  - Ledger context rules: a buy needs a draw; a Warren–Charlie buy needs a Pass decided on or after the latest draw; no second buy while held; a Pass is used once.
  - Owner decisions are stamped with `decided_at` (never earlier than when they arrived); the Warren–Charlie buy uses the first close after that, half days included, and re-runs Test 7 first.
  - Second-AI review (protocol 2.4, section 4d, owner 12 Dec): a different model questions every verdict, the researcher answers or corrects, up to 3 rounds; unsettled tests are marked disputed and the researcher's call stands; the exchange is kept in the research file, summarised on the company page and shown in full on the desk. Calibration runs the same review.
  - Research results go to `inbox/` and one "record" job writes them to the log (a GitHub App may not open pull requests that touch workflows). Chatbot verdicts go through the same checks.
  - All bot pushes use `tools/push.sh`: generated files take main's copy and are rebuilt; a clash in `events/` stops the push. One "ledger" lock covers daily, weekly, research record, reset and go-live.

Open
- ✓ Research dry run on the test record (11 Dec): the pack was built, 3 runs on 2 free models, the verdict (Fail) reached the log through the record job. Invented quotes are refused; defined project and partner names are blinded.
- ✓ Dry runs: draws, nightly runs (buys at the close on 14 and 21 Dec) and the archive rehearsal have all run on Actions.
- ○ Two weeks with no failed run (old 2.10): runs only began on 11 Dec, and the daily job failed on 18 and 19 Dec (a refused T-bill fetch, since fixed).
- ✓ The owner's decision on a test verdict, recorded from the desk (12 and 18 Dec).
- ○ A real Pass followed by a real Warren–Charlie buy: every researched company so far was a Fail, so that step has only run on test entries.
- ✓ EDGAR watch for both portfolios: 10-K, 10-Q and 8-K reviews; Form 25, Form 15, merger and tender filings and 8-K items 1.03, 3.01, 5.01 open a corporate event check; a week without prices opens an issue; the owner desk records the event.
- ✓ Watchdog: a workflow failure or a missed run opens an issue.

## 3. Data pipeline and storage

Done
- ✓ Universe from Nasdaq Trader, drand draw, Tiingo closes, dividends and splits, FRED T-bill, SPY and RSP levels.
- ✓ Tiingo budget: at most 45 requests a run, buys waiting for a close first; the daily job now runs five passes a night, so a growing number of holdings stays within the free plan.
- ✓ Test record (`events/staging/`), Reset workflow (type RESET), Go live workflow (type GO LIVE).

Open
- ✓ Permanent storage, switched on at Go live:
  - Hash chain plus a Bitcoin timestamp (OpenTimestamps) of the newest entry's hash, nightly, weekly and after each owner entry; pending proofs are completed once a block confirms. The verify page lists each proof and its status. Rehearsed on Actions on the test record (11 Dec).
  - Yearly seals (January archive run).
  - Monthly full-site archives to GitHub Releases. Rehearsal mode checked on 11 Dec: chain ok, checksums ok, the offline copy opens without a server.
  - Second archive host: dropped (owner, 18 Dec: GitHub only, plus the site's own copies; no GitLab).
- ✓ Go live rehearsal on a copy: wrong phrase refused, GO LIVE worked, chain ok, a second Go live and a Reset are refused once live, an edited line is caught.
- ✓ Price files live in the repo (and in every monthly archive); research caches sit in Actions caches and refill from the providers when missing.

- ✓ (18 Dec 2026, owner: "pls do this") Site data split by year: tools/tri.py split_years. The page never showed each
  company's daily closes, the benchmark's levels or the trade list, so those left site.json (the price files and trades
  CSVs keep them). From the year before last back, companies no longer held keep a short entry, and their full entries
  and the positions closed in those years go to site/data/years/YYYY.json/.js, loaded when that year's companies, its
  closed holdings or one of its company records are opened. tools/letter.py reads the yearly files too.
- ✓ Evidence pack 2.0: figures as restated by the judging date (owner switched from first reported, 11 Dec), peer rule, Test 7 as written, filing text, blinding.
- ✓ SEC filing reader for years before XBRL. Mastercard 2011 now has 10 years. A year counts only if two tables agree, or if XBRL agrees.
- ✓ Visa 2011: shares from 10-K EPS with the two-table rule (A2).
- ✓ VeriSign 2012: 9 years.
- ✓ SimFin cross-check: verification only (pack.audit, people only), never the record.
- ○ Calibration on all 12 cases: not passed yet. The last run (19 Dec, Visa) gave Fail where Pass was expected, and it needs repeating under protocol 3.2. Then: per-case results, the models that answered, the drift rule, hold-outs, Test 7 / Combs–Weschler case labels.
- ✓ Apple 2016-05-16 and its 2006 Item 4.02: settled by the owner's 5-year rule (11 Dec); a 2006 filing no longer counts in 2016.
- ◐ Trial on 10 past companies the owner knows well (old 3.18). A suggested list is in research/calibration/trial.json (Chubb, Domino's, Amazon, Kraft Heinz, Chevron, Nikola, Bed Bath & Beyond, Sears, SVB, Carvana); calibrate.yml set=trial runs it. The owner agreed the list on 12 Dec; it has not been run yet.

## Owner items (any time)
- The tribute .mp4 (owner: last of all).
- Succession letter and a named successor.
- Launch post.
- Optional custom domain.
- ✓ Source files reachable (18 Dec): draw sources are served by the site; the repo is public; company website documents stay in the private TRI-private repo (copyrighted), the record keeps their hashes, links and excerpts.
- ✓ Data licences: settled by the owner (18 Dec).
- Optional email alerts (a Buttondown key); the RSS feed already works.
- Final word to Go live.

## Portfolio mechanics

Every rule the portfolio engine (item 1.9) follows. All rules approved by the owner on 9 December 2026. Where the owner asked to follow Buffett, the rule copies Berkshire's own practice.

| Topic | Random Portfolio | Warren–Charlie Portfolio | Status |
| --- | --- | --- | --- |
| Entry size | $1,000 per draw, paid from Cash first, fractional shares | $1,000 per Pass, paid from Cash first, fractional shares | Approved (Cash first: owner, 18 Dec 2026) |
| Entry price | The first close after the draw is known (owner, 18 Dec: one fixed rule) | The first close after the Pass is recorded, with Test 7 re-run at that price | Approved |
| Same company drawn again | Adds another $1,000 lot, since chance decides everything | Treated as a review of the holding, no new money | Approved |
| Review and rebalancing frequency | Each holding's yearly anniversary review is its rebalancing, the same yearly rhythm as Warren–Charlie. The unweighted random Hold or Sell draw is the only action; Random never adds or trims by choice, so it stays chance-only | Per position, at every Warren–Charlie review: after each 10-K and material 8-K, with a 10-Q scan. No rebalancing to target weights, which Buffett and Munger never did | Approved (owner, 9 Dec 2026) |
| Adding to a position | Never by choice (only a repeat draw adds a lot) | At a review, if the holding still passes Tests 1 to 6 **and** passes Test 7 at that day's close, it may be topped up with up to the whole Cash balance, bought at that close, as Berkshire concentrated money in its best ideas with no fixed size. If several holdings qualify on the same day, the one with the largest margin of safety is funded first. Owner accepts or overrides as for any verdict. Basis: Berkshire kept buying Coca-Cola through 1988 and 1989 while it met their tests (1989 letter) | Approved (owner: follow Buffett, 9 Dec 2026) |
| Trimming or selling | Only the yearly random draw, or a corporate event (RW2 to RW4) | Only under exit rules X1 to X4. Never trimmed because it grew large or the price rose ("our favorite holding period is forever", 1988 letter). Berkshire has occasionally trimmed for other reasons, such as taxes; those reasons do not apply here | Approved |
| Cash position | Shown as its own line in holdings and totals. Holds proceeds from sales, takeovers, delistings and all dividends. Earns the 3-month U.S. Treasury bill rate, as Berkshire keeps its cash mostly in Treasury bills. Spent only on the next pick chance draws, which is paid from Cash first (owner, 18 Dec) | Shown as its own line. Holds proceeds from sales, takeovers, delistings and all dividends. Earns the 3-month Treasury bill rate, as Berkshire does. Spent on approved top-ups (above) and on the next Pass, which is paid from Cash first | Approved (owner: follow Buffett, 9 Dec 2026; Cash first, 18 Dec 2026) |
| Dividends | Credited to Cash on the ex-dividend date, for the shares held at the close before it (GIPS 2.B.3 and the S&P total return indices). Never automatically reinvested: Berkshire collects its holdings' dividends as cash | Same date and shares; deployed through approved top-ups and the next Pass | Approved (owner: accepted industry standard, 22 Dec 2026). Paid into Cash: owner, follow Buffett, 9 Dec 2026 |
| Late dividends | One that reaches the record after its ex-dividend date is added as a new, dated `correction` entry and paid into Cash on that entry's date, for the shares held before the ex-dividend date. Earlier entries and values are never changed, as S&P Dow Jones Indices does for dividend adjustments after the ex-date | Same, and the same for SPY and RSP: added on the next new day | Approved (owner: accepted industry standard, 22 Dec 2026) |
| Splits | Share count adjusted, no value change, no cost | Same | Approved |
| Late splits | One that reaches the record after its ex-date is added as a new, dated `correction` entry and counts from its ex-date, so values worked out since then on the wrong share count are put right (GIPS 1.A.20: material errors are corrected). Earlier entries are never changed | Same | Approved (owner, 22 Dec 2026) |
| Spin-offs | New holding, yearly review counted from the parent's entry date; it takes the issuer's published share of the parent's cost (Form 8937) | Held, judged at the next review, exit if it fails Tests 1 to 6 | Approved |
| Cash takeover | Closes at the deal price into Cash (RW2) | Same | Approved |
| Stock merger | Rolls into the acquirer at the deal ratio (RW3) | Rolls into the acquirer, reviewed within 30 days | Approved |
| Mixed cash and stock deal | Cash part to Cash, stock part rolls; cost split by value at the acquirer's close | Same | Approved |
| Delisting or bankruptcy | Last traded price into Cash, or zero if cancelled (RW4) | Same | Approved |
| Trading costs | Real-life nominal costs (table below) on every buy and sale | Same | Approved |
| Taxes | Assumed zero, stated on the site | Same | Approved |
| S&P 500 benchmark (SPY) | The same new money on the same dates, never sold, dividends reinvested at the ex-dividend date's close (the S&P total return method, and the same date the portfolios use), buy spread applied: the "S&P 500 with dividends included" yardstick Berkshire's own letters use | Same | Approved |
| Equal-weight benchmark (RSP) | Beside SPY, same treatment | Same | Approved |
| Live prices | Display only, never in the ledger | Same | Approved |

### Trading costs (real-life nominal, as of 9 December 2026)

| Cost | Applies to | Amount | Source |
| --- | --- | --- | --- |
| Commission | All trades | $0, as at typical U.S. online brokers | Industry norm |
| SEC Section 31 fee | Sales only | $20.60 per $1 million sold (rate for charge dates from 4 April 2026); the engine uses the rate in force on each trade date | [SEC fee rate advisory](https://www.sec.gov/rules-regulations/fee-rate-advisories/2026-2) |
| FINRA Trading Activity Fee | Sales only | $0.000195 per share, at most $9.79 per trade (2026 and 2027) | [FINRA fee schedule](https://www.finra.org/rules-guidance/rule-filings/sr-finra-2024-019/fee-adjustment-schedule) |
| Bid-ask spread and slippage (half-spread per trade) | All buys and sales | By company size at trade date: over $10 billion 0.02%; $2 to 10 billion 0.05%; $300 million to 2 billion 0.15%; under $300 million 0.50%; SPY and RSP 0.01% | Estimate of real-market costs; Buffett and Munger set no rule for this. Approved 9 Dec 2026 |
| Fund expenses | SPY, RSP | None added: their expense ratios are already in their prices | Fund prices |

Every cost is recorded on the trade event and shown on the company record and the Portfolios page, with total costs per portfolio. Benchmarks pay the buy spread on each purchase and no sale costs, since they are never sold.
- [ ] One-page record copies (reviewer, 12 Dec): once a monthly copy in site/archive passes a few MB, move older copies to releases on a publicly reachable host and keep only the latest one or two on the site, so the repo and the deploy don't grow by about 12 full records a year. Revisit together with the draw source files (data/universe/sources, about 150–250 KB of .gz per draw, so roughly 10 MB a year at one draw a week).
- [x] Public repo (reviewer, 18 Dec): company website documents go to the private TRI-private repo (branch web-sources), never the public repo or its artifacts (899ece0, 32bd8bc).
