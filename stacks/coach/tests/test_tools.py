"""Tests of coach.tools against a throwaway InfluxDB filled with tests/fixture.py.

Run by tests/run.sh, which starts InfluxDB with no network, a Unix socket
and authentication on, and passes in the socket path and two passwords it
generated (admin to load the fixture, reader for the tools).
"""
import base64
import datetime as dt
import http.client
import os
import tempfile
import time
import unittest

import fixture
from coach import influx, tools

SOCK = os.environ.get("COACH_TEST_SOCKET", "/sock/influxdb.sock")
URL = "unix://" + SOCK
READ_PW = os.environ.get("COACH_TEST_READ_PASSWORD", "")
ADMIN_PW = os.environ.get("COACH_TEST_ADMIN_PASSWORD", "")


def _post(path, body, user, pw):
    conn = influx._UnixHTTPConnection(SOCK, 10)
    token = base64.b64encode(f"{user}:{pw}".encode()).decode()
    conn.request("POST", path, body=body.encode(), headers={"Authorization": f"Basic {token}"})
    r = conn.getresponse()
    r.read()
    conn.close()
    return r.status


def setUpModule():
    deadline = time.time() + 90
    while True:    # wait until the image's first-start init has made the accounts
        try:
            influx.InfluxReader(URL, "reader", READ_PW).query("SHOW MEASUREMENTS")
            break
        except influx.QueryError:
            if time.time() > deadline:
                raise
            time.sleep(1)
    status = _post("/write?db=GarminStats&precision=s", "\n".join(fixture.lines()), "admin", ADMIN_PW)
    assert status == 204, status


class WithTools(unittest.TestCase):
    """Tools over the fixture, with the manual log in a temporary folder."""
    @classmethod
    def setUpClass(cls):
        cls.log = []
        cls.tmp = tempfile.TemporaryDirectory()
        path = os.path.join(cls.tmp.name, "log.jsonl")
        with open(path, "w", encoding="utf-8") as f:
            f.write(fixture.manual_log_text())
        reader = influx.InfluxReader(URL, "reader", READ_PW, log=cls.log.append)
        cls.t = tools.Tools(reader, tz=fixture.TZ, manual_log=path, today=dt.date(2026, 3, 18))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()


