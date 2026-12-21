#!/bin/sh
# Test of copy_volume and check_volumes in scripts/backup-lib.sh with a
# throwaway folder in place of a Docker volume (run by `make backup-test` and
# CI). Needs Docker; no network, no volume is created.
#
# ok() and ko() always succeed, so "test && ok || ko" is a safe if/else here.
# shellcheck disable=SC2015
set -eu

root=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
work=$(mktemp -d)
# shellcheck disable=SC2034  # read by backup-lib.sh
NAME="test"
# shellcheck source=scripts/backup-lib.sh
. "$root/scripts/backup-lib.sh"
box() { docker run --rm --network none -v "$work:/w" "$BUSYBOX_IMAGE" sh -euc "$1"; }
# The app's files belong to another user: removed the way they were made.
trap 'box "rm -rf /w/app"; rm -rf "$work"' EXIT INT TERM
fails=0
ok() { echo "PASS $*"; }
ko() { echo "FAIL $*"; fails=$((fails + 1)); }

STAGING_DIR="$work/staging"
mkdir -p "$STAGING_DIR/volumes"
box 'mkdir -p /w/app/media/private "/w/app/media/with space" /w/app/empty
     echo sound >/w/app/media/private/a.wav; echo x >"/w/app/media/with space/b"; ln -s a.wav /w/app/media/private/link
     chown -R 10001:10001 /w/app/media; chmod 400 /w/app/media/private/a.wav; chmod 700 /w/app/media/private'
before=$(box 'cd /w/app/media; find . -exec stat -c "%u:%g %a %Y %n" {} + | sort')

copy_volume "$work/app/media" media && ok "copied" || ko "copy failed"
[ "$(cat "$STAGING_DIR/volumes/media/private/a.wav")" = sound ] && ok "readable by this user" || ko "not readable"
grep -q -x '10001:10001 400 ./private/a.wav' "$STAGING_DIR/volumes/media.owners" && ok "owner and mode kept in the list" || ko "owner list"
[ "$(box 'cd /w/app/media; find . -exec stat -c "%u:%g %a %Y %n" {} + | sort')" = "$before" ] && ok "original untouched" || ko "original changed"
check_volumes "$STAGING_DIR/volumes" && ok "complete copy accepted" || ko "complete copy refused"
rm "$STAGING_DIR/volumes/media/with space/b"
check_volumes "$STAGING_DIR/volumes" && ko "missing file not noticed" || ok "missing file noticed"
rm -rf "$STAGING_DIR/volumes/media"
check_volumes "$STAGING_DIR/volumes" && ko "missing volume not noticed" || ok "missing volume noticed"
rm "$STAGING_DIR/volumes/media.owners"
copy_volume "$work/app/empty" empty
check_volumes "$STAGING_DIR/volumes" && ko "empty volume accepted" || ok "empty volume noticed"

if [ "$fails" -ne 0 ]; then echo "VOLUME TESTS FAILED ($fails)"; exit 1; fi
echo "VOLUME TESTS OK"
