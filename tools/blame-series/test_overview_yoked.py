"""Проверка направления сравнений в обзоре без обращения к архиву."""

from itertools import product
from unittest import TestCase
from unittest.mock import patch

import transfer_overview as overview
import yoked_study
from train_transfer import design


def fixture(number):
    cfg = dict(design(number), round=number, horizon=20000)
    rows = []
    # В 039 проходит только D, в 040 проходят все четыре вместе, но D проигрывает.
    goals = dict(zip("ABCD", (9, 10, 10, 11) if number == 39 else (12, 12, 12, 9)))
    for group, seed, (family, m), start, own in product("ABCD", cfg["trainingSeeds"], cfg["maps"],
                                                       cfg["starts"], (False, True)):
        arm = group + ("/adaptive:1.8" if own else "/yoked:1.8")
        count = goals[group] if own else 10
        rows.append(dict(arm=arm, trainSeed=seed, mapSeed=m, family=family, start=start,
                         captures=count, bins=[0] * (40 - count) + [1] * count, tailCaptures=5,
                         hotSteps=7, hotSwitches=1, hotCaptures=1 if own else 2))
    schedules = {}
    with patch.object(yoked_study, "paired_interval", lambda x: [min(x), max(x)]):
        for group in [*"ABCD", "all"]:
            subset = [r for r in rows if group == "all" or r["arm"].startswith(group + "/")]
            other = [r for r in subset if "/yoked:" in r["arm"]]
            own = [r for r in subset if "/adaptive:" in r["arm"]]
            schedules[group] = yoked_study.contrast(other, own, cfg)
    d = schedules["D"]
    auxiliary = dict(meanDifference=-.03 if number == 39 else .12, interval95=[-.05, .2], improvedSeeds=3)
    result = dict(pair=cfg["pair"], pairedDomain="family>0", schedules=schedules, recovery={"A": auxiliary},
                  criterionMet=d["criterionMet"], improvedSeeds=d["improvedSeeds"],
                  meanDifference=d["mean"], interval95=d["interval95"])
    return rows, cfg, result


def study(number):
    rows, cfg, result = fixture(number)
    with patch.object(overview, "read_json", side_effect=[cfg, result]), \
            patch.object(overview, "read_cases", return_value=rows):
        return overview.study(number)


class OverviewYokedTests(TestCase):
    def test_primary_pair_and_budget(self):
        a, b = study(39), study(40)
        self.assertTrue(a["criterionMet"])
        self.assertFalse(a["schedules"]["all"]["criterionMet"])
        self.assertFalse(b["criterionMet"])
        self.assertTrue(b["schedules"]["all"]["criterionMet"])
        self.assertEqual((a["recoveryDifference"], b["recoveryDifference"]), (-.03, .12))
        self.assertEqual((a["difference"], b["difference"]), (1, -1))
        text = overview.markdown([a, b])
        self.assertIn("| 039 | 110,00 % | 110,00 % | 6/6 | 0,00 | 2,50 |", text)
        self.assertIn("| 040 | 90,00 % | 90,00 % | 0/6 | 0,00 | -2,50 |", text)
        self.assertIn("| 039 | **D · 104** | 10,00 → 11,00 | 1,00 | 1,00 … 1,00 | 1 008 | 144 | 288 → 144 |", text)
        self.assertIn("| 040 | Все четыре | 10,00 → 11,25 |", text)
        self.assertIn("| 039 | -3,00 |", text)
        self.assertIn("| 040 | 12,00 |", text)
        self.assertNotIn("Своё и чужое расписание", overview.markdown(
            [{k: v for k, v in a.items() if k != "schedules"}]))

    def test_reject_swapped_pair_or_changed_budget(self):
        rows, cfg, result = fixture(39)
        with self.assertRaises(ValueError):
            overview.schedule_results(rows, cfg, dict(result, pair=cfg["pair"][::-1]))
        with self.assertRaises(ValueError):
            overview.schedule_results(rows, cfg, dict(result, criterionMet=False))
        row = next(r for r in rows if r["family"] and r["arm"] == "D/yoked:1.8")
        row["hotSteps"] += 1
        result["schedules"]["D"]["donor"]["hotSteps"] += 1
        with self.assertRaises(ValueError):
            overview.schedule_results(rows, cfg, result)
