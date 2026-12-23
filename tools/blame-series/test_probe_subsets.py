"""Поднаборы отбора и независимая сверка всех решений с исходным критерием."""
from collections import defaultdict
from itertools import product
import json
from statistics import mean
import unittest

from audit_transfer import read_cases
from paired_training import group_stats
from probe_subsets import choose, evaluate, report, subsets, _read_pair
from scientist_review import read_json
from short_probe import selection_outcomes
from transfer_round import DOCS


def independent(n):
    """Маски вместо комбинаций. Выбор из исходных пакетов и штатные пороги."""
    root = DOCS / f"review-{n}"
    cfg = read_json(root / "registration.json")
    packets = read_json(root / "Короткий отбор.json")["packets"]
    arms = defaultdict(list)
    for r in read_cases(root / "Заезды.csv", cfg):
        arms[r["arm"]].append(r)
    stats = {g: group_stats(arms[g + "/normalized:1.8"], cfg) for g in "ABCD"}
    chosen = {}
    for length in ("500", "2000"):
        sample = packets["A-seed941"][length]["cases"]
        maps = sorted({(x["family"], x["mapSeed"]) for x in sample})
        starts = sorted({x["start"] for x in sample})
        for mask in range(1, 1 << len(maps)):
            keep = [(f, m) for i, (f, m) in enumerate(maps) if mask & (1 << i)]
            if 2 * sum(f == 1 for f, m in keep) != len(keep):
                continue
            for bits in range(1, 8):
                js = [s for i, s in enumerate(starts) if bits & (1 << i)]
                scores = {model: sum(x["captures"] for x in runs[length]["cases"]
                                     if (x["family"], x["mapSeed"]) in keep and x["start"] in js)
                          for model, runs in packets.items()}
                label = f"{len(keep)}x{len(js)}x{length}"
                chosen[label, tuple(m for f, m in keep), tuple(js)] = {
                    g: max(sorted(cfg["trainingSeeds"]), key=lambda s: scores[f"{g}-seed{s}"]) for g in "ABCD"}
    return selection_outcomes(arms, stats, dict(cfg, probeDecisions=dict(chosen=chosen)))


class ProbeSubsetsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = report()

    def test_combinations_and_ties(self):
        maps = [[1, 5], [1, 6], [2, 7], [2, 8]]
        samples = list(subsets(maps, [11, 12, 13]))
        self.assertEqual(len(samples), 35)
        self.assertEqual(len(set(samples)), 35)
        for ms, js in samples:
            self.assertEqual(sum(m < 7 for m in ms), len(ms) // 2)
        scores = {g: {s: {(5, 11): s, (7, 11): 7 - s, (7, 13): 20 * s} for s in range(6, 0, -1)} for g in "ABCD"}
        winners, ties = choose(scores, (5, 7), (11,))
        self.assertEqual(winners, dict.fromkeys("ABCD", 1))
        self.assertTrue(all(ties.values()))
        with self.assertRaises(ValueError):
            list(subsets(maps + [[1, 8]], [11, 12, 13]))

    def test_exact_gates(self):
        winners = dict.fromkeys("ABCD", 0)
        data = {(g, s): (300, 11, 157) for g, s in product("ABCD", range(6))}
        for g in winners:
            data[g, 0] = (330, 10, 100)
            data[g, 1] = (270, 12, 158)
            data[g, 2] = (300, 12, 158)
            data[g, 3] = (300, 11, 158)
        self.assertTrue(evaluate(data, winners)["passed"])  # Ровно 110 % целей и потеря ровно 5 п.п. окон.
        for field, gate in enumerate(("score", "late", "active")):
            changed = data.copy()
            values = list(data["B", 5])
            values[field] += 1
            changed["B", 5] = tuple(values)
            self.assertFalse(evaluate(changed, winners)["gates"][gate])
        for g in "AB":
            data[g, 0] = (300, 10, 100)
            data[g, 1] = (300, 12, 158)
        self.assertEqual(evaluate(data, winners)["wins"], 2)
        self.assertFalse(evaluate(dict.fromkeys(data, (0, 0, 0)), winners)["gates"]["score"])

    def test_budgets_and_joint_decisions(self):
        d = self.data
        json.dumps(d, allow_nan=False)
        self.assertEqual(len(d["cells"]), 15)
        self.assertEqual(set(d["byBudget"]["4000"]), {"8x1x500", "4x2x500", "2x1x2000"})
        for cell in d["cells"].values():
            self.assertEqual(cell["perRound"], 24 * cell["steps"] * cell["maps"] * cell["starts"])
            self.assertEqual(cell["bothRounds"], 2 * cell["perRound"])
        self.assertEqual(d["cells"]["4x2x500"]["jointPassed"], 63)
        self.assertEqual(d["cells"]["4x2x500"]["subsets"], 108)
        self.assertEqual(d["cells"]["8x2x500"]["rounds"]["026"]["allMatched"], 0)
        self.assertEqual(d["cells"]["8x2x500"]["jointRate"], 1)
        for key in ("8x3x500", "2x3x2000"):
            self.assertEqual(d["cells"][key]["subsets"], 1)
            for n in ("025", "026"):
                self.assertEqual(d["cells"][key]["rounds"][n]["matchRate"], 1)

    def test_all_980_decisions(self):
        a, b = independent("025"), independent("026")
        _, data = _read_pair(DOCS)
        self.assertEqual(a.keys(), b.keys())
        self.assertEqual(len(a), 490)
        self.assertEqual(sum(k[0].endswith("x500") for k in a), 483)
        for label, cell in self.data["cells"].items():
            keys = [k for k in a if k[0] == label]
            self.assertEqual(cell["subsets"], len(keys))
            self.assertEqual(cell["jointPassed"], sum(a[k]["criterionMet"] and b[k]["criterionMet"] for k in keys))
            for n, result in (("025", a), ("026", b)):
                summary = cell["rounds"][n]
                task = data[n]
                for k in keys:
                    winners, ties = choose(task["scores"][cell["steps"]], k[1], k[2])
                    self.assertEqual(winners, {g: r["seed"] for g, r in result[k]["groups"].items()})
                    single = evaluate(task["outcomes"], winners)
                    self.assertEqual(single["gates"], result[k]["thresholds"])
                    self.assertAlmostEqual(single["gain"], result[k]["meanGain"])
                    self.assertAlmostEqual(single["lateGain"], result[k]["lateGain"])
                    self.assertAlmostEqual(single["activeGain"], result[k]["activeGain"])
                gains = [result[k]["meanGain"] for k in keys]
                self.assertEqual(summary["passed"], sum(result[k]["criterionMet"] for k in keys))
                for name, f in (("min", min), ("mean", mean), ("max", max)):
                    self.assertAlmostEqual(summary["gain"][name], f(gains))
                for gate, failures in summary["failedGates"].items():
                    self.assertEqual(failures, sum(not result[k]["thresholds"][gate] for k in keys))
                for g, agreement in summary["groups"].items():
                    hits = sum(result[k]["groups"][g]["seed"] == agreement["reference"] for k in keys)
                    self.assertEqual(agreement["matchRate"], hits / len(keys))


if __name__ == "__main__":
    unittest.main()
