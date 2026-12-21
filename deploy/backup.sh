#!/usr/bin/env bash
# Nightly backup: consistent SQLite snapshot → integrity check → gzip → Cloud Storage.
set -euo pipefail

DB=/var/lib/hiring-radar/hiring-radar.db
BUCKET=gs://hiring-radar-512318-backups
STAMP=$(date -u +%Y-%m-%dT%H%M%SZ)
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

sqlite3 "$DB" ".backup '$TMP/hiring-radar.db'"
# Visitor-address hashes expire after an hour and must not be kept in long-lived backups (HIR-1169).
# Strip them from the snapshot copy (never the live DB) and VACUUM so deleted pages are cleared.
if [ "$(sqlite3 "$TMP/hiring-radar.db" "SELECT count(*) FROM sqlite_master WHERE type='table' AND name='login_address';")" = "1" ]; then
  sqlite3 "$TMP/hiring-radar.db" "DELETE FROM login_address; VACUUM;"
fi
[ "$(sqlite3 "$TMP/hiring-radar.db" 'PRAGMA integrity_check;')" = "ok" ] \
  || { echo "integrity check failed" >&2; exit 1; }
gzip "$TMP/hiring-radar.db"
gcloud storage cp "$TMP/hiring-radar.db.gz" "$BUCKET/db/hiring-radar-$STAMP.db.gz"
echo "backup ok: $BUCKET/db/hiring-radar-$STAMP.db.gz"
# The uploaded object's name, for the merge log: the deploy prints it so every merge's
# tag says which backup was taken just before it went live (HIR-597).
echo "$BUCKET/db/hiring-radar-$STAMP.db.gz" > /var/lib/hiring-radar/last-backup-name
# Last step, reached only after the upload succeeded: the morning check reads this time
# and posts "needs you now" when it is missing or over a day old (HIR-114).
date -u +%Y-%m-%dT%H:%M:%SZ > /var/lib/hiring-radar/last-backup-ok
