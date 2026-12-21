#!/bin/sh
# Nightly backup, WITHOUT stopping any service (docs/runbook/15-backups.md).
#
#   scripts/backup-nightly.sh        (run by host/systemd/homelab-backup.timer)
#
# 1. Consistent copies into STAGING_DIR (emptied first and afterwards):
#    - Prometheus: a TSDB snapshot through its admin API (loopback only,
#      decision 0031), copied out of the volume, then deleted there;
#    - Grafana: its SQLite database through SQLite's online backup API (a
#      consistent copy while Grafana runs), plus the other files of the volume;
#    - InfluxDB (Garmin module, only if running): `influxd backup -portable`;
#    - each container in PG_DUMP_CONTAINERS: `pg_dump` (custom format,
#      uncompressed so restic can deduplicate and compress it);
#    - each Docker volume in EXTRA_VOLUMES (files of other apps), copied
#      read-only AFTER the dumps: a file uploaded in between is then only an
#      extra file, never a row whose file is missing;
#    - each folder in EXTRA_DIRS, copied as it is (for example the password
#      store, already encrypted).
#    Not copied: textfile-gen (a tmpfs rebuilt in seconds) and the Garmin
#    session tokens (a fresh login is safer than a copied session, 0025).
# 2. restic backup of STAGING_DIR, then forget/prune with RESTIC_KEEP and a
#    metadata check.
# 3. homelab_backup_* metrics into the textfile folder for the dashboard.
# Every helper container runs without network, except restic for a remote
# repository.
set -eu

NAME=homelab-backup
root=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
# shellcheck source=scripts/backup-lib.sh
. "$root/scripts/backup-lib.sh"
load_conf
umask 077

mkdir -p "$(dirname -- "$STAGING_DIR")"
exec 9>"$STAGING_DIR.lock"
flock -n 9 || die "another backup or restore test is running"

me="$(id -u):$(id -g)"
snap=""
start=$(date +%s)

empty_staging() {
  # Some copies are made as root inside containers; remove them the same way.
  if [ -d "$STAGING_DIR" ]; then
    docker run --rm --network none -v "$STAGING_DIR:/s" "$BUSYBOX_IMAGE" sh -c 'rm -rf /s/* /s/.[!.]* 2>/dev/null; true'
  fi
}

finish() {
  rc=$?
  trap - EXIT INT TERM
  if [ -n "$snap" ]; then
    docker run --rm --network none --user 65534:65534 -v "${PROJECT}_prometheus-data:/p" \
      "$BUSYBOX_IMAGE" rm -rf "/p/snapshots/$snap" || log "could not delete Prometheus snapshot $snap"
  fi
  empty_staging || true
  now=$(date +%s)
  if [ "$rc" -eq 0 ]; then
    ok=1; last=$now
    log "done in $((now - start)) s"
  else
    ok=0; last=$(prom_value backup.prom homelab_backup_last_success_timestamp_seconds)
    log "FAILED (exit $rc); previous success kept in the metrics"
  fi
  {
    echo "# HELP homelab_backup_last_result 1 if the last nightly backup succeeded, 0 if it failed."
    echo "# TYPE homelab_backup_last_result gauge"
    echo "homelab_backup_last_result $ok"
    echo "# HELP homelab_backup_last_run_timestamp_seconds When the last nightly backup ended."
    echo "# TYPE homelab_backup_last_run_timestamp_seconds gauge"
    echo "homelab_backup_last_run_timestamp_seconds $now"
    echo "# HELP homelab_backup_duration_seconds Duration of the last nightly backup."
    echo "# TYPE homelab_backup_duration_seconds gauge"
    echo "homelab_backup_duration_seconds $((now - start))"
    if [ -n "$last" ]; then
      echo "# HELP homelab_backup_last_success_timestamp_seconds When the last successful nightly backup ended."
      echo "# TYPE homelab_backup_last_success_timestamp_seconds gauge"
      echo "homelab_backup_last_success_timestamp_seconds $last"
    fi
  } | write_prom backup.prom || log "could not write the backup metrics"
  exit "$rc"
}
trap finish EXIT
trap 'exit 1' INT TERM

mkdir -p "$STAGING_DIR"
chmod 700 "$STAGING_DIR"
empty_staging

# --- Prometheus ------------------------------------------------------------
log "Prometheus: snapshot"
resp=$(curl -sf -X POST "$PROMETHEUS_URL/api/v1/admin/tsdb/snapshot") \
  || die "Prometheus snapshot refused (is --web.enable-admin-api on? decision 0031)"
