"""Write one year of INVENTED Garmin-like data into a demo InfluxDB 1.x.

Every value here comes from a random generator with a fixed seed: no real
person, watch or place is behind it. GPS points circle around latitude 0,
longitude 0 ("Null Island", in the Gulf of Guinea), which is obviously fake.

Profiles (--profile, or DEMO_PROFILE):
    fenix8  a modern high-end watch: everything below ("full" is an old name for it)
    fr235   an old watch: heart rate, steps, basic sleep, VO2 max, race
            predictions and activities; nothing else is written

It writes the measurements, fields and tags that the Garmin dashboard
(stacks/garmin/dashboards/garmin-stats.json) actually queries, with the same
names the garmin-grafana fetcher uses, so every panel can be checked without
a Garmin account.

Standard library only. Talks only to the InfluxDB URL given (loopback).

    python3 -I seed.py --url http://127.0.0.1:18086 --days 365 --bootstrap

Environment (from .env): INFLUXDB_ADMIN_PASSWORD, INFLUXDB_WRITE_PASSWORD,
INFLUXDB_READ_PASSWORD. With --bootstrap it first creates (on an empty, demo
InfluxDB without users) the admin, the database and the writer/reader
accounts, exactly as the real module's InfluxDB does at its first start.
"""
import argparse
import base64
import math
import os
import random
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

DB = "GarminStats"
TAGS = {"Device": "DemoWatch", "Database_Name": DB}
PROFILES = {"fenix8": "fenix8", "full": "fenix8", "fr235": "fr235"}
# What an old watch does not record: whole measurements, and fields of the others.
MODERN_ONLY = {"HRV_Intraday", "StressIntraday", "BodyBatteryIntraday", "BreathingRateIntraday", "TrainingReadiness",
               "TrainingStatus", "EnduranceScore", "HillScore", "StrengthExerciseSet", "BodyComposition"}
MODERN_FIELDS = ("spo2", "spO2", "stress", "bodyBattery", "Hrv", "SkinTemp", "sleepScore", "remSleep", "floors",
                 "Power", "Vertical_", "Stance_", "Step_Length")
SEED = 20261126
DAY = 86400


# ----------------------------------------------------------------- InfluxDB
class Influx:
    def __init__(self, url, user=None, password=None):
        self.url = url.rstrip("/")
        self.auth = None
        if user:
            token = base64.b64encode(f"{user}:{password}".encode()).decode()
            self.auth = f"Basic {token}"

    def _request(self, path, params=None, data=None, method="GET"):
        query = "?" + urllib.parse.urlencode(params) if params else ""
        req = urllib.request.Request(self.url + path + query, data=data, method=method)
        if self.auth:
            req.add_header("Authorization", self.auth)
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.read()

    def query(self, q, method="POST"):
        if method == "POST":
            return self._request("/query", data=urllib.parse.urlencode({"q": q}).encode(), method="POST")
        return self._request("/query", params={"q": q})

    def write(self, lines):
        body = ("\n".join(lines) + "\n").encode()
        self._request("/write", params={"db": DB, "precision": "s"}, data=body, method="POST")


def ping(url, tries=60):
    for _ in range(tries):
        try:
            urllib.request.urlopen(url.rstrip("/") + "/ping", timeout=2)
            return True
        except (urllib.error.URLError, OSError):
            time.sleep(1)
    return False


def bootstrap(url, admin_pw, write_pw, read_pw):
    """Create admin, database and the two service accounts on an empty demo DB."""
    for name, value in (("admin", admin_pw), ("writer", write_pw), ("reader", read_pw)):
        if not value or "'" in value:
            raise SystemExit(f"missing or invalid password for {name} (run scripts/init-env.sh)")
    # With authentication on and no users yet, InfluxDB 1.x accepts exactly
    # one unauthenticated query: creating the first admin.
    Influx(url).query(f"CREATE USER admin WITH PASSWORD '{admin_pw}' WITH ALL PRIVILEGES")
    admin = Influx(url, "admin", admin_pw)
    for q in (
        f"CREATE DATABASE {DB}",
        f"CREATE USER garmin_writer WITH PASSWORD '{write_pw}'",
        f"GRANT WRITE ON {DB} TO garmin_writer",
        f"CREATE USER garmin_reader WITH PASSWORD '{read_pw}'",
        f"GRANT READ ON {DB} TO garmin_reader",
    ):
        admin.query(q)


# --------------------------------------------------------------- line format
def escape_tag(value):
    return str(value).replace("\\", "\\\\").replace(",", "\\,").replace("=", "\\=").replace(" ", "\\ ")


