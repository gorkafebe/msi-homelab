"""A small, INVENTED data set with answers known by hand (see test_tools.py).

Time zone of the tests: Europe/Berlin (UTC+1 in February and March 2026,
before the change to summer time on 29 March). "Today" is Wednesday
2026-03-18. Weeks run Monday-Sunday: 02-23, 03-02, 03-09, 03-16.
"""
import calendar
import json

TZ = "Europe/Berlin"
TAGS = "Device=TestWatch,Database_Name=GarminStats"


def ts(utc):
    """'2026-03-03T06:00:00' (UTC) -> epoch seconds."""
    d, t = utc.split("T")
    y, mo, da = map(int, d.split("-"))
    h, mi, s = map(int, t.split(":"))
    return calendar.timegm((y, mo, da, h, mi, s))


def _f(v):
    if isinstance(v, str):
        return '"' + v.replace('"', '\\"') + '"'
    if isinstance(v, int):
        return f"{v}i"
    return repr(float(v))


def point(m, t, fields, tags=""):
    body = ",".join(f"{k}={_f(v)}" for k, v in fields.items() if v is not None)
    return f"{m},{TAGS}{(',' + tags) if tags else ''} {body} {t}"


# id, start (UTC), type, distance m, gain m, elapsed s, moving s, avg HR, max HR
ACTIVITIES = [
    (1006, "2026-02-24T17:00:00", "running", 6000, None, 2100, 2100, None, None),
    (1001, "2026-03-03T06:00:00", "running", 10000, 100, 3600, 3540, 140, 165),
    (1007, "2026-03-04T12:00:00", "walking", 3000, 10, 2400, 2400, 95, 110),
    (1002, "2026-03-07T07:00:00", "trail_running", 20000, 800, 9000, 8400, 145, 172),
    (1003, "2026-03-10T06:00:00", "running", 12000, 50, 4000, 4000, 138, 160),
    # 00:30 on Monday 16 March in Berlin = 23:30 UTC on Sunday 15 March.
    (1005, "2026-03-15T23:30:00", "running", 5000, 20, 1800, 1800, 135, 150),
]
ZONES_1001 = [300, 1200, 1500, 500, 100]          # seconds -> 5, 20, 25, 8.3, 1.7 min
BOUNDS = [100, 120, 140, 155, 170]

MANUAL_LOG = [
    {"type": "rpe", "activity_id": "1001", "rpe": 6},
    {"type": "session", "sport": "climbing", "date": "2026-03-02", "minutes": 90, "rpe": 7},
    {"type": "session", "sport": "climbing", "date": "2026-03-04", "minutes": 90},
    {"type": "session", "sport": "strength", "date": "2026-03-17", "minutes": 45, "rpe": 5},
    # a run the watch did not record: 8 km, +100 m -> km-effort 9.0; sRPE 50 x 4 = 200
    {"type": "session", "sport": "running", "date": "2026-02-26", "distance_km": 8.0,
     "elevation_gain_m": 100, "minutes": 50, "rpe": 4},
]


def lines():
    out = []
    for aid, start, kind, dist, gain, el, mov, avg, mx in ACTIVITIES:
        t = ts(start)
        tags = f"ActivityID={aid},ActivitySelector=x-{kind}"
        f = {"Activity_ID": aid, "activityName": f"Test {kind}", "activityType": kind,
             "distance": float(dist), "elevationGain": None if gain is None else float(gain),
             "elapsedDuration": float(el), "movingDuration": float(mov),
             "averageHR": None if avg is None else float(avg), "maxHR": None if mx is None else float(mx)}
        if aid == 1001:
            for i, (z, b) in enumerate(zip(ZONES_1001, BOUNDS), 1):
                f[f"hrTimeInZone_{i}"] = z
                f[f"hrZoneLowBoundary_{i}"] = b
        out.append(point("ActivitySummary", t, f, tags))
        # the fetcher's end marker
        out.append(point("ActivitySummary", t + el, {"Activity_ID": aid, "activityName": "END",
                                                     "activityType": "No Activity"}, tags))
        if aid == 1001:
            # Heart-rate samples every 5 s: 10 min at 100, 20 at 130, 20 at 150, 10 at 170.
            # With HRmax 200 (floors 100/120/140/160/180): Z1 10, Z2 20, Z3 20, Z4 10, Z5 0 min.
            for sec in range(0, 3600, 5):
                hr = 100 if sec < 600 else 130 if sec < 1800 else 150 if sec < 3000 else 170
                out.append(point("ActivityGPS", t + sec, {"Activity_ID": aid, "HeartRate": float(hr),
                                                          "DurationSeconds": float(sec)}, tags))
            for i in range(10):
                out.append(point("ActivityLap", t + i * 354, {
                    "Index": i + 1, "Distance": 1000.0, "Elapsed_Time": 360.0, "Moving_Duration": 354.0,
                    "Avg_HR": float(130 + i), "Max_HR": float(145 + i), "Ascent": 10.0, "Descent": 10.0,
                    "Avg_Cadence": 85.0}, tags))
    # Resting HR at 23:59 local each day, 1 Feb - 17 Mar; 10 Feb missing;
    # 50 bpm, then 58 bpm on 15-17 March.
    day = ts("2026-02-01T22:59:00")
    for i in range(45):
        t = day + i * 86400
        if i == 9:
            continue
        rhr = 58 if i >= 42 else 50
        out.append(point("DailyStats", t, {"restingHeartRate": rhr, "totalSteps": 8000 + i}))
    for i in range(5):
        out.append(point("HeartRateIntraday", ts("2026-03-17T08:00:00") + i * 60, {"HeartRate": 60.0}))
    return out


def manual_log_text():
    return "".join(json.dumps(e) + "\n" for e in MANUAL_LOG)
