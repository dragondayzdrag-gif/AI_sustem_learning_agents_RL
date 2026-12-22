"""Чувствительность сравнений на фиксированных картах и при исключении отдельных пар."""
import argparse
import itertools
import json
import math
import statistics
from collections import defaultdict

from audit_transfer import read_cases
from transfer_round import check, DOCS, read_json


def measure(row):
    return (row["captures"], int(row["tailCaptures"] >= 2), row["tailCaptures"],
            sum(n > 0 for n in row["bins"]) / 40)


def paired_rows(rows, base, candidate):
    index = {}
    for r in rows:
        if not r["family"] or r["arm"] not in (base, candidate):
            continue
        key = (r["trainSeed"], r["family"], r["mapSeed"], r["start"])
        pair = index.setdefault(key, {})
        check(r["arm"] not in pair, "Повторное наблюдение")
        pair[r["arm"]] = measure(r)
    check(base != candidate and index and all(len(pair) == 2 for pair in index.values()), "Нет согласованных пар")
    return {k: tuple(b - a for a, b in zip(pair[base], pair[candidate])) for k, pair in index.items()}


def bootstrap(strata, max_samples=100000):
    """Перебор независимых повторных выборок внутри каждого слоя при равных размерах блоков."""
    check(0 < math.prod(len(group) ** len(group) for group in strata) <= max_samples and all(strata),
          "Точный перебор рассчитан на малые выборки")
    sums = [[sum(x) for x in itertools.product(group, repeat=len(group))] for group in strata]
    count = sum(map(len, strata))
    values = sorted(sum(t) / count for t in itertools.product(*sums))
    return [values[math.ceil(p * len(values)) - 1] for p in (.025, .975)]


def blocks(values, key):
    grouped = defaultdict(list)
    for k, v in values.items():
        grouped[k[key]].append(v)
    check(len(grouped) > 1 and len({len(v) for v in grouped.values()}) == 1, "Нужны блоки равного размера")
    return {k: statistics.mean(grouped[k]) for k in sorted(grouped)}


def without(grouped):
    return {str(k): statistics.mean(v for j, v in grouped.items() if j != k) for k in grouped}


def compare(rows, base, candidate):
    diffs = paired_rows(rows, base, candidate)
    families = {k[2]: k[1] for k in diffs}
    report = dict(base=base, candidate=candidate, observations=len(diffs))
    for idx, key in enumerate(("captures", "lateSuccess", "tailCaptures", "activeFraction")):
        values = {k: v[idx] for k, v in diffs.items()}
        seeds, maps = blocks(values, 0), blocks(values, 2)
        strata = [[v for m, v in maps.items() if families[m] == f] for f in (1, 2)]
        report[key] = dict(difference=statistics.mean(values.values()), bySeed=seeds, byMap=maps,
                           withoutSeed=without(seeds), withoutMap=without(maps),
                           seedInterval95=bootstrap([tuple(seeds.values())]),
                           mapInterval95=bootstrap(strata) if all(len(v) >= 2 for v in strata) else None)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("round", type=int)
    parser.add_argument("--pair", nargs=2)
    args = parser.parse_args()
    folder = DOCS / f"review-{args.round:03}"
    reg = read_json(folder / "registration.json")
    pair = args.pair or read_json(folder / "Итог.json")["pair"]
    print(json.dumps(compare(read_cases(folder / "Заезды.csv", reg), *pair), ensure_ascii=False, indent=2))
