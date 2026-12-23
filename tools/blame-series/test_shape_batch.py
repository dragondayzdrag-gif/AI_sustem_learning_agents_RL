"""Проверка порогов опыта с двумя формами сети и двумя размерами пакета."""
from collections import Counter
from itertools import combinations
import unittest

from shape_batch import comparisons, WIDTHS
from recovery import ADAPTIVE, CONTROL
from train_transfer import design


def fixture():
    cfg = design(43)
    times = dict(A=100, B=85, E=80, F=65)
    scores = dict(A=100, B=90, E=90, F=89)
    cfg.update(round=43, trainMs={f"{g}-seed{s}": t for g, t in times.items() for s in cfg["trainingSeeds"]})
    arms = {}
    for g, value in scores.items():
        name = g + "/" + ADAPTIVE
        arms[name] = [dict(arm=name, trainSeed=s, mapSeed=k, family=f, start=t,
                           captures=value, tailCaptures=value, bins=[0] * 39 + [value])
                      for s in cfg["trainingSeeds"] for f, k in cfg["maps"] for t in cfg["starts"]]
    arms["uniform"] = [dict(family=f, mapSeed=k, start=t, captures=1)
                       for f, k in cfg["maps"] for t in cfg["starts"]]
    return cfg, arms


class ShapeBatchTest(unittest.TestCase):
    def test_orders_and_matching(self):
        a, b = design(43), design(44)
        self.assertEqual((a["evaluationTargets"], b["evaluationTargets"]), (3, 1))
        self.assertEqual({**a, "defaults": b["defaults"], "evaluationTargets": 1}, b)
        self.assertEqual(a["pair"], ["A/" + ADAPTIVE, "E/" + ADAPTIVE])
        self.assertEqual(a["forecastArms"], [g + "/" + m for g in "ABEF" for m in (CONTROL, ADAPTIVE)])
        self.assertEqual({(tuple(p["HiddenLayers"]), p["BatchSize"]) for p in a["profiles"].values()},
                         {(w, b) for w in ((64, 64), (128,)) for b in (24, 32)})
        self.assertEqual(len(a["orders"]), 6)
        for g, h in combinations(WIDTHS, 2):
            self.assertEqual(sum(row.index(g) < row.index(h) for row in a["orders"]), 3)
        for col in zip(*a["orders"], strict=True):
            self.assertEqual(sorted(Counter(col).values()), [1, 1, 2, 2])

        # Обе архитектуры при одинаковом пакете занимают каждую позицию поровну.
        for g, h in ("AE", "BF"):
            self.assertEqual(Counter(row.index(g) for row in a["orders"]),
                             Counter(row.index(h) for row in a["orders"]))
        series = "".join("".join(row) for row in a["orders"])
        self.assertTrue(all(x != y for x, y in zip(series, series[1:])))
        self.assertEqual(Counter(Counter(zip(series, series[1:])).values()), Counter({2: 11, 1: 1}))

    def test_primary_independent_of_joint_reduction(self):
        cfg, arms = fixture()
        observed = comparisons(arms, cfg, ADAPTIVE)
        self.assertTrue(observed["criterionMet"])
        z = observed["contrasts"]
        self.assertEqual(set(z), {"AB", "AE", "AF", "EF", "BF"})
        self.assertTrue(z["AB"]["criterionMet"] and z["AE"]["criterionMet"])
        self.assertFalse(z["AF"]["criterionMet"])
        self.assertTrue(z["EF"]["criterionMet"] and z["BF"]["criterionMet"])
        self.assertEqual(observed["batchInteraction"]["mean"], 9)
        self.assertEqual(z["AE"]["interval95"], [-10, -10])
        self.assertEqual(z["AE"]["preservedSeeds"], 6)
        for seed in cfg["trainingSeeds"][:3]:
            cfg["trainMs"][f"E-seed{seed}"] += .01
        self.assertFalse(comparisons(arms, cfg, ADAPTIVE)["criterionMet"])
        cfg, arms = fixture()
        row = next(r for r in arms["E/" + ADAPTIVE] if r["family"])
        row.update(captures=89, tailCaptures=89, bins=[0]*39 + [89])
        self.assertFalse(comparisons(arms, cfg, ADAPTIVE)["criterionMet"])
