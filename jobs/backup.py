"""Backups of both repositories, kept in the private one: the newest three, each proved to restore.

  python3 jobs/backup.py              a backup; does nothing until the site is live
  python3 jobs/backup.py --rehearse   the same steps under a throwaway name that is deleted at the end (any mode)
  --accept-rewrite                    the owner rewrote the history on purpose: skip the comparison with the last backup

Each backup is a release named backup-<date>-<time> in the private repository, holding one git bundle per repository
(every branch and tag) and backup.json (fingerprints, and where the record stood).

The order is what makes it safe:
  1. Copy both repositories and upload the copies, marked as a pre-release, which here means "not proved yet".
  2. Download them again, restore both, compare every branch, check the record and build the site from the restored copy.
  3. Check that nothing in the last good backup has gone missing. A damaged repository would otherwise push the good
     backups out one by one.
  4. Only then drop the mark, and only then delete all but the newest three.
A failure at any step leaves the older backups alone, and the watchdog opens an issue.

The monthly copies and yearly seals are part of the permanent record, not backups: nothing here touches them.
This job's log is public, so it never prints a branch name, a file name or git's own messages from the private repository.
"""
import argparse, base64, datetime as dt, hashlib, json, os, re, shutil, subprocess, sys, tempfile
from common import ROOT, load_json

KEEP = 3
PUBLIC = os.environ.get("GITHUB_REPOSITORY") or "Orbis-Cap/The-Random-Investor"
PRIVATE = os.environ.get("TRI_DATA_REPO") or "Orbis-Cap/TRI-private"
GIT_BASE = os.environ.get("TRI_GIT_BASE") or "https://github.com"   # tests point this at local folders
REPOS = {"public": PUBLIC, "private": PRIVATE}
MAIN_BRANCH = {"public": "main", "private": "comments"}   # the branch whose history must never lose anything
NAME = re.compile(r"^backup-\d{4}-\d\d-\d\d-\d{4}$")
MINE = re.compile(r"^(backup|rehearsal)-\d{4}-\d\d-\d\d-\d{4}$")


class BackupError(Exception):
    """Says what went wrong in words that are safe in a public log."""


def run(what, *cmd, cwd=None, env=None):
    p = subprocess.run(cmd, cwd=cwd, env={**os.environ, **(env or {})}, capture_output=True, text=True)
    if p.returncode:
        raise BackupError(f"{what} failed (exit {p.returncode})")
    return p.stdout


def gh(what, *args):
    return run(what, "gh", *args, "-R", PRIVATE, env={"GH_TOKEN": os.environ.get("TRI_PRIVATE_TOKEN", "")})


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def refs(repo):
    """{branch or tag: what it points to}"""
    out = run("Listing the branches", "git", "for-each-ref", "--format=%(refname) %(objectname)", "refs/heads", "refs/tags", cwd=repo)
    return dict(line.split(" ") for line in out.splitlines())


def make_bundle(kind, folder):
    """One file holding every branch and tag of a repository. Returns (file name, its branches and tags)."""
    bare = os.path.join(folder, kind + ".git")
    env = {"GIT_TERMINAL_PROMPT": "0"}
    if kind == "private" and GIT_BASE.startswith("https://"):   # in a header, so the key is never part of an address
        key = base64.b64encode(("x-access-token:" + os.environ.get("TRI_PRIVATE_TOKEN", "")).encode()).decode()
        env.update(GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0=f"http.{GIT_BASE}/.extraheader", GIT_CONFIG_VALUE_0="AUTHORIZATION: basic " + key)
    # --bare, not --mirror: GitHub's hidden copies of old pull requests are left out
    run(f"Copying the {kind} repository", "git", "clone", "-q", "--bare", f"{GIT_BASE}/{REPOS[kind]}.git", bare, env=env)
    for ref in refs(bare):
        if MINE.match(ref.split("/")[-1]):   # the tags the backups themselves leave
            run("Tidying the copy", "git", "update-ref", "-d", ref, cwd=bare)
    have = refs(bare)
    if f"refs/heads/{MAIN_BRANCH[kind]}" not in have:
        raise BackupError(f"The {kind} repository has lost its main branch")
    name = f"tri-{kind}.bundle"
    run(f"Packing the {kind} repository", "git", "bundle", "create", "-q", os.path.join(folder, name), "--branches", "--tags", cwd=bare)
    return name, have


def restore(kind, bundle, folder, want):
    """Rebuild a repository from its bundle alone; every branch and tag must match and every object must be sound."""
    out = os.path.join(folder, kind + ".git")
    run(f"Restoring the {kind} repository", "git", "init", "-q", "--bare", out)
    run(f"Restoring the {kind} repository", "git", "fetch", "-q", bundle, "+refs/*:refs/*", cwd=out)
    run(f"Checking the restored {kind} repository", "git", "fsck", "--full", "--no-dangling", cwd=out)
    if refs(out) != want:
        raise BackupError(f"The restored {kind} repository doesn't match the original")
    return out


def check_site(repo, folder):
    """The restored code and record must pass the record's own check and build the site. Returns every entry's fingerprint."""
    work = os.path.join(folder, "work")
    run("Opening the restored site", "git", "clone", "-q", "-b", "main", repo, work)
    run("The restored record's check", sys.executable, "tools/tri.py", "verify", cwd=work)
    run("Building the site from the restored copy", sys.executable, "tools/tri.py", "build", cwd=work)
    code = "import json, sys; sys.path.insert(0, 'tools'); import ledger; print(json.dumps([e['hash'] for e in ledger.load('.')]))"
    return json.loads(run("Reading the restored record", sys.executable, "-c", code, cwd=work))


