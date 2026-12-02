# Garmin module

Your Garmin watch data — sleep, heart rate, stress, steps, activities — in the
same Grafana as the server's health, stored only on your machine.

> **Read this first.** The module uses an **unofficial** way into Garmin
> Connect (the [garmin-grafana](https://github.com/arpanghosh8453/garmin-grafana)
> fetcher and the [python-garminconnect](https://github.com/cyberjunky/python-garminconnect)
> library). Garmin does not offer this to individuals, it **may breach Garmin's
> terms of service**, and Garmin can block it or the account at any time. Read
> Garmin's terms yourself and decide. The safe alternative is Garmin's official
> data export ([below](#the-official-export-the-account-safe-alternative)).
> Nothing here is medical advice.

**Status:** running on the real server since 2026-11-30. Verified there: the
one-attempt login (a wrong password was refused once, without lock-out; the
next attempt saved the tokens), the fetcher using those tokens, a bulk load of
four weeks, the nightly backup and the restore test of the InfluxDB data.
**Verified 2026-12-02:** the token refresh (see
[Token compatibility](#token-compatibility)), and the wrapper's network
rules deployed (decision 0041). Not seen yet: a real network failure going
through the short retries.

## What runs

| Piece | What it does | Network |
|---|---|---|
| `influxdb` (1.11.8) | stores the time series; authentication on; three accounts: admin, writer (fetcher: read and write on `GarminStats` only, it reads to know where it stopped), **read-only reader** (Grafana) | HTTP `127.0.0.1:8086`, backup RPC `127.0.0.1:8088` |
| `garmin-fetch` | garmin-grafana's fetcher, built from a pinned commit; every 5 minutes asks Garmin for new data and writes it | outbound to Garmin; InfluxDB on loopback |
| `garmin-login` | **one-shot**, run by hand once: makes the first login and saves session tokens | outbound only (bridge network) |
| Grafana (existing) | gets an InfluxDB datasource and a "Garmin" folder | unchanged: `127.0.0.1:3000` |

Volumes: `<project>_influxdb-data` (your health data) and
`<project>_garmin-tokens` (the session tokens). Design:
[decision 0027](decisions/0027-garmin-module-garmin-grafana.md),
[0028](decisions/0028-garmin-login-tokens-only.md).

## Install (from the repository root)

```sh
scripts/init-env.sh                     # adds the three InfluxDB passwords to .env, never printed
make garmin-build                       # builds both images from pinned sources
cd stacks/monitoring
docker compose -p <project> --env-file ../../.env -f compose.yaml -f ../garmin/compose.garmin.yaml up -d
docker compose -p <project> --env-file ../../.env -f compose.yaml -f ../garmin/compose.garmin.yaml ps
```

`garmin-fetch` will show **unhealthy** and log `HOLD: no token file at ...`:
correct — it waits for the first login and makes no request meanwhile.

**Installed before 2026-11-30?** The writer then has WRITE only, and the
fetcher logs `403 ... requires READ on GarminStats` at every start (and
refetches the last 7 days). Give it ALL on that database once — in InfluxDB
1.x a GRANT **replaces** the previous privilege, so READ alone would take
WRITE away:

```sh
docker exec <project>-influxdb-1 sh -c 'influx -host 127.0.0.1 -port "${INFLUXDB_HTTP_BIND_ADDRESS##*:}" \
  -username admin -password "$INFLUXDB_ADMIN_PASSWORD" -execute "GRANT ALL ON GarminStats TO garmin_writer"'
```

## The first login — once, by hand

```sh
cd stacks/monitoring
docker compose -p <project> --env-file ../../.env -f compose.yaml -f ../garmin/compose.garmin.yaml \
  --profile garmin-login run --rm garmin-login
```

It asks for your e-mail, your password (**hidden**, with `getpass`) and, if the
account has two-factor authentication, the code Garmin sends by e-mail or SMS.
Then:

- **One attempt.** The library normally tries up to five login strategies and
  several TLS fingerprints in one go; here it may try exactly **one**, so one
  run sends your credentials once. Nothing is retried.
- **Only tokens are kept**: `garmin_tokens.json` (mode 600) in the
  `garmin-tokens` volume. The password is never written to a file, the
  environment, an argument or a log; library logging is off. (Because the
  container has a terminal, Docker keeps its output — the typed e-mail, never the
  password — until the container is removed; `--rm` removes it at the end.)
- It checks the saved file really holds the long-lived tokens the fetcher
  needs; a web-only session that cannot be saved is reported, not used.

Then restart the fetcher and watch it work:

```sh
docker compose -p <project> --env-file ../../.env -f compose.yaml -f ../garmin/compose.garmin.yaml restart garmin-fetch
docker compose -p <project> --env-file ../../.env -f compose.yaml -f ../garmin/compose.garmin.yaml logs -f garmin-fetch
```

The first run fetches the last 7 days **counted back from now**. If the watch
has not synced for longer than that, the fetcher finds nothing new until it
does; load the older days as below.

### Load older history

The fetcher's bulk mode fetches a date range day by day (5 s pause between
days) and then **exits** — which the wrapper would treat as a failure and turn
into a hold. Run it as a separate one-shot container instead, with the normal
fetcher stopped so the two never use the session tokens at the same time; no
login is made:

```sh
cd stacks/monitoring
docker stop <project>-garmin-fetch-1
docker compose -p <project> --env-file ../../.env -f compose.yaml -f ../garmin/compose.garmin.yaml \
  run -d --no-deps --name garmin-bulk -e MANUAL_START_DATE=YYYY-MM-DD -e MANUAL_END_DATE=YYYY-MM-DD \
  --entrypoint python garmin-fetch garmin_grafana/garmin_fetch.py
docker logs -f garmin-bulk          # ends with "Bulk update success"
docker rm garmin-bulk && docker start <project>-garmin-fetch-1
```

Four weeks took under four minutes on 2026-11-30, without a single 429. The
normal fetcher then resumes from the newest point in InfluxDB.

### If the login fails: 429 / 427, wrong password, bot challenge

| Message | What to do |
|---|---|
| rate-limited or blocked (HTTP 429/427) | **Do not try again now.** Wait several hours — a day is safer — and make **one** new attempt. Repeated attempts extend the block; users report account locks of a day or more after a few failures (reports, not verified). |
| e-mail/password rejected | Log in on the Garmin Connect website first to check them. Repeated wrong passwords can lock the account. |
| network problem or bot challenge | Check the connection; do not loop. |
| session that cannot be saved | The library got only a web cookie. Do not retry now; check for a newer garminconnect release and this file. |

**Why the fetcher never retries a login.** Upstream, a fetcher without valid
tokens asks for the password on the terminal; in a container with a restart
policy that becomes a new attempt at every restart. Here a wrapper decides
before the fetcher runs:

1. token folder not accessible, token file missing, unreadable (permissions: it must belong to uid 1000, mode 600) or with invalid content → **hold** with a message saying which (no network traffic at all);
2. a hold marker from a previous stop → **hold**;
3. wait up to 3 minutes for Garmin's API name to resolve (right after a boot
   the network may not be ready yet); if it never does → **hold** for
   "network", **without** a marker;
4. run the fetcher with stdin closed and no credentials in the environment.
   If it exits on a **network** error (name resolution, unreachable, refused,
   timeout), try again after 30 s, 60 s and 120 s, then **hold** for
   "network", without a marker. If it exits for **any other reason** —
   expired session, refused tokens (401/403), rate limit (429), any error —
   write the marker and **hold**. A fetcher that had run for 10 minutes gets
   the three retries again. A `docker stop` or a shutdown is passed on to the
   fetcher and ends the container cleanly, without a marker.

A retry can never send a password: the container has none, only the tokens.
The retries are deliberately short: the server's network is normally stable,
so a failure that lasts minutes is a real problem worth an alert. A
"network" hold has no marker, so restarting the container (or the server)
once the network works is enough.

"Hold" means: log one line and sleep. The container stays up, so Docker never
restarts it, and a reboot comes back to rule 1, 2 or 3. Tested offline,
without any network, with no tokens, fake tokens, restarts and stand-ins for
the fetcher that fail on the network, on a 401, on a 429, or once and then
run (`stacks/garmin/tests/test-fetcher-wrapper.sh`).

**Release a hold** after fixing the cause (often: a new first login):

```sh
docker compose -p <project> --env-file ../../.env -f compose.yaml -f ../garmin/compose.garmin.yaml exec garmin-fetch \
  cat /home/appuser/.garminconnect/fetcher.hold        # when it stopped and the exit code
docker compose -p <project> --env-file ../../.env -f compose.yaml -f ../garmin/compose.garmin.yaml exec garmin-fetch \
  rm /home/appuser/.garminconnect/fetcher.hold
docker compose -p <project> --env-file ../../.env -f compose.yaml -f ../garmin/compose.garmin.yaml restart garmin-fetch
```

(A successful `garmin-login` removes the marker by itself.)

## Token compatibility

The login uses garminconnect **0.3.20** (its changelog says it fixed the mobile
login that returned 429 from April); the fetcher keeps garmin-grafana's
**0.3.7**. Reading both versions' source code: they store the same file
(`<dir>/garmin_tokens.json`), with the same three keys (`di_token`,
`di_refresh_token`, `di_client_id`), and refresh at the same endpoint with the
same client IDs. **Verified 2026-11-30:** 0.3.7 uses the tokens saved by
0.3.20 for every API call. **Verified 2026-12-02:** the fetcher (0.3.7)
rewrote the token file saved by 0.3.20 on 2026-11-30, and logins with the
stored tokens kept succeeding afterwards. If a refresh ever fails, the
fetcher holds and the logs say so.

## Delete the tokens

```sh
docker compose -p <project> --env-file ../../.env -f compose.yaml -f ../garmin/compose.garmin.yaml stop garmin-fetch
docker run --rm --network none -v <project>_garmin-tokens:/t busybox:1.37.0 \
  rm -f /t/garmin_tokens.json /t/garmin_tokens.json.old /t/fetcher.hold
```

Removing the file stops local use. Whether Garmin also ends the session on its
side (for example after a password change) is **to confirm**. To delete the
health data too: stop the module and remove the `<project>_influxdb-data`
volume — irreversible, back it up first if in doubt.

## The official export: the account-safe alternative

Garmin's account data management page has **Export Your Data**: Garmin e-mails a
link to a ZIP with your account data and the original activity files (FIT).
Third-party guides report 24–48 hours, sometimes up to 30 days, and no date
filter (sources: takeoutday.org and gneta.app guides, read 2026-11-26; Garmin's
own page not read). It is a one-off snapshot, not continuous, but it involves
no unofficial access. garmin-grafana has importers for FIT files
(`fit_activity_importer.py`, `garmin_bulk_importer.py`) — not used or tested here.

## What the demo shows

`make demo COMPOSE_PROJECT_NAME=homelab-dev` fills a throwaway InfluxDB (in RAM)
with a year of **invented** data — fixed random seed, GPS circling latitude 0,
longitude 0 — and opens a read-only Grafana on `http://127.0.0.1:13300`.
Measured: about 868,000 points, 28 MB on disk (16 MB data + 12 MB write-ahead
log, a few minutes after writing). 54 of the 55 data panels show data; "Battery
Level" needs a Home Assistant integration that is not simulated, and
"Activities (last 24 hours)" is empty whenever there was no activity in the
last day.

Differences from the upstream dashboard (all in
[THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md)): no map panels (external
map tiles), no donation panel (external image), two plugin heatmaps converted to
the built-in heatmap.

## Data and privacy

- Health data, activity times and any location in activity files stay in
  `<project>_influxdb-data` on the machine; Grafana reads it with a read-only
  account; nothing is published.
- The fetcher writes no copies of FIT/TCX files (`KEEP_FIT_FILES=False`) and
  does not tag data with your account name.
- Screenshots in this repository use invented data only.
