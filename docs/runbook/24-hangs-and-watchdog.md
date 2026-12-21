# 24 — Hangs: the hardware watchdog, reboot on panic, and the USB controller

**Status:** partly working (2026-12-21). Seen: systemd feeds the watchdog once
the driver is loaded, the panic's log is saved, an unclean boot is detected.
**Not proven:** that the watchdog resets this machine (the first test took 30
minutes, see step 3). To do: the corrected files (step 1), both tests again, two
weeks of observation.

## Goal

A frozen server resets itself within minutes instead of waiting for someone
to press the power button, says so on the phone, and keeps the reason
([decision 0044](../decisions/0044-hangs-watchdog-and-panic-reboot.md)).
The USB controller, which died in every boot, stops doing so
([decision 0045](../decisions/0045-usb-controller-without-runtime-suspend.md)).

## What happened

On 2026-12-05 the server froze 48 minutes after the kernel declared the USB
controller dead, and stayed frozen for almost four days. The journal of that
boot ends with no shutdown. To see the same on any machine:

```sh
journalctl --list-boots | tail -n 5                 # one line per boot
journalctl -b -1 -n 3 -o short-iso                  # "Journal stopped" = clean shutdown
journalctl -k -b -g 'HC died' -o short-iso          # USB controller deaths in this boot
```

## Requirements

- Physical access during the tests: they reset the machine.
- This repository's `main` with these changes on the server, and Grafana
  restarted so it loads the two new rules ([page 18](18-alerts.md#3-apply)):
  the tests then also check the alerts.
- A successful nightly backup (the dashboard's "Last backup result"): the
  tests stop the machine uncleanly.

## Steps

### 1. Install the four files

One command per line (from the repository root):

```sh
sudo install -m 644 host/systemd/homelab-watchdog-load.service /etc/systemd/system/
sudo install -D -m 644 host/systemd/50-homelab-watchdog.conf /etc/systemd/system.conf.d/50-homelab-watchdog.conf
sudo install -m 644 host/sysctl/90-homelab-panic.conf /etc/sysctl.d/
sudo install -m 644 host/udev/90-homelab-xhci-no-runtime-pm.rules /etc/udev/rules.d/
sudo rm -f /etc/udev/rules.d/50-homelab-xhci-no-runtime-pm.rules   # its first, ineffective name
sudo systemctl daemon-reload
sudo systemctl enable homelab-watchdog-load.service
sudo sysctl --system
```

`sysctl -n kernel.panic` now prints `10`. The USB rule starts working at the
next boot. **Reboot normally now** (`sudo reboot`) and run the checks of step 4
before any test: on 2026-12-18 both files were installed and enabled, and
neither worked after the boot.

### 2. Load the driver and look at it

```sh
sudo modprobe iTCO_wdt
sudo wdctl
journalctl -k -b -g iTCO -o cat
```

`wdctl` must show `iTCO_wdt`. systemd opens the device as soon as the driver
appears, without a reboot: `Timeout: 60 seconds` (the driver's own default
is 30) and

```sh
systemctl show -p WatchdogDevice -p WatchdogLastPingTimestamp   # /dev/watchdog0, seconds ago
cat /sys/class/watchdog/watchdog0/state                         # active
```

Seen on 2026-12-18. If the kernel log says the firmware has disabled the
reboot ("NO_REBOOT"), the watchdog cannot reset this machine: stop here,
undo, and write it in decision 0044.

### 3. Test the watchdog with a hung kernel (resets the machine)

Only with `homelab_watchdog_active 1` in
`stacks/monitoring/textfile/host.prom`. systemd holds the device, so the test
is the real case: a kernel that stops and does not reboot by itself. Turn
the reboot on panic off for this boot only, then crash the kernel:

```sh
sudo sysctl -w kernel.panic=0
sudo sh -c 'sync; echo c > /proc/sysrq-trigger'
```

**Start a stopwatch and do not touch the machine for 5 minutes.** Write down
which of the two happens:

- it restarts by itself within 1-2 minutes: the watchdog works;
- it is still frozen after 5 minutes: the watchdog does **not** reset this
  machine. Hold the power button, and write it in decision 0044; the reboot
  on panic (step 5) is then the only automatic way back.

On 2026-12-18 the next boot began 30 minutes after the crash, which
suggests the second.

### 4. Check after that boot

```sh
sudo wdctl                                                  # Timeout: 60 seconds; held by systemd
systemctl show -p RuntimeWatchdogUSec                       # 1min
systemctl is-active homelab-watchdog-load.service           # active
cat /sys/bus/pci/devices/0000:00:14.0/power/control         # on
grep -v '^#' stacks/monitoring/textfile/host.prom           # watchdog_active 1, runtime_pm_off 1
# after a test, not after a normal reboot:
journalctl -b -1 -n 1 -o cat                                # NOT "Journal stopped"
grep -h previous_boot_clean stacks/monitoring/textfile/boot.prom   # 0
```

After a test, within a few minutes the phone receives **"The server restarted without a
clean shutdown"**.

The panic's log is under `/var/lib/systemd/pstore/`
(`sudo ls -R /var/lib/systemd/pstore`).

### 5. Test the reboot on panic (resets the machine again)

The same crash with `kernel.panic = 10` in force:

```sh
sudo sh -c 'sync; echo c > /proc/sysrq-trigger'
```

Expected: the kernel itself reboots 10 s after the panic, before the
watchdog would; back after a normal boot, with the same alert.

## Verify, every day for two weeks

- The panel or `grep xhci stacks/monitoring/textfile/boot.prom`: `0`. Any
  "USB controller died" alert means the rule did not help: next step in
  decision 0045.
- No unclean restart that you did not cause.
- The idle power on the panel: compare the week before and after; write the
  difference in decision 0045.

## If the server does not come back

Go to it, hold the power button, and read the previous boot's end with
`journalctl -b -1 -n 50`. If the watchdog resets it again and again, undo
step 1's watchdog lines first (the files below), then look for the cause.

## Undo

```sh
sudo systemctl disable homelab-watchdog-load.service
sudo rm /etc/systemd/system/homelab-watchdog-load.service /etc/systemd/system.conf.d/50-homelab-watchdog.conf
sudo rm /etc/sysctl.d/90-homelab-panic.conf /etc/udev/rules.d/90-homelab-xhci-no-runtime-pm.rules
sudo sysctl -w kernel.panic=0 kernel.softlockup_panic=0 kernel.hardlockup_panic=0
sudo reboot
```