def nothing_lost(last, hashes, private_repo):
    """The last good backup must be contained in this one: the same entry in the same place, and the same comments history."""
    n = last["entries"]
    if n and (len(hashes) < n or hashes[n - 1] != last["head"]):
        raise BackupError("The record no longer contains what the last backup held")
    p = subprocess.run(["git", "merge-base", "--is-ancestor", last["private_commit"], "refs/heads/" + MAIN_BRANCH["private"]], cwd=private_repo, capture_output=True)
    if p.returncode:
        raise BackupError("The private repository's history no longer contains what the last backup held. If you rewrote it on "
                          "purpose, run this again with accept_rewrite ticked")


def releases():
    """This job's own releases, newest first: [{tagName, isPrerelease}]. Any other release is left alone."""
    out = json.loads(gh("Listing the backups", "release", "list", "--limit", "100", "--json", "tagName,isPrerelease"))
    return sorted((r for r in out if MINE.match(r["tagName"])), key=lambda r: r["tagName"].split("-", 1)[1], reverse=True)


def delete(tag):
    gh("Deleting an old backup", "release", "delete", tag, "--yes", "--cleanup-tag")


def backup(rehearse=False, accept_rewrite=False, now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    if not os.environ.get("TRI_PRIVATE_TOKEN"):
        raise BackupError("The TRI_PRIVATE_TOKEN secret is missing, so there is nowhere private to keep a backup")
    tag = ("rehearsal" if rehearse else "backup") + now.strftime("-%Y-%m-%d-%H%M")
    tmp = tempfile.mkdtemp()
    made = False
    try:
        up, down, back = (os.path.join(tmp, d) for d in ("up", "down", "back"))
        for d in (up, down, back):
            os.makedirs(d)
        want, files = {}, {}
        for kind in REPOS:
            name, want[kind] = make_bundle(kind, up)
            files[name] = sha256(os.path.join(up, name))
        made = True   # from here on there may be a release to clean up
        gh("Uploading the backup", "release", "create", tag, *(os.path.join(up, f) for f in files), "--prerelease", "--latest=false",
           "--title", tag, "--notes", "Both repositories as git bundles. How to restore: docs/BACKEND.md in this repository, Backups.")

        gh("Downloading the backup again", "release", "download", tag, "-D", down)
        for f, sha in files.items():
            if not os.path.exists(os.path.join(down, f)) or sha256(os.path.join(down, f)) != sha:
                raise BackupError("A file came back different from what was uploaded")
        got = {kind: restore(kind, os.path.join(down, f"tri-{kind}.bundle"), back, want[kind]) for kind in REPOS}
        hashes = check_site(got["public"], back)

        good = [r["tagName"] for r in releases() if NAME.match(r["tagName"]) and not r["isPrerelease"] and r["tagName"] != tag]
        if good and not accept_rewrite and not rehearse:
            old = os.path.join(tmp, "last")
            gh("Reading the last backup", "release", "download", good[0], "-D", old, "-p", "backup.json")
            nothing_lost(json.load(open(os.path.join(old, "backup.json"))), hashes, got["private"])

        note = dict(made=now.isoformat(timespec="seconds"), files=files, entries=len(hashes), head=hashes[-1] if hashes else "",
                    private_commit=want["private"]["refs/heads/" + MAIN_BRANCH["private"]])
        path = os.path.join(up, "backup.json")
        with open(path, "w") as fh:
            json.dump(note, fh, indent=1)
        gh("Saving the backup's note", "release", "upload", tag, path)
        if rehearse:
            print(f"Rehearsal passed: both repositories restored, {len(hashes)} entries check out and the site builds.")
            return tag
        gh("Marking the backup as proved", "release", "edit", tag, "--prerelease=false")
        made = False   # proved: a failure while tidying up must not take it down
        print(f"{tag}: both repositories restored, {len(hashes)} entries check out and the site builds.")
        roll(tag)
        return tag
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        if made:
            try:
                delete(tag)
            except BackupError as ex:
                print(f"The unproved copy {tag} is still there ({ex}); the next backup removes it.")


def roll(newest):
    """Keep the newest three proved backups. Copies never proved, left by a run that was cut off, go too."""
    mine = releases()
    proved = [r["tagName"] for r in mine if NAME.match(r["tagName"]) and not r["isPrerelease"]]
    if newest not in proved:
        raise BackupError("The new backup isn't listed, so no old one was deleted")
    keep = set(proved[:KEEP]) | {newest}
    for r in mine:
        if r["tagName"] not in keep:
            delete(r["tagName"])
            print("deleted", r["tagName"])


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--rehearse", action="store_true")
    a.add_argument("--accept-rewrite", action="store_true")
    a = a.parse_args()
    if not a.rehearse and load_json(os.path.join(ROOT, "config", "mode.json"), {}).get("mode") != "live":
        print("Not live yet: backups start at Go live.")
        return
    try:
        backup(a.rehearse, a.accept_rewrite)
    except BackupError as ex:
        sys.exit(f"::error::{ex}. The older backups were left alone.")


if __name__ == "__main__":
    main()
