"""Смена пакета, бюджеты и проверка строгих границ по шести парам."""
import unittest

from batch_schedule import relative_advantage
from paired_training import verify_draws
from train_transfer import design
from transfer_round import summarize


def schedule_data(group, n=31):
    cfg = dict(design(n), round=n)
    batch = cfg["profiles"][group]
    settings = dict(cfg["defaults"], GradientSteps=1, **batch)
    examples = 647168 if group == "A" else 485376
    summary = dict(totalUpdates=20224, extraReplayDraws=81920 * 32 - examples, replayDrawsPerStep=32)
    if group in "CD":
        summary.update(batchExamples=examples, batchSwitchStep=41472,
                       batchPlan="16-32" if group == "C" else "32-16")
    return cfg, settings, summary


class BatchScheduleTests(unittest.TestCase):
    def test_equal_counts_independent_of_order(self):
        for n in (31, 32):
            for g in "ABCD":
                cfg, settings, summary = schedule_data(g, n)
                self.assertEqual(cfg["defaults"]["TargetCount"], 3 if n == 31 else 1)
                verify_draws(cfg, settings, summary, g)
                for key in ["totalUpdates", "extraReplayDraws", "replayDrawsPerStep"]:
                    with self.assertRaises(ValueError):
                        verify_draws(cfg, settings, dict(summary, **{key: summary[key] + 1}), g)

    def test_corrupted_plan(self):
        cfg, settings, summary = schedule_data("C")
        for field in ("batchPlan", "batchSwitchStep", "batchExamples"):
            with self.assertRaises(ValueError):
                verify_draws(cfg, settings, {k: v for k, v in summary.items() if k != field}, "C")
        for override in [dict(batchPlan="32-16"), dict(batchSwitchStep=41476), dict(batchExamples=485392)]:
            with self.assertRaises(ValueError):
                verify_draws(cfg, settings, dict(summary, **override), "C")
        for override in [dict(BatchSize=32), dict(Notes=""), dict(TrainEvery=8), dict(WarmupSteps=1024)]:
            with self.assertRaises(ValueError):
                verify_draws(cfg, dict(settings, **override), summary, "C")
        for k in ("batchPlans", "batchSwitchStep"):
            with self.assertRaises(ValueError):
                verify_draws({f: v for f, v in cfg.items() if f != k}, settings, summary, "C")
        with self.assertRaises(ValueError):
            verify_draws(cfg, settings, summary, "D")
        cfg, settings, summary = schedule_data("B")
        with self.assertRaises(ValueError):
            verify_draws(cfg, settings, dict(summary, batchExamples=485376), "B")

    def test_thresholds_at_equal_cost(self):
        base = dict(count=144, totals=[100] * 6, goals=600, allGoals=1000, late=80, active=3500)
        candidate = dict(base, totals=[108, 108, 107, 107, 100, 100],
                         goals=630, allGoals=950, late=73, active=3212)
        def compare(speed=1.05, **kwargs):
            return relative_advantage(base, dict(candidate, **kwargs), dict(medianTimeRatio=speed))
        self.assertTrue(compare()["criterionMet"])
        for key, args in (("hard", dict(goals=629, totals=[107, 108, 107, 107, 100, 100])),
                          ("all", dict(allGoals=949)), ("late", dict(late=72)), ("active", dict(active=3211)),
                          ("wins", dict(totals=[110, 110, 110, 100, 100, 100])), ("time", dict(speed=1.05001))):
            report = compare(**args)
            self.assertFalse(report["criterionMet"])
            self.assertEqual([k for k, ok in report["thresholds"].items() if not ok], [key])

    def test_primary_speed_and_preference_are_distinct(self):
        cfg = dict(design(31), round=31)
        def evaluate(time, score):
            times = dict(A=100, B=85, C=time, D=85)
            cfg["trainMs"] = {f"{g}-seed{s}": v for g, v in times.items() for s in cfg["trainingSeeds"]}
            rows = []
            for label, goals in (("A", 20), ("B", 20), ("C", score), ("D", 19), ("uniform", 1)):
                for s in (cfg["trainingSeeds"] if label != "uniform" else [0]):
                    for f, m in cfg["maps"]:
                        for start in cfg["starts"]:
                            rows.append(dict(arm=label + "/normalized:1.8" if s else label,
                                             trainSeed=s, mapSeed=m, start=start, family=f, captures=goals,
                                             after128=goals, tailCaptures=goals, stationarySteps=0,
                                             maxStationaryRun=0, bins=[0] * 39 + [goals]))
            return summarize(rows, cfg)
        a = evaluate(85, 21)
        self.assertTrue(a["criterionMet"] and a["increasingPreferred"])
        self.assertEqual(a["equalBudget"]["C-B"]["interval95"], [1., 1.])
        self.assertEqual(a["equalBudget"]["C-D"]["improvedSeeds"], 6)
        self.assertEqual(set(a["equalBudget"]["D-B"]["excludingMap"].values()), {-1.0})
        b = evaluate(86, 21)
        self.assertTrue(b["increasingPreferred"])
        self.assertFalse(b["criterionMet"])
        c = evaluate(85, 20)
        self.assertTrue(c["criterionMet"])
        self.assertFalse(c["increasingPreferred"])
