"""Публичный снимок лаборатории. Из корня проекта запустите python -B tools/export-web.py.

Нужны Python 3.10+ без пакетов и закрытая data/tanksai.db.
Ключ --check сверяет все JSON с источниками, не записывая файлы.

Контракт версии 1
  web/data/index.json — asOf (UTC), summary, experiments, runs и подборка manual.
  В experiments настройки с исходными числовыми кодами enum. Для старых настроек
  без поля Device подразумевается CPU. Код Sensor соответствует порядку
  Coordinates, AngleDistance, Lidar, Grid. Порядок Policy — EpsilonGreedy,
  Greedy, FixedRandom, LinearRandom, Softmax. Activation — Relu, LeakyRelu, Tanh.
  В runs ссылка experimentId ведёт к настройкам. detail — путь от корня сайта.
  Ключи E… и R… — порядковые номера по дате, действительны внутри этого снимка.
  В подробном файле metrics, train, eval отсортированы по шагу. В train и eval
  одна точка — средние по всем эпизодам на этом шаге. Доли successRate от 0 до 1
  означают хотя бы один захват. Сводки рассчитаны до прореживания. Для трасс
  сохраняем края и локальные экстремумы. Для windows берём по 100 первых
  и последних шагов оценки, если они не пересекаются. null означает нет данных.
  В manual сопоставлены настройки E129–E148. Учитываем только полные проверки
  по пять эпизодов на запланированных шагах. В early и late — первые и последние
  100 полных проверок без пересечения. В first240k, first400k и firstMillion —
  все оценки с начала по соответствующий шаг обучения включительно.
  Неполные группы остаются в архиве. Их число дано отдельно от полных проверок.
"""

import argparse
import json
import math
import os
import re
import sqlite3
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "tanksai.db"
OUT = ROOT / "web" / "data"

# Никакие строки, введённые в лаборатории, в сайт не попадают. Новые поля
# добавляются только после проверки типа и назначения.
SCALARS = frozenset("""
Activation ApproachMinimum ApproachReward ApproachScale BatchSize BulletSize
BulletSpeed CaptureReward CheckpointInterval CollisionReward Device DoubleDqn
Dueling EndOnCapture EnvironmentCount EpisodeSteps EpsilonDecaySteps EpsilonEnd
EpsilonStart EvaluationActionRepeat EvaluationEpisodes EvaluationInterval
EvaluationSeed FireCooldown Gamma GradientClip GradientSteps GridCellSize
GridHeight GridWidth Height HitReward HuberDelta LearningRate LidarAngle
LidarDistance LidarLevel LidarMirrored LidarOnly LidarPosition LidarRotate
MoveSpeed NStep NoiseSigma Noisy PlaybackTemperature Policy PrioritizedReplay
PriorityAlpha PriorityBeta PriorityEpsilon RandomProbability RandomTankSpawn
RandomizeWalls ReplayCapacity SchemaVersion Seed Sensor Shooting ShotReward
StepReward TankSize TankSprite TargetCount TargetSize TargetTau TargetUpdateInterval
Temperature TimeoutReward TotalSteps TrainEvery UsePythonL1Layout WallLayoutSeed
WarmupSteps Width
""".split())
SENSORS = ("Координаты", "Угол и расстояние", "Лидар", "Сетка")
STATUSES = {"completed", "stopped", "interrupted", "running", "paused", "failed"}
METRIC_KEYS = ("step", "loss", "tdError", "epsilon", "replay", "updates", "stepsPerSecond")


def number(value):
    if type(value) not in (int, float, bool) or not math.isfinite(value):
        raise ValueError("Недопустимый тип числового поля.")
    return value


def rounded(value):
    return float(format(number(value), ".8g"))


