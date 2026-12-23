"""Выбор размера сети и пакета до обучения следующей пары задач.

python -B tools/blame-series/profile_transfer.py --through 26
Читаются только полные пары до указанного раунда. Доли и их разности в единицах.
В каждой паре одни и те же шесть номеров. Выдаём по одному профилю на задачу
целиком. Наблюдавшиеся ранее результаты не становятся проспективным опытом
от того, что программа читает их по порядку.
"""
import argparse
from itertools import product
import json
import math
from pathlib import Path
from statistics import mean, median
import sys

from audit_transfer import read_cases
from scientist_review import digest, read_json
from transfer_round import DOCS, check, evaluation_targets


PAIRS = ((19, 20), (25, 26), (27, 28))
TASKS = ("three", "one")
PROFILES = {"A": (64, 64, 32), "B": (40, 64, 32), "C": (64, 64, 16), "D": (40, 64, 16)}
FIXED = {"fixedA": dict.fromkeys(TASKS, "A"), "fixedD": dict.fromkeys(TASKS, "D")}


def canonical(profiles):
    """Буква из другого раунда сама по себе не задаёт профиль."""
    names = {}
    for label, p in profiles.items():
        check(set(p) == {"HiddenLayers", "BatchSize"}, "Помимо формы и пакета меняются другие свойства")
        key = (*p["HiddenLayers"], p["BatchSize"])
        match = [g for g, settings in PROFILES.items() if key == settings]
        check(match and match[0] not in names, "Неизвестный или повторный профиль")
        names[match[0]] = label
    check(names.keys() == PROFILES.keys(), "Нужны все четыре профиля")
    return names


def _training(cfg, folder):
    """Для выбора до запуска стоимость — trainMs одного непрерывного обучения."""
    rows = read_json(folder / "Обучение.json")
    expected = {f"{g}-seed{s}" for g, s in product(cfg["groups"], cfg["trainingSeeds"])}
    check(len(expected) == len(rows) == 24 and expected == set(cfg["trainMs"]) == {r["model"] for r in rows}
          and set(cfg["weights"]) == {m + ".gz" for m in expected}, "Не хватает сведений об обучении")
    for r in rows:
        name = r["model"]
        g, suffix = name.rsplit("-seed", 1)
        p = cfg["profiles"][g]
        u, v = p["HiddenLayers"]
        check(r["seed"] == int(suffix) and r["samplingSeed"] == cfg["samplingSeeds"][suffix]
              and r["steps"] == 81920 and r["totalUpdates"] == 20224 and r["totalEpisodes"] == 80
              and r["replayDrawsPerStep"] == 32 and r["extraReplayDraws"] == 81920 * 32 - 20224 * p["BatchSize"]
              and r["parameterCount"] == 39 * u + (u + 6) * v + 5
              and r["checkpointSha256"] == cfg["weights"][name + ".gz"]
              and 0 < r["trainMs"] == cfg["trainMs"][name] and math.isfinite(r["trainMs"]),
              "Условия обучения расходятся с регистрацией")
    if "stages" not in cfg:
        return cfg["trainMs"]
    from stage_selection import validate_direct
    from stage_training import check_public_training, validate_stages
    reports = validate_stages(cfg, folder, local=False)
    check_public_training(cfg, reports, rows)
    direct = validate_direct(cfg, folder, local=False)
    check(direct["weights"] == cfg["weights"], "Прямое обучение дало другие веса")
    return {m: direct["models"][m]["summary"]["trainMs"] for m in expected}


def _counts(rows, seeds):
    hard = [r for r in rows if r["family"]]
    check(len(rows) == 216 and len(hard) == 144, "Неполная проверка профиля")
    totals = [sum(r["captures"] for r in hard if r["trainSeed"] == s) for s in seeds]
    return dict(allGoals=sum(r["captures"] for r in rows), hardGoals=sum(totals), hardBySeed=totals,
                late=sum(r["tailCaptures"] >= 2 for r in hard),
                active=sum(sum(v > 0 for v in r["bins"]) for r in hard),
                families=[mean(r["captures"] for r in rows if r["family"] == f) for f in range(3)])


