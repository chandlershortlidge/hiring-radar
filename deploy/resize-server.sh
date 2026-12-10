#!/usr/bin/env bash
# Give the server more memory: stop it, change its size, start it, check it. About 5 minutes
# with the site offline. Run from a laptop where `gcloud` is logged in as the project owner;
# the deploy robot is not allowed to stop or resize the server, on purpose.
#
#   bash deploy/resize-server.sh --check     # change nothing; say whether it is safe to go
#   bash deploy/resize-server.sh --go        # do it
#
# Does: a fresh database backup to the bucket, stop, a snapshot of the whole disk, change the
# size, start, then checks (memory, swap, app, proxy, the public site, same address).
# If the server will not start at the new size it is put back to the old size and started.
# Does NOT: change the disk, the address, any setting on the server, or delete anything.
# Safe to run twice: a server already at the new size is only checked, and if the laptop
# lost its connection while the server was stopped, `--go` again picks up from there.
set -uo pipefail

MODE=${1:-}
PROJECT=${PROJECT:-hiring-radar-512318}
ZONE=${ZONE:-europe-west3-a}
VM=${VM:-hiring-radar}
NEW=${NEW:-e2-small}
SITE=${SITE:-https://hiringradar.app}
BUCKET=${BUCKET:-gs://hiring-radar-512318-backups/db}
SNAP="hiring-radar-before-resize-$(date -u +%Y%m%d-%H%M)"

[ "$MODE" = "--check" ] || [ "$MODE" = "--go" ] || { echo "usage: $0 --check | --go"; exit 2; }

say()  { printf '\n→ %s\n' "$*"; }
ok()   { printf '   ok: %s\n' "$*"; }
stop() { printf '\nSTOPPED, nothing was changed: %s\n' "$*"; exit 1; }
g()    { gcloud --project "$PROJECT" "$@"; }
field() { g compute instances describe "$VM" --zone "$ZONE" --format="value($1)"; }
on_vm() { g compute ssh "$VM" --zone "$ZONE" --tunnel-through-iap --quiet --command "$1" 2>/dev/null; }
site_ok() { [ "$(curl -s -o /dev/null -m 20 -w '%{http_code}' "$SITE/api/stats")" = "200" ]; }
wait_for() { # wait_for <seconds> <command...>: true as soon as the command passes
  local limit=$1; shift; local t=0
  until "$@"; do t=$((t + 5)); [ "$t" -ge "$limit" ] && return 1; sleep 5; done
}
status_is() { [ "$(field status)" = "$1" ]; }
vm_answers() { on_vm true; }

# ---------------------------------------------------------------- checks that change nothing
say "who is logged in"
ACCOUNT=$(gcloud config get-value account 2>/dev/null)
[ -n "$ACCOUNT" ] || stop "gcloud has no account. Run: gcloud auth login"
ok "$ACCOUNT"

say "the server as it is now"
STATUS=$(field status) || stop "cannot read the server; is $ACCOUNT allowed on $PROJECT?"
OLD=$(field machineType); OLD=${OLD##*/}
IP=$(field 'networkInterfaces[0].accessConfigs[0].natIP')
DISK=$(field 'disks[0].source'); DISK=${DISK##*/}
ok "status $STATUS, size $OLD, address $IP, disk $DISK"

if [ "$OLD" = "$NEW" ] && [ "$STATUS" = "RUNNING" ]; then
  say "already $NEW; checking it only"
  on_vm "free -m | sed -n 2p; swapon --show=NAME,SIZE --noheadings; systemctl is-active hiring-radar caddy"
  site_ok && ok "the site answers" || stop "the site does not answer at $SITE"
  exit 0
fi
RESUME=0
if [ "$STATUS" = "TERMINATED" ] && [ "$MODE" = "--go" ]; then
  say "the server is stopped (an earlier run was cut off); picking up from there"
  RESUME=1
  [ "$OLD" = "$NEW" ] && OLD=e2-micro
elif [ "$STATUS" != "RUNNING" ]; then
  stop "the server is $STATUS, not RUNNING. Look at it in the console first."
fi

if [ "$RESUME" = 0 ]; then

say "the address is reserved, so it survives a stop"
RESERVED=$(g compute addresses list --filter="address=$IP AND status=IN_USE" --format="value(name)")
[ -n "$RESERVED" ] || stop "address $IP is not a reserved one; a stop would change it and break the site's name."
ok "$RESERVED"

say "$NEW is offered in $ZONE"
g compute machine-types describe "$NEW" --zone "$ZONE" --format="value(name,memoryMb)" >/dev/null \
  || stop "$NEW is not offered in $ZONE"
ok "yes"

say "the site answers now"
site_ok || stop "$SITE does not answer before we start. Fix that first."
ok "yes"

say "nothing is running on the server that a stop would cut off"
BUSY=$(on_vm 'for u in hiring-radar-poll hiring-radar-poll-us hiring-radar-catch-up hiring-radar-caretaker hiring-radar-backup hiring-radar-telemetry-prune; do s=$(systemctl is-active $u.service); case $s in active|activating) echo $u;; esac; done; pgrep -f "uv .*sync|remote-deploy.sh|repair-on-vm" >/dev/null && echo a-deploy-or-repair') \
  || stop "cannot log in to the server over IAP"
[ -z "$BUSY" ] || stop "busy right now: $(echo $BUSY). Wait until it finishes and run this again."
ok "no collection, backup, deploy or repair running"

say "the server is set up to come back by itself"
READY=$(on_vm 'p=0; for u in hiring-radar caddy hiring-radar-poll.timer hiring-radar-poll-us.timer hiring-radar-catch-up.timer hiring-radar-backup.timer hiring-radar-caretaker.timer; do [ "$(systemctl is-enabled $u 2>/dev/null)" = enabled ] || { echo "not-enabled:$u"; p=1; }; done; grep -q "^/swapfile .*swap" /etc/fstab || { echo no-swap-in-fstab; p=1; }; [ -s /etc/hiring-radar.env ] || { echo no-settings-file; p=1; }; exit 0')
[ -z "$READY" ] || stop "would not come back cleanly: $(echo $READY)"
ok "app, proxy, timers and swap all start on boot"

if [ "$MODE" = "--check" ]; then
  printf '\nCHECK PASSED. Nothing was changed. To do it: bash deploy/resize-server.sh --go\n'
  exit 0
fi

# ---------------------------------------------------------------------------- the change
say "fresh database backup to the bucket (the site stays up)"
on_vm 'sudo systemctl start hiring-radar-backup.service' \
  || stop "the backup failed. Not touching the server without one."
NEWEST=$(g storage ls "$BUCKET/hiring-radar-$(date -u +%Y-%m-%d)*" 2>/dev/null | tail -1)
[ -n "$NEWEST" ] || stop "no backup from today in $BUCKET"
ok "$NEWEST"

say "stopping the server (the site is offline from here)"
g compute instances stop "$VM" --zone "$ZONE" --quiet || true
wait_for 300 status_is TERMINATED || {
  echo "   it did not stop within 5 minutes. Status: $(field status)"
  echo "   Its size was not changed. If it is RUNNING the site is up; check $SITE."
  echo "   If it is STOPPING, wait a minute and run --go again; it picks up from there."
  exit 1
}
ok "stopped"
fi  # end of the part skipped when picking up a stopped server
T0=$(date +%s)

start_it() { g compute instances start "$VM" --zone "$ZONE" --quiet && wait_for 180 status_is RUNNING; }
put_back() {
  echo "   putting the size back to $OLD and starting"
  g compute instances set-machine-type "$VM" --zone "$ZONE" --machine-type "$OLD" --quiet
  start_it || { echo "   START IT BY HAND NOW: console → Compute Engine → $VM → Start"; exit 1; }
  wait_for 300 site_ok && echo "   back on $OLD and the site answers. Nothing else changed." \
    || echo "   back on $OLD but the site does not answer yet; check $SITE in a minute."
  exit 1
}

say "snapshot of the whole disk, while it is stopped"
NOW_SIZE=$(field machineType); NOW_SIZE=${NOW_SIZE##*/}
if [ "$RESUME" = 1 ] && [ "$NOW_SIZE" = "$NEW" ]; then
  ok "skipped: the earlier run got past this step"
elif g compute disks snapshot "$DISK" --zone "$ZONE" --snapshot-names "$SNAP" --quiet; then
  ok "$SNAP"
else
  echo "   the snapshot failed; starting the server again unchanged"
  put_back
fi

say "changing the size: $OLD → $NEW"
g compute instances set-machine-type "$VM" --zone "$ZONE" --machine-type "$NEW" --quiet || put_back
ok "set"

say "starting"
start_it || { echo "   first start failed; one more try"; sleep 20; start_it; } || put_back
ok "running"

# ---------------------------------------------------------------------------- the checks
FAILED=0
bad() { printf '   PROBLEM: %s\n' "$*"; FAILED=1; }

say "same address"
NOW_IP=$(field 'networkInterfaces[0].accessConfigs[0].natIP')
[ "$NOW_IP" = "$IP" ] && ok "$IP" || bad "address is now $NOW_IP, was $IP"

say "the server lets us in"
wait_for 240 vm_answers && ok "yes" || bad "no login after 4 minutes"

say "memory, swap, app and proxy"
REPORT=$(on_vm 'echo "memory_mb=$(free -m | awk "/^Mem:/{print \$2}")"; echo "swap_mb=$(free -m | awk "/^Swap:/{print \$2}")"; echo "app=$(systemctl is-active hiring-radar)"; echo "proxy=$(systemctl is-active caddy)"; echo "failed_units=$(systemctl --failed --no-legend | wc -l)"')
echo "$REPORT" | sed 's/^/   /'
MEM=$(echo "$REPORT" | sed -n 's/^memory_mb=//p')
[ "${MEM:-0}" -ge 1800 ] || bad "memory is ${MEM:-unknown} MB, expected about 1970"
echo "$REPORT" | grep -q '^swap_mb=[1-9]' || bad "swap is off"
echo "$REPORT" | grep -q '^app=active' || bad "the app is not running"
echo "$REPORT" | grep -q '^proxy=active' || bad "the proxy is not running"

say "the public site"
wait_for 300 site_ok && ok "$SITE answers" || bad "$SITE does not answer after 5 minutes"

printf '\nOffline for about %s seconds.\n' "$(( $(date +%s) - T0 ))"
if [ "$FAILED" = 0 ]; then
  echo "DONE. The server is $NEW. Snapshot $SNAP can be deleted in a week."
else
  echo "FINISHED WITH PROBLEMS, listed above. The server is $NEW and running."
  echo "To go back: stop it, set size $OLD, start it; or restore snapshot $SNAP."
  exit 1
fi
