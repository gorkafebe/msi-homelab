# Garmin module

Your Garmin watch data — sleep, heart rate, HRV, stress, training load, steps,
activities — in the same Grafana as the server's health, stored only on your
machine.

> **Read this first.** The module uses an **unofficial** way into Garmin
> Connect (the [garmin-grafana](https://github.com/arpanghosh8453/garmin-grafana)
> fetcher and the [python-garminconnect](https://github.com/cyberjunky/python-garminconnect)
> library). Garmin does not offer this to individuals, it **may breach Garmin's
> terms of service**, and Garmin can block it or the account at any time. Read
> Garmin's terms yourself and decide. The safe alternative is Garmin's official
> data export ([below](#the-official-export-the-account-safe-alternative)).
> Nothing here is medical advice.

**Contents:** [status](#status) · [what runs](#what-runs) ·
[profiles](#profiles-what-is-fetched) · [data coverage](#data-coverage) ·
[cost in requests](#what-it-costs-in-requests) · [limits](#request-policy-and-limits) ·
[install](#install-from-the-repository-root) · [first login](#the-first-login--once-by-hand) ·
[history](#load-older-history) · [changing watch](#changing-watch) ·
[when it stops](#when-it-stops) · [tokens](#token-compatibility) ·
[size](#size-memory-and-retention) · [demo](#what-the-demo-shows) ·
[privacy](#data-and-privacy)

## Status

| What | State |
|---|---|
| One-attempt login, fetcher with stored tokens, four weeks of history, nightly backup and restore test | verified on the real server, 2026-11-30 |
| Token refresh, network rules of the wrapper | verified / deployed on the real server, 2026-12-02 |
| Profiles, request limits, new panels, watch filter (this page's reference: a modern high-end watch, **fēnix 8** class) | verified **offline only**: tests without network and invented data |
| Any of this with a real fēnix 8 | **not verified** — no data from one has been fetched yet |
| A real network failure going through the short retries | not seen yet |

What this page says about watches comes from Garmin's public manuals
([fēnix 8 series](https://www8.garmin.com/manuals/webhelp/GUID-EECCAC99-90D6-4AB1-9A3A-EC433D3365E2/EN-US/fenix_8_Series_OM_EN-US.pdf),
[Forerunner 230/235](https://www8.garmin.com/manuals/webhelp/forerunner230/EN-US/Forerunner_230_235_OM_EN-US.pdf),
read 2026-12-25); what it says about requests and fields comes from the pinned
source code.

## What runs

| Piece | What it does | Network |
|---|---|---|
| `influxdb` (1.11.8) | stores the time series; authentication on; three accounts: admin, writer (fetcher: read and write on `GarminStats` only, it reads to know where it stopped), **read-only reader** (Grafana) | HTTP `127.0.0.1:8086`, backup RPC `127.0.0.1:8088` |
| `garmin-fetch` | garmin-grafana's fetcher, built from a pinned commit and run **unmodified** inside two small programs of this repository: a wrapper that decides whether it may start, and a guard that counts and limits its requests; every 30 minutes asks whether the watch has synced | outbound to Garmin; InfluxDB on loopback |
| `garmin-login` | **one-shot**, run by hand once: makes the first login and saves session tokens | outbound only (bridge network) |
| Grafana (existing) | gets an InfluxDB datasource and a "Garmin" folder | unchanged: `127.0.0.1:3000` |

```text
watch → phone (Garmin Connect app) → Garmin → garmin-fetch → InfluxDB → Grafana
                                      │        wrapper.sh   may it start? (tokens, marker, network)
                                      │        guard.py     settings, pause, daily limit, stop at the first refusal
                                      │        garmin_fetch.py   upstream, unmodified
```

Volumes: `<project>_influxdb-data` (your health data) and
`<project>_garmin-tokens` (the session tokens, the hold marker and the count of
today's requests). Design: decisions
[0027](decisions/0027-garmin-module-garmin-grafana.md),
[0028](decisions/0028-garmin-login-tokens-only.md),
[0041](decisions/0041-garmin-fetcher-short-network-retries.md) and
[0053](decisions/0053-garmin-module-for-a-modern-watch.md).

## Profiles: what is fetched

A profile is a versioned file without secrets that says what to ask for and how
often. Choose it in your private `.env`:

```sh
GARMIN_PROFILE=fenix8            # default; or legacy-fr235, or local
GARMIN_USER_TIMEZONE=Etc/UTC     # your own zone, only in .env: it decides where a day starts
```

| Profile | For | Requests per day fetched |
|---|---|---|
| [`fenix8`](../stacks/garmin/profiles/fenix8.env) | a modern high-end watch: everything it records that the fetcher stores and the dashboard shows | 15, plus activities |
| [`legacy-fr235`](../stacks/garmin/profiles/legacy-fr235.env) | an old watch (example: Forerunner 235, 2015): asking it for HRV or readiness only spends requests on empty answers | 7, plus activities |
| `local` | your own copy of one of them, `stacks/garmin/profiles/local.env`, ignored by git | printed at start |

An unknown name in `FETCH_SELECTION` or a number out of range makes the
container hold **before any request**, with a message that says which; upstream
would ignore it in silence. After changing the profile, recreate the container
(`up -d garmin-fetch`; a plain `restart` keeps the old settings).

## Data coverage

Every measurement the pinned fetcher (`2e9ecadb`) can write, where it comes
from, who shows it and who records it. Line numbers are those of
[`garmin_fetch.py` at that commit](https://github.com/arpanghosh8453/garmin-grafana/blob/2e9ecadbb59cd1ee6706d7010710ed3a5ceb27f6/src/garmin_grafana/garmin_fetch.py);
library functions are those of garminconnect 0.3.7. Panel numbers are the `id`s
in [`garmin-stats.json`](../stacks/garmin/dashboards/garmin-stats.json).
"Yes" for a watch means **its manual describes the feature**, not that it was tested.

**On in the `fenix8` profile:**

| Name in `FETCH_SELECTION` | Library function | Written by (line) | InfluxDB measurement | Panels | Watch feature it needs | fēnix 8 | Old watch (FR 235) |
|---|---|---|---|---|---|---|---|
| `daily_avg` | `get_stats` | `get_daily_stats` (238) | `DailyStats` | today's tiles 28, 30, 31, 33, 35; long term 1, 3, 4, 10, 11, 17–19, 23, 37, 58, 59, 66; floors 131 | wrist heart rate, accelerometer; floors: barometer; SpO2: pulse oximeter, **switched on by the user**; stress and Body Battery fields: HRV-capable sensor | yes | partly: steps, distance, calories, resting HR, intensity minutes; no stress, Body Battery, SpO2 or floors |
| `sleep` | `get_sleep_data` | `get_sleep_data` (341) | `SleepSummary`, `SleepIntraday` | 32, 36, 52, 7, 6, 13, 12, 22, 27, 11, 51, 66, 117 | sleep tracking; stages, score, HRV average, skin temperature: newer watches | yes (skin temperature: from the watch's Health Status feature) | partly: duration, levels and movement; no REM, score, HRV or skin temperature |
| `steps` | `get_steps_data` | `get_intraday_steps` (549) | `StepsIntraday` | 16, 68, 67, 20 | accelerometer | yes | yes |
| `heartrate` (required) | `get_heart_rates` | `get_intraday_hr` (528) | `HeartRateIntraday` | 15, 26, 21, 67, 65 | wrist heart rate | yes | yes |
| `stress` | `get_stress_data`, **called twice** | `get_intraday_stress` (570) | `StressIntraday`, `BodyBatteryIntraday` | 29, 51, 67 | all-day stress | yes | no |
| `breathing` | `get_respiration_data` | `get_intraday_br` (605) | `BreathingRateIntraday` | 62, 51 | respiration rate | yes | no |
| `hrv` | `get_hrv_data` | `get_intraday_hrv` (626) | `HRV_Intraday` | 7, 11, 66 | overnight HRV; the HRV *status* needs about three weeks of nights | yes | no |
| `vo2` | `get_max_metrics` | `get_vo2_max` (1474) | `VO2_Max` | 64 | runs or brisk walks with GPS and heart rate | yes | yes |
| `race_prediction` | `get_race_predictions` | `get_race_predictions` (1426) | `RacePredictions` | 63 | VO2 max estimate | yes | yes |
| `training_status` | `get_training_status` | `get_training_status` (1335) | `TrainingStatus` | 113, 114 | training status and load; about a week of training | yes | no |
| `training_readiness` | `get_training_readiness` | `get_training_readiness` (1369) | `TrainingReadiness` | 111, 112 | training readiness; worn at night | yes | no |
| `endurance_score` | `get_endurance_score` | `get_endurance_score` (1531) | `EnduranceScore` | 115 | endurance score | yes | no |
| `hill_score` | `get_hill_score` | `get_hillscore` (1400) | `HillScore` | 116 | hill score; outdoor runs with climb | yes | no |
| `activity` | `get_activities_by_date`, `get_activity_hr_in_timezones` | `get_activity_summary` (680) | `ActivitySummary` | 38, 41, 43, 44, 48, 53, 54 | any recorded activity | yes | yes |
| " (activities with GPS) | `download_activity` (FIT; TCX if that fails) | `fetch_activity_GPS` (1055) | `ActivityGPS`, `ActivityLap`, `ActivitySession`, `ActivityLength` | 121, 122, 45–47, 55, 57, 61 (laps and sessions: no panel, the training agent reads laps) | GPS. Running power, vertical oscillation, ground contact, stride length: the watch or an accessory; ground-contact **balance**: only an accessory | yes | GPS, heart rate, cadence; no running dynamics or power |
| " (strength) | `get_activity_exercise_sets`, `get_activity_hr_in_timezones` | `get_strength_training_data` (815) | `StrengthExerciseSet`, `StrengthHRZones` | 123 (zones: no panel) | strength activity with set counting | yes | no |
| always | `get_device_last_used` | `get_last_sync` (314) | `DeviceSync` | 101 | — | yes | yes |

**Off in both profiles** (add them in your own `local.env`):

| Name | Written by (line) | Why it is off |
|---|---|---|
| `lactate_threshold` | `get_lactate_threshold` (1308) → `LactateThreshold` | the fēnix 8 estimates it, but it costs 2 requests per day fetched for a value that changes a few times a year; no panel |
| `fitness_age` | `get_fitness_age` (1450) → `FitnessAge` | the fēnix 8 has it; no panel |
| `body_composition` | `get_body_composition` (647) → `BodyComposition` | comes from a scale or typed by hand; its panel (34) waits in the folded row |
| `blood_pressure` | `get_blood_pressure` (1550) → `BloodPressure` | needs a cuff; no panel |
| `hydration`, `lifestyle` | `get_hydration` (1575), `get_lifestyle_data` (1629) | typed by hand; no panel |
| `solar_intensity` | `get_solar_intensity` (1598) → `SolarIntensity` | only solar variants; no panel |
| `gear` | `get_gear_data` (1496) → `GearStats` | no panel; 2 requests plus one per item, every time |
| `cycling_dynamics` | `_build_cycling_dynamics_point` (917) → `CyclingDynamics` | needs pedals or a power meter that send it; no panel |

Recorded by the watch but **not stored** by this fetcher: ECG, dive details
(a dive appears as an ordinary activity summary), the HRV status label and its
baseline range, jet-lag and similar advice. All-day SpO2 is stored only as the
daily average and the readings during sleep.

The dashboard shows what the default profile fetches. Panels that need something
else are in one folded row, **"Requires an accessory or another integration"**:
Weight (a scale) and Battery Level (a Home Assistant integration). With
`legacy-fr235` the panels of the features that watch lacks stay empty; each
says in its description what it requires.

## What it costs in requests

Counted in the source code, and checked by a test that runs the real fetcher
and the real library against a stand-in for Garmin
(`stacks/garmin/tests/test_guard.py`).

| When | Requests to Garmin |
|---|---|
| Start of the container (loading profile and settings with the tokens) | 2 |
| "Has the watch synced?", every 30 minutes | 1 → **48 a day** |
| New sync found: device record | 1 |
| … each day it covers, profile `fenix8` / `legacy-fr235` | **15 / 7** (upstream's own default: 14) |
| … that day has activities | +1 (the list's empty second page) |
| … each GPS activity | 1 (heart-rate zones), and 1 the first time (the FIT file; +1 if it must fall back to TCX) |
| … each strength activity | 3 (zones, sets, zones again) |
| Renewing the access token, when it expires | 1 |

- **Every sync fetches the whole day again.** A day with ten syncs and one run
  costs about 48 + 10 × (1 + 15 + 1 + 1) + 1 = 229 requests with `fenix8`. If
  every one of the 48 checks found a new sync, it would be 913.
- **History:** a day of the past costs 15 requests, plus 1 if it has
  activities, plus those of its activities. A week: about 105 plus activities;
  a block of 14 days: about 210 plus activities (some 230 with three runs a
  week). A year in one go would be more than 5,500: do not.

## Request policy and limits

Garmin publishes no limits for this kind of access. People report HTTP 429
after repeated logins and heavy use, and blocks of a day or more
([library issue 344](https://github.com/cyberjunky/python-garminconnect/issues/344),
[453](https://github.com/cyberjunky/python-garminconnect/issues/453),
[garmin-grafana issue 242](https://github.com/arpanghosh8453/garmin-grafana/issues/242),
[Garmin's forum](https://forums.garmin.com/developer/fit-sdk/f/discussion/435087/);
reports, not verified). The numbers below are therefore choices, on the careful
side, not known thresholds.

| Setting (in the profile) | Default | Why |
|---|---|---|
| `UPDATE_INTERVAL_SECONDS` | 1800 | Garmin only has new data after the watch syncs with the phone, so asking more often mostly repeats the same answer: every 5 minutes (upstream) is 288 requests a day, every 30 minutes is 48. Data appears at most half an hour after a sync |
| `RATE_LIMIT_CALLS_SECONDS` | 10 | despite its name, upstream waits this long between **days**, not requests |
| `GARMIN_MIN_CALL_INTERVAL_SECONDS` | 1 | the pause between requests that upstream lacks; a day takes 15 s or more instead of a burst |
| `GARMIN_DAILY_CALL_BUDGET` | 1000 | hard stop per UTC day. Above the worst normal day (913), below a loop or a long history load. Counts every HTTP request, retries and token renewals included, and survives restarts |
| `GARMIN_MAX_CATCHUP_DAYS` | 7 | after weeks without a sync upstream asks for the **whole** gap at once; here only the newest 7 days are fetched and the log says which were left out |
| `GARMIN_MAX_BULK_DAYS` | 14 | a longer manual block is refused |
| `FORCE_REPROCESS_ACTIVITIES` | False | upstream downloads today's activity files again at every sync |

**The rule: at the first 429 or 427, or any authentication failure, stop and
wait 48 hours.** Upstream waits 30 minutes and tries again without end; the
guard ends the fetcher instead, writes the marker with the earliest time to try
again, and nothing runs until a person removes it
([below](#when-it-stops)). An authentication failure is a rejected token
renewal, a 401 that comes back after renewing, or three 403 in a row.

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

**If there are already tokens, do not do it again** — not for a new watch, not
for a new profile, not after an update of this module. A login is the riskiest
request of all.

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

The first run fetches the last 7 days **counted back from now** (about 105
requests plus the activities). If the watch has not synced for longer than
that, the fetcher finds nothing new until it does; load the older days as
[below](#load-older-history).

### If the login fails: 429 / 427, wrong password, bot challenge

| Message | What to do |
|---|---|
| rate-limited or blocked (HTTP 429/427) | **Do not try again now.** Wait **48 hours**, then make **one** new attempt. Repeated attempts extend the block; users report account locks of a day or more after a few failures (reports, not verified). |
| e-mail/password rejected | Log in on the Garmin Connect website first to check them. Repeated wrong passwords can lock the account. |
| network problem or bot challenge | Check the connection; do not loop. |
| session that cannot be saved | The library got only a web cookie. Do not retry now; check for a newer garminconnect release and this file. |

### Load older history

The fetcher starts by itself with the last 7 days. Older days are loaded by
hand, in **blocks of at most 14 days, newest block first, one block a day**:

| Block | Requests (`fenix8`) | Takes about (estimate) |
|---|---|---|
| 7 days | 105 + 7–25 for activities | 4 min |
| 14 days (the most allowed) | 210 + 14–50 | 8 min |
| 12 weeks | 6 blocks, 6 days | — |

Look at the log after each block; only if it ended well, do the next one the
day after. **At the first 429, 427 or authentication failure, stop and wait 48
hours**, then continue with 7-day blocks.

The fetcher's bulk mode fetches a date range and then **exits**, which the
wrapper would take for a failure. Run it as a separate one-shot container, with
the normal fetcher stopped so the two never use the tokens at the same time. It
goes through the same guard — same daily limit, same stops, and it refuses to
run while a hold marker exists. No login is made:

```sh
cd stacks/monitoring
docker stop <project>-garmin-fetch-1
docker compose -p <project> --env-file ../../.env -f compose.yaml -f ../garmin/compose.garmin.yaml \
  run -d --no-deps --name garmin-bulk -e MANUAL_START_DATE=YYYY-MM-DD -e MANUAL_END_DATE=YYYY-MM-DD \
  --entrypoint python garmin-fetch -I /usr/local/bin/garmin-fetch-guard garmin_grafana/garmin_fetch.py
docker logs -f garmin-bulk          # ends with "Bulk update success"
docker rm garmin-bulk && docker start <project>-garmin-fetch-1
```

- Days recorded with a **previous watch**: read [Changing watch](#changing-watch)
  first, and use the `legacy-fr235` profile's list if that watch was an old one.
- Days are fetched from the newest to the oldest. If a block stops halfway, the
  older part is missing: repeat only the dates the log does not show as
  fetched. The same holds for the automatic catch-up — the fetcher continues
  from the newest point in InfluxDB and never looks back for a hole.
- Four weeks took under four minutes on 2026-11-30, without a 429, with the
  earlier version and no pause between requests. That it worked once is not a
  reason to do it again.

### Changing watch

- **No new login.** The tokens belong to the account, not to the watch.
- Make the new watch the **primary** one in Garmin Connect; with two watches
  Garmin decides which one feeds the daily figures.
- Every point carries the tag `Device`, and the dashboard has a **Watch** filter
  (default: all). But the fetcher writes there the watch that **synced last at
  the time of fetching**, not the one that recorded the data (lines 314–332).
  So data fetched before the change keeps the old name, data fetched after it
  gets the new one, and a day fetched twice, before and after, exists twice:
  sums over "all" count it double. `ActivitySummary` also has the real
  `Device_ID` of each activity as a field.
- When loading days of the previous watch, give its name by hand
  (`-e GARMIN_DEVICENAME="<name shown in the Watch filter>"`) or skip the dates
  that are already loaded.
- Long-term series have a **step** on the day of the change: resting heart rate,
  sleep, VO2 max and calories come from different sensors and algorithms.
  Compare trends within one watch. HRV status, training status, readiness,
  endurance and hill score start empty and need from days to about three weeks.
- The [training agent](runbook/19-training-agent.md) does not filter by watch:
  avoid duplicated days, or its totals will be wrong.

## When it stops

"Hold" means: log one line and sleep. The container stays up and **unhealthy**
(which raises the usual alert), so Docker never restarts it, and a reboot comes
back to the same checks. Nothing is sent to Garmin while it holds.

```sh
docker exec <project>-garmin-fetch-1 cat /tmp/hold-reason
```

| The reason starts with | Marker? | What to do |
|---|---|---|
| `configuration:` | no | fix the profile or `.env`, then `up -d garmin-fetch` |
| `no token file`, `token file … cannot be read`, `invalid content` | no | do the [first login](#the-first-login--once-by-hand), or fix owner and mode (1000, 600) |
| `network:` | no | check the connection; restart the container |
| `refused:` (429, 427, 401, 403, rejected renewal) | **yes** | **wait until the "not before" time (48 h)**. Then release once. If the tokens were rejected, one new login after the wait |
| `budget:` | **yes** | find out why (a sync storm, a block too large); after midnight UTC release |
| `a password login was about to start` | **yes** | the stored session is no longer usable: after the wait, one new login |
| `fetcher exited with code N` | **yes** | read the log above it |
| `marker … present` | it is the marker | the lines above, for the reason written in it |

**Release a hold** after fixing the cause and waiting:

```sh
docker exec <project>-garmin-fetch-1 cat /home/appuser/.garminconnect/fetcher.hold   # when, why, not before
docker exec <project>-garmin-fetch-1 rm /home/appuser/.garminconnect/fetcher.hold
docker restart <project>-garmin-fetch-1
```

(A successful `garmin-login` removes the marker by itself.)

**State files**, for scripts and alerts; none holds a secret:

| File | Where | Content |
|---|---|---|
| `/tmp/hold-reason` | container, lost on restart | exists only while holding: one line with the reason. The health check is "this file does not exist" |
| `/tmp/guard-status.json` | container | `{"day": …, "count": …, "limit": …}`: requests sent today (UTC) |
| `fetcher.hold` | token volume | the marker: `stopped=… exit_code=… reason=…; not before …` |
| `api-calls.json` | token volume | the same count as above, kept across restarts |

### Why the fetcher never retries a login

Upstream, a fetcher without valid tokens asks for the password on the terminal;
in a container with a restart policy that becomes a new attempt at every
restart. Here the wrapper decides before the fetcher runs:

0. settings the guard does not accept → **hold**, no network traffic;
1. token folder not accessible, token file missing, unreadable (it must belong to uid 1000, mode 600) or with invalid content → **hold** with a message saying which, no network traffic;
2. a hold marker from a previous stop → **hold**;
3. wait up to 3 minutes for Garmin's API name to resolve (right after a boot
   the network may not be ready yet); if it never does → **hold** for
   "network", **without** a marker;
4. run the fetcher, inside the guard, with stdin closed and no credentials in
   the environment. If it exits on a **network** error (name resolution,
   unreachable, refused, timeout), try again after 30 s, 60 s and 120 s, then
   **hold** for "network", without a marker. If the guard stopped it, or it
   exits for **any other reason**, there is a marker and it **holds**. A
   fetcher that had run for 10 minutes gets the three retries again. A
   `docker stop` or a shutdown is passed on to the fetcher and ends the
   container cleanly, without a marker.

A retry can never send a password: the container has none, only the tokens,
and the guard replaces the library's password login by a stop. The retries are
deliberately short: a network failure that lasts minutes is a real problem
worth an alert. Tested offline, without any network: no tokens, fake tokens,
restarts, unknown settings, and stand-ins that fail on the network, on a 401,
on a 429, or once and then run (`stacks/garmin/tests/`).

## Token compatibility

The login uses garminconnect **0.3.20** (its changelog says it fixed the mobile
login that returned 429 from April); the fetcher keeps garmin-grafana's
**0.3.7**. Both store the same file (`<dir>/garmin_tokens.json`) with the same
three keys (`di_token`, `di_refresh_token`, `di_client_id`).

- **Verified offline** (`stacks/garmin/tests/test-token-roundtrip.sh`, part of
  `make garmin-test`): with made-up values, a file saved by 0.3.20's own code is
  loaded by 0.3.7's, and the other way round, also as another uid.
- **Verified on the server:** 0.3.7 used the tokens saved by 0.3.20 for every
  request (2026-11-30) and renewed them (2026-12-02).
- Newer versions exist (garminconnect 0.3.23, 2026-12-24; garmin-grafana has
  moved on too). They are **not** adopted: nothing here is broken by the old
  ones, the guard already covers what they improve for this use (stopping at a
  429), and changing the library under the pinned fetcher breaks one of its
  queries. When to change: [decision 0053](decisions/0053-garmin-module-for-a-modern-watch.md).

## Delete the tokens

```sh
docker compose -p <project> --env-file ../../.env -f compose.yaml -f ../garmin/compose.garmin.yaml stop garmin-fetch
docker run --rm --network none -v <project>_garmin-tokens:/t busybox:1.37.0 \
  rm -f /t/garmin_tokens.json /t/garmin_tokens.json.old /t/fetcher.hold /t/api-calls.json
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
no unofficial access: for **years** of history it is a better idea than
hundreds of requests. garmin-grafana has importers for FIT files
(`fit_activity_importer.py`, `garmin_bulk_importer.py`) — not used or tested here.

## Size, memory and retention

Measured with invented data written by the demo's seeder, one activity point per
second as a watch can record, about 45 minutes of activity every other day
(2026-12-25; a real watch will differ):

| Invented data | Points | InfluxDB folder, settled | Seeding |
|---|---|---|---|
| 30 days, `fenix8` | 93,425 | 7.2 MB | 1 s |
| 30 days, `fenix8`, one GPS point every 10 s | 70,797 | 2.6 MB | 1 s |
| 30 days, `fr235` | 64,681 | 5.2 MB | 1 s |
| 365 days, `fenix8` | 1,178,527 | 69 MB | 13 s |

Extrapolated with `size(days) = size(30 days) × days / 30` — an upper figure,
because longer series compress better (the measured year is 69 MB, not 87):

| | 1 year | 3 years | 5 years |
|---|---|---|---|
| from 30 days | 87 MB | 262 MB | 437 MB |
| from the measured year | 69 MB | 207 MB | 345 MB |

Once fully compacted, three years took only 74 MB: read the tables as upper
figures. What makes it grow is the GPS track of the activities: an hour every day would
be roughly three times that. For comparison, Prometheus grows about 15.5 MB a
**day** and is cut at 30 days (some 465 MB). Five years of watch data and the
whole Prometheus history together stay under 1 GB, so they do not compete for
the disk.

**Memory.** Measured with the demo, drawing every panel of the dashboard at
once (a very tall browser window) over three years of invented data on disk,
2026-12-25:

| | Limit | Peak, one year | Peak, three years |
|---|---|---|---|
| InfluxDB | 512M | 238 MiB | 410 MiB |
| Grafana, old limit | 768M | 576 MiB | 768 MiB: at the limit, not killed |
| Grafana, now | 1G, `GOMEMLIMIT=800MiB` | 589 MiB | 820 MiB |

A page took 5 s for one year and 8 s for three. On the real server the same day,
with little data: Grafana 381 MiB, fetcher 191 MiB (limit 384M), InfluxDB 154 MiB.
A normal window draws only the panels in view. There are no CPU limits: the work
is a few seconds per page. **Loading years at once is heavier than showing them:**
right after seeding three years in under a minute, InfluxDB did not start with
512M until its write-ahead log had been compacted. Blocks of 14 days are far
from that.

**Retention: nothing is deleted by default.** To keep only the last N days:

```sh
docker exec <project>-influxdb-1 sh -c 'influx -host 127.0.0.1 -port "${INFLUXDB_HTTP_BIND_ADDRESS##*:}" \
  -username admin -password "$INFLUXDB_ADMIN_PASSWORD" -execute "ALTER RETENTION POLICY autogen ON GarminStats DURATION 1095d"'
```

InfluxDB then **deletes** everything older within the hour, summaries and
activities included, not only the detail: the long-term panels lose those
years. There is no undo except a backup, and Garmin may no longer give the
intraday detail of old days. `DURATION INF` goes back to keeping everything.
Given the sizes above there is little reason to set it.

## What the demo shows

`make demo COMPOSE_PROJECT_NAME=homelab-dev` fills a throwaway InfluxDB (in RAM)
with a year of **invented** data — fixed random seed, activities on a made-up
curve around latitude 0, longitude 0, in the sea — and opens a read-only
Grafana on `http://127.0.0.1:13300`.

| `DEMO_PROFILE` | Imitates |
|---|---|
| `fenix8` (default; `full` is an alias) | a modern high-end watch |
| `fr235` | an old watch: heart rate, steps, basic sleep, VO2 max, race predictions, activities |

`DEMO_DAYS=30` makes it shorter. The demo shows that the dashboard and the
queries work; it does **not** show that a real watch sends every one of these
values. In the `fenix8` demo 67 of 68 panels have data over 30 days;
Battery Level does not (no Home Assistant here). Panels of the last 24 hours'
activities are empty on days without one, and running form is empty for a walk.

With `DEMO_PROFILE=fr235` 37 of the 68 panels have all their data; the rest are
empty, or partly so, by design:

![The dashboard with an old watch's data (invented): no stress, no HRV](images/garmin-old-watch.png)

Differences from the upstream dashboard (all in
[THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md)): no map panels (external
map tiles: whoever serves them would learn where you run), no donation panel
(external image), two plugin heatmaps converted to the built-in heatmap; added:
the Watch filter, data freshness, training and recovery, the route **drawn
without a map**, running form and power, strength sets and floors.

The first row, **Data freshness**, says how old the newest sample of each group
is. The watch uploads late, so a few hours are normal; if everything is old,
the phone has not synced or the fetcher holds; if only one group is, that
feature is off on the watch.

## Data and privacy

- Health data, activity times and any location in activity files stay in
  `<project>_influxdb-data` on the machine; Grafana reads it with a read-only
  account; nothing is published.
- The browser asks only this Grafana for everything the dashboard shows
  (checked with the demo: no request from the page to another host).
- The fetcher writes no copies of FIT/TCX files (`KEEP_FIT_FILES=False`) and
  does not tag data with your account name.
- A backup of InfluxDB is a copy of your health data and of the places where
  you train: keep it as private as the original, encrypted if it leaves the
  machine ([page 15](runbook/15-backups.md)).
- Screenshots in this repository use invented data only.
