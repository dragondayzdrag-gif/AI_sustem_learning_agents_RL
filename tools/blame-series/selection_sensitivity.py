"""Перенос заранее записанных решений отбора. Все доли и разности долей в единицах.

python -B tools/blame-series/selection_sensitivity.py 25 26
Результат — один объект JSON. Дополнительные срезы не меняют решение протокола.
"""
import argparse
from itertools import combinations, product
import json
import math
from pathlib import Path
from statistics import mean, median

from audit_transfer import read_cases
from scientist_review import digest, read_json
from short_probe import check_design, validate_packet
from transfer_round import DOCS, check, evaluation_targets


GROUPS = "ABCD"
STAGES = ("20480", "40960", "81920")
LENGTHS = ("500", "2000")
RULES = ("early", "delayed", "full")


def _read_probes(folder, cfg, train):
    """Привязать независимый пересчёт к закреплённым до финала весам и показам."""
    number = cfg["round"]
    prefix = f"picks-{number:03}"
    geometry = folder / "Карты отбора.json"
    check(digest(geometry) == cfg["probeGeometry"], "Изменились карты отбора")
    check_design(cfg, read_json(geometry))
    models = {f"{g}-seed{s}" for g, s in product(GROUPS, cfg["trainingSeeds"])}
    check(set(cfg["trainMs"]) == models and len(train) == len(models)
          and {x["model"] for x in train} == models, "Неполная таблица обучения")
    for x in train:
        m = x["model"]
        check(m == f"{m[0]}-seed{x['seed']}" and cfg["trainMs"][m] == x["trainMs"]
              and math.isfinite(x["trainMs"]) and x["trainMs"] > 0 and x["steps"] == 81920
              and cfg["weights"][m + ".gz"] == x["checkpointSha256"], "Другое обучение или веса")
    if number <= 26:
        pin = read_json(folder.parent / (prefix + ".json"))
        path = folder / "Короткий отбор.json"
        data = read_json(path)
        check(pin == {k: cfg[k] for k in ("round", "designSha256", "probeGeometry",
                                          "probeReport", "probeDecisions", "weights")}
              and digest(path) == cfg["probeReport"] and data["design"] == cfg["designSha256"]
              and data["decisions"] == cfg["probeDecisions"] and set(data["packets"]) == models,
              "Отбор расходится с опубликованными решениями")
        for m, runs in data["packets"].items():
            check(set(runs) == set(LENGTHS), "Нет пары показов")
            for key, packet in runs.items():
                score = validate_packet(cfg, m, int(key), packet)
                check(score == pin["probeDecisions"]["scores"][key][m], "Подменён счёт отбора")
            first = {(r["mapSeed"], r["start"]): r for r in runs["500"]["cases"]}
            for r in runs["2000"]["cases"]:
                short = first[r["mapSeed"], r["start"]]
                check(short["windows"][0] == r["windows"][0] and short["first128"] == r["first128"],
                      "Не совпали наблюдаемые счётчики начала показа")
        return

    from stage_selection import schedules, validate_direct
    from stage_training import check_public_training, validate_stages
    check(cfg["stages"] == list(map(int, STAGES)), "Другие ступени")
    reports = validate_stages(cfg, folder, local=False)
    check_public_training(cfg, reports, train)
    for key in STAGES:
        pin = read_json(folder.parent / f"{prefix}-{key}.json")
        path = folder / f"stages/{key}/screen/selection.json"
        packets = read_json(path)
        check(pin == cfg["stageScreens"][key] and pin["stage"] == int(key)
              and pin["design"] == cfg["designSha256"] and pin["results"] == cfg["stageResults"][key]
              and pin["evidence"] == digest(path) and set(packets) == models,
              "Изменена регистрация ступени")
        view = dict(cfg, steps=int(key), weights=pin["results"]["weights"])
        check(pin["scores"] == {m: validate_packet(view, m, 500, v) for m, v in packets.items()}
              and pin["wallMs"] == {m: v["wallMs"] for m, v in packets.items()}, "Подменены показы ступени")
    # Учёт времени включает прямой запуск полного варианта и стоимость проверок.
    direct = validate_direct(cfg, folder, local=False)
    check(schedules(cfg, reports, direct) == cfg["schedules"], "Не воспроизвелись затраты расписаний")


