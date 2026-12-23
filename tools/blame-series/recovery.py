"""Первая общая пауза в сборе целей. Замороженные сети, раунды 029 и 030."""
from fractions import Fraction
from itertools import product
from re import fullmatch
from statistics import mean

from transfer_round import check, evaluation_targets, paired_interval, validate_case, validate_hot


PAUSE, CUTOFF, HORIZON = 1000, 10000, 20000
CONTROL, ADAPTIVE, HOT = "normalized:1.8", "adaptive:1.8", "normalized:6"
FIELDS = ("recoveryPause", "pauseStep", "recoveryStep", "prefixSha256", "actionRepeat")
HOT_FIELDS = ("hotSteps", "hotSwitches", "hotCaptures")


def recovery_fields(case):
    """Единый набор полей JSON и CSV. Ноль означает, что событие не наступило."""
    check(all(k in case for k in FIELDS), "Нет полей наблюдения за паузой")
    return {k: case[k] for k in FIELDS}


def read_recovery(row):
    """Восстановить целые числа из CSV до парной сверки."""
    for k, value in recovery_fields(row).items():
        if k != "prefixSha256":
            check(isinstance(value, str) and fullmatch(r"0|[1-9][0-9]*", value), "Неверное поле " + k)
            row[k] = int(value)
    return row


def _hash(value):
    return isinstance(value, str) and fullmatch("[0-9a-f]{64}", value) is not None and value != "0" * 64


def _check_windows(row, bins, targets):
    """Проверить совместимость первой паузы и следующего захвата с суммами окон."""
    tau, recovery = row["pauseStep"], row["recoveryStep"]
    # До первого пропуска интервал между захватами не больше PAUSE. Нужна
    # наиболее поздняя возможная позиция последнего захвата в каждом окне.
    before = tau - PAUSE if tau else HORIZON
    latest = 0
    parts = [(1, 128, row["first128"]), (129, 500, bins[0] - row["first128"])]
    parts.extend((500 * i + 1, 500 * i + 500, n) for i, n in enumerate(bins[1:], 1))
    for start, end, number in parts:
        if start <= before:
            end = min(end, before)
            check(0 <= number <= (end - start + 1) * targets, "Невозможный счёт до паузы")
            if number:
                check(start <= latest + PAUSE, "Пропущена более ранняя пауза")
                latest = min(end, latest + PAUSE) if number == 1 else end
        elif not recovery or end < recovery:
            check(number == 0, "Захваты во время паузы или до первого восстановления")
        elif start <= recovery:
            check(1 <= number <= (end - recovery + 1) * targets, "Окно не подтверждает восстановление")
    check(latest == before if tau else HORIZON - latest < PAUSE, "Окна противоречат началу паузы")


def _check_hot(row, cfg, active, bins):
    counters = {k: row.get(k, 0) for k in HOT_FIELDS}
    check(not active or all(k in row for k in HOT_FIELDS), "Нет счётчиков смены температуры")
    validate_hot(dict(counters, captures=row["captures"]), cfg, active)
    if not active:
        return
    tau, recovery = row["pauseStep"], row["recoveryStep"]
    duration, switches, captures = (counters[k] for k in HOT_FIELDS)
    if tau in (0, HORIZON):
        check(switches == 0, "Переключение без хода после паузы")
    elif not recovery:
        check((switches, duration, captures) == (1, HORIZON - tau, 0), "Нарушена незавершённая пауза")
    else:
        first = recovery - tau
        check(switches >= 1 and first + switches - 1 <= duration <= HORIZON - tau - PAUSE * (switches - 1)
              and (switches != 1 or duration == first), "Неверная длительность первого переключения")
        # Один ход может собрать несколько целей. Остаток этого окна должен
        # вместить все захваты, не пришедшиеся на первый горячий ход с целью.
        index = (recovery - 1) // 500
        targets = evaluation_targets(cfg)
        minimum = max(1, bins[index] - (500 * (index + 1) - recovery) * targets)
        maximum = min(bins[index], targets) + (switches - 1) * targets
        check(minimum <= captures <= min(maximum, sum(bins[index:])),
              "Число захватов при переключении противоречит окнам")
        # Каждая пауза в 1000 ходов содержит хотя бы одно целое пустое окно.
        # Два подряд до конца игры гарантируют переключение на следующем ходу.
        run = possible = certain = 0
        for value in bins[:-1]:
            run = run + 1 if value == 0 else 0
            possible += run == 1
            certain += run == 2
        check(certain <= switches <= possible, "Число переключений противоречит пустым окнам")


