#!/bin/sh
# Monthly restore test: a backup only counts once it has been restored
# (decision 0025). Run by host/systemd/homelab-restore-test.timer, or by hand:
#
#   scripts/backup-restore-test.sh              the nightly repository
#   scripts/backup-restore-test.sh --offsite    the second one (runbook page 26)
#
# 1. restic check --read-data: every byte of the repository is read and
#    verified against its hash.
# 2. The latest nightly snapshot is restored into a temporary folder and each
#    part is OPENED, never just listed, in throwaway containers without
#    network that touch none of the running services:
#    - Prometheus: promtool reads every block of the restored TSDB;
#    - Grafana: SQLite integrity_check on the restored database;
#    - each PostgreSQL dump: restored into a throwaway PostGIS (tmpfs), and it
#      must contain at least one table;
#    - each volume in EXTRA_VOLUMES: not empty, and as many files as were
#      copied;
#    - each folder in EXTRA_DIRS: not empty, and `git fsck` for a repository;
#    - InfluxDB (if present): restored into a throwaway InfluxDB (tmpfs), and
#      its databases must appear.
# 3. homelab_restore_test_* metrics (homelab_offsite_restore_test_* with
#    --offsite) into the textfile folder.
set -eu

NAME=homelab-restore-test
root=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
# shellcheck source=scripts/backup-lib.sh
. "$root/scripts/backup-lib.sh"
load_conf
umask 077
metric=homelab_restore_test
prom=restore-test.prom
case "${1:-}" in
  "") ;;
  --offsite) use_offsite; metric=homelab_offsite_restore_test; prom=offsite-restore-test.prom ;;
  *) echo "usage: $0 [--offsite]" >&2; exit 2 ;;
esac

mkdir -p "$(dirname -- "$STAGING_DIR")"
exec 9>"$STAGING_DIR.lock"
flock -w 3600 9 || die "another backup or restore test is still running"

P=homelab-restore-test
work=$(mktemp -d "$STAGING_DIR.restore.XXXXXX")
start=$(date +%s)

finish() {
  rc=$?
  trap - EXIT INT TERM
  docker rm -f "$P-pg" "$P-influx" >/dev/null 2>&1 || true
  rm -rf "$work"
  now=$(date +%s)
  if [ "$rc" -eq 0 ]; then
    ok=1; last=$now
    log "RESTORE TEST OK in $((now - start)) s"
  else
    ok=0; last=$(prom_value "$prom" "${metric}_last_success_timestamp_seconds")
    log "RESTORE TEST FAILED (exit $rc)"
  fi
  {
    echo "# HELP ${metric}_last_result 1 if the last restore test passed, 0 if it failed."
    echo "# TYPE ${metric}_last_result gauge"
    echo "${metric}_last_result $ok"
    echo "# HELP ${metric}_last_run_timestamp_seconds When the last restore test ended."
    echo "# TYPE ${metric}_last_run_timestamp_seconds gauge"
    echo "${metric}_last_run_timestamp_seconds $now"
    if [ -n "$last" ]; then
      echo "# HELP ${metric}_last_success_timestamp_seconds When the last passing restore test ended."
      echo "# TYPE ${metric}_last_success_timestamp_seconds gauge"
      echo "${metric}_last_success_timestamp_seconds $last"
    fi
  } | write_prom "$prom" || log "could not write the restore-test metrics"
  exit "$rc"
}
trap finish EXIT
trap 'exit 1' INT TERM

# Wait up to 60 s for a command to succeed.
wait_for() {
  i=0
  until "$@" >/dev/null 2>&1; do
    i=$((i + 1)); [ "$i" -lt 60 ] || return 1; sleep 1
  done
}

[ "$metric" = homelab_restore_test ] || offsite_ready
log "restic: check --read-data"
restic_run -- check --quiet --read-data

log "restic: restore the latest nightly snapshot"
restic_run -v "$work:/restore" -- restore latest --quiet --host homelab --tag nightly --target /restore
data="$work/data"
[ -f "$data/MANIFEST" ] || die "restored snapshot has no MANIFEST"

# --- Prometheus ------------------------------------------------------------
[ -d "$data/prometheus" ] || die "no Prometheus data in the snapshot"
# Read-write on purpose: promtool opens the TSDB through a sandbox folder it
# creates inside it. This is the throwaway restored copy, not the live volume.
blocks=$(docker run --rm --network none --user "$(id -u):$(id -g)" --entrypoint promtool -v "$data/prometheus:/p" \
  "$PROMETHEUS_IMAGE" tsdb list /p | awk 'NR > 1' | wc -l)
[ "$blocks" -gt 0 ] || die "Prometheus: no readable block"
log "Prometheus: $blocks block(s) readable"

