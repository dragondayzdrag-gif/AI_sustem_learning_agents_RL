"""Сверка двух бюджетов при разной глубине сети."""
import unittest

from network_depth import geometry, effect, outcomes
from train_transfer import design


def fixture(d_time=80):
    cfg = design(33)
    values = {"A": 10, "B": 9, "C": 11, "D": 12}
    costs = {"A": 100, "B": 70, "C": 90, "D": d_time}
    cfg["trainMs"] = {f"{g}-seed{s}": t for g, t in costs.items() for s in cfg["trainingSeeds"]}
    arms = {}
    for g, score in values.items():
        arms[g + "/normalized:1.8"] = [dict(captures=score, family=f, mapSeed=m, trainSeed=s,
                                            tailCaptures=3, bins=[0] * 39 + [score])
                                       for s in cfg["trainingSeeds"] for f, m in cfg["maps"] for _ in cfg["starts"]]
    arms["uniform"] = [dict(captures=1, family=f) for f in range(3)]
    return cfg, arms


class NetworkDepthTest(unittest.TestCase):
    def test_geometry_matches_profiles(self):
        for n in (33, 34):
            cfg = design(n)
            self.assertEqual(cfg["pair"], ["A/normalized:1.8", "D/normalized:1.8"])
            self.assertEqual(cfg["defaults"]["TargetCount"], 3 if n == 33 else 1)
            shapes = [geometry(cfg["profiles"][g]["HiddenLayers"]) for g in "ABCD"]
            self.assertEqual([x["parameters"] for x in shapes], [6981, 4509, 7045, 4581])
            self.assertEqual([x["fullBackwardWork"] for x in shapes], [34240, 22000, 34400, 22360])
            self.assertEqual([x["reducedBackwardWork"] for x in shapes], [31808, 20480, 28320, 18408])
        self.assertEqual(geometry([9, 10, 11])["parameters"], 39 * 9 + 10 * 10 + 11 * 11 + 12 * 5)
        for widths in ([], [0], [8, False], [-3, 5]):
            with self.assertRaises(ValueError):
                geometry(widths)

    def test_paired_statistics(self):
        cfg, arms = fixture()
        result = outcomes(arms, cfg)
        self.assertTrue(result["criterionMet"])
        self.assertEqual(result["contrasts"]["D-A"]["mean"], 2)
        self.assertEqual(result["contrasts"]["C-A"]["mean"], 1)
        self.assertEqual(result["contrasts"]["D-B"]["mean"], 3)
        self.assertEqual(result["depthMean"]["mean"], 2)
        self.assertEqual(result["depthInteraction"]["interval95"], [2., 2.])
        self.assertAlmostEqual(result["relativeTimeMedian"], (80/70) / (90/100))
        self.assertEqual(set(result["depthInteraction"]["excludingMap"].values()), {2.})
        cfg, arms = fixture(81)
        result = outcomes(arms, cfg)
        self.assertTrue(result["comparisons"]["B"]["criterionMet"])
        self.assertFalse(result["criterionMet"])
        cfg["profiles"]["D"]["HiddenLayers"] = [105]
        with self.assertRaises(ValueError):
            outcomes(arms, cfg)

    def test_omitting_different_blocks(self):
        maps = {str(i): i - 4. for i in range(8)}
        result = effect([-1., -1., -1., -1., -1., 10.], range(6), maps)
        self.assertEqual(result["improvedSeeds"], 1)
        self.assertEqual(result["excludingSeed"]["5"], -1.)
        self.assertEqual(result["excludingSeed"]["1"], 1.2)
        self.assertEqual(result["excludingMap"], maps)
        with self.assertRaises(ValueError):
            effect([0.] * 6, [1] * 6, maps)
