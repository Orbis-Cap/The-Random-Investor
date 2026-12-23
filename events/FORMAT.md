# How the record is kept

The record is a diary of the experiment. Every draw, purchase, verdict, decision and sale is one entry, written down when it happens and numbered in order.

- **Nothing is erased.** Entries are only ever added at the end. A mistake is put right by a new, dated entry that says what was wrong, and the old entry stays where it was.
- **A change would show.** Each entry carries a fingerprint, a long code worked out from its exact words and from the fingerprint before it. Changing one letter anywhere breaks every fingerprint after it.
- **The date can be proved.** The newest fingerprint is regularly stamped into the Bitcoin blockchain, a public list that nobody can rewrite. The stamp shows the record already existed, word for word, on that day.
- **Copies are kept elsewhere.** A dated copy is made every month, and its own fingerprint goes into the record.

## Technical details

Everything needed to read and check the record, even decades from now and without any of this project's code.

### The files

- The record is plain text (UTF-8), with one entry on each line. Each line is a JSON object, a common way of writing named values. The whole is known as JSON Lines.
- There is one file for each year, named after it: `2027.jsonl`, `2028.jsonl` and so on. A file holds the entries added in that year.
- When a year's file reaches 25 MB, the year carries on in numbered parts: `2027-p002.jsonl`, `2027-p003.jsonl` and so on. No file grows too big to store, copy or open.
- The order is by year, then by part, with `2027.jsonl` as part 1. Read in that order, the files give every entry, oldest first.
- The one-page copy of the record (`tri-record.html`) holds the same lines, unchanged, as a JSON list inside the page element with the id `rows`.

### What every entry has

| Field | Meaning |
|---|---|
| `v` | The version of this format, now 1. |
| `seq` | The entry's number: 0, 1, 2 and so on, with no gaps, across all the files. |
| `type` | What happened. The kinds are listed further down. |
| `date` | The day it happened, as `YYYY-MM-DD`. Dates never go backwards, so news that arrives after a newer entry takes that newer entry's date (see “Late arrivals”). |
| `prev` | The `hash` of the entry before. For entry 0 it is 64 zeros. |
| `hash` | This entry's own fingerprint. |

Everything else in an entry is its own detail, kept in full: tickers, prices, the random number and its signature, the AI's tests and reasons, the owner's reasons and so on.

When an entry relies on another file, such as a list of stocks or the AI's research, `file` names it and `file_sha256` holds the SHA-256 fingerprint of that file. The file can be compared with the record at any time.

### How a fingerprint is worked out

1. Take the entry without its `hash` field.
2. Write it as one line of JSON with the field names in alphabetical order, no spaces between the parts, and accented or foreign letters written as themselves, not as `\u` codes.
3. The SHA-256 of that text, as UTF-8 and written in small letters and digits, is the `hash`. SHA-256 is a public formula that most programming languages include.

The lines in the files are already written this way. The simplest check is therefore to take a line as it stands, remove `,"hash":"…"` and work out the SHA-256 of what is left.

### How the whole record is checked

Three things must be true of every entry, from the oldest to the newest:

- its `seq` is one more than the entry before;
- its `prev` is the `hash` of the entry before;
- its own `hash` comes out the same when it is worked out again.

If all three hold for every line, the chain is unbroken. Someone determined could still rework every fingerprint after a change, so the newest one must also match a fingerprint kept elsewhere: a Bitcoin stamp, a monthly copy or the site's page about checking the record.

This short Python program does the check and needs nothing else installed. Saved as `check.py`, it runs with `python3 check.py 2027.jsonl 2028.jsonl`, naming the files in order, or with the one file that holds every entry.

```python
import hashlib, json, sys

prev, n = "0" * 64, 0
for name in sys.argv[1:]:
    for line in open(name, encoding="utf-8"):
        if not line.strip():
            continue
        entry = json.loads(line)
        found = entry.pop("hash")
        text = json.dumps(entry, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        right = hashlib.sha256(text.encode("utf-8")).hexdigest()
        if entry["seq"] != n or entry["prev"] != prev or found != right:
            sys.exit(f"Entry {n} does not check out.")
        prev, n = found, n + 1
print(n, "entries check out. Newest fingerprint:", prev)
```

### How the date is proved

- **Bitcoin stamps.** Every night, and after each entry the owner adds, the newest `hash` is stamped into the Bitcoin blockchain with OpenTimestamps, a free public service. Each stamp is two files with the same name: a small text file holding the `hash`, and a proof ending in `.ots`. Because each entry includes the fingerprint before it, one stamp vouches for the whole record up to that entry.
- **Checking a stamp.** On opentimestamps.org the proof (`.ots`) goes in first, then the text file. The answer gives the Bitcoin block and its date. The code in the text file must be the `hash` of the entry it names.
- **Closed years.** At the start of January a `seal` entry records the last fingerprint of the year before. Nothing can be added to a sealed year.
- **Monthly copies.** On the first of every month the whole site and the record are packed into one offline copy, without visitors' comments, kept as a release on GitHub. The record is also kept on the site as one page, `archive/tri-record-YYYY-MM.html`. An `archive` entry holds the SHA-256 of both, as `sha256` and `record_sha256`, so a copy swapped later would no longer match.

