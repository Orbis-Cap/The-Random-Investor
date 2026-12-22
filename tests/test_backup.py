"""Backups: only a copy proved to restore counts, only then does an old one go, and a failure never costs a good backup."""
import datetime as dt, json, os, stat, subprocess, sys
import pytest
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "tools"), os.path.join(ROOT, "jobs")]
import backup

GH = '''#!%s
import json, os, shutil, sys
base, a = os.environ["FAKE_GH"], sys.argv[1:]
open(base + ".log", "a").write(" ".join(a[:3]) + "\\n")
if os.environ.get("FAKE_FAIL") == a[1]:
    print("secret-branch-name", file=sys.stderr); sys.exit(1)
d = lambda t: os.path.join(base, t)
if a[1] == "list":
    print(json.dumps([dict(tagName=t, isPrerelease=os.path.exists(d(t) + "/.pre")) for t in os.listdir(base)]))
elif a[1] == "create":
    os.makedirs(d(a[2])); open(d(a[2]) + "/.pre", "w")
    for f in a[3:a.index("--prerelease")]: shutil.copy(f, d(a[2]))
elif a[1] == "upload": shutil.copy(a[3], d(a[2]))
elif a[1] == "edit": os.remove(d(a[2]) + "/.pre")
elif a[1] == "delete": shutil.rmtree(d(a[2]))
elif a[1] == "download":
    to = a[a.index("-D") + 1]; os.makedirs(to, exist_ok=True)
    for f in os.listdir(d(a[2])):
        if f != ".pre":
            shutil.copy(os.path.join(d(a[2]), f), to)
            if os.environ.get("FAKE_DAMAGE") == f: open(os.path.join(to, f), "ab").write(b"x")
''' % sys.executable


def git(cwd, *a):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *a], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def world(tmp_path, monkeypatch):
    for name, branch in (("pub", "main"), ("priv", "comments")):
        d = tmp_path / "git" / f"{name}.git"
        d.mkdir(parents=True)
        git(d, "init", "-q", "-b", branch)
        (d / "tools").mkdir()
        (d / "tools" / "tri.py").write_text("import os, sys\nsys.exit(os.path.exists('broken'))\n")
        (d / "tools" / "ledger.py").write_text("import json\ndef load(r): return [json.loads(l) for l in open('log')]\n")
        (d / "log").write_text('{"hash": "h0"}\n')
        git(d, "add", "-A"); git(d, "commit", "-qm", "one"); git(d, "branch", "other")
    (tmp_path / "bin").mkdir(); (tmp_path / "rel").mkdir()
    gh = tmp_path / "bin" / "gh"
    gh.write_text(GH); gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}:{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_GH", str(tmp_path / "rel")); monkeypatch.setenv("TRI_PRIVATE_TOKEN", "k")
    monkeypatch.setattr(backup, "GIT_BASE", str(tmp_path / "git")); monkeypatch.setattr(backup, "REPOS", {"public": "pub", "private": "priv"})
    return tmp_path


def grow(world, n, repo="pub"):
    d = world / "git" / f"{repo}.git"
    with open(d / "log", "a") as fh:
        fh.write(json.dumps({"hash": f"h{n}"}) + "\n")
    git(d, "commit", "-qam", f"entry {n}")


def make(day, **kw):
    return backup.backup(now=dt.datetime(2027, 1, day, 4, 0, tzinfo=dt.timezone.utc), **kw)


def kept(world):
    return sorted(os.listdir(world / "rel"))


def test_the_newest_three_stay_and_other_releases_are_left_alone(world):
    (world / "rel" / "draw-sources").mkdir()
    (world / "rel" / "backup-2026-12-01-0400").mkdir(); (world / "rel" / "backup-2026-12-01-0400" / ".pre").write_text("")   # never proved
    for n in range(1, 6):
        make(n); grow(world, n)
    assert kept(world) == ["backup-2027-01-03-0400", "backup-2027-01-04-0400", "backup-2027-01-05-0400", "draw-sources"]
    note = json.load(open(world / "rel" / "backup-2027-01-05-0400" / "backup.json"))
    assert note["entries"] == 5 and note["head"] == "h4"
    b = world / "rel" / "backup-2027-01-05-0400" / "tri-public.bundle"   # the restore described in the private repo's docs/BACKEND.md
    git(world, "clone", "-q", "-b", "main", str(b), "again")
    assert (world / "again" / "log").read_text().count("\n") == 5


@pytest.mark.parametrize("fault", ["create", "download", "upload", "edit", "damage", "broken", "shorter record", "changed entry", "comments rewritten"])
def test_a_failure_keeps_every_older_backup_and_says_nothing_private(world, monkeypatch, fault):
    for n in (1, 2, 3):
        make(n); grow(world, n)
    before, pub = kept(world), world / "git" / "pub.git"
    if fault == "damage":
        monkeypatch.setenv("FAKE_DAMAGE", "tri-private.bundle")
    elif fault == "broken":
        (pub / "broken").write_text(""); git(pub, "add", "-A"); git(pub, "commit", "-qm", "x")
    elif fault == "shorter record":
        (pub / "log").write_text('{"hash": "h0"}\n'); git(pub, "commit", "-qam", "x")
    elif fault == "changed entry":
        (pub / "log").write_text((pub / "log").read_text().replace("h2", "hX")); git(pub, "commit", "-qam", "x")
    elif fault == "comments rewritten":
        git(world / "git" / "priv.git", "commit", "-q", "--amend", "-m", "rewritten")
    else:
        monkeypatch.setenv("FAKE_FAIL", fault)
    with pytest.raises(backup.BackupError) as ex:
        make(4)
    assert "secret-branch-name" not in str(ex.value)
    monkeypatch.delenv("FAKE_FAIL", raising=False)
    assert kept(world) == before
    if fault == "comments rewritten":
        assert make(5, accept_rewrite=True) in kept(world)


def test_a_failed_tidy_up_keeps_the_new_backup(world, monkeypatch):
    for n in (1, 2, 3):
        make(n)
    monkeypatch.setenv("FAKE_FAIL", "delete")
    with pytest.raises(backup.BackupError):
        make(4)
    monkeypatch.delenv("FAKE_FAIL")
    assert len(kept(world)) == 4
    make(5)
    assert kept(world) == ["backup-2027-01-03-0400", "backup-2027-01-04-0400", "backup-2027-01-05-0400"]


def test_a_rehearsal_leaves_nothing_and_deletes_nothing(world):
    for n in (1, 2, 3):
        make(n)
    before = kept(world)
    make(4, rehearse=True)
    assert kept(world) == before


def test_nothing_happens_before_go_live(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["backup.py"]); monkeypatch.setattr(backup, "load_json", lambda *a: {"mode": "staging"})
    monkeypatch.setattr(backup, "backup", lambda *a: pytest.fail("a backup ran"))
    backup.main()
    assert "Not live yet" in capsys.readouterr().out
