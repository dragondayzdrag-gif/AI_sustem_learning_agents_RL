"""Перенос отбора 037–038. Проверки стоимости, состава стартов и критериев."""
from copy import deepcopy
from itertools import product
from unittest import TestCase

from recovery import ADAPTIVE, CONTROL
from screen_transfer import compare, costs, subset
from short_probe import decisions, validate_packet
from test_recovery import raw
from test_short_probe import configured, make_packet
from transfer_round import summarize


def packets(cfg):
    blocks = {}
    for g, s in product(cfg["groups"], cfg["trainingSeeds"]):
        model = f"{g}-seed{s}"
        long = make_packet(cfg, model, 500)
        short = deepcopy(long)
        short["cases"] = [c for c in short["cases"] if c["start"] in cfg["probe"]["starts"][:2]]
        short["wallMs"] = 0.8
        blocks[model] = {"2": short, "3": long}
    return blocks


def fixture(number):
    cfg = configured(number)
    cfg.update(horizon=20000, probeDecisions=decisions(cfg, packets(cfg)))
    rows = []
    for (f, m), start in product(cfg["maps"], cfg["starts"]):
        for g, seed in product(cfg["groups"], cfg["trainingSeeds"]):
            first = seed == cfg["trainingSeeds"][0]
            for mode in cfg["modes"]:
                random = mode == "uniform"
                if random and (g != "A" or not first):
                    continue
                case = raw(1000, 0 if random else (2000 if mode == ADAPTIVE and first else 12000), mode)
                rows.append(dict(case, arm="uniform" if random else g + "/" + mode,
                                 family=f, start=start, trainSeed=0 if random else seed, mapSeed=m,
                                 checkpointSha256="02"*32, policySeed=cfg["policySeed"] + start,
                                 traceSha256=("d" if mode == ADAPTIVE else "c")*64,
                                 bins=[w["captures"] for w in case["windows"]]))
    return cfg, rows


class ScreenTransfer(TestCase):
    def test_ties_and_cost(self):
        for n in (37, 38):
            cfg = configured(n)
            blocks = packets(cfg)
            choice = decisions(cfg, blocks)
            self.assertEqual(choice["chosen"]["2"], choice["chosen"]["3"])
            self.assertEqual(set(choice["chosen"]["2"].values()), {1141})
            self.assertEqual(set(choice["scores"]["2"].values()), {16})
            self.assertEqual(set(choice["scores"]["3"].values()), {24})
            self.assertEqual(costs(blocks)["pairedMedian"], 0.8)
            self.assertEqual(costs(blocks)["faster"], 24)
            blocks["C-seed1143"]["2"]["cases"][0]["traceSha256"] = "04"*32
            with self.assertRaises(ValueError):
                decisions(cfg, blocks)

    def test_other_two_starts_and_wrong_width(self):
        cfg = configured(37)
        model = "A-seed1141"
        altered = packets(cfg)[model]["3"]
        altered["cases"] = [c for c in altered["cases"] if c["start"] in cfg["probe"]["starts"][1:]]
        for k in (2, 3, 500):
            with self.assertRaises(ValueError):
                validate_packet(cfg, model, k, altered)

    def test_distinct_criteria(self):
        for n in (37, 38):
            cfg, rows = fixture(n)
            result = summarize(rows, cfg)
            self.assertTrue(result["screenCriterion"])
            self.assertFalse(result["recoveryCriterion"])
            self.assertFalse(result["criterionMet"])
            self.assertFalse(result["selection"][CONTROL]["criterionMet"])
            for g in cfg["groups"]:
                cfg["probeDecisions"]["chosen"]["2"][g] = 1142
            arms = {name: [r for r in rows if r["arm"] == name] for name in {r["arm"] for r in rows}}
            self.assertFalse(subset(arms, cfg, ADAPTIVE)["criterionMet"])
            with self.assertRaises(ValueError):
                subset(arms, cfg, ADAPTIVE, cfg["maps"][0][1])

    def test_limits(self):
        original = dict(hard=96, total=144, goals=100, allGoals=200, late=50, active=300)
        short = dict(hard=96, total=144, goals=95, allGoals=190, late=46, active=108)
        self.assertTrue(all(compare(short, original).values()))
        for key in ("goals", "allGoals", "late", "active"):
            self.assertFalse(all(compare(dict(short, **{key: short[key]-1}), original).values()))
