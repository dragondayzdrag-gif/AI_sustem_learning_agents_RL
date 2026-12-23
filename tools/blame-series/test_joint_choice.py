"""Проверки границ выборок и принятия решения при выборе общего профиля."""
from copy import deepcopy
from fractions import Fraction
from itertools import product
from unittest import TestCase

from joint_choice import CANDIDATES, choose, fold, load_archive, minima, partition, scores


class JointChoiceTest(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = load_archive()

    def test_disjoint_coordinates_and_exact_coverage(self):
        d = self.data
        seen = []
        for seed, start, maps in product(d['seeds'], d['starts'], d['mapSets']):
            train, test = partition(d, seed, start, maps)
            for a, b in zip(zip(*train), zip(*test)):
                self.assertFalse(set(a) & set(b))
            seen.extend(test)
        self.assertCountEqual(seen, product(d["seeds"], d["starts"], d["labels"]))
        with self.assertRaises(ValueError):
            partition(d, 0, 0, d["mapSets"][0])

    def test_holdout_changes_do_not_change_selection(self):
        d = deepcopy(self.data)
        seed, start, maps = d["seeds"][0], d["starts"][-1], d["mapSets"][1]
        original = fold(d, seed, start, maps)
        for k in d["cells"]:
            if k[2] == seed or k[3] == start or k[4] in maps:
                d["cells"][k] = (7, 12, 15, 16)
        for g in CANDIDATES:
            d["times"][g, seed] = 1
        updated = fold(d, seed, start, maps)
        self.assertEqual(original["picks"], updated["picks"])
        self.assertNotEqual(original["test"], updated["test"])
        self.assertNotEqual(original["timeRatio"], updated["timeRatio"])
        self.assertEqual(original["picks"]["2000"]["balanced"], "B3")
        self.assertEqual(original["test"]["B3"], [104, 122, 249, 447])

    def test_horizon_does_not_see_later_bins(self):
        d = deepcopy(self.data)
        seed, start, maps = d["seeds"][0], d["starts"][0], d["mapSets"][0]
        train, _ = partition(d, seed, start, maps)
        a = scores(d, train, 2000)
        for key, values in d["cells"].items():
            d["cells"][key] = (*values[:2], 1000, 2000)
        self.assertEqual(scores(d, train, 2000), a)
        self.assertNotEqual(scores(d, train, 5000), scores(self.data, train, 5000))
        with self.assertRaises(ValueError):
            scores(d, train, 600)

    def test_threshold_and_ties(self):
        quality = minima({"a": [10, 10, 10, 10], "b": [10, 9, 9, 10], "c": [10, 10, 8, 10]})
        self.assertEqual(quality["b"], Fraction(9, 10))
        cost = {"a": 7, "b": 4, "c": 1}
        for bound, answer in [(None, "a"), (95, "a"), (90, "b"), (80, "c")]:
            self.assertEqual(choose(quality, cost, bound), answer)
        self.assertEqual(choose({"b": .8, "c": .75}, cost, 90), "b")
        self.assertEqual(choose({"b": .8, "a": .8}, {"b": 2, "a": 2}), "a")
        with self.assertRaises(ValueError):
            minima({"a": [0, 1, 1, 1]})
