"""Проверка отсутствия общих стартов при выборе и проверке ручных сетей."""
from fractions import Fraction
from unittest import TestCase

from manual_split import ensure_block, report, split_score


class SplitTest(TestCase):
    def test_ties_and_unseen_starts(self):
        early = {"a": [3, 2, 0, 0, 0], "b": [4, 1, 9, 9, 9], "c": [0, 0, 0, 0, 0]}
        late = {"a": [0, 0, 1, 1, 1], "b": [0, 0, 2, 2, 2], "c": [0, 0, 0, 0, 0]}
        result = split_score(early, late, [0, 1])
        self.assertEqual(result["leaders"], ["a", "b"])
        self.assertEqual(result["chosen"], Fraction(9, 2))
        self.assertEqual(result["probabilityBest"], Fraction(1, 2))
        self.assertEqual(result["random"], 3)
        early["c"][4] = 999
        late["c"][0] = 999
        self.assertEqual(result, split_score(early, late, [0, 1]))
        for invalid in ([], [1, 1], [5], [0, 1, 2, 3, 4]):
            with self.assertRaises(ValueError):
                split_score(early, late, invalid)

    def test_checked_window(self):
        valid = dict(after=0, through=100000, episodes=50, hits=1, score=1,
                     hitsByStart=[1, 0, 0, 0, 0], scoreByStart=[1, 0, 0, 0, 0])
        ensure_block(valid, 0, 100000)
        for change in (dict(episodes=51), dict(through=500000), dict(score=99),
                       dict(hitsByStart=[0, 1, 0, 0, 0])):
            with self.assertRaises(ValueError):
                ensure_block({**valid, **change}, 0, 100000)

    def test_all_splits_and_cost_of_early_choice(self):
        obs = report()
        for horizon, windows in obs["results"].items():
            for variants in windows.values():
                for m in variants.values():
                    self.assertEqual([v["count"] for v in m.values()], [5, 10, 10, 5])
                    for group in m.values():
                        for case in group["details"]:
                            self.assertFalse(set(case["selection"]) & set(case["validation"]))
                            self.assertEqual(("E143" in case["candidateScores"]), horizon == "2000000")
        runs = obs["results"]["2000000"]
        self.assertEqual(runs["100000"]["hits"]["2"]["chosen"], 775)
        self.assertEqual(runs["500000"]["score"]["2"]["chosen"], 930.5)
        later = runs["500000"]["hits"]["2"]
        self.assertEqual(later["chosen"], later["best"])
        self.assertTrue(all(r["leaders"] == ["E134"] for r in later["details"]))
        self.assertLess(obs["withoutProfile"]["E134"]["hits"]["2"]["probabilityBest"], .6)
