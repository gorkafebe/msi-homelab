"""Offline tests of the host side: state, RPE wait, quiet hours, pushes, homelab-log."""
import datetime as dt
import unittest

import logbook
import pipeline as P

D = dt.date(2026, 3, 18)
NOW = 1_000_000.0


def act(aid, date, rpe=None, sport="running"):
    return {"id": aid, "date": date, "sport": sport, "rpe": rpe}


class Decide(unittest.TestCase):
    def test_first_pass_only_records(self):
        state, ids, rem = P.decide({}, [act("1", "2026-03-17")], NOW, D)
        self.assertEqual((ids, rem, state["activities"]["1"]["status"]), ([], 0, "skipped"))

    def test_new_activity_waits_for_rpe_and_reminds(self):
        state = {"initialized": True}
        state, ids, rem = P.decide(state, [act("2", "2026-03-18")], NOW, D)
        self.assertEqual((ids, rem, state["activities"]["2"]["status"]), ([], 1, "waiting"))
        # RPE logged -> analysed at the next pass
        _, ids, rem = P.decide(state, [act("2", "2026-03-18", rpe=6)], NOW + 900, D)
        self.assertEqual((ids, rem), (["2"], 0))

    def test_without_rpe_after_12_hours(self):
        state = {"initialized": True}
        state, _, _ = P.decide(state, [act("3", "2026-03-18")], NOW, D)
        _, ids, _ = P.decide(state, [act("3", "2026-03-18")], NOW + 11 * 3600, D)
        self.assertEqual(ids, [])
        _, ids, _ = P.decide(state, [act("3", "2026-03-18")], NOW + 12 * 3600, D)
        self.assertEqual(ids, ["3"])

    def test_rpe_already_there_no_reminder(self):
        _, ids, rem = P.decide({"initialized": True}, [act("4", "2026-03-18", rpe=5)], NOW, D)
        self.assertEqual((ids, rem), (["4"], 0))

    def test_old_activities_of_a_bulk_load_are_skipped(self):
        state, ids, rem = P.decide({"initialized": True}, [act("5", "2026-03-01")], NOW, D)
        self.assertEqual((ids, rem, state["activities"]["5"]["status"]), ([], 0, "skipped"))

    def test_done_is_not_analysed_again(self):
        state = {"initialized": True, "activities": {"6": {"status": "done", "first_seen": 0}}}
        self.assertEqual(P.decide(state, [act("6", "2026-03-18", rpe=5)], NOW, D)[1], [])


class Pushes(unittest.TestCase):
    def test_quiet_hours(self):
        self.assertEqual([h for h in range(24) if P.quiet(h)], [0, 1, 2, 3, 4, 5, 6, 23])

    def test_flush_merges_and_waits_out_the_night(self):
        sent = []
        state = {}
        P.queue(state, "ready")
        P.queue(state, "ready")
        P.queue(state, "reminder")
        self.assertEqual(P.flush(state, "https://ntfy.example/t", 23, lambda *a: sent.append(a)), [])
        self.assertEqual(len(state["outbox"]), 3)                      # kept for the morning
        self.assertEqual(P.flush(state, "https://ntfy.example/t", 7, lambda *a: sent.append(a)),
                         ["reminder", "ready"])
        self.assertEqual([t for _, _, t in sent],
                         [P.TEXTS["reminder"][1], P.TEXTS["ready"][1] + " (2)"])
        self.assertEqual(state["outbox"], [])

    def test_no_url_no_queue(self):
        state = {}
        P.queue(state, "ready")
        self.assertEqual((P.flush(state, "", 12), state["outbox"]), ([], []))

    def test_texts_hold_no_data(self):
        for title, text in P.TEXTS.values():
            self.assertNotRegex(title + text, r"\d")


