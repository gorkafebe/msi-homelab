# 0031 — Nightly restic backup without stopping services; local until a second medium exists

**Status:** in force (2026-11-30). Off-site and second-medium copies: planned.

**Context.** Decision [0025](0025-backups-before-real-data.md) asks for
backups before real data, with a restore test. The first tool,
`scripts/backup-volumes.sh`, needs the stack stopped. The server has only its
internal SSD; no external disk or off-site service has been chosen yet.

**Decision.**

- Every night at 04:00 (systemd timer), consistent copies **while everything
  runs**: a Prometheus TSDB snapshot through its admin API, Grafana's SQLite
  database through SQLite's online backup API, `influxd backup -portable` for
  the Garmin data, `pg_dump` for any PostgreSQL container listed in a local
  file. Then `restic backup`, `forget --prune` (7 daily, 4 weekly, 12
  monthly) and `check`.
- The 1st of every month, a restore test: `restic check --read-data`, then the
  latest snapshot is restored and each part opened in throwaway containers
  without network. Both jobs write metrics that the dashboard shows.
- restic runs in a pinned container, without network while the repository is
  local. The repository lives on the same SSD for now (`~/backups/restic`);
  an off-site repository is a change of `RESTIC_REPOSITORY` in the local
  settings file.
- Prometheus runs with `--web.enable-admin-api`, which the snapshot needs.

**Alternatives.** Stop the stack for a tar archive every night (a daily gap in
the panel); copy Prometheus' live folder (blocks can vanish mid-copy during
compaction); skip Prometheus (30 days of host metrics, low value — but the
snapshot is cheap).

**Consequences.** No downtime. The admin API can also delete series; it is
bound to `127.0.0.1` like the rest, so only processes on this machine reach
it — the same boundary as the Docker socket. **Until a copy leaves this SSD,
these are protection against mistakes and corruption, not against losing the
disk or the machine.** The restic key must be kept somewhere else as well.
