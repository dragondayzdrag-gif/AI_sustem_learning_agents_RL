"""Сопоставление завершённых учебных эпизодов и полных проверок на том же шаге."""
import json
import sqlite3
import statistics
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def paired(db):
    profiles = list(db.execute("SELECT id,settings_json FROM experiments ORDER BY created_utc,id"))
    index = {p[0]: (i, json.loads(p[1])) for i, p in enumerate(profiles, 1)}
    runs = db.execute("""SELECT id,experiment_id,steps,seed FROM runs ORDER BY started_utc,id""")
    # Все запуски исходной ручной серии, прошедшие 400 тыс. переходов в этом режиме.
    for rid, (run, eid, length, seed) in enumerate(runs, 1):
        number, cfg = index[eid]
        if not (41 <= number <= 148 and rid <= 148 and length >= 400000):
            continue
        required = dict(EpisodeSteps=25000, EnvironmentCount=1, EvaluationSeed=10001, EvaluationEpisodes=5,
                        EvaluationInterval=10000, EvaluationActionRepeat=1, TargetCount=32, Noisy=True,
                        PlaybackTemperature=0, EndOnCapture=False)
        if any(cfg.get(k) != v for k, v in required.items()):
            continue
        rows = list(db.execute("""
            WITH checks AS (
                SELECT step, SUM(score) AS points FROM episodes
                WHERE run_id=? AND phase='eval'
                GROUP BY step HAVING COUNT(*)=5 AND MIN(length)=25000 AND MAX(length)=25000
            )
            SELECT t.step,t.score,c.points FROM episodes t JOIN checks c ON t.step=c.step
            WHERE t.run_id=? AND t.phase='train' AND t.length=25000 AND t.step%50000=0 ORDER BY t.step
            """, (run, run)))
        if not rows or len(set(r[0] for r in rows)) != len(rows):
            raise ValueError(f"Проверьте пары E{number}/R{rid}")
        yield dict(experiment=number, run=rid, steps=length, seed=seed, sensor=cfg["Sensor"],
                   shooting=cfg["Shooting"], layers=cfg["HiddenLayers"], pairs=len(rows),
                   train=statistics.mean(r[1] for r in rows), evaluation=statistics.mean(r[2] for r in rows) / 5,
                   higher=sum(5 * r[1] > r[2] for r in rows),
                   first=rows[0][0], last=rows[-1][0], missing=length // 50000 - len(rows))


if __name__ == "__main__":
    with closing(sqlite3.connect((ROOT / "data/tanksai.db").as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        result = list(paired(db))
        print(json.dumps(result, ensure_ascii=False))
