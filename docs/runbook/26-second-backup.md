# 26 — A second backup repository, off this disk

**Status:** planned (2026-12-21). The scripts are tested: `make backup-test`, and a
rehearsal with the server's real backup into a temporary folder of the same
disk (copy 9 s, restore test 8 s). The destination is not chosen.

## Goal

The data survives the loss of the drive or of the whole machine
([decision 0047](../decisions/0047-second-backup-repository.md)).

## Requirements

- The restic password in the password store **and** that store recoverable without
  this server ([page 17](17-password-store.md)): the copy is useless without it.
- A place: object storage (`s3:`, `b2:`) or a `rest:` server. `sftp:` needs an SSH
  key inside restic's container, which `restic_run` does not provide. A folder on
  an external disk works too, but not as the only copy.
- Preferably a key that cannot delete, and `OFFSITE_KEEP=""`.

## Steps

1. The provider's keys in a file of their own, as `KEY=value` lines, for example
   `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY`:

   ```sh
   umask 077
   nano ~/.config/homelab/offsite-credentials
   ```

2. In `~/.config/homelab/backup.conf`:

   ```sh
   OFFSITE_REPOSITORY=s3:https://<endpoint>/<bucket>
   OFFSITE_CREDENTIALS_FILE=$HOME/.config/homelab/offsite-credentials
   ```

3. Create it, make the first copy and restore from it, by hand:

   ```sh
   scripts/backup-offsite.sh --init
   scripts/backup-offsite.sh
   scripts/backup-restore-test.sh --offsite      # must end in RESTORE TEST OK
   ```

4. Only then, the timers:

   ```sh
   for f in homelab-offsite.service homelab-offsite.timer homelab-offsite-restore-test.service homelab-offsite-restore-test.timer; do
     sed "s#<user>#$USER#; s#<repo>#$PWD#" host/systemd/$f | sudo tee /etc/systemd/system/$f >/dev/null; done
   sudo systemctl daemon-reload
   sudo systemctl enable --now homelab-offsite.timer homelab-offsite-restore-test.timer
   ```

## Verify

- `grep -v '^#' stacks/monitoring/textfile/offsite.prom`: result 1.
- The panel's "Second backup age"; the alerts fire on a failed copy, none for 50
  hours, or a restore test that failed or is older than 35 days.
- Once a year: restore on **another machine**, with only the password store's clone
  and this repository.

## Undo

`sudo systemctl disable --now homelab-offsite.timer homelab-offsite-restore-test.timer`,
remove the four unit files, and empty `OFFSITE_REPOSITORY` in `backup.conf`.
