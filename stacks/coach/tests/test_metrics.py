"""Offline tests of coach.metrics (pure functions, no InfluxDB)."""
import datetime as dt
import unittest

from coach import metrics as m

D = dt.date


class Metrics(unittest.TestCase):
    def test_km_effort(self):
        self.assertEqual(m.km_effort(20000, 800), 28.0)
        self.assertEqual(m.km_effort(10000, None), 10.0)   # missing climb counts as 0
        self.assertIsNone(m.km_effort(None, 100))

    def test_srpe(self):
        self.assertEqual(m.srpe(90, 7), 630)
        self.assertIsNone(m.srpe(90, None))
        with self.assertRaises(ValueError):
            m.srpe(60, 11)

    def test_pace(self):
        self.assertEqual(m.format_pace(m.pace_min_per_km(10000, 3540)), "5:54")
        self.assertEqual(m.format_pace(5.5), "5:30")
        self.assertIsNone(m.pace_min_per_km(0, 100))

    def test_sport(self):
        self.assertEqual(m.sport_of("trail_running"), "running")
        self.assertEqual(m.sport_of("indoor_climbing"), "climbing")
        self.assertEqual(m.sport_of("walking"), "other")
        self.assertEqual(m.sport_of(None), "other")

    def test_weeks_monday_to_sunday(self):
        self.assertEqual(m.week_start(D(2026, 3, 15)), D(2026, 3, 9))    # Sunday
        self.assertEqual(m.week_start(D(2026, 3, 16)), D(2026, 3, 16))   # Monday
        w = m.weeks_back(D(2026, 3, 18), 2)
        self.assertEqual(w, [(D(2026, 3, 9), D(2026, 3, 16)), (D(2026, 3, 16), D(2026, 3, 23))])

    def test_efficiency(self):
        self.assertEqual(m.efficiency(10000, 100, 140, 3540), 1.3317)
        self.assertIsNone(m.efficiency(10000, 100, None, 3540))
        self.assertEqual(m.sport_of("strength_training"), "strength")

    def test_days_since_rest(self):
        days = {D(2026, 3, 16), D(2026, 3, 17), D(2026, 3, 14)}
        self.assertEqual(m.days_since_rest(days, D(2026, 3, 18)), 2)
        self.assertEqual(m.days_since_rest(days, D(2026, 3, 16)), 0)

    def test_fitness_fatigue_step(self):
        # 28 days of rest then 100 a day: fitness +100/42, fatigue +100/7 on the first day,
        # form the next day = yesterday's fitness - yesterday's fatigue.
        days = [(D(2026, 1, 1) + dt.timedelta(days=i), 0 if i < 28 else 100) for i in range(60)]
        r = m.fitness_fatigue(days)
        self.assertEqual(r[28][1:], (2.4, 14.3, 0.0))
        self.assertEqual(r[29][3], -11.9)
        self.assertLess(r[-1][3], 0)                      # loading: fatigue above fitness
        self.assertEqual(m.fitness_fatigue([]), [])

    def test_fitness_fatigue_seed(self):
        # a steady 50 a day from the start: no start-up dip, form 0
        r = m.fitness_fatigue([(D(2026, 1, 1) + dt.timedelta(days=i), 50) for i in range(40)])
        self.assertEqual(r[-1][1:], (50.0, 50.0, 0.0))

    def test_clean_text(self):
        self.assertEqual(m.clean_text("Rodaje\n\x00 suave"), "Rodaje suave")
        self.assertEqual(len(m.clean_text("x" * 200)), 60)
        self.assertIsNone(m.clean_text(None))

    def test_ratio(self):
        self.assertEqual(m.ratio_to_mean(30, [20, None, 20]), 1.5)
        self.assertIsNone(m.ratio_to_mean(30, [None]))

    def _rhr(self, tail, gap=False):
        days = [(D(2026, 2, 1) + dt.timedelta(days=i), 50) for i in range(30)]
        start = days[-1][0]
        for i, v in enumerate(tail, 1):
            days.append((start + dt.timedelta(days=i + (1 if gap and i == len(tail) else 0)), v))
        return days

    def test_resting_hr_signal_fires_at_plus_7_for_3_days(self):
        s = m.resting_hr_signal(self._rhr([57, 58, 57]))
        self.assertTrue(s["fired"])
        self.assertEqual(s["baseline_bpm"], 50.0)

    def test_resting_hr_signal_needs_every_day(self):
        self.assertFalse(m.resting_hr_signal(self._rhr([57, 56, 58]))["fired"])
        self.assertFalse(m.resting_hr_signal(self._rhr([52, 57, 58]))["fired"])

    def test_resting_hr_signal_not_enough_data(self):
        self.assertIsNone(m.resting_hr_signal([(D(2026, 3, 1), 50)] * 5))
        self.assertIsNone(m.resting_hr_signal(self._rhr([57, 58, 57], gap=True)))   # not consecutive


if __name__ == "__main__":
    unittest.main()
