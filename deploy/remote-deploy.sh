#!/usr/bin/env bash
# Deploy the code already checked out in /opt/hiring-radar/app:
# backup → Python deps → frontend → systemd units → restart → smoke check.
# Run as root on the VM by the GitHub deploy workflow, after it has reset
# the checkout to the commit being deployed.
# Usage: sudo bash deploy/remote-deploy.sh /tmp/web-dist.tgz
set -euo pipefail

APP=/opt/hiring-radar/app
DIST_TARBALL=${1:?usage: remote-deploy.sh <web-dist.tgz>}
as_app() { sudo -u hiring-radar -H "$@"; }

echo "→ backup before deploy"
systemctl start hiring-radar-backup.service

echo "→ python deps"
as_app uv --directory "$APP" sync --frozen --no-dev

# Unpacked next to the live build and swapped in at once, so a page load during the
# deploy never finds the files missing (HIR-758). A bad unpack stops the deploy here,
# with the old build still serving.
echo "→ frontend"
as_app bash "$APP/deploy/install-dist.sh" "$APP/web" "$DIST_TARBALL"
rm -f "$DIST_TARBALL"

# The units in /etc are made to match the commit being deployed, one line per file in
# this log (HIR-310). Before the restart, so a changed hiring-radar.service is the one
# that starts. A failure here stops the deploy with the old API still running.
echo "→ systemd units"
bash "$APP/deploy/install-units.sh"

# The Caddyfile in the repo is the one that serves, so a change to it ships with the
# deploy. The live file holds the password hash, which the repo never sees: keep it, put
# the rest of the committed file around it, and reload only if Caddy accepts the result.
# Reloading is graceful: no request is dropped. Before the restart, so this deploy's own
# restart already waits for the app instead of answering 502 (Sentry, 4 Dec).
echo "→ caddy config"
LIVE=/etc/caddy/Caddyfile
auth_line=$(grep -E '^[[:space:]]+[^[:space:]#]+ \$2[aby]\$' "$LIVE" | head -1 || true)
if [ -n "$auth_line" ]; then
  user=$(echo "$auth_line" | awk '{print $1}'); hash=$(echo "$auth_line" | awk '{print $2}')
  tmp=$(mktemp)
  sed -e "s|^\([[:space:]]*\)chandler REPLACE_WITH_BCRYPT_HASH|\1$user $hash|" \
      "$APP/deploy/Caddyfile" > "$tmp"
  if grep -q REPLACE_WITH_BCRYPT_HASH "$tmp"; then
    echo "   ! placeholder not filled; live Caddy config left as it is" >&2
  elif cmp -s "$tmp" "$LIVE"; then
    echo "   unchanged"
  elif caddy validate --adapter caddyfile --config "$tmp" >/dev/null 2>&1; then
    install -m 644 -o root -g root "$tmp" "$LIVE"
    systemctl reload caddy
    echo "   updated and reloaded"
  else
    echo "   ! new Caddyfile does not validate; live Caddy config left as it is" >&2
  fi
  rm -f "$tmp"
else
  echo "   ! no password line in the live Caddyfile; left as it is" >&2
fi

# The privacy notice promises the server's logs (which hold visitors' addresses) are gone
# after 14 days (HIR-476). Installed only when it differs; then old files are removed now.
echo "→ log retention"
JOURNALD_CONF=/etc/systemd/journald.conf.d/hiring-radar-retention.conf
if cmp -s "$APP/deploy/journald-retention.conf" "$JOURNALD_CONF"; then
  echo "   unchanged"
else
  install -D -m 644 -o root -g root "$APP/deploy/journald-retention.conf" "$JOURNALD_CONF"
  systemctl restart systemd-journald
  journalctl --vacuum-time=14d >/dev/null 2>&1 || true
  echo "   installed"
fi

# The server's Sentry key, if the deploy passed one and the server has none (see deploy.yml).
# Before the restart, so the app starts with it; the polls and the catch-up read the same file.
SENTRY_KEY=${2:-}
ENV_FILE=${ENV_FILE:-/etc/hiring-radar.env}
if [ -n "$SENTRY_KEY" ] && [ -f "$ENV_FILE" ] && ! grep -q '^SENTRY_DSN=.' "$ENV_FILE"; then
  sed -i '/^SENTRY_DSN=$/d' "$ENV_FILE"
  printf 'SENTRY_DSN=%s\n' "$SENTRY_KEY" >> "$ENV_FILE"
  echo "→ error reports: key added to $ENV_FILE"
fi

echo "→ restart"
systemctl restart hiring-radar

echo "→ smoke check"
# Up to 4 minutes. While a collection is running the 1 GB server is short of memory and its
# disk is slow, and the app has taken 37 to 150 s to start (8 to 10 Dec); with a 60 s wait
# those deploys were marked failed although the app came up, and the robot visitor never ran.
# A clock, not a count of tries, and each try is cut off after 5 s (HIR-969): a server
# that accepted and never answered held the first try open until GitHub cut the job off.
if bash "$APP/deploy/wait-for-app.sh" http://127.0.0.1:8000/api/stats; then
  echo "✓ deployed $(as_app git -C "$APP" rev-parse --short HEAD)"
  exit 0
fi
journalctl -u hiring-radar -n 30 --no-pager >&2
exit 1
