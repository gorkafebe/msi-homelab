# 0044 — Hangs: a hardware watchdog, a reboot on panic, and an alert after an unclean boot

**Status:** in force (2026-12-18), corrected 2026-12-21. The panic's log, the
unclean-boot metric and systemd feeding the watchdog were seen working.
**That the watchdog resets this machine is not proven**, and the reboot on
panic is not tested yet ([runbook page 24](../runbook/24-hangs-and-watchdog.md)).

**Context.** On 2026-12-05 the server froze and stayed frozen for almost
four days, until someone pressed the power button: the journal of that boot
just stops, with no shutdown. Nothing on the machine could recover it.
Ubuntu's kernel packages blacklist every watchdog driver, so there was no
`/dev/watchdog`, and `kernel.panic = 0` makes a panicked kernel wait forever.
A laptop has no management controller, and a smart plug cannot power-cycle a
machine with a battery. The outside heartbeat ([0042](0042-power-cuts-clean-poweroff-and-heartbeat.md))
did report it — the "down" alert arrived that day — but it can only report an
outage, not end it: detection worked, recovery did not exist.

**Decision.**

- **The chipset's watchdog** (Intel TCO, `iTCO_wdt`; the platform device is
  there, the ACPI WDAT table is not) loaded by a oneshot unit early at boot,
  because `systemd-modules-load` honours the blacklist and `modprobe <name>`
  does not. **systemd feeds it** (`RuntimeWatchdogSec=60s`; it opens the
  device as soon as the driver appears): if the kernel
  or PID 1 stops, the chipset resets the machine 1-2 minutes later.
  `RebootWatchdogSec=10min` (systemd's default) covers a reboot that hangs.
- **Reboot on kernel failure:** `kernel.panic = 10`, `softlockup_panic = 1`,
  `hardlockup_panic = 1` (the NMI watchdog is already on). The panic's log is
  kept by `efi_pstore` and saved by `systemd-pstore` at the next boot.
  Not set: `panic_on_oops` (one driver's oops would become an outage) and
  `hung_task_panic` (USB power-management threads already sleep
  uninterruptibly at idle, [lessons](../lessons.md#load-average-about-1-at-idle)).
- **An alert after an unclean boot:** the health timer exports whether the
  previous boot ended with journald's "Journal stopped"; a rule fires during
  the first day after a boot that did not. A watchdog reset can be quicker
  than the heartbeat's grace time, so without this rule a hang would go
  unnoticed.
- **The heartbeat now also means "alerting works":** it is sent only while
  Prometheus and Grafana answer their health checks; otherwise the run is
  skipped and the outside service reports "down" after its grace time.

**Alternatives.** `softdog` (a software timer in the same kernel: it does not
fire when the kernel itself hangs); the `watchdog` daemon (one more service;
systemd already does it); `panic_on_oops` (see above); kdump (reserves
memory and needs a second kernel; pstore is enough to start); an outside
device that power-cycles the server (impossible with a battery).

**Consequences.** A hang now ends in a reset — an unclean stop, like a power
loss for the databases (InfluxDB, Prometheus and PostgreSQL recover from
their logs; the monthly restore test checks the backups). A watchdog reset
during a power cut on low battery meets the boot guard of
[0043](0043-wake-after-power-cut-rtc-alarm.md), which powers off again.
If a fault resets the machine repeatedly, the "unclean restart" alert fires
once a day and the heartbeat flaps; the fix is then the cause, not the
watchdog. A false reset needs PID 1 to stall for a minute, which a busy but
working machine does not do.

**First test, 2026-12-18.** With `kernel.panic = 0` the kernel was crashed
while systemd held the watchdog. The next boot began **30 minutes** later, not
the expected 1-2: either somebody pressed the power button or the chipset did
not reset the machine. Others report the same watchdog (iTCO version 6, Alder
Lake) armed and never resetting
([EFI Boot Guard list](https://groups.google.com/g/efibootguard-dev/c/PL0Yaz4ugrk/m/1jsbrb8RAwAJ),
read 2026-12-21). Until a timed test passes, count on the reboot on panic
and lockup for the hangs the kernel can notice, and on nothing for the rest.

After that boot the watchdog was **off** for three days and nothing said so:
the unit had a condition on a device that appears 0.2 s later. The condition
is gone, and the health timer now exports `homelab_watchdog_active`, read from
the device itself, with an alert
([0046](0046-protections-checked-by-effect-and-disk-health.md)).
