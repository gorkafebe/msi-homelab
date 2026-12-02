# 0043 — Wake by itself after a power cut: an RTC alarm

**Status:** in force, **verified** (2026-12-02): `rtcwake -m off -s 180`
powered it on from off, and in the unplug test (5-minute wake) it booted by
itself after the charger was plugged back in. Replaces the last point of [decision 0042](0042-power-cuts-clean-poweroff-and-heartbeat.md)
("after a cut longer than the battery, the power button").

**Context.** After the clean power-off at 10 % the server stays off when the
power comes back: the firmware of the laptop (MSI Katana GF66, BIOS
E1583IMS.10F) has no "power on with AC" option, and plugging the charger in
does not start it. A server nobody is near should recover by itself. The
kernel reports `rtc_cmos: RTC can wake from S4`: the clock can start the
machine from off.

**Decision.** A oneshot unit, `homelab-power-wake.service`, ordered before
Docker, runs `scripts/power-wake.sh`:

- **At shutdown** (after every container has stopped): on battery at **15 %
  or less**, set the RTC alarm to **5 minutes**. Any other power-off — on
  mains, or by hand with charge left — clears the alarm and stays off.
- **At boot** (before Docker and the heartbeat): still on battery at 15 % or
  less, set the alarm again and power off at once; with mains, clear the
  alarm and boot normally.

So while the cut lasts the laptop wakes for a few seconds every 5 minutes
and goes back off; at most 5 minutes after the power returns it boots and
the heartbeat sends "up". Each check fails open: if AC or battery cannot be
read, it boots.

**Alternatives.** The firmware option (absent here); Wake-on-LAN from another
always-on device (none at home); never powering off and letting the battery
run flat (the databases would stop uncleanly, and a laptop does not start by
itself either).

**Consequences.** Each wake costs a little charge (a few seconds of boot, well
under 0.1 Wh against about 3 Wh left at 10 %). Every 5 minutes (chosen
2026-12-02 so the server is back soon after the power) that is a few tenths
of a Wh an hour, so it covers cuts of several hours (estimated, not
measured); `WAKE_MIN` in the unit trades a faster return for a longer
cover. If the battery runs flat in the end, the power button is still the
way back. The wake-ups happen before Docker and the network, so the
heartbeat stays "down" until mains is back. A power-off by hand on battery
at 15 % or less wakes 5 minutes later (runbook page 23 says how to avoid
it).
