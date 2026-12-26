"""Offline tests of guard.py, run inside the fetcher image (make garmin-test).

No network (the container has none). "Garmin" is a stand-in session that
answers with a chosen HTTP status, put under the real garminconnect library
and the real upstream file, so the counts below are the ones the pinned code
makes, not estimates.

    python -I /garmin/tests/test_guard.py
"""
import contextlib
import importlib.util
import io
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

GARMIN = Path(__file__).resolve().parent.parent
UPSTREAM = "/app/garmin_grafana/garmin_fetch.py"
WORK = tempfile.mkdtemp()
os.environ.update(GUARD_REASON_FILE=f"{WORK}/reason", GUARD_STATUS_FILE=f"{WORK}/status", TOKEN_DIR=WORK)

spec = importlib.util.spec_from_file_location("guard", GARMIN / "fetcher/guard.py")
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)


def profile(name):
    lines = (GARMIN / f"profiles/{name}.env").read_text(encoding="utf-8").splitlines()
    return dict(line.split("=", 1) for line in lines if line and not line.startswith("#"))


class Quiet(unittest.TestCase):
    def setUp(self):
        for name in os.listdir(WORK):
            os.remove(os.path.join(WORK, name))
        out = contextlib.redirect_stdout(io.StringIO())
        self.out = out.__enter__()
        self.addCleanup(out.__exit__, None, None, None)

    def marker(self):
        path = Path(WORK, guard.MARKER)
        return path.read_text(encoding="utf-8") if path.exists() else ""


class Settings(Quiet):
    def test_fenix8(self):
        c = guard.read_config(profile("fenix8"))
        self.assertEqual(c["calls_per_day_fetched"], 15)
        self.assertEqual(set(c["selection"]), {
            "daily_avg", "sleep", "steps", "heartrate", "stress", "breathing", "hrv", "vo2", "race_prediction",
            "training_status", "training_readiness", "endurance_score", "hill_score", "activity"})
        self.assertEqual((c["UPDATE_INTERVAL_SECONDS"], c["GARMIN_MAX_CATCHUP_DAYS"], c["GARMIN_MAX_BULK_DAYS"]),
                         (1800, 7, 14))

    def test_legacy(self):
        c = guard.read_config(profile("legacy-fr235"))
        self.assertEqual(c["calls_per_day_fetched"], 7)
        self.assertFalse({"stress", "breathing", "hrv", "training_readiness"} & set(c["selection"]))

    def test_bad_settings_stop_before_anything(self):
        good = profile("fenix8")
        for change in ({"FETCH_SELECTION": "heartrate,sleeep"}, {"FETCH_SELECTION": ""},
                       {"FETCH_SELECTION": "heartrate, sleep"}, {"FETCH_SELECTION": "sleep"},
                       {"FETCH_SELECTION": "heartrate,heartrate"}, {"UPDATE_INTERVAL_SECONDS": "10"},
                       {"GARMIN_DAILY_CALL_BUDGET": "many"}, {"MANUAL_START_DATE": "2026-01-01", "MANUAL_END_DATE": "2026-01-15"},
                       {"MANUAL_START_DATE": "2026-01-02", "MANUAL_END_DATE": "2026-01-01"},
                       {"MANUAL_START_DATE": "yesterday"}):
            with self.subTest(change), self.assertRaises(guard.ConfigError):
                guard.read_config({**good, **change})
        with mock.patch.dict(os.environ, {"FETCH_SELECTION": "heartrate,sleeep"}), \
                mock.patch.object(guard, "install") as install, self.assertRaises(SystemExit) as end:
            guard.main([UPSTREAM])
        self.assertEqual(end.exception.code, guard.EXIT_CONFIG)
        install.assert_not_called()
        self.assertIn("'sleeep'", Path(WORK, "reason").read_text(encoding="utf-8"))
        self.assertEqual(self.marker(), "")

    def test_a_block_of_14_days_is_accepted(self):
        c = guard.read_config({**profile("fenix8"), "MANUAL_START_DATE": "2026-01-01", "MANUAL_END_DATE": "2026-01-14"})
        self.assertEqual(c["manual_days"], 14)

    def test_every_known_name_exists_upstream(self):
        source = Path(UPSTREAM).read_text(encoding="utf-8")
        self.assertEqual(set(re.findall(r"'(\w+)' in FETCH_SELECTION", source)), set(guard.KNOWN))


