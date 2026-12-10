#!/usr/bin/env bash
# Read-only: how busy the server is and how long the app's start-up steps take.
# Run as root by the "Server health" workflow. Changes nothing.
APP=/opt/hiring-radar/app
PY=$APP/.venv/bin/python
as_app() { sudo -u hiring-radar -H "$@"; }
t() { local s=$(date +%s.%N); "$@" >/dev/null 2>&1; local rc=$?; printf '%6.1fs rc=%s  %s\n' "$(echo "$(date +%s.%N) - $s" | bc)" "$rc" "$*"; }

echo "== load, memory, disk"; uptime; nproc; free -m; df -h / /var/lib/hiring-radar | cat
echo "== swap in/out, io wait (3 samples)"; vmstat 1 3
echo "== busiest by cpu"; ps -eo pid,user,pcpu,pmem,rss,etimes,args --sort=-pcpu | cut -c1-150 | head -12
echo "== biggest by memory"; ps -eo pid,user,pcpu,pmem,rss,etimes,args --sort=-rss | cut -c1-150 | head -8
echo "== killed for memory lately"; journalctl -k --since "6 hours ago" --no-pager | grep -i "out of memory\|oom-kill" | tail -5
echo "== start-up steps, timed"
cd $APP
t as_app git -C $APP/app rev-parse --short HEAD
t as_app $PY -c "pass"
t as_app $PY -c "import sentry_sdk"
t as_app $PY -c "from app import mcp_usage"
t as_app $PY -c "from app import error_reports"
t as_app $PY -c "import app.__main__"
t as_app $PY -c "from app import api"
echo "== slowest imports of the command-line entry"
as_app $PY -X importtime -c "import app.__main__" 2>&1 | sort -t'|' -k2 -n | tail -15
echo "== database files"; ls -la /var/lib/hiring-radar/ | grep -i "\.db" | cat
echo "== ready for a restart of the whole server?"
for u in hiring-radar caddy; do printf '%-34s enabled=%s active=%s\n' "$u" "$(systemctl is-enabled $u 2>&1)" "$(systemctl is-active $u 2>&1)"; done
for t in hiring-radar-poll hiring-radar-poll-us hiring-radar-catch-up hiring-radar-caretaker hiring-radar-backup hiring-radar-telemetry-prune; do
  printf '%-34s timer enabled=%s  job now=%s\n' "$t" "$(systemctl is-enabled $t.timer 2>&1)" "$(systemctl is-active $t.service 2>&1)"
done
echo "-- swap comes back after a restart:"; grep -n swap /etc/fstab || echo "NO SWAP LINE IN /etc/fstab"
echo "-- units that failed:"; systemctl --failed --no-legend | cat
echo "-- settings file and certificates on the disk:"; ls -la /etc/hiring-radar.env | cat; sudo ls /var/lib/caddy/.local/share/caddy/certificates 2>&1 | head -3
echo "-- open reading batches (a restart must not lose one):"; sudo -u hiring-radar sqlite3 "file:/var/lib/hiring-radar/hiring-radar.db?mode=ro" "select name from sqlite_master where name like '%batch%'" 2>&1 | head
echo "-- last backups:"; journalctl -u hiring-radar-backup --since "2 days ago" --no-pager | grep -i "uploaded\|ok\|fail\|error\|gs://" | tail -4
echo "-- kernel and boot:"; uname -r; systemctl get-default; who -b
echo "== first restart since the last boot: what would be different"
echo "-- kernels installed (running: $(uname -r)):"; ls /boot/vmlinuz-* | cat
echo "-- restart asked for by an update:"; ls /var/run/reboot-required* 2>/dev/null || echo none
echo "-- packages waiting half-installed:"; dpkg --audit | head -5; echo "(end)"
echo "-- started by hand, not by the system (would not come back):"
ps -eo pid,ppid,user,etimes,args | awk '$2==1 && $3!="root" && $3!="caddy" && $3!="systemd+" && $3!="message+" && $3!="_chrony" && $3!="hiring-+"' | cut -c1-140 | head
echo "-- open reading batches right now:"
sudo -u hiring-radar sqlite3 "file:/var/lib/hiring-radar/hiring-radar.db?mode=ro" "select count(*) from extraction_batch" 2>&1 | head -3
echo "-- disk check wanted at boot:"; tune2fs -l "$(findmnt -no SOURCE /)" 2>/dev/null | grep -i "mount count\|check interval\|Filesystem state" | cat
echo "-- free space:"; df -h / | tail -1
