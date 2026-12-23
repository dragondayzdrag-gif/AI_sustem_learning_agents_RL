"""Перераспределение случайных действий в обучении, проверка 035 и 036."""
from hashlib import sha256
import json
from statistics import mean

from exploration_routing import verify_routing
from paired_training import group_stats, omit_each_map, timings
from recovery import CUTOFF, PAUSE, check_observation
from transfer_round import check, paired_interval


def design_fields():
    seeds = list(range(1341, 1347))
    modes = {"A": "monitor", "B": "pause128"}
    return dict(groups=list(modes), trainingSeeds=seeds,
                samplingSeeds={str(s): 350000 + s for s in seeds},
                orders=[list(order) for order in ["AB", "BA"] * 3],
                profiles={g: dict(HiddenLayers=[64, 64], BatchSize=32, Notes="blame-routing-v1:" + name)
                          for g, name in modes.items()},
                explorationModes=modes, recoveryPause=PAUSE,
                starts=[835201, 835223, 835247], policySeed=220035,
                maps=[[i // 4, 35122000 + d] for i, d in enumerate((1, 4, 5, 6, 25, 33, 35, 36, 51, 52, 55, 57))],
                modes=["normalized:1.8", "uniform"], pair=[g + "/normalized:1.8" for g in modes])


def receipt(summary):
    """Связать со сводкой регистрации всю историю, включая паузы без обмена."""
    data = summary["explorationRouting"]
    payload = json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")
    return dict(sha256=sha256(payload).hexdigest(),
                **{k: v for k, v in data.items() if k != "pauseHistory"})


def verify_summary(cfg, settings, summary, group):
    mode = cfg["explorationModes"][group]
    check(settings.get("Notes") == "blame-routing-v1:" + mode, "Неверная метка режима переноса")
    sampling = cfg["samplingSeeds"][str(summary["seed"])]
    verify_routing(summary, sampling, mode)
    if "trainingDatabase" in cfg:
        key = f"{group}-seed{summary['seed']}"
        check(cfg.get("routingReceipt", {}).get(key) == receipt(summary), "Изменилась история распределения")


def interventions(cfg):
    evidence = cfg["routingReceipt"]
    keys = {f"{g}-seed{s}" for s in cfg["trainingSeeds"] for g in cfg["groups"]}
    check(keys == set(evidence), "Неполный журнал обучения")
    for s in cfg["trainingSeeds"]:
        a, b = [evidence[f"{g}-seed{s}"] for g in ("A", "B")]
        check(all(a[k] == b[k] for k in ("maskSha256", "randomCount", "windowRandomCount", "randomByAction"))
              and a["mode"] == "monitor" and b["mode"] == "pause128"
              and a["swaps"] == 0 and b["swaps"] == b["opportunities"]
              and a["maskSha256"] == a["appliedSha256"]
              and (b["maskSha256"] == b["appliedSha256"]) == (b["swaps"] == 0),
              "Нарушена сопоставимость случайных команд")
    return {g: {key: sum(evidence[f"{g}-seed{s}"][key] for s in cfg["trainingSeeds"])
                for key in ("randomCount", "windowRandomCount", "opportunities", "swaps")}
            for g in cfg["groups"]}


def pause_counts(rows):
    """Все сложные заезды остаются в знаменателе, даже если паузы не случилось."""
    hard = [r for r in rows if r["family"]]
    eligible = [r for r in hard if 0 < r["pauseStep"] <= CUTOFF]
    recovered = sum(0 < r["recoveryStep"] - r["pauseStep"] <= PAUSE for r in eligible)
    return dict(total=len(hard), early=len(eligible), quick=recovered, unresolved=len(eligible)-recovered)


def thresholds(a, b, ratio, positive):
    check(a["count"] == b["count"] == 144, "Нужны по 144 заезда на сложных картах")
    return dict(hard=a["goals"] > 0 and b["goals"] * 10 >= a["goals"] * 11,
                wins=sum(y > x for x, y in zip(a["totals"], b["totals"], strict=True)) >= 4,
                all=a["allGoals"] > 0 and b["allGoals"] * 10 >= a["allGoals"] * 9,
                late=20 * (a["late"] - b["late"]) <= a["count"],
                active=20 * (a["active"] - b["active"]) <= 40 * a["count"],
                time=ratio <= 1.05, families=positive)


def outcomes(arms, cfg):
    from train_transfer import design
    check(cfg["round"] in (35, 36) and all(cfg[k] == v for k, v in design(cfg["round"]).items())
          and "adaptive" not in cfg and cfg["horizon"] == 20000, "Изменился план распределения действий")
    for rows in arms.values():
        for row in rows:
            check_observation(row, cfg)
    left, right = cfg["pair"]
    a, b = [group_stats(arms[x], cfg) for x in (left, right)]
    pace = timings(cfg, "A", "B")
    def score(name, family):
        return mean(r["captures"] for r in arms[name] if r["family"] == family)
    better = all(score(right, f) > score("uniform", f) for f in range(3))
    gates = thresholds(a, b, pace["medianTimeRatio"], better)
    pauses = {g: pause_counts(arms[x]) for g, x in zip(cfg["groups"], cfg["pair"], strict=True)}
    def unresolved(x, seed):
        return pause_counts([r for r in arms[x] if r["trainSeed"] == seed])["unresolved"]
    changes = [(unresolved(right, s) - unresolved(left, s)) / 24 for s in cfg["trainingSeeds"]]
    return dict(primary=dict(A=a, B=b), thresholds=gates, criterionMet=all(gates.values()),
                hardGoals=[a["goals"], b["goals"]], hardLate=[a["late"], b["late"]],
                pairedDomain="family>0", **pace, excludingMap=omit_each_map(arms[left], arms[right]),
                exploration=interventions(cfg), pauses=pauses, unresolvedDifferences=changes,
                unresolvedMean=mean(changes), unresolvedInterval95=paired_interval(changes))
