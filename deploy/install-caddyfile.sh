#!/usr/bin/env bash
# Make the web server's config match deploy/Caddyfile, keeping the password hash that is
# already on the server (HIR-473).
#
# The committed Caddyfile carries REPLACE_WITH_BCRYPT_HASH where the password goes; the
# server's copy carries the real bcrypt hash, which the repo never sees. This script puts
# the server's user name and hash into the committed file and installs the result, only
# after Caddy itself has accepted it. One line in the deploy log says what happened:
#
#   same       Caddyfile
#   installed  Caddyfile (differed from the server's copy)
#
# Before installing, the server's file is copied to <destination>.before-deploy (one copy,
# overwritten each time): that is the undo. If Caddy refuses to reload, the copy is put
# back at once. Every refusal exits non-zero and leaves the server's file as it was:
#   - no file at <destination>, or no password line in it (nothing to keep);
#   - the placeholder is still in the result;
#   - `caddy validate` rejects the result.
#
# `--restore` puts <destination>.before-deploy back and reloads Caddy. remote-deploy.sh
# runs it when the site no longer asks for its password after an install.
#
# Usage, as root:
#   bash deploy/install-caddyfile.sh [<source>] [<destination>]
#   bash deploy/install-caddyfile.sh --restore [<destination>]
#     <source>       default: the Caddyfile next to this script
#     <destination>  default: /etc/caddy/Caddyfile
#   CADDYFILE_OWNER  owner given to the installed file (default root:root; empty in tests)
set -euo pipefail

HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
OWNER=${CADDYFILE_OWNER-root:root}

put_in_place() {  # <file> <destination>: install with the right mode and owner
  if [ -n "$OWNER" ]; then
    install -m 644 -o "${OWNER%%:*}" -g "${OWNER##*:}" "$1" "$2"
  else
    install -m 644 "$1" "$2"
  fi
}

if [ "${1:-}" = "--restore" ]; then
  DEST=${2:-${CADDYFILE_DEST:-/etc/caddy/Caddyfile}}
  [ -f "$DEST.before-deploy" ] || { echo "no $DEST.before-deploy to restore" >&2; exit 1; }
  put_in_place "$DEST.before-deploy" "$DEST"
  systemctl reload caddy
  echo "restored   Caddyfile (the copy from before this deploy)"
  exit 0
fi

SRC=${1:-$HERE/Caddyfile}
DEST=${2:-${CADDYFILE_DEST:-/etc/caddy/Caddyfile}}
PLACEHOLDER=REPLACE_WITH_BCRYPT_HASH

[ -f "$SRC" ] || { echo "no such file: $SRC" >&2; exit 1; }
grep -q "$PLACEHOLDER" "$SRC" || {
  echo "$SRC has no $PLACEHOLDER line; refusing, the server keeps its current config" >&2
  exit 1
}
[ -f "$DEST" ] || {
  echo "no $DEST: the server has no password hash to keep; nothing written" >&2
  exit 1
}

# The server's password line: an indented "<user> <bcrypt hash>" ($2a$, $2b$ or $2y$).
auth_line=$(grep -m1 -E '^[[:space:]]+[^[:space:]#]+[[:space:]]+\$2[aby]\$' "$DEST" || true)
[ -n "$auth_line" ] || {
  echo "no password line in $DEST: the server has no password hash to keep; nothing written" >&2
  exit 1
}
read -r user hash _ <<<"$auth_line"

umask 077
tmp=$(mktemp)
trap 'rm -f "$tmp"' EXIT

# awk reads the user and hash from the environment, so the `$` and `/` a bcrypt hash holds
# are taken as they are (sed would read them as its own syntax). The placeholder line keeps
# its indentation; its user name becomes the server's.
CF_USER=$user CF_HASH=$hash awk -v ph="$PLACEHOLDER" '
  $2 == ph { match($0, /^[ \t]*/); print substr($0, 1, RLENGTH) ENVIRON["CF_USER"] " " ENVIRON["CF_HASH"]; next }
  { print }
' "$SRC" >"$tmp"

if grep -q "$PLACEHOLDER" "$tmp"; then
  echo "the placeholder is still in the result; refusing, the server keeps its current config" >&2
  exit 1
fi

if cmp -s "$tmp" "$DEST"; then
  echo "same       Caddyfile"
  exit 0
fi

if ! caddy validate --config "$tmp" --adapter caddyfile >&2; then
  echo "Caddy rejects the new Caddyfile; the server keeps its current config" >&2
  exit 1
fi

cp -p "$DEST" "$DEST.before-deploy"
put_in_place "$tmp" "$DEST"
if ! systemctl reload caddy; then
  echo "Caddy would not reload with the new Caddyfile; putting the previous one back" >&2
  put_in_place "$DEST.before-deploy" "$DEST"
  systemctl reload caddy || true
  exit 1
fi
echo "installed  Caddyfile (differed from the server's copy)"
