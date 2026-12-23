"""Воспроизводимость инженерных замеров без обучения и без доступа к контрольным точкам."""
import copy
import unittest

from benchmark_gradient import identify, verify
from repeat_gradient import summarize, verify_probe
from transfer_round import DOCS, read_json


class GradientSpeedTest(unittest.TestCase):
    def test_full_process_before_replay_and_after_adam(self):
        combined = read_json(DOCS / "combined-speed.json")
        adam = read_json(DOCS / "adam-speed.json")
        verify(combined)
        self.assertEqual(identify(combined["binaries"]), "combined")
        for row, original in zip(combined["runs"], adam["runs"], strict=True):
            for key in ("round", "first", "model", "steps", "updates", "checkpoint", "settings"):
                self.assertEqual(row[key], original[key])
            for version in ("candidate", "reference"):
                self.assertGreater(row["wallMs"][version], row["trainMs"][version])
        for field in ("checkpoint", "wallMs", "model", "first"):
            changed = copy.deepcopy(combined)
            row = changed["runs"][0]
            row[field] = combined["runs"][1][field]
            with self.assertRaises(ValueError):
                verify(changed)
        changed = copy.deepcopy(combined)
        changed["results"]["total"]["wallMs"]["medianRatio"] *= .99
        with self.assertRaises(ValueError):
            verify(changed)

    def test_only_archived_pair_for_end_to_end_times(self):
        from benchmark_gradient import BEFORE_REPLAY, ADAM_OPTIMIZED, DENSE_OPTIMIZED
        self.assertEqual(identify(dict(reference=BEFORE_REPLAY, candidate=ADAM_OPTIMIZED)), "combined")
        for old, new in [(ADAM_OPTIMIZED, BEFORE_REPLAY), (BEFORE_REPLAY, DENSE_OPTIMIZED)]:
            with self.assertRaises(ValueError):
                identify(dict(reference=old, candidate=new))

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

    def test_adam_reuses_dense_cases_and_exact_snapshots(self):
        adam = read_json(DOCS / "adam-speed.json")
        dense = read_json(DOCS / "dense-speed.json")
        self.assertEqual(identify(adam["binaries"]), "adam")
        verify(adam)
        for a, b in zip(adam["runs"], dense["runs"], strict=True):
            for name in ("round", "first", "model", "settings", "steps", "updates", "checkpoint"):
                self.assertEqual(a[name], b[name])
        for field in ("reference", "candidate"):
            corrupted = copy.deepcopy(adam)
            corrupted["binaries"][field] = dense["binaries"][field]
            with self.assertRaises(ValueError):
                verify(corrupted)
        altered = copy.deepcopy(adam)
        altered["runs"][2]["trainMs"]["candidate"] = float("nan")
        with self.assertRaises(ValueError):
            verify(altered)

    def test_dense_full_length_and_balanced_order(self):
        sample = read_json(DOCS / "dense-speed.json")
        verify(sample)
        self.assertEqual(identify(sample["binaries"]), "dense38")
        for n in (33, 34):
            for group in "ABCD":
                ordered = [r for r in sample["runs"] if r["round"] == n and r["model"][0] == group]
                self.assertEqual(sorted(r["first"] for r in ordered), ["candidate", "reference"])
                self.assertEqual(len({r["model"] for r in ordered}), 2)
        for key, value in (("round", 25), ("model", "A-seed941"), ("first", "candidate"),
                           ("checkpoint", "0" * 64), ("settings", "0" * 64), ("updates", 20223),
                           ("steps", 81919)):
            with self.subTest(key=key):
                changed = copy.deepcopy(sample)
                changed["runs"][0][key] = value
                with self.assertRaises(ValueError):
                    verify(changed)
        changed = copy.deepcopy(sample)
        changed["runs"][0]["wallMs"]["candidate"] = True
        with self.assertRaises(ValueError):
            verify(changed)
        changed = copy.deepcopy(sample)
        changed["binaries"]["reference"] = read_json(DOCS / "gradient-speed.json")["binaries"]["reference"]
        with self.assertRaises(ValueError):
            verify(changed)
        changed = copy.deepcopy(sample)
        changed["results"]["profiles"]["D"]["wallMs"]["medianRatio"] += .001
        with self.assertRaises(ValueError):
            verify(changed)
