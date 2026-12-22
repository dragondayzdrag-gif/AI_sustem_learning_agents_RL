"""Проверка маркировки наблюдений и принятия решений по заранее заданным сравнениям."""
from copy import deepcopy
from unittest import TestCase

from input_signal import check_encoding, contrasts, quality_thresholds


class SignalTests(TestCase):
    def test_mode(self):
        for name in ("", "xy1200", "polar300", "xy300"):
            meta = {"Notes": "blame-input-v1:" + name if name else ""}
            cfg = dict(inputEncodings={"A": name}, profiles={"A": meta})
            check_encoding(cfg, "A", name or None, meta)
            check_encoding(cfg, "A", name)
            with self.assertRaises(ValueError):
                check_encoding(cfg, "A", "polar300" if name != "polar300" else None)
            with self.assertRaises(ValueError):
                check_encoding(cfg, "A", name, {"Notes": "искажение"})
        with self.assertRaises(ValueError):
            check_encoding(dict(inputEncodings={"A": "unknown"}), "A", "unknown")

    def test_thresholds(self):
        a = dict(count=100, goals=1000, allGoals=2000, late=80, active=3000, totals=[100, 100, 100, 100, 300, 300])
        b = dict(count=100, goals=1100, allGoals=1900, late=75, active=2800, totals=[125, 125, 125, 125, 300, 300])
        self.assertTrue(all(quality_thresholds(a, b)["thresholds"].values()))
        for key in ("goals", "allGoals", "late", "active"):
            reduced = dict(b, **{key: b[key]-1})
            self.assertFalse(all(quality_thresholds(a, reduced)["thresholds"].values()))
        below = dict(b, totals=[100, 125, 125, 150, 300, 300])
        self.assertFalse(quality_thresholds(a, below)["thresholds"]["seeds"])
        with self.assertRaises(ValueError):
            quality_thresholds(a, dict(b, count=99))

    def test_contrasts(self):
        mode = "/normalized:1.8"
        seeds = list(range(6))
        def cases(v):
            return [dict(family=f, mapSeed=f, trainSeed=s, captures=v, tailCaptures=v,
                         bins=[0] * 39 + [v]) for f in (0, 1, 2) for s in seeds]
        arms = {k + mode: cases(v) for k, v in zip("ABCD", [10, 11, 12, 16])}
        arms["uniform"] = cases(4)
        cfg = dict(pair=["A"+mode, "D"+mode], groups=list("ABCD"), trainingSeeds=seeds,
                   trainMs={f"{k}-seed{s}": 110 if k == "D" else 100 for k in "ABCD" for s in seeds},
                   contrasts=["AD", "AB", "CD", "AC", "BD"], interaction=["B-A", "D-C"])
        r = contrasts(arms, cfg)
        self.assertTrue(r["criterionMet"])
        self.assertEqual(r["interactionBySeed"], [3] * 6)
        self.assertEqual(r["contrasts"]["D-A"]["mean"], 6)
        slow = deepcopy(cfg)
        slow["trainMs"] = {k: v + int(k.startswith("D")) for k, v in cfg["trainMs"].items()}
        self.assertFalse(contrasts(arms, slow)["criterionMet"])
        arms["uniform"] = cases(16)
        self.assertFalse(contrasts(arms, cfg)["criterionMet"])
