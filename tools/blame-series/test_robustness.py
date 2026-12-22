"""Проверка раздельных интервалов для сетей и карт, порядка и стоимости архитектур."""
import itertools
import unittest

from paired_training import cheaper_models
from robustness import bootstrap, compare
from train_transfer import design


class SensitivityTest(unittest.TestCase):
    def test_strata(self):
        self.assertEqual(bootstrap([[3, 3], [7, 7]]), [5, 5])
        with self.assertRaises(ValueError):
            bootstrap([[1, 2, 3, 4, 5, 6, 7]])
        rows = [dict(arm=arm, trainSeed=s, family=f, mapSeed=f * 10 + k, start=start,
                     captures=0 if arm == "a" else 10 * s + k, bins=[1] * 40, tailCaptures=3)
                for arm, s, f, k, start in itertools.product("ab", [1, 2], [1, 2], [0, 1], [1, 2])]
        r = compare(rows, "a", "b")["captures"]
        self.assertEqual(r["seedInterval95"], [10.5, 20.5])
        self.assertEqual(r["mapInterval95"], [15, 16])
        self.assertAlmostEqual(r["withoutMap"]["10"], 15 + 2 / 3)
        with self.assertRaises(ValueError):
            compare(rows[1:], "a", "b")
        with self.assertRaises(ValueError):
            compare(rows + [rows[-1]], "a", "b")

    def test_compact_design(self):
        cfg = design(17)
        self.assertEqual(len(set(cfg["samplingSeeds"].values())), 6)
        for a, b in itertools.combinations(cfg["groups"], 2):
            self.assertEqual(sum(block.index(a) < block.index(b) for block in cfg["orders"]), 3)
        cfg["trainMs"] = {f"{g}-seed{s}": 100 if g == "wide" else 80
                          for s in cfg["trainingSeeds"] for g in cfg["groups"]}
        def records(score):
            return [dict(trainSeed=seed, family=f, mapSeed=m, captures=score, tailCaptures=3, bins=[1] * 40)
                    for f, m in cfg["maps"] for seed in cfg["trainingSeeds"]]
        arms = {g + "/normalized:1.8": records(100 if g == "wide" else 90) for g in cfg["groups"]}
        arms["uniform"] = records(12)
        self.assertTrue(cheaper_models(arms, cfg, .80)["criterionMet"])
        arms["balanced/normalized:1.8"] = records(89)
        comparison = cheaper_models(arms, cfg, .80)
        self.assertFalse(comparison["criterionMet"])
        self.assertTrue(comparison["comparisons"]["expand"]["criterionMet"])
        arms["uniform"] = records(90)
        self.assertFalse(cheaper_models(arms, cfg, .80)["comparisons"]["narrow"]["criterionMet"])


if __name__ == "__main__":
    unittest.main()
