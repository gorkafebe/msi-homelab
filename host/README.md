# host/ — configuration templates for the server itself

Sanitized templates of the files changed on the host during the setup in
[docs/runbook/](../docs/runbook/). They contain **placeholders, never real
values**: replace every `<...>` on the machine, never in this repository.

| Template | Goes to (on the server) | Mode | Runbook page |
|---|---|---|---|
| [netplan/55-cable-optional.yaml](netplan/55-cable-optional.yaml) | `/etc/netplan/55-cable-optional.yaml` | `600` | [03](../docs/runbook/03-network-wifi.md) |
| [netplan/60-wifi.yaml](netplan/60-wifi.yaml) | `/etc/netplan/60-wifi.yaml` | `600` (holds the Wi-Fi password) | [03](../docs/runbook/03-network-wifi.md) |
| [ssh/99-hardening.conf](ssh/99-hardening.conf) | `/etc/ssh/sshd_config.d/99-hardening.conf` | `644` | [04](../docs/runbook/04-ssh.md) |
| [logind/50-server-lid.conf](logind/50-server-lid.conf) | `/etc/systemd/logind.conf.d/50-server-lid.conf` | `644` | [05](../docs/runbook/05-headless.md) |
| [grub/consoleblank.txt](grub/consoleblank.txt) | one value added to `GRUB_CMDLINE_LINUX_DEFAULT` in `/etc/default/grub` | — | [05](../docs/runbook/05-headless.md) |
| [docker/docker.sources](docker/docker.sources) | `/etc/apt/sources.list.d/docker.sources` | `644` | [07](../docs/runbook/07-docker.md) |
| [docker/daemon.json](docker/daemon.json) | `/etc/docker/daemon.json` | `644` | [07](../docs/runbook/07-docker.md) |
| [systemd/battery-charge-limit.service](systemd/battery-charge-limit.service) | `/etc/systemd/system/battery-charge-limit.service` | `644` | [09](../docs/runbook/09-battery-limit.md) |
| [systemd/homelab-backup.service](systemd/homelab-backup.service) | `/etc/systemd/system/homelab-backup.service` | `644` | [15](../docs/runbook/15-backups.md) |
| [systemd/homelab-backup.timer](systemd/homelab-backup.timer) | `/etc/systemd/system/homelab-backup.timer` | `644` | [15](../docs/runbook/15-backups.md) |
| [systemd/homelab-restore-test.service](systemd/homelab-restore-test.service) | `/etc/systemd/system/homelab-restore-test.service` | `644` | [15](../docs/runbook/15-backups.md) |
| [systemd/homelab-restore-test.timer](systemd/homelab-restore-test.timer) | `/etc/systemd/system/homelab-restore-test.timer` | `644` | [15](../docs/runbook/15-backups.md) |
| [systemd/homelab-health.service](systemd/homelab-health.service) | `/etc/systemd/system/homelab-health.service` | `644` | [18](../docs/runbook/18-alerts.md) |
| [systemd/homelab-health.timer](systemd/homelab-health.timer) | `/etc/systemd/system/homelab-health.timer` | `644` | [18](../docs/runbook/18-alerts.md) |
| [systemd/homelab-coach-analyze.service](systemd/homelab-coach-analyze.service), [.timer](systemd/homelab-coach-analyze.timer) | `/etc/systemd/system/` | `644` | [20](../docs/runbook/20-activity-analysis.md) |
| [systemd/homelab-coach-plan.service](systemd/homelab-coach-plan.service), [.timer](systemd/homelab-coach-plan.timer) | `/etc/systemd/system/` | `644` | [21](../docs/runbook/21-weekly-plan.md) |
| [systemd/homelab-power-wake.service](systemd/homelab-power-wake.service) | `/etc/systemd/system/homelab-power-wake.service` | `644` | [23](../docs/runbook/23-power-cuts.md) |
| [systemd/homelab-watchdog-load.service](systemd/homelab-watchdog-load.service) | `/etc/systemd/system/homelab-watchdog-load.service` | `644` | [24](../docs/runbook/24-hangs-and-watchdog.md) |
| [systemd/50-homelab-watchdog.conf](systemd/50-homelab-watchdog.conf) | `/etc/systemd/system.conf.d/50-homelab-watchdog.conf` | `644` | [24](../docs/runbook/24-hangs-and-watchdog.md) |
| [sysctl/90-homelab-panic.conf](sysctl/90-homelab-panic.conf) | `/etc/sysctl.d/90-homelab-panic.conf` | `644` | [24](../docs/runbook/24-hangs-and-watchdog.md) |
| [udev/90-homelab-xhci-no-runtime-pm.rules](udev/90-homelab-xhci-no-runtime-pm.rules) | `/etc/udev/rules.d/90-homelab-xhci-no-runtime-pm.rules` | `644` | [24](../docs/runbook/24-hangs-and-watchdog.md) |
| [systemd/homelab-disk-health.service](systemd/homelab-disk-health.service), [.timer](systemd/homelab-disk-health.timer) | `/etc/systemd/system/` | `644` | [25](../docs/runbook/25-disk-health.md) |
| [systemd/homelab-offsite.service](systemd/homelab-offsite.service), [.timer](systemd/homelab-offsite.timer) | `/etc/systemd/system/` | `644` | [26](../docs/runbook/26-second-backup.md) |
| [systemd/homelab-offsite-restore-test.service](systemd/homelab-offsite-restore-test.service), [.timer](systemd/homelab-offsite-restore-test.timer) | `/etc/systemd/system/` | `644` | [26](../docs/runbook/26-second-backup.md) |
| [upower/critical-power.txt](upower/critical-power.txt) | four values in `/etc/UPower/UPower.conf` | `644` | [23](../docs/runbook/23-power-cuts.md) |

Copy them with an editor (`sudo nano <destination>`), not by pasting long
shell here-documents: a here-document that is not closed correctly runs the
rest of the text as commands ([lessons](../docs/lessons.md#a-here-document-ran-documentation-as-commands)).
