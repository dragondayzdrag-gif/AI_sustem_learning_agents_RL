"""Проверки стоимости и состава раннего отбора."""
from unittest import TestCase

from manual_cadence import EARLY_FILE, INTERVALS, evaluate, read_json, report, schedule


class CadenceTest(TestCase):
    def test_phases_partition_first_fifty(self):
        for k in INTERVALS:
            phases = [schedule(k, i) for i in range(1, k+1)]
            self.assertEqual(sorted(sum(phases, [])), list(range(1, 51)))
            self.assertEqual(phases[-1][-1], 50)
            self.assertTrue(all(len(p)*k == 50 for p in phases))
        for entry in [(2, 0), (10, 11), (3, 1)]:
            with self.assertRaises(ValueError):
                schedule(*entry)

    def test_no_later_points(self):
        for bad in [[], [0], [1, 51], [3, 3], [3, 2]]:
            with self.assertRaises(ValueError):
                evaluate({}, {}, bad)

    def test_validated_inputs(self):
        for wrong in [None, -1, 1.4, True, 999]:
            raw = read_json(EARLY_FILE)
            raw["E134"][0][0] = wrong
            with self.assertRaises(ValueError):
                report(raw)

    def test_all_costs_and_holdouts(self):
        result = report(read_json(EARLY_FILE))["variants"]
        for k, v in result.items():
            self.assertEqual(len(v["phases"]), int(k))
            for a in [v["tail"], *v["phases"]]:
                self.assertEqual(a["best"], 1134)
                self.assertEqual(a["count"], 10)
                self.assertEqual(a["evaluationMoves"] * int(k), 10000000)
                self.assertEqual(a["evaluationMoves"], len(a["steps"])*200000)
                for r in a["details"]:
                    self.assertFalse(set(r["selection"]) & set(r["validation"]))
        self.assertEqual(result["1"]["tail"]["chosen"], 1134)
        self.assertEqual(result["2"]["tail"]["chosen"], 1109)
        self.assertEqual(result["25"]["phases"][-1]["chosen"], 1032)
        self.assertEqual(result["50"]["phases"][-1], result["50"]["tail"])