class Tools(WithTools):

    # ----- list_activities
    def test_list_running_uses_local_dates_and_drops_end_markers(self):
        r = self.t.list_activities("2026-03-01", "2026-03-15", "running")
        self.assertEqual([a["id"] for a in r["activities"]], ["1001", "1002", "1003"])
        a = r["activities"][0]
        self.assertEqual(a["start_local"], "2026-03-03 07:00")
        self.assertEqual((a["distance_km"], a["elevation_gain_m"], a["pace_min_km"], a["km_effort"]),
                         (10.0, 100, "5:54", 11.0))
        self.assertEqual((a["rpe"], a["srpe"]), (6, 360))
        self.assertEqual(r["totals_by_sport"]["running"],
                         {"count": 3, "distance_km": 42.0, "elevation_gain_m": 950, "hours": 4.61, "km_effort": 51.5,
                          "longest_by_distance": {"date": "2026-03-07", "distance_km": 20.0, "duration_min": 150.0},
                          "longest_by_time": {"date": "2026-03-07", "distance_km": 20.0, "duration_min": 150.0}})

    def test_monday_after_midnight_local_is_monday(self):
        r = self.t.list_activities("2026-03-16", "2026-03-16")
        self.assertEqual([a["id"] for a in r["activities"]], ["1005"])
        self.assertEqual(r["activities"][0]["weekday"], "Monday")

    def test_missing_fields_are_named(self):
        a = self.t.list_activities("2026-02-24", "2026-02-24")["activities"][0]
        self.assertEqual(a["missing"], ["elevation_gain_m", "avg_hr", "rpe"])
        self.assertEqual(a["km_effort"], 6.0)

    def test_manual_sessions_are_listed(self):
        r = self.t.list_activities("2026-03-01", "2026-03-08", "climbing")
        self.assertEqual([(a["date"], a["source"], a["srpe"]) for a in r["activities"]],
                         [("2026-03-02", "manual log", 630), ("2026-03-04", "manual log", None)])
        self.assertEqual(r["totals_by_sport"]["climbing"]["count"], 2)
        self.assertEqual(r["activities"][1]["missing"], ["rpe"])

    def test_other_sport(self):
        r = self.t.list_activities("2026-03-01", "2026-03-08", "other")
        self.assertEqual([(a["id"], a["garmin_type"]) for a in r["activities"]], [("1007", "walking")])

    # ----- activity_detail
    def test_detail_zones_and_laps(self):
        d = self.t.activity_detail("1001")
        self.assertEqual([z["minutes"] for z in d["zones"]], [5.0, 20.0, 25.0, 8.3, 1.7])
        self.assertEqual([z["from_bpm"] for z in d["zones"]], [100, 120, 140, 155, 170])
        self.assertEqual(len(d["laps"]), 10)
        self.assertEqual((d["laps"][0]["pace_min_km"], d["laps"][0]["cadence_spm"]), ("5:54", 170.0))
        self.assertEqual(d["missing"], [])

    def test_zones_from_samples_with_own_hr_max(self):
        t = tools.Tools(self.t.r, tz=fixture.TZ, today=dt.date(2026, 3, 18), hr_max=200)
        d = t.activity_detail("1001")
        self.assertEqual([z["minutes"] for z in d["zones"]], [10.0, 20.0, 20.0, 10.0, 0.0])
        self.assertEqual([z["from_bpm"] for z in d["zones"]], [100, 120, 140, 160, 180])
        self.assertEqual([z["to_bpm"] for z in d["zones"]], [119, 139, 159, 179, None])
        self.assertTrue(d["zone_source"].startswith("own"))
        # no samples -> zones missing, never Garmin's
        self.assertIn("heart_rate_zones", t.activity_detail("1002")["missing"])

    def test_detail_reports_missing_zones_and_laps(self):
        d = self.t.activity_detail("1003")
        self.assertIn("heart_rate_zones", d["missing"])
        self.assertIn("laps", d["missing"])

    # ----- weekly_load
    def test_weekly_load(self):
        w = {x["week"]: x for x in self.t.weekly_load(4)["weeks"]}
        self.assertEqual(list(w), ["2026-02-23", "2026-03-02", "2026-03-09", "2026-03-16"])
        # 1006 (watch, 6 km, no climb data) + a run logged by hand (8 km, +100 m)
        self.assertEqual((w["2026-02-23"]["run_km"], w["2026-02-23"]["km_effort"], w["2026-02-23"]["runs_without_elevation"],
                          w["2026-02-23"]["runs_logged_by_hand"]), (14.0, 15.0, 1, 1))
        wk = w["2026-03-02"]
        self.assertEqual((wk["runs"], wk["run_km"], wk["run_elevation_gain_m"], wk["km_effort"]), (2, 30.0, 900, 39.0))
        self.assertEqual((wk["climbing_sessions"], wk["srpe"], wk["runs_without_rpe"]), (2, 990, 1))
        self.assertEqual((w["2026-03-09"]["km_effort"], w["2026-03-16"]["km_effort"]), (12.5, 5.2))
        self.assertTrue(w["2026-03-16"]["partial"])
        self.assertFalse(w["2026-03-09"]["partial"])

    def test_weekly_load_counts_strength(self):
        w = {x["week"]: x for x in self.t.weekly_load(1)["weeks"]}
        self.assertEqual((w["2026-03-16"]["strength_sessions"], w["2026-03-16"]["srpe"]), (1, 225))

    # ----- run_efficiency ("which run went worst")
    def test_run_efficiency_against_own_baseline(self):
        # 1003: (12000 + 10*50) m / (138 bpm * 4000/60 min) = 1.3587 m/beat.
        # Baseline, 8 weeks before 9 March: 1001 = 1.3317, 1002 = 1.3793
        # (1006 has no heart rate). Only 1001 has a similar duration, so all
        # runs are used: median 1.3555, +0.2 %.
        r = self.t.run_efficiency("2026-03-09", "2026-03-15")
        x = r["runs_worst_first"][0]
        self.assertEqual((x["id"], x["efficiency"], x["baseline"], x["vs_baseline_pct"]),
                         ("1003", 1.3587, 1.3555, 0.2))
        self.assertEqual(x["baseline_basis"], "all runs (fewer than 3 similar)")

    def test_run_efficiency_lists_runs_it_cannot_rate(self):
        r = self.t.run_efficiency("2026-02-23", "2026-03-01")
        self.assertEqual(r["runs_worst_first"], [])
        self.assertEqual(r["runs_without_data"][0]["id"], "1006")

    # ----- readiness ("am I tired?")
    def test_readiness(self):
        r = self.t.readiness("2026-03-18")
        self.assertTrue(r["resting_hr"]["signal"]["fired"])                 # 58 vs 50 for 15-17 March
        self.assertEqual(r["resting_hr"]["signal"]["baseline_bpm"], 50.0)
        load = r["load"]
        # last 7 days (12-18 March): run 1005 = 5.2; previous 28 days: 6 + 9 (by hand) + 11 + 28 + 12.5 = 66.5
        self.assertEqual((load["km_effort_last_7_days"], load["km_effort_weekly_mean_previous_4_weeks"],
                          load["ratio"], load["signal"]), (5.2, 16.6, 0.31, False))
        self.assertEqual(load["change_pct"], -69)
        # sRPE before: 360 (1001) + 630 (climbing) + 200 (run by hand) = 1190 -> 297.5 -> 298
        self.assertEqual((load["srpe_last_7_days"], load["srpe_weekly_mean_previous_4_weeks"]), (225, 298))
        self.assertEqual(r["consecutive_training_days_before_today"], 2)     # strength 17th, run 16th
        self.assertTrue(r["form"]["reliable"])
        self.assertEqual(r["missing"], [])

    # ----- load model (fitness, fatigue, form)
    def test_load_model_matches_the_daily_loads(self):
        from coach import metrics
        r = self.t.load_model("2026-03-18")
        # km-effort by local day in the fixture (watch runs + the run logged by hand)
        loads = {dt.date(2026, 2, 24): 6.0, dt.date(2026, 2, 26): 9.0, dt.date(2026, 3, 3): 11.0,
                 dt.date(2026, 3, 7): 28.0, dt.date(2026, 3, 10): 12.5, dt.date(2026, 3, 16): 5.2}
        start = dt.date(2026, 3, 18) - dt.timedelta(days=119)
        exp = metrics.fitness_fatigue([(start + dt.timedelta(days=i), loads.get(start + dt.timedelta(days=i), 0))
                                       for i in range(120)])[-1]
        k = r["km_effort"]
        self.assertEqual((k["fitness"], k["fatigue"], k["form"], k["days_with_load"]), (exp[1], exp[2], exp[3], 6))
        self.assertEqual((r["days_since_watch_data"], r["reliable"], r["missing"]), (1, True, []))

    def test_load_model_not_reliable_without_recent_data(self):
        t = tools.Tools(self.t.r, tz=fixture.TZ, today=dt.date(2026, 4, 10))
        r = t.load_model()
        self.assertEqual((r["days_since_watch_data"], r["reliable"]), (24, False))
        self.assertTrue(r["missing"])

    # ----- plan compliance
    def test_plan_compliance(self):
        import json
        import os
        plan = {"days": [{"date": "2026-03-02", "sessions": [{"type": "other"}]},
                         {"date": "2026-03-03", "sessions": [{"type": "run", "title": "Q1", "km": 10.0}]},
                         {"date": "2026-03-04", "sessions": []},
                         {"date": "2026-03-05", "sessions": [{"type": "run", "title": "Q2", "km": 8.0}]},
                         {"date": "2026-03-06", "sessions": []},
                         {"date": "2026-03-07", "sessions": [{"type": "run", "title": "Easy", "km": 20.0}]},
                         {"date": "2026-03-08", "sessions": [{"type": "run", "title": "Long", "km": 5.0}]}]}
        d = os.path.join(self.tmp.name, "plans")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "2026-03-02.json"), "w") as f:
            json.dump(plan, f)
        t = tools.Tools(self.t.r, tz=fixture.TZ, today=dt.date(2026, 3, 18), plans_dir=d,
                        manual_log=self.t.manual_log)
        c = t.plan_compliance("2026-03-02")
        self.assertEqual([r["status"] for r in c["sessions"]], ["done", "missed", "done", "missed"])
        self.assertEqual((c["planned_km"], c["done_km"], c["km_share"], c["missed"]), (43.0, 30.0, 0.7, 2))
        self.assertEqual(t.plan_compliance("2026-03-09")["missing"], ["plan of that week"])
        self.assertIn("error", tools.call(t, "plan_compliance", {"monday": "2026-03-03"}))   # a Tuesday
        eff = t.run_efficiency("2026-03-02", "2026-03-08")["plan_compliance"]
        self.assertEqual((eff["missed"], len(eff["not_done"])), (2, 2))

    # ----- daily_summary, compare, coverage
    def test_daily_summary_lists_missing_days(self):
        d = self.t.daily_summary("resting_hr", "2026-02-08", "2026-02-12")
        self.assertEqual([v["value"] for v in d["values"]], [50, 50, None, 50, 50])
        self.assertEqual((d["days_missing"], d["mean"]), (1, 50.0))

    def test_compare_periods(self):
        c = self.t.compare_periods("2026-03-02", "2026-03-08", "2026-03-09", "2026-03-15")
        self.assertEqual((c["a"]["run_km"], c["b"]["run_km"], c["b_over_a"]["run_km"]), (30.0, 12.0, 0.4))
        self.assertEqual(c["b_change_vs_a_pct"]["run_km"], -60.0)

    def test_data_coverage(self):
        c = self.t.data_coverage("2026-03-01", "2026-03-17")["measurements"]
        self.assertEqual(c["DailyStats"]["days_with_data"], 17)
        self.assertEqual(c["HeartRateIntraday"]["days_with_data"], 1)
        self.assertEqual(c["ActivityLap"]["days_with_data"], 1)
        self.assertEqual(c["VO2_Max"], {"days_with_data": 0, "days_in_range": 17, "last_point": None})

    # ----- guard rails
    def test_bad_arguments_come_back_as_errors(self):
        for name, args in [("list_activities", {"start": "2026-03-01'; DROP", "end": "2026-03-02"}),
                           ("activity_detail", {"activity_id": "1 OR 1=1"}),
                           ("daily_summary", {"metric": "password", "start": "2026-03-01", "end": "2026-03-02"}),
                           ("weekly_load", {"weeks": 500}),
                           ("list_activities", {"start": "2024-01-01", "end": "2026-03-01"}),
                           ("nope", {}),
                           ("list_activities", '{"start": "2026-03-01"}')]:
            self.assertIn("error", tools.call(self.t, name, args), name)

    def test_every_query_is_logged(self):
        before = len(self.log)
        self.t.list_activities("2026-03-01", "2026-03-02")
        entry = self.log[before]
        self.assertEqual(set(entry), {"ts", "ms", "rows", "query", "error"})
        self.assertTrue(entry["query"].startswith("SELECT"))


