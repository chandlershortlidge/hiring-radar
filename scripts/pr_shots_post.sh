#!/usr/bin/env bash
# Puts the pictures of one screenshot run on the `pr-evidence` branch and writes one comment
# on the PR with them (HIR-711, HIR-1104). Called by scripts/pr_shots.sh --post; its own
# file so the tests can run it against a local repository (HIR-1211).
#
#   pr_shots_post.sh OUT PR      env: CODE (the run's exit code), DATA (whose data), ROOT
#
# Posts nothing, and fails, unless the pictures are on the branch: a comment whose pictures
# are missing shows broken images. Every post gets a folder of its own, also a second post
# at the same commit, so an earlier comment keeps the pictures it links.
#
# PR_SHOTS_STORE_URL replaces the branch's GitHub address (the tests use a local one).
set -euo pipefail

OUT="${1:?pictures folder}"
PR="${2:?PR number}"
CODE="${CODE:-0}"
DATA="${DATA:?DATA names whose data the pictures show}"
ROOT="${ROOT:-$(git rev-parse --show-toplevel)}"
HERE=$(cd "$(dirname "$0")" && pwd)
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

REPO=$(gh api repos/:owner/:repo --jq .full_name)
SHA=$(git -C "$ROOT" rev-parse --short=7 HEAD)
STORE="$WORK/store"
git clone -q --depth 1 --branch pr-evidence "${PR_SHOTS_STORE_URL:-https://github.com/$REPO.git}" "$STORE"

# A folder no earlier post used: the commit, the time, and a number if both are taken.
DIR="pr-$PR/$SHA-local-$(date -u +%Y%m%d-%H%M%S)"
n=1
while [ -e "$STORE/$DIR" ]; do n=$((n + 1)); DIR="pr-$PR/$SHA-local-$(date -u +%Y%m%d-%H%M%S)-$n"; done
mkdir -p "$STORE/$DIR" && cp -r "$OUT/." "$STORE/$DIR/"
git -C "$STORE" add -A
# Nothing to save only when the run left no files (no change and nothing written); then the
# comment links no pictures. Anything else must be saved, or no comment is posted.
if ! git -C "$STORE" diff --cached --quiet; then
  if ! git -C "$STORE" -c core.hooksPath=/dev/null commit -qm "PR #$PR screenshots at $SHA (taken locally)"; then
    echo "The pictures could not be saved on the pr-evidence branch (the commit failed); no comment posted. They are in $OUT." >&2
    exit 1
  fi
fi
pushed=no
for i in 1 2 3 4 5; do
  if git -C "$STORE" push -q origin pr-evidence; then pushed=yes; break; fi
  git -C "$STORE" pull -q --rebase --depth 1 origin pr-evidence || true
  sleep $((i * 2))
done
if [ "$pushed" != yes ]; then
  echo "The pictures could not be pushed to the pr-evidence branch after 5 tries; no comment posted. They are in $OUT." >&2
  exit 1
fi

CODE="$CODE" DATA="$DATA" SHA="$SHA" BASE="https://raw.githubusercontent.com/$REPO/pr-evidence/$DIR" \
  "$HERE/pr_shots_comment.sh" "$OUT" > "$WORK/body.md"
gh api -X POST "repos/$REPO/issues/$PR/comments" -F body=@"$WORK/body.md" --jq .html_url
