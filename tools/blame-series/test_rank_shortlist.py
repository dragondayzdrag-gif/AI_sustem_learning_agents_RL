"""Проверки разделения заездов, ничьих и воспроизводимости отбора по короткой игре."""
from unittest import TestCase

from rank_shortlist import calculate, compare, outcomes, partitions, ranks, spearman, summarize


class RankShortlistTests(TestCase):
    def test_tied_ranks_and_selection(self):
        self.assertEqual(ranks([4, 1, 4, 2]), [3.5, 1, 3.5, 2])
        self.assertAlmostEqual(spearman([4, 1, 4], [2, 5, 2]), -1)
        self.assertIsNone(spearman([4, 4, 4], [1, 2, 3]))
        scores = [8, 8, 3]
        future = [(12, 0, 0.4), (0, 1, 0.8), (9, 0, 0.3)]
        result = compare(scores, future)
        self.assertEqual(result, compare(scores[::-1], future[::-1]))
        self.assertEqual(result["hit"], 0.5)
        self.assertEqual(result["aboveMean"], 0.5)
        self.assertEqual(result["selectedGoals"], 6)
        self.assertEqual(result["gainGoals"], -1)
        self.assertEqual(result["selectedLate"], 0.5)
        summary = summarize([result, compare([2, 2, 2], future)])
        self.assertEqual(summary["rhoGoalsCount"], 1)
        self.assertEqual(summary["rhoGoals"], result["rhoGoals"])

    def test_last_quarter(self):
        # Один захват до шага 15 001 и один после него позднего успеха не дают.
        cases = {1: [0] * 29 + [1, 1] + [0] * 9, 2: [0] * 39 + [2]}
        self.assertEqual(outcomes(cases, [1, 2]), (2, 0.5, 3 / 80))

    def test_map_and_start_separation(self):
        source = dict(maps=((1, 2, 3, 4), (5, 6, 7, 8)), starts={11, 12, 13})
        splits = list(partitions(source, source, 1, True))
        self.assertEqual(len(splits), 48)
        for valid, test in splits:
            self.assertEqual((len(valid), len(test)), (4, 6))
            for axis in (0, 1):
                self.assertTrue({k[axis] for k in valid}.isdisjoint(k[axis] for k in test))
        for other in (dict(source, starts={21, 22, 23}), dict(source, maps=((21,), (22,)))):
            with self.assertRaises(ValueError):
                list(partitions(source, other, 1, False))

    def test_public_results(self):
        data = calculate()
        self.assertEqual(data["checkpoints"], 114)
        self.assertEqual(data["within"]["profiles"], 19)
        scores = data["within"]["metrics"]
        self.assertEqual(set(scores), {"train", "500", "1000", "2000", "20000"})
        self.assertAlmostEqual(scores["500"]["gainGoals"], 25.2590460526)
        self.assertAlmostEqual(scores["train"]["gainGoals"], 6.475877193, places=4)
        self.assertAlmostEqual(data["disjointStarts"]["metrics"]["500"]["rhoGoals"], 0.3699240694)
        by_maps = data["transfer"]["019->022"]["byMaps"]
        for size, horizon, splits in ((8, "500", 1), (4, "1000", 36), (2, "2000", 16)):
            self.assertEqual(by_maps[size]["splits"], splits)
            self.assertEqual(by_maps[size]["validationStepsPerModel"][horizon], 12000)
        self.assertEqual(by_maps[8]["selectedSeeds"]["500"], {"A": [745], "B": [745], "C": [746], "D": [745]})
        self.assertAlmostEqual(by_maps[8]["uniform"]["late"], 20 / 24)
        self.assertAlmostEqual(by_maps[8]["metrics"]["500"]["selectedGoals"], 225.802083333)
        self.assertEqual(data["transfer"]["020->022"]["byMaps"][8]["sourceTargets"], 1)
