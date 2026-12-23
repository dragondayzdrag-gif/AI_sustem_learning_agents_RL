"""Проверки восстановления вида захвата из ручных запусков."""
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from manual_hits import ROOT, hits, summarize, validate, web_check
from transfer_round import read_json


class ManualHitsTest(unittest.TestCase):
    def test_isolated_reward(self):
        self.assertEqual(hits(3, .01999999955), 2)
        self.assertEqual(hits(3, 0), 0)
        for a, b in ((2, .03), (1, -.01), (3, .013), (4, float("nan")), (2.1, .02)):
            with self.assertRaises(ValueError):
                hits(a, b)
        good = next(e["settings"] for e in read_json(ROOT / "web/data/index.json")["experiments"]
                    if e["id"] == "E134")
        validate(good)
        for key in ("ShotReward", "StepReward", "CollisionReward", "CaptureReward", "TimeoutReward",
                    "ApproachReward", "PlaybackTemperature"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate(dict(good, **{key: .01}))

    def test_aligned_blocks(self):
        rows = [(s, i, 3, 2) for s in (10000, 20000) for i in range(5)]
        r = summarize(rows, 10000, 20000)
        self.assertEqual((r["score"], r["hits"], r["contacts"]), (15, 10, 5))
        self.assertEqual(r["hitsByStart"], [2] * 5)
        for broken in (rows[:-1], rows + rows[-1:], rows[:-1] + rows[-2:-1]):
            with self.assertRaises(ValueError):
                summarize(broken, 0, 20000)

    def test_common_website_records_only(self):
        rows = [(s, i, 3, 2) for s in (10000, 20000) for i in range(5)]
        record = dict(step=20000, episodes=5, meanScore=3, meanReturn=.02, successRate=1)
        with TemporaryDirectory() as work:
            path = Path(work) / "check.json"
            path.write_text(json.dumps({"eval": [record]}), encoding="utf-8")
            self.assertEqual(web_check(rows, path)["points"], 1)
            for bad in ([record, record], [dict(record, meanReturn=.01)], [dict(record, episodes=4)]):
                path.write_text(json.dumps({"eval": bad}), encoding="utf-8")
                with self.assertRaises(ValueError):
                    web_check(rows, path)
