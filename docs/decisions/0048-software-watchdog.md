# 0048 — The software watchdog, because the chipset's does not reset this laptop

**Status:** in force, **verified on the server** (2026-12-22): PID 1 killed,
back by itself 102 s later, the panic's log saved
([runbook page 24](../runbook/24-hangs-and-watchdog.md)).
Replaces the hardware watchdog of [0044](0044-hangs-watchdog-and-panic-reboot.md);
the rest of 0044 stays.

**Context.** Two timed tests on 2026-12-21:

| Test | Result |
|---|---|
| Kernel crashed with `kernel.panic = 0`, systemd holding `iTCO_wdt` at 60 s | still frozen after 5 minutes; ended with the power button |
| Kernel crashed with `kernel.panic = 10` | next boot 40 s after the crash |

So the chipset's watchdog is armed and never resets the machine, and the reboot
on panic works. Others report the same with this generation of chipset
([EFI Boot Guard list](https://groups.google.com/g/efibootguard-dev/c/PL0Yaz4ugrk/m/1jsbrb8RAwAJ)),
and the driver has no option that applies: `turn_SMI_watchdog_clear_off` needs
an I/O resource that this chipset does not offer to it.

**Decision.** The same unit loads `softdog` with `soft_panic=1`, and systemd
feeds it every 30 s with a 60 s limit. When PID 1 stops, the kernel panics on
purpose: the log is kept in pstore and the reboot is the one already tested.
`homelab_watchdog_active` is 1 only for this watchdog, held by a program, with
`kernel.panic` above 0: an armed `iTCO_wdt` was a green light that meant nothing.

**What is covered, and by what.**

| Failure | Ends by itself? |
|---|---|
| The kernel panics | yes, reboot after 10 s |
| A CPU stuck in the kernel | yes, detected in 10-20 s, then a panic |
| PID 1 dead or stuck, kernel alive | yes, `softdog` after 60 s |
| A service hangs, the rest works | no reset; the container and app alerts |
| The whole hardware or firmware freezes | **no**: the outside heartbeat reports it, and somebody presses the button |

**Alternatives.** Keeping `iTCO_wdt` (false confidence); no watchdog (loses the
third row); `soft_panic=0` (reboots without keeping a log); `mei_wdt` (needs
Intel's management firmware of business laptops); `panic_on_oops` (still no,
[0044](0044-hangs-watchdog-and-panic-reboot.md)).

**Consequences.** The last row stays open and has no software answer. It is not
known which row the freeze of 2026-12-05 belongs to.

**On the server, 2026-12-22.** A normal reboot came back as usual; then
`kill -SEGV 1` at 17:23:29, the next boot at 17:25:11 (60 s of the watchdog, the
10 s of `kernel.panic`, about 30 s of firmware and boot), a new panic log in
pstore, nobody at the button. The day before, softdog ran for 24 hours with no
false reset.

**A normal reboot hung once** (2026-12-21 14:53, with the chipset's watchdog
still loaded): it got past "Journal stopped" and did not come back until the
power button, two hours later. The 13 earlier normal reboots took 30-40 s,
and so did the one after it. Cause unknown: the log ends before the
hang. The panic reboot, which skips the drivers' shutdown, has not hung.
If a normal reboot hangs in the kernel again, systemd's 10-minute reboot watchdog
now ends it through softdog; a hang in the firmware has no answer.

**Tested first in a virtual machine** (same kernel package and systemd, this
repository's files): PID 1 killed, panic after exactly 60 s, reboot 10 s later;
a healthy system left alone for four minutes, and a normal reboot, are not
disturbed.
