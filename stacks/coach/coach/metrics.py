"""Pure calculations: no I/O, so every number the agent shows can be tested.

Units in: metres, seconds, metres per second (FIT and Garmin Connect units).
Units out: km, minutes, min/km, metres of climb.
"""
import datetime as dt
import statistics

# Garmin activityType keys. Running: the ones Garmin Connect lists under
# running. Climbing: the keys used by watches with climbing profiles (to
# confirm with real data from such a watch).
RUN_TYPES = frozenset({
    "running", "trail_running", "treadmill_running", "track_running", "indoor_running",
    "street_running", "ultra_run", "virtual_run", "obstacle_run",
})
CLIMB_TYPES = frozenset({
    "indoor_climbing", "bouldering", "rock_climbing", "climbing", "indoor_bouldering",
})

STRENGTH_TYPES = frozenset({"strength_training"})
SPORTS = ("running", "climbing", "strength", "other")

# Signal thresholds (deliberately permissive: few false alarms).
LOAD_RATIO_SIGNAL = 1.5      # last 7 days km-effort / mean week of the 4 before
RHR_RISE_BPM = 7
RHR_DAYS = 3


def sport_of(activity_type):
    """'running', 'climbing', 'strength' or 'other' for a Garmin activityType key."""
    if activity_type in RUN_TYPES:
        return "running"
    if activity_type in CLIMB_TYPES:
        return "climbing"
    if activity_type in STRENGTH_TYPES:
        return "strength"
    return "other"


def km_effort(distance_m, elevation_gain_m):
    """km + D+/100: one km-effort per kilometre and per 100 m of climb.

    A missing climb counts as 0 (and the caller reports it as missing)."""
    if distance_m is None:
        return None
    return round(distance_m / 1000 + (elevation_gain_m or 0) / 100, 2)


def srpe(minutes, rpe):
    """Session RPE load (Foster): minutes × RPE 1–10."""
    if minutes is None or rpe is None:
        return None
    if not 1 <= rpe <= 10:
        raise ValueError("RPE must be between 1 and 10")
    return round(minutes * rpe)


def pace_min_per_km(distance_m, seconds):
    """Pace in decimal minutes per km, or None."""
    if not distance_m or not seconds:
        return None
    return round(seconds / 60 / (distance_m / 1000), 3)


def format_pace(pace):
    """5.5 -> '5:30' (min:s per km)."""
    if pace is None:
        return None
    m, s = divmod(round(pace * 60), 60)
    return f"{m}:{s:02d}"


def week_start(day):
    """The Monday of the week that holds `day` (weeks run Monday–Sunday)."""
    return day - dt.timedelta(days=day.weekday())


def weeks_back(today, n):
    """The n complete-or-current Monday–Sunday weeks ending with today's week,
    oldest first, as (monday, next_monday) pairs."""
    first = week_start(today) - dt.timedelta(weeks=n - 1)
    return [(first + dt.timedelta(weeks=i), first + dt.timedelta(weeks=i + 1)) for i in range(n)]


def ratio_to_mean(value, previous):
    """value / mean(previous), ignoring missing weeks; None without a base."""
    base = [p for p in previous if p is not None]
    if value is None or not base or statistics.fmean(base) == 0:
        return None
    return round(value / statistics.fmean(base), 2)


def efficiency(distance_m, elevation_gain_m, avg_hr, moving_s):
    """Climb-adjusted metres per heartbeat: (distance + 10 × climb) / beats.

    10 m of distance per metre of climb is the same equivalence as km-effort
    (100 m of climb = 1 km). Higher is better. None when a value is missing."""
    if not distance_m or not avg_hr or not moving_s:
        return None
    beats = avg_hr * moving_s / 60
    return round((distance_m + 10 * (elevation_gain_m or 0)) / beats, 4)


def days_since_rest(training_days, today):
    """Days in a row before `today` with at least one training session.

    `training_days` is a set of dates. 0 means yesterday was a rest day."""
    n, d = 0, today - dt.timedelta(days=1)
    while d in training_days:
        n += 1
        d -= dt.timedelta(days=1)
        if n > 60:
            break
    return n


def resting_hr_signal(daily, baseline_days=28, rise_bpm=RHR_RISE_BPM, min_days=RHR_DAYS):
    """Resting-HR warning (permissive thresholds, see above).

    `daily` is a list of (date, bpm or None), oldest first. The baseline is the
    mean of the `baseline_days` before the last `min_days`; the signal fires
    when each of the last `min_days` days is at least `rise_bpm` above it.
    Returns a dict with the numbers, or None when the data are not enough."""
    values = [(d, v) for d, v in daily if v is not None]
    if len(values) < min_days + 7:
        return None
    recent = values[-min_days:]
    # The last min_days days with data must also be consecutive calendar days.
    if (recent[-1][0] - recent[0][0]).days != min_days - 1:
        return None
    base = [v for d, v in values[:-min_days] if (recent[0][0] - d).days <= baseline_days]
    if len(base) < 7:
        return None
    mean = statistics.fmean(base)
    fired = all(v >= mean + rise_bpm for _, v in recent)
    return {"fired": fired, "baseline_bpm": round(mean, 1), "recent_bpm": [v for _, v in recent],
            "rise_bpm": rise_bpm, "days": min_days, "baseline_days_with_data": len(base)}


# ------------------------------------------------- fitness, fatigue, form
FITNESS_DAYS = 42      # CTL time constant (chronic training load)
FATIGUE_DAYS = 7       # ATL time constant (acute training load)


def fitness_fatigue(daily, seed_days=28):
    """Exponentially weighted fitness (CTL) and fatigue (ATL), and form (TSB).

    `daily` is a list of (date, load) for consecutive days, oldest first, with
    0 for a day without training. Each day: X += (load - X) / tau. Both start
    at the mean daily load of the first `seed_days` days instead of 0, to
    soften the start-up bias of exponential averages. Form on a day is the
    previous day's fitness minus the previous day's fatigue (the convention
    of training software). Returns [(date, ctl, atl, tsb)], rounded to 0.1."""
    if not daily:
        return []
    seed = sum(v for _, v in daily[:seed_days]) / min(seed_days, len(daily))
    ctl = atl = seed
    out = []
    for d, load in daily:
        tsb = ctl - atl
        ctl += (load - ctl) / FITNESS_DAYS
        atl += (load - atl) / FATIGUE_DAYS
        out.append((d, round(ctl, 1), round(atl, 1), round(tsb, 1)))
    return out


def clean_text(value, limit=60):
    """Free text from the data (e.g. an activity's name, typed in Garmin
    Connect): control characters removed, spaces collapsed, length capped.
    It reaches the model only as data."""
    if value is None:
        return None
    s = "".join(ch if ch.isprintable() else " " for ch in str(value))
    s = " ".join(s.split())
    return s if len(s) <= limit else s[:limit - 1] + "…"
