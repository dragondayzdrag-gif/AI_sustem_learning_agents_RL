"""Частота ранних проверок при выборе по попаданиям в четырёх ручных опытах."""
import argparse
from contextlib import closing
from itertools import combinations
import json
import sqlite3

from manual_hits import ROOT, hits, summarize, validate
from manual_split import STARTS, reduce_splits, split_score, ensure_block
from transfer_round import DOCS, check, digest, read_json

INTERVALS = (1, 2, 5, 10, 25, 50)
EARLY_FILE = DOCS / "manual-cadence-early.json"
RESULT = DOCS / "manual-cadence.json"
BASE = DOCS / "manual-hits.json"


def extract(db_path):
    """Вернуть число попаданий в каждой из 1 000 ранних оценок без идентификаторов БД."""
    profiles = read_json(BASE)["profiles"]
    result = {}
    with closing(sqlite3.connect(db_path.resolve(strict=True).as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        runs = list(db.execute("""SELECT r.id,e.settings_json FROM runs r
                                  JOIN experiments e ON e.id=r.experiment_id ORDER BY r.started_utc,r.id"""))
        for k, p in profiles.items():
            run_id, settings = runs[p["run"] - 1]
            validate(json.loads(settings))
            rows = []
            for step, i, score, value, length in db.execute(
                """SELECT step,environment,score,return_value,length FROM episodes
                   WHERE run_id=? AND phase='eval' AND step<=500000 ORDER BY step,environment""", (run_id,)
            ):
                check(length == 25000, "Неполная оценка")
                rows.append((step, i, score, hits(score, value)))
            check(summarize(rows, 0, 500000) == p["blocks"][0], "Неверный ранний срез")
            result[k] = [[v[3] for v in rows[j:j+5]] for j in range(0, 250, 5)]
    return result


def schedule(k, phase):
    # Нумерация с единицы. Фаза k включает оценку ровно на 500 тысячах.
    check(k in INTERVALS and 1 <= phase <= k, "Неверный интервал или смещение")
    return list(range(phase, 51, k))


def evaluate(early, later, points):
    check(points and points == sorted(set(points)) and 1 <= points[0] <= points[-1] <= 50,
          "Отбор требует разных ранних оценок")
    totals = {k: [sum(rows[j-1][i] for j in points) for i in STARTS] for k, rows in early.items()}
    output = reduce_splits([split_score(totals, later, s) for s in combinations(STARTS, 2)])
    output["steps"] = [j * 10000 for j in points]
    output["evaluationMoves"] = len(points) * 4 * 2 * 25000
    output["exact"] = sum(len(r["leaders"]) == 1 and r["chosen"] == r["best"] for r in output["details"])
    return output


def report(early):
    profiles = read_json(BASE)["profiles"]
    check(set(profiles) == set(early) == {"E134", "E142", "E143", "E144"}, "Другой набор сетей")
    later = {}
    for k, p in profiles.items():
        rows = early[k]
        check(len(rows) == 50 and all(len(row) == 5 and all(type(x) is int and x >= 0 for x in row)
                                     for row in rows), "Ошибка матрицы попаданий")
        for length, block in [(10, p["first100k"]), (50, p["blocks"][0])]:
            check(list(map(sum, zip(*rows[:length]))) == block["hitsByStart"], "Разошлись ранние итоги")
        b = p["blocks"][-1]
        ensure_block(b, 1500000, 2000000)
        later[k] = b["hitsByStart"]
    variants = {}
    for k in INTERVALS:
        phases = [evaluate(early, later, schedule(k, offset)) for offset in range(1, k+1)]
        tail = evaluate(early, later, list(range(51-50//k, 51)))
        variants[str(k)] = dict(phases=phases, tail=tail)
    reference = read_json(DOCS / "manual-split.json")["results"]["2000000"]["500000"]["hits"]["2"]
    check(all(variants["1"]["tail"][k] == v for k, v in reference.items()), "Не совпал полный отбор")
    return dict(source=digest(BASE), early=digest(EARLY_FILE), variants=variants)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify", action="store_true")
    cli.add_argument("--database", action="store_true", help="Дополнительно сверить с локальной БД только для чтения")
    args = cli.parse_args()
    raw = read_json(EARLY_FILE)
    if args.database:
        check(extract(ROOT / "data/tanksai.db") == raw, "Разошлись первичные оценки")
    result = report(raw)
    if args.verify:
        check(read_json(RESULT) == result, "Не воспроизводится стоимость или качество")
        print("Сверены 93 периодических графика и 6 вариантов последних проверок")
    else:
        print(json.dumps(result, indent=2, ensure_ascii=False))
