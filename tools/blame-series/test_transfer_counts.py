"""Учёт реальных запусков и повторного использования строк в разборе 030."""
import json
import sqlite3
import unittest
from contextlib import closing
from hashlib import sha256
from itertools import product
from unittest.mock import patch

import audit_archive
import review_twenty as review
from recovery import recovery_outcomes
from robustness import paired_rows
from test_recovery import dataset
from test_stage_selection import scenario
from train_transfer import design


def example(number):
    if number in (29, 30):
        groups, cfg = dataset(primary="A" if number == 29 else "B")
        cfg.update(round=number, sourceRound=number - 4, steps=81920, evaluationTargets=3 if number == 29 else 1)
        report = recovery_outcomes(groups, cfg)
    else:
        cfg = design(number if number > 20 else 25)
        if number <= 20:
            del cfg["probe"]
        names = [f"{g}-seed{s}" for g, s in product(cfg["groups"], cfg["trainingSeeds"])]
        cfg.update(round=number, profileHashes=dict.fromkeys(names, "a" * 64),
                   weights={m + ".gz": sha256(m.encode()).hexdigest() for m in names})
        if number == 15:
            cfg["sourceRound"] = 13
        if "stages" in cfg:
            cfg.update(schedules=scenario()["schedules"], directResult=dict(weights=cfg["weights"].copy()),
                       stageScreens={str(t): dict(database=f"{t:064x}") for t in cfg["stages"]})
        elif "probe" in cfg:
            cfg["probeDatabase"] = "e" * 64
        groups, report = {}, {}
        for i, g in enumerate([*cfg["groups"], None]):
            arm = g + "/normalized:1.8" if g else "uniform"
            score = 1 + 2 * i if g else 1
            seeds = cfg["trainingSeeds"] if g else [0]
            groups[arm] = [dict(arm=arm, trainSeed=s, family=f, mapSeed=m, start=start,
                                captures=score, tailCaptures=score - 1, bins=[1] + [0] * 38 + [score - 1],
                                traceSha256=f"{arm}/{s}/{m}/{start}")
                           for s, (f, m), start in product(seeds, cfg["maps"], cfg["starts"])]
    rows = [r for batch in groups.values() for r in batch]
    metrics = {arm: dict(shows=len(batch), goals=sum(r["captures"] for r in batch))
               for arm, batch in groups.items()}
    if "stages" in cfg:
        # Приготовленная в scenario() пара совпадает, а отложенный отбор выбирает C.
        for name, g in (("early", "B"), ("full", "B"), ("delayed", "C")):
            metrics[name + "/normalized:1.8"] = metrics[g + "/normalized:1.8"]
    return cfg, rows, dict(report, metrics=metrics, pair=cfg["pair"])


class TransferCountsTest(unittest.TestCase):
    def collect(self, through, damage=None):
        # Сокращаем только расчёт интервалов. Обе стороны пары должны существовать на каждой сложной карте.
        def sensitivity(rows, left, right):
            return dict(observations=len(paired_rows(rows, left, right)))

        def local(n):
            cfg, rows, report = samples[n]
            return dict(round=n, networks=len(cfg["weights"]), cases=len(rows), steps=20000 * len(rows))

        def read(path):
            cfg, _, report = samples[int(path.parent.name[-3:])]
            return {"registration.json": cfg, "Итог.json": report}[path.name]

        def screen(path):
            staged = path.parents[2].name == "stages"
            n = int(path.parents[3 if staged else 1].name[-3:])
            cfg = samples[n][0]
            if staged:
                return cfg, cfg["stageScreens"][path.parents[1].name]["database"], (500,)
            return cfg, cfg["probeDatabase"], (500, 2000)

        def digest(path):
            if path.name != "probes.sqlite3":
                return "c" * 64
            return "bad" if damage == "hash" else screen(path)[1]

        def archive(path):
            cfg, _, lengths = screen(path)
            db = sqlite3.connect(":memory:")
            db.execute("CREATE TABLE packets(model TEXT, payload TEXT)")
            for m, h in product(cfg["profileHashes"], lengths):
                cases = [dict(horizon=h)] * (12000 // h)
                packet = dict(model=m, steps=h, cases=cases)
                db.execute("INSERT INTO packets VALUES (?,?)", (m, json.dumps(packet)))
            if damage == "missing":
                db.execute("DELETE FROM packets WHERE rowid=1")
            return closing(db)

        samples = {n: example(n) for n in range(12, through + 1)}
        if damage == "direct":
            samples[through][0]["directResult"]["weights"].popitem()
        if damage == "recovery":
            samples[through][2]["recovery"]["B"]["eligible"] += 1
        with patch.multiple(review, audit=lambda n: None, audit_archive=local, digest=digest, read_json=read,
                            read_cases=lambda p, c: samples[c["round"]][1], compare=sensitivity), \
                patch.object(audit_archive, "archive_db", archive):
            return {r["round"]: r for r in review.transfers(through)}

    def test_counts_and_selected_rows(self):
        data = self.collect(30)
        for n in range(12, 21):
            self.assertNotIn("totalSteps", data[n])
            self.assertEqual(data[n]["trained"], 0 if n in (12, 15) else 24)
        for n in (21, 22, 29, 30):
            row = data[n]
            self.assertEqual(row["networks"], 48 if n in (21, 22) else 12)
            self.assertEqual((row["trained"], row["totalLearningSteps"], row["screenRuns"]), (0, 0, 0))
            self.assertEqual(row["totalSteps"], row["steps"])
        for n in (23, 24, 25, 26, 27, 28):
            self.assertEqual((data[n]["trained"], data[n]["learningSteps"]), (24, 1966080))
        for n in (25, 26):
            row = data[n]
            self.assertEqual((row["screenRuns"], row["screenSteps"], row["screenPackets"]), (720, 576000, 48))
            self.assertEqual(row["screens"][0]["byHorizon"], {"500": 576, "2000": 144})
            self.assertEqual((row["screenDatabases"], row["repeatedNetworks"], row["totalSteps"]), (1, 0, 20542080))
        for n in (27, 28):
            row = data[n]
            self.assertEqual([s["stage"] for s in row["screens"]], [20480, 40960, 81920])
            self.assertEqual((row["screenRuns"], row["screenSteps"], row["screenPackets"]), (1728, 864000, 72))
            self.assertEqual((row["repeatedNetworks"], row["repeatedSteps"], row["screenDatabases"]), (24, 1966080, 3))
            self.assertEqual((row["totalLearningSteps"], row["totalSteps"]), (3932160, 22796160))
            self.assertEqual((row["cases"], row["differentTraces"]), (900, 900))
            self.assertEqual(row["hardSensitivity"]["observations"], 144)
            self.assertEqual(row["fractionAfter500"], (216 * 12) / (216 * 16 + 36))
            self.assertEqual(row["metrics"]["early/normalized:1.8"], row["metrics"]["B/normalized:1.8"])
        for n, main, other in ((29, "A", "B"), (30, "B", "A")):
            recovery = data[n]["recovery"]
            self.assertEqual(recovery[main]["meanDifference"], 0.1)
            self.assertEqual(recovery[main]["totals"]["onlyAdaptive"], 8)
            self.assertIsNone(recovery[other]["interval95"])

    def test_invalid_archive_or_report(self):
        for n, defect in ((25, "hash"), (27, "missing"), (28, "direct"), (30, "recovery")):
            with self.subTest(defect=defect), self.assertRaises(ValueError):
                self.collect(n, defect)


if __name__ == "__main__":
    unittest.main()
