#!/bin/sh
# Vercel "Ignored Build Step": exit 0 skips the deploy, exit 1 builds.
# Skip only when nothing but generated files (site/data, the feed) or comments (read live by
# api/comments.js, so they need no deploy), workflows, tests or docs changed since the LAST
# SUCCESSFUL deploy. Comparing with the previous deploy, not HEAD^, matters: a push of several
# commits (a ledger entry, then "Rebuild after catching up") ends with a data-only commit.
P="$VERCEL_GIT_PREVIOUS_SHA"
[ -n "$P" ] || { echo "No previous deploy known: building."; exit 1; }
git cat-file -e "$P^{commit}" 2>/dev/null || git fetch -q --depth=200 origin "$P" 2>/dev/null || true
git cat-file -e "$P^{commit}" 2>/dev/null || { echo "Previous deploy $P not in this clone: building."; exit 1; }
if git diff --quiet "$P" HEAD -- . ':(exclude)site/data' ':(exclude)site/feed.xml' ':(exclude)comments' ':(exclude).github' ':(exclude)tests' ':(exclude)docs'; then
  echo "Only generated files changed since $P: skipping (Vercel's build would make the same files)."; exit 0
fi
echo "Source or ledger changed since $P: building."; exit 1