### The kinds of entry

| Kind | What it records | Fields it always has |
|---|---|---|
| `config_change` | The money rules in force, such as the stake and trading costs | `params` |
| `universe` | The list of stocks a draw picks from | `file_sha256`, `count`, `source` |
| `draw_request` | A draw is asked for, before the random number exists | `requested_at`, `round`, `kind` |
| `draw_void` | A draw is cancelled | `request_seq`, `reason` |
| `draw` | A company is drawn | `id`, `ticker`, `name`, `seed` |
| `buy` | Shares are bought | `portfolio`, `id`, `price` |
| `ai_verdict` | The AI's verdict on the seven tests | `id`, `model`, `protocol`, `result`, `tests` |
| `ai_no_consensus` | The AIs could not agree | `id`, `file`, `disputed`, `rounds` |
| `owner_decision` | The owner's decision, Pass or Fail | `id`, `decision`, `accepts_ai`, `reason` |
| `review` | A Warren–Charlie holding is looked at again | `portfolio`, `id`, `kind`, `result` |
| `random_review` | The yearly random Hold or Sell in the Random Portfolio | `id`, `seed`, `digest`, `result` |
| `exit` | A holding is sold | `portfolio`, `id`, `rule` |
| `corporate` | A takeover, merger, spin-off, delisting or bankruptcy | `id`, `action` |
| `dividend` | A dividend | `id`, `amount` |
| `split` | A stock split | `id`, `ratio` |
| `ticker_change` | A company's ticker changes | `id`, `ticker` |
| `note` | A note | `text` |
| `post_mortem` | A look back at one Warren–Charlie sale | `id`, `lesson`, `text` |
| `correction` | Something earlier is put right | `target_seq`, `reason` |
| `archive` | The monthly copy is made | `file`, `sha256` |
| `letter` | The annual letter | `year`, `file` |
| `seal` | A finished year is closed | `year`, `head` |

- **Company and portfolio.** `id` is the company. `portfolio` is `random` for the Random Portfolio or `wc` for the Warren–Charlie Portfolio.
- **Dividends.** A `dividend` is dated on its ex-dividend date, and counts for the shares held at the close before it. `amount` is dollars per share.
- **Splits.** `ratio` is the number of new shares for each old one.
- **Post-mortems.** `id` and `sale_date` name the sale. `lesson` and `text` are the owner's words.
- **Letters.** The text is in `file`, and `file_sha256` is that file's fingerprint. A published letter never changes.

### Corrections

The entry being corrected stays exactly as it was written.

- **A dividend that arrived late** is a `correction` with `adds` set to `dividend`. `id`, `amount` and `ex_date` say which dividend it is, and `target_seq` is the entry it would have followed. Its `date` is the day it was added, which is also the day the money goes into Cash.
- **A split that arrived late** is written the same way, with `adds` set to `split` and `ratio` in place of `amount`. It counts from its `ex_date`, because prices since then are already per new share.
- **A wrong figure** is put right by a `correction` with `replaces`, which gives the right value of each figure that was wrong. `target_seq` is the entry it is about and `reason` says what happened. Holdings and values are worked out with the right figure from that entry's own day on. When two corrections name the same figure, the later one counts.
- **Something that never happened** is taken out by a `correction` with `cancels` set to `true`. The entry in `target_seq` is then left out of every figure. This is possible only for company news, a dividend or a split, including one that was added late.
- **Any other correction** changes words only, never a figure. `target_seq` names the entry it is about, and `reason` says what was wrong and what is right.

A verdict, a decision, a draw and the result of a review can never be changed this way. These are the figures that can:

| Figure | What it is |
|---|---|
| `price` | The price per share that was paid or received. |
| `amount` | The dividend, in dollars per share. |
| `ratio` | The number of new shares for each old one, in a split, merger or spin-off. |
| `cash_per_share` | The cash received for each share in a takeover or merger. |
| `new_price` | The buyer's closing price per share, in a merger paid partly in cash. |
| `cost_share` | The share of the original cost that moves to a spun-off company, from 0 to 1. |
| `date` | The day company news took effect. It can't be before the shares were bought or received. |

### Late arrivals

Some things reach the record after the day they happened, such as a closing price that arrives a night late or a takeover entered a week after it took effect. Such an entry has the newest entry's date in `date` and the day it really happened in `counts_from`.

Values are worked out as if it had been written on that day, after that day's own entries. Arriving late changes nothing but the date of writing. This applies only to `draw`, `buy`, `random_review`, `corporate`, `ticker_change` and `config_change`. An AI verdict, an owner decision and a Warren–Charlie review always count from the day they are on the record.
