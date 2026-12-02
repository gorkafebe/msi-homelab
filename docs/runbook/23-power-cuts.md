# 23 — Power cuts: a clean power-off, and an alert from outside

**Status:** the heartbeat is **verified** (2026-12-02): pings every minute, a
"down" alert on the phone after the health timer was stopped for 6 minutes,
"up" when it was started again. The clean power-off on low battery:
planned (a real unplug test pending). The wake by itself when the power
returns: the RTC wake from off is **verified** and the unit installed
(2026-12-02); the unplug test is pending. Design:
[decision 0042](../decisions/0042-power-cuts-clean-poweroff-and-heartbeat.md),
[decision 0043](../decisions/0043-wake-after-power-cut-rtc-alarm.md).

## Goal

During a power cut the laptop runs on its battery. Before the battery is
empty it must **power off cleanly** (containers and databases stopped in
order), something **outside** the server must say when it is down and
when it is back, and it must **start again by itself** when the power
returns.

## How long the battery lasts (measured, 2026-12-02)

About 34 Wh when full; the charge limit keeps it at 60 % (about 20 Wh). On
battery the laptop draws about 8 W idle and 16 W at peaks: from 60 % to the
power-off at 10 %, **about 2 hours idle, 1 hour under load**.

## What happens

1. Charger out for 2 minutes: alert **Running on battery** (page 18).
2. Below 25 % on battery: alert **Battery low while on battery** (power-off
   near).
3. At 10 %: UPower powers the server off; systemd stops Docker, which stops
   every container; then `homelab-power-wake` sets the RTC alarm to 30
   minutes.
4. Five minutes without heartbeat: the outside service alerts **down**.
5. Every 30 minutes while the cut lasts: the laptop wakes, sees it is still
   on battery, sets the alarm again and powers off within seconds — before
   Docker and the heartbeat start.
6. Power back: at the next wake (30 minutes at most) it sees mains and boots
   normally; the heartbeat resumes: **up**. Only if the battery ran flat
   meanwhile: **press the power button**.

## Steps

### 1. The heartbeat (dead man's switch)

The health timer (page 18) already pings `HEARTBEAT_URL` every minute when it
is set.

1. Create a check at healthchecks.io (or a similar service): period 1 minute,
   grace 5 minutes (a reboot takes 1-2 minutes).
2. In that service, add the ntfy integration with the **alerts** topic.
3. Put the ping URL in the password store — `pass` asks for a "password":
   **paste the ping URL** there, twice — and turn it on only if it really is
   one (a wrong value would be looked up as a host name every minute):

   ```sh
   umask 077
   [ -f ~/.config/homelab/health.conf ] || cp <repo>/scripts/health.conf.example ~/.config/homelab/health.conf
   pass insert alerts/heartbeat-url
   u=$(pass show alerts/heartbeat-url)
   case "$u" in
     https://hc-ping.com/*) sed -i "s#^\#\?HEARTBEAT_URL=.*#HEARTBEAT_URL=\"$u\"#" ~/.config/homelab/health.conf && echo "OK: heartbeat on" ;;
     *) echo "not a ping URL: not turned on" ;;
   esac
   unset u
   chmod 600 ~/.config/homelab/health.conf
   ```

4. Within a minute the check shows its first ping.

### 2. A clean power-off on low battery

Set the four values of [`host/upower/critical-power.txt`](../../host/upower/critical-power.txt)
in `/etc/UPower/UPower.conf` (keep a copy of the original), then restart UPower:

```sh
sudo cp /etc/UPower/UPower.conf /etc/UPower/UPower.conf.orig
sudo sed -i -E 's/^PercentageLow=.*/PercentageLow=25/; s/^PercentageCritical=.*/PercentageCritical=15/;
  s/^PercentageAction=.*/PercentageAction=10/; s/^CriticalPowerAction=.*/CriticalPowerAction=PowerOff/' /etc/UPower/UPower.conf
grep -E '^(Percentage|CriticalPowerAction)' /etc/UPower/UPower.conf
sudo systemctl restart upower
```

### 3. Wake by itself when the power returns (RTC alarm)

The firmware of this laptop has no "power on with AC" option, so the clock
wakes it instead ([decision 0043](../decisions/0043-wake-after-power-cut-rtc-alarm.md)).

1. **Check once that the clock can start it from off** (on mains; the
   server is off for 3 minutes, less than the heartbeat's grace):

   ```sh
   sudo rtcwake -m off -s 180
   ```

   It must power on by itself about 3 minutes later (verified on this
   laptop, 2026-12-02). If it does not, stop
   here: this firmware does not wake from off, and the power button stays
   the way back.

2. Install the unit (replace `<repo>` as in page 15):

   ```sh
   sudo nano /etc/systemd/system/homelab-power-wake.service   # contents of host/systemd/homelab-power-wake.service
   sudo systemctl daemon-reload && sudo systemctl enable --now homelab-power-wake.service
   journalctl -u homelab-power-wake.service -n 5   # "boot goes on (mains: 1, ...)"
   ```

**Powering off by hand on battery at 15 % or less** sets the alarm too. To
stay off, clear it after the unit has stopped:

```sh
sudo systemctl stop homelab-power-wake.service && echo 0 | sudo tee /sys/class/rtc/rtc0/wakealarm && sudo poweroff
```

## Verify

- **Heartbeat:** stop the health timer for 6 minutes
  (`sudo systemctl stop homelab-health.timer`): a "down" alert arrives; start it
  again (`sudo systemctl start homelab-health.timer`): "up".
- **The whole chain** (once): set the thresholds just below the present charge
  (for example 57/56/55 when it is at 58 %), restart UPower, unplug the
  charger. For the wake, also set `ARM_PCT=56` with
  `sudo systemctl edit homelab-power-wake.service` (`[Service]` and
  `Environment=WAKE_MIN=5 ARM_PCT=56`). Expected: "Running on battery" after
  2 minutes; at 55 % the server powers off; "down" 5 minutes later; 5 minutes
  after the power-off it wakes and powers off again
  (`journalctl -b -1 -u homelab-power-wake` after the next boot: "the cut goes
  on"); plug the charger in: at the next wake it boots, "up". Then
  read the shutdown in the previous boot's journal
  (`journalctl -b -1 -u docker --no-pager | tail -20`: no container killed
  after a timeout), set the final values (25/15/10) again and remove the
  override (`sudo systemctl revert homelab-power-wake.service`).

## Undo

```sh
sudo cp /etc/UPower/UPower.conf.orig /etc/UPower/UPower.conf && sudo systemctl restart upower
sed -i 's/^HEARTBEAT_URL=/#HEARTBEAT_URL=/' ~/.config/homelab/health.conf   # stops the pings; delete the check too
sudo systemctl disable --now homelab-power-wake.service && echo 0 | sudo tee /sys/class/rtc/rtc0/wakealarm
sudo rm /etc/systemd/system/homelab-power-wake.service && sudo systemctl daemon-reload
```
