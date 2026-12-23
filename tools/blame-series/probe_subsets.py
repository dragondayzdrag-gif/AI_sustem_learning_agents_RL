"""Чувствительность отбора 025 и 026 к составу проверочных карт и стартов.

python -B tools/blame-series/probe_subsets.py
Варианты одного размера равновесны. Итоговые карты и все их старты неизменны.
"""
import argparse
from collections import Counter, defaultdict
from itertools import combinations, product
import json
from math import comb
from pathlib import Path
from statistics import mean
import sys

from scientist_review import digest, read_json
from selection_sensitivity import _read
from transfer_round import check, DOCS


GROUPS = "ABCD"
ROUNDS = ("025", "026")


def subsets(maps, starts):
    """По k карт из каждого семейства. Один набор стартов для всех карт и сетей."""
    first, second = ([m for f, m in maps if f == family] for family in (1, 2))
    check(len(first) == len(second) > 0 and 2 * len(first) == len(set(first + second)) == len(maps)
          and len(set(starts)) == len(starts) == 3, "Нужны два семейства и три разных старта")
    for k in range(1, len(first) + 1):
        for size in (1, 2, 3):
            for a, b, s in product(combinations(first, k), combinations(second, k), combinations(starts, size)):
                yield a + b, s


def choose(scores, maps, starts):
    """Только результаты отбора. При равной сумме захватов побеждает меньший номер."""
    keys = list(product(maps, starts))
    winners, ties = {}, {}
    for g in GROUPS:
        sums = {seed: sum(table[k] for k in keys) for seed, table in scores[g].items()}
        high = max(sums.values())
        best = [seed for seed, total in sums.items() if total == high]
        winners[g] = min(best)
        ties[g] = len(best) > 1
    return winners, ties


def _read_pair(docs):
    cfgs, data = [], {}
    for n in ROUNDS:
        # Общая проверка цепочки регистрации, закреплённых решений, весов, окон и всех строк CSV.
        cfg, rows = _read(int(n), docs)
        path = Path(docs) / f"review-{n}" / "Короткий отбор.json"
        check(digest(path) == cfg["probeReport"] and cfg["groups"] == list(GROUPS), "Другой набор показов")
        packets = read_json(path)["packets"]
        scores = {}
        for steps in (500, 2000):
            scores[steps] = {}
            for g in GROUPS:
                scores[steps][g] = {}
                for s in cfg["trainingSeeds"]:
                    runs = packets[f"{g}-seed{s}"][str(steps)]["cases"]
                    scores[steps][g][s] = {(r["mapSeed"], r["start"]): r["captures"] for r in runs}
        outcomes = {}
        for g, s in product(GROUPS, cfg["trainingSeeds"]):
            cases = [r for r in rows if r["family"] and r["arm"] == g + "/normalized:1.8" and r["trainSeed"] == s]
            check(len(cases) == 24, "Нужны все восемь сложных итоговых карт по три старта")
            outcomes[g, s] = (sum(r["captures"] for r in cases), sum(r["tailCaptures"] >= 2 for r in cases),
                              sum(v > 0 for r in cases for v in r["bins"]))
        data[n] = dict(scores=scores, outcomes=outcomes, reference=cfg["probeDecisions"]["chosen"])
        cfgs.append(cfg)
    check(all(cfgs[0][k] == cfgs[1][k] for k in ("probe", "trainingSeeds", "maps", "starts", "policySeed")),
          "Для совместной проверки нужны одинаковые условия отбора и финала")
    return cfgs[0]["probe"], data


def evaluate(outcomes, winners):
    """Выбранные входят в базу. Для победы в группе требуется строго превысить её среднее."""
    selected = [outcomes[g, winners[g]] for g in GROUPS]
    wins = sum(6 * outcomes[g, winners[g]][0] > sum(x[0] for (h, _), x in outcomes.items() if h == g)
               for g in GROUPS)
    chosen = [sum(col) for col in zip(*selected, strict=True)]
    base = [sum(col) for col in zip(*outcomes.values(), strict=True)]
    goals, late, active = (6 * x - y for x, y in zip(chosen, base, strict=True))
    gates = dict(score=base[0] > 0 and 10 * goals >= base[0], wins=wins >= 3,
                 late=20 * late >= -576, active=20 * active >= -576 * 40)
    return dict(passed=all(gates.values()), gates=gates, gain=goals / 576, wins=wins,
                ratio=6 * chosen[0] / base[0] if base[0] else None, lateGain=late / 576, activeGain=active / 23040)