def _check_record(row, cfg, bins, active):
    targets = evaluation_targets(cfg)
    check(all(type(row.get(k)) is int for k in FIELDS if k != "prefixSha256")
          and row["recoveryPause"] == cfg["recoveryPause"] == PAUSE and row["actionRepeat"] == 1,
          "Иной порог паузы или повтор действия")
    tau, recovery = row["pauseStep"], row["recoveryStep"]
    check((tau == 0 and recovery == 0) or (PAUSE <= tau <= HORIZON and
          (recovery == 0 or tau < recovery <= HORIZON)), "Невозможные шаги паузы и восстановления")
    check(_hash(row.get("prefixSha256")) and _hash(row.get("traceSha256")) and
          (row["prefixSha256"] == row["traceSha256"]) == (tau in (0, HORIZON)),
          "Неверные хеши префикса и траектории")
    check(len(bins) == 40 and all(type(v) is int and 0 <= v <= 500 * targets for v in bins)
          and type(row.get("first128")) is int and 0 <= row["first128"] <= min(128 * targets, bins[0])
          and type(row.get("captures")) is int and sum(bins) == row["captures"]
          and type(row.get("after128")) is int and row["captures"] == row["first128"] + row["after128"]
          and type(row.get("tailCaptures")) is int and sum(bins[-10:]) == row["tailCaptures"],
          "Неверные счётчики заезда или окон")
    _check_windows(row, bins, targets)
    _check_hot(row, cfg, active, bins)


def validate_recovery(case, cfg):
    """Проверка сырых данных оценщика перед переносом в таблицу."""
    policy = case.get("policy")
    check(cfg["horizon"] == HORIZON and type(cfg["recoveryPause"]) is int,
          "Изменились условия наблюдения за паузами")
    if "yokedOffset" in cfg:
        from yoked_study import validate_raw
        validate_raw(case, cfg)
        if policy == "yoked":
            validate_case(case, HORIZON, evaluation_targets(cfg))
            return
    if cfg.get("round") in (35, 36):
        check("adaptive" not in cfg and (policy == "uniform" or
              (policy == "normalized" and case.get("temperature") == 1.8)),
              "Оценка перераспределения требует постоянной политики")
    else:
        check(cfg["adaptive"]["hotTemperature"] == 6 and cfg["adaptive"]["patience"] == PAUSE,
              "Изменились условия опыта восстановления")
    active = policy == "adaptive"
    check((active and case.get("temperature") == 1.8 and case.get("hotTemperature") == 6
           and case.get("patience") == PAUSE)
          or (policy == "normalized" and case.get("temperature") in (1.8, 6))
          or (policy == "uniform" and case.get("temperature") is None), "Неизвестный режим восстановления")
    check(active or ("hotTemperature" not in case and "patience" not in case),
          "Задано переключение у постоянной политики")
    validate_case(case, HORIZON, evaluation_targets(cfg))
    _check_record(case, cfg, [w["captures"] for w in case["windows"]], active)


def check_observation(row, cfg):
    """Проверить поля и окна CSV при наблюдении паузы без смены политики."""
    check("adaptive" not in cfg and row["arm"] in [*cfg["pair"], "uniform"],
          "Ожидается наблюдение при постоянной политике")
    _check_record(row, cfg, row["bins"], False)


