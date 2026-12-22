"""Паузы в первой половине заезда и независимый признак позднего успеха."""
import unittest
from window_failures import longest_pause, summarize


class PauseTest(unittest.TestCase):
    def test_runs_must_be_contiguous(self):
        self.assertEqual(longest_pause([0, 0, 1, 0, 0, 0, 1, 0]), 3)
        self.assertEqual(longest_pause([2] * 20), 0)

    def test_no_late_leakage(self):
        row = dict(bins=[1] * 20 + [0] * 20, tailCaptures=0, maxStationaryRun=10)
        out = summarize([row])
        self.assertEqual(out["byPause"]["500"]["n"], 0)
        self.assertEqual(out["earlySuccess"], 1)
        self.assertEqual(out["stationary32"], 0)
        with self.assertRaises(ValueError):
            summarize([dict(row, bins=row["bins"][:-1])])

    def test_risk_and_recall_are_separate(self):
        a = dict(bins=[0] * 2 + [1] * 38, tailCaptures=10, maxStationaryRun=0)
        b = dict(bins=[0] * 2 + [1] * 28 + [0] * 10, tailCaptures=0, maxStationaryRun=500)
        c = dict(bins=[1] * 30 + [0] * 10, tailCaptures=0, maxStationaryRun=60)
        out = summarize([a, b, b, c, c])
        risk = out["byPause"]["1000"]
        self.assertEqual(risk["risk"], 2 / 3)
        self.assertEqual(risk["recall"], 1 / 2)
        self.assertEqual(risk["remainingRisk"], 1)
        self.assertEqual(out["stationary32"], 4)
        self.assertEqual(out["stationary500"], 2)
        self.assertIsNone(summarize([a])["byPause"]["500"]["recall"])
