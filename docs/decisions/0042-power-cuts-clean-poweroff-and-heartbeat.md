# 0042 — Power cuts: a clean power-off at 10 % and a heartbeat to an outside service

**Status:** in force, **verified** (2026-12-02): the heartbeat's down and up
alerts, and the clean power-off on battery in an unplug test. Completes the dead man's switch left
optional in [decision 0033](0033-grafana-alerting-provisioned.md).

**Context.** The server is a laptop: its battery is a small UPS (about 20 Wh
under the 60 % charge limit, 1-2 hours). Two gaps: UPower's critical action
was `HybridSleep` at 2 %, which needs hibernation — not configured here — so
the battery could run flat with the databases writing; and every alert came
from the server itself, so a server that is off, frozen or offline was
silent.

**Decision.**

- UPower: `CriticalPowerAction=PowerOff` at **10 %** (low 25 %, critical
  15 %): a power-off through systemd, which stops Docker and every container
  in order, with ample battery left.
- A Grafana alert, **Battery low while on battery**, below 25 % with the
  charger out (numbers only in its text), between "Running on battery" and
  the power-off.
- The health timer's existing **heartbeat** turned on (since
  [0044](0044-hangs-watchdog-and-panic-reboot.md) sent only while
  Prometheus and Grafana answer): one ping a minute to
  an outside service (healthchecks.io or similar), which alerts through the
  same ntfy topic when pings stop for 5 minutes, and again when they resume.
- After a cut longer than the battery the server stays off unless the
  firmware powers on with mains; the recovery is then the power button,
  prompted by the "down" alert. *Replaced by [decision 0043](0043-wake-after-power-cut-rtc-alarm.md):
  an RTC alarm wakes it by itself.*

**Alternatives.** Hibernation (needs a swap as large as RAM and a resume
setup, fragile with Secure Boot); an external UPS with NUT (hardware to buy;
the laptop battery already is one); Wake-on-LAN from another always-on device
(none at home today).

**Consequences.** One more third party: the heartbeat service learns that the
server is alive, from which public address, every minute — no data. A power-
off at 10 % leaves some battery unused; the price of a clean stop.
