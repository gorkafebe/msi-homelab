# shellcheck shell=sh
# Shared by backup-init.sh, backup-nightly.sh, backup-offsite.sh and
# backup-restore-test.sh.
# Sourced, never run. Callers set NAME and root (repository root) first.
# The variables below are used by the callers, and root is set by them:
# shellcheck disable=SC2034,SC2154

# Pinned images (see THIRD_PARTY_NOTICES.md). The restore test uses the same
# PostGIS and InfluxDB images as the services whose dumps it opens.
BUSYBOX_IMAGE="busybox:1.37.0@sha256:a7dbc319b1438115a207e11930dc4bb3e643dcb3ec0bdd694bb36cd8fad289ec"
PYTHON_IMAGE="python:3.14.2-alpine3.23@sha256:31da4cb527055e4e3d7e9e006dffe9329f84ebea79eaca0a1f1c27ce61e40ca5"
RESTIC_IMAGE="restic/restic:0.18.1@sha256:39d9072fb5651c80d75c7a811612eb60b4c06b32ffe87c2e9f3c7222e1797e76"
PROMETHEUS_IMAGE="prom/prometheus:v3.15.1@sha256:fa3302279710be2f21a8301ec17a8b4f2301fd829bd113839b3b6b02b6f191a2"
POSTGIS_IMAGE="postgis/postgis:18-3.6@sha256:4a43e3c3e5d55b9208240fc71db543b79c638766280c625a425bd0a2390989c4"
INFLUXDB_IMAGE="influxdb:1.11.8@sha256:300a2bb2fd9d66c476c4bd7ca3ce6135d485151cce19b605ef7ab2a000fa1845"

CONF=${HOMELAB_BACKUP_CONF:-"$HOME/.config/homelab/backup.conf"}

log() { printf '%s %s: %s\n' "$(date -u +%FT%TZ)" "$NAME" "$*"; }
die() { log "ERROR: $*" >&2; exit 1; }

# Defaults, then the owner's file (a shell fragment: keep it mode 600, yours).
load_conf() {
  PROJECT=msi-monitor
  RESTIC_REPOSITORY="$HOME/backups/restic"
  RESTIC_PASSWORD_FILE="$HOME/.config/homelab/restic-password"
  RESTIC_CREDENTIALS_FILE=""
  RESTIC_CACHE_DIR="$HOME/.cache/homelab-restic"
  RESTIC_KEEP="--keep-daily 7 --keep-weekly 4 --keep-monthly 12"
  STAGING_DIR="$HOME/backups/staging"
  TEXTFILE_DIR="$root/stacks/monitoring/textfile"
  PROMETHEUS_URL="http://127.0.0.1:9090"
  INFLUXDB_RPC_PORT=8088
  PG_DUMP_CONTAINERS=""
  EXTRA_DIRS=""
  EXTRA_VOLUMES=""
  OFFSITE_REPOSITORY=""
  OFFSITE_CREDENTIALS_FILE=""
  OFFSITE_KEEP="$RESTIC_KEEP"
  [ -r "$CONF" ] || die "missing $CONF (run scripts/backup-init.sh)"
  # shellcheck disable=SC1090
  . "$CONF"
  [ -r "$RESTIC_PASSWORD_FILE" ] || die "missing $RESTIC_PASSWORD_FILE (run scripts/backup-init.sh)"
  mkdir -p "$RESTIC_CACHE_DIR"
}

