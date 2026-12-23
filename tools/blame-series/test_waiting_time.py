"""Дополнительные проверки ограниченного ожидания."""
from copy import deepcopy
from unittest import TestCase

from waiting_time import matched_pairs, one_round, summarize_segment, waiting
from transfer_round import DOCS, read_json
from audit_transfer import read_cases


def record(event, pause=1000):
    return dict(pauseStep=pause, recoveryStep=event, captures=int(event > 0))


class WaitTests(TestCase):
    def test_endpoints_and_missing_event(self):
        for size in (1000, 10000):
            end = 10000 + size
            self.assertEqual(waiting(record(10001, 10000), size), 1)
            self.assertEqual(waiting(record(end, 10000), size), size)
            self.assertEqual(waiting(record(0, 10000), size), size)
            result = summarize_segment([(record(end, 10000), record(0, 10000))], size)
            self.assertEqual((result["controlHits"], result["adaptiveHits"], result["same"]), (1, 0, 1))
        for x in [record(0, 10001), record(0, 0), record(1000), record(20001)]:
            with self.assertRaises(ValueError):
                waiting(x, 1000)

    def test_area_under_non_recovery_curve(self):
        pairs = [(record(1001), record(1999)), (record(2000), record(0)),
                 (record(0), record(1130)), (record(7000), record(2000))]
        for length in (1000, 10000):
            z = summarize_segment(pairs, length)
            for i, label in enumerate(("control", "adaptive")):
                area = sum(sum(x[i]["recoveryStep"] == 0 or x[i]["recoveryStep"] > 1000 + j
                               for x in pairs) for j in range(length))
                self.assertEqual(z[label], area)
            self.assertEqual(z["saved"], z["control"] - z["adaptive"])

    def test_actual_prefix_and_completeness(self):
        folder = DOCS / "review-029"
        cfg = read_json(folder / "registration.json")
        rows = read_cases(folder / "Заезды.csv", cfg)
        a, b = next(matched_pairs(rows, cfg, "A"))
        for invalid in (rows + [a], [r for r in rows if r is not a]):
            with self.assertRaises(ValueError):
                list(matched_pairs(invalid, cfg, "A"))
        wrong = deepcopy(b)
        wrong["prefixSha256"] = "0" * 64
        with self.assertRaises(ValueError):
            list(matched_pairs([wrong if r is b else r for r in rows], cfg, "A"))
        first = one_round(29)[0]
        self.assertEqual(first["eligible"], 106)
        self.assertAlmostEqual(first["1000"]["saved"], 146.2727031568363)
