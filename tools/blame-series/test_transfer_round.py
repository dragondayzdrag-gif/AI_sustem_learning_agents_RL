"""Независимые синтетические проверки арифметики раундов переноса."""
import copy
import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch

from transfer_round import paired_interval, publish_new, save, summarize, validate_case


def case():
    windows = [dict(fromStep=i * 500 + 1, toStep=i * 500 + 500, captures=1, score=i + 1,
                    stationarySteps=2, maxStationaryRun=2) for i in range(40)]
    return dict(horizon=20000, windows=windows, captures=40, first128=1, after128=39, tailWindow=5000,
                tailCaptures=10, stationarySteps=80, stationaryTail=0, maxStationaryRun=2, traceSha256="01" * 32)


class TransferTest(unittest.TestCase):
    def test_target_count_validates_early_and_hot_captures(self):
        from transfer_round import evaluation_targets, validate_hot
        cfg = {"defaults": {"TargetCount": 1}, "adaptive": {"patience": 500}, "horizon": 20000}
        self.assertEqual(evaluation_targets({}), 3)
        self.assertEqual(evaluation_targets(cfg), 1)
        self.assertEqual(evaluation_targets(dict(cfg, evaluationTargets=10)), 10)
        for bad in (0, 33, True, 1.5, None):
            with self.assertRaises(ValueError):
                evaluation_targets(dict(cfg, evaluationTargets=bad))
        raw = dict(case(), hotSwitches=1, hotSteps=10, hotCaptures=2)
        validate_hot(raw, dict(cfg, evaluationTargets=3), True)
        with self.assertRaises(ValueError):
            validate_hot(raw, cfg, True)
        raw["windows"][0]["captures"] = 129
        for w in raw["windows"]:
            w["score"] += 128
        raw.update(captures=168, first128=129)
        validate_case(raw, 20000, 3)
        with self.assertRaises(ValueError):
            validate_case(raw, 20000, 1)

    def test_interruption_and_publication_conflict(self):
        def partial(obj, stream, **kwargs):
            stream.write('{"x":')
            raise OSError(28, "Нет места")

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "out.json"
            with patch("transfer_round.json.dump", side_effect=partial), self.assertRaises(OSError):
                save(path, {"x": 1})
            self.assertEqual(list(path.parent.iterdir()), [])
            save(path, {"x": 1})
            original = path.read_bytes()
            with self.assertRaises(FileExistsError):
                with publish_new(path) as new:
                    new.write_bytes(b"other")
            self.assertEqual(path.read_bytes(), original)
            self.assertEqual(list(path.parent.iterdir()), [path])

    def test_windows(self):
        row = case()
        validate_case(row, 20000)
        for key in ("tailCaptures", "after128", "stationarySteps", "maxStationaryRun", "horizon"):
            bad = copy.deepcopy(row)
            bad[key] = -1
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_case(bad, 20000)
        for key in ("fromStep", "toStep", "score", "captures", "stationarySteps"):
            bad = copy.deepcopy(row)
            bad["windows"][30][key] += 1
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_case(bad, 20000)
        for field, value in (("traceSha256", "0" * 64), ("maxStationaryRun", 80),
                             ("first128", True), ("stationaryTail", 1.0)):
            with self.subTest(field=field), self.assertRaises(ValueError):
                validate_case(dict(row, **{field: value}), 20000)
        for value in (-1, 999, 0, 1.5, True):
            bad = copy.deepcopy(row)
            bad["windows"][0]["maxStationaryRun"] = value
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_case(bad, 20000)
        # Цельная остановка может пересекать две границы и включать полное окно.
        bad = copy.deepcopy(row)
        bad["windows"][1].update(maxStationaryRun=500, stationarySteps=500)
        bad.update(stationarySteps=578, maxStationaryRun=504)
        validate_case(bad, 20000)
        bad["maxStationaryRun"] += 1
        with self.assertRaises(ValueError):
            validate_case(bad, 20000)

    def test_seed_pairs_and_random_baseline(self):
        cfg = {"round": 12, "trainingSeeds": list(range(141, 147)), "pair": ["A", "B"]}
        rows = []
        for arm, score in (("A", 40), ("B", 44), ("uniform", 30)):
            for seed in ([0] if arm == "uniform" else cfg["trainingSeeds"]):
                for f in range(3):
                    rows.append(dict(case(), family=f, arm=arm, trainSeed=seed,
                                     bins=[1] * 40, captures=score))
        result = summarize(rows, cfg)
        self.assertTrue(result["criterionMet"])
        self.assertEqual(result["improvedSeeds"], 6)
        self.assertEqual(result["interval95"], [4, 4])
        self.assertEqual(result["metrics"]["uniform"]["shows"], 3)
        rows[-1]["captures"] = 44
        self.assertFalse(summarize(rows, cfg)["criterionMet"])
        rows[-1]["captures"] = 30
        for row in rows:
            if row["arm"] == "B":
                row["captures"] = 70 if row["trainSeed"] <= 144 else 39
        self.assertFalse(summarize(rows, cfg)["criterionMet"])
        with self.assertRaises(ValueError):
            paired_interval([1] * 5)

    def test_interval_reflects_only_training_seeds(self):
        self.assertEqual(paired_interval([0] * 6), [0, 0])
        lo, hi = paired_interval([-3, -2, -1, 1, 2, 3])
        self.assertLess(lo, 0)
        self.assertAlmostEqual(lo, -hi)

    def test_compact_network_acceptance_is_not_an_overall_score_test(self):
        seeds = list(range(241, 247))
        cfg = dict(round=13, trainingSeeds=seeds, groups=["wide", "compact"], pair=["wide", "compact"],
                   trainMs={f"{g}-seed{s}": t for s in seeds for g, t in (("wide", 100), ("compact", 85))})
        rows = [dict(case(), arm=g, trainSeed=s, family=f, bins=[1] * 40, captures=score)
                for g, score in (("wide", 100), ("compact", 90), ("uniform", 20))
                for s in ([0] if g == "uniform" else seeds) for f in range(3)]
        self.assertTrue(summarize(rows, cfg)["generalUse"])
        for r in rows:
            if r["arm"] == "compact":
                r["captures"] = 1000 if r["family"] == 0 else 89
        self.assertFalse(summarize(rows, cfg)["criterionMet"])
        for r in rows:
            if r["arm"] == "compact":
                r["captures"] = 100
                r["tailCaptures"] = 1
        self.assertFalse(summarize(rows, cfg)["criterionMet"])

    def test_fixed_walls_are_seed_specific_and_do_not_mutate_source(self):
        from train_transfer import design, make_profile
        cfg = design(14)
        base = dict(Walls=[dict(X=0, Y=0, Width=i, Height=7) for i in range(1, 5)])
        before = copy.deepcopy(base)
        fixed = make_profile(base, cfg, "single", 341, "fixed")
        self.assertEqual(fixed["Walls"][0], dict(X=349, Y=69, Width=1, Height=7))
        self.assertFalse(fixed["RandomizeWalls"])
        self.assertTrue(make_profile(base, cfg, "varied", 341, "v")["RandomizeWalls"])
        self.assertEqual(make_profile(base, cfg, "original", 342, "o")["Walls"], before["Walls"])
        self.assertEqual(before, base)
        with self.assertRaises(ValueError):
            make_profile({"Walls": []}, cfg, "single", 341, "short")

    def test_diversity_requires_hard_map_improvement(self):
        seeds = list(range(341, 347))
        cfg = dict(round=14, trainingSeeds=seeds, groups=["a", "b"], pair=["a", "b"],
                   trainMs={f"{g}-seed{s}": 1 for s in seeds for g in ("a", "b")})
        rows = [dict(case(), arm=g, trainSeed=s, family=f, bins=[1] * 40, captures=score)
                for g, score in (("a", 100), ("b", 110), ("uniform", 30))
                for s in ([0] if g == "uniform" else seeds) for f in range(3)]
        for r in rows:
            if r["arm"] == "b" and not r["family"]:
                r["captures"] = 50
        result = summarize(rows, cfg)
        self.assertTrue(result["criterionMet"])
        self.assertEqual(result["pairedDifferences"], [10] * 6)
        for r in rows:
            if r["arm"] == "b":
                r["captures"] = 109 if r["family"] else 1000
        self.assertFalse(summarize(rows, cfg)["criterionMet"])
        with self.assertRaises(ValueError):
            summarize(rows, dict(cfg, round=999))

    def test_adaptive_counts_and_paired_decision(self):
        from train_transfer import design
        from transfer_round import validate_hot
        cfg = dict(design(15), round=15, horizon=20000)
        cfg["trainMs"] = {f"wide-seed{s}": 1 for s in cfg["trainingSeeds"]}
        base, candidate = cfg["pair"]
        row = dict(captures=2, hotSteps=1121, hotSwitches=2, hotCaptures=1)
        validate_hot(row, cfg, True)
        for field, value in (("hotSteps", 19001), ("hotCaptures", 0), ("hotSwitches", 0),
                             ("hotSteps", 1.0), ("hotCaptures", 3)):
            with self.assertRaises(ValueError):
                validate_hot(dict(row, **{field: value}), cfg, True)
        with self.assertRaises(ValueError):
            validate_hot(row, cfg, False)
        rows = [dict(case(), **dict(row, captures=score), arm=g, trainSeed=s, family=f,
                     bins=([1] * 40 if g == candidate else [1] * 25 + [0] * 15),
                     tailCaptures=(5 if g in (candidate, "wide/normalized:1.8") else 0))
                for g, score in ((base, 100), (candidate, 90), ("wide/normalized:1.8", 80), ("uniform", 30))
                for s in ([0] if g == "uniform" else cfg["trainingSeeds"]) for f in range(3)]
        result = summarize(rows, cfg)
        self.assertTrue(result["criterionMet"])
        self.assertTrue(result["betterThanHot"])
        self.assertEqual(result["hardLate"], [0, 12, 12])
        for r in rows:
            if r["arm"] == candidate:
                r["captures"] = 89
        self.assertFalse(summarize(rows, cfg)["criterionMet"])

    def test_staged_file_fails_without_overwriting_another_writer(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "cases.csv"
            with self.assertRaises(FileExistsError):
                with publish_new(target) as stage:
                    stage.write_bytes(b"first")
                    target.write_bytes(b"other")
            self.assertEqual(target.read_bytes(), b"other")


if __name__ == "__main__":
    unittest.main()
