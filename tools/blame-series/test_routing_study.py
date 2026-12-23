"""Протоколы 035 и 036. Проверка границ решения и отдельного подсчёта долгих пауз."""
from itertools import product
from unittest import TestCase

from recovery import CONTROL, HOT, ADAPTIVE, validate_recovery
from routing_study import interventions, pause_counts, receipt, thresholds
from test_recovery import raw
from train_transfer import design
from transfer_round import summarize


def fixture(number):
    cfg = dict(design(number), round=number, horizon=20000, routingReceipt={}, trainMs={})
    rows = []
    for group, seed in product(cfg["groups"], cfg["trainingSeeds"]):
        k = f"{group}-seed{seed}"
        cfg["trainMs"][k] = 100 if group == "A" else 105
        cfg["routingReceipt"][k] = dict(mode=cfg["explorationModes"][group], randomCount=19,
                                        windowRandomCount=14, randomByAction=[5, 5, 5, 4], maskSha256="a"*64,
                                        appliedSha256=group.lower()*64, opportunities=9, swaps=9 if group == "B" else 0)
    for (f, m), start in product(cfg["maps"], cfg["starts"]):
        for arm in [*cfg["pair"], "uniform"]:
            for seed in ([0] if arm == "uniform" else cfg["trainingSeeds"]):
                case = raw(0, 0, CONTROL) if arm.startswith("B") else raw(
                    1000, 5000 if arm.startswith("A") else 0, CONTROL)
                rows.append(dict(case, arm=arm, family=f, start=start, trainSeed=seed,
                                 mapSeed=m, bins=[w["captures"] for w in case["windows"]]))
    return cfg, rows


class RoutingTests(TestCase):
    def test_rounds(self):
        for n in (35, 36):
            cfg, rows = fixture(n)
            self.assertEqual(len(rows), 468)
            stats = summarize(rows, cfg)
            self.assertTrue(stats["criterionMet"])
            self.assertEqual(stats["unresolvedInterval95"], [-1, -1])
            self.assertEqual(stats["exploration"]["B"]["swaps"], 54)
            self.assertEqual(stats["pauses"]["B"], dict(total=144, early=0, quick=0, unresolved=0))
            rows[0]["pauseStep"] = 1001
            with self.assertRaises(ValueError):
                summarize(rows, cfg)

    def test_ungated_denominator(self):
        pairs = [(0, 0), (9999, 0), (10000, 11000), (10000, 11001), (10001, 0)]
        observations = [dict(pauseStep=p, recoveryStep=r, family=f) for p, r in pairs for f in (0, 1)]
        self.assertEqual(pause_counts(observations), dict(total=5, early=3, quick=1, unresolved=2))

    def test_no_switch_on_evaluation(self):
        cfg = dict(design(36), round=36, horizon=20000)
        for mode in (CONTROL, "uniform"):
            validate_recovery(raw(1000, 2000, mode), cfg)
        for mode in (ADAPTIVE, HOT):
            with self.assertRaises(ValueError):
                validate_recovery(raw(1000, 2000, mode), cfg)

    def test_edges(self):
        a = dict(count=144, goals=100, totals=[20]*4+[10]*2, allGoals=200, late=100, active=500)
        b = dict(count=144, goals=110, totals=[23, 23, 22, 22, 10, 10], allGoals=180, late=93, active=212)
        self.assertTrue(all(thresholds(a, b, 1.05, True).values()))
        for key, value in (("goals", 109), ("totals", [24, 23, 23, 20, 10, 10]), ("allGoals", 179),
                           ("active", 211), ("late", 92)):
            self.assertFalse(all(thresholds(a, dict(b, **{key: value}), 1.05, True).values()), key)
        self.assertFalse(all(thresholds(a, b, 1.05001, True).values()))
        self.assertFalse(all(thresholds(a, b, 1.05, False).values()))
        self.assertFalse(all(thresholds(dict(a, goals=0), b, 1.05, True).values()))

    def test_matched_masks_and_observation_hash(self):
        cfg, _ = fixture(35)
        cfg["routingReceipt"]["B-seed1341"]["maskSha256"] = "c"*64
        with self.assertRaises(ValueError):
            interventions(cfg)
        before, after = [receipt({"explorationRouting": {"pauseHistory": s}}) for s in ("x", "y")]
        self.assertNotEqual(before, after)