def _relative(a, b, uniform):
    check(a["allGoals"] > 0 and a["hardGoals"] > 0, "Контроль должен иметь положительный счёт")
    paired = sum(i > 0 and 10 * j >= 9 * i for i, j in zip(a["hardBySeed"], b["hardBySeed"], strict=True))
    limits = dict(all=10 * b["allGoals"] >= 9 * a["allGoals"], hard=10 * b["hardGoals"] >= 9 * a["hardGoals"],
                  late=20 * (a["late"] - b["late"]) <= 144, active=20 * (a["active"] - b["active"]) <= 5760,
                  preserved=paired >= 4, uniform=all(x > y for x, y in zip(b["families"], uniform, strict=True)))
    def time_ratio(key):
        return median(v / u for u, v in zip(a[key], b[key], strict=True))
    return dict(allMean=b["allGoals"] / 216, hardMean=b["hardGoals"] / 144,
                lateRate=b["late"] / 144, activeRate=b["active"] / 5760,
                allRatio=b["allGoals"] / a["allGoals"], hardRatio=b["hardGoals"] / a["hardGoals"],
                lateGain=(b["late"] - a["late"]) / 144, activeGain=(b["active"] - a["active"]) / 5760,
                preservedSeeds=paired, thresholds=limits, accepted=all(limits.values()),
                timeRatio=time_ratio("trainMs"), registeredTimeRatio=time_ratio("registeredMs"))


def read_task(number, docs=DOCS):
    check(number in {n for pair in PAIRS for n in pair}, "Другой опыт не входит в эту серию")
    folder = Path(docs) / f"review-{number:03}"
    status = read_json(folder / "status.json")
    cfg = read_json(folder / "registration.json")
    design = folder / "design.json"
    verification = folder / "verification.json"
    runs = folder / "Заезды.csv"
    check(status["phase"] == "completed" and cfg["round"] == number and cfg["format"] == "transfer-v1"
          and digest(folder / "registration.json") == status["registration"]
          and digest(design) == cfg["designSha256"] and all(cfg[k] == v for k, v in read_json(design).items())
          and digest(verification) == status["verification"] and digest(runs) == read_json(verification)["cases.csv"],
          "Не подтверждены регистрация или таблица заездов")
    names = canonical(cfg["profiles"])
    seeds = sorted(cfg["trainingSeeds"])
    targets = 3 if number % 2 else 1
    defaults = dict(EpsilonDecaySteps=65536, WarmupSteps=1028, TrainEvery=4, TargetUpdateInterval=250)
    check(dict(defaults, TargetCount=targets) == {"TargetCount": 3, **cfg["defaults"]}
          and evaluation_targets(cfg) == targets and cfg["steps"] == 81920 and cfg["replayDrawsPerStep"] == 32
          and len(seeds) == len(set(seeds)) == len(set(cfg["samplingSeeds"].values())) == 6
          and len(cfg["groups"]) == 4 and set(names.values()) == set(cfg["groups"])
          and "normalized:1.8" in cfg["modes"] and "uniform" in cfg["modes"]
          and ("stages" in cfg) == (number >= 27)
          and len(set(cfg["starts"])) == 3 and sorted(f for f, m in cfg["maps"]) == [0] * 4 + [1] * 4 + [2] * 4,
          "Другая задача, политика, размер выборки или бюджет")
    times = _training(cfg, folder)
    rows = read_cases(runs, cfg)
    uniform = [mean(r["captures"] for r in rows if r["arm"] == "uniform" and r["family"] == f)
               for f in range(3)]
    profiles = {}
    for g, label in names.items():
        stats = _counts([r for r in rows if r["arm"] == label + "/normalized:1.8"], seeds)
        keys = [f"{label}-seed{s}" for s in seeds]
        profiles[g] = dict(stats, label=label, trainMs=[times[m] for m in keys],
                           registeredMs=[cfg["trainMs"][m] for m in keys])
    for stats in profiles.values():
        stats.update(_relative(profiles["A"], stats, uniform))
    # Одна переменная за раз, с отдельным знаменателем для каждой пары.
    contrasts = {x + "/" + y: _relative(profiles[y], profiles[x], uniform)
                 for x, y in ("BA", "DC", "CA", "DB")}
    return dict(round=number, targets=targets, seeds=seeds, sampling=[cfg["samplingSeeds"][str(s)] for s in seeds],
                maps=[m for f, m in cfg["maps"]], starts=cfg["starts"], baseProfile=cfg["baseProfile"],
                directControl="stages" in cfg, uniform=uniform, profiles=profiles, contrasts=contrasts)