def _stats(values):
    return dict(min=min(values), mean=mean(values), max=max(values))


def _summary(runs, reference):
    n = len(runs)
    passed = sum(r["passed"] for r in runs)
    matched = [sum(r["winners"][g] == reference[g] for g in GROUPS) for r in runs]
    groups = {}
    for g in GROUPS:
        freq = Counter(r["winners"][g] for r in runs)
        groups[g] = dict(reference=reference[g], matchRate=freq[reference[g]] / n,
                         ties=sum(r["ties"][g] for r in runs),
                         frequencies={str(s): count for s, count in sorted(freq.items())})
    return dict(passed=passed, passRate=passed / n, gain=_stats([r["gain"] for r in runs]),
                ratio=_stats([r["ratio"] for r in runs]) if runs[0]["ratio"] is not None else None,
                lateGain=_stats([r["lateGain"] for r in runs]), activeGain=_stats([r["activeGain"] for r in runs]),
                failedGates={k: sum(not r["gates"][k] for r in runs) for k in runs[0]["gates"]},
                matchRate=sum(matched) / (4 * n), allMatched=matched.count(4), allMatchedRate=matched.count(4) / n,
                distinctLineups=len({tuple(r["winners"][g] for g in GROUPS) for r in runs}), groups=groups)


def _cell(steps, size, starts, runs, data):
    n = len(runs)
    expected = comb(4 if steps == 500 else 1, size // 2) ** 2 * comb(3, starts)
    check(n == expected, "Не все поднаборы данного размера")
    costs = steps * size * starts
    both = sum(all(r[k]["passed"] for k in ROUNDS) for r in runs)
    tasks = {k: _summary([r[k] for r in runs], data[k]["reference"][str(steps)]) for k in ROUNDS}
    return dict(steps=steps, maps=size, starts=starts, subsets=n, perModel=costs, perRound=24 * costs,
                bothRounds=48 * costs, jointPassed=both, jointRate=both / n,
                neither=sum(not any(r[k]["passed"] for k in ROUNDS) for r in runs), rounds=tasks)


def report(docs=DOCS):
    probe, data = _read_pair(docs)
    cells, budgets = {}, defaultdict(list)
    for steps in (500, 2000):
        # В 2 000 ходов сыграны только первые карты обоих семейств.
        maps = probe["maps"] if steps == 500 else [probe["maps"][0], probe["maps"][4]]
        groups = defaultdict(list)
        for sample, starts in subsets(maps, probe["starts"]):
            run = {}
            for k, task in data.items():
                winners, ties = choose(task["scores"][steps], sample, starts)
                if len(sample) == len(maps) and len(starts) == 3:
                    check(winners == task["reference"][str(steps)], "Не воспроизвёлся исходный отбор")
                run[k] = dict(evaluate(task["outcomes"], winners), winners=winners, ties=ties)
            groups[len(sample), len(starts)].append(run)
        for (size, count), runs in groups.items():
            label = f"{size}x{count}x{steps}"
            cells[label] = _cell(steps, size, count, runs, data)
            budgets[str(cells[label]["perModel"])].append(label)
    return dict(cells=cells, byBudget=dict(sorted(budgets.items(), key=lambda item: int(item[0]))),
                notes=[
                    "Размер в ключе — число карт, число общих стартов и длина заезда.",
                    "В 025 и 026 используются одни и те же поднаборы. Победители определяются отдельно.",
                    "Выигрыш в целях за заезд на сложных картах относительно всех 24 сетей.",
                    "Совпадение сравнивается с выбором на полном наборе той же длины. Доли от нуля до единицы.",
                    "Поднаборы пересекаются. Это ретроспективная чувствительность на фиксированных весах.",
                    "Затраты относятся к одному отбору в ходах. Обучение и итоговая оценка остаются прежними.",
                ])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--docs", type=Path, default=DOCS, help="Каталог docs/blame-series")
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(report(parser.parse_args().docs), ensure_ascii=False, indent=2, allow_nan=False))
