"""Заранее выбранная пара для трёх и одной цели. Единый контроль — две широкие сети."""
import statistics

from transfer_round import DOCS, check, evaluation_targets
from scientist_review import read_json


def joint_cost(three, one, first, second):
    seeds = three["trainingSeeds"]
    check(seeds == one["trainingSeeds"] and len(set(seeds)) == len(seeds) == 6 and
          (evaluation_targets(three), evaluation_targets(one)) == (3, 1),
          "Требуются шесть согласованных номеров и две плотности")
    for key in ("maps", "starts", "samplingSeeds", "steps", "profiles", "policySeed", "probe"):
        check(three[key] == one[key], "Не совпали параметры повторной проверки")
    ratios = []
    for s in seeds:
        x = three["trainMs"][f"A-seed{s}"]
        y = one["trainMs"][f"A-seed{s}"]
        z = one["trainMs"][f"B-seed{s}"]
        check(min(x, y, z) > 0, "Длительности должны быть положительными")
        ratios.append((x + z) / (x + y))
    median = statistics.median(ratios)
    a = first["metrics"]["A/normalized:1.8"]
    u = first["metrics"]["uniform"]
    gates = dict(single=second["comparisons"]["B"]["criterionMet"],
                 triplePositive=min(first["primary"]["A"]["totals"]) > 0,
                 tripleUniform=all(v > r for v, r in zip(a["by_family"], u["by_family"], strict=True)),
                 time=median <= .90)
    short, long = [[r["screen"][h] for r in (first, second)] for h in ("500", "2000")]
    return dict(pairedCost=ratios, medianCost=median, thresholds=gates, criterionMet=all(gates.values()),
                screen500Transfers=all(r["criterionMet"] for r in short),
                screen2000Transfers=all(r["criterionMet"] for r in long),
                screen500LargerGain=all(s["meanGain"] > t["meanGain"] for s, t in zip(short, long, strict=True)))


def previous_comparison(cfg, result):
    from audit_transfer import audit
    audit(25)
    folder = DOCS / "review-025"
    return joint_cost(read_json(folder / "registration.json"), cfg, read_json(folder / "Итог.json"), result)
