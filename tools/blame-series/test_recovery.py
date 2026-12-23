"""Синтетические проверки остановки счётчика, общих префиксов и парных решений."""
import json
from fractions import Fraction
from itertools import product
from unittest import TestCase

from recovery import (ADAPTIVE, CONTROL, HOT, HORIZON, PAUSE, _paired, _thresholds, read_recovery, recovery_fields,
                      recovery_outcomes, validate_recovery)
from transfer_round import summarize


def settings():
    seeds = [11, 12, 13, 14, 15, 16]
    return dict(round=29, groups=["A", "B"], modes=[CONTROL, ADAPTIVE, HOT, "uniform"],
                trainingSeeds=seeds, starts=[41, 42, 43], policySeed=97,
                pair=["A/" + CONTROL, "A/" + ADAPTIVE], evaluationTargets=3,
                maps=[[m // 4, m] for m in range(12)], horizon=HORIZON, recoveryPause=PAUSE,
                adaptive=dict(patience=PAUSE, hotTemperature=6),
                weights={f"{g}-seed{s}.gz": f"{ord(g) * 100 + s:064x}" for g, s in product("AB", seeds)})


def raw(tau, recovery, mode=ADAPTIVE):
    """Истинная последовательность — до паузы и после восстановления захват каждые 500 ходов."""
    previous = tau - PAUSE if tau else HORIZON
    captures = list(range(previous, 0, -500))
    if recovery:
        captures.extend(range(recovery, HORIZON + 1, 500))
    windows, score = [], 0
    for i in range(0, HORIZON, 500):
        count = sum(i < t <= i + 500 for t in captures)
        score += count
        windows.append(dict(fromStep=i + 1, toStep=i + 500, captures=count, score=score,
                            stationarySteps=0, maxStationaryRun=0))
    first = sum(t <= 128 for t in captures)
    split = 0 < tau < HORIZON
    policy, _, temperature = mode.partition(":")
    row = dict(horizon=HORIZON, policy=policy, temperature=float(temperature) if temperature else None,
               windows=windows, captures=score, first128=first, after128=score - first, tailWindow=5000,
               tailCaptures=sum(t > 15000 for t in captures), stationarySteps=0,
               maxStationaryRun=0, stationaryTail=0, traceSha256="a" * 64,
               recoveryPause=PAUSE, actionRepeat=1, pauseStep=tau, recoveryStep=recovery,
               prefixSha256=("b" if split else "a") * 64)
    if mode == ADAPTIVE:
        row.update(patience=PAUSE, hotTemperature=6, hotSwitches=int(split),
                   hotSteps=(recovery or HORIZON) - tau if split else 0, hotCaptures=int(recovery > 0))
    return row


def dataset(eligible=(8, 8, 8, 8, 20, 20), gains=(2, 2, 2, 2, -4, -4), primary="A"):
    cfg = settings()
    arms = {"uniform": []}
    for group, mode in product("AB", (CONTROL, ADAPTIVE, HOT)):
        arms[group + "/" + mode] = []
    for group, (i, seed) in product("AB", enumerate(cfg["trainingSeeds"])):
        for j, ((f, m), start) in enumerate(product(cfg["maps"], cfg["starts"])):
            for mode in cfg["modes"]:
                uniform = mode == "uniform"
                if uniform and (group != "A" or i):
                    continue
                arm = "uniform" if uniform else group + "/" + mode
                # Первая дюжина — открытое семейство. Внутри каждой сложной пары
                # контроль и адаптация совпадают до хода 1000 включительно.
                hit = group == primary and 0 <= j - 12 < eligible[i]
                advantage = gains[i] if mode == ADAPTIVE else -gains[i]
                success = j - 12 < advantage
                if uniform or mode == HOT:
                    case = raw(1000, 0, mode)
                elif hit:
                    case = raw(1000, 2000 if success else 2001, mode)
                else:
                    case = raw(0, 0, mode)
                trace = "c" * 64 if case["recoveryStep"] == 2000 else case["traceSha256"]
                row = dict(arm=arm, trainSeed=0 if uniform else seed, family=f, mapSeed=m,
                           start=start, policySeed=cfg["policySeed"] + start, traceSha256=trace,
                           stationarySteps=0, stationaryTail=0, maxStationaryRun=0,
                           checkpointSha256=cfg["weights"][f"{group}-seed{seed}.gz"],
                           bins=[w["captures"] for w in case["windows"]], **recovery_fields(case))
                for k in ("captures", "first128", "after128", "tailCaptures", "hotSteps", "hotCaptures", "hotSwitches"):
                    row[k] = case.get(k, 0)
                arms[arm].append(row)
    return arms, cfg


class RecoveryTests(TestCase):
    def test_raw_and_csv(self):
        for tau, step in ((0, 0), (1000, 0), (1000, 1001), (1001, 1501), (1128, 2130),
                          (10000, 11000), (10001, 11002), (19999, 20000), (20000, 0)):
            for mode in (CONTROL, ADAPTIVE, HOT, "uniform"):
                case = raw(tau, step, mode)
                validate_recovery(case, settings())
                fields = recovery_fields(case)
                self.assertEqual(read_recovery({k: str(v) for k, v in fields.items()}), fields)

    def test_impossible_reports(self):
        for field, value in (("pauseStep", 999), ("pauseStep", True), ("pauseStep", 0),
                             ("recoveryStep", 1000), ("recoveryStep", 0), ("recoveryStep", 2001),
                             ("actionRepeat", 2), ("recoveryPause", 999), ("prefixSha256", "z" * 64),
                             ("prefixSha256", "a" * 64), ("hotSteps", 999), ("hotSwitches", 2),
                             ("hotCaptures", 0), ("hotTemperature", 1.8)):
            with self.subTest(field=field), self.assertRaises(ValueError):
                validate_recovery(dict(raw(1000, 2000), **{field: value}), settings())
        with self.assertRaises(ValueError):
            validate_recovery(dict(raw(1000, 0), hotSteps=18999), settings())
        with self.assertRaises(ValueError):
            validate_recovery(dict(raw(1000, 0, CONTROL), pauseStep=0, prefixSha256="a"*64), settings())
        with self.assertRaises(ValueError):
            validate_recovery(dict(raw(1001, 2001, CONTROL), pauseStep=1500), settings())
        with self.assertRaises(ValueError):
            read_recovery(dict(recovery_fields(raw(0, 0)), pauseStep="0.0"))

    def test_cutoff_and_first_capture_only(self):
        def partial(tau, step):
            case = raw(tau, step)
            validate_recovery(case, settings())
            return dict(case, bins=[w["captures"] for w in case["windows"]], policySeed=17,
                        traceSha256=f"{step + 1:064x}", checkpointSha256="e" * 64)

        self.assertEqual(_paired(partial(10000, 11001), partial(10000, 11000)), (False, True))
        self.assertEqual(_paired(partial(1000, 0), partial(1000, 1001)), (False, True))
        self.assertIsNone(_paired(partial(10001, 10002), partial(10001, 10500)))
        first = partial(2000, 2001)
        with self.assertRaises(ValueError):
            _paired(first, dict(first, bins=[0, 2] + first["bins"][2:]))

    def test_repeated_switches_and_several_targets(self):
        # Два захвата на шаге 2000, затем ещё 18000 шагов без цели.
        case = raw(1000, 0)
        case.update(captures=2, after128=2, hotCaptures=2, hotSwitches=2, hotSteps=18000, recoveryStep=2000)
        case["windows"][3]["captures"] = 2
        for w in case["windows"][3:]:
            w["score"] = 2
        validate_recovery(case, settings())
        with self.assertRaises(ValueError):
            validate_recovery(dict(case, hotCaptures=1), settings())
        with self.assertRaises(ValueError):
            validate_recovery(case, dict(settings(), evaluationTargets=1))
        with self.assertRaises(ValueError):
            validate_recovery(dict(case, hotSteps=1000, hotSwitches=1), settings())

    def test_equal_block_weight_and_exact_threshold(self):
        arms, cfg = dataset()
        report = recovery_outcomes(arms, cfg)
        a = report["recovery"]["A"]
        self.assertTrue(report["criterionMet"])
        self.assertEqual(a["minEligible"], 8)
        self.assertEqual(a["totals"]["onlyAdaptive"], 8)
        self.assertEqual(a["totals"]["onlyControl"], 8)
        self.assertEqual(a["meanDifference"], 0.1)
        self.assertAlmostEqual(a["adaptiveRate"] - a["controlRate"], 0.1)
        self.assertEqual(a["improvedSeeds"], 4)
        self.assertEqual(len(a["excludingMap"]), 8)
        self.assertAlmostEqual(a["interval95"][0], -0.05)
        self.assertAlmostEqual(a["interval95"][1], 0.25)
        self.assertTrue(a["betterThanHot"])
        self.assertIsNone(report["recovery"]["B"]["interval95"])
        json.dumps(report, allow_nan=False)

    def test_coverage_and_secondary_do_not_override_primary(self):
        arms, cfg = dataset(eligible=(7, 8, 8, 8, 8, 8), gains=(7, 8, 8, 8, 8, 8))
        report = recovery_outcomes(arms, cfg)
        self.assertFalse(report["criterionMet"])
        self.assertFalse(report["recovery"]["A"]["thresholds"]["coverage"])
        arms, cfg = dataset(primary="B")
        report = recovery_outcomes(arms, cfg)
        self.assertTrue(report["recovery"]["B"]["criterionMet"])
        self.assertFalse(report["criterionMet"])
        self.assertIsNone(report["recovery"]["A"]["meanDifference"])

    def test_quality_boundaries(self):
        effect = dict(minEligible=8, improvedSeeds=4)
        differences = [Fraction(1, 4)] * 4 + [Fraction(-1, 5)] * 2
        a = dict(count=144, goals=100, allGoals=200, late=80)
        b = dict(count=144, goals=90, allGoals=180, late=73)
        self.assertTrue(all(_thresholds(effect, differences, a, b, True).values()))
        for field, value, gate in (("goals", 89, "hard"), ("allGoals", 179, "total"), ("late", 72, "late")):
            changed = dict(b, **{field: value})
            self.assertFalse(_thresholds(effect, differences, a, changed, True)[gate])
        self.assertFalse(_thresholds(effect, differences, dict(a, goals=0), b, True)["hard"])
        self.assertFalse(_thresholds(effect, differences, a, b, False)["uniform"])
        self.assertFalse(_thresholds(dict(effect, improvedSeeds=3), differences, a, b, True)["wins"])
        differences[-1] = Fraction(-1, 4)
        self.assertFalse(_thresholds(effect, differences, a, b, True)["recovery"])

    def test_missing_duplicate_or_changed_prefix(self):
        arms, cfg = dataset()
        name = "A/" + ADAPTIVE
        rows = arms[name]
        for altered in (rows[:-1], rows + [rows[-1]]):
            with self.assertRaises(ValueError):
                recovery_outcomes({**arms, name: altered}, cfg)
        rows[12]["prefixSha256"] = "d" * 64
        with self.assertRaises(ValueError):
            recovery_outcomes(arms, cfg)

    def test_full_summary_and_independent_hot_comparison(self):
        arms, cfg = dataset()
        # Фиксированная высокая температура набирает больше обеих основных политик.
        for row in arms["A/" + HOT]:
            row.update(bins=[1] * 40, captures=40, after128=40, tailCaptures=10,
                       prefixSha256=row["traceSha256"], pauseStep=0)
        for number, targets in ((29, 3), (30, 1)):
            result = summarize([row for rows in arms.values() for row in rows], dict(
                cfg, round=number, evaluationTargets=targets))
            self.assertTrue(result["criterionMet"])
            self.assertFalse(result["recovery"]["A"]["betterThanHot"])
            self.assertEqual(result["recovery"]["A"]["adaptive"]["count"], 144)
            self.assertEqual(result["recovery"]["A"]["meanDifference"], 0.1)
