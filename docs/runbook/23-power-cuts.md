# 23 — Power cuts: a clean power-off, and an alert from outside

**Status:** the heartbeat is **verified** (2026-12-02): pings every minute, a
"down" alert on the phone after the health timer was stopped for 6 minutes,
"up" when it was started again. The clean power-off on low battery:
planned (a real unplug test pending). Design:
[decision 0042](../decisions/0042-power-cuts-clean-poweroff-and-heartbeat.md).

## Goal

During a power cut the laptop runs on its battery. Before the battery is
empty it must **power off cleanly** (containers and databases stopped in
order), and something **outside** the server must say when it is down and
when it is back.

## How long the battery lasts (measured, 2026-12-02)

About 34 Wh when full; the charge limit keeps it at 60 % (about 20 Wh). On
battery the laptop draws about 8 W idle and 16 W at peaks: from 60 % to the
power-off at 10 %, **about 2 hours idle, 1 hour under load**.

## What happens

1. Charger out for 2 minutes: alert **Running on battery** (page 18).
2. Below 25 % on battery: alert **Battery low while on battery** (power-off
   near).
3. At 10 %: UPower powers the server off; systemd stops Docker, which stops
   every container.
4. Five minutes without heartbeat: the outside service alerts **down**.
5. Power back: if the firmware powers on with mains (not common on laptops),
   it boots by itself; otherwise **press the power button**. When it is up,
   the heartbeat resumes: **up**.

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

### 3. Power on with mains (firmware)

At boot, open the firmware setup and look for an option such as "AC Power
Recovery", "Restore on AC Power Loss" or "Power on with AC". If it exists,
enable it. Many laptops have none: then the recovery after a long cut is the
power button.

## Verify

- **Heartbeat:** stop the health timer for 6 minutes
  (`sudo systemctl stop homelab-health.timer`): a "down" alert arrives; start it
  again (`sudo systemctl start homelab-health.timer`): "up".
- **The whole chain** (once): set the thresholds just below the present charge
  (for example 57/56/55 when it is at 58 %), restart UPower, unplug the
  charger. Expected: "Running on battery" after 2 minutes; at 55 % the server
  powers off; "down" 5 minutes later; plug in, power on if needed, "up". Then
  read the shutdown in the previous boot's journal
  (`journalctl -b -1 -u docker --no-pager | tail -20`: no container killed
  after a timeout) and set the final values (25/15/10) again.

## Undo

```sh
sudo cp /etc/UPower/UPower.conf.orig /etc/UPower/UPower.conf && sudo systemctl restart upower
sed -i 's/^HEARTBEAT_URL=/#HEARTBEAT_URL=/' ~/.config/homelab/health.conf   # stops the pings; delete the check too
```