def _read(number, docs):
    check(number in (25, 26, 27, 28), "Допустимы только раунды 025–028")
    folder = Path(docs) / f"review-{number:03}"
    status = read_json(folder / "status.json")
    cfg = read_json(folder / "registration.json")
    design = folder / "design.json"
    runs = folder / "Заезды.csv"
    verification = folder / "verification.json"
    check(status["phase"] == "completed" and cfg["round"] == number
          and digest(folder / "registration.json") == status["registration"]
          and digest(design) == cfg["designSha256"] and all(cfg[k] == v for k, v in read_json(design).items())
          and digest(verification) == status["verification"] and digest(runs) == read_json(verification)["cases.csv"],
          "Не подтверждены регистрация или таблица заездов")
    check(cfg["modes"] == ["normalized:1.8", "uniform"] and cfg["steps"] == 81920
          and evaluation_targets(cfg) == (3 if number % 2 else 1), "Другой режим или число целей")
    _read_probes(folder, cfg, read_json(folder / "Обучение.json"))
    return cfg, read_cases(runs, cfg)


def _selections(cfg):
    """Итоговые заезды сюда не передаются. Связки разрешает номер или буква."""
    seeds = cfg["trainingSeeds"]
    if cfg["round"] <= 26:
        probes = cfg["probeDecisions"]
        choices = probes["chosen"]
        check(set(choices) == set(probes["scores"]) == set(LENGTHS), "Нет двух правил")
        for key in LENGTHS:
            scores = probes["scores"][key]
            best = {g: min(seeds, key=lambda s: (-scores[f"{g}-seed{s}"], s)) for g in GROUPS}
            check(best == choices[key], "Победитель не совпал с закреплённым выбором")
        return {k: [(g, choices[k][g]) for g in GROUPS] for k in LENGTHS}, {}

    selected = {k: [] for k in RULES}
    ranks = {}
    for s in seeds:
        name = str(s)
        values = {t: {g: cfg["stageScreens"][t]["scores"][f"{g}-seed{s}"] for g in GROUPS} for t in STAGES}
        orders = {t: sorted(GROUPS, key=lambda g: (-v[g], g)) for t, v in values.items()}
        quarter, half, end = orders.values()
        retained = quarter[:2]
        early = next(g for g in half if g in retained)
        winners = dict(early=early, delayed=half[0], full=end[0])
        registered = [cfg["stageScreens"][t]["choices"][name] for t in STAGES]
        check(registered == [dict(retained=retained), dict(early=early, delayed=half[0]), dict(full=end[0])]
              and cfg["schedules"][name]["choices"] == winners, "Не воспроизвёлся выбор внутри блока")
        for k, g in winners.items():
            selected[k].append((g, s))
        transitions = {}
        for x, y in combinations(STAGES, 2):
            a, b = values[x], values[y]
            reversals = sum((a[g] - a[h]) * (b[g] - b[h]) < 0 for g, h in combinations(GROUPS, 2))
            transitions[x + "-" + y] = dict(leaderChanged=orders[x][0] != orders[y][0],
                                             orderChanged=orders[x] != orders[y], strictReversals=reversals)
        ranks[name] = dict(order=orders, scores=values, changes=transitions, retained=retained,
                           fullEliminated=end[0] not in retained)
    return selected, ranks


def _metrics(table, models):
    rows = [r for m in models for r in table[m]]
    hard = [r for r in rows if r["family"]]
    count = len(hard)
    goals = sum(r["captures"] for r in hard)
    total = sum(r["captures"] for r in rows)
    late = sum(r["tailCaptures"] >= 2 for r in hard)
    active = sum(sum(x > 0 for x in r["bins"]) for r in hard)
    return dict(count=count, goals=goals, mean=goals / count, allCount=len(rows), allGoals=total,
                allMean=total / len(rows), late=late, lateRate=late / count, active=active,
                activeRate=active / (40 * count),
                families=[mean(r["captures"] for r in rows if r["family"] == f) for f in range(3)])


def _compare(base, chosen):
    # При равенстве разностей должны сохраниться все карты, давшие один экстремум.
    def difference(field, count="count", scale=1):
        x, y = base[count], chosen[count]
        return (chosen[field] * x - base[field] * y) / (scale * x * y)

    def ratio(field, count):
        return chosen[field] * base[count] / (base[field] * chosen[count]) if base[field] else None

    return dict(gain=difference("goals"), allGain=difference("allGoals", "allCount"),
                ratio=ratio("goals", "count"), allRatio=ratio("allGoals", "allCount"),
                lateRate=chosen["lateRate"], activeRate=chosen["activeRate"],
                lateGain=difference("late"), activeGain=difference("active", scale=40))


