#!/usr/bin/env bash
# Deploy the code already checked out in /opt/hiring-radar/app:
# backup → Python deps → frontend → systemd units → web server config → restart →
# smoke check → web server check.
# Run as root on the VM by the GitHub deploy workflow, after it has reset
# the checkout to the commit being deployed.
# Usage: sudo bash deploy/remote-deploy.sh /tmp/web-dist.tgz
set -euo pipefail

APP=${APP:-/opt/hiring-radar/app}
DIST_TARBALL=${1:?usage: remote-deploy.sh <web-dist.tgz>}
as_app() { sudo -u hiring-radar -H "$@"; }

caddy_installed=no
caddy_checked=no
caddy_log=""
cleanup_on_exit() {
  rm -f "$caddy_log"
  if [ "$caddy_installed" = yes ] && [ "$caddy_checked" != yes ]; then
    echo "   ! deploy stopped before the new web server config was checked; putting the previous one back" >&2
    bash "$APP/deploy/install-caddyfile.sh" --restore || true
  fi
}
trap cleanup_on_exit EXIT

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

# The web server's config is made to match deploy/Caddyfile, keeping the password hash
# already on the server, which the repo never sees (HIR-473). Caddy checks the file before
# it is installed; the server's previous copy is kept as the undo. Reloading is graceful:
# no request is dropped. Before the restart, so this deploy's own restart already waits for
# the app instead of answering 502 (Sentry, 4 Dec). A failure here stops the deploy with the
# old config and the old API still running; if a later step fails before the web server
# check passes, the EXIT trap puts the previous config back so an unchecked config is never
# left live (HIR-1092).
echo "→ web server config"
caddy_log=$(mktemp)
bash "$APP/deploy/install-caddyfile.sh" | tee "$caddy_log"
if grep -q '^installed  Caddyfile' "$caddy_log"; then caddy_installed=yes; fi
rm -f "$caddy_log"

# The privacy notice promises the server's logs (which hold visitors' addresses) are gone
# after 14 days (HIR-476). Installed only when it differs; then old files are removed now.
echo "→ log retention"
JOURNALD_CONF=${JOURNALD_CONF:-/etc/systemd/journald.conf.d/hiring-radar-retention.conf}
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
if ! bash "$APP/deploy/wait-for-app.sh" http://127.0.0.1:8000/api/stats; then
  journalctl -u hiring-radar -n 30 --no-pager >&2
  exit 1
fi

# A new web server config passed Caddy's own check, but that does not prove the password
# still guards the admin page or that the API and MCP server are healthy through Caddy.
# Ask Caddy itself on every deploy: reject 5xx/000 on /mcp and non-200 on /api/stats;
# when Caddyfile changed, also verify /admin answers 401 and restore the previous config
# on any failure (HIR-473, HIR-1305).
SITE=hiringradar.app
via_caddy() { curl -s -o /dev/null -w '%{http_code}' --max-time 10 \
                --resolve "$SITE:443:127.0.0.1" "https://$SITE$1" || true; }
if [ "$caddy_installed" = yes ]; then
  echo "→ web server check"
  admin=$(via_caddy /admin); mcp=$(via_caddy /mcp); stats=$(via_caddy /api/stats)
  echo "   /admin answers $admin (want 401), /mcp answers $mcp (want non-401/non-5xx), /api/stats answers $stats (want 200)"
  if [ "$admin" != 401 ] || [ "$mcp" = 401 ] || [ "$mcp" = 000 ] || [[ "$mcp" == 5* ]] || [ "$stats" != 200 ]; then
    echo "   ! the new web server config breaks the password, /api/stats, or the MCP server; putting the previous one back" >&2
    caddy_checked=yes
    bash "$APP/deploy/install-caddyfile.sh" --restore
    exit 1
  fi
  caddy_checked=yes
else
  echo "→ live health check"
  stats=$(via_caddy /api/stats); mcp=$(via_caddy /mcp)
  echo "   /api/stats answers $stats (want 200), /mcp answers $mcp (want non-401/non-5xx)"
  if [ "$stats" != 200 ] || [ "$mcp" = 401 ] || [ "$mcp" = 000 ] || [[ "$mcp" == 5* ]]; then
    echo "   ! live health check through Caddy failed (/api/stats=$stats, /mcp=$mcp)" >&2
    journalctl -u hiring-radar -n 30 --no-pager >&2
    exit 1
  fi
fi

echo "✓ deployed $(as_app git -C "$APP" rev-parse --short HEAD)"
