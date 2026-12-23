"""Перенос готовых сетей 031/032 в 037/038 с новой парой и прогнозами."""

from unittest import TestCase

from paired_training import verify_draws
from test_batch_schedule import schedule_data
from train_transfer import design


class BatchTransferTests(TestCase):
    def test_inherited_profiles_and_separate_forecasts(self):
        for number, source, targets in ((37, 31, 3), (38, 32, 1)):
            cfg = dict(design(number), round=number)
            self.assertEqual(cfg["sourceRound"], source)
            self.assertEqual(cfg["pair"], ["A/normalized:1.8", "A/adaptive:1.8"])
            self.assertEqual(cfg["forecastArms"], [f"{g}/{m}:1.8" for g in "ABCD"
                                                    for m in ("normalized", "adaptive")])
            for group in "ABCD":
                old, settings, summary = schedule_data(group, source)
                with self.subTest(number=number, group=group):
                    self.assertEqual(settings["TargetCount"], targets)
                    verify_draws(old, settings, summary, group)
                    verify_draws(cfg, settings, summary, group)
                    for key in ("pair", "forecastArms"):
                        for base, other in ((cfg, old), (old, cfg)):
                            with self.assertRaises(ValueError):
                                verify_draws(dict(base, **{key: other[key]}), settings, summary, group)

    def test_unknown_or_wrong_source(self):
        for number, source in ((37, 31), (38, 32)):
            old, settings, summary = schedule_data("C", source)
            cfg = dict(design(number), round=number)
            other_source = 32 if source == 31 else 31
            for value in (None, float(source), other_source, number):
                with self.subTest(number=number, source=value), self.assertRaises(ValueError):
                    verify_draws(dict(cfg, sourceRound=value), settings, summary, "C")
            with self.assertRaises(ValueError):
                verify_draws(dict(old, sourceRound=source), settings, summary, "C")
            with self.assertRaises(ValueError):
                verify_draws({k: v for k, v in cfg.items() if k != "sourceRound"}, settings, summary, "C")
            with self.assertRaises(ValueError):
                verify_draws(cfg, dict(settings, TargetCount=4 - settings["TargetCount"]), summary, "C")

    def test_missing_plan_including_constant_batches(self):
        # У A и B расход и без расписания выглядит правильным. Проверка не должна обходиться.
        for number in (31, 32, 37, 38):
            cfg = dict(design(number), round=number)
            for group in "ABCD":
                _, settings, summary = schedule_data(group, cfg.get("sourceRound", number))
                for key in ("batchPlans", "batchSwitchStep", "pair", "forecastArms"):
                    with self.subTest(number=number, group=group, missing=key), self.assertRaises(ValueError):
                        verify_draws({k: v for k, v in cfg.items() if k != key}, settings, summary, group)

    def test_corrupted_training_plan_and_budget(self):
        for number in (37, 38):
            cfg = dict(design(number), round=number)
            _, settings, summary = schedule_data("D", cfg["sourceRound"])
            changes = dict(groups=list("ABDC"), trainingSeeds=cfg["trainingSeeds"][:-1],
                           orders=cfg["orders"][1:], samplingSeeds={}, batchSwitchStep=41476,
                           defaults=dict(cfg["defaults"], TargetCount=4 - settings["TargetCount"]),
                           evaluationTargets=4 - settings["TargetCount"], profiles={},
                           batchPlans=dict(cfg["batchPlans"], D="16-32"), modes=["normalized:1.8"])
            for key, value in changes.items():
                with self.subTest(number=number, field=key), self.assertRaises(ValueError):
                    verify_draws(dict(cfg, **{key: value}), settings, summary, "D")
            for key, value in dict(batchPlan="16-32", batchExamples=647168, batchSwitchStep=41476,
                                   totalUpdates=20223, extraReplayDraws=1974272).items():
                with self.subTest(number=number, field=key), self.assertRaises(ValueError):
                    verify_draws(cfg, settings, dict(summary, **{key: value}), "D")
