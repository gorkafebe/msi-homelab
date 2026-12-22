# 25 — Disk health

**Status:** verified (2026-12-22): installed on the server; the drive reads
healthy and the metrics reach Prometheus.

## Goal

Know that the drive is wearing out or losing data before it dies
([decision 0046](../decisions/0046-protections-checked-by-effect-and-disk-health.md)).

## Steps

One command per line; the first one matters, the files are named from the repository root:

```sh
cd ~/msi-homelab
sudo apt install --no-install-recommends smartmontools
sudo install -m 644 host/systemd/homelab-disk-health.service /etc/systemd/system/
sudo install -m 644 host/systemd/homelab-disk-health.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now homelab-disk-health.timer
sudo systemctl start homelab-disk-health.service
```

(`--no-install-recommends`: no mail server just for smartd's messages.)

## Verify

After a minute, when the health timer has run:

```sh
grep -v '^#' stacks/monitoring/textfile/disk.prom
```

`homelab_disk_smart_ok 1`, and the panel's "Protections" row shows the disk. If it
is 0, look at what smartctl said: `head -n 40 /run/homelab-smart/disk.json`.

| Alert | Fires when | What to do |
|---|---|---|
| The disk reports a problem | the drive says it is failing, or cannot be read, for 10 min | check that the last backup is good, run a restore test, order a drive |
| New data errors on the disk | the lifetime count grew in 24 h | the same, now |
| Disk rated endurance above 80 % | wear above 80 % | plan the replacement |
| Disk health not read for 3 hours | the timer stopped | `systemctl status homelab-disk-health.timer` |

## Undo

```sh
sudo systemctl disable --now homelab-disk-health.timer
sudo rm /etc/systemd/system/homelab-disk-health.service /etc/systemd/system/homelab-disk-health.timer
sudo rm -r /run/homelab-smart
```
