#!/usr/bin/env bash
# Give the server more memory: stop it, change its size, start it, check it. About 5 minutes
# with the site offline. Run from a laptop where `gcloud` is logged in as the project owner;
# the deploy robot is not allowed to stop or resize the server, on purpose.
#
#   bash deploy/resize-server.sh --check      # change nothing; say whether it is safe to go
#   bash deploy/resize-server.sh --rehearse   # boot a throwaway copy at the new size; no downtime
#   bash deploy/resize-server.sh --go         # do it (refuses without a passed rehearsal)
#
# Why a rehearsal: `--go` is this server's first restart in weeks, and a restart also starts
# whatever kernel an update installed meanwhile. The rehearsal copies the disk, starts the
# copy at the new size with no internet address, and reads its boot log: it proves this disk
# boots, at this size, with the kernel it will pick, before the real server is touched.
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

case "$MODE" in --check|--rehearse|--go) ;; *) echo "usage: $0 --check | --rehearse | --go"; exit 2;; esac
REPO=${REPO:-chandlershortlidge/hiring-radar}
COPY=${COPY:-hiring-radar-rehearsal}
PASSED_FILE=${PASSED_FILE:-${TMPDIR:-/tmp}/hiring-radar-rehearsal-passed}

say()  { printf '\n→ %s\n' "$*"; }
ok()   { printf '   ok: %s\n' "$*"; }
stop() { printf '\nSTOPPED, nothing was changed: %s\n' "$*"; exit 1; }
g()    { gcloud --project "$PROJECT" "$@"; }
field() { g compute instances describe "$VM" --zone "$ZONE" --format="value($1)"; }
on_vm() { g compute ssh "$VM" --zone "$ZONE" --tunnel-through-iap --quiet \
  --strict-host-key-checking=no --ssh-key-expire-after=30m --command "$1" 2>/dev/null; }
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
BUSY=$(on_vm 'for u in hiring-radar-poll hiring-radar-poll-us hiring-radar-catch-up hiring-radar-caretaker hiring-radar-backup hiring-radar-telemetry-prune; do s=$(systemctl is-active $u.service); case $s in active|activating) echo $u;; esac; done; pgrep -f "[u]v .*sync|[r]emote-deploy.sh|[r]epair-on-vm" >/dev/null && echo a-deploy-or-repair; exit 0') \
  || stop "cannot log in to the server over IAP"
[ -z "$BUSY" ] || stop "busy right now: $(echo $BUSY). Wait until it finishes and run this again."
ok "no collection, backup, deploy or repair running"

say "no release is on its way to the server"
if command -v gh >/dev/null 2>&1; then
  MOVING=$(gh api "repos/$REPO/actions/runs?branch=main&per_page=20" \
    --jq '[.workflow_runs[] | select(.name=="CI" and (.status=="in_progress" or .status=="queued"))] | length' 2>/dev/null)
  [ "${MOVING:-0}" = "0" ] || stop "a release is running on GitHub right now. Wait until it is done (about 25 minutes)."
  ok "none"
else
  ok "skipped (no gh on this laptop); the server itself shows no deploy running"
fi

say "the server is set up to come back by itself"
READY=$(on_vm 'p=0; for u in hiring-radar caddy hiring-radar-poll.timer hiring-radar-poll-us.timer hiring-radar-catch-up.timer hiring-radar-backup.timer hiring-radar-caretaker.timer; do [ "$(systemctl is-enabled $u 2>/dev/null)" = enabled ] || { echo "not-enabled:$u"; p=1; }; done; grep -q "^/swapfile .*swap" /etc/fstab || { echo no-swap-in-fstab; p=1; }; [ -s /etc/hiring-radar.env ] || { echo no-settings-file; p=1; }; exit 0')
[ -z "$READY" ] || stop "would not come back cleanly: $(echo $READY)"
ok "app, proxy, timers and swap all start on boot"

say "this account may do every step, including putting things back"
NEED='["compute.instances.get","compute.instances.stop","compute.instances.start","compute.instances.setMachineType","compute.instances.create","compute.instances.delete","compute.instances.getSerialPortOutput","compute.disks.create","compute.disks.createSnapshot","compute.snapshots.create","compute.snapshots.get","compute.snapshots.delete","compute.snapshots.useReadOnly","compute.subnetworks.use","iam.serviceAccounts.actAs"]'
HAVE=$(curl -s -m 30 -X POST -H "Authorization: Bearer $(gcloud auth print-access-token 2>/dev/null)" \
  -H "Content-Type: application/json" -d "{\"permissions\": $NEED}" \
  "https://cloudresourcemanager.googleapis.com/v1/projects/$PROJECT:testIamPermissions")
MISSING=$(python3 -c 'import json,sys; need=json.loads(sys.argv[1]); have=set(json.loads(sys.argv[2] or "{}").get("permissions",[])); print(" ".join(p for p in need if p not in have))' "$NEED" "$HAVE" 2>/dev/null || echo "could-not-check")
if echo "$HAVE" | grep -q '"error"'; then
  stop "could not ask Google which rights $ACCOUNT holds: $(echo "$HAVE" | tr -s ' \n' ' ' | cut -c1-400)"
fi
[ -z "$MISSING" ] || stop "$ACCOUNT is missing rights it needs: $MISSING"
ok "all $(echo "$NEED" | tr ',' '\n' | wc -l) rights present"

