"""Поштучная сверка локального и открытого учёта 031–040 на данных в памяти."""

from collections import defaultdict
from contextlib import closing
from copy import deepcopy
from itertools import product
import json
import sqlite3
from unittest import TestCase
from unittest.mock import patch

import audit_archive
import audit_review_thirty as public
import recovery
import review_twenty as local
import yoked_study
from routing_study import pause_counts
from test_routing_study import fixture as routing
from test_screen_transfer import fixture as screening, packets
from test_transfer_counts import example
from test_yoked_study import fixture as yoked


def replay(cfg):
    cfg["dll"] = "a" * 64
    runs, training = [], []
    for group, mode in (("A", "stock"), ("B", "pause128")):
        name = f"{group}-seed1341"
        original = cfg["weights"][name + ".gz"]
        runs.append(dict(model=name, repeatMode=mode, steps=81920, captures=11, original=original,
                         repeated="f" * 64 if group == "A" else original, weightsSha256="b" * 64,
                         payloadSha256="c" * 64, equalPayloadBytes=123))
        training.append(dict(model=name, weightsSha256="b" * 64, completedEpisodeCaptures=11))
    return dict(round=cfg["round"], dll=cfg["dll"], checks=runs), training


def sample(n):
    if n <= 34:
        cfg, rows, report = example(n)
        cfg["horizon"] = 20000
        report["criterionMet"] = False
        return cfg, rows, report
    cfg, rows = (routing if n <= 36 else screening if n <= 38 else yoked)(n)
    arms = defaultdict(list)
    for row in rows:
        arms[row["arm"]].append(row)
    report = dict(pair=cfg["pair"], criterionMet=False,
                  metrics={k: dict(shows=len(v), goals=sum(r["captures"] for r in v)) for k, v in arms.items()})
    if n <= 36:
        cfg["weights"] = {m + ".gz": "d" * 64 for m in cfg["routingReceipt"]}
        report["pauses"] = {g: pause_counts(arms[a]) for g, a in zip(cfg["groups"], cfg["pair"], strict=True)}
    elif n <= 38:
        cfg.update(probeDatabase="e" * 64, profileHashes={k[:-3]: "d" * 64 for k in cfg["weights"]})
        report.update(recovery.recovery_outcomes(arms, cfg))
    else:
        # Маски сверит сам сборщик. При создании контрольного отчёта второй проход не нужен.
        with patch.object(yoked_study, "verify_links"):
            report.update(yoked_study.outcomes(arms, cfg))
    return cfg, rows, report


def collect(n, damage=None):
    """Обходим только проверяемый номер. Файловые чтения и полные интервалы отключены."""
    with patch.object(recovery, "paired_interval", return_value=[0, 0]), \
            patch.object(yoked_study, "paired_interval", return_value=[0, 0]):
        cfg, rows, report = sample(n)
        docs = {"registration.json": cfg, "Итог.json": report}
        if n in (35, 36):
            recorded, train = replay(cfg)
            docs.update({"Повтор обучения.json": recorded, "report.json": deepcopy(recorded),
                         "Обучение.json": train})
            if damage == "repeat":
                docs["report.json"]["checks"].pop()
            if damage == "pauses":
                report["pauses"]["A"]["early"] += 1
        if n in (37, 38):
            groups = packets(cfg)
            docs["Короткий отбор.json"] = dict(packets=groups)
            if damage == "public":
                groups["A-seed1141"]["2"]["cases"].pop()
        if damage == "schedule":
            report["schedules"]["D"]["own"]["hotSteps"] += 1

        def database(path):
            db = sqlite3.connect(":memory:")
            db.execute("CREATE TABLE packets(model TEXT, starts INTEGER, payload TEXT)")
            for name, width in product(groups, (2, 3)):
                packet = groups[name][str(width)]
                if name == "A-seed1141" and width == 2:
                    if damage == "missing":
                        continue
                    if damage == "starts":
                        width = 3
                    if damage == "budget":
                        packet = groups[name]["3"]
                db.execute("INSERT INTO packets VALUES (?,?,?)", (name, width, json.dumps(packet)))
            return closing(db)

        def audited(number):
            return dict(round=number, networks=len(cfg["weights"]), cases=len(rows),
                        packets=len(rows) // 3, steps=20000 * len(rows), forecasts=n - 1,
                        criterion=report["criterionMet"])

        reads = dict(read_json=lambda path: docs[path.name], read_cases=lambda path, cfg: rows)
        with patch.multiple(local, **reads, audit=lambda number: None, audit_archive=audited,
                            compare=lambda *args: {}, digest=lambda path: "e" * 64), \
                patch.object(local, "range", lambda a, b: range(n, b), create=True), \
                patch.object(audit_archive, "archive_db", database), patch.multiple(public, **reads):
            outside = public.recount(n)
            inside, = local.transfers(n)
            return outside, inside


class FortyCosts(TestCase):
    def test_ten_rounds(self):
        for n in range(31, 41):
            with self.subTest(n=n):
                outside, inside = collect(n)
                self.assertEqual(public.concise(inside), outside)
                trained = 24 if n <= 34 else 12 if n <= 36 else 0
                repeated = 2 if n in (35, 36) else 0
                shows = 900 if n <= 34 else 468 if n <= 36 else 1764 if n <= 38 else 2628
                self.assertEqual((inside["trained"], inside["repeatedNetworks"]), (trained, repeated))
                self.assertEqual(inside["totalLearningSteps"], (trained + repeated) * 81920)
                self.assertEqual((inside["cases"], inside["packets"]), (shows, shows // 3))
                self.assertEqual(inside["totalSteps"], (trained + repeated) * 81920 + shows * 20000 +
                                 (480000 if n in (37, 38) else 0))
                if n in (35, 36):
                    self.assertNotIn("recovery", inside)
                    self.assertEqual(inside["pauses"]["A"]["unresolved"], 144)
                    self.assertEqual(inside["pauses"]["B"]["early"], 0)
                if n in (37, 38):
                    self.assertEqual((inside["screenPackets"], inside["screenRuns"], inside["screenDatabases"]),
                                     (48, 960, 1))
                    self.assertEqual(inside["screens"][0]["byHorizon"], {"500": 960})
                    self.assertEqual(inside["screens"][0]["byStarts"], {"2": 384, "3": 576})
                if n >= 37:
                    self.assertEqual(set(inside["recovery"]), set("ABCD"))
                if n >= 39:
                    self.assertEqual(set(inside["schedules"]), {"A", "B", "C", "D", "all"})
                    self.assertEqual(inside["primary"], ["D/yoked:1.8", "D/adaptive:1.8"])

    def test_reject_substitutions(self):
        for n, damage in ((35, "repeat"), (36, "pauses"), (37, "starts"), (38, "budget"),
                          (37, "missing"), (38, "public"), (40, "schedule")):
            with self.subTest(n=n, damage=damage), self.assertRaises(ValueError):
                collect(n, damage)

    def test_total_boundary(self):
        entries = [dict(round=n, trained=1, learningSteps=2, repeatedNetworks=3, repeatedSteps=4,
                        screenRuns=5, screenSteps=6, packets=7, cases=8, steps=9) for n in range(12, 41)]
        self.assertEqual(public.totals(entries[:19])["trained"], 19)
        self.assertEqual(public.totals(entries, through=40)["screenSteps"], 29 * 6)
        with self.assertRaises(ValueError):
            public.totals(entries)
        with self.assertRaises(ValueError):
            public.totals(entries[:19] + entries[20:], through=40)