class Limits(Quiet):
    def budget(self, limit, day=None):
        return guard.Budget(f"{WORK}/api-calls.json", limit, day or (lambda: "2026-01-01"))

    def test_budget_stops_and_survives_a_restart(self):
        b = self.budget(3)
        b.spend(); b.spend()
        b = self.budget(3)
        b.spend()
        with self.assertRaises(SystemExit) as end:
            b.spend()
        self.assertEqual(end.exception.code, guard.EXIT_STOP)
        self.assertIn("reason=budget: 3 requests", self.marker())
        self.assertIn("not before 2026-01-02T00:00:00Z", self.marker())

    def test_budget_starts_again_the_next_day(self):
        days = iter(["2026-01-01", "2026-01-01", "2026-01-02"])
        b = self.budget(1, lambda: next(days))
        b.spend(); b.spend()
        self.assertEqual((b.day, b.count), ("2026-01-02", 1))

    def test_no_request_if_the_count_cannot_be_saved(self):
        with self.assertRaises(SystemExit):
            guard.Budget("/nonexistent/calls.json", 5).spend()

    def test_pause_between_requests(self):
        now, slept = [0.0], []
        gate = guard.Gate(self.budget(9), 1, lambda: now[0], slept.append)
        gate.before(); now[0] = 0.25; gate.before(); now[0] = 5; gate.before()
        self.assertEqual(slept, [0.75])

    def test_refusals(self):
        for answers, stops in (([429], True), ([427], True), ([401, 200, 401], False), ([401, 401], True),
                               ([403, 403, 200, 403], False), ([403, 403, 403], True), ([500, 500, 404], False)):
            gate = guard.Gate(self.budget(99), 0)
            with self.subTest(answers):
                try:
                    for status in answers:
                        gate.after(status)
                    stopped = False
                except SystemExit:
                    stopped = True
                self.assertEqual(stopped, stops)

    def test_catch_up_keeps_the_newest_days(self):
        days = lambda a, b: iter(["d5", "d4", "d3", "d2", "d1"])  # noqa: E731
        self.assertEqual(list(guard.limited_days(days, 2, False)("", "")), ["d5", "d4"])
        self.assertIn("d1 to d3 NOT fetched (3 days)", self.out.getvalue())
        self.assertEqual(len(list(guard.limited_days(days, 2, True)("", ""))), 5)


class Answer:
    """The parts of a requests.Response the library reads."""
    content = b"PK\x05\x06" + bytes(18)  # an empty ZIP: no FIT file inside, so upstream falls back to TCX
    text = ""

    def __init__(self, status, data):
        self.status_code, self.data, self.ok = status, data, status < 400

    def json(self):
        return self.data


