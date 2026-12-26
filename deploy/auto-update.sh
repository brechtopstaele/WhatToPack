#!/usr/bin/env bash
# Installs the newest version from GitHub if its tests passed, and goes back if it does not start.
# whattopack-update.timer runs this every night. Run as root.
set -euo pipefail

APP=${APP:-/opt/whattopack}
DATA=${DATA:-/var/lib/whattopack}
STATE=${STATE:-/var/lib/whattopack-update}
REPO=${REPO:-brechtopstaele/WhatToPack}

# Prints passed, failed or waiting for the tests GitHub ran on a version
test_result() {
  curl -fsS --max-time 30 "https://api.github.com/repos/$REPO/commits/$1/check-runs?check_name=test" |
    python3 -c '
import json, sys
runs = [r for r in json.load(sys.stdin)["check_runs"] if r["app"]["slug"] == "github-actions"]
if not runs or any(r["status"] != "completed" for r in runs):
    print("waiting")
else:
    print("passed" if all(r["conclusion"] == "success" for r in runs) else "failed")
'
}

newest_copy() {
  find "$DATA/before-update" -name 'packpal-*.sqlite' 2>/dev/null | sort | tail -n 1
}

go_back() {
  local old=$1 copy=$2
  git -C "$APP" reset -q --hard "$old" || return 1
  if [ -n "$copy" ]; then
    # The new version may have changed the database
    systemctl stop whattopack || return 1
    runuser -u whattopack -- cp "$copy" "$DATA/packpal.sqlite" || return 1
    rm -f "$DATA/packpal.sqlite-journal" "$DATA/packpal.sqlite-wal" "$DATA/packpal.sqlite-shm"
  fi
  bash "$APP/deploy/install.sh" --no-pull
}

# A function, so that bash has read everything before the update replaces this file
main() {
  local old new result copy_before copy
  git -C "$APP" fetch -q origin main
  old=$(git -C "$APP" rev-parse HEAD)
  new=$(git -C "$APP" rev-parse FETCH_HEAD)

  if [ "$old" = "$new" ]; then
    echo "Already on the newest version."
    return 0
  fi
  if [ "$(cat "$STATE/failed" 2>/dev/null || true)" = "$new" ]; then
    echo "Skipped ${new:0:7}: it did not work last time. Waiting for a newer version."
    return 0
  fi
  result=$(test_result "$new")
  if [ "$result" != passed ]; then
    echo "Skipped ${new:0:7}: tests on GitHub are $result."
    return 0
  fi

  echo "Updating from ${old:0:7} to ${new:0:7}"
  copy_before=$(newest_copy)
  git -C "$APP" merge -q --ff-only "$new"
  if bash "$APP/deploy/install.sh" --no-pull; then
    echo "Updated to ${new:0:7}."
    return 0
  fi

  echo "The update failed. Going back to ${old:0:7}." >&2
  copy=$(newest_copy)
  if [ "$copy" = "$copy_before" ]; then
    copy=""  # It stopped before the database, for example without internet: try again next time
  else
    mkdir -p "$STATE"
    echo "$new" > "$STATE/failed"
  fi
  if go_back "$old" "$copy"; then
    echo "Back on ${old:0:7}. ${new:0:7} was not installed." >&2
  else
    echo "Going back failed too. Look at: journalctl -u whattopack -n 50" >&2
  fi
  return 1
}

main; exit