class Log(unittest.TestCase):
    state = {"activities": {"10": {"status": "done", "date": "2026-03-16"},
                            "11": {"status": "waiting", "date": "2026-03-17"},
                            "12": {"status": "waiting", "date": "2026-03-18"}}}

    def test_rpe_goes_to_the_newest_waiting(self):
        e = logbook.entry(["rpe", "7"], self.state, D, "t")
        self.assertEqual((e["activity_id"], e["rpe"]), ("12", 7))
        self.assertEqual(logbook.entry(["rpe", "4", "11"], self.state, D, "t")["activity_id"], "11")

    def test_sessions(self):
        e = logbook.entry(["bici", "90", "7"], self.state, D, "t")
        self.assertEqual((e["sport"], e["date"], e["minutes"], e["rpe"]), ("cycling", "2026-03-18", 90, 7))
        self.assertEqual(logbook.entry(["fuerza", "45", "5", "ayer"], self.state, D, "t")["date"], "2026-03-17")
        self.assertEqual(logbook.entry(["gimnasio", "45", "5", "2026-03-10"], self.state, D, "t")["sport"], "strength")

    def test_manual_run(self):
        e = logbook.entry(["carrera", "12,5", "70", "6", "ayer", "+400"], self.state, D, "t")
        self.assertEqual((e["sport"], e["date"], e["distance_km"], e["elevation_gain_m"], e["minutes"], e["rpe"]),
                         ("running", "2026-03-17", 12.5, 400, 70, 6))
        e = logbook.entry(["carrera", "8", "45", "4"], self.state, D, "t")
        self.assertEqual((e["date"], e["elevation_gain_m"]), ("2026-03-18", None))
        for argv in (["carrera", "x", "45", "4"], ["carrera", "8", "45"], ["carrera", "8", "45", "4", "+x"]):
            with self.assertRaises(logbook.Usage, msg=argv):
                logbook.entry(argv, self.state, D, "t")

    def test_bad_input(self):
        for argv in (["rpe", "11"], ["rpe", "0"], ["bici", "90"], ["otro", "x", "7"],
                     ["fuerza", "45", "5", "mañana"], ["fuerza", "45", "5", "2026-03-19"], ["nadar", "30", "5"], []):
            with self.assertRaises(logbook.Usage, msg=argv):
                logbook.entry(argv, self.state, D, "t")
        with self.assertRaises(logbook.Usage):
            logbook.entry(["rpe", "7"], {"activities": {}}, D, "t")


if __name__ == "__main__":
    unittest.main()


class Planner(unittest.TestCase):
    def test_next_monday(self):
        import planner
        self.assertEqual(planner.next_monday(dt.date(2026, 12, 6)), dt.date(2026, 12, 7))    # Sunday
        self.assertEqual(planner.next_monday(dt.date(2026, 12, 7)), dt.date(2026, 12, 14))   # Monday
        self.assertEqual(planner.next_monday(dt.date(2026, 12, 1)), dt.date(2026, 12, 7))    # Tuesday

    def test_push_text_holds_no_data(self):
        import planner
        self.assertNotRegex("".join(planner.PLAN_TEXT), r"\d")

    def test_existing_plan_is_kept(self):
        import json
        import os
        import tempfile
        import planner
        with tempfile.TemporaryDirectory() as d:
            old = planner.C.PLANS
            planner.C.PLANS = d
            try:
                monday = dt.date(2026, 12, 7)
                self.assertIsNone(planner.existing(monday))
                with open(os.path.join(d, "2026-12-07.md"), "w") as f:
                    f.write("# plan")
                self.assertIsNone(planner.existing(monday))           # needs its .json too
                with open(os.path.join(d, "2026-12-07.json"), "w") as f:
                    json.dump({"cautious": False}, f)
                path, plan = planner.existing(monday)
                self.assertEqual((os.path.basename(path), plan["cautious"]), ("2026-12-07.md", False))
            finally:
                planner.C.PLANS = old

    def test_plan_content_only_when_opted_in(self):
        import planner
        sent = []
        old = planner.P.post
        planner.P.post = lambda url, title, text: sent.append((title, text))
        try:
            plan = {"monday": "2026-12-07", "phase": "base", "phase_week": None, "phase_weeks": None,
                    "deload": False, "weeks_to_race": 18, "planned_km": 24.5, "planned_climb_m": 500,
                    "planned_run_minutes": 185, "cautious": False, "signal_reasons": [],
                    "days": [{"date": f"2026-12-{7 + i:02d}", "sessions": []} for i in range(7)]}
            planner.push({"COACH_NTFY_URL": "https://ntfy.example/t"}, plan)
            self.assertEqual([t for t, _ in sent], ["Entrenamiento"])              # off by default
            sent.clear()
            planner.push({"COACH_NTFY_URL": "https://ntfy.example/t", "COACH_NTFY_PLAN_CONTENT": "yes"}, plan)
            self.assertEqual([t for t, _ in sent], ["Entrenamiento", "Plan de la semana"])
            self.assertIn("Semana 7 dic", sent[1][1])
            sent.clear()
            self.assertFalse(planner.push({}, plan))                               # no topic: nothing
            self.assertEqual(sent, [])
        finally:
            planner.P.post = old


