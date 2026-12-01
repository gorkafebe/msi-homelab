"""Offline tests of coach.plan: every week to the race is valid, whatever the
history and the shape of the week, and the validator catches plans that
break the rules. Profiles here are invented."""
import copy
import datetime as dt
import unittest

from coach import plan as P

RACE = {"name": "Carrera de prueba", "date": "2027-04-18", "distance_km": 25, "elevation_gain_m": 1595,
        "date_is_approximate": True}
DEFAULT = {"race": RACE, "current": {"km_per_week": 20}}                     # DEFAULT_WEEK
OTHER = {"race": RACE, "current": {"km_per_week": 20},                      # with another sport
         "week": {"days": ["rest", "other", "quality1", "easy", "quality2", "other", "long"],
                  "other_title": "Natación", "extra_easy_day": "sábado", "gym_day": "miércoles"}}
FIRST = dt.date(2026, 12, 7)
RACE_WEEK = dt.date(2027, 4, 12)


def season(profile, actual=lambda p: None, cautious_weeks=()):
    prev, m, out = [], FIRST, []
    while m <= RACE_WEEK:
        hist = {"previous_plans": prev, "last_week_actual": actual(prev[-1]) if prev else None,
                "last_long_run_min": None}
        p = P.build(profile, m, hist, cautious=m in cautious_weeks)
        out.append((p, list(prev)))
        prev.append(p)
        m += dt.timedelta(days=7)
    return out


class Season(unittest.TestCase):
    def check_all_valid(self, weeks):
        for p, prev in weeks:
            self.assertEqual(P.validate(p, prev), [], p["monday"])

    def test_every_history_and_shape(self):
        for profile in (DEFAULT, OTHER):
            for actual in (lambda last: None,
                           lambda last: {"runs": 4, "run_km": last["planned_km"]},
                           lambda last: {"runs": 2, "run_km": round(last["planned_km"] * 0.5, 1)}):
                self.check_all_valid(season(profile, actual))
            cw = {FIRST + dt.timedelta(weeks=6), FIRST + dt.timedelta(weeks=11)}
            weeks = season(profile, cautious_weeks=cw)
            self.check_all_valid(weeks)
            for p, _ in weeks:
                if p["cautious"]:
                    self.assertFalse(any(s.get("hard") for d in p["days"] for s in d["sessions"]))

    def test_first_and_last_week(self):
        weeks = season(DEFAULT)
        self.assertEqual((weeks[0][0]["target_km"], weeks[0][0]["phase"]), (25, "base"))    # 20 km + 5
        race_day = weeks[-1][0]["days"][6]["sessions"][0]
        self.assertEqual(race_day["title"], "CARRERA: Carrera de prueba")

    def test_half_done_progresses_from_what_was_done(self):
        weeks = season(DEFAULT, lambda last: {"runs": 2, "run_km": round(last["planned_km"] * 0.5, 1)})
        self.assertLessEqual(weeks[3][0]["target_km"], 25)

    def test_shape_with_another_sport(self):
        for p, _ in season(OTHER):
            d = p["days"]
            self.assertEqual(d[0]["sessions"], [])                                     # rest
            for i in (1, 5):
                self.assertIn("other", [s["type"] for s in d[i]["sessions"]])
            self.assertEqual(any(s["type"] == "run" for s in d[5]["sessions"]), p["phase"] != "base")
            self.assertFalse(any(s["type"] == "run" for s in d[1]["sessions"]))
            if p["days"][2]["sessions"] and p["weeks_to_race"] > 0:
                self.assertIn("gym", [s["type"] for s in d[2]["sessions"]])

    def test_phases_and_deloads(self):
        weeks = season(DEFAULT)
        self.assertEqual([p["phase"] for p, _ in weeks].count("taper"), 2)
        self.assertEqual([p["week_no"] for p, _ in weeks if p["deload"]], [4, 8, 12, 16])
        self.assertEqual(max(p["target_km"] for p, _ in weeks), 60)

    def test_bad_shapes_refused(self):
        for days in (["rest"] * 7,
                     ["rest", "quality1", "quality2", "easy", "easy", "easy", "long"],      # consecutive
                     ["rest", "quality1", "easy", "easy", "easy", "quality2", "long"],      # before long
                     ["rest", "quality1", "easy", "quality2", "easy", "easy", "nap"]):
            with self.assertRaises(ValueError, msg=days):
                P.week_shape({"week": {"days": days}})
        with self.assertRaises(ValueError):
            P.week_shape({"week": {"gym_day": "domingo"}})


class PhoneText(unittest.TestCase):
    def test_text_for_the_phone(self):
        weeks = season(OTHER)
        p = weeks[7][0]
        t = P.phone_text(p)
        self.assertTrue(t.startswith("Semana "))
        self.assertIn("Do ", t)
        self.assertIn("descanso total", t)
        self.assertNotIn(RACE["name"], t)                  # no race name
        self.assertNotIn("abr", t)                         # no race date
        self.assertTrue(t.endswith("No es consejo médico."))

    def test_long_text_is_cut(self):
        p = season(OTHER)[7][0]
        t = P.phone_text(p, limit=300)
        self.assertLessEqual(len(t.encode()), 300)
        self.assertTrue(t.endswith("(completo: homelab-plan)"))


class Validator(unittest.TestCase):
    def setUp(self):
        weeks = season(OTHER)
        self.p, self.prev = copy.deepcopy(weeks[7][0]), weeks[7][1]      # a build week
        self.assertEqual(P.validate(self.p, self.prev), [])

    def test_catches(self):
        cases = {
            "the day before the long run": lambda p: p["days"][5]["sessions"][0].update(hard=True),
            "total rest": lambda p: p["days"][0]["sessions"].append({"type": "run", "km": 5}),
            "gym only on a quality day": lambda p: p["days"][6]["sessions"].append({"type": "gym"}),
            "the other sport is missing": lambda p: p["days"][1].update(sessions=[]),
            "no run on the other sport's day": lambda p: p["days"][1]["sessions"].insert(0, {"type": "run", "km": 4}),
            "over max(+10 %, +5 km)": lambda p: p.update(target_km=p["target_km"] + 20),
            "40 %": lambda p: p["days"][6]["sessions"][0].update(minutes=400),
        }
        for expect, change in cases.items():
            p = copy.deepcopy(self.p)
            change(p)
            self.assertTrue(any(expect in v for v in P.validate(p, self.prev)), expect)

    def test_three_hard_days(self):
        p = copy.deepcopy(self.p)
        p["days"][6]["sessions"][0]["hard"] = True
        self.assertTrue(any("hard days" in v for v in P.validate(p, self.prev)))


if __name__ == "__main__":
    unittest.main()
