#!/bin/sh
# Test of copy_volume and check_volumes in scripts/backup-lib.sh, and of
# scripts/backup-volumes.sh, with throwaway folders in place of Docker volumes
# (run by `make backup-test` and CI). Needs Docker; no network, no volume is created.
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
trap 'box "rm -rf /w/app /w/vol"; rm -rf "$work"' EXIT INT TERM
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

# --- backup-volumes.sh: a stand-in "docker" that knows three volumes of the
# project "demo", which are folders here, and passes the rest to the real one.
# In "run --rm --network none -v <volume>:/data:ro ..." the sixth word is the volume.
real=$(command -v docker)
mkdir -p "$work/bin" "$work/out"
box 'mkdir -p /w/vol/demo_grafana-data /w/vol/demo_influxdb-data /w/vol/demo_garmin-tokens
     echo g >/w/vol/demo_grafana-data/grafana.db; echo health >/w/vol/demo_influxdb-data/x.tsm
     echo made-up >/w/vol/demo_garmin-tokens/garmin_tokens.json
     chown -R 1000:1000 /w/vol/demo_garmin-tokens; chown -R 1500:1500 /w/vol/demo_influxdb-data
     chmod 700 /w/vol/demo_influxdb-data /w/vol/demo_garmin-tokens'
cat >"$work/bin/docker" <<EOF
#!/bin/sh
case "\$1 \$2" in
  "volume inspect") [ -d "$work/vol/\$3" ] ;;
  "ps --filter") if [ -e "$work/busy" ]; then echo demo-influxdb-1; fi ;;
  "run --rm") v=\$6; shift 6; exec "$real" run --rm --network none -v "$work/vol/\$v" "\$@" ;;
esac
EOF
chmod +x "$work/bin/docker"
vols() { PATH="$work/bin:$PATH" "$root/scripts/backup-volumes.sh" "$@" 2>&1; }
log=$(vols demo "$work/out") && ok "archive made" || ko "archive failed: $log"
ls "$work"/out/demo_influxdb-data-*.tar.gz >/dev/null 2>&1 && ok "InfluxDB archived" || ko "InfluxDB missing"
ls "$work"/out/demo_garmin-tokens-* >/dev/null 2>&1 && ko "tokens archived without being asked" || ok "tokens left out by default"
case "$log" in *"PRIVATE: health"*"not archived: demo_garmin-tokens"*) ok "both warnings shown" ;; *) ko "warnings: $log" ;; esac
[ "$(stat -c %a "$work"/out/demo_influxdb-data-*.tar.gz)" = 600 ] && ok "mode 600" || ko "mode"
(cd "$work/out" && sha256sum -c --quiet ./*.sha256) && ok "checksums match" || ko "checksums"
[ "$(tar xzOf "$work"/out/demo_influxdb-data-*.tar.gz ./x.tsm)" = health ] && ok "content restored" || ko "content"
mkdir "$work/out2"; log=$(vols --with-tokens demo "$work/out2") || ko "with tokens failed: $log"
ls "$work"/out2/demo_garmin-tokens-*.tar.gz >/dev/null 2>&1 && ok "tokens only with --with-tokens" || ko "tokens missing"
case "$log" in *SECRET:*) ok "token warning shown" ;; *) ko "no token warning" ;; esac
touch "$work/busy"; vols demo "$work/out3" >/dev/null && ko "ran with a volume in use" || ok "refuses while in use"
vols --nonsense demo >/dev/null && ko "unknown option accepted" || ok "unknown option refused"

if [ "$fails" -ne 0 ]; then echo "VOLUME TESTS FAILED ($fails)"; exit 1; fi
echo "VOLUME TESTS OK"
