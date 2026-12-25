# 15 — Backups

**Status:** verified locally (2026-11-30): a nightly backup ran without
stopping any service and the restore test restored it and opened every part.
**Every copy is still on the server's own SSD**: no second medium and no
off-site copy yet ([decision 0031](../decisions/0031-nightly-restic-without-stopping.md)).

## Goal

The SSD is not a backup. Follow 3-2-1: three copies, on two kinds of media,
one off-site — and a backup only counts once a **restore** has been tested
([decision 0025](../decisions/0025-backups-before-real-data.md)).

## What is backed up

| Data | How (no service is stopped) | Worth it? |
|---|---|---|
| Prometheus history (`<project>_prometheus-data`) | TSDB snapshot through the admin API | low: 30 days of host metrics, but cheap |
| Grafana database (`<project>_grafana-data`) | SQLite online backup API, plus the volume's other files | low: dashboards and datasources are in git |
| Garmin data (`<project>_influxdb-data`, if the module runs) | `influxd backup -portable` | **yes**: personal health history |
| Other PostgreSQL databases (optional, `PG_DUMP_CONTAINERS`) | `pg_dump`, custom format | depends on the app |
| Files of other apps in Docker volumes (optional, `EXTRA_VOLUMES`) | copied read-only after the databases ([decision 0049](../decisions/0049-volumes-of-other-apps-in-the-backup.md)) | yes, if you dump the app's database |
| Folders of your user (optional, `EXTRA_DIRS`), e.g. the password store | copied as they are; the restore test runs `git fsck` on repositories | yes for the password store ([page 17](17-password-store.md)) |
| Configuration | this git repository (push it) | yes |
| `.env`, the restic key | **not** in the backup: kept in the password store ([page 17](17-password-store.md)) | yes — without the key nothing can be restored |
| Garmin session tokens | not backed up: a fresh login is safer than a copied session | no |

restic encrypts, deduplicates and compresses; it keeps 7 daily, 4 weekly and
12 monthly snapshots. The first backup of this server: 310 MiB staged, 178 MiB
in the repository, 6 s.

## Setup (once)

1. Prometheus needs `--web.enable-admin-api` (already in
   `stacks/monitoring/compose.yaml`); apply it with
   `docker compose -p <project> --env-file ../../.env up -d prometheus` from
   `stacks/monitoring`.
2. Key, settings and repository:

   ```sh
   scripts/backup-init.sh
   ```

   It creates `~/.config/homelab/restic-password` (random, mode 600, never
   printed), `~/.config/homelab/backup.conf` (from
   [`scripts/backup.conf.example`](../../scripts/backup.conf.example)) and the
   repository in `~/backups/restic`. **Copy the key into the password
   store now** ([page 17](17-password-store.md)). To dump another PostgreSQL container, add its name to
   `PG_DUMP_CONTAINERS` in `backup.conf` (that file is not in git), and the
   volume with its files, if any, to `EXTRA_VOLUMES`.
3. Run both jobs once by hand and read their last line:

   ```sh
   scripts/backup-nightly.sh          # ... done in N s
   scripts/backup-restore-test.sh     # ... RESTORE TEST OK
   ```

4. Install the timers: copy the four files in
   [`host/systemd/`](../../host/systemd/) named `homelab-*` to
   `/etc/systemd/system/`, replace `<user>` and `<repo>`, then

   ```sh
   sudo systemctl daemon-reload
   sudo systemctl enable --now homelab-backup.timer homelab-restore-test.timer
   systemctl list-timers 'homelab-*'
   ```

## Verify

- The dashboard's "Last backup age" (hours), "Last backup result" (1) and
  "Last restore test age" (days) panels.
- `journalctl -u homelab-backup.service -n 20` and
  `journalctl -u homelab-restore-test.service -n 20`.
- What a snapshot holds: the `MANIFEST` file in it lists every file and size.

## Restore (by hand)

The monthly test proves that each part can be restored and opened; putting it
back into the **running** services is this manual procedure (not done yet on
this server). First get the files:

```sh
# from the repository root; restores the latest snapshot into ~/restore/data/
mkdir -p ~/restore
sh -c '. scripts/backup-lib.sh; NAME=restore root=$PWD; load_conf
       restic_run -- snapshots
       restic_run -v "$HOME/restore:/restore" -- restore latest --target /restore'
```

Then, one part at a time:

- **Prometheus or Grafana:** `docker compose -p <project> stop <service>`,
  empty the volume and copy the restored folder into it with a throwaway
  `busybox` container (owner: `65534` for Prometheus, `472` for Grafana),
  `docker compose -p <project> start <service>`.
- **InfluxDB:** into the running server, database by database:
  `docker cp ~/restore/data/influxdb <influxdb container>:/tmp/r` and
  `docker exec -u 0 <influxdb container> influxd restore -portable -host 127.0.0.1:8088 /tmp/r`
  (as root: the copied files are not readable by the image's own user)
  (it refuses to overwrite an existing database: drop it first, or restore
  with `-db GarminStats -newdb GarminStats_restored`).
- **PostgreSQL:** `pg_restore --clean --if-exists -d <database>` inside the
  app's database container, with the app stopped.
- **A volume of an app** (`EXTRA_VOLUMES`), with the app stopped and the volume
  empty: copy the folder back and give each file its owner and mode again:

  ```sh
  docker run --rm --network none -v <volume>:/v -v ~/restore/data/volumes:/in:ro busybox:1.37.0 sh -euc '
    cp -a "/in/$1/." /v/; cd /v
    while read -r owner mode path; do
      chown -h "$owner" "$path"; [ -L "$path" ] || chmod "$mode" "$path"
    done <"/in/$1.owners"' _ <volume>
  ```

## Off-site and a second medium (planned)

**To keep this repository and add a second one, follow [page 26](26-second-backup.md)**
(recommended). To move the only repository instead:

Point `RESTIC_REPOSITORY` in `backup.conf` at the new place (a mounted disk
path, or `s3:…`, `sftp:…`, `rest:…`) with the provider's keys in
`RESTIC_CREDENTIALS_FILE`, run `scripts/backup-init.sh` again and then both
jobs by hand.

## Moving volumes with the stack stopped

`scripts/backup-volumes.sh <project> <folder>` still archives the volumes as
`.tar.gz` with the stack stopped; it is the tool for moving a deployment
([page 13](13-monitoring.md)), not for daily backups.

- **`<project>_influxdb-data` is health data** and the places where you train,
  and the archive is **not encrypted** (mode 600 only). Encrypt it before it
  leaves the machine: `gpg --symmetric <file>`, or use the restic backup above.
- **The Garmin tokens are left out**: they open the Garmin account without a
  password. `--with-tokens` includes them, for moving to another machine
  without a new login. Copy that archive over SSH, delete it at both ends
  afterwards, and never run the fetcher in two places with the same tokens.

To restore one of these archives, with the stack stopped and into an **empty**
volume (check first: this writes into it):

```sh
cd <folder> && sha256sum -c <archive>.sha256
docker run --rm --network none -v <project>_influxdb-data:/v -v "$PWD":/in:ro busybox:1.37.0 \
  sh -c '[ -z "$(ls -A /v)" ] && tar xzpf "/in/$1" -C /v' _ <archive>
```

`tar` keeps owners and modes. Tested with a month of invented data
(2026-12-25): archived, unpacked into a new InfluxDB, same number of points.

## Undo

`sudo systemctl disable --now homelab-backup.timer homelab-restore-test.timer`,
remove the unit files, then delete `~/backups/restic` and `~/.config/homelab/`.