def _paired(a, b):
    for key in ("checkpointSha256", "policySeed", "first128", "pauseStep", "prefixSha256"):
        check(a[key] == b[key], "Префиксы пары различаются по полю " + key)
    tau = a["pauseStep"]
    complete = (tau or HORIZON) // 500
    check(a["bins"][:complete] == b["bins"][:complete], "Не совпали окна до смены температуры")
    if a["traceSha256"] == b["traceSha256"]:
        check(all(a.get(k) == b.get(k) for k in ("bins", "recoveryStep", "stationarySteps",
              "maxStationaryRun", "stationaryTail")), "Различаются данные одной и той же траектории")
    if not 0 < tau <= CUTOFF:
        return None
    return tuple(tau < x["recoveryStep"] <= tau + PAUSE for x in (a, b))


def _blocks(pairs, seeds, omit=None):
    """Для разностей в точности на пороге сохраняем дроби до принятия решения."""
    blocks, differences = [], []
    for seed in seeds:
        events = [pair for (s, m, start), pair in pairs.items()
                  if s == seed and m != omit and pair is not None]
        n = len(events)
        a = sum(x for x, _ in events)
        b = sum(y for _, y in events)
        both = sum(x and y for x, y in events)
        delta = Fraction(b - a, n) if n else None
        differences.append(delta)
        blocks.append(dict(seed=seed, eligible=n, control=a, adaptive=b, both=both,
                           onlyControl=a - both, onlyAdaptive=b - both, neither=n - a - b + both,
                           difference=float(delta) if n else None))
    return blocks, differences


def _effect(blocks, differences):
    valid = None not in differences
    def rate(key):
        return float(mean(Fraction(b[key], b["eligible"]) for b in blocks)) if valid else None

    return dict(eligible=sum(b["eligible"] for b in blocks), minEligible=min(b["eligible"] for b in blocks),
                improvedSeeds=sum(b["adaptive"] > b["control"] for b in blocks),
                controlRate=rate("control"), adaptiveRate=rate("adaptive"),
                meanDifference=float(mean(differences)) if valid else None)


def _thresholds(effect, differences, a, b, beats):
    """Доли сравниваем целочисленно, среднее разностей — точными дробями."""
    return dict(coverage=effect["minEligible"] >= 8,
                recovery=None not in differences and mean(differences) >= Fraction(1, 10),
                wins=effect["improvedSeeds"] >= 4,
                hard=a["goals"] > 0 and 10 * b["goals"] >= 9 * a["goals"],
                total=a["allGoals"] > 0 and 10 * b["allGoals"] >= 9 * a["allGoals"],
                late=(a["late"] - b["late"]) * 20 <= a["count"], uniform=beats)


def _group(index, cfg, group):
    control, adaptive = [index[group + "/" + mode] for mode in (CONTROL, ADAPTIVE)]
    seeds = cfg["trainingSeeds"]
    hard = [m for f, m in cfg["maps"] if f != 0]
    pairs = {}
    for key, a in control.items():
        event = _paired(a, adaptive[key])
        if key[1] in hard:
            pairs[key] = event
    blocks, differences = _blocks(pairs, seeds)
    effect = _effect(blocks, differences)
    totals = {k: sum(b[k] for b in blocks) for k in
              ("eligible", "control", "adaptive", "both", "onlyControl", "onlyAdaptive", "neither")}
    diffs = [b["difference"] for b in blocks]
    interval = paired_interval(diffs) if None not in diffs else None
    omitted = {str(m): _effect(*_blocks(pairs, seeds, m)) for m in hard}

    def counts(arm):
        return dict(allGoals=sum(r["captures"] for r in arm.values()),
                    goals=sum(arm[k]["captures"] for k in pairs),
                    late=sum(arm[k]["tailCaptures"] >= 2 for k in pairs), count=len(pairs))

    a, b = map(counts, (control, adaptive))
    uniform = index["uniform"]
    beats = all(sum(r["captures"] for r in adaptive.values() if r["family"] == f) >
                len(seeds) * sum(r["captures"] for r in uniform.values() if r["family"] == f)
                for f in (0, 1, 2))
    thresholds = _thresholds(effect, differences, a, b, beats)
    result = dict(**effect, blocks=blocks, totals=totals, pairedDifferences=diffs, interval95=interval,
                  excludingMap=omitted, control=a, adaptive=b, thresholds=thresholds,
                  criterionMet=all(thresholds.values()))
    if HOT in cfg["modes"]:
        c = counts(index[group + "/" + HOT])
        result.update(hot=c, betterThanHot=b["goals"] > c["goals"] and b["late"] >= c["late"])
    return result