def timestamp(value):
    if value is None:
        return None
    date = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if date.tzinfo is None:
        raise ValueError("Дата без часового пояса.")
    return date.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def public_settings(text):
    raw = json.loads(text)
    result = {key: number(value) for key, value in raw.items() if key in SCALARS}
    result["HiddenLayers"] = [number(n) for n in raw["HiddenLayers"]]
    result["Walls"] = [
        {key: number(wall[key]) for key in ("X", "Y", "Width", "Height")}
        for wall in raw["Walls"]
    ]
    return result


def sample(rows, count, columns):
    """По две крайние точки каждой выбранной величины на интервал, в порядке времени."""
    if count <= 320:
        return list(rows)
    width = math.ceil(count / 78)
    selected = {}
    bucket = []
    for i, row in enumerate(rows):
        if i in (0, count - 1):
            selected[i] = row
        bucket.append((i, row))
        if len(bucket) == width or i == count - 1:
            for col in columns:
                for choose in (min, max):
                    index, point = choose(bucket, key=lambda pair: pair[1][col])
                    selected[index] = point
            bucket.clear()
    return [selected[key] for key in sorted(selected)]


def metrics(cx, rid):
    count = cx.execute("SELECT COUNT(*) FROM metrics WHERE run_id=?", (rid,)).fetchone()[0]
    rows = cx.execute("""SELECT step,loss,td_error,epsilon,replay_count,updates,steps_per_second
                         FROM metrics WHERE run_id=? ORDER BY step""", (rid,))
    points = []
    for row in sample(rows, count, (1, 2)):
        points.append({k: number(v) if type(v) is int else rounded(v)
                       for k, v in zip(METRIC_KEYS, row)})
    return count, points


def aggregate(rows):
    count = sum(row[1] for row in rows)
    return {
        "episodes": count,
        "meanScore": rounded(sum(row[2] for row in rows) / count),
        "meanReturn": rounded(math.fsum(row[3] for row in rows) / count),
        "successRate": rounded(sum(row[4] for row in rows) / count),
    }


def episode_series(cx, rid, phase):
    rows = cx.execute("""SELECT step,COUNT(*),SUM(score),SUM(return_value),SUM(success)
                         FROM episodes WHERE run_id=? AND phase=? GROUP BY step ORDER BY step""",
                      (rid, phase)).fetchall()
    if not rows:
        return None, [], None, []
    steps = [{"step": number(row[0]), **aggregate([row])} for row in rows]
    summary = {**aggregate(rows), "last": steps[-1]}
    windows = None
    if phase == "eval" and len(rows) >= 200:
        windows = {key: {"fromStep": group[0][0], "toStep": group[-1][0], **aggregate(group)}
                   for key, group in (("early", rows[:100]), ("late", rows[-100:]))}
    return summary, sample(steps, len(steps), ("meanScore", "meanReturn")), windows, rows


# Фиксированный диапазон доклада. Новые записи архива не подменяют эту выборку.
MANUAL_IDS = tuple(f"E{n:03d}" for n in range(148, 128, -1))
INTERVAL = 10_000
EPISODES_PER_CHECK = 5


def check_stats(group):
    if not group:
        return None
    return {"fromStep": group[0][0], "toStep": group[-1][0], "checks": len(group),
            "captures": sum(row[2] for row in group), "nonzero": sum(row[4] for row in group),
            **aggregate(group)}


