"""Воспроизведение пар расписаний, публичного CSV и решения для одного слоя."""
from base64 import b64encode
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from audit_transfer import read_cases
from recovery import ADAPTIVE, CONTROL, recovery_fields
from test_recovery import raw
from train_transfer import design
from transfer_round import register_results, summarize
from yoked_study import YOKED, contrast, parse_row, verify_links


def fixture(number):
    cfg = dict(design(number), round=number, horizon=20000, weights={})
    starts = cfg["starts"]
    rows = []
    hot = b64encode(bytes(2500)).decode("ascii")
    captures = sum(1 << (i-1) for i in range(500, 20001, 500))
    mask = b64encode(captures.to_bytes(2500, "little")).decode("ascii")
    sample = raw(0, 0, CONTROL)
    for group, seed in product(cfg["groups"], cfg["trainingSeeds"]):
        checksum = f"{ord(group)*10000+seed:064x}"
        cfg["weights"][f"{group}-seed{seed}.gz"] = checksum
        for mode, (f, m), i in product(cfg["modes"], cfg["maps"], range(3)):
            uniform = mode == "uniform"
            if uniform and (group != "A" or seed != cfg["trainingSeeds"][0]):
                continue
            start = starts[i]
            row = dict(arm="uniform" if uniform else group + "/" + mode,
                       trainSeed=0 if uniform else seed, family=f, mapSeed=m, start=start,
                       policySeed=cfg["policySeed"] + start, checkpointSha256=checksum,
                       traceSha256=sample["traceSha256"], captures=40, first128=0, after128=40,
                       tailCaptures=10, stationarySteps=0, maxStationaryRun=0, stationaryTail=0,
                       hotSteps=0, hotSwitches=0, hotCaptures=0, targetCount=cfg["evaluationTargets"],
                       bins=[1]*40, **recovery_fields(sample))
            if mode != CONTROL and not uniform:
                row.update(hotMask=hot, captureMask=mask, multiCaptures=[])
                if mode == YOKED:
                    row.update(donorStart=starts[(i+1) % 3], donorFileSha256="b"*64,
                               donorTraceSha256=sample["traceSha256"])
                else:
                    row["adaptivePacketSha256"] = "b"*64
            rows.append(row)
    return cfg, rows


class YokedTrial(TestCase):
    def test_round_trip(self):
        cfg, rows = fixture(39)
        self.assertEqual(len(rows), 2628)
        result = summarize(rows, cfg)
        self.assertFalse(result["criterionMet"])
        self.assertEqual(result["schedules"]["D"]["mean"], 0)
        self.assertIsNone(result["recovery"]["C"]["meanDifference"])
        with TemporaryDirectory() as work:
            folder = Path(work)
            register_results(folder, cfg, rows, result)
            restored = read_cases(folder/"results/cases.csv", cfg)
            self.assertEqual(len(restored), len(rows))
            self.assertTrue(all(r == t for r, t in zip(rows, restored, strict=True)))
            self.assertEqual(result, summarize(restored, cfg))

    def test_bad_packet_identity(self):
        cfg, rows = fixture(40)
        arms = {name: [r for r in rows if r["arm"] == name] for name in {r["arm"] for r in rows}}
        arms["A/"+ADAPTIVE][1]["adaptivePacketSha256"] = "1"*64
        with self.assertRaises(ValueError):
            verify_links(arms, cfg)
        with self.assertRaises(ValueError):
            parse_row(dict(arm="B/"+YOKED))

    def test_matched_time(self):
        cfg, rows = fixture(40)
        own = [r for r in rows if r["arm"] == "D/"+ADAPTIVE]
        other = [r for r in rows if r["arm"] == "D/"+YOKED]
        for r in own:
            r["captures"] = 44
        self.assertTrue(contrast(other, own, cfg)["criterionMet"])
        own[-1]["captures"] = 43
        self.assertFalse(contrast(other, own, cfg)["criterionMet"])
        own[-1]["hotSteps"] = 1
        with self.assertRaises(ValueError):
            contrast(other, own, cfg)
