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
