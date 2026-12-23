"""Перенос компактной сети на две плотности при одинаковых политиках, 041–042."""
from itertools import combinations
from statistics import mean

from network_depth import geometry
from paired_training import cheaper_models
from recovery import ADAPTIVE, CONTROL, recovery_outcomes
from transfer_round import check, paired_interval


SHAPES = {"A": [64, 64], "D": [104], "E": [128]}


def compact_fields():
    return dict(groups=list(SHAPES), profiles={g: dict(HiddenLayers=list(h), BatchSize=32)
                                                for g, h in SHAPES.items()},
                orders=[list(order) for order in ("ADE", "EDA", "DEA", "AED", "EAD", "DAE")],
                modes=[CONTROL, ADAPTIVE, "uniform"], pair=["A/" + ADAPTIVE, "D/" + ADAPTIVE],
                recoveryPause=1000, adaptive=dict(hotTemperature=6, patience=1000),
                forecastArms=[g + "/" + mode for g in SHAPES for mode in (CONTROL, ADAPTIVE)])


def without_two(rows, omitted):
    """После исключения сохраняем вес каждой группы препятствий равным половине."""
    sums = {}
    for family in (1, 2):
        subset = [r["captures"] for r in rows if r["family"] == family and r["mapSeed"] not in omitted]
        check(len(subset) == (72 if family == 1 else 36), "Неполная проверка без двух карт")
        sums[family] = sum(subset)
    return sums[1] + 2 * sums[2]


def sensitivity(left, right, maps):
    dense = [m for f, m in maps if f == 2]
    check(len(set(dense)) == len(dense) == 4, "Нужны четыре карты с частыми препятствиями")
    result = []
    for omit in combinations(dense, 2):
        a, b = [without_two(x, omit) for x in (left, right)]
        result.append(dict(omitted=list(omit), base=a / 144, candidate=b / 144,
                           difference=(b-a)/144, threshold=a > 0 and b * 10 >= a * 9))
    return result


def contrast(arms, cfg, mode):
    pair = ["A/" + mode, "D/" + mode]
    summary = cheaper_models(arms, dict(cfg, pair=pair), .80)
    stats = summary["primary"]
    for g, result in summary["comparisons"].items():
        diffs = [b - a for a, b in zip(stats["A"]["means"], stats[g]["means"], strict=True)]
        result.update(differences=diffs, interval95=paired_interval(diffs),
                      excludingDensePair=sensitivity(arms[pair[0]], arms[g + "/" + mode], cfg["maps"]))
    return summary


def outcomes(arms, cfg):
    from train_transfer import design
    check(cfg["round"] in (41, 42) and all(cfg[k] == v for k, v in design(cfg["round"]).items()),
          "Условия не совпали с протоколом компактных сетей")
    recovery = recovery_outcomes(arms, dict(cfg, pair=["A/" + CONTROL, "A/" + ADAPTIVE]))["recovery"]
    primary = contrast(arms, cfg, ADAPTIVE)
    fixed = contrast(arms, cfg, CONTROL)
    interaction = {}
    for g in ("D", "E"):
        change = [y - x for x, y in zip(fixed["comparisons"][g]["differences"],
                                        primary["comparisons"][g]["differences"], strict=True)]
        interaction[g] = dict(differences=change, mean=mean(change), interval95=paired_interval(change))
    return dict(**primary, recovery=recovery, fixed=fixed, interaction=interaction,
                geometry={g: geometry(h) for g, h in SHAPES.items()})