class Upstream(Quiet):
    """The real upstream file and library over a stand-in session."""

    def run_upstream(self, env, answer, refresh=None, newest=None):
        """Run guard.main(); returns (exit code, list of requested paths)."""
        import garminconnect.client as client
        import influxdb
        paths = []

        def request(method, url, **kwargs):
            path = url.split("garmin.com", 1)[1]
            paths.append(path)
            return answer(path, kwargs.get("params") or {})

        def post(url, **kwargs):
            paths.append("REFRESH")
            return refresh

        original = client.Client.__init__

        def init(this, *args, **kwargs):
            original(this, *args, **kwargs)
            this._api_session.request = request
            this._http_post = post

        Path(WORK, "garmin_tokens.json").write_text(json.dumps(
            {"di_token": "fake", "di_refresh_token": "fake", "di_client_id": "fake"}), encoding="utf-8")
        settings = {**profile("fenix8"), "TOKEN_DIR": WORK, "USER_TIMEZONE": "Etc/UTC", "LOG_LEVEL": "CRITICAL",
                    "RATE_LIMIT_CALLS_SECONDS": "0", "GARMIN_MIN_CALL_INTERVAL_SECONDS": "0", **env}
        with mock.patch.dict(os.environ, settings), mock.patch.object(influxdb, "InfluxDBClient") as db, \
                mock.patch.object(client.Client, "__init__", init), \
                mock.patch.object(client.Client, "login", client.Client.login), \
                mock.patch("time.sleep"), mock.patch("builtins.input", side_effect=EOFError):
            db.return_value.query.return_value.get_points.return_value = [{"time": newest}] if newest else []
            try:
                code = guard.main([UPSTREAM])
            except SystemExit as end:
                code = end.code
        return code, paths

    @staticmethod
    def answer(path, params):
        """A plausible empty day, with two activities: a GPS run and a strength session."""
        if "socialProfile" in path:
            return Answer(200, {"displayName": "demo", "fullName": "demo"})
        if "user-settings" in path:
            return Answer(200, {"userData": {}})
        if "mylastused" in path:
            return Answer(200, {"lastUsedDeviceUploadTime": 1767225600000, "lastUsedDeviceName": "DemoWatch"})
        if "activitylist-service" in path:
            page = [{"activityId": 1, "hasPolyline": True, "activityType": {"typeKey": "running"},
                     "startTimeGMT": "2026-01-01 08:00:00", "elapsedDuration": 60},
                    {"activityId": 2, "activityType": {"typeKey": "strength_training"},
                     "startTimeGMT": "2026-01-01 18:00:00", "elapsedDuration": 60}]
            return Answer(200, page if params.get("start") == "0" else [])
        if "usersummary" in path:
            return Answer(200, {"wellnessStartTimeGmt": None, "privacyProtected": False})
        if "dailySleepData" in path:
            return Answer(200, {"dailySleepDTO": {"sleepEndTimestampGMT": None}})
        if any(k in path for k in ("hrTimeInZones", "dailySummaryChart", "racepredictions", "maxmet", "trainingreadiness")):
            return Answer(200, [])
        return Answer(200, {})

    def test_cost_of_one_day_with_two_activities(self):
        code, paths = self.run_upstream({"MANUAL_START_DATE": "2026-01-01", "MANUAL_END_DATE": "2026-01-01"}, self.answer)
        self.assertEqual(code, 0, self.out.getvalue()[-1500:])
        fixed = [p for p in paths if "socialProfile" in p or "user-settings" in p or "mylastused" in p]
        self.assertEqual(len(fixed), 3)  # two at login, one for the last sync
        activity = [p for p in paths if "/activity-service/" in p or "download-service" in p]
        # Run: zones + FIT (+ TCX here, because the stand-in's FIT is empty). Strength: zones, sets, zones again.
        self.assertEqual(len(activity), 6, activity)
        day = len(paths) - len(fixed) - len(activity)
        self.assertEqual(day, 15 + 1)  # the profile's 15, and a second page of the activity list
        with open(f"{WORK}/api-calls.json", encoding="utf-8") as f:
            self.assertEqual(json.load(f)["count"], len(paths))

    def test_first_429_stops_everything(self):
        def answer(path, params):
            return Answer(429, {}) if "dailyHeartRate" in path else self.answer(path, params)
        code, paths = self.run_upstream({"MANUAL_START_DATE": "2026-01-01", "MANUAL_END_DATE": "2026-01-05"}, answer)
        self.assertEqual(code, guard.EXIT_STOP)
        self.assertIn("dailyHeartRate", paths[-1])
        self.assertEqual(sum("dailyHeartRate" in p for p in paths), 1)
        self.assertIn("HTTP 429", self.marker())
        # And nothing starts while the marker is there, not even by hand.
        code, paths = self.run_upstream({"MANUAL_START_DATE": "2026-01-01", "MANUAL_END_DATE": "2026-01-01"}, self.answer)
        self.assertEqual((code, paths), (guard.EXIT_STOP, []))

    def test_refused_refresh_stops_after_two_requests(self):
        code, paths = self.run_upstream({}, lambda path, params: Answer(401, {}), Answer(400, {}))
        self.assertEqual((code, len(paths)), (guard.EXIT_STOP, 2))
        self.assertIn("rejected the token refresh", self.marker())

    def test_catch_up_after_weeks_without_a_sync(self):
        """Newest point 40 days before the last sync: only 7 days are requested."""
        checks = []

        def answer(path, params):
            if "mylastused" in path:
                checks.append(path)
                if len(checks) == 3:  # the check after the first full round ends the test
                    return Answer(429, {})
            return self.answer(path, params)

        code, paths = self.run_upstream({}, answer, newest="2025-11-22T00:00:00Z")
        self.assertEqual(code, guard.EXIT_STOP)
        self.assertEqual(sum("dailyHeartRate" in p for p in paths), 7)
        self.assertIn("NOT fetched (34 days)", self.out.getvalue())


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0], "-q"])
