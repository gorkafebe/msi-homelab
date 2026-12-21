#!/bin/sh
# Test of scripts/backup-offsite.sh with two throwaway restic repositories and
# invented files (run by `make backup-test` and CI). Needs Docker; restic runs
# without network, as for any local repository. Never reads the real settings.
#
# ok() and ko() always succeed, so "test && ok || ko" is a safe if/else here.
# shellcheck disable=SC2015
set -eu

root=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT INT TERM
fails=0
ok() { echo "PASS $*"; }
ko() { echo "FAIL $*"; fails=$((fails + 1)); }

mkdir "$work/one" "$work/two" "$work/tf" "$work/in" "$work/out"
echo test-only-password >"$work/pw"
export HOMELAB_BACKUP_CONF="$work/conf"
cat >"$work/conf" <<C
RESTIC_REPOSITORY="$work/one"
RESTIC_PASSWORD_FILE="$work/pw"
RESTIC_CACHE_DIR="$work/cache"
STAGING_DIR="$work/staging"
TEXTFILE_DIR="$work/tf"
OFFSITE_REPOSITORY="$work/two"
OFFSITE_KEEP="--keep-last 2"
C
run() { "$root/scripts/backup-offsite.sh" "$@" >"$work/log" 2>&1; }
line() { grep -q -x -F -e "$1" "$work/tf/offsite.prom"; }
snapshots() { restic_run -- snapshots --json | tr ',' '\n' | grep -c '"short_id"' || true; }

# shellcheck disable=SC2034  # read by backup-lib.sh
NAME="test"
# shellcheck source=scripts/backup-lib.sh
. "$root/scripts/backup-lib.sh"
load_conf
restic_run -- init --quiet
night() {
  echo "$1" >"$work/in/file"
  restic_run -v "$work/in:/data:ro" -- backup --quiet --host homelab --tag nightly /data
}
night one

run && ko "copy before --init must fail" || ok "copy before --init fails"
line "homelab_offsite_last_result 0" && line "homelab_offsite_last_success_timestamp_seconds 0" \
  && ok "failure in the metrics, never succeeded" || ko "metrics of the first failure"
[ -z "$(ls -A "$work/two")" ] && ok "nothing written to an uninitialised folder" || ko "folder was written"

run --init && ok "init" || { ko "init"; cat "$work/log"; }
run && ok "first copy" || { ko "first copy"; cat "$work/log"; }
line "homelab_offsite_last_result 1" && ok "success in the metrics" || ko "metrics of a success"
success=$(prom_value offsite.prom homelab_offsite_last_success_timestamp_seconds)

night two; night three
run && ok "second copy" || { ko "second copy"; cat "$work/log"; }
[ "$(snapshots)" = 3 ] && ok "source untouched" || ko "source has $(snapshots) snapshots, not 3"

mv "$work/two" "$work/unplugged"
run && ko "missing disk must fail" || ok "missing disk fails"
[ ! -e "$work/two" ] && ok "missing disk: no folder created" || ko "a folder was created for the missing disk"
last=$(prom_value offsite.prom homelab_offsite_last_success_timestamp_seconds)
[ "$last" -ge "$success" ] && [ "$success" -gt 0 ] && ok "previous success kept" || ko "previous success lost"
mv "$work/unplugged" "$work/two"

# The source is gone, as if the server's disk had died: only the copy is left.
rm -rf "$work/one"
use_offsite
[ "$(snapshots)" = 2 ] && ok "retention applied to the copy" || ko "copy has $(snapshots) snapshots, not 2"
restic_run -v "$work/out:/restore" -- restore latest --quiet --target /restore
[ "$(cat "$work/out/data/file")" = three ] && ok "restored from the copy alone" || ko "wrong content restored"

if [ "$fails" -ne 0 ]; then echo "OFFSITE TESTS FAILED ($fails)"; exit 1; fi
echo "OFFSITE TESTS OK"