class Energy(unittest.TestCase):
    def test_compute(self):
        import energy
        # 30 s window, 630 J -> 21 W average; idle 4 W; a 40 s job -> (21 - 4) x 40 = 680 J added
        self.assertEqual(energy.compute((100.0, 1000.0), (130.0, 1630.0), 4.0, 40.0), (30.0, 21.0, 680.0))
        self.assertEqual(energy.compute((100.0, 1000.0), (100.0, 1000.0), 4.0, 10.0), (None, None, None))
        self.assertEqual(energy.compute((100.0, 9000.0), (130.0, 10.0), 4.0, 30.0), (None, None, None))   # wrap
        self.assertEqual(energy.compute(None, (130.0, 10.0), 4.0, 30.0), (None, None, None))
        self.assertEqual(energy.compute((100.0, 0.0), (130.0, 30.0), 4.0, 30.0)[2], 0.0)   # never negative

    def test_counters_round_trip(self):
        import os
        import tempfile
        import energy
        rec = {"kind": "ask", "jobs": 1, "seconds": 20.0, "added_j": 500.0, "cost_eur": 0.00003, "ts": 1000}
        text = energy.counters_text({}, rec)
        self.assertIn('homelab_coach_jobs_total{kind="ask"} 1', text)
        self.assertIn('homelab_coach_energy_joules_total{kind="ask"} 500', text)
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "coach.prom")
            with open(p, "w") as f:
                f.write(text)
            again = energy.counters_text(energy.read_counters(p), dict(rec, kind="ask", ts=2000))
        self.assertIn('homelab_coach_jobs_total{kind="ask"} 2', again)
        self.assertIn('homelab_coach_job_seconds_total{kind="ask"} 40', again)
        self.assertIn('homelab_coach_last_job_timestamp_seconds{kind="ask"} 2000', again)
        # an unmeasured job counts as a job, adds no energy
        third = energy.counters_text({("homelab_coach_jobs_total", "plan"): 1.0},
                                     {"kind": "plan", "jobs": 1, "seconds": 60.0, "added_j": None,
                                      "cost_eur": None, "ts": 3})
        self.assertIn('homelab_coach_jobs_total{kind="plan"} 2', third)
        self.assertNotIn("homelab_coach_energy_joules_total", third)

    def test_month_summary(self):
        import energy
        ts = int(dt.datetime(2026, 12, 3, 12).timestamp())
        recs = [{"ts": ts, "kind": "ask", "jobs": 1, "seconds": 30, "added_j": 3600, "cost_eur": 0.0002},
                {"ts": ts, "kind": "ask", "jobs": 1, "seconds": 30, "added_j": None, "cost_eur": None},
                {"ts": ts, "kind": "analysis", "jobs": 2, "seconds": 60, "added_j": 7200, "cost_eur": 0.0004},
                {"ts": int(dt.datetime(2026, 11, 3).timestamp()), "kind": "ask", "jobs": 1, "seconds": 1,
                 "added_j": 1, "cost_eur": 0}]
        s = energy.summary(recs, "2026-12")
        self.assertEqual((s["ask"]["jobs"], s["ask"]["added_wh"], s["ask"]["measured"]), (2, 1.0, 1))
        self.assertEqual((s["analysis"]["jobs"], s["analysis"]["added_wh"]), (2, 2.0))
        self.assertNotIn("plan", s)
