"""Зависимость сохранения 90 % сложного счёта от сопоставления шести обучений."""
import argparse
from collections import Counter
from itertools import permutations, product
import json

from audit_transfer import read_cases
from transfer_round import check, digest, read_json, DOCS


def sensitivity(control, candidate):
    """Каждый вариант использует каждую сеть ровно один раз. Время не переставляем."""
    check(len(control) == len(candidate) == 6 and
          all(type(x) is int and x >= 0 for x in (*control, *candidate)),
          "Ожидаются суммы захватов шести сетей в каждой группе")
    passed = [[int(a > 0 and b * 10 >= a * 9) for b in candidate] for a in control]
    def count(order):
        return sum(row[j] for row, j in zip(passed, order, strict=True))
    observed = count(range(6))
    counts = Counter(count(order) for order in permutations(range(6)))
    possible = sum(map(sum, passed))
    check(sum(counts.values()) == 720 and sum(x * n for x, n in counts.items()) == 120 * possible,
          "Частоты сопоставлений не согласуются с 36 разными парами")
    return dict(control=control, candidate=candidate, paired=observed, crossPairs=possible,
                atLeastFour=sum(n for x, n in counts.items() if x >= 4),
                histogram=[counts[i] for i in range(7)])


def sums(rows, cfg, arm):
    """Именно 24 уникальных заезда для каждого из шести номеров."""
    seeds = cfg["trainingSeeds"]
    hard = [m for family, m in cfg["maps"] if family in (1, 2)]
    expected = set(product(seeds, hard, cfg["starts"]))
    check(len(expected) == 144 and len(set(seeds)) == len(seeds) == 6 and len(set(hard)) == 8,
          "Нужны шесть номеров, восемь карт и три старта")
    result = dict.fromkeys(seeds, 0)
    for row in rows:
        if row["arm"] == arm and row["family"] in (1, 2):
            key = row["trainSeed"], row["mapSeed"], row["start"]
            check(key in expected and type(row["captures"]) is int and row["captures"] >= 0,
                  "Неверная или повторная строка для сопоставления")
            expected.remove(key)
            result[key[0]] += row["captures"]
    check(not expected, "Отсутствуют исходные заезды")
    return list(result.values())


def joint(first, second, arm):
    """Одна перестановка на две связанные оценки. Порядок семян обязан совпасть."""
    check(first["seeds"] == second["seeds"] and len(set(first["seeds"])) == 6,
          "Нужны одинаковые шесть номеров в одинаковом порядке")
    def passed(r, order):
        pairs = r["pairs"][arm]
        a, b = pairs["control"], pairs["candidate"]
        return sum(a[i] > 0 and b[j] * 10 >= a[i] * 9 for i, j in enumerate(order)) >= 4
    return sum(passed(first, order) and passed(second, order) for order in permutations(range(6)))


def report(n):
    check(n in (33, 34, 39, 40, 41, 42, 43, 44, 45, 46), "Укажите раунд со сравнением форм сети")
    folder = DOCS / f"review-{n:03}"
    reg = read_json(folder / "registration.json")
    status = read_json(folder / "status.json")
    csv = folder / "Заезды.csv"
    check(reg["round"] == n and digest(folder / "registration.json") == status["registration"]
          and digest(folder / "verification.json") == status["verification"]
          and digest(csv) == read_json(folder / "verification.json")["cases.csv"],
          "Изменились условия или заезды")
    if n in (39, 40):
        prev = read_json(DOCS / f"review-{n-6:03}/registration.json")
        check(reg["weights"] == prev["weights"] and reg["trainingSeeds"] == prev["trainingSeeds"],
              "Изменились исходные веса или порядок номеров")
    rows = read_cases(csv, reg)
    result = {}
    groups = ["D", "E"] if n >= 41 else ["D"]
    if n in (43, 44, 45, 46):
        groups = ["B", "E", "F"]
    for mode in reg["modes"]:
        if mode == "uniform":
            continue
        a = sums(rows, reg, "A/" + mode)
        for group in groups:
            key = group + "/" + mode
            result[key] = sensitivity(a, sums(rows, reg, key))
    return dict(seeds=reg["trainingSeeds"], pairs=result)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("rounds", nargs="*", type=int, default=[33, 34, 39, 40])
    data = {n: report(n) for n in cli.parse_args().rounds}
    pairs = {f"{i:03}-{j:03}": {key: joint(data[i], data[j], key)
                                 for key in data[i]["pairs"] if key in data[j]["pairs"]}
             for i, j in ((33, 34), (39, 40), (33, 39), (34, 40), (41, 42), (43, 44), (45, 46))
             if i in data and j in data}
    print(json.dumps(dict(rounds=data, joint=pairs), indent=2, ensure_ascii=False))
