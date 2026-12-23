"""Перенос формы сети и размера учебного пакета в 043–044."""
from statistics import mean

from compact_transfer import sensitivity
from network_depth import geometry
from paired_training import cheaper_models
from recovery import ADAPTIVE, CONTROL, recovery_outcomes
from transfer_round import check, paired_interval


WIDTHS = {"A": [64, 64], "B": [64, 64], "E": [128], "F": [128]}
LIMITS = {"B": .85, "E": .80, "F": .65}


def setup():
    return dict(groups=list(WIDTHS), profiles={
        g: dict(HiddenLayers=list(h), BatchSize=32 if g in "AE" else 24) for g, h in WIDTHS.items()},
        orders=[list(order) for order in ("AFBE", "FEBA", "EBFA", "BFAE", "ABEF", "EAFB")],
        pair=["A/" + ADAPTIVE, "E/" + ADAPTIVE],
        forecastArms=[g + "/" + mode for g in WIDTHS for mode in (CONTROL, ADAPTIVE)])


def comparisons(arms, cfg, mode):
    def compare(groups, left, right, limit):
        pair = [left + "/" + mode, right + "/" + mode]
        return cheaper_models(arms, dict(cfg, groups=groups, pair=pair), limit)

    result = compare(list(WIDTHS), "A", "E", LIMITS)
    stats = result["primary"]
    effects = {}
    for left, right, limit in (("A", "B", .85), ("A", "E", .80), ("A", "F", .65),
                               ("B", "F", .80), ("E", "F", .85)):
        if left == "A":
            outcome = result["comparisons"][right]
        else:
            outcome = compare([left, right], left, right, limit)["comparisons"][right]
        diffs = [b - a for a, b in zip(stats[left]["means"], stats[right]["means"], strict=True)]
        effects[left + right] = dict(**outcome, differences=diffs, mean=mean(diffs),
                                      interval95=paired_interval(diffs), timeLimit=limit)
        if left == "A":
            effects[left + right]["excludingDensePair"] = sensitivity(
                arms[left + "/" + mode], arms[right + "/" + mode], cfg["maps"])
    shifts = [y - x for x, y in zip(effects["AB"]["differences"], effects["EF"]["differences"], strict=True)]
    result["contrasts"] = effects
    result["batchInteraction"] = dict(differences=shifts, mean=mean(shifts), interval95=paired_interval(shifts))
    return result


def outcomes(arms, cfg):
    from train_transfer import design
    check(cfg["round"] in (43, 44, 45, 46) and all(cfg[k] == v for k, v in design(cfg["round"]).items()),
          "Условия не совпали с протоколом формы и пакета")
    recovery = recovery_outcomes(arms, dict(cfg, pair=["A/" + CONTROL, "A/" + ADAPTIVE]))["recovery"]
    primary = comparisons(arms, cfg, ADAPTIVE)
    fixed = comparisons(arms, cfg, CONTROL)
    if cfg["round"] in (45, 46):
        from density_cross import reports
        primary["transfer"] = reports(arms, cfg, primary, fixed)
    return dict(**primary, fixed=fixed, recovery=recovery,
                geometry={g: geometry(h) for g, h in WIDTHS.items()})
