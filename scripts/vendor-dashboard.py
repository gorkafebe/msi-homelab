#!/usr/bin/env python3
"""Generate the local Garmin dashboard from the vendored upstream copy.

    python3 scripts/vendor-dashboard.py          # write stacks/garmin/dashboards/garmin-stats.json
    python3 scripts/vendor-dashboard.py --check  # exit 1 if the committed file is out of date (CI)

Input:  stacks/garmin/vendor/garmin-grafana/Garmin-Grafana-Dashboard.json
        (unchanged copy of garmin-grafana at a pinned commit, BSD-3-Clause)
Output: stacks/garmin/dashboards/garmin-stats.json

Changes, each one listed in THIRD_PARTY_NOTICES.md:
  1. Every datasource reference ${DS_GARMIN_STATS} -> the provisioned InfluxDB
     datasource uid (202 occurrences: 58 on panels, 144 on queries; any other count stops
     the script, so an upstream change cannot slip through silently).
  2. The export-only blocks __inputs and __requires are removed (they ask the
     importer to choose a datasource and list the heatmap plugin).
  3. The three geomap panels are removed: their base maps are tiles fetched by
     the browser from an external map service.
  4. The "Support Me!" text panel is removed: it loads an image from an
     external site. The author is credited in README.md and the notices.
  5. The two marcusolsson-hourly-heatmap-panel panels (a plugin that would
     have to be downloaded) become Grafana's built-in heatmap panel.
  6. Fixed uid, title and tags so provisioning is stable; id and version reset.
  7. New "Watch" variable: every query on fetcher data filters by the Device
     tag (default: all watches).
  8. New panels for data the fetcher already stores and upstream does not show:
     data freshness, training and recovery, a route without a map, running form
     and power, strength sets, floors.
  9. "Weight" and "Battery Level" move to a collapsed row at the end: the watch
     alone does not produce them.

The output is deterministic: same input, same bytes (sorted keys are NOT used,
so the file stays diff-friendly against upstream).
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "stacks/garmin/vendor/garmin-grafana/Garmin-Grafana-Dashboard.json"
DST = ROOT / "stacks/garmin/dashboards/garmin-stats.json"

DS_PLACEHOLDER = "${DS_GARMIN_STATS}"
DS_UID = "garmin-influxdb"
EXPECTED_DS_REFS = 202  # 58 panel-level + 144 query-level references
REMOVED_GEOMAP_IDS = {49, 50, 69}
REMOVED_TEXT_ID = 25
COLLAPSED_IDS = [34, 60]  # Weight, Battery Level
HOME_ASSISTANT_ID = 60  # not written by the fetcher: no Device tag
DEVICE_FILTER = '"Device" =~ /^$Device$/'
HEATMAP_PLUGIN = "marcusolsson-hourly-heatmap-panel"


def replace_datasource(node, counter):
    """Recursively replace the placeholder uid; count replacements."""
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "uid" and value == DS_PLACEHOLDER:
                node[key] = DS_UID
                counter[0] += 1
            else:
                replace_datasource(value, counter)
    elif isinstance(node, list):
        for item in node:
            replace_datasource(item, counter)
    elif isinstance(node, str) and DS_PLACEHOLDER in node:
        raise SystemExit(f"unexpected placeholder inside a string: {node[:80]!r}")


def native_heatmap(panel):
    """Built-in heatmap replacing the hourly-heatmap plugin panel.

    The plugin draws hour-of-day (Y) against day (X). The built-in panel has no
    hour-of-day axis for InfluxQL data, so the closest faithful view is used:
    X = day, Y = buckets of the hourly value, colour = how many hours of that
    day fell into each bucket. Same measurement and field as upstream.
    """
    target = dict(panel["targets"][0])
    target["rawQuery"] = False
    target.pop("query", None)
    target["groupBy"] = [{"params": ["1h"], "type": "time"}, {"params": ["none"], "type": "fill"}]
    is_sleep = target.get("measurement") == "SleepIntraday"
    y_buckets = {"mode": "size", "value": "1"} if is_sleep else {"mode": "count", "value": "12"}
    scheme = "Blues" if is_sleep else "Oranges"
    what = "sleep stage level" if is_sleep else "steps per hour"
    return {
        "type": "heatmap",
        "id": panel["id"],
        "title": panel["title"],
        "description": (
            f"Built-in heatmap (converted from the {HEATMAP_PLUGIN} panel of the upstream "
            f"dashboard). X: day. Y: {what}, hourly values grouped in buckets. "
            "Colour: number of hours of that day in each bucket."
        ),
        "datasource": {"type": "influxdb", "uid": DS_UID},
        "gridPos": panel["gridPos"],
        "targets": [target],
        "options": {
            "calculate": True,
            "calculation": {
                "xBuckets": {"mode": "size", "value": "1d"},
                "yBuckets": y_buckets,
            },
            "cellGap": 1,
            "color": {"mode": "scheme", "scheme": scheme, "steps": 64, "exponent": 0.5,
                      "fill": "dark-orange", "reverse": False, "scale": "exponential"},
            "exemplars": {"color": "rgba(255,0,255,0.7)"},
            "filterValues": {"le": 1e-9},
            "legend": {"show": True},
            "rowsFrame": {"layout": "auto"},
            "tooltip": {"mode": "single", "showColorScale": False, "yHistogram": False},
            "yAxis": {"axisPlacement": "left", "reverse": False},
        },
        "fieldConfig": {"defaults": {}, "overrides": []},
    }


DS = {"type": "influxdb", "uid": DS_UID}
GRAFANA_VERSION = "13.2.5"


def query(ref, sql, alias):
    """A raw InfluxQL target. The Device filter is added later, to all of them."""
    return {"refId": ref, "datasource": DS, "rawQuery": True, "query": sql, "alias": alias,
            "resultFormat": "time_series"}


def timeseries(pid, title, description, grid, series, unit="short", draw="line", **custom):
    """series: list of (alias, InfluxQL). grid: (x, y, w, h)."""
    x, y, w, h = grid
    return {
        "id": pid, "type": "timeseries", "title": title, "description": description, "datasource": DS,
        "gridPos": {"h": h, "w": w, "x": x, "y": y},
        "targets": [query(chr(65 + i), sql, alias) for i, (alias, sql) in enumerate(series)],
        "options": {"legend": {"calcs": ["lastNotNull"] if len(series) > 2 else ["lastNotNull", "mean"],
                               "displayMode": "list" if len(series) > 2 else "table", "placement": "bottom",
                               "showLegend": True},
                    "tooltip": {"mode": "multi", "sort": "none"}},
        "fieldConfig": {"defaults": {
            "color": {"mode": "palette-classic"}, "unit": unit,
            "custom": {"drawStyle": draw, "lineWidth": 2, "fillOpacity": 60 if draw == "bars" else 10,
                       "showPoints": "auto", "pointSize": 4, "spanNulls": True, **custom}}, "overrides": []},
    }


def row(pid, title, y, panels=None):
    return {"id": pid, "type": "row", "title": title, "collapsed": panels is not None, "panels": panels or [],
            "gridPos": {"h": 1, "w": 24, "x": 0, "y": y}}


# What is checked for freshness: (name, measurement, a field every point has).
FRESHNESS = [
    ("Watch sync", "DeviceSync", "Device_Name"), ("Heart rate", "HeartRateIntraday", "HeartRate"),
    ("Steps", "StepsIntraday", "StepsCount"), ("Stress", "StressIntraday", "stressLevel"),
    ("Body Battery", "BodyBatteryIntraday", "BodyBatteryLevel"), ("Breathing", "BreathingRateIntraday", "BreathingRate"),
    ("Sleep", "SleepSummary", "sleepTimeSeconds"), ("Overnight HRV", "HRV_Intraday", "hrvValue"),
    ("Daily summary", "DailyStats", "totalSteps"), ("Readiness", "TrainingReadiness", "score"),
    ("Training status", "TrainingStatus", "trainingStatus"), ("VO2 max", "VO2_Max", "VO2_max_value"),
    ("Endurance score", "EnduranceScore", "EnduranceScore"), ("Hill score", "HillScore", "overallScore"),
    ("Activity", "ActivitySummary", "Activity_ID"),
]


def freshness_panel(pid, title, y, first, last):
    groups = list(enumerate(FRESHNESS))[first:last]
    return {
        "id": pid, "type": "stat", "title": title, "datasource": DS,
        "description": ("How old the newest point of each group is, whatever time range is selected. New data arrives "
                        "only after the watch syncs with the phone and the fetcher's next check. Daily values (summary, "
                        "VO2 max, scores) carry the start of their day, so up to a day more is normal. A group the watch "
                        "does not record is missing."),
        "gridPos": {"h": 4, "w": 24, "x": 0, "y": y}, "hideTimeOverride": True,
        "targets": [query(f"F{i:02d}", f'SELECT last("{field}") FROM "{m}" WHERE time <= now()', name)
                    for i, (name, m, field) in groups],
        "options": {"colorMode": "none", "graphMode": "none", "justifyMode": "center", "orientation": "auto",
                    "textMode": "value_and_name", "wideLayout": False, "text": {"titleSize": 13, "valueSize": 16},
                    "reduceOptions": {"calcs": ["lastNotNull"], "fields": "/.*/", "values": False}},
        # Keep only the time of each answer, under the group's name.
        "transformations": [{"id": "filterFieldsByName", "options": {"include": {"names": ["Time"]}}}],
        "fieldConfig": {"defaults": {"unit": "dateTimeFromNow"}, "overrides": [
            {"matcher": {"id": "byFrameRefID", "options": f"F{i:02d}"},
             "properties": [{"id": "displayName", "value": name}]}
            for i, (name, _, _) in groups]},
    }


def daily(measurement, field, function="mean"):
    return (f'SELECT {function}("{field}") FROM "{measurement}" WHERE $timeFilter '
            "GROUP BY time(1d) fill(null) tz('$TimeZone')")


def hrv_panel(y):
    skin = "Skin temperature (C from baseline)"
    panel = timeseries(
        117, "Overnight HRV and skin temperature", "Average HRV of each night (left axis), and how far the skin temperature "
        "was from the wearer's own baseline (right axis). Requires a watch with overnight HRV; skin temperature depends on "
        "the model and its settings.", (16, y, 8, 8),
        [("HRV (ms)", daily("SleepSummary", "avgOvernightHrv")), (skin, daily("SleepSummary", "avgSkinTempDeviationC"))])
    panel["fieldConfig"]["overrides"] = [{"matcher": {"id": "byName", "options": skin}, "properties": [
        {"id": "custom.axisPlacement", "value": "right"}, {"id": "custom.axisSoftMin", "value": -2},
        {"id": "custom.axisSoftMax", "value": 2}, {"id": "custom.fillOpacity", "value": 0}]}]
    return panel


# Garmin's phrases come with a suffix (PRODUCTIVE_1...). Colours by the first word.
STATUS_COLOURS = [("PEAKING", "purple"), ("PRODUCTIVE", "green"), ("MAINTAINING", "blue"), ("RECOVERY", "light-blue"),
                  ("OVERREACHING", "orange"), ("STRAINED", "dark-orange"), ("UNPRODUCTIVE", "dark-yellow"),
                  ("DETRAINING", "gray"), ("NO_STATUS", "dark-blue")]


def training_panels(y):
    ready = "TrainingReadiness"
    status = "TrainingStatus"
    return [
        row(110, "Training and recovery", y),
        timeseries(111, "Training readiness", "Garmin's score from 1 to 100: the last value of each day. Requires a watch "
                   "with Training Readiness.", (0, y + 1, 8, 9),
                   [("Readiness", daily(ready, "score", "last"))], draw="bars", axisSoftMin=0, axisSoftMax=100),
        timeseries(112, "What moves the readiness score", "Each factor as Garmin rates it, in percent (higher is better). "
                   "Requires a watch with Training Readiness.", (8, y + 1, 8, 9),
                   [(name, daily(ready, field, "last")) for name, field in (
                       ("Sleep", "sleepScoreFactorPercent"), ("Recovery time", "recoveryTimeFactorPercent"),
                       ("Acute load", "acwrFactorPercent"), ("Stress history", "stressHistoryFactorPercent"),
                       ("HRV", "hrvFactorPercent"))], unit="percent"),
        timeseries(113, "Training load", "Acute load (about a week) against chronic load (about a month) and the range "
                   "Garmin considers optimal. Requires a watch with Training Status.", (16, y + 1, 8, 9),
                   [(name, daily(status, field, "last")) for name, field in (
                       ("Acute", "dailyTrainingLoadAcute"), ("Chronic", "dailyTrainingLoadChronic"),
                       ("Optimal, low end", "minTrainingLoadChronic"), ("Optimal, high end", "maxTrainingLoadChronic"))]),
        {
            "id": 114, "type": "state-timeline", "title": "Training status", "datasource": DS,
            "description": "Garmin's own phrase for each day (for example PRODUCTIVE). Requires a watch with Training Status.",
            "gridPos": {"h": 4, "w": 24, "x": 0, "y": y + 10},
            "targets": [query("A", daily(status, "trainingStatusFeedbackPhrase", "last"), "Status")],
            "options": {"mergeValues": True, "showValue": "auto", "rowHeight": 0.8, "alignValue": "center",
                        "legend": {"showLegend": False, "displayMode": "list", "placement": "bottom"},
                        "tooltip": {"mode": "single", "sort": "none"}},
            "fieldConfig": {"defaults": {
                "color": {"mode": "thresholds"}, "thresholds": {"mode": "absolute", "steps": [{"color": "gray", "value": None}]},
                "mappings": [{"type": "regex", "options": {"pattern": f"^{word}.*", "result": {
                    "color": colour, "text": word.capitalize().replace("_", " "), "index": i}}}
                             for i, (word, colour) in enumerate(STATUS_COLOURS)],
                "custom": {"fillOpacity": 60, "lineWidth": 0}}, "overrides": []},
        },
        timeseries(115, "Endurance score", "Requires a watch with Endurance Score.", (0, y + 14, 8, 8),
                   [("Endurance", daily("EnduranceScore", "EnduranceScore"))]),
        timeseries(116, "Hill score", "Overall, and its two parts. Requires a watch with Hill Score.", (8, y + 14, 8, 8),
                   [(name, daily("HillScore", field)) for name, field in (
                       ("Overall", "overallScore"), ("Strength", "strengthScore"), ("Endurance", "enduranceScore"))]),
        hrv_panel(y + 14),
    ]


ACTIVITY = '"ActivitySelector" =~ /^$ActivityGPS$/'


def route_panel(y):
    axis = {"matcher": {"id": "byName", "options": "Longitude"}}
    return {
        "id": 121, "type": "xychart", "title": "Route (no map)", "datasource": DS,
        # Without a version Grafana takes the options for an old format and "migrates" them: no data.
        "pluginVersion": GRAFANA_VERSION,
        "description": ("Shape of the selected activity: longitude against latitude. There is no map underneath on purpose: "
                        "map tiles are downloaded from an external server, which would learn where the activity was. "
                        "The proportions are not corrected for latitude."),
        "gridPos": {"h": 11, "w": 8, "x": 0, "y": y},
        "targets": [query("A", f'SELECT "Longitude" FROM "ActivityGPS" WHERE {ACTIVITY}', "Longitude"),
                    query("B", f'SELECT "Latitude" FROM "ActivityGPS" WHERE {ACTIVITY}', "Latitude")],
        "transformations": [{"id": "joinByField", "options": {}}],
        "options": {"mapping": "auto", "legend": {"showLegend": False, "calcs": [], "displayMode": "list",
                                                    "placement": "bottom"},
                    "tooltip": {"mode": "none", "sort": "none"},
                    "series": [{"frame": {"matcher": {"id": "byIndex", "options": 0}}, "x": axis,
                                "y": {"matcher": {"id": "byName", "options": "Latitude"}}}]},
        "fieldConfig": {"defaults": {"color": {"mode": "fixed", "fixedColor": "orange"}, "decimals": 3,
                                     "custom": {"show": "points+lines", "lineWidth": 2, "lineStyle": {"fill": "solid"},
                                                "pointSize": {"fixed": 3}, "pointShape": "circle", "fillOpacity": 60,
                                                "axisPlacement": "auto", "axisLabel": "",
                                                "hideFrom": {"legend": False, "tooltip": False, "viz": False},
                                                "scaleDistribution": {"type": "linear"}}},
                        "overrides": []},
    }


def form_panel(y):
    fields = (("Power (W)", "Power"), ("Vertical oscillation (mm)", "Vertical_Oscillation"),
              ("Ground contact (ms)", "Stance_Time"), ("Vertical ratio (%)", "Vertical_Ratio"),
              ("Step length (mm)", "Step_Length"))
    panel = timeseries(
        122, "Running form and power", "Selected activity, by time since its start, each line on its own scale (hidden axes; "
        "values in the tooltip). Requires a watch or a chest strap that records running dynamics.", (8, y, 16, 11),
        [("", "SELECT \"DurationSeconds\" AS \"Elapsed\", "
          + ", ".join(f'"{field}" AS "{name}"' for name, field in fields) + f' FROM "ActivityGPS" WHERE {ACTIVITY}')],
        axisPlacement="hidden", showPoints="never", lineWidth=1, fillOpacity=0)
    panel["type"] = "trend"
    panel["pluginVersion"] = GRAFANA_VERSION
    panel["targets"][0]["resultFormat"] = "table"
    panel["options"]["xField"] = "Elapsed"
    panel["options"]["legend"].update(calcs=["mean"], displayMode="list")
    panel["transformations"] = [{"id": "organize", "options": {"excludeByName": {"Time": True}}}]
    # A unit and an axis label per line give each one its own scale, so small values stay readable.
    panel["fieldConfig"]["overrides"] = [
        {"matcher": {"id": "byName", "options": name},
         "properties": [{"id": "unit", "value": "suffix: " + name.split("(")[1].rstrip(")")},
                        {"id": "custom.axisLabel", "value": name}]} for name, _ in fields]
    panel["fieldConfig"]["overrides"].append(
        {"matcher": {"id": "byName", "options": "Elapsed"}, "properties": [
            {"id": "unit", "value": "dtdurations"}, {"id": "custom.axisPlacement", "value": "auto"}]})
    return panel


def strength_panel(y):
    sql = ('SELECT "ExerciseLabel" AS "Exercise", "Reps", "Weight_kg" AS "Weight (kg)", "Duration_s" AS "Duration (s)" '
           'FROM "StrengthExerciseSet" WHERE $timeFilter ORDER BY time DESC LIMIT 200')
    return {
        "id": 123, "type": "table", "title": "Strength sets", "datasource": DS,
        "description": "Sets of the strength activities in the time range, newest first. Requires a watch that counts sets.",
        "gridPos": {"h": 8, "w": 24, "x": 0, "y": y},
        "targets": [{**query("A", sql, ""), "resultFormat": "table"}],
        "options": {"showHeader": True, "cellHeight": "sm"},
        "fieldConfig": {"defaults": {"custom": {"align": "auto"}}, "overrides": []},
    }


def add_panels(panels):
    """Insert the local panels, moving the upstream ones down where needed."""
    by_id = {p["id"]: p for p in panels}
    new = []

    def make_room(y, height):
        for p in panels + new:
            if p["gridPos"]["y"] >= y:
                p["gridPos"]["y"] += height

    # From the bottom up, so the positions read from upstream stay valid.
    long_term = by_id[9]["gridPos"]["y"]
    make_room(long_term, 8)
    new.append(strength_panel(long_term))
    recent = by_id[42]["gridPos"]["y"]
    first = min(p["gridPos"]["y"] for p in panels if p["gridPos"]["y"] > recent)
    if first - recent < 12:
        raise SystemExit("the space left by the map panels is gone: review add_panels()")
    new += [route_panel(recent + 1), form_panel(recent + 1)]
    make_room(recent, 22)
    new += training_panels(recent)
    make_room(0, 9)
    new += [row(100, "Data freshness", 0),
            freshness_panel(101, "Age of the newest sample: daily life", 1, 0, 8),
            freshness_panel(102, "Age of the newest sample: summaries and training", 5, 8, None)]

    # Floors take the place of Weight; Weight and Battery Level go to a collapsed row.
    spot = by_id[34]["gridPos"]
    new.append(timeseries(131, "Floors climbed", "Requires a watch with a barometric altimeter.",
                          (spot["x"], spot["y"], spot["w"], spot["h"]),
                          [("Floors", daily("DailyStats", "floorsAscended", "max"))], draw="bars"))
    notes = {34: "Requires a compatible scale, or weights typed in Garmin Connect, and body_composition in the profile.",
             60: "Requires the GarminHomeAssistant integration, which this module does not install."}
    inside = []
    for pid in COLLAPSED_IDS:
        p = by_id[pid]
        panels.remove(p)
        p["description"] = notes[pid]
        inside.append(p)
    end = max(p["gridPos"]["y"] + p["gridPos"]["h"] for p in panels + new)
    for i, p in enumerate(inside):
        p["gridPos"] = {"h": 8, "w": 12, "x": 12 * i, "y": end + 1}
    new.append(row(140, "Requires an accessory or another integration", end, inside))
    ids = [p["id"] for p in panels + new] + COLLAPSED_IDS
    if len(ids) != len(set(ids)):
        raise SystemExit("two panels have the same id")
    return sorted(panels + new, key=lambda p: (p["gridPos"]["y"], p["gridPos"]["x"]))


def filter_by_device(panels, counter):
    """Add the Device condition to every query on data written by the fetcher."""
    for p in panels:
        for t in p.get("targets", []) if p["id"] != HOME_ASSISTANT_ID else []:
            if t.get("rawQuery"):
                t["query"], n = re.subn(r"(?i)\bWHERE\b", f"WHERE {DEVICE_FILTER} AND", t["query"], count=1)
                if n != 1:
                    raise SystemExit(f"no WHERE in a raw query of panel {p['id']}")
            else:
                condition = {"key": "Device::tag", "operator": "=~", "value": "/^$Device$/"}
                if t.get("tags"):
                    condition["condition"] = "AND"
                t["tags"] = [*t.get("tags", []), condition]
            counter[0] += 1
        filter_by_device(p.get("panels", []), counter)


def device_variable():
    sql = 'SHOW TAG VALUES FROM "DailyStats" WITH KEY = "Device"'
    return {
        "name": "Device", "label": "Watch", "type": "query", "datasource": DS, "definition": sql,
        "description": ("The watch that had synced last when the data was fetched (that is what the fetcher records). "
                        "Choose one if the same days were fetched with two watches: with All, sums would count them twice."),
        "query": {"query": sql, "refId": "InfluxVariableQueryEditor-VariableQuery"},
        "refresh": 1, "regex": "", "sort": 1, "multi": True, "includeAll": True, "allValue": ".*",
        "current": {"text": ["All"], "value": ["$__all"]}, "options": [],
    }


def transform(dashboard):
    counter = [0]
    replace_datasource(dashboard, counter)
    if counter[0] != EXPECTED_DS_REFS:
        raise SystemExit(f"expected {EXPECTED_DS_REFS} datasource references, found {counter[0]}")

    dashboard.pop("__inputs", None)
    dashboard.pop("__requires", None)
    dashboard.pop("__elements", None)

    removed, converted = [], []

    def edit(panels):
        out = []
        for p in panels:
            if p.get("type") == "geomap" and p.get("id") in REMOVED_GEOMAP_IDS:
                removed.append(p["id"])
                continue
            if p.get("type") == "text" and p.get("id") == REMOVED_TEXT_ID:
                removed.append(p["id"])
                continue
            if p.get("type") == HEATMAP_PLUGIN:
                converted.append(p["id"])
                p = native_heatmap(p)
            if "panels" in p:
                p["panels"] = edit(p["panels"])
            out.append(p)
        return out

    dashboard["panels"] = edit(dashboard["panels"])
    if sorted(removed) != sorted(REMOVED_GEOMAP_IDS | {REMOVED_TEXT_ID}):
        raise SystemExit(f"removed panels {sorted(removed)} differ from the expected set")
    if sorted(converted) != [20, 27]:
        raise SystemExit(f"converted heatmaps {sorted(converted)} differ from [20, 27]")

    if any(p.get("collapsed") or p.get("panels") for p in dashboard["panels"]):
        raise SystemExit("upstream now has collapsed rows: review add_panels()")
    dashboard["panels"] = add_panels(dashboard["panels"])
    filtered = [0]
    filter_by_device(dashboard["panels"], filtered)
    if filtered[0] < 150:
        raise SystemExit(f"only {filtered[0]} queries filter by watch")
    variables = dashboard["templating"]["list"]
    gps = next(v for v in variables if v["name"] == "ActivityGPS")
    gps["definition"] = gps["query"]["query"] = gps["definition"].replace("WHERE ", f"WHERE {DEVICE_FILTER} AND ")
    variables.insert(0, device_variable())

    leftovers = json.dumps(dashboard)
    for needle in (DS_PLACEHOLDER, f'"{HEATMAP_PLUGIN}"', '"geomap"', "ko-fi"):
        if needle in leftovers:
            raise SystemExit(f"left over after transform: {needle}")

    dashboard["id"] = None
    dashboard["uid"] = "garmin-stats"
    dashboard["title"] = "Garmin Stats"
    dashboard["version"] = 1
    dashboard["tags"] = sorted(set(dashboard.get("tags", [])) | {"garmin", "garmin-grafana"})
    return dashboard


def render():
    dashboard = json.loads(SRC.read_text(encoding="utf-8"))
    return json.dumps(transform(dashboard), indent=2, ensure_ascii=False) + "\n"


def main(argv):
    text = render()
    if "--check" in argv:
        if not DST.exists() or DST.read_text(encoding="utf-8") != text:
            print(f"{DST.relative_to(ROOT)} is out of date: run scripts/vendor-dashboard.py", file=sys.stderr)
            return 1
        print("garmin dashboard up to date")
        return 0
    DST.parent.mkdir(parents=True, exist_ok=True)
    DST.write_text(text, encoding="utf-8")
    print(f"wrote {DST.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
