"""Twelve weeks of INVENTED trail-running training, for the model evaluation.

Fixed random seed, no real person behind it. "Today" is Wednesday
2026-03-18, time zone Europe/Berlin. Built in on purpose:
- strength sessions on Tuesdays and Fridays, logged by hand, with RPE;
- runs on Monday, Wednesday, Thursday, Saturday (long, on trails) and Sunday;
- the week of 29 December to 4 January has no data at all (watch at home);
- some days without daily stats, some runs without RPE;
- resting heart rate about 48 bpm, then 56-57 bpm on 15-17 March (a signal);
- Thursday 12 March: same run as usual with a much higher heart rate (the
  "worst" session of last week).
"""
import datetime as dt
import json
import random
import sys
import zoneinfo

sys.path.insert(0, __file__.rsplit("/", 2)[0] + "/tests")
from fixture import point  # noqa: E402  (same line-protocol helper as the tests)

TZ = zoneinfo.ZoneInfo("Europe/Berlin")
TODAY = dt.date(2026, 3, 18)
FIRST_MONDAY = dt.date(2025, 12, 22)
GAP = (dt.date(2025, 12, 29), dt.date(2026, 1, 4))
SEED = 20261201


def _epoch(day, hour, minute=0):
    return int(dt.datetime.combine(day, dt.time(hour, minute), TZ).timestamp())


def generate():
    rng = random.Random(SEED)
    lines, log = [], []
    aid = 2000
    day = FIRST_MONDAY
    while day < TODAY:
        week = (day - FIRST_MONDAY).days // 7
        deload = week % 4 == 3
        scale = (0.75 if deload else 1.0) * (1 + 0.06 * week)
        wd = day.weekday()
        in_gap = GAP[0] <= day <= GAP[1]
        # ---- daily stats, written at 23:59 local
        if not in_gap and (rng.random() > 0.06 or day >= dt.date(2026, 3, 10)):
            rhr = 48 + rng.choice([-1, 0, 0, 1])
            if day >= dt.date(2026, 3, 15):
                rhr = 56 + (day.day % 2)
            lines.append(point("DailyStats", _epoch(day, 23, 59),
                               {"restingHeartRate": rhr, "totalSteps": 7000 + rng.randint(0, 6000)}))
        # ---- sessions
        if not in_gap:
            if wd in (1, 4):
                log.append({"type": "session", "sport": "strength", "date": day.isoformat(),
                            "minutes": 45 + rng.choice([0, 15]), "rpe": rng.choice([5, 6, 6, 7])})
            run = None
            if wd == 0:
                run = ("running", 8 * scale, 60, 6.0, 136, 19)
            elif wd == 2:
                run = ("running", 9 * scale, 80, 5.3, 142, 18)
            elif wd == 3:
                run = ("running", 11 * scale, 350, 5.9, 145, 18)
            elif wd == 5:
                run = ("trail_running", 20 * scale, 900 * scale, 6.8, 140, 9)
            elif wd == 6:
                run = ("running", 9 * scale, 60, 5.8, 135, 10)
            if run:
                kind, km, gain, pace, hr, hour = run
                km = round(km + rng.uniform(-0.5, 0.5), 2)
                gain = round(gain * rng.uniform(0.9, 1.1))
                moving = round(km * pace * 60 * rng.uniform(0.98, 1.02))
                hr = hr + rng.randint(-2, 2) + (16 if day == dt.date(2026, 3, 12) else 0)
                aid += 1
                t = _epoch(day, hour, rng.randint(0, 40))
                tags = f"ActivityID={aid},ActivitySelector=x-{kind}"
                zones = [0.05, 0.45, 0.35, 0.12, 0.03] if hr < 150 else [0.02, 0.15, 0.38, 0.35, 0.10]
                f = {"Activity_ID": aid, "activityName": f"Eval {kind}", "activityType": kind,
                     "distance": float(round(km * 1000)), "elevationGain": float(gain),
                     "elapsedDuration": float(moving + rng.randint(0, 240)), "movingDuration": float(moving),
                     "averageHR": float(hr), "maxHR": float(hr + rng.randint(15, 30))}
                for i, (z, b) in enumerate(zip(zones, [105, 125, 140, 155, 170]), 1):
                    f[f"hrTimeInZone_{i}"] = round(moving * z)
                    f[f"hrZoneLowBoundary_{i}"] = b
                lines.append(point("ActivitySummary", t, f, tags))
                lines.append(point("ActivitySummary", t + int(f["elapsedDuration"]),
                                   {"Activity_ID": aid, "activityName": "END", "activityType": "No Activity"}, tags))
                if rng.random() < 0.85:
                    log.append({"type": "rpe", "activity_id": str(aid),
                                "rpe": 8 if day == dt.date(2026, 3, 12) else rng.choice([4, 5, 6] if kind != "trail_running" else [6, 7])})
        day += dt.timedelta(days=1)
    for i in range(30):
        lines.append(point("HeartRateIntraday", _epoch(dt.date(2026, 3, 17), 9) + 60 * i, {"HeartRate": 60.0}))
    return lines, log


if __name__ == "__main__":
    lines, log = generate()
    print(len(lines), "points,", len(log), "log entries")
    print(json.dumps(log[:3]))
