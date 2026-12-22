# The Random Investor (TRI)

A public, lifelong experiment. Chance picks one U.S.-listed company at a time.
The **Random Portfolio** buys every pick. The **Warren–Charlie Portfolio** buys only
companies that pass Buffett and Munger's seven tests. Outcomes are Pass or Fail, nothing else.

The site is static, with no database. It is rebuilt from an append-only, hash-chained record on every change.

```
events/             the record, and FORMAT.md, which explains how to check it without this code
proofs/             Bitcoin timestamps of the record
data/               prices, Treasury bill rates and the lists of companies each draw chose from
research/           PROTOCOL.md (how a company is judged) and the evidence and reasoning behind every verdict
config/             money rules, price sources, and whether the record is a test run or live
tools/              checks the record, works out the portfolios and builds the site
jobs/               the scheduled jobs: draws, prices, reviews, research, alerts, backups
site/               the site itself; site/data/ is generated
api/, private/      the site's server functions, and the page they send the signed-in owner
tests/              run before every change and every build
.github/workflows/  when each job runs
```

Until the owner declares the site final, `config/mode.json` says `staging` and the record is a test run that can be
reset. After that it is permanent: a mistake is fixed with a new, dated correction, never by editing an entry.

## Check it yourself

```
python3 tools/tri.py verify     # the hash chain
python3 tools/tri.py build      # works out every figure again and writes site/data/
python3 -m http.server -d site 8000
pip install pytest && python3 -m pytest -q tests
```

The site's Verify page does the first check in a browser, and links to the Bitcoin proofs.

Codes such as (M7) or (P8) in the comments are numbers in the owner's list of requirements.
