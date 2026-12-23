"""Независимая сверка с опубликованными строками без запуска исследовательского движка."""

import csv
from itertools import combinations
import json
from statistics import mean
from unittest import TestCase
from unittest.mock import patch

import panel_shift as panel


def _raw(n):
    with (panel.DOCS / f"review-{n:03}" / "Заезды.csv").open(encoding="utf-8-sig", newline="") as stream:
        return [(r["arm"], int(r["trainSeed"]), int(r["family"]), int(r["mapSeed"]), int(r["captures"]))
                for r in csv.DictReader(stream)]


class PanelShift(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = panel.report()
        cls.pairs = cls.data["pairs"]

    def test_population_and_directions(self):
        self.assertEqual(self.data, json.loads(json.dumps(self.data, allow_nan=False)))
        self.assertEqual(set(self.pairs), {"037", "038"})
        self.assertEqual([self.data["inputs"][i]["rows"] for i in ("031", "032", "037", "038")],
                         [900, 900, 1764, 1764])
        for key, growth, late, all_growth in (("037", 23, (267, 375), 23), ("038", 21, (199, 302), 19)):
            r = self.pairs[key]
            self.assertEqual(r["hard"]["improved"], growth)
            self.assertEqual((r["hard"]["lateBefore"], r["hard"]["lateAfter"]), late)
            self.assertEqual(r["all"]["improved"], all_growth)
            self.assertEqual(r["families"]["1"]["improved"], 9)
            self.assertEqual(r["families"]["2"]["improved"], 24)
            self.assertEqual(len(r["singleMapDelta"]), 8)
            self.assertGreater(min(r["singleMapDelta"].values()), 0)

    def test_ranks_by_raw_totals(self):
        for key, result in self.pairs.items():
            groups = result["ranks"]
            original, recent = _raw(int(key) - 6), _raw(int(key))
            for group, rank in groups.items():
                def order(rows):
                    totals = {s: sum(v for a, seed, f, _, v in rows
                                     if seed == s and f and a == f"{group}/normalized:1.8") for s in range(1141, 1147)}
                    self.assertEqual(len(set(totals.values())), 6)
                    return sorted(totals, key=totals.get, reverse=True)

                x, y = order(original), order(recent)
                self.assertEqual((rank["oldLeader"], rank["newLeader"]), (x[0], y[0]))
                self.assertEqual(rank["concordant"], sum(y.index(i) < y.index(j) for i, j in combinations(x, 2)))
                self.assertAlmostEqual(rank["spearman"], 1 - sum((x.index(i) - y.index(i))**2 for i in x) / 35)

    def test_tied_ranks(self):
        tied = dict(enumerate([3, 3, 2, 1, 0, 0]))
        result = panel._ranks(tied, tied)
        self.assertIsNone(result["oldLeader"])
        self.assertEqual(result["tied"], 2)
        self.assertEqual(result["concordant"], 13)
        self.assertAlmostEqual(result["spearman"], 1)
        self.assertIsNone(panel._ranks(tied, dict.fromkeys(tied, 1))["spearman"])

    def test_all_six_pairs_from_raw_rows(self):
        # По две оставшиеся частые карты и четыре карты каждого другого семейства.
        # Удвоение вклада каждой частой карты восстанавливает равный вес семейств.
        for key, result in self.pairs.items():
            source, current = _raw(int(key) - 6), _raw(int(key))
            base = mean(v for a, _, f, _, v in source if f and a.endswith("/normalized:1.8"))
            dense = sorted({m for _, _, f, m, _ in current if f == 2})
            cuts = result["exclusions"]
            self.assertEqual([tuple(r["omitted"]) for r in cuts], list(combinations(dense, 2)))
            self.assertEqual([r["omitted"] for r in cuts if r["hardDelta"] < 0], [[37122055, 37122056]])
            for row in [dict(result, omitted=[]), *cuts]:
                omit = row["omitted"]
                hard, a_hard, a_all, pooled = [], [], [], []
                for arm, _, f, m, value in current:
                    if m in omit:
                        continue
                    weight = 2 if omit and f == 2 else 1
                    if f and arm.endswith("/normalized:1.8"):
                        hard.extend([value] * weight)
                    if arm in ("A/adaptive:1.8", "A/normalized:1.8"):
                        signed = value if arm == "A/adaptive:1.8" else -value
                        a_all.extend([signed] * weight)
                        pooled.append(signed)
                        if f:
                            a_hard.extend([signed] * weight)
                self.assertEqual(len(hard), 576)
                change = row["hardDelta"] if omit else row["hard"]["delta"]
                self.assertAlmostEqual(change, mean(hard) - base)
                self.assertAlmostEqual(row["aSwitchHard"], sum(a_hard) / 144)
                self.assertAlmostEqual(row["aSwitchAll"], sum(a_all) / 216)
                self.assertAlmostEqual(row["aSwitchAllPooled"], sum(pooled) / (180 if omit else 216))
                self.assertGreater(row["aSwitchHard"], 0)

    def test_wrong_table_or_weights(self):
        original = panel.digest
        with patch.object(panel, "digest", side_effect=lambda p: "0" * 64 if p.suffix == ".csv" else original(p)):
            with self.assertRaises(ValueError):
                panel._read(31, panel.DOCS)
        old = panel._read(31, panel.DOCS)
        new = panel._read(37, panel.DOCS)
        new[1][0]["weightsSha256"] = "0" * 64
        with self.assertRaises(ValueError):
            panel._pair(31, old, new)
