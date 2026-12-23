"""Контрпримеры для переноса решений. На ступенях используются только синтетические данные."""
from itertools import product
import json
import unittest

from selection_sensitivity import evaluate, report, _guard


def example(number=27):
    seeds = list(range(101, 107))
    maps = [[i // 4, i + 1] for i in range(12)]
    cfg = dict(round=number, groups=list("ABCD"), trainingSeeds=seeds, starts=[1, 2, 3], maps=maps,
               stageScreens={}, schedules={})
    for step, order in zip(("20480", "40960", "81920"), ("ABCD", "CBAD", "DCBA"), strict=True):
        scores = {f"{g}-seed{s}": 12 * (4 - order.index(g)) for g, s in product("ABCD", seeds)}
        choices = {"20480": dict(retained=["A", "B"]), "40960": dict(early="B", delayed="C"),
                   "81920": dict(full="D")}[step]
        cfg["stageScreens"][step] = dict(scores=scores, choices={str(s): choices.copy() for s in seeds})
    for s in seeds:
        cfg["schedules"][str(s)] = dict(choices=dict(early="B", delayed="C", full="D"),
                                       early=dict(wallMs=75), delayed=dict(wallMs=76), full=dict(wallMs=100))
    rows = []
    for g, s in [*product("ABCD", seeds), ("uniform", 0)]:
        for (f, m), j in product(maps, cfg["starts"]):
            captures = {"A": 12 if f else 15, "B": (16 if m == 5 else 8) if f else 9,
                        "C": 11, "D": 10, "uniform": 2}[g]
            rows.append(dict(arm=g + "/normalized:1.8" if s else g, trainSeed=s, family=f, mapSeed=m,
                             start=j, captures=captures, tailCaptures=2, bins=[captures - 2] + [0] * 38 + [2]))
    return cfg, rows


class SelectionSensitivityTest(unittest.TestCase):
    def test_public_rounds(self):
        data = report()
        json.dumps(data, allow_nan=False)
        a, b = data["rounds"].values()
        joint = data["joint"]
        self.assertAlmostEqual(joint["medianCost"], .8651157205142559)
        self.assertAlmostEqual(joint["sumRatio"], 234549.3275 / 271858.9866)
        self.assertEqual(joint["thresholds"], dict(time=True, triplePositive=True, tripleUniform=True, single=False))
        self.assertFalse(joint["criterionMet"])
        self.assertTrue(all(joint["transfers"].values()))
        self.assertFalse(joint["largerGain500"])
        self.assertEqual(b["protocol"]["BvsA"]["preservedSeeds"], 3)
        self.assertAlmostEqual(b["protocol"]["BvsA"]["allRatio"], 19004 / 22436)
        for r, hits, delta, minimum in ((a, 1, 248, (1.13537417, 1.10727767)),
                                         (b, 2, -142, (1.29795038, 1.327596))):
            self.assertEqual(r["unit"], "group")
            d = r["diagnostics"]
            self.assertEqual(d["overlap"]["500-2000"]["matches"], hits)
            self.assertEqual(d["uniqueSelectedRuns"], (8 - hits) * 36)
            self.assertEqual(d["sharedProbeSteps"], 72000)
            self.assertAlmostEqual(d["contrasts"]["500-2000"], delta / 96)
            for key, floor in zip(("500", "2000"), minimum, strict=True):
                self.assertEqual(r["ranges"][key]["passed"], 8)
                self.assertAlmostEqual(r["ranges"][key]["ratio"]["min"], floor, places=5)
                self.assertAlmostEqual(20 * d["shift"][key]["finalGain"], r["protocol"][key]["gain"])
        self.assertEqual(a["ranges"]["500-2000"]["negativeMaps"], ["25122028", "25122051", "25122054"])
        self.assertEqual(b["ranges"]["500-2000"]["positiveMaps"], ["25122026", "25122028"])
        self.assertAlmostEqual(a["ranges"]["500"]["lateRate"]["min"], 36 / 84)
        self.assertAlmostEqual(b["ranges"]["2000"]["activeRate"]["min"], 894 / 3360)
        self.assertAlmostEqual(a["diagnostics"]["excludingGroup"]["C"]["500-2000"], -420 / 72)

    def test_stage_orders_and_fixed_a(self):
        cfg, rows = example()
        r = evaluate(cfg, rows)
        self.assertEqual((r["unit"], r["runs"]), ("seed", 900))
        self.assertEqual(set(r["protocol"]), {"early", "delayed"})
        d = r["diagnostics"]
        self.assertEqual(d["fullEliminated"], 6)
        self.assertEqual(d["changes"]["20480-81920"]["strictReversals"], 36)
        self.assertEqual(d["selectedByGroup"]["early"], dict(A=0, B=6, C=0, D=0))
        self.assertEqual(d["retainedByGroup"], dict(A=6, B=6, C=0, D=0))
        self.assertEqual(d["versusFixedA"]["early"]["gain"], -3)
        self.assertEqual(d["versusFixedA"]["early"]["allGain"], -4)
        self.assertEqual(d["shift"]["early"]["trainingStep"], 40960)
        self.assertAlmostEqual(d["shift"]["early"]["probeGain"], .5)
        self.assertEqual(d["metrics"]["early"]["count"], 144)
        self.assertEqual(d["metrics"]["early"]["allCount"], 216)
        self.assertEqual(d["uniqueSelectedRuns"], 648)

    def test_stage_omission_changes_thresholds_without_reselection(self):
        cfg, rows = example(28)
        r = evaluate(cfg, rows)
        self.assertTrue(r["protocol"]["early"]["criterionMet"])  # Ровно 90 % счёта и 75 % времени.
        self.assertFalse(r["protocol"]["delayed"]["thresholds"]["time"])
        self.assertEqual(r["ranges"]["early"]["failedMaps"], ["5"])
        self.assertEqual(r["ranges"]["delayed"]["passed"], 0)
        cut = r["excludingMap"]["5"]["rules"]["early"]
        self.assertFalse(cut["thresholds"]["all"])
        self.assertFalse(cut["thresholds"]["hard"])
        self.assertEqual(cut["preservedSeeds"], 0)
        self.assertEqual(cut["ratio"], .8)
        self.assertAlmostEqual(cut["allRatio"], (4 * 9 + 7 * 8) / 110)
        for row in rows:
            if row["arm"] == "uniform" and row["family"] == 0:
                row.update(captures=9, bins=[7] + [0] * 38 + [2])
        self.assertFalse(evaluate(cfg, rows)["protocol"]["early"]["thresholds"]["uniform"])

    def test_stage_ties_and_reused_trajectories(self):
        cfg, rows = example()
        for step in cfg["stageScreens"].values():
            step["scores"] = dict.fromkeys(step["scores"], 0)
        for s, schedule in cfg["schedules"].items():
            cfg["stageScreens"]["40960"]["choices"][s] = dict(early="A", delayed="A")
            cfg["stageScreens"]["81920"]["choices"][s] = dict(full="A")
            schedule["choices"] = dict(early="A", delayed="A", full="A")
        d = evaluate(cfg, rows)["diagnostics"]
        self.assertEqual(d["uniqueSelectedRuns"], 216)
        self.assertEqual(d["overlap"]["early-full"]["hardSharedRuns"], 144)
        self.assertEqual(d["overlap"]["early-A"]["matches"], 6)
        self.assertEqual(d["changes"]["20480-81920"]["strictReversals"], 0)
        self.assertEqual(d["contrasts"]["early-full"], 0)
        cfg["schedules"]["101"]["choices"]["early"] = "D"
        with self.assertRaises(ValueError):
            evaluate(cfg, rows)

    def test_tied_short_scores_and_zero_baseline(self):
        cfg, rows = example(25)
        scores = {f"{g}-seed{s}": 1 for g, s in product("ABCD", cfg["trainingSeeds"])}
        cfg["trainMs"] = scores
        cfg["probeDecisions"] = dict(scores={k: scores for k in ("500", "2000")},
                                     chosen={k: dict.fromkeys("ABCD", 101) for k in ("500", "2000")})
        for r in rows:
            r.update(captures=0, tailCaptures=0, bins=[0] * 40)
        stats = evaluate(cfg, rows)
        self.assertFalse(stats["protocol"]["500"]["criterionMet"])
        self.assertIsNone(stats["ranges"]["500"]["ratio"])
        self.assertEqual(stats["ranges"]["500"]["passed"], 0)
        # У трёх групп выбранная сеть даёт 34 против 30 в среднем, в D ровно 30.
        for r in rows:
            if not r["trainSeed"]:
                continue
            score = 30 if r["arm"].startswith("D/") else {101: 34, 102: 26}.get(r["trainSeed"], 30)
            r.update(captures=score, bins=[score] + [0] * 39)
        stats = evaluate(cfg, rows)
        self.assertEqual(stats["protocol"]["500"]["winningGroups"], list("ABC"))
        self.assertEqual(stats["protocol"]["500"]["ratio"], 1.1)
        self.assertEqual(stats["ranges"]["500"]["passed"], 8)
        self.assertEqual(len(stats["ranges"]["500"]["ratio"]["minMaps"]), 8)
        self.assertEqual(stats["diagnostics"]["selectedBySeed"]["500"]["101"], 4)
        cfg["probeDecisions"]["chosen"]["500"]["A"] = 102
        with self.assertRaises(ValueError):
            evaluate(cfg, rows)

    def test_different_denominators_and_duplicate_rows(self):
        a = dict(count=600, late=330, active=13200)
        b = dict(count=100, late=50, active=2000)
        self.assertEqual(_guard(a, b), dict(late=True, active=True))
        self.assertEqual(_guard(a, dict(b, late=49, active=1999)), dict(late=False, active=False))
        cfg, rows = example()
        with self.assertRaises(ValueError):
            evaluate(cfg, rows[:-1] + [rows[-2]])


if __name__ == "__main__":
    unittest.main()