class Analysis(WithTools):
    """The per-activity analysis: figures from the code, comment checked."""
    def test_facts_and_markdown(self):
        from coach import analysis
        f = analysis.facts(self.t, "1001")
        self.assertEqual((f["activity"]["distance_km"], f["activity"]["km_effort"], f["activity"]["srpe"]),
                         (10.0, 11.0, 360))
        self.assertEqual(f["zones_minutes"]["Z3"], 25.0)
        self.assertEqual(f["weekday_es"], "martes")
        self.assertEqual(f["previous_4_weeks_runs"]["count"], 1)            # 1006, the week of 23 Feb
        md = analysis.markdown(f, "Buena sesión.", "", "modelo")
        for piece in ("# Carrera — martes 2026-03-03 07:00", "| Distancia | 10 km |", "| Ritmo medio | 5:54 /km |",
                      "| RPE / sRPE | 6 / 360 |", "Z3 25 min (≥ 140)", "No es consejo médico"):
            self.assertIn(piece, md)

    def test_comment_retry_then_warning(self):
        from coach import analysis

        class Fake:
            def __init__(self, texts):
                self.texts = list(texts)

            def chat(self, messages, **kw):
                return {"choices": [{"message": {"content": self.texts.pop(0)}}]}
        f = {"activity": {"distance_km": 10.0}}
        self.assertEqual(analysis.comment(f, Fake(["Hiciste 10 km."])), ("Hiciste 10 km.", []))
        self.assertEqual(analysis.comment(f, Fake(["Hiciste 12 km.", "Hiciste 10 km."])), ("Hiciste 10 km.", []))
        self.assertEqual(analysis.comment(f, Fake(["12 km.", "13 km."])), ("13 km.", [13.0]))


class ReadOnly(unittest.TestCase):
    def test_client_refuses_anything_but_select_and_show(self):
        r = influx.InfluxReader(URL, "reader", READ_PW)
        for q in ("DROP DATABASE GarminStats", "SELECT 1; DROP DATABASE GarminStats",
                  "CREATE USER x WITH PASSWORD 'y'", "  delete from DailyStats"):
            with self.assertRaises(influx.QueryError, msg=q):
                r.query(q)

    def test_reader_account_cannot_write(self):
        self.assertEqual(_post("/write?db=GarminStats", "x v=1", "reader", READ_PW), 403)

    def test_row_cap(self):
        r = influx.InfluxReader(URL, "reader", READ_PW, max_rows=5)
        with self.assertRaises(influx.QueryError):
            r.query('SELECT "restingHeartRate" FROM "DailyStats"')

    def test_only_loopback_or_unix(self):
        with self.assertRaises(ValueError):
            influx.InfluxReader("http://example.org:8086", "reader", READ_PW)


if __name__ == "__main__":
    unittest.main()
