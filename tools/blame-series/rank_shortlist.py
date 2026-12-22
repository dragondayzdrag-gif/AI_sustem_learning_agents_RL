"""Выбор одной из шести готовых сетей на других картах. Только открытые данные 016–022.

Запуск из корня: python -B tools/blame-series/rank_shortlist.py
В stdout идёт один объект JSON. Все доли от 0 до 1, разности долей в тех же единицах.
Внутри профиля сравниваются инициализации. Разбиения и повторные показы зависимы.
"""
import json
from contextlib import redirect_stdout
from io import StringIO
from itertools import combinations, product
from statistics import correlation, mean

from audit_transfer import audit, read_cases
from transfer_round import DOCS, check, evaluation_targets, read_json


HORIZONS = (500, 1000, 2000, 20000)
POLICY = "normalized:1.8"


def ranks(values):
    """Средний ранг каждой связки, начиная с 1."""
    return [1 + sum(y < x for y in values) + (values.count(x) - 1) / 2 for x in values]


def spearman(x, y):
    if len(set(x)) < 2 or len(set(y)) < 2:
        return None
    return correlation(ranks(x), ranks(y))


def compare(scores, outcomes):
    """У отобранных поровну веса. Любая ничья за первое место на тесте считается попаданием."""
    check(len(scores) == len(outcomes) >= 2, "Неполная группа сравнения")
    winners = [i for i, value in enumerate(scores) if value == max(scores)]
    goals, late, active = zip(*outcomes)
    result = dict(tied=len(winners) > 1, hit=mean(goals[i] == max(goals) for i in winners),
                  best=max(goals))
    for metric, values in (("Goals", goals), ("Late", late), ("Active", active)):
        selected = mean(values[i] for i in winners)
        baseline = mean(values)
        result.update({"rho" + metric: spearman(scores, values), "selected" + metric: selected,
                       "mean" + metric: baseline, "gain" + metric: selected - baseline})
    result["aboveMean"] = mean(goals[i] > result["meanGoals"] for i in winners)
    return result


def load(number):
    # audit проверяет регистрацию, контрольные суммы, состав и происхождение весов.
    with redirect_stdout(StringIO()):
        audit(number)
    folder = DOCS / f"review-{number:03}"
    cfg = read_json(folder / "registration.json")
    rows = read_cases(folder / "Заезды.csv", cfg)
    training = read_json(folder / "Обучение.json")
    maps = tuple(tuple(m for f, m in cfg["maps"] if f == family) for family in (1, 2))
    starts = set(cfg["starts"])
    check([len(m) for m in maps] == [4, 4] and len(set().union(*maps)) == 8 and len(starts) == 3
          and POLICY in cfg["modes"] and cfg["steps"] == 81920
          and all(r["totalEpisodes"] == 80 for r in training),
          "Изменились условия проверки или бюджет обучения")
    # В каждом раунде uniform хранится единожды для сочетания карты и старта.
    cases = {}
    for row in rows:
        if row["family"] == 0:
            continue
        if row["arm"] == "uniform":
            model = "uniform"
        elif row["arm"].endswith("/" + POLICY):
            model = row["arm"].split("/")[0] + "-seed" + str(row["trainSeed"])
        else:
            continue
        cases.setdefault(model, {})[row["mapSeed"], row["start"]] = row["bins"]
    check(set(cases) == {"uniform"} | {r["model"] for r in training}, "Нет режима для части сетей")
    return dict(cfg=cfg, maps=maps, starts=starts, cases=cases,
                train={r["model"]: r["completedEpisodeCaptures"] for r in training})


def validation_maps(families, per_family):
    return [set(a + b) for a, b in product(*(combinations(f, per_family) for f in families))]


def partitions(source, target, per_family, separate_starts):
    """В 016–020 откладываем карты. В 021–022 все карты и старты новые."""
    test_maps = set().union(*target["maps"])
    separate_rounds = source is not target
    if separate_rounds:
        check(test_maps.isdisjoint(set().union(*source["maps"]))
              and source["starts"].isdisjoint(target["starts"]), "Пересечение карт или стартов")
    for valid in validation_maps(source["maps"], per_family):
        test = test_maps - valid
        check(test and test.isdisjoint(valid), "Нужно отложить карты проверки")
        for held in sorted(target["starts"]) if separate_starts and not separate_rounds else [None]:
            valid_starts = source["starts"] - {held}
            test_starts = {held} if held is not None else target["starts"]
            yield list(product(sorted(valid), sorted(valid_starts))), list(product(sorted(test), sorted(test_starts)))


