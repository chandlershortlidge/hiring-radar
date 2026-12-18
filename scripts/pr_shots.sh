#!/usr/bin/env bash
# Before/after screenshots of a front-end PR, taken on this machine (HIR-711).
#
# Why: the "PR screenshots" workflow (.github/workflows/pr-demo.yml) has been switched off
# since 4 Dec 2026, so nothing posts screenshots on a PR by itself. A ticket that asks for
# before/after screenshots is met by running this and posting what it takes.
#
# Does: build the dashboard from origin/main ("before") and from this checkout ("after"),
# open both in one browser with the same data behind them, and keep only the views that
# differ — the same views and the same rules as the workflow (web/e2e/before-after.spec.js),
# desktop and phone. With --post N it also copies the pictures to the `pr-evidence` branch
# and writes one comment on PR N with them, labelled before and after.
#
# Data: the live site's, when SHOT_LIVE and SHOT_AUTH ("user:password") are set and the
# site can be reached; otherwise a throwaway database of made-up jobs
# (scripts/seed_demo.py) served on this machine. The comment says which.
#
# Does NOT: write to the live site (only GET /api requests are passed through), touch
# data/hiring-radar.db, or leave web/dist changed (both builds go to a temporary folder).
#
#   scripts/pr_shots.sh              # pictures in the folder it prints
#   scripts/pr_shots.sh --post 504   # ...and the comment on PR #504
set -euo pipefail

PR=""
if [ "${1:-}" = "--post" ]; then PR="${2:?--post needs a PR number}"; fi

ROOT=$(git rev-parse --show-toplevel)
WORK=$(mktemp -d)
OUT="${SHOT_OUT:-$WORK/out}"
PORT=""
# The demo server: uv's child as well as uv itself, found by its port.
cleanup() { if [ -n "$PORT" ]; then pkill -f "app serve --port $PORT" 2>/dev/null || true; fi; }
trap cleanup EXIT

[ -d "$ROOT/web/node_modules" ] || (cd "$ROOT/web" && npm ci --silent)

echo "Building before (origin/main) and after (this checkout)…"
git -C "$ROOT" fetch -q origin main
mkdir -p "$WORK/base"
git -C "$ROOT" archive origin/main web | tar -x -C "$WORK/base"
ln -s "$ROOT/web/node_modules" "$WORK/base/web/node_modules"
(cd "$WORK/base/web" && npx vite build --outDir "$WORK/before" --emptyOutDir >/dev/null)
(cd "$ROOT/web" && npx vite build --outDir "$WORK/after" --emptyOutDir >/dev/null)

if [ -n "${SHOT_LIVE:-}" ] && [ -n "${SHOT_AUTH:-}" ] \
   && curl -sf -o /dev/null -u "$SHOT_AUTH" "${SHOT_LIVE%/}/api/jobs?limit=1"; then
  DATA="live data"
  # Off the live site while the robot visitor is on it: both at once slow the site and fail
  # the robot on paths that are not broken (HIR-524). This waits only for a robot already
  # running; a robot starting mid-run cannot see a local run (HIR-1104).
  python3 "$ROOT/scripts/wait_for_quiet_site.py" --repo "$(gh api repos/:owner/:repo --jq .full_name)" --for robot || true
else
  echo "No live site (SHOT_LIVE / SHOT_AUTH unset or unreachable): using made-up demo jobs."
  DATA="made-up demo jobs (no live site from this machine)"
  export HIRING_RADAR_DB="$WORK/demo.db"
  (cd "$ROOT" && uv run python scripts/seed_demo.py >/dev/null)
  PORT=$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1])')
  (cd "$ROOT" && exec uv run python -m app serve --port "$PORT" >"$WORK/serve.log" 2>&1) &
  export SHOT_LIVE="http://127.0.0.1:$PORT" SHOT_AUTH="local:local"
  for _ in $(seq 60); do curl -sf -o /dev/null "$SHOT_LIVE/api/jobs?limit=1" && break; sleep 1; done
fi

# Playwright's own Chrome where it is installed; else the machine's.
if [ -z "${SHOT_CHROME:-}" ] && ! ls ~/.cache/ms-playwright/chromium-* >/dev/null 2>&1; then
  for c in google-chrome chromium chromium-browser \
           "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"; do
    if command -v "$c" >/dev/null 2>&1 || [ -x "$c" ]; then export SHOT_CHROME=$(command -v "$c" || echo "$c"); break; fi
  done
  [ -n "${SHOT_CHROME:-}" ] || (cd "$ROOT/web" && npx playwright install chromium)
fi

echo "Taking the screenshots (about 4 minutes)…"
code=0
(cd "$ROOT/web" && SHOT_BEFORE="$WORK/before" SHOT_AFTER="$WORK/after" SHOT_OUT="$OUT" \
  npx playwright test) || code=$?
rm -rf "$OUT/_playwright"

changed() { if [ -f "$OUT/$1/changed.json" ]; then python3 -c 'import json,sys; print(" ".join(json.load(open(sys.argv[1]))))' "$OUT/$1/changed.json"; fi; }
echo "Pictures in $OUT. Changed — desktop: $(changed desktop) | phone: $(changed phone)"
[ "$code" -eq 0 ] || echo "The run failed (a drawer did not open on this branch, or it stopped early); see above."

[ -n "$PR" ] || exit "$code"

REPO=$(gh api repos/:owner/:repo --jq .full_name)
SHA=$(git -C "$ROOT" rev-parse --short=7 HEAD)
DIR="pr-$PR/$SHA-local"
STORE="$WORK/store"
git clone -q --depth 1 --branch pr-evidence "https://github.com/$REPO.git" "$STORE"
# Only this commit's folder is replaced: an earlier comment on the PR links the pictures of
# its own commit, which must stay on the branch (HIR-1104).
rm -rf "$STORE/$DIR" && mkdir -p "$STORE/$DIR" && cp -r "$OUT/." "$STORE/$DIR/"
git -C "$STORE" add -A
git -C "$STORE" -c core.hooksPath=/dev/null commit -qm "PR #$PR screenshots at $SHA (taken locally)" || true
pushed=no
for i in 1 2 3 4 5; do
  if git -C "$STORE" push -q origin pr-evidence; then pushed=yes; break; fi
  git -C "$STORE" pull -q --rebase --depth 1 origin pr-evidence || true
  sleep $((i * 2))
done
# A comment whose pictures are not on the branch shows broken images: post none (HIR-1104).
if [ "$pushed" != yes ]; then
  echo "The pictures could not be pushed to the pr-evidence branch after 5 tries; no comment posted. They are in $OUT." >&2
  exit 1
fi

CODE="$code" DATA="$DATA" SHA="$SHA" BASE="https://raw.githubusercontent.com/$REPO/pr-evidence/$DIR" \
  "$ROOT/scripts/pr_shots_comment.sh" "$OUT" > "$WORK/body.md"
gh api -X POST "repos/$REPO/issues/$PR/comments" -F body=@"$WORK/body.md" --jq .html_url
exit "$code"
