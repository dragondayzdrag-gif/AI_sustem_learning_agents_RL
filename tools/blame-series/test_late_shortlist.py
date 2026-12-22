"""Контрпримеры и сверка открытых заездов для отбора сети по восьми картам."""
from itertools import product
from unittest import TestCase

from late_shortlist import calculate, choose, outcomes, summarize, trial


class LateShortlistTests(TestCase):
    def test_scoring_rules(self):
        early = {i: [0] * 8 for i in range(6)}
        early[0] = [19] + [0] * 7
        early[1] = [1] * 8
        early[2] = [2] * 7 + [0]
        self.assertEqual(choose(early), dict(random=list(range(6)), sum=[0], coverage=[1], product=[2]))
        early[3] = [1] * 7 + [2]
        self.assertEqual(choose(early)["coverage"], [3])

    def test_fold_excludes_validation_and_weights_ties(self):
        maps = (range(4), range(4, 8))
        models = {i: {(m, s): [0] * 40 for m, s in product(range(8), range(3))} for i in range(6)}
        for m in range(8):
            models[0][m, 0][0] = models[1][m, 0][0] = 3
            models[0][m, 0][-1] = 100
            models[1][m, 1][-1] = models[1][m, 2][-1] = 2
            models[2][m, 1][0] = 200
        fold = trial(models, maps, [0], [1, 2])
        selected = fold[0]["sum"]
        self.assertTrue(selected["tied"])
        self.assertEqual(selected["goals"], 1)
        self.assertEqual(selected["failure"], 0.5)
        self.assertEqual(fold[0]["random"]["failure"], 5 / 6)
        self.assertIsNone(summarize([fold])["warning"]["riskFlagged"])
        with self.assertRaises(ValueError):
            trial(models, maps, [0], [0, 1])

    def test_failure_is_not_always_empty(self):
        stats = outcomes([0] * 29 + [4, 1] + [0] * 9)
        self.assertEqual((stats["failure"], stats["empty"]), (1, 0))
        self.assertEqual(outcomes([0] * 30 + [2] + [0] * 9)["failure"], 0)

    def test_public_data(self):
        result = calculate()
        self.assertEqual(result["checkpoints"], 138)
        primary = result["oneStart"]
        self.assertEqual(set(primary["rounds"]), {16, 17, 18, 19, 20, 23})
        self.assertEqual(primary["overall"]["folds"], 69)
        summary = primary["overall"]["rules"]
        self.assertAlmostEqual(summary["sum"]["goals"], 141.95606884058)
        self.assertAlmostEqual(summary["random"]["failure"], 0.40760869565)
        self.assertEqual(summary["coverage"]["changed"], 9)
        self.assertEqual(summary["product"]["changed"], 16)
        self.assertAlmostEqual(primary["overall"]["warning"]["recall"], 17.5 / 458.5)
        double = result["twoStarts"]["overall"]
        self.assertEqual(double["rules"]["coverage"]["changed"], 0)
        self.assertEqual(double["warning"]["flagged"], 0)
