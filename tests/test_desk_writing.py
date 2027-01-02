"""Everything the site shows in the owner's own words has a way in from the desk and reaches the page: post-mortems,
annual letters, corrections, notes, and a dividend or split the record missed. Each entry goes through the same inbox
command the build job runs."""
import json, os, re, sys
import pytest
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
sys.path[:0] = [os.path.join(ROOT, "tools"), os.path.join(ROOT, "jobs")]
import common, engine, ledger, prices, style, tri

S = lambda *p: engine.Series(p)
PARAMS = json.load(open(os.path.join(ROOT, "config", "params.json")))
A = "CIK0000000001"
FLAT = S(("2024-01-02", 100.0), ("2026-12-22", 100.0))
WORDS = "I trusted a debt schedule I hadn't read to the end. The note fell due and the lender said no."
LETTER = "# Letter for 2025\n\n" + "Chance picked one company and I passed it. That was a mistake, and it cost real money. " * 4


@pytest.fixture
def repo(tmp_path, monkeypatch):
    for d in ("config", "events", "inbox", "data/prices", "letters"):
        os.makedirs(tmp_path / d)
    (tmp_path / "config" / "mode.json").write_text('{"mode": "live"}')
    (tmp_path / "config" / "params.json").write_text(json.dumps(PARAMS))
    for m in (common, prices, tri):
        monkeypatch.setattr(m, "ROOT", str(tmp_path))
    monkeypatch.setattr(ledger, "today_utc", lambda: "2026-12-22")
    monkeypatch.setattr(common, "issue_once", lambda *a, **k: told.append(a[1]))
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    told.clear()
    buy = lambda d: [dict(type="owner_decision", date=d, id=A, decision="pass", accepts_ai=False, reason="All seven tests pass here."),
                     dict(type="buy", date=d, portfolio="wc", id=A, price=100.0)]
    sell = lambda d, r: dict(type="review", date=d, portfolio="wc", id=A, kind="annual", result="exit", rule=r, price=50.0)
    draw = lambda d: dict(type="draw", date=d, id=A, ticker="AAA", name="A Co", seed="x")
    for e in [draw("2025-02-03"), *buy("2025-02-04"), sell("2025-06-02", "X4"), draw("2025-09-01"), *buy("2025-09-02"), sell("2026-03-02", "X1"),
              dict(type="buy", date="2026-03-03", portfolio="random", id=A, price=50.0)]:
        ledger.append(str(tmp_path), e)
    return tmp_path


told = []


def desk(repo, *items):
    """What the desk saves, then what the build job does with it."""
    for i, e in enumerate(items):
        (repo / "inbox" / f"{i}.json").write_text(json.dumps(e))
    tri.cmd_inbox(None)
    ok, probs, _ = ledger.verify(ledger.load(str(repo)))
    assert ok, probs


def site(repo):
    evs = ledger.effective([{k: v for k, v in e.items() if not k.startswith("_")} for e in ledger.load(str(repo))])
    data = dict(prices={A: FLAT}, SPY=FLAT, RSP=FLAT, TBILL=S(("2024-01-02", 0.0)))
    res = engine.run(evs, data, PARAMS, "2026-12-22")
    return tri.to_site(res, evs, "2026-12-22", "x", data), res, evs


def test_each_sale_has_its_own_post_mortem(repo):
    stats = site(repo)[0]["stats"]
    before = stats["mistakes"]
    assert stats["decided"] == sum(v["pass"] + v["fail"] for v in stats["sectors"].values()) > 0
    assert [(m["date"], m["kind"]) for m in before] == [("2026-03-02", "exit"), ("2025-06-02", "exit")]
    assert "the balance sheet put survival in doubt" in before[1]["text"] and not re.search(r"\b(X|RW)\d", json.dumps(before))
    desk(repo, dict(type="post_mortem", date="2026-12-22", id=A, sale_date="2025-06-02", lesson="Read the debt note first.", text=WORDS))
    s = site(repo)[0]
    new, old = s["stats"]["mistakes"]
    assert new["kind"] == "exit" and not new["notes"]            # the second sale still waits for its own
    assert old["kind"] == "post-mortem" and old["date"] == "2025-06-02" and old["notes"][0]["text"] == WORDS
    assert any("Read the debt note first." in h["event"] for h in s["picks"][0]["history"])


