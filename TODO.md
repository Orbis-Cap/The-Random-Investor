# TRI to-do list

What is still open, and the portfolio rules the engine follows. What the site and its machinery must do is in [REQUIREMENTS.md](REQUIREMENTS.md); how the backend works is in [docs/BACKEND.md](docs/BACKEND.md).

Standing rules:
- Pass or Fail are the only outcomes.
- The site speaks as the owner ("I"), never to the visitor.
- Anything about the Warren–Charlie Portfolio is "their (Buffett and Munger's) rules and tests". The experiment's own mechanics sit in the separate "Experiment bookkeeping" card.
- House style: witty, plain, no hype, no invented quotes.
- Figures are point in time: the latest values filed by the judging date, restated where restated. Research packs are blinded. Missing evidence counts as a Fail.
- The approved look stays: beach art, Lora and Lato, palm logo, four-pillar strip, no page scroll, panels fill the screen.
- The ledger stays a resettable test record until the owner types GO LIVE.

## Before Go live

- Calibration (A3) has not passed yet: Visa came out as a Fail where a Pass was expected. Repeat it under the current protocol, then report the result per case.
- Remove the test tools right after Go live.

## Seen in rehearsal, not yet for real

A 13-month rehearsal on a throwaway copy ran each of these on time and late, and every figure matched a separate recount. The first real one of each still needs a look:

- A researched Pass followed by a Warren–Charlie buy (B7).
- A takeover, merger, spin-off, delisting or bankruptcy, and the review within 30 days of a stock merger (M7).
- The first monthly copy and the first yearly seal (B6, D7).

## Later

- Custom domain. Until then the site stays at its vercel.app address.
- Email alerts for followers are ready but switched off, and the site doesn't mention them, as the owner wants for now (F4.8). How to switch them on: README, "Email alerts for followers". The RSS feed works.
- Once a monthly record copy in `site/archive` passes a few MB, move older copies to GitHub Releases and keep only the newest one or two on the site. Look at the draw source files (`data/universe/sources`, about 10 MB a year) at the same time.

## Portfolio mechanics

Every rule the portfolio engine follows, all approved by the owner. Where the owner asked to follow Buffett, the rule copies Berkshire's own practice. The site explains the same rules in plain words.