def _cost(pair, plan, key="trainMs"):
    """Парный знаменатель состоит из двух обучений A при том же номере."""
    def total(assignment):
        parts = [pair[t]["profiles"][assignment[t]][key] for t in TASKS]
        return [sum(x) for x in zip(*parts, strict=True)]
    reference, selected = total(FIXED["fixedA"]), total(plan)
    ratios = [v / u for u, v in zip(reference, selected, strict=True)]
    return dict(paired=ratios, median=median(ratios), referenceMs=sum(reference), selectedMs=sum(selected))


def _assess(pair, plan):
    profiles = [pair[t]["profiles"][plan[t]] for t in TASKS]
    cost = _cost(pair, plan)
    passed = all(p["accepted"] for p in profiles)
    return dict(plan=plan, cost=cost, registeredCost=_cost(pair, plan, "registeredMs"),
                minAllRatio=min(p["allRatio"] for p in profiles), minHardRatio=min(p["hardRatio"] for p in profiles),
                minLateGain=min(p["lateGain"] for p in profiles), minActiveGain=min(p["activeGain"] for p in profiles),
                violations={t: [k for k, ok in p["thresholds"].items() if not ok]
                            for t, p in zip(TASKS, profiles, strict=True)},
                accepted=passed, fasterAndAccepted=passed and cost["median"] < 1)


def _best(candidates, objective):
    """Сначала значение критерия. При полном равенстве — каноническая буква."""
    return min(candidates, key=lambda g: (objective(g), g))


def recommend(history):
    """Каждый предыдущий набор имеет одинаковый вес. Данные нового сюда не передаются."""
    if not history:
        return {}
    plans = {}
    for t in TASKS:
        past = [pair[t]["profiles"] for pair in history]
        for rule, field in (("bestAll", "allRatio"), ("bestHard", "hardRatio"), ("bestLate", "lateGain")):
            winner = _best(PROFILES, lambda g: -mean(p[g][field] for p in past))
            plans.setdefault(rule, {})[t] = winner
        # Ужесточаем допуски, сохраняя один и тот же критерий выбора по времени.
        for rule, keys in (("fastScores", ("all", "hard")), ("fastLate", ("all", "hard", "late")),
                           ("guarded", ("all", "hard", "late", "active", "preserved", "uniform"))):
            eligible = [g for g in PROFILES if all(p[g]["thresholds"][k] for p in past for k in keys)]
            check(eligible, "Нет допустимого профиля на прошлых данных")
            plans.setdefault(rule, {})[t] = _best(eligible, lambda g: mean(p[g]["timeRatio"] for p in past))
    common = [g for g in PROFILES if all(pair[t]["profiles"][g]["accepted"] for pair in history for t in TASKS)]
    check(common, "Нет общего допустимого профиля")
    winner = _best(common, lambda g: mean(_cost(pair, dict.fromkeys(TASKS, g))["median"] for pair in history))
    plans["common"] = dict.fromkeys(TASKS, winner)
    return plans


def _retrospective(pair):
    """Минимум времени среди 16 назначений на уже известной паре. Только ориентир."""
    passing = []
    for a, b in product(PROFILES, repeat=2):
        plan = dict(three=a, one=b)
        if all(pair[t]["profiles"][plan[t]]["accepted"] for t in TASKS):
            passing.append((_cost(pair, plan)["median"], a, b))
    check(passing, "Нет допустимой пары даже после просмотра")
    _, a, b = min(passing)
    return dict(passing=len(passing), cheapest=_assess(pair, dict(three=a, one=b)))


