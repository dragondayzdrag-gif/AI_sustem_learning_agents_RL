"""Проверка влияния выбора пар. Никаких новых обучений."""
from itertools import product
import unittest

from pairing_sensitivity import joint, sensitivity, sums


class SensitivityTest(unittest.TestCase):
    def test_equal_totals_are_distinct_experiments(self):
        z = sensitivity([100] * 6, [90] * 6)
        self.assertEqual(z["histogram"], [0] * 6 + [720])
        self.assertEqual(z["atLeastFour"], 720)
        self.assertEqual(z["crossPairs"], 36)
        self.assertEqual(sensitivity([0] * 6, [100] * 6)["paired"], 0)

    def test_order_changes_only_the_registered_count(self):
        a = [10, 10, 10, 100, 100, 100]
        b = [9, 9, 9, 90, 90, 90]
        x, y = sensitivity(a, b), sensitivity(a, b[::-1])
        self.assertEqual((x["paired"], y["paired"]), (6, 3))
        self.assertEqual(x["histogram"], y["histogram"])
        self.assertEqual(x["histogram"], [0, 0, 0, 36, 324, 324, 36])
        self.assertEqual(x["atLeastFour"], 684)
        self.assertEqual(x["crossPairs"], 27)

    def test_one_assignment_across_two_sets(self):
        a = dict(seeds=list(range(6)), pairs={"x": sensitivity([1]*3 + [10]*3, [1]*3 + [10]*3)})
        b = dict(seeds=list(range(6)), pairs={"x": sensitivity([1]*3 + [10]*3, [10]*3 + [1]*3)})
        self.assertEqual(joint(a, a, "x"), 684)
        self.assertEqual(joint(a, b, "x"), 648)
        with self.assertRaises(ValueError):
            joint(a, dict(b, seeds=list(reversed(range(6)))), "x")

    def test_require_complete_comparable_inputs(self):
        for bad in ([2]*5, [3]*5+[True], [3]*5+[-1]):
            with self.assertRaises(ValueError):
                sensitivity([1]*6, bad)
        cfg = {"trainingSeeds": list(range(6)), "maps": [(1+i//4, i) for i in range(8)],
               "starts": [11, 12, 13]}
        rows = [dict(arm="A", trainSeed=s, mapSeed=m, start=k, family=f, captures=s)
                for s, (f, m), k in product(cfg["trainingSeeds"], cfg["maps"], cfg["starts"])]
        self.assertEqual(sums(rows[::-1], cfg, "A"), [s * 24 for s in range(6)])
        for bad in (rows[:-1], [rows[1], *rows[1:]], rows + rows[:1]):
            with self.assertRaises(ValueError):
                sums(bad, cfg, "A")
