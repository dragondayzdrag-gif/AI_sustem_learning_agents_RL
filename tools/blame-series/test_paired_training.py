"""Проверки независимости двух факторов и порогов качества."""
import unittest

from paired_training import factorial_replay, retention
from train_transfer import design


class PairedTrainingTest(unittest.TestCase):
    def test_target_count_transfer_preserves_learning_settings(self):
        from train_transfer import make_profile
        left, right = design(19), design(20)
        self.assertEqual(right["defaults"]["TargetCount"], 1)
        self.assertNotIn("TargetCount", left["defaults"])
        self.assertTrue(set(left["starts"]).isdisjoint(right["starts"]))
        self.assertTrue({m for f, m in left["maps"]}.isdisjoint(m for f, m in right["maps"]))
        for field in ("samplingSeeds", "orders", "steps", "replayDrawsPerStep", "trainingSeeds", "pair"):
            self.assertEqual(left[field], right[field])
        for seed in left["trainingSeeds"]:
            for name in left["groups"]:
                a = make_profile({"TargetCount": 3}, left, name, seed, name)
                b = make_profile({"TargetCount": 3}, right, name, seed, name)
                self.assertEqual(dict(a, TargetCount=1), b)

    def test_replication_uses_distinct_cost_ceilings_and_matching_controls(self):
        from itertools import combinations
        from paired_training import architecture_batch, schedule
        cfg = design(19)
        for g, label in zip("ABCD", ((64, 32), (40, 32), (64, 16), (40, 16)), strict=True):
            settings = dict(GradientSteps=1, **cfg["defaults"], **cfg["profiles"][g])
            self.assertEqual((settings["HiddenLayers"][0], settings["BatchSize"]), label)
            self.assertEqual(schedule(settings, cfg["steps"])["copies"], list(range(2024, 81025, 1000)))
        for a, b in combinations("ABCD", 2):
            self.assertEqual(sum(order.index(a) < order.index(b) for order in cfg["orders"]), 3)
        times = dict(A=100, B=80, C=75, D=50)
        cfg["trainMs"] = {f"{g}-seed{s}": t for g, t in times.items() for s in cfg["trainingSeeds"]}
        scores = dict(A=100, B=90, C=120, D=100)
        arms = {g + "/normalized:1.8": [dict(trainSeed=seed, family=f, mapSeed=m, captures=score,
                                           tailCaptures=3, bins=[1] * 40)
                                      for f, m in cfg["maps"] for seed in cfg["trainingSeeds"]]
                for g, score in scores.items()}
        arms["uniform"] = [dict(family=f, captures=5) for f in range(3)]
        result = architecture_batch(arms, cfg)
        self.assertEqual(result["interactionBySeed"], [-10] * 6)
        self.assertTrue(all(c["criterionMet"] for c in result["comparisons"].values()))
        self.assertFalse(result["smallBatchArchitecture"]["criterionMet"])
        for s in cfg["trainingSeeds"]:
            cfg["trainMs"][f"D-seed{s}"] = 51
        result = architecture_batch(arms, cfg)
        self.assertFalse(result["comparisons"]["D"]["criterionMet"])
        self.assertTrue(result["criterionMet"])

    def test_batch_plans_align_replay_and_target_updates(self):
        from paired_training import schedule, verify_draws
        cfg = dict(design(18), round=18)
        self.assertEqual(len({tuple(block) for block in cfg["orders"]}), 6)
        for g, count, reserve, first in [("A", 20224, 1974272, 1028), ("B", 20224, 2297856, 1028),
                                         ("C", 10112, 2297856, 1032)]:
            s = dict(GradientSteps=1, **cfg["defaults"], **cfg["profiles"][g])
            actual = schedule(s, 81920)
            self.assertEqual(actual["copies"], list(range(2024, 81025, 1000)))
            self.assertEqual(actual["first"], first)
            self.assertEqual(actual["updates"], count)
            record = dict(totalUpdates=count, replayDrawsPerStep=32, extraReplayDraws=reserve)
            verify_draws(cfg, s, record)
            with self.assertRaises(ValueError):
                verify_draws(cfg, s, dict(record, extraReplayDraws=reserve-1))
            with self.assertRaises(ValueError):
                verify_draws(cfg, dict(s, TargetUpdateInterval=300), record)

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
