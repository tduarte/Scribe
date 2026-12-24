#!/usr/bin/env bash
# Compare this repo's GNOME runtime with the one FlatPark's package runs on.
#
# FlatPark's package unpacks the release tarball onto the runtime its own
# manifest names, and the tarball's compiled Python modules only load on the
# Python of the runtime they were built on. So when the manifest here moves to
# a new GNOME runtime, FlatPark's package must move in the same update (say so
# in the release notes). This only warns: the move has to be released before
# FlatPark can follow it.
#
# Usage: build-aux/check-flatpark-runtime.sh
set -uo pipefail

here="$(dirname "$0")"
url=https://raw.githubusercontent.com/flatpark/flatpark/main/registry/io.github.tduarte.Scribe/io.github.tduarte.Scribe.yml

warn() {
  if [ -n "${GITHUB_ACTIONS:-}" ]; then
    echo "::warning title=FlatPark runtime::$*"
  else
    echo "check-flatpark-runtime: warning: $*" >&2
  fi
}

ours="$(sed -n "s/^runtime-version: '\(.*\)'$/\1/p" "$here/io.github.tduarte.Scribe.yaml")"

if ! theirs_manifest="$(curl -fsSL "$url")"; then
  warn "could not fetch FlatPark's manifest from $url"
  exit 0
fi
theirs="$(sed -n 's/^runtime-version: *["'\'']\{0,1\}\([^"'\'' ]*\).*/\1/p' <<<"$theirs_manifest" | head -n1)"

if [ -z "$ours" ] || [ -z "$theirs" ]; then
  warn "could not read a runtime-version (here: '${ours}', FlatPark: '${theirs}')"
  exit 0
fi

if [ "$ours" != "$theirs" ]; then
  warn "this manifest builds on org.gnome.Platform//$ours but FlatPark's package runs on //$theirs. FlatPark's package must move in the same update: say so in the release notes."
  exit 0
fi

echo "check-flatpark-runtime: both on org.gnome.Platform//$ours"
