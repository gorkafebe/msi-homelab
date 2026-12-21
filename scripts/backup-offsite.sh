#!/bin/sh
# Copies the nightly snapshots to a second restic repository, off this disk
# (decision 0047, runbook page 26).
#
#   scripts/backup-offsite.sh --init    once: create the second repository
#   scripts/backup-offsite.sh           after the nightly backup, by
#                                       host/systemd/homelab-offsite.timer
#
# The snapshots are copied as they are, encrypted: the services are not read
# again. OFFSITE_REPOSITORY in backup.conf says where; a local path (an
# external disk) must already hold the repository, so an unplugged disk is an
# error and never an empty folder filled by mistake.
# Writes homelab_offsite_* metrics (offsite.prom).
set -eu

NAME=homelab-offsite
root=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
# shellcheck source=scripts/backup-lib.sh
. "$root/scripts/backup-lib.sh"
load_conf
umask 077

mode=${1:-copy}
case "$mode" in copy|--init) ;; *) echo "usage: $0 [--init]" >&2; exit 2 ;; esac

from=$RESTIC_REPOSITORY
case "$from" in /*) ;; *) die "the nightly repository must be a local path to copy from" ;; esac
[ -f "$from/config" ] || die "no restic repository in $from"
use_offsite
[ "$OFFSITE_REPOSITORY" != "$from" ] || die "OFFSITE_REPOSITORY is the nightly repository itself"

# restic on the second repository, with the nightly one mounted as the source.
with_source() {
  restic_run -v "$from:/from" -e RESTIC_FROM_REPOSITORY=/from \
    -e RESTIC_FROM_PASSWORD_FILE=/run/restic-password -- "$@"
}

if [ "$mode" = --init ]; then
  case "$OFFSITE_REPOSITORY" in
    /*) [ -d "$OFFSITE_REPOSITORY" ] || die "create the folder $OFFSITE_REPOSITORY first (is the disk mounted?)" ;;
  esac
  # The same chunker parameters, or the copies would not deduplicate.
  with_source init --copy-chunker-params
  log "created the second repository; now run $0"
  exit 0
fi

mkdir -p "$(dirname -- "$STAGING_DIR")"
exec 9>"$STAGING_DIR.lock"
start=$(date +%s)

finish() {
  rc=$?
  trap - EXIT INT TERM
  now=$(date +%s)
  if [ "$rc" -eq 0 ]; then
    ok=1; last=$now; log "done in $((now - start)) s"
  else
    ok=0; last=$(prom_value offsite.prom homelab_offsite_last_success_timestamp_seconds); log "FAILED (exit $rc)"
  fi
  {
    echo "# HELP homelab_offsite_last_result 1 if the last copy to the second repository succeeded, 0 if it failed."
    echo "# TYPE homelab_offsite_last_result gauge"
    echo "homelab_offsite_last_result $ok"
    echo "# HELP homelab_offsite_last_success_timestamp_seconds When the last successful copy ended (0: never)."
    echo "# TYPE homelab_offsite_last_success_timestamp_seconds gauge"
    echo "homelab_offsite_last_success_timestamp_seconds ${last:-0}"
  } | write_prom offsite.prom || log "could not write the metrics"
  exit "$rc"
}
trap finish EXIT
trap 'exit 1' INT TERM

offsite_ready
# The nightly backup or a restore test may be running: wait up to an hour.
flock -w 3600 9 || die "another backup or restore test is still running"

log "restic: copy"
with_source copy --quiet --host homelab --tag nightly
if [ -n "$OFFSITE_KEEP" ]; then
  log "restic: forget and prune"
  # shellcheck disable=SC2086
  restic_run -- forget --quiet --host homelab --tag nightly $OFFSITE_KEEP --prune
fi
log "restic: check (metadata)"
restic_run -- check --quiet
