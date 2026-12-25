#!/usr/bin/env bash
# Run one repair script against the live database, safely (HIR-574). Called on the VM by
# .github/workflows/repair.yml through deploy/vm-ssh.sh, as root; never by hand in normal use.
#
# Why: repairing jobs already stored used to mean a person running a script on the server
# from the Mac. This lets an agent start the repair from GitHub, with the checks that make
# it safe to run without asking (AGENTS.md "What Chandler is asked", item 4).
#
# Does, in order, and stops at the first check that fails:
#   1. the script name is a plain file under scripts/ and the server's copy is the one the
#      workflow checked (same git blob), so a repair never runs an older version;
#   2. last night's backup exists: the marker backup.sh writes only after a good upload is
#      less than REPAIR_MAX_BACKUP_AGE_H hours old, AND the bucket holds a backup from that
#      date (asked with a date glob, never an unbounded listing: DECISIONS 2026-11-03);
#   3. a copy of the live database is made; the script's dry run runs on the copy (its
#      output is the list for the ticket), then the script runs for real on the copy, and
#      the run is refused if the copy has fewer jobs afterwards: it deletes jobs;
#   4. dry mode stops here. Apply mode takes a fresh backup, checks it landed, runs the
#      script with --apply on the live database and prints the job count before and after.
#
# Does NOT: delete a job (step 3 refuses), pick the script (the workflow does), or post
# anything (the workflow posts the output on the ticket).
#
# Exit: 0 done; 2 bad request; 3 no backup; 4 the script deletes jobs; 5 the server's
# script differs from main (the deploy has not caught up); 6 the live run lost jobs anyway
# (restore from the backup this run took); anything else is the script's own failure.
#
# Usage: repair-on-vm.sh <script.py> <dry|apply> <git blob sha of scripts/<script.py>>
set -euo pipefail

SCRIPT=${1:-}
MODE=${2:-}
BLOB=${3:-}

APP=${REPAIR_APP:-/opt/hiring-radar/app}
DB=${REPAIR_DB:-/var/lib/hiring-radar/hiring-radar.db}
MARKER=${REPAIR_MARKER:-/var/lib/hiring-radar/last-backup-ok}
BUCKET=${REPAIR_BUCKET:-gs://hiring-radar-512318-backups}
MAX_AGE_H=${REPAIR_MAX_BACKUP_AGE_H:-26}
ENVFILE=${REPAIR_ENVFILE:-/etc/hiring-radar.env}
PY=${REPAIR_PY:-$APP/.venv/bin/python}
OWNER=${REPAIR_OWNER-hiring-radar}            # empty in tests: run as the current user
BACKUP_CMD=${REPAIR_BACKUP_CMD:-systemctl start hiring-radar-backup.service}
LS_CMD=${REPAIR_LS_CMD:-gcloud storage ls}

say() { echo "→ $*"; }
stop() { local code=$1; shift; echo "STOPPED: $*"; exit "$code"; }

[[ "$SCRIPT" =~ ^[a-z0-9_]+\.py$ ]] || stop 2 "not a script name: '$SCRIPT'"
[[ "$MODE" == dry || "$MODE" == apply ]] || stop 2 "mode must be dry or apply, not '$MODE'"
[[ "$BLOB" =~ ^[0-9a-f]{40}$ ]] || stop 2 "not a git blob sha: '$BLOB'"
FILE="$APP/scripts/$SCRIPT"
[ -f "$FILE" ] && [ ! -L "$FILE" ] || stop 2 "no such script on the server: scripts/$SCRIPT"

# 1. Same script as the one the workflow checked. hash-object from / so no repository
# (and no ownership check) is involved: it hashes the bytes as git would.
have=$(cd / && git hash-object --no-filters "$FILE")
[ "$have" = "$BLOB" ] || stop 5 "the server's scripts/$SCRIPT is not the version on main yet (server $have, main $BLOB); wait for the deploy to finish and start again"

# Deprioritize repair work so live dashboard and MCP requests come first (HIR-1296).
bg_prefix=()
command -v nice >/dev/null 2>&1 && bg_prefix+=(nice -n 10)
if command -v ionice >/dev/null 2>&1 && ionice -c 3 true 2>/dev/null; then
  bg_prefix+=(ionice -c 3)
fi

# Run the script as the app's user with the app's settings, against the database given.
run_script() {  # <database> [--apply]
  local db=$1; shift
  (
    set -a; [ -r "$ENVFILE" ] && . "$ENVFILE"; set +a
    export HIRING_RADAR_DB="$db" PYTHONUNBUFFERED=1
    cd "$APP"
    if [ -n "$OWNER" ]; then
      HOME=$(getent passwd "$OWNER" | cut -d: -f6)
      export HOME
      ${bg_prefix[@]+"${bg_prefix[@]}"} runuser -u "$OWNER" -- "$PY" "scripts/$SCRIPT" "$@"
    else
      ${bg_prefix[@]+"${bg_prefix[@]}"} "$PY" "scripts/$SCRIPT" "$@"
    fi
  )
}

jobs_in() {  # <database> → number of stored jobs
  "$PY" - "$1" <<'EOF'
import sqlite3, sys
c = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True)
print(c.execute("SELECT COUNT(*) FROM job").fetchone()[0])
EOF
}