def field(value):
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return f"{value}i"
    if isinstance(value, float):
        return repr(round(value, 4))
    return '"' + str(value).replace("\\", "\\\\").replace('"', '\\"') + '"'


def for_old_watch(measurement, fields):
    """The fields an old watch would have sent, or None for nothing at all."""
    if measurement in MODERN_ONLY:
        return None
    if fields.get("SleepStageLevel") == 2.0:  # no REM: light sleep
        fields = {"SleepStageLevel": 1.0}
    return {k: v for k, v in fields.items() if not any(m.lower() in k.lower() for m in MODERN_FIELDS)} or None


def line(measurement, ts, fields, extra_tags=None):
    tags = dict(TAGS)
    if extra_tags:
        tags.update(extra_tags)
    tag_part = ",".join(f"{escape_tag(k)}={escape_tag(v)}" for k, v in sorted(tags.items()))
    field_part = ",".join(f"{k}={field(v)}" for k, v in fields.items() if v is not None)
    return f"{measurement},{tag_part} {field_part} {int(ts)}"


# ---------------------------------------------------------------- generators
def clamp(x, lo, hi):
    return max(lo, min(hi, x))


def generate(rng, start, end, gps_step=10):
    """Yield (measurement, time, fields[, tags]), roughly in time order, for [start, end)."""
    vo2 = 46.0
    acute = chronic = 300.0
    weight = 72.0
    day = start - (start % DAY)
    while day < end:
        d = (day - start) // DAY
        season = math.sin(2 * math.pi * d / 365.0)
        bedtime = day - 3600 * (1.5 + rng.random())           # ~22:00-23:00 the evening before
        wake = day + 3600 * (6.2 + rng.random() * 1.3)         # ~06:10-07:30
        rest_hr = round(52 + 3 * season + rng.gauss(0, 1.5))
        active_day = rng.random() < 0.45
        steps_goal_factor = 1.3 if active_day else 0.8

        # --- sleep (stages every 2 min, HRV every 5 min) -------------------
        deep = light = rem = awake = 0
        t = int(bedtime)
        while t < wake:
            phase = ((t - bedtime) / 5400.0) % 1.0             # 90-minute cycles
            if rng.random() < 0.03:
                stage = 3                                      # awake
            elif phase < 0.25:
                stage = 0                                      # deep
            elif phase < 0.75:
                stage = 1                                      # light
            else:
                stage = 2                                      # REM
            deep += 120 * (stage == 0); light += 120 * (stage == 1)
            rem += 120 * (stage == 2); awake += 120 * (stage == 3)
            if t >= start:
                yield ("SleepIntraday", t, {"SleepStageLevel": float(stage)})
                yield ("SleepIntraday", t, {
                    "SleepMovementActivityLevel": round(abs(rng.gauss(0.2 if stage != 3 else 1.5, 0.3)), 2),
                    "heartRate": float(rest_hr - 2 + rng.randint(0, 6)),
                    "spo2Reading": float(clamp(round(rng.gauss(95, 1.2)), 88, 100)),
                })
                if (t // 120) % 3 == 0:
                    yield ("HRV_Intraday", t, {"hrvValue": float(clamp(round(rng.gauss(55 - 4 * season, 9)), 20, 120))})
            t += 120
        sleep_total = deep + light + rem
        sleep_score = int(clamp(round(55 + sleep_total / 900 + rng.gauss(0, 5)), 30, 100))
        night_hrv = int(clamp(round(rng.gauss(55 - 4 * season, 5)), 20, 120))
        if wake >= start:
            yield ("SleepSummary", wake, {
                "sleepTimeSeconds": sleep_total, "deepSleepSeconds": deep, "lightSleepSeconds": light,
                "remSleepSeconds": rem, "awakeSleepSeconds": awake,
                "averageSpO2Value": float(round(rng.gauss(95, 0.8), 1)),
                "avgSleepStress": float(round(abs(rng.gauss(14, 5)), 1)),
                "sleepScore": sleep_score, "avgOvernightHrv": float(night_hrv),
                "restingHeartRate": int(rest_hr),
                "avgSkinTempDeviationC": float(round(rng.gauss(0, 0.3), 1)),
            })
            yield ("DeviceSync", wake + 900, {"Device_Name": TAGS["Device"]})

        # --- intraday during the waking day --------------------------------
        total_steps = 0
        bb = clamp(int(60 + sleep_total / 900), 40, 100)
        high_stress = medium_stress = low_stress = rest_stress = 0
        hr_min, hr_max = 200, 0
        for minute in range(0, 1440, 2):
            t = day + minute * 60
            if t < start or t >= end:
                continue
            awake_now = wake <= t < day + 22 * 3600
            hour = minute / 60.0
            if awake_now:
                base = rest_hr + 18 + 8 * math.sin(math.pi * (hour - 6) / 16)
                if active_day and 18 <= hour < 19:
                    base += 45                                 # evening workout
                hr = clamp(round(rng.gauss(base, 5)), rest_hr - 3, 185)
            else:
                hr = clamp(round(rng.gauss(rest_hr + 2, 2)), rest_hr - 3, 80)
            hr_min, hr_max = min(hr_min, hr), max(hr_max, hr)
            yield ("HeartRateIntraday", t, {"HeartRate": float(hr)})
            if minute % 4 == 0:
                stress = clamp(round(rng.gauss(32 if awake_now else 12, 14)), 0, 100) if awake_now else -1
                if stress >= 0:
                    if stress > 75: high_stress += 240
                    elif stress > 50: medium_stress += 240
                    elif stress > 25: low_stress += 240
                    else: rest_stress += 240
                yield ("StressIntraday", t, {"stressLevel": float(stress)})
                bb = clamp(bb + (-0.35 if awake_now else 0.6) + rng.gauss(0, 0.2), 5, 100)
                yield ("BodyBatteryIntraday", t, {"BodyBatteryLevel": float(round(bb))})
            if minute % 10 == 0:
                yield ("BreathingRateIntraday", t, {"BreathingRate": float(round(rng.gauss(15 if awake_now else 13, 1.2), 1))})
            if minute % 15 == 0:
                if awake_now:
                    s = max(0, int(rng.gauss(320 * steps_goal_factor, 220)))
                    if active_day and 18 <= hour < 19:
                        s += 1800
                else:
                    s = 0
                total_steps += s
                yield ("StepsIntraday", t, {"StepsCount": s})

        # --- daily stats (stamped with the start of the day, as Garmin does;
        # today's row holds the day so far) ---------------------------------
        done = min(1.0, (end - day) / DAY)
        if start <= day < end and done > 0.25:
            active_kcal = int(total_steps * 0.045 + (450 if active_day else 0))
            yield ("DailyStats", day, {
                "totalSteps": total_steps, "totalDistanceMeters": int(total_steps * 0.78),
                "activeKilocalories": active_kcal, "bmrKilocalories": int(1690 * done),
                "restingHeartRate": int(rest_hr), "minHeartRate": int(hr_min), "maxHeartRate": int(hr_max),
                "averageSpo2": float(round(rng.gauss(95.5, 0.8), 1)),
                "highStressDuration": high_stress, "mediumStressDuration": medium_stress,
                "lowStressDuration": low_stress, "restStressDuration": rest_stress,
                "uncategorizedStressDuration": int(rng.randint(600, 3600)),
                "sedentarySeconds": max(0, int(DAY * done - sleep_total - 3600 * (2.5 if active_day else 1.2) * done)),
                "activeSeconds": int(3600 * (2.5 if active_day else 1.2) * done),
                "highlyActiveSeconds": int(3600 * (1.0 if active_day else 0.2) * done),
                "sleepingSeconds": sleep_total,
                "moderateIntensityMinutes": int(rng.randint(10, 40) * done),
                "vigorousIntensityMinutes": int((rng.randint(30, 60) if active_day else rng.randint(0, 10)) * done),
                "bodyBatteryHighestValue": int(clamp(60 + sleep_total / 900, 40, 100)),
                "bodyBatteryLowestValue": int(clamp(bb, 5, 60)),
                "bodyBatteryChargedValue": int(rng.randint(30, 70)),
                "bodyBatteryDrainedValue": int(rng.randint(40, 80)),
                "floorsAscended": float(int((rng.randint(12, 30) if active_day else rng.randint(2, 14)) * done)),
            })

        # --- one workout on active days -------------------------------------
        a_start = int(day + 18 * 3600 + rng.randint(0, 600))
        if active_day and start <= a_start < end:
            kind = rng.choice(["running", "running", "cycling", "walking", "strength_training"])
            duration = rng.randint(1800, 3600)
            speed = {"running": 3.0, "cycling": 7.0, "walking": 1.4, "strength_training": 0.0}[kind] * (0.9 + 0.2 * rng.random())
            selector = time.strftime("%Y%m%dT%H%M%SUTC-", time.gmtime(a_start)) + kind
            activity_id = 900000000 + d
            extra = {"ActivityID": activity_id, "ActivitySelector": selector}
            zones = [rng.randint(60, 300), rng.randint(300, 900), rng.randint(600, 1500), rng.randint(200, 800), rng.randint(0, 300)]
            avg_hr = rest_hr + 85 + rng.randint(-8, 8)
            yield ("ActivitySummary", a_start, {
                "Activity_ID": activity_id, "activityName": f"Demo {kind}", "activityType": kind,
                "distance": float(round(speed * duration, 1)), "elapsedDuration": float(duration),
                "averageSpeed": float(round(speed, 3)), "maxSpeed": float(round(speed * 1.35, 3)),
                "calories": float(round(duration / 60 * (11 if kind in ("running", "cycling") else 5))),
                "bmrCalories": float(round(duration / 60 * 1.2)),
                "averageHR": float(avg_hr), "maxHR": float(avg_hr + rng.randint(12, 30)),
                "locationName": "Demo Park",
                **{f"hrTimeInZone_{i + 1}": float(z) for i, z in enumerate(zones)},
            }, extra)
            load = duration / 60 * (4 if kind in ("running", "cycling") else 1.5)
            if kind == "strength_training":
                for n in range(12):
                    category, name = (("SQUAT", "GOBLET_SQUAT"), ("ROW", "DUMBBELL_ROW"), ("PLANK", "PLANK"))[n // 4]
                    timed = category == "PLANK"
                    yield ("StrengthExerciseSet", a_start + 150 * (n + 1), {
                        "Activity_ID": activity_id, "ActivityName": "Demo strength", "SetOrder": n + 1, "SetType": "ACTIVE",
                        "Reps": 0 if timed else rng.randint(8, 12), "Weight_kg": 0.0 if timed else float(rng.choice([12, 16, 20])),
                        "Duration_s": float(rng.randint(30, 60)),
                    }, {**extra, "ExerciseCategory": category, "ExerciseLabel": f"{category}/{name}"})
            # An invented closed curve (no road has this shape) of about 400 m
            # around (0, 0), one point every gps_step seconds. Strength has no GPS.
            radius_deg = 0.0036
            dist = 0.0
            for s in range(0, duration if speed else 0, gps_step):
                ang = 2 * math.pi * s / 600.0
                dist += speed * gps_step
                hr_s = avg_hr + 8 * math.sin(2 * math.pi * s / duration) + rng.gauss(0, 2)
                yield ("ActivityGPS", a_start + s, {
                    "ActivityName": kind, "Activity_ID": activity_id,
                    "Latitude": radius_deg * math.sin(ang) * (1 + 0.3 * math.cos(3 * ang)),
                    "Longitude": radius_deg * math.cos(ang) * (1 + 0.2 * math.sin(2 * ang)),
                    "Altitude": float(round(10 + 3 * math.sin(ang * 2), 1)),
                    "Distance": float(round(dist, 1)), "DurationSeconds": float(s),
                    "HeartRate": float(round(hr_s)), "Speed": float(round(speed + rng.gauss(0, 0.15), 3)),
                    "Cadence": float(round((170 if kind == "running" else 85 if kind == "cycling" else 110) / 2 + rng.gauss(0, 2))),
                    **({"Power": int(rng.gauss(255, 12)), "Vertical_Oscillation": float(round(rng.gauss(88, 3), 1)),
                        "Stance_Time": float(round(rng.gauss(245, 6), 1)), "Vertical_Ratio": float(round(rng.gauss(8.2, 0.3), 2)),
                        "Step_Length": float(round(rng.gauss(1080, 30), 1))} if kind == "running" else {}),
                }, extra)
        else:
            load = 0.0

        # --- training load and Garmin's scores --------------------------------
        acute += (load - acute / 7) * 0.9
        chronic += (acute - chronic) / 28
        t_ready = int(wake) + 600
        if start <= t_ready < end:
            ratio = acute / chronic
            factors = {
                "sleepScoreFactorPercent": sleep_score, "recoveryTimeFactorPercent": int(clamp(100 - load / 4, 20, 100)),
                "acwrFactorPercent": int(clamp(130 - 45 * ratio, 10, 100)),
                "stressHistoryFactorPercent": int(clamp(rng.gauss(80, 8), 30, 100)),
                "hrvFactorPercent": int(clamp(60 + 2 * (night_hrv - 50), 10, 100)),
            }
            score = int(clamp(sum(factors.values()) / len(factors) + rng.gauss(0, 4), 1, 100))
            yield ("TrainingReadiness", t_ready, {
                "score": score, "level": "HIGH" if score >= 75 else "MODERATE" if score >= 50 else "LOW",
                "sleepScore": sleep_score, "acuteLoad": int(acute), **factors})
            phrase = ("PEAKING_1" if ratio < 0.8 else "PRODUCTIVE_1" if ratio < 1.15 else
                      "MAINTAINING_1" if ratio < 1.35 else "OVERREACHING_1")
            yield ("TrainingStatus", t_ready, {
                "trainingStatus": {"P": 7, "M": 4, "O": 6}[phrase[0]], "trainingStatusFeedbackPhrase": phrase,
                "dailyTrainingLoadAcute": int(acute), "dailyTrainingLoadChronic": int(chronic),
                "minTrainingLoadChronic": float(round(chronic * 0.8, 1)), "maxTrainingLoadChronic": float(round(chronic * 1.5, 1)),
                "dailyAcuteChronicWorkloadRatio": float(round(ratio, 1))})
        if start <= day < end:
            yield ("EnduranceScore", day, {"EnduranceScore": int(4200 + 120 * (vo2 - 40) + 2 * chronic + rng.gauss(0, 15))})
            hill = clamp(30 + 1.6 * (vo2 - 40) + chronic / 25 + rng.gauss(0, 0.6), 1, 100)
            yield ("HillScore", day, {"overallScore": int(hill), "strengthScore": int(hill * 0.9),
                                      "enduranceScore": int(hill * 1.05)})

        # --- slow-changing metrics (daily estimates, weigh-in every 3 days) ---
        if start <= day + 43200 < end:
            vo2 = clamp(vo2 + rng.gauss(0.01, 0.12), 40, 55)
            base5k = 1500 - (vo2 - 40) * 25
            if d % 3 == 0:
                weight = clamp(weight + rng.gauss(-0.01, 0.2), 65, 80)
                yield ("BodyComposition", day + 43200, {"weight": float(round(weight * 1000))})
            yield ("VO2_Max", day + 43200, {"VO2_max_value": float(round(vo2, 1))})
            yield ("RacePredictions", day + 43200, {
                "time5K": int(base5k), "time10K": int(base5k * 2.09),
                "timeHalfMarathon": int(base5k * 4.65), "timeMarathon": int(base5k * 9.8),
            })
        day += DAY


def main(argv):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--url", default="http://127.0.0.1:18086")
    p.add_argument("--days", type=int, default=365)
    p.add_argument("--bootstrap", action="store_true", help="create admin, database and accounts first")
    p.add_argument("--profile", choices=sorted(PROFILES), default=os.environ.get("DEMO_PROFILE") or "fenix8")
    p.add_argument("--gps-step", type=int, default=10, metavar="SECONDS",
                   help="seconds between activity points (a real watch can record one per second: use 1 to measure sizes)")
    p.add_argument("--batch", type=int, default=5000)
    args = p.parse_args(argv)
    if args.profile not in PROFILES:  # argparse does not check a default
        p.error(f"DEMO_PROFILE must be one of: {', '.join(sorted(PROFILES))}")
    profile = PROFILES[args.profile]
    TAGS["Device"] = {"fenix8": "DemoWatch", "fr235": "DemoWatchOld"}[profile]

    if not ping(args.url):
        print(f"InfluxDB not reachable at {args.url}", file=sys.stderr)
        return 1
    admin_pw = os.environ.get("INFLUXDB_ADMIN_PASSWORD", "")
    write_pw = os.environ.get("INFLUXDB_WRITE_PASSWORD", "")
    read_pw = os.environ.get("INFLUXDB_READ_PASSWORD", "")
    if args.bootstrap:
        bootstrap(args.url, admin_pw, write_pw, read_pw)
        print("bootstrap: database GarminStats, accounts admin, garmin_writer, garmin_reader")

    rng = random.Random(SEED)
    end = int(time.time()) // 60 * 60
    start = end - args.days * DAY
    writer = Influx(args.url, "garmin_writer", write_pw)
    batch, total, t0 = [], 0, time.time()
    for measurement, ts, fields, *tags in generate(rng, start, end, max(1, args.gps_step)):
        if profile == "fr235":
            fields = for_old_watch(measurement, fields)
            if not fields:
                continue
        batch.append(line(measurement, ts, fields, *tags))
        if len(batch) >= args.batch:
            writer.write(batch)
            total += len(batch)
            batch = []
    if batch:
        writer.write(batch)
        total += len(batch)
    print(f"wrote {total} points ({args.days} days of invented data, profile {profile}) in {time.time() - t0:.0f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
