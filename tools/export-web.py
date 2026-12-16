"""Публичный снимок лаборатории. Из корня проекта запустите python -B tools/export-web.py.

Нужны Python 3.10+ без пакетов, закрытая data/tanksai.db и документы docs/blame-series.
Ключ --check сверяет все JSON с источниками, не записывая файлы.

Контракт версии 1
  web/data/index.json — asOf (UTC), summary, experiments, runs и отдельно rounds.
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
  В rounds учитываются только независимые проверки. lateCaptures — число
  захватов за шаги 15 001–20 000. source и csv заданы от корня Git-репозитория.
"""

import argparse
import csv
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
DOCS = ROOT / "docs" / "blame-series"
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
        return None, [], None
    steps = [{"step": number(row[0]), **aggregate([row])} for row in rows]
    summary = {**aggregate(rows), "last": steps[-1]}
    windows = None
    if phase == "eval" and len(rows) >= 200:
        windows = {key: {"fromStep": group[0][0], "toStep": group[-1][0], **aggregate(group)}
                   for key, group in (("early", rows[:100]), ("late", rows[-100:]))}
    return summary, sample(steps, len(steps), ("meanScore", "meanReturn")), windows


# Утверждения и названия приведены по соответствующим отчётам. Числа читаются
# из первичных таблиц, ссылки и тексты не копируются из произвольных полей БД.
ROUNDS = [
    ("Штраф за возврат", ["Контроль", "Штраф за повтор"],
     "При обучении штрафовали возврат в одну из восьми недавних позиций.",
     "Все дополнительные захваты пришлись на первые 128 шагов."),
    ("Путь в обход стен", ["Контроль", "Награда за приближение"],
     "Награда учитывала сокращение доступного пути к цели с учётом стен.",
     "У кандидата были два захвата после шага 128. В конце заезда сбор прекратился."),
    ("Примеры ходов к цели", ["Контроль", "Обучение по примерам"],
     "При обучении сеть получала подсказку о кратчайших ходах из посещённых позиций.",
     "Ранних захватов стало больше, после шага 128 обе ветви перестали собирать цели."),
    ("Короткая помощь учителя", ["Контроль", "Помощь при обучении"],
     "После 48 ходов без захвата учитель показывал путь до цели не дольше 24 шагов.",
     "На новых картах ни одна ветвь не продолжила сбор после шага 128."),
    ("Карта всей арены", ["Лидар", "Карта арены"],
     "Проверяли, поможет ли обзор всей карты выйти из повторяющегося движения.",
     "С картой арены ранних захватов оказалось меньше. Поздних не было."),
    ("Длина учебного эпизода", ["128 шагов", "512 шагов"],
     "При равном бюджете переходов кандидат дольше оставался на одной расстановке.",
     "Увеличение эпизода не привело к устойчивому сбору."),
    ("Серии случайных действий", ["Один ход", "Серия ходов"],
     "Во время исследования среды кандидат повторял выбранное случайное действие до 16 шагов.",
     "Ранний счёт вырос. На двух новых картах после шага 128 захватов не было."),
    ("Сравнение трёх алгоритмов", ["DQN", "PPO", "A2C"],
     "Три метода получили одинаковое число взаимодействий с обучающей средой.",
     "DQN собрал больше ранних целей. Ни один алгоритм не продолжил сбор после шага 128."),
    ("Температура действий PPO", ["Постоянная", "Снижение до 0,5"],
     "В одной ветви температура при обучении снижалась от 1 до 0,5. На проверке действия выбирали жадно.",
     "Снижение температуры не устранило остановки и повторяющееся движение."),
    ("Число учебных карт PPO", ["Одна карта", "Четыре карты"],
     "Одинаковый бюджет обучения распределили между одной или четырьмя картами.",
     "Все захваты произошли в первые 128 шагов. Преимущества по позднему сбору нет."),
    ("Длина возврата DQN", ["3 хода", "12 ходов"],
     "Сравнили награду за три и за двенадцать ходов при одинаковом объёме обучения.",
     "В последние 5 000 шагов ни одна из двух ветвей не взяла ни одной цели. Устойчивый сбор не подтверждён."),
]


def round_data(index, spec):
    title, names, description, conclusion = spec
    path = DOCS / f"round-{index:03d}.md"
    report = path.read_text(encoding="utf-8-sig")
    arms = []
    if index < 11:
        with path.with_suffix(".csv").open(encoding="utf-8-sig", newline="") as stream:
            rows = [r for r in csv.DictReader(stream) if r["phase"] == "holdout" and r["label"] != "old145"]
        keys = ["dqn", "ppo", "a2c"] if index == 8 else ["baseline", "candidate"]
        steps, = {int(row["checkpoint_step"]) for row in rows}
        for key, name in zip(keys, names):
            group = [r for r in rows if re.fullmatch(key + r"-14[1-6]", r["label"])]
            conditions = {(r["label"], r["map"], r["start_seed"]) for r in group}
            if len(group) != 60 or len(conditions) != 60 or len(rows) != len(keys) * 60:
                raise ValueError("Нарушена полнота независимых показов.")
            arms.append({"name": name, "runs": len(group),
                         "captures": sum(int(r["total_captures"]) for r in group),
                         "after128": sum(int(r["captures_after_128"]) for r in group),
                         "lateCaptures": sum(int(r["captures_15001_20000"]) for r in group)})
    else:
        # В раунде 011 таблица в самом отчёте. Вторую таблицу с выбранными
        # демонстрациями нельзя смешивать с результатом всех шести пар.
        lines = [line.strip("|").split("|") for line in report.splitlines() if line.startswith("|")]
        table = {row[0].strip().replace("\u202f", " "): [int(v) for v in row[1:]]
                 for row in lines if len(row) == 3 and all(v.strip().isdigit() for v in row[1:])}
        match = re.search(r"по ([\d\s]+) учебных переходов на сеть", report)
        if not match:
            raise ValueError("В раунде 011 не найден общий рубеж.")
        steps = int("".join(match[1].split()))
        for i, name in enumerate(names):
            arms.append({"name": name, "runs": table["Заездов"][i],
                         "captures": table["Всего взято целей"][i],
                         "after128": table["Захватов после шага 128"][i],
                         "lateCaptures": table["Захватов на шагах 15 001–20 000"][i],
                         "lastCaptureStep": table["Самый поздний захват, шаг"][i],
                         "stationaryEnds": table["Заездов с неподвижным танком в конце"][i]})
    return {"id": f"{index:03d}", "title": title, "description": description,
            "conclusion": conclusion, "stepsPerModel": steps, "arms": arms,
            "source": path.relative_to(ROOT).as_posix(),
            "csv": path.with_suffix(".csv").relative_to(ROOT).as_posix() if index < 11 else None}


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
    runs, files = [], {}
    for rid, uid, status, seed, steps, started, ended, parent in reversed(rows):
        key = ids[rid]
        if status not in STATUSES:
            raise ValueError("Неизвестный статус запуска.")
        profile = profiles[uid]
        profile["runIds"].append(key)
        count, points = metrics(cx, rid)
        train, train_points, _ = episode_series(cx, rid, "train")
        evaluation, eval_points, windows = episode_series(cx, rid, "eval")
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
                           "rounds": [round_data(i, ROUNDS[i - 1]) for i in range(len(ROUNDS), 0, -1)]}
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
