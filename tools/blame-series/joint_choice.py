"""Ретроспективный отбор общей сети в 043–046. Разделяем обучение, карты и старт."""
import argparse
from collections import Counter
from fractions import Fraction
from itertools import product
import json
from statistics import median

from audit_transfer import read_cases
from density_cross import prior
from transfer_round import DOCS, check, digest, read_json

ROUNDS = {43: (3, 3), 44: (1, 1), 45: (3, 1), 46: (1, 3)}
CANDIDATES = tuple(sorted(g + str(d) for g in "ABEF" for d in (1, 3)))
HORIZONS = (500, 2000, 5000, 20000)
RATIOS = (80, 85, 90, 95, 100)
RESULT = DOCS / "joint-choice.json"


def load_archive():
    cells, times, sources = {}, {}, {}
    baseline = None
    for n, (training, game) in ROUNDS.items():
        cfg, _, _ = prior(n)
        folder = DOCS / f"review-{n:03}"
        path = folder / "Заезды.csv"
        sha = digest(path)
        check(sha == read_json(folder / "verification.json")["cases.csv"], "Изменились траектории")
        sources[str(n)] = dict(cases=sha, registration=digest(folder / "registration.json"))
        check(cfg["round"] == n and cfg["defaults"]["TargetCount"] == training
              and cfg["evaluationTargets"] == game and cfg["groups"] == list("ABEF"),
              "Другая задача или профиль")
        setup = {k: cfg[k] for k in ("profiles", "trainingSeeds", "maps", "starts", "policySeed", "horizon",
                                      "adaptive", "modes", "recoveryPause", "samplingSeeds")}
        if baseline is None:
            baseline = setup
        check(baseline == setup, "Разошлись условия проверки")
        for row in read_cases(path, cfg):
            if not row["arm"].endswith("/adaptive:1.8"):
                continue
            name = row["arm"][0] + str(training)
            seed = row["trainSeed"]
            model = (name, seed)
            params = (row["checkpointSha256"], cfg["trainMs"][f"{name[0]}-seed{seed}"])
            check(times.setdefault(model, params) == params and params[1] > 0, "Подмена весов или времени")
            key = (name, game, seed, row["start"], row["mapSeed"])
            check(key not in cells, "Повтор заезда")
            cells[key] = tuple(sum(row["bins"][:h//500]) for h in HORIZONS)
    check(len(times) == 48 and len(cells) == 3456, "Неверный размер сравнения")
    labels = {m: f for f, m in baseline["maps"]}
    blocks = [sorted(m for m, group in labels.items() if group == f) for f in range(3)]
    check(len(labels) == 12 and all(len(b) == 4 for b in blocks), "Нужны три семейства по четыре карты")
    return dict(cells=cells, labels=labels, times={k: x[1] for k, x in times.items()},
                mapSets=list(zip(*blocks)), sources=sources, seeds=baseline["trainingSeeds"],
                starts=baseline["starts"])


def partition(data, seed, start, maps):
    """Остальная часть декартова произведения не используется в данном разбиении."""
    train = list(product([i for i in data["seeds"] if i != seed],
                         [j for j in data["starts"] if j != start],
                         [m for m in data["labels"] if m not in maps]))
    test = [(seed, start, m) for m in maps]
    check(len(train) == 90 and len(test) == 3 and {data["labels"][m] for m in maps} == {0, 1, 2},
          "Нарушено разделение по картам, стартам или обучениям")
    return train, test


def scores(data, rows, horizon):
    """В порядке одна сложные, одна все, три сложные, три все."""
    index = HORIZONS.index(horizon)
    cells = data["cells"]
    hard = [r for r in rows if data["labels"][r[2]]]
    return {k: [sum(cells[k, game, *r][index] for r in part) for game in (1, 3) for part in (hard, rows)]
            for k in CANDIDATES}


def minima(values):
    columns = [max(c) for c in zip(*values.values(), strict=True)]
    check(len(columns) == 4 and min(columns) > 0, "Нулевой или неполный ориентир")
    return {k: min(Fraction(s, b) for s, b in zip(v, columns)) for k, v in values.items()}


def choose(quality, costs, limit=None):
    """Порог относится ко всем четырём показателям, при недостижимости — лучший минимум."""
    best = max(quality.values())
    bound = best if limit is None else min(best, Fraction(limit, 100))
    return min((k for k, score in quality.items() if score >= bound),
               key=lambda k: (costs[k], -quality[k], k))


def fold(data, seed, start, maps):
    train, test = partition(data, seed, start, maps)
    costs = {k: median(data["times"][k, i] for i in data["seeds"] if i != seed) for k in CANDIDATES}
    picks = {}
    for h in HORIZONS:
        quality = minima(scores(data, train, h))
        picks[str(h)] = dict(choices={str(b): choose(quality, costs, b) for b in RATIOS},
                             balanced=choose(quality, costs), best=float(max(quality.values())),
                             eligible=sum(v >= Fraction(9, 10) for v in quality.values()))
    # Доступ к отложенным результатам и ценам только после определения всех победителей.
    return dict(seed=seed, start=start, maps=list(maps), picks=picks, test=scores(data, test, 20000),
                timeRatio={g: data["times"][g, seed]/data["times"]["A1", seed] for g in CANDIDATES})


def aggregate(folds, names):
    totals = [sum(col) for col in zip(*(f["test"][g] for f, g in zip(folds, names, strict=True)), strict=True)]
    times = [f["timeRatio"][g] for f, g in zip(folds, names, strict=True)]
    return dict(totals=totals, counts=dict(sorted(Counter(names).items())), medianTimeRatio=median(times))


def selection_stats(folds, full, repeats):
    check(len(folds) == 72*repeats, "Неполный перебор")
    fixed = {k: aggregate(folds, [k]*len(folds)) for k in CANDIDATES}
    expected = {k: [s*repeats for s in v] for k, v in full.items()}
    check(expected == {k: f["totals"] for k, f in fixed.items()}, "Нарушена кратность проверки")
    ceiling = [max(c) for c in zip(*expected.values(), strict=True)]
    def normalize(result):
        shares = [s/b for s, b in zip(result["totals"], ceiling, strict=True)]
        return dict(**result, shares=shares, worst=min(shares))
    selection = {}
    for h in HORIZONS:
        key = str(h)
        choices = [f["picks"][key] for f in folds]
        balanced = normalize(aggregate(folds, [p["balanced"] for p in choices]))
        thresholds = {str(b): normalize(aggregate(folds, [p["choices"][str(b)] for p in choices]))
                      for b in RATIOS}
        selection[key] = dict(steps=90*16*h, balanced=balanced, thresholds=thresholds,
                              fallback=sum(p["eligible"] == 0 for p in choices))
    return dict(fixed={k: normalize(v) for k, v in fixed.items()}, ceiling=ceiling, selection=selection)


def report():
    data = load_archive()
    full = scores(data, list(product(data["seeds"], data["starts"], data["labels"])), 20000)
    # Основной выбор и дополнительный анализ не зависят от результатов в другом разбиении.
    groups = data["mapSets"]
    all_sets = list(product(*zip(*groups)))
    check(len(set(all_sets)) == 64 and set(groups) <= set(all_sets), "Потеряны сочетания карт")
    all_folds = [fold(data, *args) for args in product(data["seeds"], data["starts"], all_sets)]
    folds = [f for f in all_folds if tuple(f["maps"]) in groups]
    result = selection_stats(folds, full, 1)
    # В каждом семействе зафиксированную карту дополняют любые 4 × 4 пары из двух остальных.
    sensitivity = selection_stats(all_folds, full, 16)
    return dict(sources=data["sources"], **result, folds=folds, allMapSets=sensitivity)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify", action="store_true")
    args = cli.parse_args()
    result = report()
    if args.verify:
        check(result == read_json(RESULT), "Не совпал отбор или контрольная выборка")
        print("Сверены 48 сетей, 3 456 заездов, 72 разбиения, четыре срока и пять порогов")
    else:
        print(json.dumps(result, ensure_ascii=False, indent=2))
