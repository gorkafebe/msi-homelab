"""The agent's read-only tools: fixed queries with validated parameters.

The model never writes InfluxQL. Each tool builds its statement from a
template; dates are parsed with datetime and ids must be digits, so nothing
the model sends can change a query's shape. Every tool returns plain data
plus a `missing` list naming what was not there, so the text can say so
instead of guessing.
"""
import datetime as dt
import json
import os
import statistics
import zoneinfo

from . import metrics
from .influx import QueryError

MAX_DAYS = 400            # longest range a tool accepts
MAX_ACTIVITIES = 300
MAX_WEEKS = 26

DAILY_METRICS = {         # tool name -> DailyStats field
    "resting_hr": "restingHeartRate",
    "steps": "totalSteps",
    "min_hr": "minHeartRate",
    "max_hr": "maxHeartRate",
    "active_kcal": "activeKilocalories",
    "vigorous_minutes": "vigorousIntensityMinutes",
}

SUMMARY_FIELDS = ("Activity_ID", "activityType", "activityName", "distance", "elapsedDuration",
                  "movingDuration", "elevationGain", "elevationLoss", "averageHR", "maxHR",
                  "averageSpeed", "activityTrainingLoad", "aerobicTrainingEffect",
                  "anaerobicTrainingEffect")


class ToolError(ValueError):
    """Bad arguments from the caller (shown to the model so it can fix them)."""


def _date(value, name):
    try:
        return dt.date.fromisoformat(str(value))
    except ValueError:
        raise ToolError(f"{name} must be a date YYYY-MM-DD, got {value!r}") from None


def _activity_id(value):
    s = str(value)
    if not s.isdigit() or len(s) > 20:
        raise ToolError(f"activity_id must be digits, got {value!r}")
    return s


def _is_end_marker(row):
    return row.get("activityName") == "END" and row.get("activityType") == "No Activity"


def _q(s):
    return "'" + s.replace("\\", "\\\\").replace("'", "\\'") + "'"


