#!/usr/bin/env bash
# Pack a built /app tree into the tarball FlatPark installs.
#
# FlatPark (flatpark.org) is how Scribe is distributed. Its package downloads
# scribe-flatpark-<arch>.tar.xz from the GitHub release at install time and
# unpacks it under /app/extra on org.gnome.Platform, so the tarball is the
# build itself: the /app tree out of flatpak-builder, without the debug
# symbols. check-flatpark-tree.sh then checks it the way FlatPark will.
#
# Usage: build-aux/pack-flatpark-tree.sh <app-tree> <output.tar.xz>
#   e.g. build-aux/pack-flatpark-tree.sh flatpak_app/files scribe-flatpark-x86_64.tar.xz
set -euo pipefail

tree="$1"
out="$2"

[ -d "$tree" ] || { echo "pack-flatpark-tree: no tree at $tree" >&2; exit 1; }

# lib/debug is the separate debug extension, more than half the tree, and no
# use to anyone installing from FlatPark.
tar -C "$tree" --numeric-owner --owner=0 --group=0 \
  --exclude=./lib/debug -cJf "$out" .
tar -tJf "$out" >/dev/null
ls -l "$out"
