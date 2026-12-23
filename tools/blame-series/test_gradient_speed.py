"""Воспроизводимость инженерных замеров без обучения и без доступа к контрольным точкам."""
import copy
import unittest

from benchmark_gradient import identify, verify
from repeat_gradient import summarize, verify_probe
from transfer_round import DOCS, read_json


class GradientSpeedTest(unittest.TestCase):
    def test_hashes_and_times_for_full_runs(self):
        older = read_json(DOCS / "gradient-speed.json")
        newer = read_json(DOCS / "gradient-skip.json")
        self.assertEqual(identify(older["binaries"]), "original")
        self.assertEqual(identify(newer["binaries"]), "onlySimd")
        for sample in older, newer:
            verify(sample)
            changed = copy.deepcopy(sample)
            changed["runs"][0]["trainMs"]["candidate"] = 0
            with self.assertRaises(ValueError):
                verify(changed)
            changed = copy.deepcopy(sample)
            changed["runs"][-1]["checkpoint"] = "0"*64
            with self.assertRaises(ValueError):
                verify(changed)
            changed = copy.deepcopy(sample)
            changed["binaries"]["candidate"] = changed["binaries"]["reference"]
            with self.assertRaises(ValueError):
                verify(changed)
        for a, b in zip(older["runs"], newer["runs"], strict=True):
            for key in ("first", "model", "round", "checkpoint", "settings"):
                self.assertEqual(a[key], b[key])

    def test_balanced_repeats_and_medians(self):
        probe = read_json(DOCS / "gradient-probe.json")
        extra = read_json(DOCS / "gradient-repeats.json")
        self.assertEqual(summarize(probe, extra["repeats"]), extra["summary"])
        for field in ("modes", "order", "ratio", "time", "median"):
            with self.subTest(field=field):
                changed = copy.deepcopy(probe)
                value = changed["measurement"]
                if field == "modes":
                    changed["modes"].reverse()
                if field == "order":
                    value["modeOrder"][1] = value["modeOrder"][0]
                if field == "ratio":
                    value["shapes"][0]["pairedRatios"]["11/01"] = .5
                if field == "time":
                    value["shapes"][1]["batchUs"][0][0] = float("inf")
                if field == "median":
                    value["shapes"][1]["medianUs"]["11"] = 1.
                with self.assertRaises(ValueError):
                    verify_probe(changed)
