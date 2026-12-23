"""Разделение попаданий и касаний в ручных стрельбовых запусках с единственной ненулевой наградой."""
import json
import math
import sqlite3
from contextlib import closing
from pathlib import Path

from manual_architectures import measurements
from transfer_round import check, digest, read_json


ROOT = Path(__file__).resolve().parents[2]
LABELS = (134, 142, 143, 144)
STEPS = (100000, 500000, 1000000, 1500000, 2000000)


def hits(score, value):
    """Только для проверенного профиля с наградой 0,01 за попадание без других слагаемых."""
    check(type(score) is int and score >= 0 and math.isfinite(value), "Неверная запись эпизода")
    h = round(value * 100)
    check(0 <= h <= score and abs(h - value * 100) < .001, "Награда несовместима с целым числом попаданий")
    return h


def validate(settings):
    fixed = dict(Shooting=True, HitReward=.01, CaptureReward=0, ShotReward=0, CollisionReward=0,
                 StepReward=0, TimeoutReward=0, ApproachReward=False, TargetCount=32, Noisy=True,
                 EndOnCapture=False, PlaybackTemperature=0, EvaluationInterval=10000, EvaluationEpisodes=5,
                 EvaluationActionRepeat=1, EpisodeSteps=25000, EvaluationSeed=10001, RandomizeWalls=True)
    check(all(settings.get(k) == v for k, v in fixed.items()), "Не тот режим награды, оценки или среды")
    return fixed


def summarize(rows, start, end):
    selected = [(s, i, a, b) for s, i, a, b in rows if start < s <= end]
    check([(s, i) for s, i, a, b in selected] ==
          [(s, i) for s in range(start + 10000, end + 1, 10000) for i in range(5)],
          "Не все пять стартов проверены на каждом рубеже")
    def count(k):
        return [sum(r[k] for r in selected if r[1] == i) for i in range(5)]
    points, aim = count(2), count(3)
    return dict(after=start, through=end, episodes=len(selected), score=sum(points), hits=sum(aim),
                contacts=sum(points) - sum(aim), scoreByStart=points, hitsByStart=aim,
                anyScore=sum(a > 0 for s, i, a, b in selected), anyHit=sum(b > 0 for s, i, a, b in selected))


def web_check(rows, path):
    groups = {}
    for step, i, score, h in rows:
        groups.setdefault(step, []).append((score, h))
    available = [r for r in read_json(path)["eval"] if r["step"] <= 2000000]
    check(available and len({r["step"] for r in available}) == len(available), "Нет открытых рубежей или есть повторы")
    for row in available:
        block = groups[row["step"]]
        check(row["episodes"] == len(block) == 5 and
              math.isclose(sum(s for s, h in block), row["meanScore"] * 5, abs_tol=.0001) and
              math.isclose(sum(h for s, h in block), row["meanReturn"] * 500, abs_tol=.0001) and
              math.isclose(sum(s > 0 for s, h in block), row["successRate"] * 5, abs_tol=.0001),
              "Расхождение открытой сводки и полной БД")
    return dict(points=len(available), sha256=digest(path))


def analyze(db):
    expected = measurements(db, prefix=True)
    configs = {k: json.loads(s) for k, s in db.execute("SELECT id,settings_json FROM experiments")}
    runs = list(db.execute("SELECT id,experiment_id FROM runs ORDER BY started_utc,id"))
    results = {}
    for exp, ref in zip(LABELS, expected, strict=True):
        check(exp == ref["experiment"], "Смена нумерации ручных запусков")
        r = ref["run"]
        run, experiment = runs[r - 1]
        cfg = configs[experiment]
        validate(cfg)
        # У E143 последний полный блок среди четырёх заканчивается раньше.
        end = 2000000 if exp == 143 else 9600000
        data = db.execute("""SELECT step,environment,score,return_value,length,success FROM episodes
                             WHERE run_id=? AND phase='eval' AND step<=? ORDER BY step,environment""", (run, end))
        rows = []
        for step, i, score, value, length, success in data:
            check(length == 25000 and success == int(score > 0), "Неполный эпизод или другой критерий успеха")
            rows.append((step, i, score, hits(score, value)))
        blocks = [summarize(rows, 0, STEPS[0])]
        blocks.extend(summarize(rows, end - 500000, end) for end in STEPS[1:])
        check([b["score"] for b in blocks[1:]] == ref["eval"]["capturesBy500k"] and
              blocks[0]["score"] == ref["eval"]["first100k"], "Оценки расходятся с исходной таблицей")
        long = summarize(rows, 2000000, end) if end > 2000000 else None
        results[f"E{exp}"] = dict(run=r, layers=ref["layers"], first100k=blocks[0],
                                  blocks=blocks[1:], first2m=summarize(rows, 0, 2000000), later=long,
                                  website=web_check(rows, ROOT / f"web/data/runs/R{r}.json"))
    def best(column, omit=None):
        def count(row):
            a = row["first100k"]
            return a[column] - (0 if omit is None else a[column + "ByStart"][omit])
        top = max(map(count, results.values()))
        return [k for k, row in results.items() if count(row) == top]
    return dict(profiles=results, earlyWinners={key: dict(all=best(key),
                withoutOne=[best(key, i) for i in range(5)]) for key in ("score", "hits")})


def read_manual(path):
    with closing(sqlite3.connect(path.resolve(strict=True).as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        return analyze(db)


if __name__ == "__main__":
    print(json.dumps(read_manual(ROOT / "data/tanksai.db"), indent=2, allow_nan=False, ensure_ascii=False))
