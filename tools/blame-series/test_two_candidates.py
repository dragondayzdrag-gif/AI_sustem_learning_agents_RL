"""Перебор ограниченного выбора двух кандидатов."""
import unittest
from unittest.mock import patch

from profile_transfer import read_task

from two_candidates import evaluate, selection, study


class TwoCandidatesTest(unittest.TestCase):
    def test_ties_and_first_seed(self):
        seeds = list(range(6))
        picked = selection(seeds, {i: 0 for i in seeds})
        self.assertEqual(len(set(picked)), 30)
        for i in seeds:
            self.assertEqual(sum(s == i for s, t, w in picked), 5)
            self.assertEqual(sum(w == i for s, t, w in picked), 2 * (5 - i))
        with self.assertRaises(ValueError):
            selection(seeds, {0: 1})

    def test_two_runs_and_both_selection_charges(self):
        seeds = list(range(6))
        records = {(g, s): dict(total=360, hard=240, late=12, active=480) for g in "AD" for s in seeds}
        scores = {i: i for i in seeds}
        cycle = {(g, s): 30 if g == "A" else 12 for g, s in records}
        wall = {k: v+5 for k, v in cycle.items()}
        probe = {i: 1 for i in seeds}
        report = evaluate(seeds, records, scores, cycle, probe, wall)
        self.assertEqual(report["training"]["ratio"], .8)
        self.assertEqual(report["wall"]["withScreen"], 36 / 35)
        self.assertEqual(report["wall"]["paired"], dict(orders=30, minRatio=36/35, maxRatio=36/35, faster=0))
        self.assertEqual(report["retainedFirst"], 6)
        self.assertEqual(report["hardGainToD"], 0)
        self.assertEqual(report["winners"], {str(i): i for i in seeds})
        records["D", 5]["hard"] = 0
        changed = evaluate(seeds, records, scores, cycle, probe)
        self.assertIsNone(changed["wall"])
        self.assertEqual(changed["retainedFirst"], 0)
        self.assertAlmostEqual(changed["hardRatio"], 2 / 3)
        self.assertEqual(changed["winners"], report["winners"])

    def test_selection_follows_profile_identity_across_tables(self):
        task = read_task(27)
        task["profiles"]["A"], task["profiles"]["D"] = task["profiles"]["D"], task["profiles"]["A"]
        original = study(27)
        with patch("two_candidates.read_task", return_value=task):
            reversed_pair = study(27)
        self.assertEqual(reversed_pair["reference"], original["randomD"])
        self.assertEqual(reversed_pair["randomD"], original["reference"])
        self.assertNotEqual(reversed_pair["winners"], original["winners"])
        for key in ("training", "wall"):
            self.assertAlmostEqual(reversed_pair[key]["dualMs"], 2 * original[key]["singleMs"])
            self.assertAlmostEqual(reversed_pair[key]["singleMs"] * 2, original[key]["dualMs"])

    def test_real_candidates(self):
        pilot = study(25)
        self.assertEqual(pilot["winners"]["941"], 5)
        self.assertEqual(sum(pilot["winners"].values()), 15)
        self.assertAlmostEqual(pilot["hardGainToD"], 7.85138888888889)
        self.assertLess(pilot["allRatio"], .9)
        self.assertGreater(pilot["hardRatio"], 1.)
        self.assertIsNone(pilot["wall"])
        triple = study(27)
        self.assertGreater(triple["wall"]["withScreen"], 1.)
        self.assertGreater(triple["wall"]["paired"]["minRatio"], 1.)
        self.assertEqual(triple["wall"]["paired"]["faster"], 0)
        self.assertLess(triple["training"]["ratio"], .9)
