#!/usr/bin/env bash
# Check a FlatPark tarball the way FlatPark's package will use it.
#
# FlatPark's apply_extra unpacks the tarball into /app/extra/scribe at install
# time, refuses it if what it needs is missing, and its manifest links these
# into /app by fixed path:
#
#   share/scribe       the app's modules, sounds, stylesheet, the VAD model
#   share/locale       translations
#   share/glib-2.0     the compiled GSettings schemas
#   lib/python3.X      numpy, requests, pywhispercpp
#
# and starts the launcher named in the desktop entry's Exec line. A tarball
# that fails here would have FlatPark hold the update after the release, so
# this runs on every CI build, before anything is tagged.
#
# The package's side of the contract is registry/io.github.tduarte.Scribe/ in
# github.com/flatpark/flatpark (apply_extra.sh and the manifest). If that
# changes what it expects, change this too.
#
# Usage: build-aux/check-flatpark-tree.sh <scribe-flatpark-ARCH.tar.xz> <python-version>
#   e.g. build-aux/check-flatpark-tree.sh scribe-flatpark-x86_64.tar.xz 3.14
set -euo pipefail

tarball="$1"
py="$2"
abi="${py/./}"

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
tar -C "$work" -xJf "$tarball"

fail=0
need() {
  if ! test "$@"; then
    local path="${*: -1}"
    echo "check-flatpark-tree: missing: ${path#"$work"/}" >&2
    fail=1
  fi
}

desktop="$work/share/applications/io.github.tduarte.Scribe.desktop"
need -f "$desktop"
if [ -f "$desktop" ]; then
  launcher="$(sed -n 's/^Exec=\([^ ]*\).*/\1/p' "$desktop" | head -n1)"
  if [ -z "$launcher" ]; then
    echo "check-flatpark-tree: no Exec= in the desktop entry" >&2
    fail=1
  else
    need -x "$work/bin/$launcher"
  fi
fi

need -f "$work/share/scribe/scribe/application.py"
# share/locale only exists once po/LINGUAS lists a language. Until then
# FlatPark's link to it points at nothing, which is harmless.
if grep -qv '^\s*\(#\|$\)' "$(dirname "$0")/../po/LINGUAS" 2>/dev/null; then
  need -d "$work/share/locale"
fi
need -f "$work/share/glib-2.0/schemas/gschemas.compiled"
compgen -G "$work/share/scribe/models/ggml-silero-*.bin" >/dev/null \
  || { echo "check-flatpark-tree: missing: the Silero VAD model in share/scribe/models" >&2; fail=1; }

# The compiled modules load only on the Python they were built for, which is
# the runtime's. FlatPark holds an update whose tree has another python3.X.
need -d "$work/lib/python$py"
compgen -G "$work/lib/python$py/site-packages/_pywhispercpp.cpython-$abi-*.so" >/dev/null \
  || { echo "check-flatpark-tree: missing: pywhispercpp for Python $py (found: $(cd "$work/lib" && printf '%s ' python3.*))" >&2; fail=1; }

# The debug symbols are the separate extension, not part of the download.
if [ -d "$work/lib/debug" ]; then
  echo "check-flatpark-tree: lib/debug is in the tarball" >&2
  fail=1
fi

if [ "$fail" -ne 0 ]; then
  echo "check-flatpark-tree: $tarball would not install on FlatPark" >&2
  exit 1
fi
echo "check-flatpark-tree: $tarball has everything FlatPark's package needs (Python $py)"
