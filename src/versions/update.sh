#!/bin/bash
# Installs a downloaded, already verified KarabinerKeyboard.app once the running
# copy has quit, then reopens it. Started by Updater._launch_installer
# (src/versions/updater.py), from a copy in the update's temp dir.
#
# Usage: update.sh PID APP NEW_APP VERSION RESULT_FILE LOG_FILE [TMP_DIR]
#   PID          the running app; waited for (up to KBK_UPDATE_WAIT seconds, default 60)
#   APP          the bundle to replace, e.g. /Applications/KarabinerKeyboard.app
#   NEW_APP      the verified bundle to install
#   VERSION      shown in the log and the result file
#   RESULT_FILE  gets status=ok or status=failed plus reason=..., read by the next launch
#   LOG_FILE     appended to
#   TMP_DIR      deleted at the end (it holds NEW_APP and this script)
# KBK_UPDATE_NO_OPEN=1 skips reopening the app (for tests).
#
# The old bundle is moved aside to APP.old and only deleted once the new one is in
# place; if anything fails before that, the old app is put back.
set -euo pipefail

if [[ $# -lt 6 ]]; then
  echo "usage: $0 PID APP NEW_APP VERSION RESULT_FILE LOG_FILE [TMP_DIR]" >&2
  exit 2
fi
pid=$1 app=${2%/} new=$3 version=$4 result=$5 log=$6 tmp_dir=${7:-}
staged="$app.new"
old="$app.old"

mkdir -p "$(dirname "$log")"
exec >>"$log" 2>&1

say() { echo "[$(date '+%Y-%m-%d %H:%M:%S')] update.sh: $*"; }

finish() {  # STATUS [REASON]
  printf 'status=%s\nversion=%s\nreason=%s\n' "$1" "$version" "${2:-}" >"$result" ||
    say "could not write $result"
  if [[ -n $tmp_dir ]]; then rm -rf "$tmp_dir" || say "could not remove $tmp_dir"; fi
  if [[ ${KBK_UPDATE_NO_OPEN:-} != 1 && -d $app ]]; then
    open "$app" || say "could not reopen $app"
  fi
}

fail() {  # REASON
  trap - ERR
  set +e
  say "FAILED: $1"
  if [[ ! -e $app && -d $old ]]; then
    if mv "$old" "$app"; then say "put the old app back at $app"; else
      say "COULD NOT put the old app back; it is at $old"
    fi
  fi
  rm -rf "$staged"
  finish failed "$1"
  exit 1
}
trap 'fail "unexpected error on line $LINENO"' ERR

say "installing $version over $app (waiting for pid $pid to quit)"

wait_seconds=${KBK_UPDATE_WAIT:-60}
for ((i = 0; i < wait_seconds * 2; i++)); do
  kill -0 "$pid" 2>/dev/null || break
  sleep 0.5
done
if kill -0 "$pid" 2>/dev/null; then
  fail "the app (pid $pid) did not quit within $wait_seconds seconds"
fi

case $app in
  */AppTranslocation/*) fail "macOS ran the app from a temporary location; move it to Applications" ;;
  *.app) ;;
  *) fail "not an app bundle: $app" ;;
esac
[[ -d $app ]] || fail "the app to replace is missing: $app"
[[ -d $new ]] || fail "the new app is missing: $new"

# Copy next to the old app first, so the swap itself is two renames on one volume.
rm -rf "$staged" "$old" || fail "could not clear leftovers next to $app"
ditto "$new" "$staged" || fail "could not copy the new app to $staged"
codesign --verify --deep --strict "$staged" || fail "the copied app failed its signature check"

mv "$app" "$old" || fail "could not move the old app aside"
mv "$staged" "$app" || fail "could not move the new app into place"
rm -rf "$old" || say "warning: could not remove $old"

say "installed $version at $app"
finish ok
