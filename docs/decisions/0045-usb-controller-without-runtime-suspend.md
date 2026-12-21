# 0045 — The USB controller is kept out of runtime suspend

**Status:** in force (2026-12-18), corrected 2026-12-21: the first version of
the rule had no effect, so whether it helps is **still unknown**
([runbook page 24](../runbook/24-hangs-and-watchdog.md)).

**Context.** The kernel declared the USB (xHCI) controller dead — "xHCI host
controller not responding, assume dead", "HC died" — in each of the four
boots from 2026-12-02 to 2026-12-16, between 23 minutes and 10 hours after boot, and left it in
runtime status "resuming": it fails while waking from runtime suspend. Only
the webcam and the Bluetooth adapter hang from it, and the server uses
neither, so the direct cost was nothing. But in the boot of 2026-12-05 the
machine froze 48 minutes after the controller died
([0044](0044-hangs-watchdog-and-panic-reboot.md)), an earlier freeze also
followed a USB error ([lessons](../lessons.md#the-server-stopped-responding-with-the-lid-closed)),
and a dead controller also means that a keyboard plugged in for an emergency
does not work. The link between the controller and the freeze is a
suspicion, not a proof.

**Decision.** A udev rule sets `power/control = on` for every xHCI
controller (PCI class `0x0c0330`): runtime power management stays off for it,
so it never has to wake up. The health timer counts "HC died" in each boot
and an alert reports it.

**Alternatives, in the order they would be tried next.** Unbinding the
controller altogether (no USB at all: no emergency keyboard, no USB backup
disk); the Ubuntu HWE kernel (a much newer xHCI driver, but also new risks
for the out-of-tree battery driver and the Secure Boot signing); a BIOS
update from the vendor, if one appears.

**Consequences.** The controller stays powered: a small idle power cost, to
be measured on the panel's power model before and after. Success: no "HC
died" for two weeks of normal operation. If it still dies, the next
alternative above is tried and this page updated.

**Correction, 2026-12-21.** The rule was first installed as `50-...`. Ubuntu's
`60-autosuspend.rules` runs later and sets this controller back to `auto`
(`ID_AUTOSUSPEND=1` in its hardware database), so after the boot of 2026-12-18
the controller was still suspending and died again 92 minutes later. The file is
now `90-...`, and `homelab_xhci_runtime_pm_off` reports the value in force. The
two weeks of observation start at the first boot with it.