snap=$(printf '%s' "$resp" | sed -n 's/.*"name":"\([A-Za-z0-9-]*\)".*/\1/p')
[ -n "$snap" ] || die "unexpected answer from the snapshot API"
docker run --rm --network none -v "${PROJECT}_prometheus-data:/p:ro" -v "$STAGING_DIR:/out" \
  "$BUSYBOX_IMAGE" sh -c 'cp -a "/p/snapshots/$1" /out/prometheus && chown -R "$2" /out/prometheus' _ "$snap" "$me"

# --- Grafana ---------------------------------------------------------------
log "Grafana: online SQLite backup"
docker run --rm --network none -v "${PROJECT}_grafana-data:/g:ro" -v "$STAGING_DIR:/out" \
  "$PYTHON_IMAGE" python3 -I -c '
import os, shutil, sqlite3, sys
dst = "/out/grafana"
shutil.copytree("/g", dst, ignore=shutil.ignore_patterns("grafana.db", "grafana.db-*"))
src = sqlite3.connect("file:/g/grafana.db?mode=ro", uri=True)
out = sqlite3.connect(dst + "/grafana.db")
src.backup(out)
out.close(); src.close()
uid, gid = map(int, sys.argv[1].split(":"))
for top, dirs, files in os.walk(dst):
    for n in [top] + [os.path.join(top, f) for f in dirs + files]:
        os.chown(n, uid, gid)
' "$me"

# --- InfluxDB (Garmin module) ----------------------------------------------
influx=$(docker ps -q --filter "label=com.docker.compose.project=$PROJECT" \
  --filter label=com.docker.compose.service=influxdb)
if [ -n "$influx" ]; then
  log "InfluxDB: portable backup"
  docker exec "$influx" sh -c 'rm -rf /tmp/homelab-backup && influxd backup -portable -host "127.0.0.1:$1" /tmp/homelab-backup >/dev/null' _ "$INFLUXDB_RPC_PORT"
  docker cp -q "$influx:/tmp/homelab-backup" "$STAGING_DIR/influxdb"
  docker exec "$influx" rm -rf /tmp/homelab-backup
else
  log "InfluxDB: not running, skipped"
fi

# --- PostgreSQL ------------------------------------------------------------
if [ -n "$PG_DUMP_CONTAINERS" ]; then
  mkdir -p "$STAGING_DIR/postgres"
  for c in $PG_DUMP_CONTAINERS; do
    log "PostgreSQL: pg_dump of $c"
    docker exec "$c" sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc -Z0' >"$STAGING_DIR/postgres/$c.dump"
    [ -s "$STAGING_DIR/postgres/$c.dump" ] || die "empty dump from $c"
  done
fi

# --- Volumes of other apps (EXTRA_VOLUMES) ----------------------------------
if [ -n "$EXTRA_VOLUMES" ]; then
  mkdir -p "$STAGING_DIR/volumes"
  for v in $EXTRA_VOLUMES; do
    # docker run would create a missing volume, and back up nothing.
    docker volume inspect "$v" >/dev/null 2>&1 || die "EXTRA_VOLUMES: no volume named $v"
    log "volume: $v"
    copy_volume "$v" "$v" || die "EXTRA_VOLUMES: could not copy $v"
  done
fi

# --- Folders of the user (EXTRA_DIRS) --------------------------------------
if [ -n "$EXTRA_DIRS" ]; then
  mkdir -p "$STAGING_DIR/dirs"
  for d in $EXTRA_DIRS; do
    [ -d "$d" ] || die "EXTRA_DIRS: $d is not a folder"
    n=$(basename -- "$d")
    [ ! -e "$STAGING_DIR/dirs/$n" ] || die "EXTRA_DIRS: two folders named $n"
    log "folder: $d"
    cp -a -- "$d" "$STAGING_DIR/dirs/$n"
  done
fi

# --- restic ----------------------------------------------------------------
manifest=$(cd "$STAGING_DIR" && find . -type f -exec du -k {} + | sort -k2)
printf 'size in KiB, file\n%s\n' "$manifest" >"$STAGING_DIR/MANIFEST"
log "restic: backup ($(du -sh "$STAGING_DIR" | cut -f1) staged)"
restic_run -v "$STAGING_DIR:/data:ro" -- backup --quiet --host homelab --tag nightly /data
log "restic: forget and prune"
# shellcheck disable=SC2086
restic_run -- forget --quiet --host homelab --tag nightly $RESTIC_KEEP --prune
log "restic: check (metadata)"
restic_run -- check --quiet