class Tools:
    def __init__(self, reader, tz="UTC", manual_log=None, today=None, hr_max=None,
                 zone_floors_pct=(50, 60, 70, 80, 90), plans_dir=None):
        """reader: coach.influx.InfluxReader. tz: the athlete's time zone (days
        and weeks are local). manual_log: path of the JSON-lines log written
        by homelab-log (RPE and sessions the watch did not record).
        today: fixed date for tests."""
        self.r = reader
        self.tz = zoneinfo.ZoneInfo(tz)
        self.manual_log = manual_log
        self.plans_dir = plans_dir          # saved weekly plans (<monday>.json), for compliance
        self._today = today
        # With hr_max (the athlete's profile), heart-rate zones are computed from
        # the activity's own samples with these limits, not taken from Garmin.
        self.hr_max = hr_max
        self.zone_floors = [round(hr_max * p / 100) for p in zone_floors_pct] if hr_max else None

    # ------------------------------------------------------------ helpers
    def today(self):
        return self._today or dt.datetime.now(self.tz).date()

    def _range(self, start, end):
        a, b = _date(start, "start"), _date(end, "end")
        if b < a:
            raise ToolError("end is before start")
        if (b - a).days > MAX_DAYS:
            raise ToolError(f"range longer than {MAX_DAYS} days")
        return a, b

    def _utc(self, day):
        """Local midnight of `day`, as an InfluxQL RFC3339 UTC literal."""
        t = dt.datetime.combine(day, dt.time(), self.tz).astimezone(dt.timezone.utc)
        return _q(t.strftime("%Y-%m-%dT%H:%M:%SZ"))

    def _local(self, epoch):
        return dt.datetime.fromtimestamp(epoch, self.tz)

    def _manual(self):
        if not self.manual_log:
            return []
        try:
            with open(self.manual_log, encoding="utf-8") as f:
                return [json.loads(line) for line in f if line.strip()]
        except FileNotFoundError:
            return []

    def _rpe_for(self, activity_id):
        rpe = None
        for e in self._manual():
            if e.get("type") == "rpe" and str(e.get("activity_id")) == activity_id:
                rpe = e.get("rpe")      # the latest entry wins
        return rpe

    def _activities(self, a, b):
        cols = ", ".join(f'"{c}"' for c in SUMMARY_FIELDS)
        rows = self.r.query(
            f'SELECT {cols} FROM "ActivitySummary" WHERE time >= {self._utc(a)} '
            f'AND time < {self._utc(b + dt.timedelta(days=1))} '
            f'LIMIT {2 * MAX_ACTIVITIES + 2}').get("ActivitySummary", [])
        # The fetcher writes a second point per activity at its end, named
        # "END" with type "No Activity". Filtered here, not in InfluxQL: a
        # condition on a field drops the rows where that field is empty.
        rows = [r for r in rows if not _is_end_marker(r)]
        if len(rows) > MAX_ACTIVITIES:
            raise ToolError(f"more than {MAX_ACTIVITIES} activities; ask for a shorter range")
        out = []
        for r in rows:
            start = self._local(r["time"])
            moving = r.get("movingDuration") or r.get("elapsedDuration")
            aid = str(r.get("Activity_ID") or r.get("ActivityID"))
            item = {
                "id": aid,
                "date": start.date().isoformat(),
                "start_local": start.strftime("%Y-%m-%d %H:%M"),
                "weekday": start.strftime("%A"),
                "sport": metrics.sport_of(r.get("activityType")),
                "garmin_type": r.get("activityType"),
                "name": metrics.clean_text(r.get("activityName")),
                "distance_km": round(r["distance"] / 1000, 2) if r.get("distance") is not None else None,
                "duration_min": round(r["elapsedDuration"] / 60, 1) if r.get("elapsedDuration") else None,
                "moving_min": round(moving / 60, 1) if moving else None,
                "elevation_gain_m": round(r["elevationGain"]) if r.get("elevationGain") is not None else None,
                "avg_hr": r.get("averageHR"),
                "max_hr": r.get("maxHR"),
                "pace_min_km": metrics.format_pace(metrics.pace_min_per_km(r.get("distance"), moving)),
                "km_effort": metrics.km_effort(r.get("distance"), r.get("elevationGain")),
                "garmin_training_load": r.get("activityTrainingLoad"),
            }
            rpe = self._rpe_for(aid)
            item["rpe"] = rpe
            item["srpe"] = metrics.srpe(item["duration_min"], rpe)
            item["efficiency"] = metrics.efficiency(r.get("distance"), r.get("elevationGain"),
                                                    r.get("averageHR"), moving)
            needed = ("distance_km", "elevation_gain_m", "avg_hr", "rpe") if item["sport"] == "running" \
                else ("rpe",) if item["sport"] != "other" else ()
            item["missing"] = [k for k in needed if item[k] is None]
            out.append(item)
        return out

    def _manual_items(self, a, b):
        """Sessions logged by hand (homelab-log), shaped like watch activities."""
        out = []
        for e in self._manual():
            if e.get("type") != "session":
                continue
            day = dt.date.fromisoformat(e["date"])
            if not a <= day <= b:
                continue
            logged, km, gain, minutes = e.get("sport"), e.get("distance_km"), e.get("elevation_gain_m"), e.get("minutes")
            sport = logged if logged in metrics.SPORTS else "other"
            running = sport == "running"
            out.append({
                "id": None, "source": "manual log", "date": e["date"], "start_local": None,
                "weekday": day.strftime("%A"), "sport": sport, "garmin_type": None if logged == sport else logged,
                "distance_km": km, "duration_min": minutes, "moving_min": minutes,
                "elevation_gain_m": gain, "avg_hr": None, "max_hr": None,
                "pace_min_km": metrics.format_pace(metrics.pace_min_per_km(km * 1000, minutes * 60))
                if running and km and minutes else None,
                "km_effort": metrics.km_effort(km * 1000, gain) if running and km else None,
                "garmin_training_load": None, "rpe": e.get("rpe"), "srpe": metrics.srpe(minutes, e.get("rpe")),
                "efficiency": None, "missing": [] if e.get("rpe") else ["rpe"],
            })
        return out

    def _all(self, a, b):
        """Watch activities and hand-logged sessions, in time order."""
        return sorted(self._activities(a, b) + self._manual_items(a, b),
                      key=lambda x: x.get("start_local") or x["date"] + " 99:99")

    # ------------------------------------------------------------ tools
    def list_activities(self, start, end, sport="any"):
        """Activities between two local dates (inclusive)."""
        if sport != "any" and sport not in metrics.SPORTS:
            raise ToolError("sport must be any, " + ", ".join(metrics.SPORTS))
        a, b = self._range(start, end)
        # Fewer fields per activity than _activities keeps internally: a month
        # of runs must stay short for the model (activity_detail has the rest).
        lean = ("id", "date", "start_local", "weekday", "sport", "garmin_type", "distance_km", "duration_min",
                "elevation_gain_m", "avg_hr", "pace_min_km", "km_effort", "rpe", "srpe", "missing")
        # Watch activities and sessions logged by hand (climbing, strength, runs).
        acts = [dict({k: x[k] for k in lean}, **({"source": x["source"]} if x.get("source") else {}))
                for x in self._all(a, b) if sport == "any" or x["sport"] == sport]
        totals = {}
        for sp in sorted({x["sport"] for x in acts}):
            xs = [x for x in acts if x["sport"] == sp]
            longest = max((x for x in xs if x.get("distance_km")), key=lambda x: x["distance_km"], default=None)
            longest_t = max((x for x in xs if x.get("duration_min")), key=lambda x: x["duration_min"], default=None)
            totals[sp] = {"count": len(xs),
                          "longest_by_distance": {k: longest[k] for k in ("date", "distance_km", "duration_min")}
                          if longest else None,
                          "longest_by_time": {k: longest_t[k] for k in ("date", "distance_km", "duration_min")}
                          if longest_t else None,
                          "distance_km": round(sum(x["distance_km"] or 0 for x in xs), 1),
                          "elevation_gain_m": sum(x["elevation_gain_m"] or 0 for x in xs),
                          "hours": round(sum(x["duration_min"] or 0 for x in xs) / 60, 2),
                          "km_effort": round(sum(x["km_effort"] or 0 for x in xs), 1) if sp == "running" else None}
        return {"start": a.isoformat(), "end": b.isoformat(), "sport": sport,
                "count": len(acts), "totals_by_sport": totals, "activities": acts}

    def activity_detail(self, activity_id):
        """One activity: summary, time in Garmin's zones, laps, training effect."""
        aid = _activity_id(activity_id)
        res = [r for r in self.r.query(f'SELECT * FROM "ActivitySummary" WHERE "ActivityID" = {_q(aid)} '
                                      'LIMIT 4').get("ActivitySummary", []) if not _is_end_marker(r)]
        if not res:
            raise ToolError(f"no activity with id {aid}")
        s = res[0]
        day = self._local(s["time"]).date()
        summary = next(x for x in self._activities(day, day) if x["id"] == aid)
        missing = list(summary["missing"])
        if self.zone_floors:
            zones, zone_source = self._zones_from_samples(aid, s), "own HRmax estimate, from the samples"
        else:
            zones, zone_source = [], "Garmin"
            for i in range(1, 6):
                secs, low = s.get(f"hrTimeInZone_{i}"), s.get(f"hrZoneLowBoundary_{i}")
                nxt = s.get(f"hrZoneLowBoundary_{i + 1}")
                zones.append({"zone": i, "from_bpm": low, "to_bpm": nxt - 1 if nxt else None,
                              "minutes": round(secs / 60, 1) if secs is not None else None})
        if all(z["minutes"] is None for z in zones):
            missing.append("heart_rate_zones")
        laps = self.r.query(
            'SELECT "Index", "Distance", "Elapsed_Time", "Moving_Duration", "Avg_HR", "Max_HR", '
            f'"Ascent", "Descent", "Avg_Cadence" FROM "ActivityLap" WHERE "ActivityID" = {_q(aid)} '
            'LIMIT 500').get("ActivityLap", [])
        lap_list = [{
            "lap": int(x["Index"]) if x.get("Index") is not None else n + 1,
            "distance_km": round(x["Distance"] / 1000, 2) if x.get("Distance") is not None else None,
            "time_min": round(x["Elapsed_Time"] / 60, 2) if x.get("Elapsed_Time") else None,
            "pace_min_km": metrics.format_pace(metrics.pace_min_per_km(
                x.get("Distance"), x.get("Moving_Duration") or x.get("Elapsed_Time"))),
            "avg_hr": x.get("Avg_HR"), "max_hr": x.get("Max_HR"),
            "ascent_m": x.get("Ascent"), "descent_m": x.get("Descent"),
            "cadence_spm": x["Avg_Cadence"] * 2 if x.get("Avg_Cadence") and summary["sport"] == "running" else x.get("Avg_Cadence"),
        } for n, x in enumerate(sorted(laps, key=lambda x: x.get("Index") or 0))]
        if not lap_list:
            missing.append("laps")
        return {"summary": summary, "zones": zones, "zone_source": zone_source, "laps": lap_list,
                "aerobic_training_effect": s.get("aerobicTrainingEffect"),
                "anaerobic_training_effect": s.get("anaerobicTrainingEffect"),
                "missing": sorted(set(missing))}

    def _zones_from_samples(self, aid, s):
        """Minutes in each zone from the activity's heart-rate samples, in
        10-second buckets (a 4-hour run stays under the row cap); buckets
        without a sample are not counted. Below Z1's floor counts as Z1."""
        start = s["time"]
        end = start + int(s.get("elapsedDuration") or 0) + 60
        rows = self.r.query(
            f'SELECT mean("HeartRate") AS hr FROM "ActivityGPS" WHERE "ActivityID" = {_q(aid)} '
            f'AND time >= {start}s AND time <= {end}s GROUP BY time(10s) fill(none)').get("ActivityGPS", [])
        counts = [0] * 5
        for r in rows:
            hr = r.get("hr")
            if hr is None:
                continue
            z = sum(1 for f in self.zone_floors[1:] if hr >= f)        # 0..4
            counts[z] += 1
        if not any(counts):
            return [{"zone": i + 1, "from_bpm": self.zone_floors[i], "minutes": None} for i in range(5)]
        return [{"zone": i + 1, "from_bpm": self.zone_floors[i],
                 "to_bpm": self.zone_floors[i + 1] - 1 if i < 4 else None, "minutes": round(c * 10 / 60, 1)}
                for i, c in enumerate(counts)]

    def daily_summary(self, metric, start, end):
        """One daily value per local day; days without data are listed."""
        if metric not in DAILY_METRICS:
            raise ToolError("metric must be one of: " + ", ".join(DAILY_METRICS))
        a, b = self._range(start, end)
        field = DAILY_METRICS[metric]
        rows = self.r.query(
            f'SELECT "{field}" FROM "DailyStats" WHERE time >= {self._utc(a)} '
            f'AND time < {self._utc(b + dt.timedelta(days=1))} LIMIT {MAX_DAYS + 50}').get("DailyStats", [])
        by_day = {}
        for r in rows:
            if r.get(field) is not None:
                by_day[self._local(r["time"]).date()] = r[field]
        days = [a + dt.timedelta(days=i) for i in range((b - a).days + 1)]
        values = [{"date": d.isoformat(), "value": by_day.get(d)} for d in days]
        present = [v["value"] for v in values if v["value"] is not None]
        return {"metric": metric, "start": a.isoformat(), "end": b.isoformat(), "values": values,
                "days_with_data": len(present), "days_missing": len(days) - len(present),
                "mean": round(sum(present) / len(present), 1) if present else None}

    def weekly_load(self, weeks=4, end=None):
        """Monday–Sunday weeks ending with the week of `end` (default today)."""
        try:
            n = int(weeks)
        except (TypeError, ValueError):
            raise ToolError("weeks must be an integer") from None
        if not 1 <= n <= MAX_WEEKS:
            raise ToolError(f"weeks must be between 1 and {MAX_WEEKS}")
        last = _date(end, "end") if end else self.today()
        spans = metrics.weeks_back(last, n)
        acts = self._all(spans[0][0], spans[-1][1] - dt.timedelta(days=1))
        out = []
        for mon, nxt in spans:
            def inside(d):
                return mon <= dt.date.fromisoformat(d) < nxt
            wk = [x for x in acts if inside(x["date"])]
            runs = [x for x in wk if x["sport"] == "running"]
            climbs = [x for x in wk if x["sport"] == "climbing"]
            strength = [x for x in wk if x["sport"] == "strength"]
            srpe_items = [x["srpe"] for x in wk if x["srpe"] is not None]
            out.append({
                "week": mon.isoformat(), "partial": nxt > last + dt.timedelta(days=1),
                "runs": len(runs),
                "run_km": round(sum(x["distance_km"] or 0 for x in runs), 1),
                "run_elevation_gain_m": sum(x["elevation_gain_m"] or 0 for x in runs),
                "km_effort": round(sum(x["km_effort"] or 0 for x in runs), 1),
                "run_hours": round(sum(x["duration_min"] or 0 for x in runs) / 60, 2),
                "climbing_sessions": len(climbs),
                "strength_sessions": len(strength),
                "runs_logged_by_hand": sum(1 for x in runs if x.get("source")),
                "srpe": sum(srpe_items) if srpe_items else None,
                "runs_without_rpe": sum(1 for x in runs if x["rpe"] is None),
                "runs_without_elevation": sum(1 for x in runs if x["elevation_gain_m"] is None and not x.get("source")),
            })
        return {"weeks": out}

    def run_efficiency(self, start, end):
        """Each run's efficiency against the athlete's own baseline.

        Efficiency: climb-adjusted metres per heartbeat (metrics.efficiency).
        Baseline: median of the runs in the 8 weeks before `start` that look
        alike: moving time between half and twice this run's, and climb per km
        within ±50 % (at least ±10 m/km), so hill runs are compared with hill
        runs. Fewer than 3 such runs: all runs of those 8 weeks, and the result
        says so. Worst first."""
        a, b = self._range(start, end)
        runs = [x for x in self._activities(a, b) if x["sport"] == "running"]
        past = [x for x in self._activities(a - dt.timedelta(weeks=8), a - dt.timedelta(days=1))
                if x["sport"] == "running" and x["efficiency"] is not None]
        out, skipped = [], []
        for x in runs:
            if x["efficiency"] is None:
                skipped.append({"id": x["id"], "date": x["date"], "missing": x["missing"]})
                continue
            def climb_per_km(a):
                return (a["elevation_gain_m"] or 0) / a["distance_km"] if a["distance_km"] else 0
            cx = climb_per_km(x)
            similar = [p["efficiency"] for p in past if p["moving_min"] and x["moving_min"]
                       and 0.5 <= p["moving_min"] / x["moving_min"] <= 2
                       and abs(climb_per_km(p) - cx) <= max(10, 0.5 * cx)]
            basis = "similar duration and climb per km"
            if len(similar) < 3:
                similar, basis = [p["efficiency"] for p in past], "all runs (fewer than 3 similar)"
            base = round(statistics.median(similar), 4) if similar else None
            out.append({"id": x["id"], "date": x["date"], "distance_km": x["distance_km"],
                        "elevation_gain_m": x["elevation_gain_m"], "avg_hr": x["avg_hr"],
                        "pace_min_km": x["pace_min_km"], "efficiency": x["efficiency"],
                        "baseline": base, "baseline_runs": len(similar), "baseline_basis": basis,
                        "vs_baseline_pct": round((x["efficiency"] / base - 1) * 100, 1) if base else None})
        out.sort(key=lambda r: (r["vs_baseline_pct"] is None, r["vs_baseline_pct"]))
        return {"start": a.isoformat(), "end": b.isoformat(),
                "definition": "climb-adjusted metres per heartbeat vs the median of the previous 8 weeks; "
                              "negative = worse than usual",
                "runs_worst_first": out, "runs_without_data": skipped,
                "plan_compliance": self._compliance_of_week(a)}

    def _compliance_of_week(self, day):
        mon = day - dt.timedelta(days=day.weekday())
        c = self.plan_compliance(mon.isoformat())
        if c.get("missing"):
            return "not available: no saved plan for that week"
        return {k: c[k] for k in ("planned_km", "done_km", "km_share", "missed")} | {
            "not_done": [r for r in c["sessions"] if r["status"] != "done"]}

    def readiness(self, date=None):
        """Facts for 'am I tired?': resting-HR trend and recent load (no advice)."""
        day = _date(date, "date") if date else self.today()
        rhr = self.daily_summary("resting_hr", (day - dt.timedelta(days=34)).isoformat(), day.isoformat())
        signal = metrics.resting_hr_signal(
            [(dt.date.fromisoformat(v["date"]), v["value"]) for v in rhr["values"]])
        acts = self._all(day - dt.timedelta(days=34), day)

        def window(lo, hi):           # [lo, hi) in days before `day`
            d0, d1 = day - dt.timedelta(days=hi - 1), day - dt.timedelta(days=lo - 1)
            inside = [x for x in acts if d0 <= dt.date.fromisoformat(x["date"]) < d1]
            srpes = [x["srpe"] for x in inside if x["srpe"] is not None]
            return (round(sum(x["km_effort"] or 0 for x in inside if x["sport"] == "running"), 1),
                    sum(srpes) if srpes else None)
        ke7, srpe7 = window(0, 7)          # the 7 days ending today
        ke28, srpe28 = window(7, 35)       # the 28 days before those
        ratio = round(ke7 / (ke28 / 4), 2) if ke28 else None
        training = {dt.date.fromisoformat(x["date"]) for x in acts if x["sport"] != "other"}
        missing = []
        if signal is None:
            missing.append("resting_hr (not enough days to compare)")
        if not ke28:
            missing.append("running history of the previous 4 weeks")
        lm = self.load_model(day.isoformat())
        if not lm["reliable"]:
            missing.append("recent watch data")
        return {"date": day.isoformat(),
                "form": {"km_effort": lm["km_effort"], "srpe": lm["srpe"],
                         "days_since_watch_data": lm["days_since_watch_data"], "reliable": lm["reliable"]},
                "resting_hr": {"last_7_days": [v["value"] for v in rhr["values"][-7:]],
                               "signal": signal, "threshold": f"+{metrics.RHR_RISE_BPM} bpm for {metrics.RHR_DAYS} days"},
                "load": {"km_effort_last_7_days": ke7, "km_effort_weekly_mean_previous_4_weeks": round(ke28 / 4, 1),
                         "ratio": ratio, "change_pct": round((ratio - 1) * 100) if ratio is not None else None,
                         "signal": ratio is not None and ratio > metrics.LOAD_RATIO_SIGNAL,
                         "threshold": f"ratio > {metrics.LOAD_RATIO_SIGNAL}",
                         "srpe_last_7_days": srpe7, "srpe_weekly_mean_previous_4_weeks": round(srpe28 / 4) if srpe28 else None},
                "consecutive_training_days_before_today": metrics.days_since_rest(training, day),
                "missing": missing}

    def _last_watch_day(self):
        """Local date of the newest point the watch sent (daily stats or activity)."""
        last = None
        for m, field in (("DailyStats", "restingHeartRate"), ("ActivitySummary", "Activity_ID")):
            rows = self.r.query(f'SELECT last("{field}") FROM "{m}"').get(m, [])
            if rows:
                d = self._local(rows[0]["time"]).date()
                last = d if last is None or d > last else last
        return last

    def load_model(self, date=None):
        """Fitness (42-day), fatigue (7-day) and form, for km-effort and sRPE.

        Days without data count as rest; when the watch has not sent anything
        for 7 days or more, the result says it is not reliable."""
        day = _date(date, "date") if date else self.today()
        start = day - dt.timedelta(days=119)
        acts = self._all(start, day)
        loads = {"km_effort": {}, "srpe": {}}
        for x in acts:
            d = dt.date.fromisoformat(x["date"])
            if x["sport"] == "running" and x.get("km_effort"):
                loads["km_effort"][d] = loads["km_effort"].get(d, 0) + x["km_effort"]
            if x.get("srpe"):
                loads["srpe"][d] = loads["srpe"].get(d, 0) + x["srpe"]
        days = [start + dt.timedelta(days=i) for i in range(120)]
        out = {"date": day.isoformat(), "method": "exponential averages: fitness 42 days, fatigue 7 days; "
                                                  "form = yesterday's fitness - yesterday's fatigue"}
        for key, per_day in loads.items():
            series = metrics.fitness_fatigue([(d, per_day.get(d, 0)) for d in days])
            _, ctl, atl, tsb = series[-1]
            _, ctl7, _, _ = series[-8]
            out[key] = {"fitness": ctl, "fatigue": atl, "form": tsb, "fitness_7_days_ago": ctl7,
                        "days_with_load": len(per_day)}
        last = self._last_watch_day()
        stale = None if last is None else (day - last).days
        out["days_since_watch_data"] = stale
        out["reliable"] = stale is not None and stale < 7
        out["missing"] = [] if out["reliable"] else ["recent watch data (days without data count as rest)"]
        return out

    def plan_compliance(self, monday):
        """Planned against done for the week of a saved plan, session by session."""
        mon = _date(monday, "monday")
        if mon.weekday() != 0:
            raise ToolError("monday must be a Monday")
        path = os.path.join(self.plans_dir or "", mon.isoformat() + ".json")
        if not self.plans_dir or not os.path.isfile(path):
            return {"monday": mon.isoformat(), "missing": ["plan of that week"]}
        with open(path, encoding="utf-8") as f:
            plan = json.load(f)
        done = [x for x in self._all(mon - dt.timedelta(days=1), mon + dt.timedelta(days=7))
                if x["sport"] == "running"]
        used, rows = set(), []
        for d in plan["days"]:
            for sess in d["sessions"]:
                if sess.get("type") != "run":
                    continue
                pd = dt.date.fromisoformat(d["date"])
                match = None
                for off in (0, -1, 1):                       # the planned day, then the day before/after
                    for j, x in enumerate(done):
                        if j not in used and dt.date.fromisoformat(x["date"]) == pd + dt.timedelta(days=off):
                            match = (j, x)
                            break
                    if match:
                        break
                row = {"date": d["date"], "planned": sess.get("title"), "planned_km": sess.get("km")}
                if match:
                    used.add(match[0])
                    x = match[1]
                    share = round(x["distance_km"] / sess["km"], 2) if sess.get("km") and x.get("distance_km") else None
                    row.update(done_date=x["date"], done_km=x.get("distance_km"), share=share,
                               status="done" if share is None or share >= 0.7 else "partial")
                else:
                    row["status"] = "missed"
                rows.append(row)
        planned_km = round(sum(r["planned_km"] or 0 for r in rows), 1)
        done_km = round(sum(r.get("done_km") or 0 for r in rows), 1)
        extra = [{"date": x["date"], "km": x.get("distance_km")} for j, x in enumerate(done)
                 if j not in used and mon <= dt.date.fromisoformat(x["date"]) < mon + dt.timedelta(days=7)]
        return {"monday": mon.isoformat(), "sessions": rows, "planned_km": planned_km, "done_km": done_km,
                "km_share": round(done_km / planned_km, 2) if planned_km else None,
                "missed": sum(1 for r in rows if r["status"] == "missed"),
                "extra_runs": extra, "missing": []}

    def compare_periods(self, a_start, a_end, b_start, b_end):
        """Running totals for two date ranges, and B relative to A."""
        def totals(s, e):
            a, b = self._range(s, e)
            runs = [x for x in self._all(a, b) if x["sport"] == "running"]
            return {"start": a.isoformat(), "end": b.isoformat(), "runs": len(runs),
                    "run_km": round(sum(x["distance_km"] or 0 for x in runs), 1),
                    "run_elevation_gain_m": sum(x["elevation_gain_m"] or 0 for x in runs),
                    "km_effort": round(sum(x["km_effort"] or 0 for x in runs), 1),
                    "run_hours": round(sum(x["duration_min"] or 0 for x in runs) / 60, 2)}
        pa, pb = totals(a_start, a_end), totals(b_start, b_end)
        keys = ("runs", "run_km", "run_elevation_gain_m", "km_effort", "run_hours")
        rel = {k: (round(pb[k] / pa[k], 2) if pa[k] else None) for k in keys}
        pct = {k: (round((pb[k] / pa[k] - 1) * 100, 1) if pa[k] else None) for k in keys}
        return {"a": pa, "b": pb, "b_over_a": rel,
                "b_change_vs_a_pct": pct}

    def data_coverage(self, start, end):
        """Which measurements have data on how many days, and when the last point is."""
        a, b = self._range(start, end)
        total = (b - a).days + 1
        out = {}
        for m, field in (("DailyStats", "restingHeartRate"), ("HeartRateIntraday", "HeartRate"),
                         ("ActivitySummary", "Activity_ID"), ("ActivityLap", "Distance"),
                         ("BodyComposition", "weight"), ("VO2_Max", "VO2_max_value")):
            rows = self.r.query(
                f'SELECT count("{field}") FROM "{m}" WHERE time >= {self._utc(a)} '
                f'AND time < {self._utc(b + dt.timedelta(days=1))} GROUP BY time(1d) '
                f'LIMIT {MAX_DAYS + 50} tz({_q(self.tz.key)})').get(m, [])
            days = sum(1 for r in rows if r.get("count"))
            last = self.r.query(f'SELECT last("{field}") FROM "{m}"').get(m, [])
            out[m] = {"days_with_data": days, "days_in_range": total,
                      "last_point": self._local(last[0]["time"]).strftime("%Y-%m-%d %H:%M") if last else None}
        return {"start": a.isoformat(), "end": b.isoformat(), "measurements": out,
                "not_collected": ["sleep", "hrv"]}