def recovery_outcomes(arms, cfg):
    """Итог A задаёт решение. Дополнительная группа B и фиксированная T = 6 его не меняют."""
    seeds, maps, starts = cfg["trainingSeeds"], cfg["maps"], cfg["starts"]
    number = cfg.get("round")
    repeat = number in (37, 38, 39, 40, 41, 42, 43, 44, 45, 46)
    policies = (CONTROL, ADAPTIVE) if repeat else (CONTROL, ADAPTIVE, HOT)
    groups = list("ABCD") if repeat else ["A", "B"]
    if number in (41, 42):
        groups = list("ADE")
    if number in (43, 44, 45, 46):
        groups = list("ABEF")
    check(cfg["groups"] == groups
          and cfg["pair"] == ["A/" + CONTROL, "A/" + ADAPTIVE]
          and sorted(cfg["modes"]) == sorted((*policies, "uniform"))
          and cfg["horizon"] == HORIZON and cfg["recoveryPause"] == cfg["adaptive"]["patience"] == PAUSE
          and cfg["adaptive"]["hotTemperature"] == 6, "Чужая схема сравнения восстановления")
    check(len(set(seeds)) == len(seeds) == 6 and len(set(starts)) == len(starts) == 3
          and all(type(k) is int for k in (*seeds, *starts, cfg["policySeed"]))
          and all(type(f) is int and type(m) is int for f, m in maps)
          and sorted(f for f, m in maps) == [0] * 4 + [1] * 4 + [2] * 4
          and len({m for f, m in maps}) == 12, "Нужны шесть блоков и по четыре карты каждого семейства")
    families = {m: f for f, m in maps}
    expected = {g + "/" + mode for g, mode in product(cfg["groups"], policies)}
    check(set(arms) == expected | {"uniform"}, "Неполный набор политик")
    index = {}
    for name, rows in arms.items():
        uniform = name == "uniform"
        remaining = set(product([0] if uniform else seeds, families, starts))
        indexed = index[name] = {}
        for row in rows:
            seed, m, start = key = (row["trainSeed"], row["mapSeed"], row["start"])
            model = ("A", seeds[0]) if uniform else (name.split("/")[0], seed)
            check(all(type(v) is int for v in (*key, row["family"], row["policySeed"]))
                  and key in remaining and row["family"] == families[m] and row["arm"] == name
                  and _hash(row["checkpointSha256"])
                  and row["policySeed"] == (cfg["policySeed"] + start) % 2**32
                  and row["checkpointSha256"] == cfg["weights"][f"{model[0]}-seed{model[1]}.gz"],
                  "Неверная, лишняя или повторная строка пары")
            remaining.remove(key)
            _check_record(row, cfg, row["bins"], name.endswith("/" + ADAPTIVE))
            indexed[key] = row
        check(not remaining, "Пропущены условия сравнения восстановления")
    reports = {g: _group(index, cfg, g) for g in cfg["groups"]}
    return dict(recovery=reports, criterionMet=reports["A"]["criterionMet"])
