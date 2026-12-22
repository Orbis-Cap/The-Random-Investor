# Backend guide

How the parts behind the site fit together, what happens when one of them fails, and how to change them safely.
The rules themselves are in `REQUIREMENTS.md` and `TODO.md`; the record's format is in `events/FORMAT.md`.

## The one idea

The record (`events/`) is the only source of truth. Everything else is worked out from it again on every build.

```
owner desk (api/admin.js) ──> inbox/*.json ──┐
draw, prices, reviews (jobs/) ───────────────┼──> tools/ledger.py ──> events/ ──> tools/engine.py ──> site/data/
AI verdicts (research.yml) ──> inbox/ ───────┘     (checks, writes)               (replays)          (tools/tri.py build)
```

- Only `ledger.append` and `ledger.append_many` write to the record. They refuse anything that would fail
  verification later, because one bad line in an append-only file can't be taken back.
- `engine.run` is a pure replay: same entries and prices, same result.
- `site/data/` is generated. Never edit it by hand.

## What runs when (UTC)

| Workflow | When | What it does |
|---|---|---|
| `daily.yml` | weekdays 21:45, then four more passes | desk entries still waiting, closes, dividends, splits, buys, yearly reviews, SEC filings, reminders |
| `weekly.yml` | Monday 14:15, or the desk's Draw now | one draw |
| `draw-sweep.yml` | every 15 minutes | restarts a draw whose request was left open |
| `build.yml` | every push to main | desk entries, verification, tests, build, Bitcoin stamp |
| `tests.yml` | every pull request | the same checks, before the merge |
| `research.yml` | started by a draw or by hand | the AI verdict |
| `archive.yml` | the 1st, 06:00 | the monthly copy, and a seal for each finished year that has none yet |
| `backup.yml` | Sunday 04:00, and right after Go live | a backup of both repositories (see Backups) |
| `crosscheck.yml` | Saturday 15:30 | every holding against a second price source |
| `watchdog.yml` | after each run, and four times a day | opens an issue for a failed, cancelled or missed run |

Every workflow that writes to the record is in the concurrency group `ledger` with `queue: max`, so they take turns
and none is dropped, and starts from `ref: main`, so it works on the record as it is when its turn comes.

## Late entries

`date` never goes backwards: it is the day something happened or, if a newer entry is already there, that entry's date. When something happened earlier (a close
that arrived a night late, a takeover typed in a week later), the entry also carries `counts_from`.

- Writing: `common.add` and the inbox call `ledger.place`, which sets both.
- Reading: `ledger.effective` puts the entry back on its real day. `engine.run` and `common.holdings` use that
  order, so arriving late gives exactly the result of arriving on time.
- Dividends and splits do it through `correction` entries (`prices.late_entry`): a late
  dividend is paid on the day it is added, a late split counts from its own day.
- AI verdicts, owner decisions and Warren–Charlie reviews never count from an earlier day, so nobody can pick a
  price that is already known.

## Decision reminders

`jobs/deadlines.py` opens an issue when a drawn company has waited 23 days for the owner's decision, and another once 30
days have passed. They are reminders only: a decision or an override has no deadline (protocol rule 10).

## When something fails

| What | What happens | What to do |
|---|---|---|
| Tiingo has no price for one company | the others go on; an issue opens after a week | record a ticker change or a corporate event |
| SPY, RSP, drand, EDGAR or the mail service is down | the rest of the night is saved, then the run fails so it is seen | nothing: the next pass picks it up |
| Tiingo has nothing by the next day | the backup sources are asked (see Price sources) | nothing, unless an issue says two sources disagree |
| FRED (T-bill) is down | cash keeps the last rate; an issue opens after 10 days | nothing, or check FRED |
| A draw's job dies after its request | `draw-sweep.yml` finishes the same request: same list, same round, same company | nothing |
| A desk entry breaks a rule | it moves to `inbox/rejected/` with the reason, and an issue opens | correct it and save it again |
| The nightly job's own entry is refused | an issue shows the entry and the reason | fix the cause; the next run adds it |
| The record fails verification | nothing is written by anyone, and desk entries wait | find the line `tri.py verify` names; restore the file from git |
| An issue can't be opened | the job goes on and tries again next run | nothing |

## Price sources

`config/price-sources.json` lists the sources, best first, for live quotes (`api/_prices.js`) and for closes, dividends
and splits (`jobs/pricesources.py`). Tiingo leads both. Each needs its key; Yahoo has none.

- **`signed_off`** names the sources that can put a price on the site or the record. The owner signed off all of them,
  for this non-commercial site; if it ever earns money, look at this again. A name taken out only checks prices.