| Topic | Random Portfolio | Warren–Charlie Portfolio |
| --- | --- | --- |
| Entry size | $1,000 per draw, paid from Cash first, fractional shares | $1,000 per Pass, paid from Cash first, fractional shares |
| Entry price | The first close after the draw is known | The first close after the Pass is recorded, with Test 7 re-run at that price |
| Same company drawn again | Adds another $1,000 lot, since chance decides everything | Treated as a review of the holding, no new money |
| Review and rebalancing frequency | Each holding's yearly anniversary review is its rebalancing, the same yearly rhythm as Warren–Charlie. The unweighted random Hold or Sell draw is the only action; Random never adds or trims by choice, so it stays chance-only | Per position, at every Warren–Charlie review: after each 10-K and material 8-K, with a 10-Q scan. No rebalancing to target weights, which Buffett and Munger never did |
| Adding to a position | Never by choice (only a repeat draw adds a lot) | At a review, if the holding still passes Tests 1 to 6 **and** passes Test 7 at that day's close, it may be topped up with up to the whole Cash balance, bought at that close, as Berkshire concentrated money in its best ideas with no fixed size. If several holdings qualify on the same day, the one with the largest margin of safety is funded first. Owner accepts or overrides as for any verdict. Basis: Berkshire kept buying Coca-Cola through 1988 and 1989 while it met their tests (1989 letter) |
| Trimming or selling | Only the yearly random draw, or a corporate event (RW2 to RW4) | Only under exit rules X1 to X4. Never trimmed because it grew large or the price rose ("our favorite holding period is forever", 1988 letter). Berkshire has occasionally trimmed for other reasons, such as taxes; those reasons do not apply here |
| Cash position | Shown as its own line in holdings and totals. Holds proceeds from sales, takeovers, delistings and all dividends. Earns the 3-month U.S. Treasury bill rate, as Berkshire keeps its cash mostly in Treasury bills. Spent only on the next pick chance draws, which is paid from Cash first | Shown as its own line. Holds proceeds from sales, takeovers, delistings and all dividends. Earns the 3-month Treasury bill rate, as Berkshire does. Spent on approved top-ups (above) and on the next Pass, which is paid from Cash first |
| Dividends | Credited to Cash on the ex-dividend date, for the shares held at the close before it (GIPS 2.B.3 and the S&P total return indices). Never automatically reinvested: Berkshire collects its holdings' dividends as cash | Same date and shares; deployed through approved top-ups and the next Pass |
| Late dividends | One that reaches the record after its ex-dividend date is added as a new, dated `correction` entry and paid into Cash on that entry's date, for the shares held before the ex-dividend date. Earlier entries and values are never changed, as S&P Dow Jones Indices does for dividend adjustments after the ex-date | Same, and the same for SPY and RSP: added on the next new day |
| Splits | Share count adjusted, no value change, no cost | Same |
| Late splits | One that reaches the record after its ex-date is added as a new, dated `correction` entry and counts from its ex-date, so values worked out since then on the wrong share count are put right (GIPS 1.A.20: material errors are corrected). Earlier entries are never changed | Same |
| Spin-offs | New holding, yearly review counted from the parent's entry date; it takes the issuer's published share of the parent's cost (Form 8937) | Held, judged at the next review, exit if it fails Tests 1 to 6 |
| Cash takeover | Closes at the deal price into Cash (RW2) | Same |
| Stock merger | Rolls into the acquirer at the deal ratio (RW3) | Rolls into the acquirer, reviewed within 30 days |
| Mixed cash and stock deal | Cash part to Cash, stock part rolls; cost split by value at the acquirer's close | Same |
| Delisting or bankruptcy | Last traded price into Cash, or zero if cancelled (RW4) | Same |
| Trading costs | Real-life nominal costs (table below) on every buy and sale | Same |
| Taxes | Assumed zero, stated on the site | Same |
| S&P 500 benchmark (SPY) | The same new money on the same dates, never sold, dividends reinvested at the ex-dividend date's close (the S&P total return method, and the same date the portfolios use), buy spread applied: the "S&P 500 with dividends included" yardstick Berkshire's own letters use | Same |
| Equal-weight benchmark (RSP) | Beside SPY, same treatment | Same |
| Live prices | Display only, never in the ledger | Same |

### Trading costs (real-life nominal, as of 9 December 2026)

| Cost | Applies to | Amount | Source |
| --- | --- | --- | --- |
| Commission | All trades | $0, as at typical U.S. online brokers | Industry norm |
| SEC Section 31 fee | Sales only | $20.60 per $1 million sold (rate for charge dates from 4 April 2026); the engine uses the rate in force on each trade date | [SEC fee rate advisory](https://www.sec.gov/rules-regulations/fee-rate-advisories/2026-2) |
| FINRA Trading Activity Fee | Sales only | $0.000195 per share, at most $9.79 per trade (2026 and 2027) | [FINRA fee schedule](https://www.finra.org/rules-guidance/rule-filings/sr-finra-2024-019/fee-adjustment-schedule) |
| Bid-ask spread and slippage (half-spread per trade) | All buys and sales | By company size at trade date: over $10 billion 0.02%; $2 to 10 billion 0.05%; $300 million to 2 billion 0.15%; under $300 million 0.50%; SPY and RSP 0.01% | Estimate of real-market costs; Buffett and Munger set no rule for this. |
| Fund expenses | SPY, RSP | None added: their expense ratios are already in their prices | Fund prices |

Every cost is recorded on the trade event and shown on the company record and the Portfolios page, with total costs per portfolio. Benchmarks pay the buy spread on each purchase and no sale costs, since they are never sold.
