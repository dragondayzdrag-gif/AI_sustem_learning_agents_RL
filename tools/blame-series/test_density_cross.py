"""Границы переноса по плотности целей."""
import unittest

from density_cross import comparison, forecasts, prior, references
from train_transfer import design


class DensityTest(unittest.TestCase):
    def test_swap_only_evaluation_density(self):
        for n in (45, 46):
            s, h = references(n)
            cfg = design(n)
            trained = design(s)
            del trained["orders"]
            native, _, checksum = prior(h)
            self.assertEqual(cfg, dict(trained, sourceRound=s, nativeConclusion=checksum,
                                       evaluationTargets=native["evaluationTargets"]))
            self.assertEqual(cfg["evaluationTargets"], 1 if n == 45 else 3)
            self.assertNotEqual(cfg["defaults"]["TargetCount"], cfg["evaluationTargets"])
            self.assertEqual(cfg["maps"], native["maps"])
            self.assertEqual(cfg["starts"], native["starts"])
        with self.assertRaises(ValueError):
            references(44)

    def test_nonnegative_forecasts_and_direction(self):
        for prediction in forecasts():
            self.assertEqual(len(prediction["rows"]), 8)
            self.assertTrue(all(x > 0 and 0 <= y <= 144 for x, y in prediction["rows"]))

    def test_counterfactual_retention(self):
        def model(goals):
            return dict(means=[x / 24 for x in goals], totals=goals, count=144,
                        goals=sum(goals), allGoals=sum(goals), late=100, active=2500)
        a, b = model([100]*6), model([90]*6)
        self.assertTrue(comparison(a, b)["retained"])
        self.assertLess(comparison(a, b)["mean"], 0)
        b = model([89]*3+[120]*3)
        self.assertFalse(comparison(a, b)["retained"])
        self.assertGreater(comparison(a, b)["mean"], 0)