# JSON schemas for the model (OpenAI-compatible "tools"); descriptions in English.
SCHEMAS = [
    {"type": "function", "function": {"name": "list_activities",
     "description": "List activities between two local dates (inclusive), from the watch and from the manual log (climbing, strength), with totals per sport (count, km, climb, hours, km-effort, the longest by distance and by time) and, for each, distance, climb, pace, heart rate, km-effort, RPE. Use the totals for 'how many km' or 'how many sessions'.",
     "parameters": {"type": "object", "properties": {
         "start": {"type": "string", "description": "YYYY-MM-DD"},
         "end": {"type": "string", "description": "YYYY-MM-DD"},
         "sport": {"type": "string", "enum": ["any", *metrics.SPORTS]}},
         "required": ["start", "end"]}}},
    {"type": "function", "function": {"name": "activity_detail",
     "description": "One activity in detail: summary, minutes in each heart-rate zone, laps.",
     "parameters": {"type": "object", "properties": {"activity_id": {"type": "string"}},
                    "required": ["activity_id"]}}},
    {"type": "function", "function": {"name": "daily_summary",
     "description": "One value per day for a daily metric, with the days that have no data.",
     "parameters": {"type": "object", "properties": {
         "metric": {"type": "string", "enum": sorted(DAILY_METRICS)},
         "start": {"type": "string"}, "end": {"type": "string"}},
         "required": ["metric", "start", "end"]}}},
    {"type": "function", "function": {"name": "weekly_load",
     "description": "Running km, climb, km-effort, hours, climbing and strength sessions and sRPE per Monday-Sunday week.",
     "parameters": {"type": "object", "properties": {
         "weeks": {"type": "integer", "minimum": 1, "maximum": MAX_WEEKS},
         "end": {"type": "string", "description": "YYYY-MM-DD; default today"}},
         "required": ["weeks"]}}},
    {"type": "function", "function": {"name": "run_efficiency",
     "description": "Runs in a date range ranked from worst to best by efficiency (heart rate for the climb-adjusted distance) against the athlete's own previous 8 weeks. Use it for 'which session went worst/best'.",
     "parameters": {"type": "object", "properties": {"start": {"type": "string"}, "end": {"type": "string"}},
                    "required": ["start", "end"]}}},
    {"type": "function", "function": {"name": "readiness",
     "description": "Facts for questions about tiredness: resting heart rate of the last days against its baseline, load of the last 7 days against the previous 4 weeks, consecutive training days.",
     "parameters": {"type": "object", "properties": {"date": {"type": "string", "description": "YYYY-MM-DD; default today"}}}}},
    {"type": "function", "function": {"name": "load_model",
     "description": "Fitness, fatigue and form (exponential averages of daily load: 42 and 7 days) for km-effort and session RPE, and whether recent data are reliable. Use it for 'how is my form', 'am I fresher or more tired than usual'.",
     "parameters": {"type": "object", "properties": {"date": {"type": "string", "description": "YYYY-MM-DD; default today"}}}}},
    {"type": "function", "function": {"name": "plan_compliance",
     "description": "Planned against done for one week of a saved plan, session by session (done, partial, missed, extra runs). Use it for 'how did last week go', 'what did I miss'.",
     "parameters": {"type": "object", "properties": {"monday": {"type": "string", "description": "YYYY-MM-DD, a Monday"}},
                    "required": ["monday"]}}},
    {"type": "function", "function": {"name": "compare_periods",
     "description": "Running totals of two date ranges, B/A ratios and the % change of B against A (negative = B is less).",
     "parameters": {"type": "object", "properties": {
         "a_start": {"type": "string"}, "a_end": {"type": "string"},
         "b_start": {"type": "string"}, "b_end": {"type": "string"}},
         "required": ["a_start", "a_end", "b_start", "b_end"]}}},
    {"type": "function", "function": {"name": "data_coverage",
     "description": "How many days of each kind of data exist in a range, and the last data point. Use it before saying data are missing.",
     "parameters": {"type": "object", "properties": {"start": {"type": "string"}, "end": {"type": "string"}},
                    "required": ["start", "end"]}}},
]


def call(tools, name, arguments):
    """Dispatch a model tool call; errors come back as data, not exceptions."""
    if name not in {s["function"]["name"] for s in SCHEMAS}:
        return {"error": f"unknown tool {name}"}
    try:
        args = json.loads(arguments) if isinstance(arguments, str) else dict(arguments or {})
        return getattr(tools, name)(**args)
    except (ToolError, QueryError, TypeError, json.JSONDecodeError) as e:
        return {"error": str(e)}
