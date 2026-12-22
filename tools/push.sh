#!/bin/bash
# Commit and push from a workflow without losing anyone's work when main moved meanwhile.
# Usage: tools/push.sh "commit message" path...
# Generated files (site/data, feed) take main's copy during the rebase and are rebuilt
# afterwards; a clash in the log itself (events/) stops the push, so nothing is overwritten.
msg="$1"; shift
git config user.name "Orbis-Cap"; git config user.email "367696448+Orbis-Cap@users.noreply.github.com"
git config merge.ours.driver true
# One path at a time: git add refuses the whole list when a single path doesn't exist, which would save nothing
for p in "$@"; do git add -A -- "$p" 2>/dev/null; done
git diff --cached --quiet && { echo "nothing to commit"; exit 0; }
git commit -q -m "$msg"
for t in 1 2 3 4 5; do
  # Generated files left uncommitted (a build that wasn't part of this commit) must not block the
  # rebase: drop them; they are rebuilt below from the caught-up log.
  git checkout -q -- site/data site/feed.xml 2>/dev/null; git clean -fdq site/data 2>/dev/null
  # --autostash: a file a step rewrote but this push doesn't carry (e.g. the model list) is set
  # aside and put back, so it can never block the record from being saved.
  if out=$(git pull --rebase --autostash -q origin main 2>&1); then
    # A clean text rebase can still leave the hash chain wrong if two writers ever appended at once.
    if [ -f tools/tri.py ] && ! python3 tools/tri.py verify; then
      echo "the log's hash chain does not verify after catching up with main: not pushing"; exit 1
    fi
    if [ -f tools/tri.py ]; then
      python3 tools/tri.py build >/dev/null 2>&1 && git add -A site/data site/feed.xml && \
        (git diff --cached --quiet || git commit -q -m "Rebuild after catching up with main [skip ci]")
    fi
    git push -q origin HEAD:main && { echo "pushed"; exit 0; }
  else
    echo "could not catch up with main: not pushing. git said:"; echo "$out"
    git status --short | head -20; git rebase --abort 2>/dev/null; exit 1
  fi
  sleep $((t * 4))
done
echo "GitHub refused the push five times: not saved"
exit 1
