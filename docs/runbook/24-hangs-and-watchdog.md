# 24 — Hangs: the watchdog, reboot on panic, and the USB controller

**Status:** verified (2026-12-22): the software watchdog (back in 102 s after
PID 1 was killed), the reboot on panic (40 s), the panic's log, the unclean-boot
metric and the USB rule after a boot. The chipset's watchdog **does not work on
this laptop**. To do: two weeks of observation of the USB controller, until
2027-01-05.

## Goal

A hung server resets itself within minutes instead of waiting for someone
to press the power button, says so on the phone, and keeps the reason
([decision 0044](../decisions/0044-hangs-watchdog-and-panic-reboot.md)). One case is **not**
covered: a freeze of the whole hardware ([table in decision 0048](../decisions/0048-software-watchdog.md)).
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
  restarted so it loads the rules ([page 18](18-alerts.md#3-apply)):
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
next boot. **Reboot normally now** (`sudo reboot`): it also unloads the old
driver, if it was in use.

### 2. Check after the reboot

```sh
cat /sys/class/watchdog/watchdog*/identity                  # Software Watchdog, and nothing else
cat /sys/class/watchdog/watchdog0/state                     # active
systemctl show -p WatchdogDevice -p RuntimeWatchdogUSec     # /dev/watchdog0, 1min
sysctl -n kernel.panic                                      # 10
cat /sys/bus/pci/devices/0000:00:14.0/power/control         # on
grep -v '^#' stacks/monitoring/textfile/host.prom           # watchdog_active 1, runtime_pm_off 1
```

Never skip this: on 2026-12-18 the files were installed and enabled, and neither
worked after the boot.

### 3. Test the watchdog (resets the machine)

Only if step 2 is right. It kills PID 1, so nobody feeds the watchdog while the
kernel is alive:

```sh
sudo sh -c 'sync; kill -SEGV 1'
```

Expected: the terminal may go on answering for a minute, then the kernel panics
and reboots 10 s later. 2026-12-22: back in 102 s. **Do not touch the machine for 5 minutes**; it should be back
within about 2. If it is not, hold the power button and write it in decision 0048.

### 4. Test the reboot on panic (resets the machine)

Passed on 2026-12-21 (40 s). To repeat it, with `kernel.panic` at 10:

```sh
sudo sh -c 'sync; echo c > /proc/sysrq-trigger'
```

### 5. After each test

```sh
journalctl -b -1 -n 1 -o cat                                # NOT "Journal stopped"
grep -h previous_boot_clean stacks/monitoring/textfile/boot.prom   # 0
sudo ls -R /var/lib/systemd/pstore                          # the panic's log
```

Within a few minutes the phone receives **"The server restarted without a
clean shutdown"**.

## Verify, every day for two weeks

- The panel or `grep xhci stacks/monitoring/textfile/boot.prom`: `0`. Any
  "USB controller died" alert means the rule did not help: next step in
  decision 0045.
- No unclean restart that you did not cause.
- The idle power on the panel: compare the week before and after; write the
  difference in decision 0045.

## If the server does not come back

**First check that it is really off.** The screen goes black after a minute by
design (`consoleblank=60`): try `ssh` or the panel. A short press of the power
button on a running server powers it off (2026-12-22).

A normal reboot hung once, after a clean shutdown (2026-12-21, see decision
0048). If one does not come back, wait 12 minutes before the button: systemd's
reboot watchdog should end a hang in the kernel after 10.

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
