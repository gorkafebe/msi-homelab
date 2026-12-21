# 0046 — Protections are checked by their effect; failed units and the disk are watched

**Status:** in force (2026-12-21) for the host metrics; disk health written and
tested on invented data, not installed yet
([runbook page 25](../runbook/25-disk-health.md)).

**Context.** The watchdog and the USB rule of [0044](0044-hangs-watchdog-and-panic-reboot.md)
and [0045](0045-usb-controller-without-runtime-suspend.md) were installed, enabled
and without effect for three days. A failed systemd unit raised no alert unless
it had a metric of its own. And the one drive that holds the data **and** its
backups was watched only by temperature.

**Decision.**

- `scripts/host-health.sh`, run every minute by the existing health timer without
  sudo, exports what is in force, not what is installed: whether a program holds
  the watchdog, whether the USB controller may suspend, how the last boot ended,
  and every failed unit by name. Each has an alert.
- Drive health from `smartctl` every hour. **Root runs only the system binary**,
  which writes a file in `/run`; the repository's scripts read it as the normal
  user. A file that is missing data counts as an unhealthy drive.
- A failure of these checks never stops the heartbeat.
- The scripts that protect the host have offline tests in CI, and CI loads the
  alert rules in a throwaway Grafana: a rule file it rejects stops Grafana, and
  every alert with it.

**Alternatives.** smartctl_exporter (its documented container is privileged and
runs as root, always on); node_exporter's systemd collector (needs the D-Bus
socket in the container and exports every unit); `OnFailure=` in each unit (has
to be added to each one, and misses the system's own).

**Consequences.** One more package (`smartmontools`). A failed homelab job may
send two alerts, its own and the generic one. SMART predicts only some failures:
it buys time, it does not replace a copy on another disk
([0047](0047-second-backup-repository.md)).
