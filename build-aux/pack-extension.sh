#!/usr/bin/env bash
# Build the Scribe Indicator extension zip, the file uploaded to
# extensions.gnome.org and installed with `gnome-extensions install`.
#
# Usage: build-aux/pack-extension.sh [output-dir]     (default: _build-extension)
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
out="${1:-$root/_build-extension}"
mkdir -p "$out"

# gnome-extensions packs extension.js, metadata.json, stylesheet.css and
# prefs.js on its own; every other module has to be named.
gnome-extensions pack "$root/extension" \
  --extra-source=indicator.js \
  --extra-source=scribe.js \
  --schema=schemas/org.gnome.shell.extensions.scribe-indicator.gschema.xml \
  --out-dir="$out" \
  --force

ls "$out"/*.shell-extension.zip