backup_age_ok() {  # prints the marker's date (YYYY-MM-DD) when it is fresh enough
  "$PY" - "$MARKER" "$MAX_AGE_H" <<'EOF'
import sys
from datetime import datetime, timezone
from pathlib import Path
p = Path(sys.argv[1])
if not p.is_file():
    sys.exit("no backup marker: backup.sh has never finished on this server")
raw = p.read_text().strip()
try:
    at = datetime.strptime(raw, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
except ValueError:
    sys.exit(f"backup marker unreadable: {raw!r}")
hours = (datetime.now(timezone.utc) - at).total_seconds() / 3600
if hours > float(sys.argv[2]):
    sys.exit(f"the last good backup finished {hours:.0f} hours ago ({raw})")
print(at.strftime("%Y-%m-%d"))
EOF
}

marker_stamp() { cat "$MARKER" 2>/dev/null || true; }

# 2. Last night's backup: the marker, then the bucket for that date.
say "checking last night's backup"
day=$(backup_age_ok 2>&1) || stop 3 "$day"
found=$($LS_CMD "$BUCKET/db/hiring-radar-${day}T*" 2>/dev/null | grep -c '\.db\.gz$' || true)
[ "${found:-0}" -ge 1 ] || stop 3 "the server says a backup finished on $day, but the bucket has no backup from that date"
say "backup from $day is in the bucket ($found file(s))"

# 3. Dry run and trial on a copy of the live database.
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
copy="$work/copy.db"
${bg_prefix[@]+"${bg_prefix[@]}"} "$PY" - "$DB" "$copy" <<'EOF'
import sqlite3, sys
src = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True)
dst = sqlite3.connect(sys.argv[2])
src.backup(dst)
dst.close()
EOF
if [ -n "$OWNER" ]; then chown -R "$OWNER" "$work"; fi

say "dry run of scripts/$SCRIPT (on a copy; nothing on the site changes)"
echo "----- dry run -----"
run_script "$copy"
echo "----- end of dry run -----"

before=$(jobs_in "$copy")
say "trial: applying it to the copy"
run_script "$copy" --apply > "$work/trial.log" 2>&1 || { cat "$work/trial.log"; stop 1 "the script failed when applied to the copy; nothing on the site changed"; }
after=$(jobs_in "$copy")
if [ "$after" -lt "$before" ]; then
  stop 4 "applied to a copy, this script left $after jobs out of $before: it deletes jobs, and deleting jobs is Chandler's call. Nothing on the site changed."
fi
say "trial ok: $before jobs before, $after after, none deleted"

if [ "$MODE" = dry ]; then
  echo "RESULT: dry run only; nothing on the site changed"
  exit 0
fi

# 4. Apply: a fresh backup first, then the real run.
old=$(marker_stamp)
say "taking a fresh backup before applying"
$BACKUP_CMD
new=$(marker_stamp)
[ -n "$new" ] && [ "$new" != "$old" ] || stop 3 "the fresh backup did not finish (its marker did not move); nothing on the site changed"
say "fresh backup done at $new"

live_before=$(jobs_in "$DB")
say "applying scripts/$SCRIPT to the live database"
echo "----- apply -----"
run_script "$DB" --apply
echo "----- end of apply -----"
live_after=$(jobs_in "$DB")
if [ "$live_after" -lt "$live_before" ]; then
  echo "RESULT: jobs before $live_before, after $live_after"
  stop 6 "the live run removed jobs although the trial did not; restore from the backup taken at $new"
fi
echo "RESULT: applied; jobs before $live_before, after $live_after; backup taken at $new"