def _guard(base, chosen):
    # Точные пороги включают равенство. Число заездов при отборе различается в шесть раз.
    x, y = base["count"], chosen["count"]
    return dict(late=20 * (y * base["late"] - x * chosen["late"]) <= x * y,
                active=20 * (y * base["active"] - x * chosen["active"]) <= 40 * x * y)


def _retention(table, left, right, ratios, limit):
    a, b = _metrics(table, left), _metrics(table, right)
    control = _metrics(table, [("uniform", 0)])
    check([s for g, s in left] == [s for g, s in right] and len(left) == len(ratios) == 6,
          "Сравнение требует шести пар")
    def hard(model):
        return sum(r["captures"] for r in table[model] if r["family"])
    pairs = [(hard(i), hard(j)) for i, j in zip(left, right, strict=True)]
    kept = sum(x > 0 and 10 * y >= 9 * x for x, y in pairs)
    thresholds = dict(hard=10 * b["goals"] >= 9 * a["goals"], all=10 * b["allGoals"] >= 9 * a["allGoals"],
                      preserved=kept >= 4, time=median(ratios) <= limit,
                      uniform=all(x > y for x, y in zip(b["families"], control["families"], strict=True)),
                      **_guard(a, b))
    return dict(**_compare(a, b), preservedSeeds=kept, pairedTimeRatios=ratios, medianTimeRatio=median(ratios),
                thresholds=thresholds, criterionMet=all(thresholds.values()))


def _short(table, seeds, selected):
    baseline = _metrics(table, product(GROUPS, seeds))
    result = {}
    for key, winners in selected.items():
        b = _metrics(table, winners)
        wins = []
        for g, s in winners:
            a = _metrics(table, [(g, t) for t in seeds])
            if 6 * _metrics(table, [(g, s)])["goals"] > a["goals"]:
                wins.append(g)
        thresholds = dict(score=60 * b["goals"] >= 11 * baseline["goals"] > 0, wins=len(wins) >= 3,
                          **_guard(baseline, b))
        result[key] = dict(**_compare(baseline, b), wins=len(wins), winningGroups=wins,
                           thresholds=thresholds, criterionMet=all(thresholds.values()))
    return result


def _protocol(table, cfg, selected):
    seeds = cfg["trainingSeeds"]
    if "full" not in selected:
        times = cfg["trainMs"]
        ratios = [times[f"B-seed{s}"] / times[f"A-seed{s}"] for s in seeds]
        result = _short(table, seeds, selected)
        result["BvsA"] = _retention(table, [("A", s) for s in seeds], [("B", s) for s in seeds], ratios, .80)
        return result
    result = {}
    for key in ("early", "delayed"):
        blocks = [cfg["schedules"][str(s)] for s in seeds]
        ratios = [b[key]["wallMs"] / b["full"]["wallMs"] for b in blocks]
        result[key] = _retention(table, selected["full"], selected[key], ratios, .75)
    return result


def _contrast(table, selected):
    """Прямые разности на одних картах. Общие сети дают нулевой вклад в разность."""
    pairs = [LENGTHS] if "500" in selected else list(combinations(RULES, 2))
    metrics = {k: _metrics(table, v) for k, v in selected.items()}
    return {i + "-" + j: _compare(metrics[j], metrics[i])["gain"] for i, j in pairs}


def _ranges(exclusions):
    def extrema(values):
        finite = [x for x in values.values() if x is not None]
        if not finite:
            return None
        low, high = min(finite), max(finite)
        return dict(min=low, max=high, minMaps=[m for m, x in values.items() if x == low],
                    maxMaps=[m for m, x in values.items() if x == high], defined=len(finite))

    sample = next(iter(exclusions.values()))
    ranges = {}
    for key, metric in sample["rules"].items():
        series = {m: e["rules"][key] for m, e in exclusions.items()}
        failed = [m for m, r in series.items() if not r["criterionMet"]]
        ranges[key] = dict(passed=len(series) - len(failed), failedMaps=failed)
        for field in ("gain", "ratio", "allGain", "allRatio", "lateRate", "activeRate",
                      "lateGain", "activeGain", "wins", "preservedSeeds"):
            if field in metric:
                ranges[key][field] = extrema({m: r[field] for m, r in series.items()})
    for pair in sample["contrasts"]:
        values = {m: e["contrasts"][pair] for m, e in exclusions.items()}
        ranges[pair] = dict(**extrema(values), positiveMaps=[m for m, x in values.items() if x > 0],
                            negativeMaps=[m for m, x in values.items() if x < 0])
    return ranges