if [ "$MODE" = "--check" ]; then
  printf '\nCHECK PASSED. Nothing was changed. Next: bash deploy/resize-server.sh --rehearse\n'
  exit 0
fi

# ------------------------------------------------------------------------- the rehearsal
if [ "$MODE" = "--rehearse" ]; then
  RSNAP="hiring-radar-rehearsal-$(date -u +%Y%m%d-%H%M)"
  tidy() {
    g compute instances delete "$COPY" --zone "$ZONE" --quiet >/dev/null 2>&1
    g compute snapshots delete "$RSNAP" --quiet >/dev/null 2>&1
  }
  rm -f "$PASSED_FILE"
  say "copying the disk (the real server keeps running)"
  g compute disks snapshot "$DISK" --zone "$ZONE" --snapshot-names "$RSNAP" --quiet \
    || stop "could not copy the disk"
  ok "$RSNAP"

  say "starting a throwaway copy at $NEW, with no internet address"
  g compute instances create "$COPY" --zone "$ZONE" --machine-type "$NEW" \
    --create-disk="boot=yes,auto-delete=yes,source-snapshot=$RSNAP" \
    --network-interface=no-address --no-service-account --no-scopes \
    --shielded-secure-boot --shielded-vtpm --shielded-integrity-monitoring --quiet \
    || { tidy; stop "could not start the copy (the real server was not touched)"; }

  say "reading the copy's boot log (up to 6 minutes)"
  # `grep -q <<< "$LOG"`, not `echo "$LOG" | grep -q`: with pipefail a long log breaks the
  # pipe when grep stops at the first match, and the match reads as a miss (13 Dec).
  LOG=""; UP=0; T=0
  while [ "$T" -lt 360 ]; do
    LOG=$(g compute instances get-serial-port-output "$COPY" --zone "$ZONE" 2>/dev/null)
    grep -q "Started hiring-radar.service" <<< "$LOG" && grep -q " login: " <<< "$LOG" && { UP=1; break; }
    grep -qi "kernel panic\|emergency mode\|Failed to start hiring-radar.service" <<< "$LOG" && break
    T=$((T + 10)); sleep 10
  done
  KERNEL=$(echo "$LOG" | sed -n 's/.*Linux version \([^ ]*\).*/\1/p' | head -1)
  MEMK=$(echo "$LOG" | sed -n 's/.*Memory: [0-9]*K\/\([0-9]*\)K available.*/\1/p' | head -1)
  echo "   kernel it booted: ${KERNEL:-not seen}"
  echo "   memory it saw: $(( ${MEMK:-0} / 1024 )) MB"
  echo "$LOG" | grep -o "Started caddy.service[^.]*\|Started hiring-radar.service[^.]*\|Activated swap[^.]*\|Reached target multi-user[^.]*\|Reached target graphical[^.]*" | sort -u | sed 's/^/   /'

  say "removing the copy"
  tidy; ok "copy and its snapshot deleted"

  if [ "$UP" = 1 ] && [ "$(( ${MEMK:-0} / 1024 ))" -ge 1800 ]; then
    date -u +%s > "$PASSED_FILE"
    printf '\nREHEARSAL PASSED: a copy of this disk boots at %s on kernel %s and starts the app.\n' "$NEW" "$KERNEL"
    printf 'The real server was not touched. To do it: bash deploy/resize-server.sh --go\n'
    exit 0
  fi
  printf '\nREHEARSAL FAILED. The real server was not touched and is still running as before.\n'
  echo "Last lines of the copy's boot log:"; echo "$LOG" | tail -25
  exit 1
fi

say "a rehearsal passed in the last 24 hours"
if [ "${SKIP_REHEARSAL:-0}" = 1 ]; then
  ok "skipped on request (SKIP_REHEARSAL=1)"
else
  WHEN=$(cat "$PASSED_FILE" 2>/dev/null || echo 0)
  [ $(( $(date -u +%s) - WHEN )) -lt 86400 ] || stop "no passed rehearsal on this laptop. Run: bash deploy/resize-server.sh --rehearse"
  ok "yes"
fi

# ---------------------------------------------------------------------------- the change
say "fresh database backup to the bucket (the site stays up)"
NEWEST=$(on_vm 'sudo systemctl start hiring-radar-backup.service && sudo journalctl -u hiring-radar-backup --since "-15 min" --no-pager | grep -o "backup ok: .*" | tail -1')
[ -n "$NEWEST" ] || stop "the backup failed. Not touching the server without one."
ok "${NEWEST#backup ok: }"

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
wait_for 240 vm_answers && ok "yes" || {
  bad "no login after 4 minutes. Last lines of its boot log:"
  g compute instances get-serial-port-output "$VM" --zone "$ZONE" 2>/dev/null | tail -15
}

say "memory, swap, app and proxy"
REPORT=$(on_vm 'echo "kernel=$(uname -r)"; echo "memory_mb=$(free -m | awk "/^Mem:/{print \$2}")"; echo "swap_mb=$(free -m | awk "/^Swap:/{print \$2}")"; echo "app=$(systemctl is-active hiring-radar)"; echo "proxy=$(systemctl is-active caddy)"; echo "failed_units=$(systemctl --failed --no-legend | wc -l)"')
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