def _validate_pair(pair, history):
    a, b = pair.values()
    check(a["targets"] == 3 and b["targets"] == 1 and a["seeds"] == b["seeds"]
          and a["sampling"] == b["sampling"] and a["baseProfile"] == b["baseProfile"],
          "Не совпали парные номера, потоки или базовые настройки")
    for previous in history:
        check(previous["three"]["baseProfile"] == a["baseProfile"], "Изменился исходный профиль")
        for field in ("seeds", "sampling", "maps", "starts"):
            old = {n for x in previous.values() for n in x[field]}
            check(old.isdisjoint(n for x in pair.values() for n in x[field]),
                  "Наборы имеют общие условия по полю " + field)


def _summary(sets):
    """И у постоянных способов исключён первый набор, для которого ещё нет прогноза."""
    held = [s["evaluated"] for s in sets.values() if s["previousSets"]]
    if not held:
        return {}
    summary = {}
    for rule in held[0]:
        values = [s[rule] for s in held]
        summary[rule] = dict(tested=len(values), passed=sum(v["accepted"] for v in values),
                             fasterAndPassed=sum(v["fasterAndAccepted"] for v in values),
                             meanTimeRatio=mean(v["cost"]["median"] for v in values),
                             minAllRatio=min(v["minAllRatio"] for v in values),
                             minHardRatio=min(v["minHardRatio"] for v in values),
                             minLateGain=min(v["minLateGain"] for v in values),
                             minActiveGain=min(v["minActiveGain"] for v in values))
    return summary


def report(through=26, docs=DOCS):
    """Рекомендации фиксируются перед чтением обеих задач следующего набора."""
    check(through in {end for _, end in PAIRS}, "Укажите последний раунд целой пары")
    history, sets = [], {}
    for left, right in PAIRS:
        if right > through:
            break
        forecasts = recommend(history)
        pair = {t: read_task(n, docs) for t, n in zip(TASKS, (left, right), strict=True)}
        _validate_pair(pair, history)
        choices = {**FIXED, **forecasts}
        evaluated = {rule: _assess(pair, plan) for rule, plan in choices.items()}
        key = f"{left:03}-{right:03}"
        sets[key] = dict(previousSets=list(sets), tasks=pair, forecasts=forecasts, evaluated=evaluated,
                         retrospective=_retrospective(pair))
        history.append(pair)
    definitions = {g: dict(HiddenLayers=[u, v], BatchSize=batch) for g, (u, v, batch) in PROFILES.items()}
    return dict(through=through, profiles=definitions, sets=sets, nextForecasts=recommend(history),
                forward=_summary(sets), distinctSeeds=len(history) * 6, forecastSets=len(history) - 1,
                notes=[
                    "Общий набор из шести номеров для двух плотностей целей. Одна рекомендация на задачу.",
                    "У первого набора есть только постоянные способы и ретроспективный ориентир.",
                    "bestAll, bestHard и bestLate максимизируют среднюю долю счёта к A или разность поздних долей.",
                    "fastScores требует 90 % общего и сложного счёта в каждом прошлом наборе той же плотности.",
                    "fastLate дополнительно ограничивает потерю поздних успехов пятью процентными пунктами.",
                    "guarded требует также не потерять более 5 п.п. непустых окон, сохранить 90 % сложного счёта "
                    "в четырёх из шести пар и опередить равномерный выбор в каждом семействе.",
                    "common требует тех же допусков для обеих плотностей и выбирает единый профиль для двух обучений.",
                    "Из допустимых профилей берём самый быстрый по среднему за наборы. "
                    "В каждом наборе считаем медиану шести парных отношений времени к A.",
                    "Для пары берётся медиана отношений сумм двух обучений. Ничья решается в порядке A, B, C, D.",
                    "Время относится к непрерывному обучению. registeredCost отдельно учитывает суммы ступеней.",
                    "accepted отражает качество. fasterAndAccepted дополнительно требует меньшего времени двух задач.",
                    "Оценка ретроспективная. Наборы для проверки малочисленны, история рекомендаций пересекается.",
                ])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--through", type=int, choices=[20, 26, 28], default=26)
    parser.add_argument("--docs", type=Path, default=DOCS, help="Каталог docs/blame-series")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(report(args.through, args.docs), ensure_ascii=False, indent=2, allow_nan=False))