def test_a_post_mortem_needs_a_real_sale(repo):
    n = len(ledger.load(str(repo)))
    desk(repo, dict(type="post_mortem", date="2026-12-22", id=A, sale_date="2025-06-03", lesson="Wrong day entirely.", text=WORDS),
         dict(type="post_mortem", date="2026-12-22", id="CIK0000000009", sale_date="2025-06-02", lesson="Wrong company.", text=WORDS),
         dict(type="post_mortem", date="2026-12-22", id=A, lesson="No sale named.", text=WORDS))
    assert len(ledger.load(str(repo))) == n and len(told) == 3


def test_a_correction_shows_under_what_it_corrects(repo):
    desk(repo, dict(type="post_mortem", date="2026-12-22", id=A, sale_date="2026-03-02", lesson="Read the debt note first.", text=WORDS))
    seq = ledger.load(str(repo))[-1]["seq"]
    desk(repo, dict(type="correction", date="2026-12-22", target_seq=seq, reason="It was the bond, not the note, that fell due."),
         dict(type="correction", date="2026-12-22", target_seq=9999, reason="There is no such entry on the record."),
         dict(type="note", date="2026-12-22", id=A, text="The company moved to Texas."))
    s = site(repo)[0]
    assert s["stats"]["mistakes"][0]["notes"][0]["corrections"][0]["text"].startswith("It was the bond")
    history = " ".join(h["event"] for h in s["picks"][0]["history"])
    assert "It was the bond" in history and "moved to Texas" in history and len(told) == 1


def test_letter_from_draft_to_page(repo):
    send = lambda text, year=2025: desk(repo, dict(type="letter", date="2026-12-22", year=year, text=text))
    send(LETTER + "\n\n[What I got wrong, and what it cost. No euphemisms.]")   # a line still to fill in
    send(LETTER + "\n\nYou should buy it.")                      # house style would stop every later build
    send(LETTER, 2026)                                           # the year isn't over
    assert len(told) == 3 and not os.listdir(repo / "letters")
    send(LETTER)
    assert ledger.attachments(str(repo), ledger.load(str(repo))) == (1, [])
    kept = (repo / "letters" / "2025.md").read_bytes()
    send(LETTER + " Another ending.")                            # a published letter never changes
    assert len(told) == 4 and (repo / "letters" / "2025.md").read_bytes() == kept
    desk(repo, dict(type="correction", date="2026-12-22", target_seq=ledger.load(str(repo))[-1]["seq"], reason="The company was sold in June, not in May."))
    s, res, evs = site(repo)
    assert s["letters"][0]["title"] == "Letter for 2025" and s["letters"][0]["corrections"]
    tri.drop_letters(str(repo))                                  # Go live and a reset take test letters with them
    assert not os.listdir(repo / "letters")


def test_an_unfinished_letter_is_never_public(tmp_path):
    """The draft is worked out on the desk's server, behind the sign-in. No build writes one, and the check that runs
    before every deploy stops any public file that holds one."""
    import public_check
    assert "letter-drafts" not in open(os.path.join(ROOT, "tools", "tri.py"), encoding="utf-8").read()
    notes = re.findall(r"\"(\[[A-Z][^\"]*\])\"", open(os.path.join(ROOT, "api", "_letter.js"), encoding="utf-8").read())
    assert len(notes) == 3
    os.makedirs(tmp_path / "site" / "data")
    for n in notes:
        (tmp_path / "site" / "data" / "x.json").write_text(json.dumps({"2025": f"# Letter\n\n{n}\n"}))
        assert any("unfinished letter" in f for f in public_check.scan(str(tmp_path), {})), n


