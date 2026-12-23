"""Ёмкость Dueling DQN и парные сравнения глубины при двух бюджетах."""
import statistics

from paired_training import cheaper_models, omit_each_map, timings
from transfer_round import check, paired_interval


SHAPES = {"A": [64, 64], "B": [40, 64], "C": [160], "D": [104]}


def geometry(hidden):
    """Для профиля 011 с 38 признаками, четырьмя действиями, Dueling и без шума."""
    check(hidden and all(type(width) is int and width > 0 for width in hidden), "Неверная ширина слоя")
    widths = [38, *hidden, 5]
    weights = sum(i * j for i, j in zip(widths, widths[1:]))
    # Три прямых прохода DDQN, dW по всему пути, dX до первого скрытого слоя.
    return dict(parameters=weights + sum(widths[1:]), matrixWeights=weights,
                fullBackwardWork=5 * weights, reducedBackwardWork=5 * weights - 38 * hidden[0])


def design_fields():
    return dict(profiles={k: dict(HiddenLayers=list(v), BatchSize=32) for k, v in SHAPES.items()},
                pair=["A/normalized:1.8", "D/normalized:1.8"],
                forecastArms=[g + "/normalized:1.8" for g in SHAPES])


def effect(values, seeds, maps):
    check(len(values) == len(seeds) == 6 and len(set(seeds)) == 6 and len(maps) == 8,
          "Нужны шесть блоков и восемь сложных карт")
    return dict(differences=values, mean=statistics.mean(values), interval95=paired_interval(values),
                improvedSeeds=sum(d > 0 for d in values), excludingMap=maps,
                excludingSeed={str(s): statistics.mean(values[:i] + values[i+1:]) for i, s in enumerate(seeds)})


def outcomes(arms, cfg):
    check(cfg["groups"] == list(SHAPES) and all(cfg[k] == v for k, v in design_fields().items()),
          "Неверные формы или сравнения глубины")
    # D против A — единственная основная проверка замены. B и C — дополнительные ориентиры.
    result = cheaper_models(arms, cfg, .80)
    seeds = cfg["trainingSeeds"]
    data = result["primary"]
    raw = {g: arms[g + "/normalized:1.8"] for g in SHAPES}
    contrasts = {}
    for control, candidate in ("AD", "AC", "BD", "AB", "CD"):
        current = [b - a for a, b in zip(data[control]["means"], data[candidate]["means"], strict=True)]
        maps = omit_each_map(raw[control], raw[candidate])
        label = candidate + "-" + control
        contrasts[label] = dict(**effect(current, seeds, maps), **timings(cfg, control, candidate))

    wide, small = contrasts["C-A"], contrasts["D-B"]
    def combined(op):
        values = [op(x, y) for x, y in zip(wide["differences"], small["differences"], strict=True)]
        maps = {m: op(x, small["excludingMap"][m]) for m, x in wide["excludingMap"].items()}
        return effect(values, seeds, maps)

    time_ratios = [b / a for a, b in zip(wide["pairedTimeRatios"], small["pairedTimeRatios"], strict=True)]
    result.update(contrasts=contrasts, geometry={g: geometry(h) for g, h in SHAPES.items()},
                  depthMean=combined(lambda x, y: (x + y) / 2),
                  depthInteraction=combined(lambda x, y: y - x),
                  relativeTimeRatios=time_ratios, relativeTimeMedian=statistics.median(time_ratios))
    return result
