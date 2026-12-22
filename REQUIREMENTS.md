# The Random Investor: requirements

Version 1.1, 22 December 2026 (checked ID by ID against the site and the code; the result is in TODO.md). This file says what the site and its machinery must do. Each requirement has an ID and an acceptance check ("Done when"). TODO.md is built from this file, and the reviewer checks each commit against it. If the two disagree, this file wins until the owner says otherwise. When the owner changes a decision, this file changes first.

Sources: the owner's decisions of 9–11 December 2026 (project notes), research/PROTOCOL.md (now version 3.2), the approved v2 look, and the owner's bug list (B1–B4).

---

## 0. What the experiment is

- Chance picks one U.S.-listed stock at a time.
- The **Random Portfolio** buys every pick: a $1,000 position each time, paid from its Cash first, with fresh virtual money only for what Cash can't cover (owner, 18 Dec).
- The **Warren–Charlie (W–C) Portfolio** buys a pick only if it passes all seven of Buffett and Munger's tests.
- Both run for as long as the owner lives and can maintain them, and the record is kept public and unaltered.
- The question it answers: does judgment beat chance, after real costs, over a lifetime?

## P. Principles (apply everywhere)

| ID | Principle | Done when |
|---|---|---|
| P1 | **Pass or Fail are the only outcomes** for a W–C decision. No Watch, Maybe, Hold-worthy or scores. | No other outcome exists in the site copy, the ledger schema, the owner desk, the AI schema or the stats. |
| P2 | **Owner voice.** Site copy is first person as the owner ("I ...") or third person. It never addresses the visitor ("you") and never narrates the UI. Accessibility labels may describe controls. | A text scan of the pages finds no "you/your" or instructions to the visitor in visible copy. |
| P3 | **Attribution.** Everything about the W–C Portfolio is *their* (Buffett and Munger's) rules and tests, never "my rules". The experiment's own mechanics sit in a separate "Experiment bookkeeping" card. Rules the owner added (such as the yearly random draw) are labelled as the owner's. | The Rules card shows E/R/X rules as theirs, the RW rules as random-walk theory, the yearly draw as the owner's rule, and bookkeeping in its own card. |
| P4 | **House style.** Witty, plain and to the point, like the Berkshire letters. No hype words. No invented quotes: every quotation is real and sourced. | `tools/style.py` passes in every build, and each quote has a source (letter year or talk). |
| P5 | **Point in time.** A decision uses only what was public before the decision date. Figures are the latest values filed on or before the date, restated where the company restated them (owner, 11 Dec); a restatement filed after the date is never used. | Evidence packs take only filings filed on or before the date. Unit tests cover this. |
| P6 | **Numbers by script, judgment by reader.** The AI never computes figures. Missing evidence is a Fail. | Evidence pack figures come from code. The verdict schema rejects made-up numbers. A missing figure counts as a Fail. |
| P7 | **Blinded research.** The pack the model sees has the name, tickers, brands and price removed. | `research.blind()` leaves no leaks for the test companies. A unit test covers this. |
| P8 | **The owner decides, and the owner's decision is final** (owner, 11 Dec 2026). An AI verdict is advice. A W–C buy waits for the owner's decision. An override needs a written reason. Both the AI verdict and the owner's decision are kept and shown side by side: per test, AI call and owner call; the AI's reasoning per test and its overall commentary (each run, with the model that actually answered); the owner's commentary and optional note per test. A flag shows the case: Agreed with the AI, Same verdict with different tests, Overrode the AI, Awaiting my decision (or My call, no AI verdict). | The ledger refuses a W–C buy without `owner_decision`, an override with a reason under 20 characters, a decision marked "accepts AI" that differs from the verdict it answers, and a Pass with a failed test. The flag is computed by the build, never typed. |
| P9 | **Test record until the owner says go live.** The ledger stays a resettable test record (`events/staging/`) until the owner gives the word. After Go live it is permanent and append-only. | Mode is `staging` until the Go live workflow runs with "GO LIVE" typed by the owner. Reset needs "RESET". |
| P10 | **Personal use, free tiers.** No paid service is needed. API keys live only in GitHub or Vercel secrets, never in code or the browser. | A secret scan of the repo and the site bundle finds no keys. |
| P11 | **Approved look.** See F1. No seasonal themes. | Screens match F1. |

---

## F. Site frontend

### F1. Look and layout (all pages)

| ID | Requirement | Done when |
|---|---|---|
| F1.1 | **Look:** 4K (3840×2160) beach-sunset illustrated art for every page, Lora (headings) and Lato (text), palm logo, deep sea-green and sand palette, translucent "glass" panels. | All pages use these. Verify, owner desk and tribute share the top bar and art. |
| F1.2 | **Fill any screen, no page scroll.** Every page (all tabs, plus Verify, Tribute and the owner desk) fills the viewport on desktop, laptop, ultrawide, tablet and phone, portrait or landscape. Long content scrolls only inside its panel. Art uses cover. Panels reach the bottom of the screen with no large empty band. | No clipped text and no page scrollbar at 3840×2160, 2560×1080, 2037×760 and 1366×657 (the owner's screens, B1), 1920×1080, 1600×900, 1280×720, 1024×1366, 768×1024, 844×390, 390×844 and 360×640 (check script). |
| F1.3 | **Top bar:** palm logo and name; test-run badge under the name while in staging; tabs (The Experiment, Calendar, Portfolios, Discussion, Companies); "A Lifelong Experiment" button; a compact control dock. | It shows on every size. On phones the tabs scroll sideways and nothing overlaps. |
| F1.4 | **Dock:** view button (background only), panel opacity slider, scroll up and down. | Each control works by mouse, touch and keyboard (B2, B4). |
| F1.5 | **View mode:** hides every panel layer (tab panels, the Experiment sheet, an expanded panel). It exits with the eye button, V, Esc, a click or tap on the art, a tab change or the slider. It is never restored on page load. | Cycle tests pass on desktop, tablet and phone (B4). |
| F1.6 | **Opacity slider:** changes the opacity of every panel layer (glass cards, sheet, expanded panel, hero strip). It is remembered between visits. | The computed background changes on each layer. |
| F1.7 | **Expand-to-focus:** every scrolling panel has an expand button (F to toggle, Esc to close) that opens it near full screen. | It works on each tab. Headings are not covered. |
| F1.8 | **Keyboard and screen reader:** visible focus, tabs reachable by arrow keys, labelled controls, scroll areas focusable, readable contrast over the art. | The keyboard pass and labels check pass. |
| F1.9 | **Footer tribute line** on every page. | Present. |

### F2. The Experiment (home)

| ID | Requirement | Done when |
|---|---|---|
| F2.1 | Hero: eyebrow "A lifetime experiment in investing", title, the two-line motto, the owner's paragraph, a "Read the Experiment" button. | Hero and strip fit with nothing clipped (B1). |
| F2.2 | Four-pillar strip: A Lifelong Experiment, Two Portfolios, A Disciplined Process, A Permanent Record. | Visible on landscape. In portrait it moves into the sheet. |
| F2.3 | "Read the Experiment" sheet: how it works, the seven tests, the two outcomes, the rules, a quote section. It opens at the top, scrolls inside, and closes with the × button or Esc. | Open and close cycles work (B4). |

### F3. Calendar

| ID | Requirement | Done when |
|---|---|---|
| F3.1 | A month grid from the first day on the record to the end of next year. Days with a pick show the ticker and its Pass/Fail colour. Weekends are marked. There is a Today button and a date picker. | The range is correct. A click selects a day. |
| F3.2 | Day panel: what was recorded that day, the month's picks, and the latest entries in the ledger. Empty states are written in the owner's voice. | Empty and sample data both read well. |

### F4. Portfolios

| ID | Requirement | Done when |
|---|---|---|
| F4.1 | A toggle shows one portfolio at a time: Random or W–C. | Works, and its state is shown. |
| F4.2 | Performance: value, total return, the S&P 500 (SPY) with the same dollars and dates, the difference, the equal-weight S&P (RSP), positions, Cash, maximum drawdown, and a chart with a hover tooltip. | Figures match `site/data` outputs. |
| F4.3 | Holdings table with Cash as its own line; closed positions; downloads (CSV/JSON). | Totals reconcile to the value shown. |
| F4.4 | Rules card: W–C entry E1–E3, reviews R1–R4, exits X1–X4, "not reasons to sell"; Random RW1–RW4; Experiment bookkeeping; "What can't be made fully objective". The text matches the code (seeds, dates, costs). | A text-to-code check passes. |
| F4.5 | Live prices: "Live, as of", "Market closed" or "Delayed", with a fallback to the last close. Live prices never enter the ledger. | During market hours the shown prices are never more than 15 minutes old (refreshed while the page is open), and the page falls back to the last close when `/api/live` fails. |
| F4.6 | "Pick Today's Random Company" lives only on Portfolios. It re-runs a draw in the browser for checking. It never writes to the record. | Present only there. |
| F4.7 | Judgment-vs-Chance headline (W–C return minus Random, same dates). | Shown. |
| F4.8 | Followers: RSS feed of every entry and exit; optional email alert after each draw and exit (newsletter account, owner approves the wording). | The feed validates; the email step runs when its key is set. |

### F5. Discussion

| ID | Requirement | Done when |
|---|---|---|
| F5.1 | One moderated thread per company, self-hosted, with an AI moderator (owner, 11 Dec; Giscus dropped). House rules in the owner's voice; the box closes itself if the service is off. | A clean comment appears, and a link, crude or nonsense one doesn't. |

### F6. Companies (archive)

| ID | Requirement | Done when |
|---|---|---|
| F6.1 | Record: year groups that load when opened, search (name, old tickers, sector), Pass/Fail and status/portfolio filters, timeline slider (hidden when there are fewer than 2 months), a permalink per company, and a company dialog with its full history. | Tested with 3,000 companies on a phone. |
| F6.2 | Pass/Fail numbers by test and sector; AI agreement; counts per AI-and-me flag; the list of every decision that differs from the AI (overall or a test) with reason and commentary; "the ones that got away". The archive filters by flag and every row shows it. | Matches the ledger. |
| F6.3 | Mistakes (post-mortems) and Letters (annual letters, drafts marked). | Shown, with empty states. |

### F7. Other pages

| ID | Requirement | Done when |
|---|---|---|
| F7.1 | **Verify:** check the chain in the browser, list the timestamp proofs, re-run the draws and random reviews. **Archives:** every monthly full-site copy is listed with its hash and can be downloaded by anyone as a standalone offline copy. | Works on the live record; an archive downloads and opens offline. |
| F7.2 | **Tribute:** art background, a poster that loads the owner's video (self-hosted `media/tribute.mp4` when present, otherwise the YouTube embed), and a Back button at the top right. | Plays. Back works. No visible YouTube text or link on the page (the owner asked for that line to go). |
| F7.3 | **Owner desk (secret address, password, not indexed; every other address, `/admin` included, is a plain 404):** pending AI verdicts with Accept/Override per test, the AI's reasoning and commentary, a note box per test and a commentary box, a live preview of the flag, a written reason, recording a W–C review, and a box for a pasted chatbot verdict (checked against protocol section 4; Test 7 from the script pack). A decision records `decided_at`; the W–C buy uses the first close after the later of that time and the time the entry reached the repo (half days close at 13:00 ET). It holds no keys: it saves into `inbox/` through GitHub. | An entry made here passes the inbox workflow. |

---

## B. Backend (jobs, workflows, engine, build)

| ID | Requirement | Done when |
|---|---|---|
| B1 | **Ledger:** JSONL events with `seq`, `prev` and `hash` (SHA-256), schema v1 for every event type, append-only. `tri.py verify` checks the chain and the rules. | Unit tests pass. Tampering is detected. |
| B2 | **Rule enforcement in the ledger:** P1, P8; W–C exits only X1–X4; price is never a reason to exit. | Unit tests pass. |
| B3 | **Engine:** replays events into both portfolios with every approved mechanic (M1–M10 below). | The Mechanics tests pass, and values reconcile. |
| B3a | **Auto rebuild and deploy on every ledger change** (owner, 9 Dec): any commit that adds an event (job, inbox or owner desk) rebuilds `site/data` and deploys within minutes, with no manual step. | An event added on the test record appears on the live site after the next deploy, which the GitHub commit status confirms. |
| B4 | **Build:** `tri.py build` writes `site/data/*` (site.json, CSVs, ledger copy, proofs), the RSS feed and the style check. A failed check deploys nothing. | The build workflow is green before a Vercel deploy. |
| B5 | **Inbox:** owner entries from `/admin` or `tri.py add` are validated, appended and built. | An invalid entry is refused with a reason. |
| B6 | **Schedules:** weekly (Monday draw with its own live list, only if none in 7 days), daily (five passes a night after the close: prices, random reviews, EDGAR, deadlines, alerts), live prices on request (kept 10 minutes), monthly archive, yearly calibration and seal. One ledger writer at a time (concurrency group). | Dry runs of each are green, with logs read. |
| B7 | **Research flow:** a 30-day research window opens at each draw (alerts at 7 days left and at close). Two equal paths, both using the same protocol and schema: (a) the automated job, or (b) the owner pastes the blinded pack into any chatbot and checks the JSON on the owner desk. The research job builds the pack, gets 3 runs on 2 or more free models, and records the AI verdict (advice only) and memo on the latest log through a short single-writer job. The owner Accepts or Overrides on the desk. The W–C buy happens at the close on the decision day, with Test 7 re-run. | An end-to-end dry run on the test record passes. |
| B8 | **Models:** chosen automatically. The best Gemini free model first, then OpenRouter free models with 100k+ context. A change of model triggers calibration (protocol 4b). | `models.py` picks the model and logs it. |
| B9 | **Alerts:** a research window with 7 days left, or closed; a workflow failure; a missed run. | An issue is opened. |
| B10 | **Commits** by the Orbis-Cap identity (Vercel Hobby). Vercel skips a deploy when nothing but `site/data` or the feed changed since its last successful deploy (`tools/vercel_ignore.sh`, compared with VERCEL_GIT_PREVIOUS_SHA, not HEAD^), because its own build makes the same files; if `tri.py build` fails on Vercel the deploy stops rather than serving stale data; this keeps under the Hobby plan's daily deploy limit. | Deploys succeed; a "Build site from ledger" commit shows as skipped, not rate limited. |

### Portfolio mechanics (approved 9 Dec)

| ID | Mechanic |
|---|---|
| M1 | Each pick is a $1,000 position, paid from the portfolio's Cash first; fresh money covers only the shortfall, and the benchmarks get exactly that fresh money the same day (owner, 18 Dec). Fractional shares are allowed. A company drawn again gets a new $1,000 Random lot. In W–C, a company already held is treated as a review of the holding, with no new money. A company not held gets a fresh entry review (approved 9 Dec). |
| M2 | One buy rule (owner, 18 Dec): the first U.S. close after the pick or decision is known (before the close: that day; after it, weekends, holidays: the next trading day). Random from the drand round's publication; W–C from the recorded Pass, after Test 7 is re-run at that price. Never the open. |
| M3 | Random exits: a yearly review from each holding's first buy. It falls on the first trading day on or after the anniversary and is never skipped. An unweighted drand draw decides Hold or Sell (odd last hex digit = Sell). It ignores size, gain or loss, count and W–C. |
| M4 | W–C reviews after each 10-K and each material 8-K, with a 10-Q scan. Exits only under X1–X4. A top-up from Cash at a Hold review when all tests pass and Test 7 passes, largest margin of safety first, up to the whole Cash balance. |
| M5 | Cash is a visible line. Sale proceeds and dividends go to Cash in both portfolios, and wait there until the next pick or top-up spends them; nothing is reinvested automatically. A dividend counts from its ex-dividend date, for the shares held at the close before it. One found late is added as a new dated `correction` entry (`adds: dividend`) and paid on that entry's date; earlier entries and values stay as they were. Cash earns the 3-month T-bill rate (FRED DTB3). |
| M6 | Costs: $0 commission; half-spread by company size (0.02%, 0.05%, 0.15%, 0.50%); the SEC Section 31 fee and the FINRA trading activity fee on sales. Taxes are zero. |
| M7 | Corporate events (both portfolios): a cash takeover closes at the deal price with no market fees; a stock merger rolls into the acquirer and keeps the old review date; a cash-and-stock deal sends the cash part to Cash (no market fees) and splits the cost by value at the acquirer's close (`cash_per_share`, `new_price`); shares received for a company already held join it and keep that holding's date; a spin-off is held separately, takes the issuer's published cost share (Form 8937, `cost_share`) and counts its yearly review from the parent's entry; delisting at the last trade; bankruptcy at zero if the shares are cancelled. A holding sold and bought again starts a fresh date. EDGAR filings and a week without prices open "check" issues; the owner records the event on the desk. |
| M8 | Benchmarks: the same dollars on the same dates into SPY and RSP (dividends included from the ex-dividend date, never sold; one found late is added on the next new day). A closed position keeps its comparison up to its close date. |
| M9 | Splits adjust shares. Raw closes are stored, and split events come from the price feed. One found late is added as a new dated `correction` entry (`adds: split`, `ratio`, `ex_date`) and counts from its ex-date, so values since then are recomputed; earlier entries stay as they were. |
| M10 | Live prices are display only, never in the ledger or the archives. |

---

## D. Data pipeline and storage

| ID | Requirement | Done when |
|---|---|---|
| D1 | **Universe, live (owner, 12 Dec):** the list of stocks is fetched LIVE when a draw is asked for, from Nasdaq Trader's symbol directory (Finnhub only if it fails, stated in the record), with the same filters (common stocks; no ETFs, warrants, test issues; ADRs by setting), sorted by symbol, saved, hashed in a `universe` event (sources' hashes and file times kept; originals in release draw-sources) and pushed with the request, before the random number exists. No list, no request; an old list is never used instead. | A fetch failure makes no request; the request names the list's hash; the Actions dry run (weekly step=check) shows the count and a verified drand signature. |
| D2 | **Draw (owner, 11-12 Dec):** whenever the owner has time, at most one a day, at least one a week (Monday fallback). A `draw_request` naming a drand round about 5 minutes ahead, and the live list's hash, is pushed to the record first, and GitHub's server-side push log must show it landed before that round, else a public `draw_void`; drand's BLS signature is checked before use and kept; the draw is seeded by that round, the list hash and the date. The index is digest mod N. Id = SEC CIK. One draw a day at most. Anyone can re-run it on the verify page. The draw view shows the list's count and every stock as a dot, narrowing to the pick (owner, 12 Dec). | Reproducible. A duplicate dispatch does nothing. A changed list file stops the draw. |
| D3 | **Prices:** Tiingo closes, dividends and splits; SPY and RSP total-return levels built from raw closes and dividends; the last 14 days are read again for late dividends and splits; T-bill from FRED. Each run stays within the free plan (42 requests a run): tonight's close for every holding in one request per 100, then companies with a day missing, pending buys first, and fills every missing day. Backup sources step in when Tiingo has nothing, each checked against a second one, and every holding's whole price history is rechecked after an event and every 90 days. | A day with more holdings than the budget still completes over the nightly passes. |
| D4 | **Filings:** SEC EDGAR via the official APIs with a contact header and rate limit. Point-in-time company facts, filing text sections, and older 10-K tables (filing reader) where XBRL is missing. | Evidence check workflow output. |
| D5 | **Test record:** `events/staging/` while mode = staging. The Reset workflow (type RESET) clears it. | The unit test passes. |
| D6 | **Go live:** the workflow (type GO LIVE) drops the test record, starts `events/YYYY.jsonl` and builds (the first draw fetches its own live list). After that: append-only, with every change timestamped. Test-run proofs move to `proofs/test-run/`, and the jobs' sent/seen state resets. The build refuses any push (all commits since the last one) that changes or deletes a line of a permanent log file (yearly files and their parts). | Rehearsed on a copy (11 Dec: wrong phrase refused, GO LIVE worked, chain ok, second run refused, Reset refused once live, an edited line caught). |
| D7 | **Permanent storage** (after Go live): hash chain; an OpenTimestamps proof of the newest entry's hash (which vouches for every earlier entry) nightly, weekly and after each owner entry, upgraded once Bitcoin confirms (`tools/stamp.py`; rehearsed on Actions 11 Dec); yearly seal on 1 January; a monthly full-site offline archive with a manifest and hash, uploaded to GitHub Releases and kept on the site itself (owner, 18 Dec: GitHub only; GitLab, Internet Archive and Codeberg dropped); an `archive` event per copy. | Proofs verify, and archives are listed on the verify page. |
| D8 | **Caches and backups:** price files are in the repo; research caches are kept in Actions caches and can be rebuilt from the providers. | Deleting a cache only slows a run. |
| D9 | **Record that lasts and scales (owner, 12 Dec):** one file per year, and a year past 25 MB carries on in parts (`YYYY-p002.jsonl` …); entries never go into an earlier file than the newest; files pinned by entries carry `file_sha256` and `tri.py verify` checks them (a warning on the test record); `events/FORMAT.md` describes the format and a standard-library check, and travels with the site and every monthly copy (which also holds research files and proofs). A public viewer (`ledger.html`) lists every entry with every field, search and filters by kind, company and year, links per entry, a chain check file by file, and per-file downloads; it loads one file at a time. Reset stays until GO LIVE. | Tests for parts, order, year head and attachments pass; the viewer works on desktop and phone. |

---

## A. Data analysis and validation (last)

| ID | Requirement | Done when |
|---|---|---|
| A1 | Evidence pack follows the current protocol: figures as restated by the judging date; peer rule 1b (SIC and revenue band, widening); Tests 2–6 script figures; Test 7 as written (with the own-history fallback under 1c); text sections; fact flags (8-K 4.02, 9A, going concern). | The evidence check for the calibration companies shows complete packs. |
| A2 | Filing reader: a year counts only if XBRL agrees, or if two tables (two filings, or the statements and the five-year table) agree. Otherwise it is missing. | Unit tests pass. Notes are printed. |
| A3 | Calibration: 12 agreed cases. Results per case, models used, and the drift rule. A model or protocol change is refused if calibration fails. | A full run is reported to the owner. |
| A4 | SimFin (free) as a cross-check only: it flags disagreements with the SEC reader and is never stored in the ledger (restated figures). Its share prices are separate: with SimFin's agreement they can back up past closes and dividends (docs/BACKEND.md). | A cross-check report is made per pack. |
| A5 | Trial on 10 past companies the owner knows well, before go live. | The owner has reviewed the memos. |

---

## O. Owner-only steps
- The tribute .mp4.
- Succession letter and successor.
- Launch post.
- Optional custom domain.
- ✓ Branch protection on `main` (done 18 Dec).
- The final word to Go live.
