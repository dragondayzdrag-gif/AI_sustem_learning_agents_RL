"""Сверка серии tanksAI на 17.12.2026. Читает локальную SQLite, выводит только агрегаты.

Запуск из корня проекта: python tools/dqn-efficiency.py
Для точного воспроизведения нужен снимок исходной базы. Идентификаторы E/R
совпадают с порядком экспорта в web/data/index.json.
"""
import json
import sqlite3
import statistics
from contextlib import closing
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COHORT = [118, 129, 130, 134, 139, 140, 141, 142, 143, 144, 145]


def require(ok, message):
    if not ok:
        raise ValueError(message)


def seconds(start, end):
    return (datetime.fromisoformat(end.replace("Z", "+00:00")) -
            datetime.fromisoformat(start.replace("Z", "+00:00"))).total_seconds()


def stats(block):
    points = sum(score for _, score, _ in block)
    count = 5 * len(block)
    return dict(episodes=count, points=points, mean=round(points / count, 4),
                nonzero_pct=round(100 * sum(n for _, _, n in block) / count, 2),
                sd_check=round(statistics.pstdev(x / 5 for _, x, _ in block), 4))


def parameters(cfg):
    # Весовые коэффициенты и смещения одной сети в режиме оценки.
    # Четыре движения, опциональный выстрел и голова ценности Dueling.
    require(cfg["Dueling"] and cfg["LidarPosition"] and not cfg["LidarOnly"]
            and cfg["LidarMirrored"] and cfg["LidarAngle"] == 90, "Изменился формат входа")
    layers = [8 * cfg["LidarLevel"] + 8, *cfg["HiddenLayers"], 5 + int(cfg["Shooting"])]
    return sum((n + 1) * m for n, m in zip(layers, layers[1:]))


def comparison(db):
    profiles = list(db.execute("SELECT id,settings_json FROM experiments ORDER BY created_utc,id"))
    ids = {uid: i for i, (uid, _) in enumerate(profiles, 1)}
    cfg = {i: json.loads(text) for i, (_, text) in enumerate(profiles, 1)}
    data, rows, series = {}, {}, {}
    query = """SELECT id,experiment_id,steps,started_utc,ended_utc,parent_run_id,seed
               FROM runs ORDER BY started_utc,id"""
    for run, (uid, key, steps, start, end, parent, seed) in enumerate(db.execute(query), 1):
        i = ids[key]
        if not (41 <= i <= 148) or not end:
            continue
        c = cfg[i]
        elapsed = seconds(start, end)
        if i in (98, 99):
            require(i not in rows, "Несколько запусков для контрольной пары")
            rows[i] = uid
        if c["Sensor"] != 2 or c["TargetCount"] != 32 or elapsed < 18000:
            continue
        require(i not in data and not parent and seed == c["Seed"] == 42, "Проверьте повтор или seed")
        expected = dict(EvaluationInterval=10000, EvaluationEpisodes=5, EpisodeSteps=25000,
                        EvaluationSeed=10001, EvaluationActionRepeat=1, PlaybackTemperature=0,
                        Noisy=True, Policy=4, EndOnCapture=False)
        require(all(c[k] == v for k, v in expected.items()), f"E{i}: изменился протокол")
        checks = list(db.execute("""SELECT step,SUM(score),SUM(score>0)
            FROM episodes WHERE run_id=? AND phase='eval' GROUP BY step
            HAVING COUNT(*)=5 AND MIN(length)=25000 AND MAX(length)=25000 ORDER BY step""", (uid,)))
        require(len(checks) >= 40 and all(t == 10000*k for k, (t, _, _) in enumerate(checks, 1)),
                f"E{i}: пропуск или недостаточно полных проверок")
        times = {step: seconds(start, stamp) for step, stamp in db.execute(
            "SELECT step,utc FROM metrics WHERE run_id=? AND step%10000=0 ORDER BY step", (uid,))}
        early = [a for a in checks if times[a[0]] <= 18000]
        require(len(early) >= 10, "Недостаточно проверок к пяти часам")
        series[i] = checks
        data[i] = dict(run=run, hours=round(elapsed / 3600, 3), steps=steps,
                       layers=c["HiddenLayers"], parameters=parameters(c), full=stats(checks),
                       elapsed_400k=round(times[400000], 2), first_400k=stats(checks[:40]),
                       step_5h=early[-1][0], last_50_at_5h=stats(early[-10:]),
                       last_100_at_5h=stats(early[-20:]))
    require(sorted(data) == COHORT, "Выборка изменилась, пересмотрите выводы")
    for a, b, expected in [(129, 130, {"HiddenLayers"}), (134, 142, {"HiddenLayers"}),
                           (143, 144, {"HiddenLayers"}), (98, 99, {"Policy", "Temperature"}),
                           (140, 141, {"ShotReward"}), (141, 142, {"ShotReward"})]:
        keys = (cfg[a].keys() | cfg[b].keys()) - {"Name", "Notes"}
        require({k for k in keys if cfg[a].get(k) != cfg[b].get(k)} == expected,
                f"E{a}/E{b}: изменились условия сравнения")
    # Показатели при одинаковом объёме обучения, независимо от длительности всего запуска.
    for i, n in [(134, 965), (142, 965), (143, 200), (144, 200),
                 (140, 150), (141, 150), (142, 150)]:
        data[i][f"first_{n}_checks"] = stats(series[i][:n])
    run = series[130]
    data[130].update(first_500=stats(run[:100]), last_500=stats(run[-100:]),
                     millions=[stats(run[k:k+100]) for k in range(0, len(run)-99, 100)])
    # Сопоставляем значения полей, а не идентификаторы запусков и время записи.
    records = [list(db.execute("""SELECT sequence,step,phase,environment,length,score,return_value,success
                    FROM episodes WHERE run_id=? AND step<=340000 ORDER BY sequence""",
                               (rows[i],))) for i in (98, 99)]
    require(cfg[98]["Noisy"] and cfg[99]["Noisy"] and records[0] == records[1]
            and len(records[0]) == 4692, "Контрольная пара изменилась")
    return dict(runs=data, total_steps=sum(d["steps"] for d in data.values()),
                total_eval=sum(d["full"]["episodes"] for d in data.values()),
                equal_episodes_98_99=len(records[0]))


if __name__ == "__main__":
    path = (ROOT / "data" / "tanksai.db").as_uri()
    with closing(sqlite3.connect(path + "?mode=ro", uri=True)) as connection:
        connection.execute("PRAGMA query_only=ON")
        connection.execute("BEGIN")
        print(json.dumps(comparison(connection), ensure_ascii=False, indent=2))