def manual_comparison(profiles, runs, evaluations):
    by_id = {profile["id"]: profile for profile in profiles.values()}
    by_run = {run["id"]: run for run in runs}
    all_checks, results = [], []
    for key in MANUAL_IDS:
        profile = by_id[key]
        settings = profile["settings"]
        expected = {"EvaluationInterval": INTERVAL, "EvaluationEpisodes": EPISODES_PER_CHECK,
                    "EvaluationSeed": 10001, "EpisodeSteps": 25000, "Seed": 42}
        if len(profile["runIds"]) > 1 or any(settings.get(k) != v for k, v in expected.items()):
            raise ValueError(f"Изменились условия сравнения {key}. Уточните отбор запусков.")
        run_id = next(iter(profile["runIds"]), None)
        run = by_run.get(run_id)
        if run and (run["parentId"] or run["seed"] != settings["Seed"]):
            raise ValueError(f"У {key} изменился старт или seed.")
        checks = evaluations.get(key, [])
        complete = [row for row in checks if row[1] == EPISODES_PER_CHECK]
        partial = [row for row in checks if row[1] != EPISODES_PER_CHECK]
        # За пропуск проверки нельзя выдавать более позднюю оценку.
        if any(row[0] != i * INTERVAL for i, row in enumerate(complete, 1)):
            raise ValueError(f"Нарушена последовательность полных проверок {key}.")
        all_checks.extend(complete)
        result = {"experimentId": key, "runId": run_id, "steps": run["steps"] if run else None,
                  "full": check_stats(complete),
                  "early": check_stats(complete[:100]) if len(complete) >= 200 else None,
                  "late": check_stats(complete[-100:]) if len(complete) >= 200 else None,
                  "incompleteChecks": len(partial),
                  "incompleteEpisodes": sum(row[1] for row in partial)}
        for name, count in (("first240k", 24), ("first400k", 40), ("firstMillion", 100)):
            result[name] = check_stats(complete[:count]) if len(complete) >= count else None
        result["first400kBlocks"] = ([check_stats(complete[i:i + 10]) for i in range(0, 40, 10)]
                                      if result["first400k"] else [])
        results.append(result)
    summary = {"experiments": len(results), "runs": sum(bool(r["runId"]) for r in results),
               "steps": sum(r["steps"] or 0 for r in results),
               "withFullChecks": sum(bool(r["full"]) for r in results), "fullChecks": len(all_checks),
               "incompleteChecks": sum(r["incompleteChecks"] for r in results),
               "incompleteEpisodes": sum(r["incompleteEpisodes"] for r in results),
               "captures": sum(row[2] for row in all_checks), "nonzero": sum(row[4] for row in all_checks),
               **(aggregate(all_checks) if all_checks else {"episodes": 0, "meanScore": None,
                                                           "meanReturn": None, "successRate": None})}
    return {"ids": MANUAL_IDS, "summary": summary, "rows": results}


def snapshot(cx):
    profiles = {}
    for n, (uid, created, text) in enumerate(cx.execute(
            "SELECT id,created_utc,settings_json FROM experiments ORDER BY created_utc,id"), 1):
        settings = public_settings(text)
        key = f"E{n:03d}"
        profiles[uid] = {"id": key, "name": f"{SENSORS[settings['Sensor']]} · {key}",
                         "createdAt": timestamp(created), "settings": settings, "runIds": []}
    rows = cx.execute("""SELECT id,experiment_id,status,seed,steps,started_utc,ended_utc,parent_run_id
                         FROM runs ORDER BY started_utc,id""").fetchall()
    ids = {row[0]: f"R{i:03d}" for i, row in enumerate(rows, 1)}
    budgets = {}
    for rid, text in cx.execute("SELECT run_id,message FROM events WHERE kind='budget' ORDER BY utc,id"):
        match = re.fullmatch(r"End step: ([0-9]{1,18})", text)
        budgets[rid] = int(match[1]) if match else None
    devices = dict(cx.execute("""SELECT run_id,message FROM events WHERE kind='training_device'
                               AND message IN ('CPU','GPU') ORDER BY utc,id"""))
    counts = dict(cx.execute("SELECT run_id,COUNT(*) FROM checkpoints GROUP BY run_id"))
    runs, files, evaluations = [], {}, {}
    for rid, uid, status, seed, steps, started, ended, parent in reversed(rows):
        key = ids[rid]
        if status not in STATUSES:
            raise ValueError("Неизвестный статус запуска.")
        profile = profiles[uid]
        profile["runIds"].append(key)
        count, points = metrics(cx, rid)
        train, train_points, _, _ = episode_series(cx, rid, "train")
        evaluation, eval_points, windows, checks = episode_series(cx, rid, "eval")
        if profile["id"] in MANUAL_IDS:
            evaluations[profile["id"]] = checks
        detail = f"runs/{key}.json"
        runs.append({"id": key, "experimentId": profile["id"], "parentId": ids.get(parent),
                     "startedAt": timestamp(started), "endedAt": timestamp(ended), "status": status,
                     "seed": number(seed), "steps": number(steps), "budget": budgets.get(rid),
                     "device": devices.get(rid), "checkpoints": counts.get(rid, 0), "metricsCount": count,
                     "lastMetrics": points[-1] if points else None, "train": train, "eval": evaluation,
                     "detail": f"data/{detail}"})
        files[detail] = {"id": key, "metrics": points, "train": train_points,
                         "eval": eval_points, "windows": windows}
    statuses = Counter(r["status"] for r in runs)
    summary = {"experiments": len(profiles), "runs": len(runs), "completed": statuses["completed"],
               "stopped": statuses["stopped"], "withoutRuns": sum(not e["runIds"] for e in profiles.values()),
               "trainEpisodes": sum(r["train"]["episodes"] for r in runs if r["train"]),
               "evalEpisodes": sum(r["eval"]["episodes"] for r in runs if r["eval"]),
               "metricRows": sum(r["metricsCount"] for r in runs), "checkpoints": sum(counts.values())}
    dates = [e["createdAt"] for e in profiles.values()] + [r["endedAt"] or r["startedAt"] for r in runs]
    files["index.json"] = {"schemaVersion": 1, "asOf": max(dates, default=None), "summary": summary,
                           "experiments": list(reversed(profiles.values())), "runs": runs,
                           "manual": manual_comparison(profiles, runs, evaluations)}
    return files


