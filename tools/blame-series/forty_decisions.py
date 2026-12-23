"""Независимая сверка главных критериев 031–040 по регистрации и строкам заездов."""

from collections import Counter, defaultdict
from fractions import Fraction
from itertools import product
from statistics import median
from typing import NamedTuple


_FIXED = "normalized:1.8"
_ADAPTIVE = "adaptive:1.8"
_PAIRS = {
    31: (f"A/{_FIXED}", f"C/{_FIXED}"),
    33: (f"A/{_FIXED}", f"D/{_FIXED}"),
    35: (f"A/{_FIXED}", f"B/{_FIXED}"),
    37: (f"A/{_FIXED}", f"A/{_ADAPTIVE}"),
    39: ("D/yoked:1.8", f"D/{_ADAPTIVE}"),
}
_LOSS = Fraction(1, 20)


class _Result(NamedTuple):
    overall: Fraction
    hard: Fraction
    late: Fraction
    active: Fraction


def _measure(rows):
    hard = [r for r in rows if r["family"] != 0]
    return _Result(
        Fraction(sum(r["captures"] for r in rows), len(rows)),
        Fraction(sum(r["captures"] for r in hard), len(hard)),
        Fraction(sum(r["tailCaptures"] >= 2 for r in hard), len(hard)),
        Fraction(sum(x > 0 for r in hard for x in r["bins"]), 40 * len(hard)),
    )


def _quality(before, after, hard_percent, overall_percent, *, active=True):
    return (before.hard > 0 and 100 * after.hard >= hard_percent * before.hard
            and before.overall > 0 and 100 * after.overall >= overall_percent * before.overall
            and before.late - after.late <= _LOSS
            and (not active or before.active - after.active <= _LOSS))


def _time_pass(cfg, group, limit):
    # Время записано в миллисекундах десятичными числами. Округление до сравнения
    # меняет решение вблизи границы, в частности при усреднении двух средних отношений.
    def time(g, seed):
        value = Fraction(str(cfg["trainMs"][f"{g}-seed{seed}"]))
        if value <= 0:
            raise ValueError("Неположительное время обучения")
        return value

    return median(time(group, s) / time("A", s) for s in cfg["trainingSeeds"]) <= Fraction(limit, 100)


def _recovery(control, adaptive, seeds):
    changes = {s: [] for s in seeds}
    for key, a in control.items():
        b = adaptive[key]
        tau = a["pauseStep"]
        if tau != b["pauseStep"] or a["prefixSha256"] != b["prefixSha256"]:
            raise ValueError("До вмешательства нужны общая траектория и один момент первой паузы")
        if a["family"] and 1 <= tau <= 10000:
            before = tau < a["recoveryStep"] <= tau + 1000
            after = tau < b["recoveryStep"] <= tau + 1000
            changes[a["trainSeed"]].append(after - before)
    if any(len(block) < 8 for block in changes.values()):
        return False
    differences = [Fraction(sum(block), len(block)) for block in changes.values()]
    return sum(differences) / 6 >= Fraction(1, 10) and sum(x > 0 for x in differences) >= 4


def _selection(cfg, samples):
    """Два старта против случайной сети своей шестёрки и против выбора по трём."""
    decisions = cfg["probeDecisions"]
    seeds = cfg["trainingSeeds"]
    baseline, short, full = [], [], []
    wins = 0
    for group in "ABCD":
        rows = list(samples[f"{group}/{_ADAPTIVE}"].values())
        baseline.extend(rows)
        for width, chosen in (("2", short), ("3", full)):
            scores = decisions["scores"][width]
            winner = min(seeds, key=lambda s: (-scores[f"{group}-seed{s}"], s))
            if winner != decisions["chosen"][width][group]:
                raise ValueError("Выбранная сеть расходится с суммой захватов или правилом ничьей")
            picked = [r for r in rows if r["trainSeed"] == winner]
            chosen.extend(picked)
            if width == "2":
                wins += _measure(picked).hard > _measure(rows).hard
    # Все группы равновесны. Для случайного выбора берём точное ожидание по всем
    # 24 сетям, включая победителей. Равномерный выбор действий здесь не участвует.
    return (wins >= 3 and _quality(_measure(baseline), _measure(short), 110, 0)
            and _quality(_measure(full), _measure(short), 95, 95))


def _by_seed(rows):
    totals = Counter()
    for r in rows:
        if r["family"]:
            totals[r["trainSeed"]] += r["captures"]
    return totals


def _beats_uniform(candidate, uniform):
    def average(data, family):
        scores = [r["captures"] for r in data if r["family"] == family]
        return Fraction(sum(scores), len(scores))

    return all(average(candidate, f) > average(uniform, f) for f in range(3))


def _hot_budget(rows):
    # Перестановка расписаний между тремя стартами сохраняет суммы по каждой карте.
    totals = Counter()
    for r in rows:
        for field in ("hotSteps", "hotSwitches"):
            totals[r["trainSeed"], r["mapSeed"], field] += r[field]
    return totals


def score_gate(n, cfg, rows):
    """Вернуть решение одного раунда. Строки предварительно читает audit_transfer.read_cases."""
    if type(n) is not int or not 31 <= n <= 40 or cfg["round"] != n:
        raise ValueError("Нужна регистрация проверяемого раунда 031–040")
    study = n if n % 2 else n - 1
    left, right = _PAIRS[study]
    seeds = cfg["trainingSeeds"]
    if tuple(cfg["pair"]) != (left, right) or len(set(seeds)) != len(seeds) or len(seeds) != 6:
        raise ValueError("Изменены основная пара или номера обучения")

    required = {left, right}
    if study != 39:
        required.add("uniform")
    if study == 37:
        required.update(f"{g}/{_ADAPTIVE}" for g in "ABCD")
    samples = defaultdict(dict)
    for row in rows:
        if row["arm"] not in required:
            continue
        group = samples[row["arm"]]
        key = row["trainSeed"], row["family"], row["mapSeed"], row["start"]
        if key in group:
            raise ValueError("Повтор одного заезда")
        group[key] = row
    conditions = {(f, m, s) for (f, m), s in product(cfg["maps"], cfg["starts"])}
    if len(conditions) != 36 or Counter(f for f, _, _ in conditions) != {0: 12, 1: 12, 2: 12}:
        raise ValueError("Нужны три старта и по четыре карты каждого семейства")
    for arm in required:
        expected = {(seed, *case) for seed in ([0] if arm == "uniform" else seeds) for case in conditions}
        if samples[arm].keys() != expected:
            raise ValueError(f"Не совпала выборка заездов {arm}")

    a, b = samples[left].values(), samples[right].values()
    if study == 39 and _hot_budget(a) != _hot_budget(b):
        raise ValueError("В группе D различаются бюджеты высокой температуры")
    if study != 39 and not _beats_uniform(b, samples["uniform"].values()):
        return False
    if not _quality(_measure(a), _measure(b), 110 if study in (35, 39) else 90, 90, active=study != 37):
        return False
    if study == 37:
        return _recovery(samples[left], samples[right], seeds) and _selection(cfg, samples)

    base, candidate = _by_seed(a), _by_seed(b)
    if study in (31, 33):
        wins = sum(base[s] > 0 and candidate[s] * 10 >= base[s] * 9 for s in seeds)
    else:
        wins = sum(candidate[s] > base[s] for s in seeds)
    if study == 39:
        return wins >= 4
    return wins >= 4 and _time_pass(cfg, right.split("/")[0], {31: 85, 33: 80, 35: 105}[study])
