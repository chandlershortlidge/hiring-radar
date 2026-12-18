#!/usr/bin/env bash
# Wait for the restarted app to answer, for at most WAIT_SECONDS in all (HIR-969).
# Exit 0 as soon as the URL answers 2xx; exit 1 when the deadline passes.
#
# Each try is cut off after TRY_SECONDS: a server that accepts the connection and never
# answers used to hold the first try open until GitHub cut the whole deploy job off, which
# it reports as "cancelled", so nothing was rolled back. The limit is a clock, not a count
# of tries: 240 tries that each wait 5 s would be 24 minutes, not 4.
#
# Usage: wait-for-app.sh [url]
#   WAIT_SECONDS  total wait (default 240: the app has taken up to 150 s to start, 8-10 Dec)
#   TRY_SECONDS   longest a single request may take (default 5)
#   PAUSE_SECONDS pause between tries (default 1)
set -uo pipefail

URL=${1:-http://127.0.0.1:8000/api/stats}
WAIT=${WAIT_SECONDS:-240}
TRY=${TRY_SECONDS:-5}
PAUSE=${PAUSE_SECONDS:-1}

# SECONDS counts whole wall-clock seconds, so its first tick can come at any moment
# after the start: SECONDS + WAIT alone may end almost a second early (a 2 s wait gave
# up after 1.0 s in CI on PR 756). One second more makes the wait at least WAIT.
deadline=$((SECONDS + WAIT + 1))
while :; do
  left=$((deadline - SECONDS))
  [ "$left" -gt 0 ] || break
  try=$TRY; [ "$left" -lt "$try" ] && try=$left
  if curl -fsS -o /dev/null --connect-timeout "$try" --max-time "$try" "$URL"; then
    exit 0
  fi
  sleep "$PAUSE"
done
echo "✗ app did not answer $URL within ${WAIT}s" >&2
exit 1
