"""Ручная стрельба. Разделение одновременно по времени и по номерам оценки."""
import argparse
from fractions import Fraction
from itertools import combinations
import json
from statistics import mean

from transfer_round import DOCS, check, digest, read_json

METRICS = ("score", "hits")
EARLY = (100000, 500000)
STARTS = tuple(range(5))


def ensure_block(row, start, end):
    check((row["after"], row["through"], row["episodes"]) == (start, end, (end-start)//2000),
          "Разные сроки или число оценок на старт")
    for name in METRICS:
        cols = row[name+"ByStart"]
        check(len(cols) == 5 and all(type(x) is int and x >= 0 for x in cols)
              and sum(cols) == row[name], "Не сходится сумма по стартам")
    check(all(h <= s for h, s in zip(row["hitsByStart"], row["scoreByStart"])), "Лишние попадания")


def split_score(early, later, selected):
    """Ничьи учитываются по математическому ожиданию равномерного выбора."""
    check(set(early) == set(later) and early, "Разные кандидаты")
    check(set(selected) < set(STARTS) and len(selected) == len(set(selected)) > 0, "Неполное разделение стартов")
    holdout = [i for i in STARTS if i not in selected]
    ranking = {k: sum(row[i] for i in selected) for k, row in early.items()}
    leaders = [k for k in early if ranking[k] == max(ranking.values())]
    scores = {k: sum(row[i] for i in holdout) for k, row in later.items()}
    best = max(scores.values())
    check(best > 0, "Нельзя оценить относительное сохранение при нуле")
    return dict(selection=[i+10001 for i in selected], validation=[i+10001 for i in holdout],
                leaders=leaders, candidateScores=scores, best=best,
                chosen=Fraction(sum(scores[k] for k in leaders), len(leaders)),
                random=Fraction(sum(scores.values()), len(scores)),
                probabilityBest=Fraction(sum(scores[k] == best for k in leaders), len(leaders)))


def reduce_splits(rows):
    chosen, best, random = [sum(r[k] for r in rows) for k in ("chosen", "best", "random")]
    check(random > 0, "Нет попаданий")
    return dict(count=len(rows), tied=sum(len(v["leaders"]) > 1 for v in rows),
                best=best, chosen=float(chosen), random=float(random),
                retained=float(chosen/best), randomRetained=float(random/best), gain=float(chosen/random-1),
                probabilityBest=float(mean(v["probabilityBest"] for v in rows)),
                worstFraction=float(min(v["chosen"]/v["best"] for v in rows)),
                details=[{**v, **{k: float(v[k]) for k in ("chosen", "random", "probabilityBest")}} for v in rows])


def compare(profiles, cutoff, horizon, sizes=(1, 2, 3, 4)):
    check(cutoff in EARLY and horizon in (2000000, 9600000), "Недопустимое окно")
    early, later = {}, {}
    for k, g in profiles.items():
        if horizon == 9600000 and k == "E143":
            check(g["later"] is None, "Пересмотрите состав общего продолжения")
            continue
        a = g["first100k"] if cutoff == EARLY[0] else g["blocks"][0]
        b = g["blocks"][-1] if horizon == 2000000 else g["later"]
        ensure_block(a, 0, cutoff)
        ensure_block(b, 1500000 if horizon == 2000000 else 2000000, horizon)
        early[k], later[k] = a, b["hitsByStart"]
    result = {}
    for field in METRICS:
        scores = {k: r[field+"ByStart"] for k, r in early.items()}
        result[field] = {str(i): reduce_splits([split_score(scores, later, s)
                                              for s in combinations(STARTS, i)]) for i in sizes}
    return result


def report():
    source = DOCS / "manual-hits.json"
    profiles = read_json(source)["profiles"]
    check(set(profiles) == {"E134", "E142", "E143", "E144"}, "Изменился состав профилей")
    # Проверка зависимости от одного лидера. Общий срок всех четырёх серий.
    leave_one = {g: compare({k: v for k, v in profiles.items() if k != g}, 500000, 2000000, (2,))
                 for g in profiles}
    return dict(source=digest(source), withoutProfile=leave_one, results={str(h): {str(c): compare(profiles, c, h)
                for c in EARLY} for h in (2000000, 9600000)})


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify", action="store_true")
    args = cli.parse_args()
    results = report()
    if args.verify:
        check(read_json(DOCS / "manual-split.json") == results, "Итог выбора не воспроизводится")
        print("Сверены четыре срока, два способа выбора и все разделения стартов")
    else:
        print(json.dumps(results, ensure_ascii=False, indent=2))
