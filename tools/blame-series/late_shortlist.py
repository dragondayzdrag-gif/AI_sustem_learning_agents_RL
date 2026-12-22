"""Ретроспектива отбора по восьми картам. Запуск из корня: python -B tools/blame-series/late_shortlist.py

Первые 500 шагов доступны только на стартах отбора. Все оценки относятся к другим
стартам тех же карт. Одна сеть выбирается внутри профиля из шести инициализаций.
"""
import json
from itertools import combinations, product
from math import prod
from statistics import mean

from rank_shortlist import POLICY, load
from transfer_round import check


ROUNDS = (16, 17, 18, 19, 20, 23)
RULES = ("random", "sum", "coverage", "product")


def choose(early):
    """Вернуть все максимумы без подглядывания в контрольные старты. Ничьи равновероятны."""
    check(len(early) == 6 and all(len(v) == 8 and min(v) >= 0 for v in early.values()),
          "Ожидаются шесть сетей и восемь неотрицательных сумм на сеть")

    def best(score):
        values = {seed: score(v) for seed, v in early.items()}
        high = max(values.values())
        return [s for s, value in values.items() if value == high]

    return dict(random=list(early), sum=best(sum),
                coverage=best(lambda v: (sum(a > 0 for a in v), sum(v))),
                product=best(lambda v: prod(1 + a for a in v)))


def outcomes(bins):
    tail = sum(bins[-10:])
    return dict(goals=sum(bins), failure=int(tail < 2), empty=int(tail == 0),
                active=sum(b > 0 for b in bins) / 40)


def average(rows):
    return {k: mean(r[k] for r in rows) for k in rows[0]}


def trial(models, families, validation, test):
    check(validation and test and len(set(validation) | set(test)) == len(validation) + len(test) == 3,
          "Старты не разделены")
    maps = [m for family in families for m in family]
    check([len(f) for f in families] == [4, 4] and len(set(maps)) == 8, "Ожидаются две четвёрки карт")
    early = {s: [sum(cases[m, j][0] for j in validation) for m in maps]
             for s, cases in models.items()}
    winners = choose(early)
    held = {s: {(m, j): outcomes(cases[m, j]) for m, j in product(maps, test)}
            for s, cases in models.items()}
    metrics = {}
    for rule, chosen in winners.items():
        metrics[rule] = average([case for s in chosen for case in held[s].values()])
        metrics[rule]["changed"] = chosen != winners["sum"]
        metrics[rule]["tied"] = len(chosen) > 1

    # У победителя по сумме проверяем сигнал «на этой карте не было ранних захватов».
    warnings = []
    for s in winners["sum"]:
        empty = {m for m, value in zip(maps, early[s]) if not value}
        failures = {k: v["failure"] for k, v in held[s].items()}
        flagged = [f for (m, j), f in failures.items() if m in empty]
        # Отдельный контраст внутри семьи у одной и той же сети на тех же стартах.
        contrasts = []
        for family in families:
            sub = [(m, failures[m, j]) for m, j in product(family, test)]
            if 0 < len(empty.intersection(family)) < len(family):
                contrasts.append(mean(f for m, f in sub if m in empty)
                                 - mean(f for m, f in sub if m not in empty))
        warnings.append(dict(cases=len(failures), failures=sum(failures.values()), flagged=len(flagged),
                             flaggedFailures=sum(flagged), matched=len(contrasts), difference=sum(contrasts)))
    return metrics, average(warnings)


def folds(data, count):
    cfg = data["cfg"]
    for validation in combinations(sorted(data["starts"]), count):
        test = sorted(data["starts"].difference(validation))
        for group in cfg["groups"]:
            models = {s: data["cases"][f"{group}-seed{s}"] for s in cfg["trainingSeeds"]}
            yield trial(models, data["maps"], validation, test)


def ratio(a, b):
    return a / b if b else None


def summarize(trials):
    rules = {}
    for key in RULES:
        rows = [metrics[key] for metrics, _ in trials]
        fields = average(rows)
        fields["changed"] = sum(row["changed"] for row in rows) if key != "random" else None
        fields["tied"] = sum(row["tied"] for row in rows) if key != "random" else None
        rules[key] = fields
    counts = {k: sum(w[k] for _, w in trials) for k in trials[0][1]}
    flagged, hits = counts["flagged"], counts["flaggedFailures"]
    counts["riskFlagged"] = ratio(hits, flagged)
    counts["riskOther"] = ratio(counts["failures"] - hits, counts["cases"] - flagged)
    counts["recall"] = ratio(hits, counts["failures"])
    counts["withinFamilyDifference"] = ratio(counts.pop("difference"), counts["matched"])
    return dict(folds=len(trials), rules=rules, warning=counts)


def calculate():
    # load использует audit и read_cases, проверяет регистрацию, веса и окна каждого заезда.
    archive = {n: load(n) for n in ROUNDS}
    hashes = [h for data in archive.values() for h in data["cfg"]["weights"].values()]
    check(len(set(hashes)) == len(hashes) == 138, "Повтор или пропуск контрольной точки")
    result = dict(policy=POLICY, checkpoints=len(hashes), horizon=20000, prefix=500)
    for count, label in ((1, "oneStart"), (2, "twoStarts")):
        by_round = {n: list(folds(data, count)) for n, data in archive.items()}
        all_trials = [trial for group in by_round.values() for trial in group]
        omitted = {}
        for n in ROUNDS:
            others = summarize([trial for i, rows in by_round.items() if i != n for trial in rows])["rules"]
            omitted[n] = {k: others[k]["failure"] - others["sum"]["failure"] for k in ("coverage", "product")}
        result[label] = dict(stepsPerNetwork=8 * count * 500, testCasesPerFold=8 * (3 - count),
                             overall=summarize(all_trials),
                             rounds={n: summarize(rows) for n, rows in by_round.items()},
                             failureDifferenceWithoutRound=omitted)
    return result


if __name__ == "__main__":
    print(json.dumps(calculate(), ensure_ascii=False, allow_nan=False, indent=2))
