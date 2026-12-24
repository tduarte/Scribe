#!/usr/bin/env bash
# Run Scribe's end-to-end cases in the GNOME OS test VM. See README.md here.
#
#   tests/e2e/run.sh                 build the working tree and test that
#   tests/e2e/run.sh --bundle FILE   test a .flatpak bundle, such as a release's
#   tests/e2e/run.sh --flatpark      test FlatPark's package
#   tests/e2e/run.sh --installed     test whatever Scribe the VM has now
#   ... --case text-editor           run one case (repeatable)
#   ... --profile slow-gpu           for a slow machine; also slow-cpu
#
# E2E_SSH is the command that logs in to the VM, split on spaces (default:
# ssh -p 2222 -o BatchMode=yes claude@127.0.0.1). E2E_STATE_DIR is the
# flatpak-builder state directory, shared with the main checkout by default
# so whisper.cpp is not rebuilt in every worktree. E2E_PROFILE is the profile
# to use when --profile is not given.
#
# Exit status: 0 all passed, 1 a check failed, 2 the VM is not set up.
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
top=$(cd "$here/../.." && pwd)
read -ra ssh <<<"${E2E_SSH:-ssh -p 2222 -o BatchMode=yes claude@127.0.0.1}"

mode=build bundle="" cases=() profile=${E2E_PROFILE:-default}
while [ $# -gt 0 ]; do
  case $1 in
    --bundle) mode=bundle bundle=$(realpath "$2"); shift ;;
    --flatpark) mode=flatpark ;;
    --installed) mode=installed ;;
    --build) mode=build ;;
    --case) cases+=(--case "$2"); shift ;;
    --profile) profile=$2; shift ;;
    -h|--help) sed -n '2,17p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "unknown option $1 (try --help)" >&2; exit 2 ;;
  esac
  shift
done

if ! "${ssh[@]}" true 2>/dev/null; then
  echo "cannot reach the VM with: ${ssh[*]}" >&2
  echo "start it, or set E2E_SSH; see tests/e2e/README.md" >&2
  exit 2
fi

if [ "$mode" = build ]; then
  state=${E2E_STATE_DIR:-$(git -C "$top" rev-parse --path-format=absolute --git-common-dir)/../.flatpak-builder}
  echo "building the working tree (state in $state)"
  cd "$top"
  mkdir -p build
  flatpak run org.flatpak.Builder --user --force-clean --state-dir="$state" \
    --repo=build/e2e-repo build/e2e build-aux/scribe-dev.yaml > build/e2e.log 2>&1 \
    || { tail -30 build/e2e.log >&2; echo "build failed, full log in build/e2e.log" >&2; exit 2; }
  flatpak build-bundle build/e2e-repo build/scribe-e2e.flatpak io.github.tduarte.Scribe master
  bundle=$top/build/scribe-e2e.flatpak
  mode=bundle
fi

echo "copying the suite to the VM"
"${ssh[@]}" 'rm -rf ~/scribe-e2e/vm ~/scribe-e2e/data && mkdir -p ~/scribe-e2e'
tar -C "$here" -c vm | "${ssh[@]}" 'tar -x -C ~/scribe-e2e'
tar -C "$top/tests" -c data/jfk.wav | "${ssh[@]}" 'tar -x -C ~/scribe-e2e'

args=()
case $mode in
  bundle)
    "${ssh[@]}" 'cat > ~/scribe-e2e/scribe.flatpak' < "$bundle"
    args=(--bundle '~/scribe-e2e/scribe.flatpak') ;;
  flatpark) args=(--flatpark) ;;
esac

status=0
"${ssh[@]}" python3 '~/scribe-e2e/vm/e2e.py' --profile "$profile" "${args[@]}" "${cases[@]}" || status=$?

out=$here/results/$(date +%Y%m%d-%H%M%S)
mkdir -p "$out"
"${ssh[@]}" 'tar -C ~/scribe-e2e/results -c .' | tar -x -C "$out"
echo
echo "evidence: $out"
exit "$status"
