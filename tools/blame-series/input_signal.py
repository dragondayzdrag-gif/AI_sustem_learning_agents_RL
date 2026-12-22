"""Сравнения при постоянной ёмкости сети и изменении обучающего сигнала или представления."""
import statistics

from paired_training import group_stats, timings, omit_each_map
from transfer_round import check


def check_encoding(cfg, group, actual, settings=None):
    """Проверить метку наблюдения по независимому плану, профилю и фактическому выводу движка."""
    expected = cfg["inputEncodings"][group]
    check(expected in ("", "xy1200", "polar300", "xy300")
          and (actual if actual is not None else "") == expected, "Иное представление входа сети")
    tag = "blame-input-v1:" + expected if expected else ""
    check(cfg["profiles"][group]["Notes"] == tag, "Профиль не соответствует плану входов")
    if settings is not None:
        check(settings["Notes"] == tag, "Изменена метка наблюдения в снимке")


def quality_thresholds(a, b):
    count = a["count"]
    check(count == b["count"] and count > 0, "Не совпадает число заездов на сложных картах")
    wins = sum(y > x for x, y in zip(a["totals"], b["totals"], strict=True))
    return dict(improvedSeeds=wins, thresholds=dict(
        score=a["goals"] > 0 and b["goals"] * 10 >= a["goals"] * 11,
        total=b["allGoals"] * 20 >= a["allGoals"] * 19, seeds=wins >= 4,
        late=20 * (a["late"] - b["late"]) <= count,
        active=20 * (a["active"] - b["active"]) <= 40 * count))


def contrasts(arms, cfg):
    labels = cfg["groups"]
    policy = "/" + cfg["pair"][0].split("/", 1)[1]
    check(cfg["pair"][1].endswith(policy), "Разные способы выбора действий")
    reference, candidate = [key.split("/")[0] for key in cfg["pair"]]
    groups = {g: group_stats(arms[g + policy], cfg) for g in labels}
    def mean(arm, family):
        return statistics.mean(r["captures"] for r in arms[arm] if r["family"] == family)
    def contrast(x, y):
        speed = timings(cfg, x, y)
        a, b = groups[x], groups[y]
        gates = quality_thresholds(a, b)
        gates["thresholds"]["time"] = speed["medianTimeRatio"] <= 1.10
        gates["thresholds"]["uniform"] = all(mean(y + policy, f) > mean("uniform", f) for f in (0, 1, 2))
        diffs = [v - u for u, v in zip(a["means"], b["means"], strict=True)]
        return dict(**speed, **gates, criterionMet=all(gates["thresholds"].values()), pairedDifferences=diffs,
                    mean=statistics.mean(diffs), excludingMap=omit_each_map(arms[x + policy], arms[y + policy]))
    contrasts = {y + "-" + x: contrast(x, y) for x, y in cfg["contrasts"]}
    selected = contrasts[candidate + "-" + reference]
    result = dict(primary=groups, contrasts=contrasts, pairedDomain="family>0",
                  criterionMet=selected["criterionMet"], hardGoals=[groups[g]["goals"] for g in (reference, candidate)],
                  hardLate=[groups[g]["late"] for g in (reference, candidate)])
    if "interaction" in cfg:
        low, high = (contrasts[k]["pairedDifferences"] for k in cfg["interaction"])
        interaction = [y - x for x, y in zip(low, high, strict=True)]
        result.update(interactionBySeed=interaction, interaction=statistics.mean(interaction))
    return result
