"""Пересчёт доли затяжных пауз, границы эпизодов и привязка телеметрии."""
import base64
import struct
import unittest

from pause_duration import measure, report, summarize
from transfer_round import DOCS, read_json


def sample(values):
    payload = struct.pack("<32768H", *values)
    return dict(explorationRouting=dict(pauseHistory=base64.b64encode(payload).decode("ascii")))


class PauseDurationTests(unittest.TestCase):
    def test_strict_start_and_end(self):
        zeros = sample([0] * 32768)
        self.assertEqual(measure(zeros), dict(observed=32768, starts=0, longSteps=0))
        # Четыре среды, по восемь эпизодов без сбора. После паузы 1023 идёт сброс.
        series = sample([t for t in range(1024) for _ in range(4)] * 8)
        self.assertEqual(measure(series), dict(observed=32768, starts=32, longSteps=896 * 32))
        with self.assertRaises(ValueError):
            measure(sample([129] * 32768))

    def test_first_discovery_and_tamper(self):
        data = report(35)
        self.assertEqual(data["increased"], 6)
        for group, starts, steps in [("A", 233, 32808), ("B", 240, 47028)]:
            row = data["groups"][group]
            self.assertEqual((row["observed"], row["starts"], row["longSteps"]), (196608, starts, steps))
        folder = DOCS / "review-035"
        rows = read_json(folder / "Обучение.json")
        cfg = read_json(folder / "registration.json")
        with self.assertRaises(ValueError):
            summarize(rows[:-1], cfg)
        rows[0]["explorationRouting"]["pauseHistory"] = rows[1]["explorationRouting"]["pauseHistory"]
        with self.assertRaises(ValueError):
            summarize(rows, cfg)