def outcomes(cases, keys):
    bins = [cases[k] for k in keys]
    return (sum(map(sum, bins)) / len(bins), sum(sum(b[-10:]) >= 2 for b in bins) / len(bins),
            sum(v > 0 for b in bins for v in b) / (40 * len(bins)))


def summarize(trials):
    """Пропуск неопределённой корреляции при постоянной переменной с явным знаменателем."""
    result = {}
    for key in trials[0]:
        values = [t[key] for t in trials if t[key] is not None]
        result[key] = mean(values) if values else None
        if key.startswith("rho"):
            result[key + "Count"] = len(values)
    return result


def evaluate(source, target, per_family, separate_starts=False, omit=()):
    cfg, final = source["cfg"], target["cfg"]
    seeds = [s for s in cfg["trainingSeeds"] if s not in omit]
    pairs = {g: g for g in cfg["groups"]}
    if source is not target:
        pairs = {g: alias for alias, (n, g) in final["sourceGroups"].items() if n == cfg["round"]}
        check(set(pairs) == set(cfg["groups"]), "Не все профили проверены на новых картах")
    trials = {key: [] for key in ("train", *map(str, HORIZONS))}
    uniforms = []
    selected = {}
    for valid, test in partitions(source, target, per_family, separate_starts):
        uniforms.append(outcomes(target["cases"]["uniform"], test))
        for group, alias in pairs.items():
            models = [f"{group}-seed{s}" for s in seeds]
            tested = [f"{alias}-seed{s}" for s in seeds]
            check(all(cfg["weights"][a + ".gz"] == final["weights"][b + ".gz"]
                      for a, b in zip(models, tested)), "На отложенной карте показаны другие веса")
            future = [outcomes(target["cases"][m], test) for m in tested]
            predictors = {"train": [source["train"][m] for m in models]}
            for h in HORIZONS:
                predictors[str(h)] = [sum(sum(source["cases"][m][k][:h // 500]) for k in valid)
                                      for m in models]
            for label, scores in predictors.items():
                trials[label].append(compare(scores, future))
                if per_family == 4:
                    selected.setdefault(label, {})[group] = [s for s, v in zip(seeds, scores) if v == max(scores)]
    result = dict(source=cfg["round"], target=final["round"], sourceTargets=evaluation_targets(cfg),
                  testTargets=evaluation_targets(final), profiles=len(pairs), seeds=seeds,
                  splits=len(uniforms), validationCases=len(valid), testCases=len(test),
                  validationStepsPerModel={str(h): len(valid) * h for h in HORIZONS},
                  uniform=dict(zip(("goals", "late", "active"), map(mean, zip(*uniforms)))),
                  metrics={key: summarize(records) for key, records in trials.items()})
    if selected:
        result["selectedSeeds"] = selected
    return result, trials


def within(data, separate_starts):
    rounds = {}
    pooled = {}
    for n in range(16, 21):
        rounds[n], trials = evaluate(data[n], data[n], 1, separate_starts)
        for key, values in trials.items():
            pooled.setdefault(key, []).extend(values)
    return dict(profiles=sum(r["profiles"] for r in rounds.values()), rounds=rounds,
                metrics={key: summarize(values) for key, values in pooled.items()})


def calculate():
    data = {n: load(n) for n in range(16, 23)}
    original = [w for n in range(16, 21) for w in data[n]["cfg"]["weights"].values()]
    check(len(original) == len(set(original)) == 114, "Повтор или пропуск исходных сетей")
    result = dict(policy=POLICY, checkpoints=len(original), horizons=HORIZONS, trainingSteps=81920,
                  within=within(data, False), disjointStarts=within(data, True), transfer={})
    for n, t in ((19, 22), (20, 21), (19, 21), (20, 22)):
        a, b = data[n], data[t]
        by_maps = {size: evaluate(a, b, size // 2)[0] for size in (2, 4, 8)}
        # Удаление двух частых победителей — ретроспективный анализ чувствительности.
        reduced, _ = evaluate(a, b, 4, omit=(745, 746))
        result["transfer"][f"{n:03}->{t:03}"] = dict(byMaps=by_maps, without745and746=reduced)
    return result


if __name__ == "__main__":
    print(json.dumps(calculate(), ensure_ascii=False, allow_nan=False, indent=2))
