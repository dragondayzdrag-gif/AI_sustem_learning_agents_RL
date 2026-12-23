"""Перенос отбора по двум стартам на политику с переключением после паузы."""
from statistics import median

from paired_training import group_stats
from recovery import ADAPTIVE, CONTROL, recovery_outcomes
from short_probe import selection_outcomes
from transfer_round import check


def costs(packets):
    """Отдельные запуски на 2 и 3 стартах с общим набором карт."""
    def seconds(k):
        return sum(block[k]["wallMs"] for block in packets.values()) / 1000
    ratios = [b["2"]["wallMs"] / b["3"]["wallMs"] for b in packets.values()]
    return dict(shortSeconds=seconds("2"), fullSeconds=seconds("3"), pairedMedian=median(ratios),
                faster=sum(t < 1 for t in ratios), comparisons=len(ratios))


def _summary(rows):
    hard = [r for r in rows if r["family"]]
    return dict(total=len(rows), hard=len(hard), goals=sum(r["captures"] for r in hard),
                allGoals=sum(r["captures"] for r in rows), late=sum(r["tailCaptures"] >= 2 for r in hard),
                active=sum(sum(v > 0 for v in r["bins"]) for r in hard))


def compare(short, full):
    """Разницы долей по выбранным сетям при равных размерах проверочной выборки."""
    check(0 < short["hard"] == full["hard"] and 0 < short["total"] == full["total"],
          "Разные размеры сравниваемых выборок")
    return dict(hard=full["goals"] > 0 and short["goals"] * 20 >= full["goals"] * 19,
                all=full["allGoals"] > 0 and short["allGoals"] * 20 >= full["allGoals"] * 19,
                late=(full["late"] - short["late"]) * 20 <= full["hard"],
                active=(full["active"] - short["active"]) * 20 <= 40 * full["hard"])


def subset(arms, cfg, mode, omit=None):
    """В знаменателе случайного выбора шесть сетей каждой группы. Отбор зафиксирован."""
    choices = cfg["probeDecisions"]["chosen"]
    groups = cfg["groups"]
    data = {g: [r for r in arms[g + "/" + mode] if r["mapSeed"] != omit] for g in groups}
    baseline = _summary([r for group in data.values() for r in group])
    cuts = {}
    for k in ("2", "3"):
        picked = {g: [r for r in data[g] if r["trainSeed"] == choices[k][g]] for g in groups}
        current = _summary([r for group in picked.values() for r in group])
        check(current["hard"] == (96 if omit is None else 84) and 6 * current["hard"] == baseline["hard"]
              and 6 * current["total"] == baseline["total"] == (864 if omit is None else 792),
              "Неравный состав выборки")
        wins = sum(6 * _summary(picked[g])["goals"] > _summary(data[g])["goals"] for g in groups)
        deltas = {key: 6 * current[key] - baseline[key] for key in ("late", "active")}
        gates = dict(score=baseline["goals"] > 0 and 60 * current["goals"] >= 11 * baseline["goals"],
                     wins=wins >= 3, late=20 * deltas["late"] >= -baseline["hard"],
                     active=20 * deltas["active"] >= -40 * baseline["hard"])
        cuts[k] = dict(**current, thresholds=gates, criterionMet=all(gates.values()), wins=wins)
    limits = compare(cuts["2"], cuts["3"])
    return dict(baseline=baseline, selected=cuts, comparison=limits,
                criterionMet=cuts["2"]["criterionMet"] and all(limits.values()))


def evaluate_selection(arms, cfg, mode):
    data = {g: group_stats(arms[g + "/" + mode], cfg) for g in cfg["groups"]}
    full = subset(arms, cfg, mode)
    groups = selection_outcomes(arms, data, cfg, mode)
    check(all(groups[k]["thresholds"] == full["selected"][k]["thresholds"]
              and groups[k]["better"] == full["selected"][k]["wins"] for k in ("2", "3")),
          "Не совпали две оценки отбора")
    exclusions = {str(m): subset(arms, cfg, mode, m) for f, m in cfg["maps"] if f > 0}
    return dict(**full, details=groups, excludingMap=exclusions)


def outcomes(arms, cfg):
    from train_transfer import design
    check(cfg["round"] in (37, 38) and all(cfg[k] == v for k, v in design(cfg["round"]).items()),
          "Изменился план проверки отбора")
    result = recovery_outcomes(arms, cfg)
    selection = {mode: evaluate_selection(arms, cfg, mode) for mode in (CONTROL, ADAPTIVE)}
    recovery_pass = result["criterionMet"]
    screen_pass = selection[ADAPTIVE]["criterionMet"]
    result.update(pairedDomain="family>0", selection=selection, screenCriterion=screen_pass,
                  recoveryCriterion=recovery_pass, criterionMet=recovery_pass and screen_pass)
    return result
