"""Проверка цепочки ступеней на синтетических снимках без запуска .NET и обучения."""
import gzip
import hashlib
import io
import json
import sqlite3
import subprocess
import tempfile
import unittest
from contextlib import closing, redirect_stdout
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import train_transfer
from audit_archive import check_training
from stage_training import check_public_training, materialize, train_to, validate_stages


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


def snapshot(folder):
    """Замечаем также перезапись теми же байтами или замену файла."""
    return {f.relative_to(folder): (sha(f.read_bytes()), f.stat().st_ino, f.stat().st_mtime_ns)
            for f in folder.rglob("*") if f.is_file()}


class StageTrainingTest(unittest.TestCase):
    order = ["D-seed41", "A-seed41", "A-seed43", "D-seed43"]
    stages = [16, 32, 64]

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.series = Path(tmp.name)
        self.dll = self.series / "synthetic.dll"
        self.dll.write_bytes(b"synthetic")
        self.configure(27)
        self.process = self.enterContext(patch("subprocess.run", side_effect=self.cli))

    def configure(self, number):
        self.folder = self.series / f"round-{number:03}"
        self.cfg = dict(round=number, groups=["A", "D"], trainingSeeds=[41, 43], orders=[["D", "A"], ["A", "D"]],
                        steps=64, stages=self.stages.copy(), samplingSeeds={"41": 941, "43": 943},
                        defaults=dict(WarmupSteps=8, TrainEvery=4, GradientSteps=1, TargetUpdateInterval=3,
                                      NStep=3, TargetCount=3 if number == 27 else 1, ReplayCapacity=128),
                        profiles=dict(A=dict(BatchSize=4, HiddenLayers=[64, 64]),
                                      D=dict(BatchSize=2, HiddenLayers=[40, 64])),
                        dll=sha(self.dll.read_bytes()), replayDrawsPerStep=32, profileHashes={}, stageResults={})
        (self.folder / "profiles").mkdir(parents=True)
        (self.folder / "registration").mkdir()
        for model in self.order:
            group, suffix = model.split("-seed")
            profile = dict(self.cfg["defaults"], **self.cfg["profiles"][group], Name=model, Seed=int(suffix))
            self.profile(model).write_bytes(encode(profile))
            self.cfg["profileHashes"][model] = sha(self.profile(model).read_bytes())
        (self.folder / "registration/design.json").write_bytes(encode(self.cfg))
        self.calls, self.originals = [], {}

    def profile(self, model):
        return self.folder / "profiles" / (model + ".json")

    def stage(self, step):
        return self.folder / "stages" / str(step)

    def cli(self, command, *, check, **kwargs):
        """Имитируем только границу процесса. Все файлы после его завершения создаёт проверяемый код."""
        command = list(map(str, command))
        self.assertTrue(check)
        self.assertEqual(command[:3], ["fake-dotnet", str(self.dll), "train"])
        args = dict(zip(command[3::2], command[4::2], strict=True))
        self.assertEqual(len(command), 3 + 2 * len(args))
        step = int(args["--steps"])
        index = self.stages.index(step)
        previous = self.stages[index - 1] if index else 0
        model = Path(args["--settings"]).stem
        self.calls.append((step, model))
        self.assertEqual(Path(args["--settings"]), self.profile(model))
        settings = json.loads(self.profile(model).read_bytes())
        seed = settings["Seed"]
        keys = {"--settings", "--steps", "--replay-draws-per-step", "--out"}
        self.assertEqual(set(args), keys | ({"--checkpoint"} if previous else {"--sampling-seed"}))
        self.assertEqual(args["--replay-draws-per-step"], "32")
        parent = None
        if previous:
            source = self.stage(previous) / "training" / model
            self.assertEqual(Path(args["--checkpoint"]), source / "checkpoint.gz")
            payload, stats = self.originals[previous, model]
            self.assertEqual((source / "checkpoint.gz").read_bytes(), payload)
            self.assertEqual((source / "summary.json").read_bytes(), encode(stats))
            parent = sha(payload)
        else:
            self.assertEqual(args["--sampling-seed"], str(seed + 900))

        # Независимый счёт по сетке 8, 12, 16, … без вызова функции расписания из проекта.
        total = len(range(8, step + 1, 4))
        updates = total - len(range(8, previous + 1, 4))
        first, second = settings["HiddenLayers"]
        payload = gzip.compress(encode([model, step, parent]), mtime=0)
        stats = dict(schemaVersion=1, checkpointFile="checkpoint.gz", checkpointSha256=sha(payload),
                     checkpointBytes=len(payload), weightsSha256=sha(b"weights" + payload),
                     settingsSha256=sha(encode(settings)), inputCheckpointSha256=parent,
                     steps=step, initialSteps=previous, seed=seed, nStep=3, totalUpdates=total,
                     totalEpisodes=step // 7, episodeCount=step // 7 - previous // 7, replayCount=step - 2,
                     updates=updates, successfulEpisodes=1, completedEpisodeCaptures=2 + index,
                     completedEpisodeReturnSum=index - 1.25, parameterCount=39 * first + (first + 6) * second + 5,
                     lastLoss=4.5 / step, lastTdError=3.0 / step, epsilon=1 - step / 100, trainMs=(index + 1) / 64,
                     replayDrawsPerStep=32, extraReplayDraws=32 * (step - previous) - updates * settings["BatchSize"])
        if not previous:
            stats["samplingSeed"] = seed + 900
        target = Path(args["--out"])
        self.assertTrue(target.is_relative_to(self.stage(step)))
        target.mkdir()
        (target / "checkpoint.gz").write_bytes(payload)
        (target / "summary.json").write_bytes(encode(stats))
        self.originals[step, model] = payload, stats
        return subprocess.CompletedProcess(command, 0)

    def train(self, step):
        return train_to(self.cfg, self.folder, "fake-dotnet", self.dll, step)

    def register(self, *steps):
        for step in steps:
            self.cfg["stageResults"][str(step)] = self.train(step)

    def test_one_stage_at_a_time_and_exact_archive(self):
        previous, parent = 0, None
        expected = {}
        for step in self.stages:
            self.calls.clear()
            self.register(step)
            self.assertEqual(self.calls, [(step, model) for model in self.order])
            stage = self.stage(step)
            raw = (stage / "report.json").read_bytes()
            self.assertNotIn(self.series.name.encode(), raw)
            report = json.loads(raw)
            expected[str(step)] = report
            self.assertEqual((report["round"], report["initialSteps"], report["steps"]), (27, previous, step))
            self.assertEqual(report["order"], self.order)
            self.assertEqual(report["previousReportSha256"], parent)
            self.assertEqual(report["dllSha256"], self.cfg["dll"])
            database = stage / "training.sqlite3"
            weights = {}
            with closing(sqlite3.connect(database.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
                self.assertEqual(db.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
                self.assertEqual(db.execute("SELECT COUNT(*) FROM models").fetchone()[0], len(self.order))
                for model in self.order:
                    payload, stats = self.originals[step, model]
                    source = stage / "training" / model
                    self.assertEqual((source / "summary.json").read_bytes(), encode(stats))
                    self.assertEqual((source / "checkpoint.gz").read_bytes(), payload)
                    self.assertTrue((source / "receipt.json").is_file())
                    self.assertEqual((stage / "weights" / (model + ".gz")).read_bytes(), payload)
                    weights[model + ".gz"] = sha(payload)
                    row = report["models"][model]
                    self.assertGreater(row["wallMs"], 0)
                    self.assertEqual(row["summary"], stats)
                    self.assertEqual(row["summaryJson"], encode(stats).decode())
                    self.assertEqual(row["summarySha256"], sha(encode(stats)))
                    self.assertEqual(row["profileSha256"], self.cfg["profileHashes"][model])
                    record = db.execute("SELECT profile,stats,checkpoint,wallMs,summarySha256 FROM models WHERE name=?",
                                        (model,)).fetchone()
                    self.assertEqual(record, (self.profile(model).read_text(encoding="utf-8"), encode(stats).decode(),
                                              payload, row["wallMs"], sha(encode(stats))))
            self.assertEqual(report["weights"], weights)
            receipt = dict(weights=weights, stageReport=sha(raw), stageDatabase=sha(database.read_bytes()))
            self.assertEqual(report["stageDatabase"], receipt["stageDatabase"])
            self.assertEqual(self.cfg["stageResults"][str(step)], receipt)
            before = snapshot(self.folder)
            self.assertEqual(validate_stages(self.cfg, self.folder, local=True), expected)
            self.assertEqual(self.train(step), receipt)
            self.assertEqual(snapshot(self.folder), before)
            self.assertEqual(len(self.calls), len(self.order))
            previous, parent = step, sha(raw)

    def test_interruption_preserves_first_model_and_checks_it_on_retry(self):
        def fail_second(command, **kwargs):
            if self.calls:
                raise subprocess.CalledProcessError(1, command)
            return self.cli(command, **kwargs)

        self.process.side_effect = fail_second
        with self.assertRaises(subprocess.CalledProcessError):
            self.train(16)
        first = self.stage(16) / "training" / self.order[0]
        self.assertTrue((first / "receipt.json").is_file())
        self.assertFalse((self.stage(16) / "report.json").exists())
        self.process.side_effect = self.cli
        self.process.reset_mock()
        summary = first / "summary.json"
        original = summary.read_bytes()
        summary.write_bytes(original + b" ")
        with self.assertRaises(ValueError):
            self.train(16)
        self.process.assert_not_called()
        self.assertEqual(summary.read_bytes(), original + b" ")
        summary.write_bytes(original)
        before = snapshot(first)
        self.register(16)
        self.assertEqual(snapshot(first), before)
        self.assertEqual(self.calls, [(16, model) for model in self.order])
        self.assertEqual(self.process.call_count, len(self.order) - 1)

    def test_wall_time_is_per_process_and_recovered_before_external_registration(self):
        # Четыре разных интервала, большие паузы между вызовами и отдельный счётчик trainMs.
        ticks = [t for i in range(1, 5) for t in (i * 10**9, i * 10**9 + i * 1_500_000)]
        with patch("stage_training.time.perf_counter_ns", side_effect=ticks):
            receipt = self.train(16)
        report = json.loads((self.stage(16) / "report.json").read_bytes())
        self.assertEqual([report["models"][name]["wallMs"] for name in self.order], [1.5, 3.0, 4.5, 6.0])
        self.assertFalse(self.cfg["stageResults"])
        before = snapshot(self.folder)
        self.process.reset_mock()
        self.assertEqual(self.train(16), receipt)
        self.process.assert_not_called()
        self.assertEqual(snapshot(self.folder), before)

    def test_unregistered_or_out_of_order_stage_cannot_be_a_parent(self):
        for step in (0, 15, 17, 32, 64):
            with self.subTest(step=step), self.assertRaises(ValueError):
                self.train(step)
        self.process.assert_not_called()
        result = self.train(16)
        self.process.reset_mock()
        with self.assertRaises(ValueError):
            self.train(32)
        self.cfg["stageResults"]["16"] = result
        with self.assertRaises(ValueError):
            self.train(64)
        with self.assertRaises(ValueError):
            materialize(self.cfg, self.folder)
        self.process.assert_not_called()
        self.assertFalse((self.folder / "training").exists())

    def test_bad_schedule_is_rejected_even_with_balanced_draws_and_totals(self):
        def incorrect_schedule(command, **kwargs):
            completed = self.cli(command, **kwargs)
            path = Path(command[command.index("--out") + 1]) / "summary.json"
            row = json.loads(path.read_bytes())
            row["updates"] -= 1
            row["totalUpdates"] -= 1
            row["extraReplayDraws"] += 2  # У первой модели D размер пакета равен двум.
            path.write_bytes(encode(row))
            return completed

        self.process.side_effect = incorrect_schedule
        with self.assertRaises(ValueError):
            self.train(16)
        self.assertEqual(self.calls, [(16, self.order[0])])
        self.assertFalse((self.stage(16) / "report.json").exists())

    def test_duplicate_cli_field_cannot_be_hidden_by_last_value(self):
        def duplicate(command, **kwargs):
            completed = self.cli(command, **kwargs)
            path = Path(command[command.index("--out") + 1]) / "summary.json"
            path.write_bytes(b'{"samplingSeed":-1,' + path.read_bytes()[1:])
            return completed

        self.process.side_effect = duplicate
        with self.assertRaises(ValueError):
            self.train(16)
        self.assertEqual(self.calls, [(16, self.order[0])])
        self.assertFalse((self.stage(16) / "report.json").exists())

    def test_local_changes_prevent_resume_without_overwrite(self):
        self.register(16)
        self.process.reset_mock()
        stage = self.stage(16)
        model = self.order[-1]
        source = stage / "training" / model
        for path in (self.dll, self.profile(model), stage / "report.json", stage / "training.sqlite3",
                     source / "checkpoint.gz", source / "summary.json", stage / "weights" / (model + ".gz")):
            with self.subTest(path=path.name):
                original = path.read_bytes()
                path.write_bytes(original + b" ")
                before = snapshot(self.folder)
                try:
                    with self.assertRaises(ValueError):
                        self.train(32)
                    self.process.assert_not_called()
                    self.assertEqual(before, snapshot(self.folder))
                finally:
                    path.write_bytes(original)

    def test_public_reports_without_local_files_and_broken_external_hashes(self):
        self.register(16, 32)
        public = self.series / "public"
        reports = {}
        for step in (16, 32):
            file = public / "stages" / str(step) / "report.json"
            file.parent.mkdir(parents=True)
            file.write_bytes((self.stage(step) / "report.json").read_bytes())
            reports[str(step)] = json.loads(file.read_bytes())
        before = snapshot(public)
        self.assertEqual(validate_stages(self.cfg, public, local=False), reports)
        with self.assertRaises((ValueError, FileNotFoundError)):
            validate_stages(self.cfg, public, local=True)
        self.assertEqual(snapshot(public), before)
        for field in ("weights", "stageDatabase", "stageReport"):
            bad = deepcopy(self.cfg)
            result = bad["stageResults"]["16"]
            if field == "weights":
                result[field][self.order[0] + ".gz"] = "0" * 64
            else:
                result[field] = "0" * 64
            with self.subTest(field=field), self.assertRaises(ValueError):
                validate_stages(bad, public, local=False)
        bad = deepcopy(self.cfg)
        del bad["stageResults"]["16"]
        with self.assertRaises(ValueError):
            validate_stages(bad, public, local=False)

    def test_public_semantics_even_if_report_and_summary_hashes_are_recomputed(self):
        self.register(16, 32)
        file = self.stage(32) / "report.json"
        valid = json.loads(file.read_bytes())
        for key, value in (("initialSteps", 0), ("inputCheckpointSha256", "0" * 64), ("samplingSeed", 941),
                           ("checkpointSha256", "0" * 64), ("totalEpisodes", 9), ("updates", 0),
                           ("extraReplayDraws", 1), ("replayDrawsPerStep", 16), ("trainMs", -1),
                           ("trainMs", 1000000)):
            report = deepcopy(valid)
            row = report["models"][self.order[0]]
            row["summary"][key] = value
            text = encode(row["summary"])
            row.update(summaryJson=text.decode(), summarySha256=sha(text))
            file.write_bytes(encode(report))
            self.cfg["stageResults"]["32"]["stageReport"] = sha(file.read_bytes())
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_stages(self.cfg, self.folder, local=False)
        for key, value in (("previousReportSha256", "0" * 64), ("order", self.order[::-1]), ("initialSteps", 0)):
            file.write_bytes(encode(dict(valid, **{key: value})))
            self.cfg["stageResults"]["32"]["stageReport"] = sha(file.read_bytes())
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_stages(self.cfg, self.folder, local=False)

    def test_local_database_contents_checked_beyond_external_hash(self):
        self.register(16)
        stage = self.stage(16)
        database = stage / "training.sqlite3"
        with closing(sqlite3.connect(database)) as db, db:
            db.execute("UPDATE models SET checkpoint=? WHERE name=?", (b"wrong", self.order[0]))
        file = stage / "report.json"
        report = json.loads(file.read_bytes())
        report["stageDatabase"] = sha(database.read_bytes())
        file.write_bytes(encode(report))
        self.cfg["stageResults"]["16"].update(stageDatabase=report["stageDatabase"], stageReport=sha(file.read_bytes()))
        self.assertEqual(validate_stages(self.cfg, self.folder, local=False), {"16": report})
        with self.assertRaises(ValueError):
            validate_stages(self.cfg, self.folder, local=True)

    def test_active_journal_blocks_local_audit_and_resume(self):
        self.register(16)
        self.process.reset_mock()
        journal = self.stage(16) / "training.sqlite3-wal"
        journal.write_bytes(b"unfinished")
        with self.assertRaises(ValueError):
            validate_stages(self.cfg, self.folder, local=True)
        with self.assertRaises(ValueError):
            self.train(32)
        self.process.assert_not_called()
        self.assertEqual(journal.read_bytes(), b"unfinished")

    def test_equal_bytes_through_a_link_are_not_a_trusted_parent(self):
        self.register(16)
        self.process.reset_mock()
        source = self.stage(16) / "training" / self.order[0] / "checkpoint.gz"
        other = self.series / "copy.gz"
        original = source.read_bytes()
        source.rename(other)
        try:
            source.symlink_to(other)
        except OSError as exc:
            self.skipTest(f"Нет доступа к созданию символической ссылки: {exc}")
        with self.assertRaises(ValueError):
            self.train(32)
        self.process.assert_not_called()
        self.assertTrue(source.is_symlink())
        self.assertEqual(other.read_bytes(), original)

    def test_materialized_summaries_and_archive_import_do_not_retrain(self):
        self.configure(28)
        self.register(*self.stages)
        self.process.reset_mock()
        self.process.side_effect = AssertionError("Повторное обучение при импорте")
        before = snapshot(self.folder / "stages")
        materialize(self.cfg, self.folder)
        for model in self.order:
            parts = [self.originals[step, model][1] for step in self.stages]
            merged = dict(parts[-1], initialSteps=0, inputCheckpointSha256=None, samplingSeed=parts[0]["samplingSeed"],
                          stageReports=[self.cfg["stageResults"][str(s)]["stageReport"] for s in self.stages])
            for name in ("updates", "extraReplayDraws", "episodeCount", "successfulEpisodes",
                         "completedEpisodeCaptures", "completedEpisodeReturnSum", "trainMs"):
                merged[name] = sum(part[name] for part in parts)
            storage = self.folder / "training" / model
            self.assertEqual(json.loads((storage / "summary.json").read_bytes()), merged)
            self.assertEqual((storage / "checkpoint.gz").read_bytes(), self.originals[64, model][0])
        imported = snapshot(self.folder / "training")
        materialize(self.cfg, self.folder)
        self.assertEqual(snapshot(self.folder / "training"), imported)
        prepared = patch.object(train_transfer, "prepare", return_value=(self.cfg, self.folder))
        with prepared, redirect_stdout(io.StringIO()):
            train_transfer.train(28, "fake-dotnet", self.dll)
        registration = json.loads((self.folder / "registration/registration.json").read_bytes())
        check_training(self.series, self.folder, registration)
        self.assertEqual(snapshot(self.folder / "stages"), before)
        self.process.assert_not_called()

    def test_public_training_must_match_all_parts(self):
        self.configure(28)
        self.register(*self.stages)
        materialize(self.cfg, self.folder)
        reports = validate_stages(self.cfg, self.folder, local=False)
        rows = []
        for model in sorted(self.order):
            part = json.loads((self.folder / "training" / model / "summary.json").read_bytes())
            keys = ("seed", "steps", "totalUpdates", "totalEpisodes", "parameterCount", "trainMs",
                    "completedEpisodeCaptures", "weightsSha256", "checkpointSha256", "samplingSeed",
                    "replayDrawsPerStep", "extraReplayDraws")
            rows.append(dict(model=model, **{k: part[k] for k in keys}))
        check_public_training(self.cfg, reports, rows)
        rows[0]["completedEpisodeCaptures"] += 1
        with self.assertRaisesRegex(ValueError, "расходится со ступенями"):
            check_public_training(self.cfg, reports, rows)

    def test_existing_foreign_data_cannot_be_replaced(self):
        self.register(*self.stages)
        target = self.folder / "training" / self.order[0]
        target.mkdir(parents=True)
        occupied = target / "checkpoint.gz"
        occupied.write_bytes(b"foreign")
        with self.assertRaises((ValueError, FileExistsError)):
            materialize(self.cfg, self.folder)
        self.assertEqual(occupied.read_bytes(), b"foreign")


if __name__ == "__main__":
    unittest.main()