# --- Grafana ---------------------------------------------------------------
[ -f "$data/grafana/grafana.db" ] || die "no Grafana database in the snapshot"
docker run --rm --network none -v "$data/grafana:/g:ro" "$PYTHON_IMAGE" python3 -I -c '
import sqlite3, sys
c = sqlite3.connect("file:/g/grafana.db?mode=ro&immutable=1", uri=True)
r = c.execute("pragma integrity_check").fetchone()[0]
n = c.execute("select count(*) from sqlite_master where type = ?", ("table",)).fetchone()[0]
print("Grafana: integrity_check", r, "-", n, "tables")
sys.exit(0 if r == "ok" and n > 0 else 1)
' || die "Grafana: restored database is damaged"

# --- PostgreSQL ------------------------------------------------------------
if [ -d "$data/postgres" ]; then
  pgpw=$(od -An -N16 -tx1 /dev/urandom | tr -d ' \n')
  docker run -d --name "$P-pg" --network none --tmpfs /var/lib/postgresql \
    -e POSTGRES_PASSWORD="$pgpw" -v "$data/postgres:/dumps:ro" "$POSTGIS_IMAGE" >/dev/null
  # The image first runs a temporary server on the Unix socket only; asking
  # over 127.0.0.1 waits for the final one.
  wait_for docker exec "$P-pg" pg_isready -U postgres -h 127.0.0.1 \
    || die "PostgreSQL: throwaway server did not start"
  for f in "$data"/postgres/*.dump; do
    db=$(basename "$f" .dump | tr -c 'a-zA-Z0-9\n' '_')
    docker exec "$P-pg" createdb -U postgres "$db"
    docker exec "$P-pg" pg_restore -U postgres --no-owner --no-privileges --exit-on-error -d "$db" "/dumps/$(basename "$f")" \
      || die "PostgreSQL: pg_restore of $(basename "$f") failed"
    tables=$(docker exec "$P-pg" psql -U postgres -d "$db" -Atc \
      "select count(*) from information_schema.tables where table_schema not in ('pg_catalog','information_schema','tiger','tiger_data','topology')")
    [ "$tables" -gt 0 ] || die "PostgreSQL: $(basename "$f") restored with no tables"
    log "PostgreSQL: $(basename "$f") restored, $tables table(s)"
  done
fi

# --- Volumes (EXTRA_VOLUMES) -----------------------------------------------
if [ -d "$data/volumes" ]; then
  check_volumes "$data/volumes" || die "volumes: see above"
fi

# --- Folders (EXTRA_DIRS) --------------------------------------------------
# Each folder must come back with files and, if it is a git repository (the
# password store), with its whole history intact.
if [ -d "$data/dirs" ]; then
  # find, not a glob: folder names often start with a dot (.password-store).
  find "$data/dirs" -mindepth 1 -maxdepth 1 -type d >"$work/dirs.list"
  [ -s "$work/dirs.list" ] || die "folders: none restored"
  while IFS= read -r d; do
    n=$(find "$d" -type f | wc -l)
    [ "$n" -gt 0 ] || die "folder $(basename "$d"): restored empty"
    if [ -d "$d/.git" ]; then
      git -c safe.directory="$d" -C "$d" fsck --full --no-progress >/dev/null 2>&1 \
        || die "folder $(basename "$d"): git fsck failed"
      log "folder $(basename "$d"): $n file(s), git history intact ($(git -c safe.directory="$d" -C "$d" rev-list --count HEAD) commits)"
    else
      log "folder $(basename "$d"): $n file(s)"
    fi
  done <"$work/dirs.list"
fi

# --- InfluxDB --------------------------------------------------------------
if [ -d "$data/influxdb" ]; then
  docker run -d --name "$P-influx" --network none --tmpfs /var/lib/influxdb:uid=1500,gid=1500 \
    -e INFLUXDB_HTTP_BIND_ADDRESS=127.0.0.1:8086 -e INFLUXDB_BIND_ADDRESS=127.0.0.1:8088 \
    -e INFLUXDB_REPORTING_DISABLED=true -e INFLUXDB_HTTP_LOG_ENABLED=false \
    -v "$data/influxdb:/backup:ro" "$INFLUXDB_IMAGE" >/dev/null
  wait_for docker exec "$P-influx" curl -sf http://127.0.0.1:8086/ping || die "InfluxDB: throwaway server did not start"
  # As root: the restored files keep your uid and mode 600, and the image runs
  # as its own user. Only this client reads them; it sends them over loopback.
  docker exec -u 0 "$P-influx" influxd restore -portable -host 127.0.0.1:8088 /backup >/dev/null \
    || die "InfluxDB: restore failed"
  dbs=$(docker exec "$P-influx" influx -host 127.0.0.1 -port 8086 -format csv -execute 'SHOW DATABASES' | awk -F, 'NR > 1 && $2 != "_internal" { print $2 }' | tr '\n' ' ')
  [ -n "$dbs" ] || die "InfluxDB: no database after restore"
  for db in $dbs; do
    m=$(docker exec "$P-influx" influx -host 127.0.0.1 -port 8086 -database "$db" -format csv -execute 'SHOW MEASUREMENTS' | awk 'NR > 1' | wc -l)
    [ "$m" -gt 0 ] || die "InfluxDB: $db restored empty"
    log "InfluxDB: $db restored, $m measurement(s)"
  done
fi
