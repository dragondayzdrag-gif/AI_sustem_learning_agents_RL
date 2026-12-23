"""Порядок чтения наборов, внешние рекомендации и границы допусков для профилей."""
from copy import deepcopy
import json
import unittest
from unittest.mock import patch

import profile_transfer as pt


class ProfileTransferTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = pt.report(26)
        cls.first = cls.data["sets"]["019-020"]
        cls.second = cls.data["sets"]["025-026"]

    def test_complete_pairs_are_the_units(self):
        self.assertEqual(self.data, json.loads(json.dumps(self.data, allow_nan=False)))
        self.assertEqual(self.data["distinctSeeds"], 12)
        self.assertEqual(self.data["forecastSets"], 1)
        self.assertEqual(self.first["forecasts"], {})
        self.assertEqual(set(self.first["evaluated"]), {"fixedA", "fixedD"})
        self.assertEqual(self.second["previousSets"], ["019-020"])
        self.assertEqual(self.second["forecasts"], pt.report(20)["nextForecasts"])
        self.assertEqual(self.first["retrospective"]["passing"], 2)
        self.assertEqual(self.second["retrospective"]["passing"], 1)
        self.assertEqual(self.second["retrospective"]["cheapest"]["plan"], pt.FIXED["fixedA"])
        self.assertTrue(all(v["tested"] == 1 for v in self.data["forward"].values()))
        self.assertFalse(any(v["fasterAndPassed"] for v in self.data["forward"].values()))

    def test_order_and_no_lookahead(self):
        events = []
        tasks = {t["round"]: deepcopy(t) for s in self.data["sets"].values() for t in s["tasks"].values()}
        # Делая D лучшей во второй паре, мы не должны менять назначения для самой пары.
        for n in (25, 26):
            tasks[n]["profiles"]["D"].update(hardRatio=3, allRatio=3, lateGain=.6)
        original = pt.recommend

        def prefix(history):
            events.append(("выбор", len(history)))
            return original(history)

        def read(n, docs):
            events.append(n)
            return tasks[n]

        with patch.object(pt, "recommend", prefix), patch.object(pt, "read_task", read):
            result = pt.report()
        self.assertEqual(events, [("выбор", 0), 19, 20, ("выбор", 1), 25, 26, ("выбор", 2)])
        self.assertEqual(result["sets"]["025-026"]["forecasts"], self.second["forecasts"])
        self.assertEqual(result["nextForecasts"]["bestAll"], pt.FIXED["fixedD"])

    def test_known_comparisons(self):
        plans = self.second["evaluated"]
        ab = plans["guarded"]
        self.assertEqual(ab["plan"], dict(three="A", one="B"))
        self.assertAlmostEqual(ab["cost"]["median"], .8651157205142559)
        self.assertNotAlmostEqual(ab["cost"]["median"], ab["cost"]["selectedMs"] / ab["cost"]["referenceMs"])
        self.assertEqual(ab["violations"], dict(three=[], one=["all", "preserved"]))
        self.assertAlmostEqual(ab["minAllRatio"], 19004 / 22436)
        self.assertAlmostEqual(plans["fixedD"]["cost"]["median"], .423373578058586)
        self.assertEqual(plans["bestLate"]["plan"], dict(three="D", one="A"))
        self.assertEqual(self.data["nextForecasts"]["guarded"], pt.FIXED["fixedA"])
        self.assertEqual(self.data["nextForecasts"]["bestHard"], dict(three="A", one="B"))
        self.assertEqual(self.data["nextForecasts"]["bestLate"], dict(three="D", one="B"))
        for s in (self.first, self.second):
            for t in s["tasks"].values():
                for name, result in t["contrasts"].items():
                    x, y = (t["profiles"][g] for g in name.split("/"))
                    self.assertAlmostEqual(result["hardRatio"], x["hardGoals"] / y["hardGoals"])
                    self.assertAlmostEqual(result["lateGain"], (x["late"] - y["late"]) / 144)

    def test_labels_and_repeated_seeds(self):
        profiles = self.data["profiles"]
        swapped = dict(A=profiles["D"], B=profiles["A"], C=profiles["B"], D=profiles["C"])
        self.assertEqual(pt.canonical(swapped), dict(A="B", B="C", C="D", D="A"))
        with self.assertRaises(ValueError):
            pt.canonical(dict(swapped, C=swapped["A"]))
        with self.assertRaises(ValueError):
            pt.canonical(dict(swapped, C=dict(swapped["C"], Epsilon=0)))
        with self.assertRaises(ValueError):
            pt._validate_pair(self.first["tasks"], [self.first["tasks"]])
        with self.assertRaises(ValueError):
            pt.report(25)

    def test_ties_and_stricter_recommendations(self):
        pair = deepcopy(self.first["tasks"])
        for task in pair.values():
            ref = task["profiles"]["A"]
            task["profiles"] = {g: deepcopy(ref) for g in "DCBA"}
        self.assertTrue(all(v == pt.FIXED["fixedA"] for v in pt.recommend([pair]).values()))
        self.assertEqual(pt._retrospective(pair)["cheapest"]["plan"], pt.FIXED["fixedA"])
        for task in pair.values():
            for g, field, speed in (("D", "late", .4), ("C", "active", .6), ("B", "all", .7)):
                p = task["profiles"][g]
                p["thresholds"][field] = False
                p.update(accepted=False, timeRatio=speed)
        plans = pt.recommend([pair])
        self.assertEqual(plans["fastScores"], pt.FIXED["fixedD"])
        self.assertEqual(plans["fastLate"], dict(three="C", one="C"))
        self.assertEqual(plans["guarded"], pt.FIXED["fixedA"])

    def test_exact_thresholds_and_shared_baseline(self):
        a = dict(hardGoals=600, allGoals=1000, hardBySeed=[100] * 6, families=[5] * 3, late=80,
                 active=4000, trainMs=[10] * 6, registeredMs=[10] * 6)
        b = dict(a, hardGoals=540, allGoals=900, hardBySeed=[91, 91, 90, 90, 89, 89], late=73, active=3712,
                 trainMs=[6] * 6, registeredMs=[7] * 6)
        result = pt._relative(a, b, [1] * 3)
        self.assertTrue(result["accepted"])
        self.assertEqual(result["preservedSeeds"], 4)
        self.assertEqual((result["timeRatio"], result["registeredTimeRatio"]), (.6, .7))
        for field in ("allGoals", "hardGoals", "late", "active"):
            self.assertFalse(pt._relative(a, dict(b, **{field: b[field] - 1}), [1] * 3)["accepted"])
        self.assertFalse(pt._relative(a, b, [1, 5, 1])["accepted"])


if __name__ == "__main__":
    unittest.main()
