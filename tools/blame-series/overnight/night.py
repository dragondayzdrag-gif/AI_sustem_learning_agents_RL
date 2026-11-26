"""Одна парная ночная кампания. Команды prepare и run принимают каталог round-011."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import time
import zipfile
from datetime import datetime, timezone


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def store(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    os.replace(temp, path)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def iso(epoch=None):
    return datetime.fromtimestamp(time.time() if epoch is None else epoch, timezone.utc).isoformat()


def suite(family, seed, starts, horizon):
    return dict(name="saved" if family < 0 else f"family-{family}-{seed}", family=family,
                mapSeed=seed, starts=starts, horizon=horizon)


class TrainingCutoff(Exception):
    """Достигнута граница обучения до фиксации общего рубежа."""


def prepare(root, db, dotnet):
    if (root / "design.json").exists():
        raise ValueError("Каталог уже содержит дизайн кампании")
    with sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True) as source:
        settings, = source.execute("SELECT settings_json FROM experiments").fetchone()
        base = json.loads(settings)
    if base["Sensor"] != 2 or base["Shooting"] or len(base["Walls"]) != 4 or base["EvaluationSeed"] != 23017:
        raise ValueError("Ожидалась четырёхстенная контрольная карта seed 145")
    # TotalSteps ограничивает счётчик. При постоянной beta он не влияет на градиент.
    base.update(HiddenLayers=[64, 64], EnvironmentCount=4, EpisodeSteps=1024, ReplayCapacity=32768,
                BatchSize=32, TrainEvery=4, WarmupSteps=1024, PriorityBeta=1, EpsilonDecaySteps=250000,
                TotalSteps=1000000000, EvaluationInterval=0, GradientSteps=1)
    jobs = []
    for seed in range(141, 147):
        for n in (3, 12):
            job = f"n{n}-seed{seed}"
            settings = dict(base, Seed=seed, NStep=n, Name=f"Эра Блейма 011 · {job}")
            store(root / "profiles" / (job + ".json"), settings)
            jobs.append(dict(id=job, seed=seed, n=n))
    store(root / "validation.json", [suite(f, 9931150 + f, [72011, 72053], 8192) for f in (1, 2)])
    store(root / "holdout.json", [suite(f, 9931100 + f, [61311, 61347, 61403, 61517, 61631], 20000)
                                 for f in (1, 2)])
    store(root / "known-start.json", [suite(-1, 0, [23017], 20000)])
    store(root / "design.json", dict(jobs=jobs, dotnet=str(dotnet.resolve()), hours=8.75,
                                    coreCommit="ae45325c5edbcf58ae904a0ad5cf1caa0a3d8321",
                                    sourceDatabase=str(db.resolve()), databaseSha256=digest(db),
                                    suites={s: digest(root / s) for s in ("validation.json", "holdout.json", "known-start.json")},
                                    profiles={j["id"]: digest(root / "profiles" / (j["id"] + ".json")) for j in jobs}))


class Night:
    def __init__(self, root):
        self.root = root
        self.design = read(root / "design.json")
        self.jobs = self.design["jobs"]
        self.cmd = [self.design["dotnet"], str(root / "bin" / "Night.dll")]
        self.state = root / "status.json"
        self.start = self.deadline = 0

    def status(self, phase, **fields):
        store(self.state, dict(phase=phase, pid=os.getpid(), utc=iso(), startUtc=iso(self.start),
                               trainingDeadlineUtc=iso(self.deadline), **fields))

    def command(self, *args, timeout=1200):
        cutoff = self.deadline if self.phase == "training" else self.start + 10 * 3600
        left = cutoff - time.time()
        if left <= 0:
            if self.phase == "training":
                raise TrainingCutoff
            raise TimeoutError("Истекли десять часов кампании")
        with (self.root / "worker.log").open("ab") as log:
            try:
                subprocess.run([*self.cmd, *(str(arg) for arg in args)], cwd=self.root, stdout=log,
                               stderr=subprocess.STDOUT, check=True, timeout=min(left, timeout))
            except subprocess.TimeoutExpired:
                if self.phase == "training" and time.time() >= self.deadline:
                    raise TrainingCutoff
                raise

    def eval(self, checkpoint, suite_name, destination):
        if not destination.exists():
            self.command("eval", checkpoint, self.root / suite_name, destination)
        rows = read(destination)
        expected = {(s["name"], k, s["horizon"]) for s in read(self.root / suite_name) for k in s["starts"]}
        actual = {(r["name"], r["start"], r["horizon"]) for r in rows}
        checkpoint_sha = digest(checkpoint)
        if (actual != expected or len(rows) != len(expected)
                or any(r["checkpointSha256"].lower() != checkpoint_sha for r in rows)):
            raise ValueError(f"Неполная проверка {destination}")
        return rows

    def sweep(self, index, step, previous):
        self.phase = "training"
        folder = self.root / "rungs" / f"{step:010d}"
        folder.mkdir(parents=True, exist_ok=True)
        started = time.monotonic()
        # Чередуем направление очереди, чтобы одна и та же ветвь не шла первой всю ночь.
        jobs = self.jobs if index % 2 == 0 else list(reversed(self.jobs))
        for job in jobs:
            name = job["id"]
            self.status("training", commonStep=previous, targetStep=step, job=name, sweep=index)
            cp, stats = folder / (name + ".gz"), folder / (name + ".stats.json")
            old = self.root / "rungs" / f"{previous:010d}" / (name + ".gz") if previous else "-"
            if not stats.exists():
                self.command("train", self.root / "profiles" / (name + ".json"), old, step, cp, stats)
            record = read(stats)
            if record["start_step"] != previous or record["end_step"] != step or digest(cp) != record["checkpoint_sha256"].lower():
                raise ValueError(f"Проверка весов и бюджета не пройдена для {name}")
            self.eval(cp, "validation.json", folder / (name + ".validation.json"))
        elapsed = time.monotonic() - started
        if time.time() > self.deadline:
            raise TrainingCutoff
        store(folder / "complete.json", dict(step=step, previous=previous, elapsed=elapsed, utc=iso()))
        self.status("common-checkpoint", commonStep=step, sweep=index)
        return elapsed

    def finish(self, completed):
        self.phase = "final"
        # Выбор плеерных весов только по validation, до первого использования holdout.
        self.status("selecting", commonStep=completed[-1])
        winning = {}
        for job in self.jobs:
            for step in completed:
                prefix = self.root / "rungs" / f"{step:010d}" / job["id"]
                rows = read(prefix.with_suffix(".validation.json"))
                rank = (sum(r["tailCaptures"] >= 2 for r in rows), sum(r["tailCaptures"] for r in rows),
                        sum(r["after128"] for r in rows), sum(r["captures"] for r in rows), -job["seed"], -step)
                arm = str(job["n"])
                if arm not in winning or rank > tuple(winning[arm]["rank"]):
                    cp = prefix.with_suffix(".gz")
                    winning[arm] = dict(job=job["id"], seed=job["seed"], step=step, rank=rank,
                                        checkpoint=str(cp.relative_to(self.root)), sha256=digest(cp))
        final = self.root / "results"
        final.mkdir(exist_ok=True)
        selection = final / "selection.json"
        if selection.exists() and read(selection) != json.loads(json.dumps(winning)):
            raise ValueError("Итоговый выбор отличается от уже зафиксированного")
        store(selection, winning)
        for w in winning.values():
            self.package(self.root / w["checkpoint"], final / (w["job"] + "-selected.db"))
        self.status("holdout", commonStep=completed[-1])
        measurements = []
        for job in self.jobs:
            cp = self.root / "rungs" / f"{completed[-1]:010d}" / (job["id"] + ".gz")
            known = self.eval(cp, "known-start.json", final / (job["id"] + "-23017.json"))
            holdout = self.eval(cp, "holdout.json", final / (job["id"] + "-holdout.json"))
            measurements.append(dict(**job, k=sum(r["tailCaptures"] >= 2 for r in holdout),
                                     tail=sum(r["tailCaptures"] for r in holdout),
                                     early=sum(r["captures"] - r["after128"] for r in holdout),
                                     stationaryEnd=sum(r["tailPeriod"] == 1 for r in holdout),
                                     movingCycleEnd=sum((r["tailPeriod"] or 0) > 1 for r in holdout),
                                     after128=sum(r["after128"] for r in holdout),
                                     exitsWithCapture=sum(r["exitsWithCapture"] for r in holdout),
                                     knownStart=known[0]))
        for w in winning.values():
            cp = self.root / w["checkpoint"]
            self.eval(cp, "known-start.json", final / (w["job"] + "-selected-23017.json"))
        a, b = [[r for r in measurements if r["n"] == n] for n in (3, 12)]
        delta = sum(r["k"] for r in b) - sum(r["k"] for r in a)
        better = sum(y["k"] > x["k"] for x, y in zip(a, b))
        paired = {x["seed"]: y["k"] - x["k"] for x, y in zip(a, b)}
        supported = delta >= 3 and better >= 3
        report = dict(round=11, commonStep=completed[-1], finishedUtc=iso(), deltaK=delta,
                      improvedSeeds=better, pairedDifferences=paired, criterionMet=supported,
                      forecastMatched=(delta == 0 and better == 0), models=measurements,
                      validationSelection=winning, sourceRegistration=digest(self.root / "registration" / "registration.json"))
        store(final / "conclusion.json", report)
        lines = ["# Итог ночного раунда 011", "", f"Шагов на сеть {completed[-1]:,}.",
                 f"Показы с двумя захватами в последней четверти из 60 на ветвь: n=3 — {sum(r['k'] for r in a)}, n=12 — {sum(r['k'] for r in b)}.",
                 f"Разность {delta:+d}, улучшение у {better} из 6 seed. Зарегистрированный критерий {'выполнен' if supported else 'не выполнен'}.",
                 f"Парные разницы K по seed: {paired}. Прогноз Codex (ΔK=0 и 0 улучшений из 6) {'совпал' if report['forecastMatched'] else 'не совпал'} с наблюдениями.",
                 "", "## Модели для плеера", ""]
        for n, w in winning.items():
            lines.append(f"- n={n}, seed {w['seed']}, шаг {w['step']}, файл [{w['job']}-selected.db]({w['job']}-selected.db).")
        (final / "Итог.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.status("completed", commonStep=completed[-1], conclusion="results/conclusion.json", criterionMet=supported)

    def package(self, cp, db):
        if not db.exists():
            self.command("pack", cp, db)
        with sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True) as con:
            if con.execute("PRAGMA integrity_check").fetchall() != [("ok",)] or con.execute("PRAGMA foreign_key_check").fetchall():
                raise ValueError(f"Повреждена база {db}")
            hashes = con.execute("SELECT sha256 FROM checkpoints").fetchall()
            if [s.lower() for s, in hashes] != [digest(cp)]:
                raise ValueError(f"Веса в базе отличаются от выбранных {db}")
        archive = db.with_suffix(".zip")
        if not archive.exists():
            temp = archive.with_suffix(".tmp")
            with zipfile.ZipFile(temp, "w", zipfile.ZIP_DEFLATED) as z:
                z.write(db, db.name)
            os.replace(temp, archive)

    def run(self):
        reg = read(self.root / "registration" / "registration.json")
        if reg["round"] != 11 or reg["status"] != "preregistered":
            raise ValueError("Требуется зарегистрированный прогноз раунда 011")
        for file, sha in reg["sha256"].items():
            if digest(self.root / "registration" / file) != sha:
                raise ValueError("Файлы регистрации изменились: " + file)
        for file, sha in self.design["suites"].items():
            if digest(self.root / file) != sha:
                raise ValueError("Изменён набор оценки " + file)
        for job, sha in self.design["profiles"].items():
            if digest(self.root / "profiles" / (job + ".json")) != sha:
                raise ValueError("Изменён профиль " + job)
        clock = self.root / "clock.json"
        if not clock.exists():
            start = time.time()
            store(clock, dict(start=start, deadline=start + self.design["hours"] * 3600))
        timing = read(clock)
        self.start, self.deadline = timing["start"], timing["deadline"]
        if self.state.exists() and read(self.state).get("phase") == "completed":
            return
        completed = sorted(int(p.parent.name) for p in (self.root / "rungs").glob("*/complete.json"))
        schedule = self.root / "schedule.json"
        plan = read(schedule) if schedule.exists() else []
        while True:
            previous = completed[-1] if completed else 0
            remaining = self.deadline - time.time()
            if len(plan) > len(completed):
                target = plan[len(completed)]
            elif len(completed) < 2:
                target = [8192, 32768][len(completed)]
            elif remaining < 100:
                break
            else:
                last = read(self.root / "rungs" / f"{previous:010d}" / "complete.json")
                rate = (previous - last["previous"]) / max(last["elapsed"], 1)
                # Двенадцать сетей обновляются последовательно; обычный общий рубеж занимает около 12 минут.
                increment = int(rate * min(720, remaining * .85) / 1024) * 1024
                if increment < 1024:
                    break
                target = previous + max(1024, min(524288, increment))
            if len(plan) == len(completed):
                plan.append(target)
                store(schedule, plan)
            if shutil.disk_usage(self.root).free < 2 * 1024 ** 3:
                raise OSError("Свободного места осталось меньше 2 ГиБ")
            try:
                self.sweep(len(completed) + 1, target, previous)
            except TrainingCutoff:
                if not completed:
                    raise RuntimeError("До границы времени не завершён ни один общий рубеж")
                break
            completed.append(target)
        self.finish(completed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["prepare", "run"])
    parser.add_argument("root", type=Path)
    parser.add_argument("--base-db", type=Path)
    parser.add_argument("--dotnet", type=Path)
    args = parser.parse_args()
    root = args.root.resolve()
    if args.command == "prepare":
        prepare(root, args.base_db, args.dotnet)
        return
    # Windows сам освобождает блокировку после выхода, включая аварийный.
    import msvcrt
    with (root / "night.lock").open("a+b") as lock:
        lock.seek(0)
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        job = Night(root)
        try:
            job.run()
        except Exception as exc:
            job.status("failed", error=str(exc))
            raise


if __name__ == "__main__":
    main()
