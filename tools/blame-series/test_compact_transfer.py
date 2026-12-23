"""Пороговые проверки для 041–042. Синтетические заезды не содержат результатов экспериментов."""
from copy import deepcopy
from itertools import permutations
import unittest

from compact_transfer import contrast, sensitivity, SHAPES
from network_depth import geometry
from recovery import ADAPTIVE, CONTROL
from train_transfer import design


def fixture():
    cfg = design(41)
    cfg.update(round=41, trainMs={f"{g}-seed{s}": 100 if g == "A" else 80
                                 for g in cfg["groups"] for s in cfg["trainingSeeds"]})
    arms = {}
    for g in cfg["groups"]:
        for m in CONTROL, ADAPTIVE:
            name = g + "/" + m
            # Все сравнения на пороге 90 %, кроме E и фиксированной политики D.
            value = 100 if g == "A" else 90 if g == "D" and m == ADAPTIVE else 89
            arms[name] = [dict(arm=name, trainSeed=s, mapSeed=k, family=f, start=t,
                               captures=value, tailCaptures=value, bins=[0] * 39 + [value])
                          for s in cfg["trainingSeeds"] for f, k in cfg["maps"] for t in cfg["starts"]]
    arms["uniform"] = [dict(family=f, mapSeed=k, start=t, captures=1)
                       for f, k in cfg["maps"] for t in cfg["starts"]]
    return cfg, arms


class CompactTransferTest(unittest.TestCase):
    def test_only_controls_known_by_registration(self):
        from compact_forecast import estimates, forecasts
        rows = forecasts()
        self.assertEqual(len(rows), 2)
        for i, record in enumerate(rows):
            self.assertEqual(record["sources"], [x+i for x in (19, 23, 25, 27, 31, 33, 35)])
            self.assertEqual(len(record["rows"]), len(design(41+i)["forecastArms"]))
        with self.assertRaises(ValueError):
            estimates(41, {"three": {"sources": [19, 23, 25, 27, 31, 33, 41]}})

    def test_paired_conditions_and_shape(self):
        a, b = design(41), design(42)
        self.assertEqual(a["defaults"]["TargetCount"], 3)
        self.assertEqual(b["defaults"]["TargetCount"], 1)
        self.assertEqual((a["evaluationTargets"], b["evaluationTargets"]), (3, 1))
        self.assertEqual({**a, "defaults": b["defaults"], "evaluationTargets": 1}, b)
        self.assertEqual(set(map(tuple, a["orders"])), set(permutations("ADE")))
        self.assertEqual(len(a["orders"]), 6)
        self.assertEqual([geometry(h)["parameters"] for h in SHAPES.values()], [6981, 4581, 5637])
        self.assertEqual(a["pair"], ["A/" + ADAPTIVE, "D/" + ADAPTIVE])
        self.assertEqual(a["forecastArms"], [g + "/" + m for g in "ADE" for m in (CONTROL, ADAPTIVE)])

    def test_time_and_relative_score(self):
        cfg, arms = fixture()
        observed = contrast(arms, cfg, ADAPTIVE)
        self.assertTrue(observed["criterionMet"])
        self.assertFalse(observed["comparisons"]["E"]["criterionMet"])
        self.assertFalse(contrast(arms, cfg, CONTROL)["criterionMet"])
        for s in cfg["trainingSeeds"][:3]:
            cfg["trainMs"][f"D-seed{s}"] = 80.01
        self.assertFalse(contrast(arms, cfg, ADAPTIVE)["criterionMet"])
        cfg, arms = fixture()
        row = next(r for r in arms["D/" + ADAPTIVE] if r["family"])
        row.update(captures=89, tailCaptures=89, bins=[0]*39 + [89])
        self.assertFalse(contrast(arms, cfg, ADAPTIVE)["criterionMet"])

    def test_drop_two_maps_preserves_weight_and_order(self):
        cfg, arms = fixture()
        left = arms["A/" + ADAPTIVE]
        right = deepcopy(arms["D/" + ADAPTIVE])
        for r in right:
            r["captures"] = 180 if r["family"] == 2 else 0
        checks = sensitivity(left, right, cfg["maps"])
        self.assertEqual(len({tuple(d["omitted"]) for d in checks}), 6)
        self.assertTrue(all(d["threshold"] and d["base"] == 100 and d["candidate"] == 90 for d in checks))
        with self.assertRaises(ValueError):
            sensitivity(left, [r for r in right if r["family"] != 1], cfg["maps"])
        with self.assertRaises(ValueError):
            sensitivity(left, right, cfg["maps"][:-1])