# restic in its pinned container, as the calling user. A local repository (an
# absolute path) is mounted at /repo and the container gets NO network; any
# other repository (s3:..., sftp:..., rest:...) gets the bridge network and
# its credentials from RESTIC_CREDENTIALS_FILE (KEY=value lines).
# Extra docker arguments (mounts) come first, then "--", then restic's.
restic_run() {
  extra=""
  while [ $# -gt 0 ] && [ "$1" != "--" ]; do extra="$extra $1"; shift; done
  [ "${1:-}" = "--" ] && shift
  case "$RESTIC_REPOSITORY" in
    /*) net=none; repo_args="-v $RESTIC_REPOSITORY:/repo -e RESTIC_REPOSITORY=/repo" ;;
    *)  net=bridge; repo_args="-e RESTIC_REPOSITORY=$RESTIC_REPOSITORY"
        [ -n "$RESTIC_CREDENTIALS_FILE" ] && repo_args="$repo_args --env-file $RESTIC_CREDENTIALS_FILE" ;;
  esac
  # Word splitting of $extra and $repo_args is intended (paths without spaces).
  # shellcheck disable=SC2086
  docker run --rm --network "$net" --user "$(id -u):$(id -g)" \
    $repo_args $extra \
    -v "$RESTIC_PASSWORD_FILE:/run/restic-password:ro" -e RESTIC_PASSWORD_FILE=/run/restic-password \
    -v "$RESTIC_CACHE_DIR:/cache" -e RESTIC_CACHE_DIR=/cache \
    "$RESTIC_IMAGE" "$@"
}

# From here on restic_run works on the second repository (runbook page 26). It
# has the same password: the key kept in the password store opens both.
use_offsite() {
  [ -n "$OFFSITE_REPOSITORY" ] || die "OFFSITE_REPOSITORY is not set in $CONF"
  RESTIC_REPOSITORY=$OFFSITE_REPOSITORY
  RESTIC_CREDENTIALS_FILE=$OFFSITE_CREDENTIALS_FILE
}

# Docker would create a missing local folder: refuse one with no repository.
offsite_ready() {
  case "$OFFSITE_REPOSITORY" in
    /*) [ -f "$OFFSITE_REPOSITORY/config" ] || die "no repository in $OFFSITE_REPOSITORY (disk not mounted, or run scripts/backup-offsite.sh --init)" ;;
  esac
}

# copy_volume <volume or absolute path> <name>: a copy in $STAGING_DIR/volumes/
# that you can read (the files belong to the app's own user). The original
# owner and mode of each file are kept in <name>.owners, for a restore. The
# app keeps running: a file that disappears while it is copied gets one retry.
copy_volume() {
  docker run --rm --network none -v "$1:/v:ro" -v "$STAGING_DIR/volumes:/out" "$BUSYBOX_IMAGE" sh -euc '
    cp -a /v "/out/$1" || { rm -rf "/out/$1"; sleep 5; cp -a /v "/out/$1"; }
    cd "/out/$1"; find . -exec stat -c "%u:%g %a %n" {} + >"/out/$1.owners"
    chown -hR "$2" "/out/$1" "/out/$1.owners"; chmod -R u+rwX "/out/$1"' _ "$2" "$(id -u):$(id -g)"
}

# check_volumes <folder>: every copied volume is there, not empty, and has as
# many files and folders as when it was copied.
check_volumes() {
  for list in "$1"/*.owners; do
    v=${list%.owners}
    n=$(find "$v" -type f 2>/dev/null | wc -l)
    [ "$n" -gt 0 ] || { log "volume $(basename "$v"): missing or empty"; return 1; }
    [ "$(find "$v" | wc -l)" -eq "$(wc -l <"$list")" ] || { log "volume $(basename "$v"): files are missing"; return 1; }
    log "volume $(basename "$v"): $n file(s)"
  done
}

# write_prom <file name>: stdin -> $TEXTFILE_DIR/<name>, atomically (the
# temporary name does not end in .prom, so node_exporter never reads half a file).
write_prom() {
  tmp="$TEXTFILE_DIR/.$1.tmp.$$"
  cat >"$tmp" && chmod 644 "$tmp" && mv -f "$tmp" "$TEXTFILE_DIR/$1"
}

# prom_value <file name> <metric>: the value already written, or nothing.
prom_value() {
  awk -v m="$2" '$1 == m { print $2 }' "$TEXTFILE_DIR/$1" 2>/dev/null || true
}
