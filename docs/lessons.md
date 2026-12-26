# Lessons: real problems and how they were solved

Each entry: **symptom → cause → fix**, and how sure we are. Entries marked
`P-xx` come from the problem log of the private project this server was built
for (translated); the rest were met while building this repository.

## Installing and configuring the server

### The root filesystem had only 98 GB
*Source: P-09.* `df -h /` showed about 98 GB on a 477 GiB disk. **Cause:** the installer's
guided LVM layout leaves most of the volume group unallocated. **Fix:**
`lvextend -l +100%FREE -r` online ([runbook 02](runbook/02-disk-lvm.md)). Verified.

### Wi-Fi never connected: wpasupplicant was missing
*Source: P-10.* The interface stayed `NO-CARRIER`; the service failed with `status=203/EXEC`.
**Cause:** exit code 203 means "the program to run does not exist" —
`/sbin/wpa_supplicant` was not installed. **Fix:** install `wpasupplicant`
while the cable works, then `netplan apply`. Verified.

### ssh-keygen replaced an existing key
*Source: P-02.* Answering "yes" to "Overwrite?" destroys the old private key and every login
that used it. **Fix:** always `ls -la ~/.ssh` first; create a key only if none
exists.

### An SSH test run on the server itself proved nothing
*Source: P-11.* A "must fail" password test was typed on the server, whose own name points to
itself, so it tested the wrong thing. **Fix:** run SSH tests from another machine.

### The server stopped responding with the lid closed
*Source: P-20.* Idle, lid closed (ignored as configured), then silence; the kernel log ends
with a USB controller error and no clean shutdown. **Cause:** unknown; no sleep
attempt was logged. **Precaution:** mask the sleep targets; if it happens again,
read `journalctl -b -1 | tail -n 50` after the reboot. Open.

### Frozen for four days after the USB controller died
*Source: 2026-12-05.* The server stopped answering; the journal of that boot ends
48 minutes after `xHCI host controller not responding, assume dead` / `HC died`,
with no shutdown. The outside heartbeat reported "down" on the phone as designed,
but nothing could end the hang until the power button was pressed four days later. The controller had died in every boot since 2026-12-02, stuck while
waking from runtime suspend. **Cause of the freeze:** not proven. **What changed:**
a watchdog and a reboot on panic, so a hang ends by itself; an alert after
any unclean boot; the controller kept out of runtime suspend
([decisions 0044](decisions/0044-hangs-watchdog-and-panic-reboot.md),
[0045](decisions/0045-usb-controller-without-runtime-suspend.md),
[runbook 24](runbook/24-hangs-and-watchdog.md)). **Lesson:** "comes back after a
reboot" was tested, "comes back after a hang" was not; and the outside heartbeat
reports an outage but cannot end it. Open.

### Installed and enabled, and not working
*Source: 2026-12-18.* After the first reboot with the new protections the watchdog was off
and the USB controller still suspended itself; nobody knew for three days. **Causes:** a
systemd `ConditionPathExists` checked for a device that the kernel creates 0.2 s later, so
the unit was skipped (a skipped unit is not a failed one); and a udev rule numbered `50-`
was overwritten by Ubuntu's `60-autosuspend.rules`. **Fix:** no condition, and `90-`.
**Lesson:** loading something by hand does not test the boot; check the effect (the device's
state, the value in `/sys`) after a real reboot, and turn that check into a metric with an
alert ([decision 0046](decisions/0046-protections-checked-by-effect-and-disk-health.md)).

### The watchdog was armed, and did nothing
*Source: 2026-12-21.* With systemd feeding the chipset's watchdog and every check
green, a crashed kernel stayed frozen until the power button was pressed. The reboot
on panic, tested next, brought the server back in 40 s. **Fix:** the software watchdog,
which ends in that same panic ([decision 0048](decisions/0048-software-watchdog.md)); a
total hardware freeze still needs a person. **Lesson:** "active" is not "works": a
protection counts after the failure it is for has been caused on purpose, with a
stopwatch. A virtual machine with the same kernel tries it without a trip to the server.

### A dark screen is not a dead server
*Source: 2026-12-22.* The server looked off (black screen, lid closed) and a short
press of the power button powered it off; it had been running normally. The console
blanks after a minute on purpose. **Lesson:** check with `ssh` or the panel first;
power off with `sudo poweroff`.

