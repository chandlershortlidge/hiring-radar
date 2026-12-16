#!/usr/bin/env bash
# Put a new build of the web app in place without a moment where the live site has no page
# files (HIR-758). Run by remote-deploy.sh as the app user.
#
# Before this, a deploy deleted web/dist and then unpacked the new one; on 10 Dec the server
# was slow and for at least 20 s every page load got a server error (index.html missing).
#
# What it does: unpack the tarball into a staging folder next to the live one (same disk,
# so a rename is possible), check the build has its index.html, then swap the two folders.
# The swap is one atomic exchange (renameat2 RENAME_EXCHANGE, via python3) where the
# kernel and filesystem allow it; otherwise two renames back to back, a gap of microseconds.
# What it does not do: keep the old build's hashed asset files for pages opened before it.
# Invariants: a failed unpack or a build without index.html leaves the live folder
# untouched and exits non-zero; no staging or old folder is left behind, also after an
# earlier run was killed half-way; if the two-rename route stops between its renames, the
# old build is put back (now, or at the start of the next run) rather than deleted (HIR-903).
# Portable to macOS (HIR-903): no GNU-only `mv -T`; there the exchange is unavailable and
# the two-rename route is used.
# Usage: install-dist.sh <web folder> <web-dist.tgz, whose top folder is dist/>
set -euo pipefail

WEB=${1:?usage: install-dist.sh <web folder> <web-dist.tgz>}
TARBALL=${2:?usage: install-dist.sh <web folder> <web-dist.tgz>}
LIVE="$WEB/dist"
OLD="$WEB/.dist-old"

# Rename $1 to $2, refusing if $2 exists (plain `mv` would move $1 inside it). Stands in
# for GNU `mv -T`, which macOS lacks.
rename_to() {
  if [ -e "$2" ]; then
    echo "✗ $2 already exists; not moving $1" >&2
    return 1
  fi
  mv "$1" "$2"
}

# If the live folder is missing but the old build is set aside, the two-rename route
# stopped half-way: put the old build back. Otherwise the old build is no longer needed.
restore_or_drop_old() {
  if [ ! -e "$LIVE" ] && [ -d "$OLD" ]; then
    mv "$OLD" "$LIVE" && echo "   old build put back" >&2
  else
    rm -rf "$OLD"
  fi
}

# Leftovers from a run that was killed half-way.
restore_or_drop_old
rm -rf "$WEB"/.dist-new.*

stage=$(mktemp -d "$WEB/.dist-new.XXXXXX")
trap 'restore_or_drop_old; rm -rf "$stage"' EXIT

tar -xzf "$TARBALL" -C "$stage"
if [ ! -f "$stage/dist/index.html" ]; then
  echo "✗ new build has no dist/index.html; live site files left as they are" >&2
  exit 1
fi
NEW="$stage/dist"

if [ ! -d "$LIVE" ]; then
  rename_to "$NEW" "$LIVE"
  echo "   installed (no previous build)"
  exit 0
fi

# Atomic exchange: afterwards $LIVE holds the new build and $NEW the old one.
if command -v python3 >/dev/null 2>&1 && python3 - "$NEW" "$LIVE" <<'PY'
import ctypes, os, sys
libc = ctypes.CDLL(None, use_errno=True)
AT_FDCWD, RENAME_EXCHANGE = -100, 2
if not hasattr(libc, "renameat2"):
    sys.exit(1)
a, b = (os.fsencode(p) for p in sys.argv[1:3])
sys.exit(0 if libc.renameat2(AT_FDCWD, a, AT_FDCWD, b, RENAME_EXCHANGE) == 0 else 1)
PY
then
  echo "   swapped in one step"
else
  rename_to "$LIVE" "$OLD"
  if ! rename_to "$NEW" "$LIVE"; then
    echo "✗ could not move the new build in; putting the old build back" >&2
    exit 1   # the EXIT trap moves $OLD back to $LIVE
  fi
  echo "   swapped in two renames"
fi
# The old build is now inside $stage (or in $OLD); the EXIT trap removes it.
