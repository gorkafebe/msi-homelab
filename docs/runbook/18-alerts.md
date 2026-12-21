# 18 — Alerts

**Status:** enabled (2026-11-30) with ntfy. Verified on the real panel: the
health timer, the 18 rules, and a container made unhealthy on purpose arriving
on the phone as "A container is unhealthy" (readable title and text, through
ntfy's `grafana` template), then "resolved". Before that, in a throwaway
Grafana: every rule evaluates without errors and the three contact files load
([decision 0033](../decisions/0033-grafana-alerting-provisioned.md)). Not
tried yet: a real event such as unplugging the charger; the dead man's switch
is not set up.

## Goal

Hear about the problems that do not hurt for days and then hurt a lot — a
backup that stopped, a disk filling up, a power cut, the battery limit lost —
without having to look at the panel.

## How it works

Grafana's own alerting (nothing new to run) evaluates the rules in
[`grafana/provisioning/alerting/rules.yaml`](../../stacks/monitoring/grafana/provisioning/alerting/rules.yaml)
against Prometheus every minute; they are provisioned from git like the
dashboards and show in Grafana under **Alerting → Alert rules**, folder
"Alerts". When one fires, Grafana sends it to **one** channel, chosen with a
file. One route for everything: grouped by rule, repeated every 12 hours while
it lasts, and a message when it is resolved.

## What is watched

| Rule | Fires when | Why this threshold |
|---|---|---|
| CPU hot | package > 90 °C for 10 min | peaks reach 97 °C during builds, but only for seconds; 95 % of the time ≤ 42 °C (14 days to 2026-11-30) |
| NVMe hot | > 70 °C for 10 min | it idles around 25–31 °C |
| Root disk low | < 20 % free for 30 min | about 90 GB on this disk |
| Disk full within 7 days | the 6-hour trend reaches zero within a week, for 1 h | catches a runaway log or download early |
| On battery | charger disconnected for 2 min | a power cut, or the cable came out |
| Battery low while on battery | below 25 % with the charger out, for 1 min | the server powers itself off at 10 % ([page 23](23-power-cuts.md)) |
| Battery limit lost | thresholds not 50/60 for 10 min | [page 09](09-battery-limit.md) |
| GPU awake | not in D3cold for 15 min | normally off 99.97 % of the time; awake costs several watts |
| Security updates | pending for 3 days | time to install them |
| Reboot required | for 3 days | an update waits for it |
| Clock not synchronised | for 30 min | logs, backups and Garmin days depend on it |
| Target down | any Prometheus target down for 5 min | exporters, Prometheus itself, the app probes |
| App health failing | a health URL fails for 3 min | the web app (profile `apphealth`) |
| Host facts stale | textfile-gen silent for 2 min | the GPU, fan, battery-limit and update metrics go stale |
| Container unhealthy | any container unhealthy, restarting, or stopped although it should run, for 5 min | also the Garmin fetcher when it **holds** |
| Container health stale | the health timer silent for 5 min | without it the previous rule is blind |
| Unclean restart | the previous boot ended without a clean shutdown; during the first day after it | a hang, a watchdog reset or a flat battery ([page 24](24-hangs-and-watchdog.md)) |
| USB controller died | the kernel declared the USB controller dead in this boot | USB devices are gone until a reboot ([page 24](24-hangs-and-watchdog.md)) |
| Backup failed | the last nightly backup failed | [page 15](15-backups.md) |
| Backup too old | no success for 26 h, or none ever | one missed night plus margin |
| Restore test failing | the last test failed, or none passed for 35 days | monthly test plus margin |
| Watchdog not active | nothing holds the software watchdog, or a panic would not reboot, for 10 min | a hung system would stay hung ([page 24](24-hangs-and-watchdog.md)) |
| USB power management on | the controller may suspend for 10 min | that is when it died ([page 24](24-hangs-and-watchdog.md)) |
| Unit failed | any systemd unit in the failed state for 5 min | names the unit; also the system's own |
| Disk (4 rules) | the drive reports a problem, new data errors, wear above 80 %, or not read for 3 h | [page 25](25-disk-health.md) |
| Second backup (3 rules) | the copy failed, none for 50 h, or its restore test failed or is older than 35 days | [page 26](26-second-backup.md); silent until it is set up |

**Left out on purpose:** CPU throttle events. On this laptop they are the CPU
staying inside its power limit, not overheating: median 775 per hour, 95th
percentile 2 200 per hour over 14 days, with the CPU at 42 °C. Overheating is
the "CPU hot" rule. **Not covered:** the server itself being off, frozen or
offline — it cannot report that; see the dead man's switch below.

## Setup

### 1. Container health (once)

[`scripts/container-health.sh`](../../scripts/container-health.sh) writes each
container's health to the textfile folder every minute (read-only
`docker inspect`). Install its timer like the backup ones:

```sh
sudo sh -c 'for f in homelab-health.service homelab-health.timer; do
  sed "s#<user>#<your user>#; s#<repo>#<absolute path of this repository>#" <repo>/host/systemd/$f > /etc/systemd/system/$f; done'
sudo systemctl daemon-reload && sudo systemctl enable --now homelab-health.timer
```

### 2. Choose a channel

Each one is a third party that receives the alert texts. The texts carry
component names and numbers only — never personal data — and are written that
way on purpose.

| Channel | Set in `.env` | Notes |
|---|---|---|
| **ntfy** (phone push) | `ALERT_CONTACT_FILE=./grafana/provisioning/alerting/contact-ntfy.yaml`, `ALERT_NTFY_URL=https://ntfy.sh/<long-random-topic>?template=grafana` | no account; install the ntfy app and subscribe to the topic. Anyone who knows the topic can read it: make it long and random (`pass generate -n alerts/ntfy-topic 32`) |
| **Telegram** | `ALERT_CONTACT_FILE=./grafana/provisioning/alerting/contact-telegram.yaml`, `ALERT_TELEGRAM_BOT_TOKEN`, `ALERT_TELEGRAM_CHAT_ID` | create a bot with @BotFather, send it a message, read your chat id from `https://api.telegram.org/bot<token>/getUpdates` |
| **E-mail** | `ALERT_CONTACT_FILE=./grafana/provisioning/alerting/contact-email.yaml`, `ALERT_EMAIL_TO`, `ALERT_SMTP_*` | for Gmail: `smtp.gmail.com:587` and an **app password** |

Keep the tokens in the password store as well ([page 17](17-password-store.md)).

### 3. Apply

```sh
cd stacks/monitoring
docker compose -p <project> --env-file ../../.env -f compose.yaml -f ../garmin/compose.garmin.yaml up -d grafana
```

(Leave out `-f ../garmin/compose.garmin.yaml` if the Garmin module is not
installed.)

### 4. A dead man's switch (see also [page 23](23-power-cuts.md))

**Verified 2026-12-02** with healthchecks.io and its ntfy integration: "down"
6 minutes after the health timer was stopped, "up" a minute after it was
started again.

For "the server is down", something **outside** must notice the silence.
Create a check at a service such as healthchecks.io (period 1 minute, grace a
few minutes), connect it to the same channel there, and put its ping URL in
`~/.config/homelab/health.conf` (from
[`scripts/health.conf.example`](../../scripts/health.conf.example), mode 600).
The health timer then pings it every minute; the service only learns that the
server is alive.

## Verify

- Grafana → **Alerting → Alert rules**, folder "Alerts": 31 rules, all
  "Normal" (one may be "Pending", for example security updates waiting).
- A test without touching the machine: start a container that reports itself
  unhealthy, wait about 7 minutes for the alert, then remove it for "resolved":

  ```sh
  docker run -d --name alert-test-unhealthy --network none --restart unless-stopped \
    --health-cmd false --health-interval 5s --health-retries 1 busybox:1.37.0 sleep 3600
  docker rm -f alert-test-unhealthy          # after the alert arrived
  ```

- A real test: unplug the charger for 3 minutes. "Running on battery" must
  arrive on the phone, and "resolved" after you plug it in again.
- If nothing arrives on the phone but Grafana shows the rule firing, check the
  topic: open `https://ntfy.sh/<topic>` in a browser — the messages of the
  last 12 hours are there. If they are, the app is subscribed to a different
  topic (it is case-sensitive; scan it as a QR code: `qrencode -t ansiutf8
  "https://ntfy.sh/<topic>"`).
- Container health: `grep -v '^#' stacks/monitoring/textfile/containers.prom`.

## Silence or undo

- During maintenance: Grafana → Alerting → Silences (by rule or label).
- Change a threshold: edit `rules.yaml`, then restart Grafana. Rules
  provisioned from files cannot be edited in the UI.
- No channel: empty `ALERT_CONTACT_FILE` and recreate Grafana.
- No container health: `sudo systemctl disable --now homelab-health.timer`.