### The time zone changed, but /etc/timezone did not
*Source: P-17, P-40.* The server ran on UTC (times one hour off); after changing it,
`/etc/localtime` was right and `/etc/timezone` still said `Etc/UTC`. To confirm
whether a second `timedatectl set-timezone` aligns both.

### The cable was down and nobody noticed
*Source: P-42.* The server had silently moved to Wi-Fi. **Fix:** the panel shows link state,
"Active uplink" and link-change counters.

### Every boot waited two minutes for an unplugged cable
With the cable unplugged, `systemd-analyze` showed 2 min 4 s in user space and
`systemd-networkd-wait-online` failed at every boot; containers started 127 s
after it. **Cause:** only the Wi-Fi was marked `optional`. **Fix:** a netplan
file that marks the cable optional too: boot 33 s, containers at 11 s
([runbook 03](runbook/03-network-wifi.md#when-the-cable-is-unplugged)). With
netplan 1.1 the fix is invisible where you would look first (`networkctl`
still says "Required For Online: yes"); netplan instead stops pulling the
wait into the boot. Verified with a reboot and a cold boot.

### Load average about 1 at idle
*Source: P-25.* USB power-management kernel threads sit in uninterruptible state (`D`), which
counts towards load without using CPU. No effect measured. Open.

## Docker

### `docker compose ps` refused to run without the env file
*Source: training-agent install, 2026-12-01.* Compose interpolates the whole file for any
command, even `ps` or `logs`, and the `${VAR:?…}` guards on the passwords stop it when `.env`
is not given. **Fix:** pass `--env-file ../../.env` to every Compose command of a stack with
required variables (`docs/GARMIN.md` now does).

### Permission denied on the Docker socket after joining the group
*Source: P-01.* `usermod -aG docker` applies to **new** sessions. **Fix:** log out and in.
Remember: the `docker` group is root-equivalent.

### Published ports bypass ufw
*Source: principle behind decision 0010.* `ufw deny` does not stop a port published by Docker. **Fix:** do not publish
private services; bind them to `127.0.0.1` ([runbook 08](runbook/08-firewall-docker.md)).

### `docker kill` does not test the restart policy
*Source: P-23.* A container stopped by the user is not restarted, by design. To test
`restart: unless-stopped`, kill the main process inside the container or reboot.

### Docker cannot add a file inside a read-only bind mount
Mounting `datasource.yaml` into a folder that was itself mounted `:ro` failed:
`make mountpoint ... read-only file system`. **Fix:** mount each provisioning
file individually into the image's own (writable-layer) folders, so another
compose file can add more ([decision 0026](decisions/0026-single-grafana-two-folders.md)).

### `COPY --chmod` also set the mode of the folder it created
`COPY --chmod=644 login.py /app/login.py` created `/app` without the execute
bit, so nobody could enter it ("Permission denied" listing `/app`). **Fix:**
create the folder first with its own mode (`install -d -m 755 /app`).

### `pass` asks for a "password" when it stores any secret
*Source: dead man's switch setup, 2026-12-02.* `pass insert` prompts "Enter password" even
when the secret is a URL; a password was typed instead of the ping URL, and the health
timer then looked it up as a host name every minute (DNS queries, journal lines). **Fix:**
check what was stored before using it — the activation now turns the heartbeat on only if
the value starts with the service's ping address ([runbook 23](runbook/23-power-cuts.md)).

### The Garmin fetcher held after a reboot, with no login attempt
*Source: 2026-12-01.* Docker started the fetcher 3 s after boot, before names resolved; the
library took the unreachable server for an expired session, asked for a password (no
terminal) and exited; the wrapper held for good, and nothing was fetched for a day. **Fix:**
wait for name resolution before the first run and retry network errors for a few minutes,
holding with a marker only for everything else ([decision 0041](decisions/0041-garmin-fetcher-short-network-retries.md)).

### The GPU stayed awake after a failed job on the open driver
*Source: roadmap phase 4, 2026-12-01.* llama.cpp on Mesa NVK with nouveau's GSP firmware
(kernel 6.8): fast in short benchmarks, but a job timeout (a model too big for the 6 GB) or a
`VMM allocation failed` left nouveau unable to suspend the GPU (`can't suspend … -22`): awake,
several watts, until a reboot. **Lesson:** a GPU benchmark is not a stability test — run the real
workload repeatedly and check the GPU returns to D3cold after every job
([decision 0040](decisions/0040-gpu-nvk-rejected-on-kernel-6-8.md)).

### The InfluxDB image runs as uid 1500
A test InfluxDB on a tmpfs never finished its init: `mkdir /var/lib/influxdb/meta:
permission denied`. **Fix:** `--tmpfs /var/lib/influxdb:uid=1500,gid=1500`.
(Named volumes copy the image folder's owner and do not have this problem.)

### The fetcher's writer account could not read
On the first real start the fetcher logged `403 ... garmin_writer not
authorized ... requires READ on GarminStats`. **Cause:** the image's
`INFLUXDB_WRITE_USER` gets WRITE only, but the fetcher reads the last stored
point to know where to resume. The first fix, `GRANT READ`, took WRITE away:
InfluxDB 1.x keeps one privilege per user and database. **Fix:** `GRANT ALL`
on that database only, run at first start by an init script
(`stacks/garmin/influxdb/`). The offline tests could not see it: they never
reach a real Garmin account. Verified on the server and in a throwaway InfluxDB.

### `docker stop` of the Garmin fetcher always took 10 seconds
Stopping it while it worked ended with exit code 137 after 10 s. **Cause:** the
wrapper (PID 1) ran the fetcher in the foreground, so the stop signal waited
until Docker killed both. **Fix:** run it in the background, pass the signal
on, and exit 0 without a hold marker — being stopped is not a failure. Offline
test case 8 reproduces the old behaviour (10 s, 137) and passes with the fix.

### The InfluxDB init script uses port 8086, whatever you configure
The official 1.x entrypoint starts a temporary server on `127.0.0.1:8086` to
create users. A second InfluxDB on another port, next to a real one on 8086,
would clash. **Fix (demo):** run `influxd` directly and create the accounts from
the seeder.

## Monitoring

### "CPU throttling" was not a problem worth an alert
The original alert design proposed firing above 50 throttle events per hour,
from a day with 36 in total. Two weeks later the data said: median 775 per
hour, 95th percentile 2 200, with the CPU at 42 °C. **Cause:** the counter
mostly records the CPU staying inside its power limit, not overheating.
**Fix:** no throttling alert; overheating is watched by temperature. Check a
threshold against the data before turning it into a rule.

### Template variables in provisioned alert rules need a single $
Grafana's provisioning files expand environment variables, so the alert texts
were first written with `$$labels` / `$$values`. In a throwaway Grafana the
texts came out with `$$` literally; with a single `$` they render, and
`$NAME` in a contact point's settings is still replaced from the environment.
Verified 2026-11-30 with Grafana 13.2.5.

### A Grafana image stopped updating
*Source: P-16.* `grafana/grafana-oss` stopped receiving updates. **Fix:** `grafana/grafana`, pinned.

### node_exporter logged an error at every start
*Source: P-15.* The disk-stats collector could not find udev data under the host mount.
**Fix:** `--path.udev.data=/host/run/udev/data`.

### Battery power read 0 W on mains; another panel showed 9.1 W plugged in
*Source: P-44, P-48.* On mains the battery is idle: current × voltage is not the laptop's consumption.
**Fix:** show battery power only while discharging, and model the total
([decision 0021](decisions/0021-power-total-is-a-model.md)).

### The RAPL collector "worked" but exported nothing
*Source: P-45.* Its files are root-only since kernel 5.10. **Fix:** a second, capability-less
root exporter that only sees `/sys` ([decision 0019](decisions/0019-rapl-capless-root-exporter.md)).

### RAPL psys is not the whole laptop here
*Source: P-47.* Measured on battery: psys 0.22 W against 7.91 W from the battery. Discarded.

### busybox wget does not validate TLS certificates
*Source: P-46.* Fine for loopback health checks; never use it to fetch from the internet.
The price fetcher uses Python with certificate checks.

### Experiment marks were invisible; "no backup" showed green
*Source: P-50.* Grafana expects annotation times in milliseconds (the metric was in seconds),
and a panel with no data takes the base threshold colour. **Fix:** multiply by
1000; return −1 when the metric is missing and colour it red with a text.

### Reading the GPU wakes it up
*Source: P-39.* `lspci`, `current_link_*` and `ubuntu-drivers` power the GPU on for 0.7–7 s and
spoil "how long was it off". **Fix:** read IDs and power state from sysfs
([runbook 11](runbook/11-gpu-power.md)).

### The documented access was not the real one
*Source: P-51.* Docs said HTTPS on 8443; `tailscale serve status` showed HTTP on 3000.
**Fix:** check the real state with a read-only command before documenting it.

### A disk forecast said "full in 6 days"
Right after a reboot, `predict_linear` over a short window saw a burst of image
builds and extrapolated it. Not a fault, but a reminder that a forecast needs
a long, quiet window.

## Screenshots and dashboards

### State-timeline panels were empty in headless screenshots
*Source: P-49.* Some `state-timeline` panels drew no bars in headless Chromium although the
queries returned data. **Fix that worked for the Garmin dashboard:** give
Chromium virtual time to finish (`--virtual-time-budget=20000`). Two panels of
the server dashboard still came out empty right after a reboot; they are kept
out of published screenshots.

### Grafana's memory was the queries, not its tmpfs
The demo Grafana reached 507 of 512 MiB with the Garmin dashboard open, and the
database it keeps in RAM was blamed. Measured later: that database is 3 MB; the
memory is the query results, and it grows with the time range (589 MiB for a
year, 820 for three). **Fix:** 1G and `GOMEMLIMIT=800MiB`. **Lesson:** measure
with the largest range you will ever open, and check the explanation too.

### "58 datasource references" were 202
The upstream dashboard has 58 panel-level references to `${DS_GARMIN_STATS}`
and 144 more inside queries. The transform script now expects exactly 202 and
stops on any other count.

## Garmin module and a new watch (2026-12-25)

### Read what the dependency does on a refusal
The pinned fetcher waits 30 minutes after a 429 and asks again, for ever, and
after weeks without a sync asks for the whole gap at once. Nothing in its
README says so; the source does. **Fix:** a guard around the unmodified file
that counts requests and stops ([decision 0053](decisions/0053-garmin-module-for-a-modern-watch.md)).
**Lesson:** for a service you have no permission to use, count the requests in
the code before choosing what to switch on, and make the safe behaviour the default.

### A typo that nobody reports
Upstream looks for each name inside `FETCH_SELECTION` and ignores the ones it
does not know: a mistyped measurement is simply missing. **Fix:** check the
list against the names of the pinned version and refuse to start.

### Data is tagged with the watch that synced last
Not with the one that recorded it. After changing watch, fetching an old day
again duplicates it under the new name. Found by reading the code, before it
happened ([GARMIN.md](GARMIN.md#changing-watch)).

### Tests must not depend on the user's uid
CI runs as uid 1001, the container as 1000: a test file made by the host user
passes in one place and fails in the other. **Fix:** a helper container creates
the files with the owner they need, and the tests also run as 1001.

### A Grafana panel without `pluginVersion` may be "migrated" to nothing
A new XY chart written by hand said "No data" although its query was right:
without a version, Grafana took the options for an old format. **Fix:** set
`pluginVersion`. **Lesson:** a query that answers is not a panel that draws;
look at every image.

## Working method

### A here-document ran documentation as commands
*Source: P-07, P-57.* A shell here-document that was not closed where expected executed the rest of
a pasted text as commands. **Fix:** write files with an editor; keep shell
commands short. (While building this repository, short Python here-documents
were still used for a few scripted edits before the rule was applied; no
unexpected text ran, and later edits used files.)

### Commits with the wrong identity
*Source: P-03, P-26, P-41.* Commits made on another machine used a different author, one with a personal
e-mail. **Fix:** set the noreply identity per repository; check
`git log -1 --format='%an %ae'` after every commit.

### A false positive in the address audit
`activityType::field` in the upstream dashboard matched the IPv6 pattern.
**Fix:** match addresses as whole words; the audit has a self-test with planted
values.
