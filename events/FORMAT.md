# The record: how it is stored and how to check it

This file describes the format of The Random Investor's record (the ledger) in full, so that anyone can
read and check it decades from now without any of this project's code.

## Files

- The record is plain UTF-8 text, one entry per line (JSON Lines).
- There is one file per year: `events/2027.jsonl`, `events/2028.jsonl`, and so on. A file holds the entries
  added in that year.
- If a year's file reaches 25 MB, the year carries on in numbered parts: `2027-p002.jsonl`,
  `2027-p003.jsonl`, and so on. No file grows too big to store, copy or open, however long the record runs.
- Chain order is year, then part (`2027.jsonl` counts as part 1). Read the files in that order and you have
  every entry, oldest first.
- Until the owner types GO LIVE, the record is a test run kept in `events/staging/`, which can be wiped.
  After that, files are only ever added to at the end. A line is never edited or removed. Mistakes are fixed
  by a new `correction` entry.
- At GO LIVE the test run's entries are removed and its Bitcoin stamps move to `proofs/test-run/`. Research files
  written for test-run companies (`research/CIK…/`) and test-run draw lists (`data/universe/`) stay in the repository
  but nothing in the permanent record points to them.

## An entry

Each line is a JSON object with at least these fields:

| field | meaning |
|---|---|
| `v` | format version (1) |
| `seq` | entry number: 0, 1, 2 … with no gaps, across all files |
| `type` | what happened (the list is below) |
| `date` | the day it happened; for one that arrived after a newer entry, that newer entry's date, `YYYY-MM-DD`. It never goes backwards |
| `prev` | the `hash` of the entry before (64 zeros for entry 0) |
| `hash` | this entry's fingerprint (below) |

Everything else is the entry's own detail, kept in full: tickers, prices, the random number and its
signature, the AI's tests and reasons, the owner's reasons, and so on.

When an entry relies on a file (a stock list, an AI research file), it names the file in `file` and pins it
with `file_sha256`, the SHA-256 of the file's bytes. The file can be checked against the record at any time.

## The fingerprint

1. Take the entry without its `hash` field.
2. Write it as canonical JSON: keys sorted, no spaces (separators `,` and `:`), non-ASCII characters
   written as themselves (not `\u` escapes).
3. `hash` = SHA-256 of those UTF-8 bytes, in lowercase hex.

Each line in the files is already written in canonical form, so the check can also work on the raw line:
remove `,"hash":"…"` and hash what remains.

## Checking the whole record

For every entry, oldest first: its `seq` is one more than the previous entry's, its `prev` equals the
previous entry's `hash`, and its own `hash` matches step 3 above. If all three hold for every line, nothing
has been changed, removed or inserted. Python, standard library only:

```python
import glob, hashlib, json, re
key = lambda f: (int(re.search(r"(\d{4})(?:-p(\d{3}))?\.jsonl$", f)[1]), int(re.search(r"(\d{4})(?:-p(\d{3}))?\.jsonl$", f)[2] or 1))
prev, n = "0" * 64, 0
for f in sorted(glob.glob("events/[0-9]*.jsonl"), key=key):
    for line in open(f, encoding="utf-8"):
        if not line.strip(): continue
        e = json.loads(line); h = e.pop("hash")
        body = json.dumps(e, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        assert e["seq"] == n and e["prev"] == prev and hashlib.sha256(body.encode()).hexdigest() == h, f"entry {n}"
        prev, n = h, n + 1
print(n, "entries check out; newest fingerprint", prev)
```

## Proof of the date

- Every night, and after each owner entry, the newest `hash` is stamped into the Bitcoin blockchain with
  OpenTimestamps (`proofs/*.ots`, beside a small text file holding the hash). Because each entry includes the
  one before, one stamp vouches for the whole record up to that entry.
- On 1 January a `seal` entry records the last fingerprint of the year before. Nothing can be dated into a
  sealed year.
- On the first of every month the whole site, with the record and this file, is packed into one offline copy.
  The copy is kept as a GitHub release and on the site itself (the record as one page, `archive/tri-record-YYYY-MM.html`),
  and an `archive` entry records the SHA-256 of both (`sha256`, `record_sha256`), so a copy swapped later no longer matches.

## Kinds of entry

`config_change`, `universe` (the list of stocks a draw picks from), `draw_request`, `draw_void`, `draw`, `buy`,
`ai_verdict`, `ai_no_consensus`, `owner_decision`, `review`, `random_review`, `exit`, `corporate`,
`dividend`, `split`, `ticker_change`, `note`, `post_mortem`, `correction`, `archive`, `letter`, `seal`.

A `dividend` is dated on its ex-dividend date and counts for the shares held at the close before it. A dividend that
reached the record late is a `correction` with `adds` set to `dividend`: `id`, `amount` per share and `ex_date` say which
dividend it is, `target_seq` is the entry it would have followed, and `date` is the day it was added, which is also the day
it goes into Cash. A split that reached the record late is recorded the same way, with `adds` set to `split` and `ratio`
instead of `amount`, but it counts from its `ex_date`: the closes since then are already per new share.

A wrong figure is put right by a `correction` with `target_seq`, the entry it is about, and `replaces`, the right value of
each wrong figure: `price`, `amount`, `ratio`, `cash_per_share`, `new_price`, `cost_share`, or `date` for the day company news
took effect. To work out holdings and values, use the right figure in place of the wrong one from that entry's own day on;
if two corrections name the same figure, the later one counts. A `correction` with `cancels` set to `true` means the entry
in `target_seq` (company news, a dividend or a split) never happened: leave it out. Only figures can be put right, never a
verdict, a decision, a draw or the result of a review.

Any other `correction` changes no figure: `target_seq` names the entry it is about and `reason` says what was wrong and what
is right. The entry itself stays as it was written. A `post_mortem` looks back at one Warren–Charlie sale: `id` and
`sale_date` name the sale, `lesson` and `text` are the owner's words. A `letter` is the annual letter for `year`: its text is
in `file`, and `file_sha256` is that file's fingerprint. A published letter never changes.

Some things reach the record after the day they happened: a closing price that arrives a night late, or a takeover
entered a week after it took effect. Such an entry (`draw`, `buy`, `random_review`, `corporate`, `ticker_change` or
`config_change`) takes the newest entry's date in `date` and carries the day it really happened in `counts_from`. Values
are worked out as if it had been written on that day, after that day's own entries, so arriving late changes nothing but
the date of writing. An AI verdict, an owner decision and a Warren–Charlie review never carry it: they count from the
day they are on the record.

Required fields for each are listed in `tools/ledger.py` (`REQUIRED`).
