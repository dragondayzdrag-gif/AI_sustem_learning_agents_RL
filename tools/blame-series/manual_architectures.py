"""Четыре ручных профиля с общим бюджетом двух миллионов шагов. Только чтение БД."""
import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from transfer_round import check


def measurements(db, prefix=False):
    profiles = [(key, json.loads(s)) for key, s in db.execute(
        "SELECT id,settings_json FROM experiments ORDER BY created_utc,id")]
    runs = list(db.execute("SELECT id,experiment_id,steps,seed,parent_run_id FROM runs ORDER BY started_utc,id"))
    reference = profiles[133][1]
    result = []
    for exp, run in [(134, 134), (142, 141), (143, 142), (144, 143)]:
        eid, cfg = profiles[exp - 1]
        rid, ref, length, seed, parent = runs[run - 1]
        check(eid == ref and parent is None and length >= 2000000 and seed == 42,
              "Проверьте соответствие номеров ручных запусков")
        check(cfg == dict(reference, Name=cfg["Name"], HiddenLayers=cfg["HiddenLayers"])
              and cfg["Shooting"] and cfg["Noisy"] and cfg["TargetCount"] == 32
              and cfg["EvaluationEpisodes"] == 5 and cfg["EpisodeSteps"] == 25000 and cfg["EvaluationSeed"] == 10001,
              "Конфигурации отличаются дополнительным параметром")
        record = dict(experiment=exp, run=run, seed=seed, layers=cfg["HiddenLayers"])
        for phase, interval, count in (("train", 25000, 1), ("eval", 10000, 5)):
            rows = db.execute("""SELECT step, COUNT(*), MIN(length), MAX(length), SUM(score)
                                 FROM episodes WHERE run_id=? AND phase=? AND step<=2000000
                                 GROUP BY step ORDER BY step""", (rid, phase)).fetchall()
            check([r[0] for r in rows] == list(range(interval, 2000001, interval))
                  and all(r[1:4] == (count, 25000, 25000) for r in rows), "Пропуск или неполный рубеж")
            by_block = [sum(r[4] for r in rows if stop - 500000 < r[0] <= stop)
                        for stop in range(500000, 2000001, 500000)]
            record[phase] = dict(episodes=len(rows) * count, captures=sum(by_block), capturesBy500k=by_block)
            if prefix:
                record[phase]["first100k"] = sum(r[4] for r in rows if r[0] <= 100000)
                record[phase]["episodes100k"] = (100000 // interval) * count
        result.append(record)
    return result


def read_manual(path, prefix=False):
    with closing(sqlite3.connect(path.resolve(strict=True).as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        return measurements(db, prefix)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prefix", action="store_true", help="Добавить срез до 100 тыс. переходов")
    args = parser.parse_args()
    print(json.dumps(read_manual(Path(__file__).resolve().parents[2] / "data/tanksai.db", args.prefix),
                     ensure_ascii=False))
