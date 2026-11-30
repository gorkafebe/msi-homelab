#!/bin/sh
# One-time setup of the nightly backup (docs/runbook/15-backups.md).
#
#   scripts/backup-init.sh
#
# 1. ~/.config/homelab/ (mode 700) with:
#    - restic-password: a random 64-character key, mode 600, NEVER printed.
#      Without it every backup is unreadable: copy it into your password
#      manager yourself (cat it in your own terminal);
#    - backup.conf: settings, from scripts/backup.conf.example.
#    Existing files are never overwritten.
# 2. The restic repository, if it does not exist yet (local repositories:
#    the folder is created with mode 700).
# Run it again at any time: it only adds what is missing.
set -eu

NAME=backup-init
root=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
umask 077
mkdir -p "$HOME/.config/homelab"
chmod 700 "$HOME/.config/homelab"

pw="$HOME/.config/homelab/restic-password"
if [ -e "$pw" ]; then
  echo "kept $pw"
else
  od -An -N32 -tx1 /dev/urandom | tr -d ' \n' >"$pw"
  echo "created $pw (mode 600, value not shown)"
fi

conf=${HOMELAB_BACKUP_CONF:-"$HOME/.config/homelab/backup.conf"}
if [ -e "$conf" ]; then
  echo "kept $conf"
else
  cp "$root/scripts/backup.conf.example" "$conf"
  echo "created $conf (all defaults; edit it to add PG_DUMP_CONTAINERS)"
fi

# shellcheck source=scripts/backup-lib.sh
. "$root/scripts/backup-lib.sh"
load_conf

case "$RESTIC_REPOSITORY" in
  /*) mkdir -p "$RESTIC_REPOSITORY"; chmod 700 "$RESTIC_REPOSITORY"
      [ -e "$RESTIC_REPOSITORY/config" ] && { echo "kept repository $RESTIC_REPOSITORY"; exit 0; } ;;
  *)  restic_run -- cat config >/dev/null 2>&1 && { echo "kept repository $RESTIC_REPOSITORY"; exit 0; } ;;
esac
restic_run -- init --quiet
echo "created restic repository $RESTIC_REPOSITORY"
echo "NEXT: copy $pw into your password manager (cat it yourself); without it nothing can be restored."
