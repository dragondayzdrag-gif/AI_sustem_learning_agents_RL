"""Арифметика честной стоимости и выбора в пределах одной инициализации."""
from copy import deepcopy
import unittest

from stage_selection import block_choices, schedules, selected_rows
from train_transfer import design
from transfer_round import summarize


def scenario():
    cfg = dict(design(27), round=27, stageScreens={})
    reports = {}
    order = ("ABCD", "CDBA", "BCDA")
    for step, rank in zip(cfg["stages"], order, strict=True):
        scores = {f"{g}-seed{s}": 10 - rank.index(g) for g in cfg["groups"] for s in cfg["trainingSeeds"]}
        choices = block_choices(cfg, list(cfg["stageScreens"].values()), scores)
        cfg["stageScreens"][str(step)] = dict(choices=choices, wallMs={m: 500 for m in scores})
        lower = {20480: 0, 40960: 20480, 81920: 40960}[step]
        span = step - lower
        reports[str(step)] = dict(models={m: dict(wallMs=span / 4,
            summary=dict(trainMs=span / 5, updates=span // 4 - (256 if not lower else 0),
                         steps=step, initialSteps=lower)) for m in scores})
    direct = deepcopy(reports["81920"])
    for row in direct["models"].values():
        row.update(wallMs=20480, summary=dict(trainMs=16384, updates=20224, steps=81920, initialSteps=0))
    cfg["schedules"] = schedules(cfg, reports, direct)
    return cfg


class StageSelectionTest(unittest.TestCase):
    def test_elimination_ignores_future_and_removed_models(self):
        cfg = scenario()
        for v in cfg["schedules"].values():
            self.assertEqual(v["choices"], dict(early="B", delayed="C", full="B"))
            self.assertEqual(v["early"]["steps"], 163840)
            self.assertEqual(v["early"]["updates"], 39936)
            self.assertEqual(v["early"]["wallMs"], 43960)
            self.assertEqual(v["full"]["wallMs"], 83920)
            self.assertEqual(v["measured"]["steps"], 327680)
            self.assertEqual(v["early"]["probeSteps"], 72000)
            self.assertEqual(v["delayed"]["steps"], 204800)
            self.assertEqual(v["full"]["probeSteps"], 48000)

    def test_ties_and_missing_data(self):
        cfg = scenario()
        scores = {f"{g}-seed{s}": 0 for g in "DCBA" for s in cfg["trainingSeeds"]}
        scores["D-seed1041"] = 1
        out = block_choices(cfg, [], scores)
        self.assertEqual(out["1041"]["retained"], ["D", "A"])
        self.assertEqual(out["1042"]["retained"], ["A", "B"])
        scores.pop("C-seed1042")
        with self.assertRaises(ValueError):
            block_choices(cfg, [], scores)

    def test_selection_views_keep_the_case_budget(self):
        cfg = scenario()
        def row(group, seed, f, m, value):
            return dict(arm=group + "/normalized:1.8" if group else "uniform", trainSeed=seed,
                        family=f, mapSeed=m, captures=value, after128=value, tailCaptures=value,
                        bins=[0] * 39 + [value], stationarySteps=0, maxStationaryRun=0)
        rows = [row(g, s, f, m, 30 if g == "B" else 10)
                for g in cfg["groups"] for s in cfg["trainingSeeds"] for f, m in cfg["maps"] for _ in cfg["starts"]]
        rows.extend(row(None, 0, f, m, 2) for f, m in cfg["maps"] for _ in cfg["starts"])
        out = summarize(rows, cfg)
        self.assertEqual(len(rows), 900)
        self.assertEqual(len(list(selected_rows(rows, cfg))), 648)
        self.assertEqual(out["pairedDifferences"], [0] * 6)
        self.assertTrue(out["criterionMet"])
        self.assertFalse(out["comparisons"]["delayed"]["criterionMet"])
        self.assertEqual(out["comparisons"]["early"]["matchedFull"], 6)
        self.assertEqual(out["improvedSeeds"], 0)
        self.assertEqual(out["comparisons"]["early"]["preservedSeeds"], 6)


if __name__ == "__main__":
    unittest.main()