- **Live**: each source is asked only for the tickers the ones above it left out. The record never uses live quotes.
- **Closes**: a backup is asked only once the day is over in UTC, for what Tiingo still lacks. It must agree with the last
  stored close and with a second source; if two differ, more are asked until two agree, so one source's mistake is
  outvoted. A company with nothing stored yet always waits for two. If no two agree, nothing is recorded and an issue opens. The entry's `source` and `data/price-notes.csv` say where a price came from.
- **Alpaca** lists a foreign company's dividends after tax, so it isn't used for days with one.
- **SimFin** covers about three in four holdings, up to the day before, and never says when a stock split. So it supplies a
  close only next to a source that does report splits, is passed over when a split has restated its last close, and takes
  no part in the full recheck.
- **Full recheck** (`jobs/recheck.py`): a holding's whole history against Tiingo and a second source, after a split,
  merger, spin-off, ticker change, special dividend or a backup's close, and otherwise every 90 days. What both sources
  agree is missing is added as a dated correction. Stored closes and entries are never rewritten; differences open an issue.
- After adding a key, run the **Price sources check** workflow. It compares every source with Tiingo and writes nothing.
  With `ALL` as the tickers, it compares each source with the stored closes of every holding.

## Backups

`jobs/backup.py` starts at Go live. Each backup is a release named `backup-<date>-<time>` in the private repository, with one
git bundle per repository (every branch and tag). It is downloaded again, restored, checked and used to build the site
before it counts, and must contain everything the last one held. Only then are all but the newest three deleted. If any
step fails, the older backups stay and the watchdog opens an issue.

- **To restore**: download the backup's files, then `git clone -b main tri-public.bundle site` (or `-b comments
  tri-private.bundle private`). To put it back on GitHub, push every branch and tag from that copy to an empty repository.
- **Not in a backup**: the keys in GitHub and Vercel, GitHub's issues and pull requests, and files attached to releases.
- The backups are on GitHub too, so they guard against a damaged or deleted repository, not against losing the account.
  Download one now and then and keep it elsewhere.
- The monthly copies and yearly seals belong to the permanent record and are never deleted.
- After rewriting a repository's history on purpose, run **Weekly backup** by hand with `accept_rewrite` ticked.

## Changing things safely

1. **A calculation** (`tools/engine.py`): it changes every past figure too. Build before and after with
   `python3 tools/tri.py build --as-of <date>` and compare `site/data/site.json`.
2. **What opens or closes a holding**: `engine.run` and `common.holdings` both replay it. Change both.
3. **A check on entries**: a rule every stored entry already meets can go in `ledger.validate`. A stricter rule for new
   entries only goes in `ledger.new_entry_errors`, or old entries would stop verifying.
4. **A fee or another setting**: add a `config_change` entry
   (`python3 tools/tri.py add config_change '{"date": "...", "params": {"sec_fee_per_million": ...}, "note": "..."}'`)
   and change `config/params.json` to match. It applies from its own date; earlier trades keep the old rate. An issue
   asks for this check each January, April and October.
5. **A new kind of entry**: `REQUIRED` in `tools/ledger.py`, the engine if it moves money, and `events/FORMAT.md`.
6. **A schedule**: change `WATCHED` in `jobs/watchdog.py` with it. A test compares the two.
7. **A new workflow that writes to the record**: the `ledger` group with `queue: max` and `ref: main`. A test checks.
8. **NYSE half days**: `common.close_hour` holds the exchange's rules as of December 2026.

## Small state files

Deleting one repeats some work at worst, except where noted.

| File | What it remembers |
|---|---|
| `data/alerts.json` | reminders already sent |
| `data/edgar-seen.json` | per company, the newest filing date seen and the last 30 days' filings |
| `data/price-reads.json` | per company, the day its last 14 days were last read again |
| `data/price-rechecks.json` | per company, the day of its last full recheck |
| `data/price-notes.csv` | closes that came from a backup source, and what they were checked against (keep this one) |
| `data/notified.json` | the last entry mailed out |
| `data/live-failures.txt` | live price checks failed in a row |

## Known limits

- Each nightly pass reads tonight's row for every company in one request per 100 (`prices.tiingo_latest`), and spends the
  rest of Tiingo's 50 requests an hour reading companies one by one: those with a day missing first, then the ones read
  that way longest ago. Tiingo's documentation doesn't describe the many-ticker request. If it stops working, the job goes
  back to one by one, about 210 companies a night, and nothing is lost, since each reading fills every missing day.
- Tiingo's free plan covers 500 different tickers a month. An issue opens at 400 holdings.
