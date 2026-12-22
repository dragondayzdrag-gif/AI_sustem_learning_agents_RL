"""Проверки независимости двух факторов и порогов качества."""
import unittest

from paired_training import factorial_replay, retention
from train_transfer import design


class PairedTrainingTest(unittest.TestCase):
    def test_retention_uses_percentage_points_and_nonempty_pairs(self):
        a = dict(count=144, totals=[100] * 6, allGoals=800, goals=600, late=80, active=3000)
        b = dict(count=144, totals=[90] * 6, allGoals=720, goals=540, late=73, active=2712)
        self.assertTrue(retention(a, b)["retained"])
        for field in ("allGoals", "goals", "late", "active"):
            self.assertFalse(retention(a, dict(b, **{field: b[field] - 1}))["retained"])
        self.assertFalse(retention(dict(a, totals=[100] * 3 + [0] * 3), b)["retained"])

    def test_factorial_sign_and_timing(self):
        cfg = design(16)
        cfg["trainMs"] = {f"{g}-seed{s}": 95 if g == "B" else 100
                          for s in cfg["trainingSeeds"] for g in cfg["groups"]}
        self.assertEqual(len({tuple(sorted(x.items())) for x in cfg["profiles"].values()}), 4)
        scores = dict(A=100, B=90, C=110, D=130)
        arms = {g + "/" + mode: [dict(trainSeed=seed, family=f, mapSeed=m, captures=scores[g],
                                      tailCaptures=3, bins=[1] * 40)
                                  for f, m in cfg["maps"] for seed in cfg["trainingSeeds"]]
                for g in scores for mode in cfg["modes"] if mode != "uniform"}
        r = factorial_replay(arms, cfg, True)
        self.assertTrue(r["criterionMet"])
        self.assertEqual(r["medianTimeRatio"], .95)
        self.assertEqual(r["interaction"], 30)
        self.assertEqual(list(r["excludingMap"].values()), [-10] * 8)
        self.assertEqual(r["adaptiveWins"], 0)
        self.assertTrue(all(r["removeShaping"].values()))
        self.assertFalse(factorial_replay(arms, cfg, False)["criterionMet"])
        for seed in cfg["trainingSeeds"][:4]:
            cfg["trainMs"][f"B-seed{seed}"] = 96
        self.assertFalse(factorial_replay(arms, cfg, True)["criterionMet"])


if __name__ == "__main__":
    unittest.main()