def _shift(cfg, table, key, selected):
    """Описательная разница приростов в целях на 1 000 ходов.

    На ступенях меняются и веса. Вклад смены карт, стартов и обучения по отдельности
    не идентифицируется. Ранний выбор сравнивается со всей четвёркой на половине.
    """
    staged = key in RULES
    if staged:
        step = "81920" if key == "full" else "40960"
        scores = cfg["stageScreens"][step]["scores"]
        length = 500
    else:
        step = "81920"
        scores = cfg["probeDecisions"]["scores"][key]
        length = int(key)
    units = {}
    for g, s in selected:
        pool = [(h, s) for h in GROUPS] if staged else [(g, t) for t in cfg["trainingSeeds"]]
        def prefix(model):
            return mean(sum(r["bins"][:length // 500]) for r in table[model] if r["family"])
        def score(model):
            return scores[f"{model[0]}-seed{model[1]}"]
        # У обоих способов по 12 000 ходов на кандидата. Состав карт различается.
        probe = (score((g, s)) - mean(map(score, pool))) / 12
        fresh = (prefix((g, s)) - mean(map(prefix, pool))) * 1000 / length
        means = [_metrics(table, [model])["mean"] for model in pool]
        chosen = means[pool.index((g, s))]
        gain = chosen - mean(means)
        units[str(s) if staged else g] = dict(group=g, seed=s, probeGain=probe, freshPrefixGain=fresh,
                                             finalGain=gain / 20, gain=gain, highest=chosen == max(means),
                                             rank=1 + sum(v > chosen for v in means))
    averages = {k: mean(v[k] for v in units.values()) for k in ("probeGain", "freshPrefixGain", "finalGain")}
    return dict(trainingStep=int(step), prefix=length, units=units, **averages,
                probeMinusFreshPrefix=averages["probeGain"] - averages["freshPrefixGain"],
                probeMinusFinal=averages["probeGain"] - averages["finalGain"],
                highest=sum(v["highest"] for v in units.values()))


def _diagnostics(table, cfg, selected, ranks):
    seeds = cfg["trainingSeeds"]
    models = list(product(GROUPS, seeds))
    fixed = [("A", s) for s in seeds]
    metrics = {k: _metrics(table, v) for k, v in selected.items()}
    metrics.update(all24=_metrics(table, models), A=_metrics(table, fixed),
                   uniform=_metrics(table, [("uniform", 0)]))
    counts = {k: {g: sum(h == g for h, s in picks) for g in GROUPS} for k, picks in selected.items()}
    overlap = {}
    competitors = {**selected, "A": fixed} if ranks else selected
    for i, j in combinations(competitors, 2):
        common = set(competitors[i]) & set(competitors[j])
        overlap[i + "-" + j] = dict(models=sorted(f"{g}-seed{s}" for g, s in common),
                                    matches=len(common), sharedRuns=36 * len(common), hardSharedRuns=24 * len(common))
    extra = dict(metrics=metrics, selectedByGroup=counts, overlap=overlap, contrasts=_contrast(table, selected),
                 shift={k: _shift(cfg, table, k, v) for k, v in selected.items()},
                 uniqueSelectedRuns=36 * len(set().union(*selected.values())))
    if ranks:
        changes = {pair: {field: sum(v["changes"][pair][field] for v in ranks.values())
                          for field in ("leaderChanged", "orderChanged", "strictReversals")}
                   for pair in next(iter(ranks.values()))["changes"]}
        extra.update(stageRanks=ranks, changes=changes, fullEliminated=sum(v["fullEliminated"] for v in ranks.values()),
                     retainedByGroup={g: sum(g in v["retained"] for v in ranks.values()) for g in GROUPS},
                     versusFixedA={k: _compare(metrics["A"], metrics[k]) for k in selected})
    else:
        extra.update(selectedBySeed={k: {str(s): sum(t == s for g, t in v) for s in seeds}
                                     for k, v in selected.items()},
                     sharedProbePrefixes=24 * 2 * 3, sharedProbeSteps=24 * 2 * 3 * 500,
                     excludingGroup={g: _contrast(table, {k: [m for m in v if m[0] != g]
                                                          for k, v in selected.items()}) for g in GROUPS},
                     minAHard=min(_metrics(table, [m])["mean"] for m in fixed))
    return extra


def evaluate(cfg, rows):
    """Расчёт на уже проверенных строках. В исключениях удаляется только итоговая карта."""
    seeds = cfg["trainingSeeds"]
    maps = [m for f, m in cfg["maps"] if f]
    check(cfg["round"] in (25, 26, 27, 28) and cfg["groups"] == list(GROUPS) and len(set(seeds)) == len(seeds) == 6
          and len(set(m for f, m in cfg["maps"])) == len(cfg["maps"]) == 12
          and [f for f, m in cfg["maps"]] == [0] * 4 + [1] * 4 + [2] * 4
          and len(set(cfg["starts"])) == len(cfg["starts"]) == 3,
          "Нужны шесть блоков и по четыре карты каждого семейства")
    selected, ranks = _selections(cfg)
    table = {m: [] for m in [*product(GROUPS, seeds), ("uniform", 0)]}
    for r in rows:
        model = (r["arm"].split("/")[0], r["trainSeed"])
        check(model in table, "В таблицу попало дополнительное представление заезда")
        table[model].append(r)
    sample = {(f, m, j) for f, m in cfg["maps"] for j in cfg["starts"]}
    check(all(len(v) == 36 and {(r["family"], r["mapSeed"], r["start"]) for r in v} == sample
              for v in table.values()), "Несопоставимые карты, старты или дубли заездов")
    exclusions = {}
    for m in maps:
        rest = {k: [r for r in v if r["mapSeed"] != m] for k, v in table.items()}
        exclusions[str(m)] = dict(rules=_protocol(rest, cfg, selected), contrasts=_contrast(rest, selected))
    return dict(round=cfg["round"], runs=len(rows), unit="seed" if ranks else "group",
                choices={k: [dict(group=g, seed=s) for g, s in v] for k, v in selected.items()},
                protocol=_protocol(table, cfg, selected), diagnostics=_diagnostics(table, cfg, selected, ranks),
                excludingMap=exclusions, ranges=_ranges(exclusions))


def analyze(number, docs=DOCS):
    return evaluate(*_read(number, docs))


def _joint(a, b, x, y):
    seeds = a["trainingSeeds"]
    check(all(a[k] == b[k] for k in ("trainingSeeds", "maps", "starts", "probe", "policySeed")),
          "Для двух задач нужны общие блоки и карты")
    def costs(group):
        return [a["trainMs"][f"A-seed{s}"] + b["trainMs"][f"{group}-seed{s}"] for s in seeds]
    default, alternative = costs("A"), costs("B")
    ratios = [v / u for u, v in zip(default, alternative, strict=True)]
    metrics = x["diagnostics"]["metrics"]
    families = zip(metrics["A"]["families"], metrics["uniform"]["families"], strict=True)
    thresholds = dict(single=y["protocol"]["BvsA"]["criterionMet"], triplePositive=x["diagnostics"]["minAHard"] > 0,
                      tripleUniform=all(i > j for i, j in families),
                      time=median(ratios) <= .90)
    return dict(pairedCost=ratios, medianCost=median(ratios), referenceMs=sum(default), alternativeMs=sum(alternative),
                sumRatio=sum(alternative) / sum(default), thresholds=thresholds, criterionMet=all(thresholds.values()),
                transfers={k: all(r["protocol"][k]["criterionMet"] for r in (x, y)) for k in LENGTHS},
                largerGain500=all(r["diagnostics"]["contrasts"]["500-2000"] > 0 for r in (x, y)))


def report(numbers=(25, 26), docs=DOCS):
    rounds, settings = {}, {}
    for n in numbers:
        check(n not in settings, "Раунд повторён")
        cfg, rows = _read(n, docs)
        settings[n] = cfg
        rounds[f"{n:03}"] = evaluate(cfg, rows)
    joint = None
    if {25, 26} <= settings.keys():
        joint = _joint(settings[25], settings[26], rounds["025"], rounds["026"])
    return dict(rounds=rounds, joint=joint)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("numbers", nargs="*", type=int, help="Номера завершённых раундов, по умолчанию 25 26")
    print(json.dumps(report(parser.parse_args().numbers or (25, 26)), ensure_ascii=False, allow_nan=False, indent=2))