def stamp():
    if not DB.is_file() or DB.resolve() != DB or any(
            Path(str(DB) + suffix).exists() for suffix in ("-wal", "-journal")):
        raise SystemExit("Нужен обычный закрытый файл базы без активного журнала.")
    stat = DB.stat()
    return stat.st_size, stat.st_mtime_ns, stat.st_ino


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Сверить опубликованный снимок без записи.")
    args = parser.parse_args()
    before = stamp()
    with closing(sqlite3.connect(DB.as_uri() + "?mode=ro&immutable=1", uri=True)) as cx:
        cx.execute("PRAGMA query_only=ON")
        cx.execute("PRAGMA trusted_schema=OFF")
        cx.execute("PRAGMA temp_store=MEMORY")
        cx.execute("PRAGMA cache_size=-8192")
        if cx.execute("PRAGMA user_version").fetchone()[0] != 1:
            raise SystemExit("Неизвестная версия базы.")
        data = snapshot(cx)
    if before != stamp():
        raise SystemExit("Во время чтения база изменилась. Выгрузка прервана.")
    encoded = {name: (json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(",", ":")) +
                      "\n").encode("utf-8") for name, obj in data.items()}
    if OUT.resolve() != OUT or (OUT / "runs").resolve() != OUT / "runs":
        raise SystemExit("Нельзя писать в каталог по ссылке.")
    extra = {p.relative_to(OUT).as_posix() for p in OUT.rglob("*") if p.is_file()} - encoded.keys()
    if extra:
        raise SystemExit("В каталоге данных есть посторонние или устаревшие файлы. Сверьте состав вручную.")
    for name, payload in encoded.items():
        path = OUT / name
        if path.is_symlink() or path.resolve() != path:
            raise SystemExit("Недопустимая ссылка в каталоге данных.")
        if path.is_file() and path.read_bytes() == payload:
            continue
        if args.check:
            raise SystemExit(f"Снимок устарел или отсутствует файл {name}.")
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        with tmp.open("xb") as stream:
            stream.write(payload)
        os.replace(tmp, path)
    print(json.dumps(data["index.json"]["summary"], ensure_ascii=False))


if __name__ == "__main__":
    main()