def test_history_reads_as_plain_sentences(repo):
    desk(repo, dict(type="correction", adds="split", id=A, ex_date="2026-06-01", ratio=0.04, source="8-K of 20 May"))
    lines = [h["event"] for h in site(repo)[0]["picks"][0]["history"]]
    assert "Bought for the Random Portfolio at $50.00 a share" in " ".join(lines) and any("every 25 old shares became 1" in x for x in lines)
    assert not [x for x in lines if re.search(r"\d:1\b|Test 7|\bat \d|^Owner|\b(X|RW)\d", x)]
    assert engine.split_words(2) == "each share became 2" and engine.split_words(1.5) == "each share became 1.5" and engine.usd(0.127) == "$0.127"


def test_a_missed_dividend_or_split_from_the_desk(repo):
    late = dict(type="correction", adds="dividend", id=A, ex_date="2026-05-04", amount=0.5, source="press release of 20 April")
    desk(repo, late)
    e = ledger.load(str(repo))[-1]
    assert e["adds"] == "dividend" and e["amount"] == 0.5 and e["source"].startswith("press release") and "target_seq" in e
    desk(repo, late, {**late, "ex_date": "2025-01-02"}, {**late, "ex_date": "2027-05-04"}, {**late, "amount": 0})
    assert len(told) == 4                                        # already there; held by nobody then; not yet; nothing
    desk(repo, dict(type="correction", adds="split", id=A, ex_date="2026-06-01", ratio=2, source="8-K of 20 May"))
    assert site(repo)[1]["portfolios"]["random"]["positions"][0]["shares"] > 1.9 * 1000 / 50.1


def test_the_same_words_everywhere():
    """The desk warns with the words style.py refuses, and every page gives the same plain reason for a sale."""
    js = open(os.path.join(ROOT, "api", "admin.js"), encoding="utf-8").read()
    for pat in (style.VISITOR, style.HYPE, style.FILLER, style.UI, style.MINE):
        assert f"/{pat}/i" in js
    for f in ("site/js/app.js", "site/ledger.html", "tools/record_html.py"):
        text = open(os.path.join(ROOT, f), encoding="utf-8").read()
        for words in ledger.RULE_WORDS.values():
            assert words in text, (f, words)


def test_every_owner_entry_has_a_way_in():
    """A kind of entry only I can write must be accepted by the desk's server and by the inbox, and the desk must send it."""
    js = open(os.path.join(ROOT, "api", "admin.js"), encoding="utf-8").read()
    page = open(os.path.join(ROOT, "private", "admin.html"), encoding="utf-8").read()
    allowed = re.search(r"INBOX_TYPES = new Set\(\[(.*?)\]", js).group(1)
    for t in ("owner_decision", "review", "corporate", "ticker_change", "note", "post_mortem", "correction", "letter"):
        assert f'"{t}"' in allowed and t in tri.INBOX_TYPES and f'type: "{t}"' in page, t


def test_jobs_save_the_letters_folder():
    for f in ("build.yml", "daily.yml", "go-live.yml", "reset-test.yml", "archive.yml"):
        assert re.search(r"\bletters\b", open(os.path.join(ROOT, ".github", "workflows", f)).read()), f


def test_the_desk_lists_reviews_that_are_due():
    """The nightly jobs list them in site.json (reviews_due); every kind they use has words and a choice on the desk."""
    page = open(os.path.join(ROOT, "private", "admin.html"), encoding="utf-8").read()
    words = re.search(r"DUE_KIND = \{(.*?)\}", page).group(1)
    for k in ("annual", "event", "quarterly", "redraw", "merger"):
        assert f"{k}:" in words and (k == "merger" or f'<option value="{k}">' in page)
