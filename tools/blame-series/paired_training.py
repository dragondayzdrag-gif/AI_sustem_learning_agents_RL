"""Парные сравнения на сложных картах с равными бюджетами обучения."""
import statistics


def schedule(settings, steps):
    period = settings["TrainEvery"]
    target = settings["TargetUpdateInterval"]
    first = ((settings["WarmupSteps"] + period - 1) // period) * period
    updates = ((steps - first) // period + 1) * settings["GradientSteps"]
    copies = [first + ((u - 1) // settings["GradientSteps"]) * period for u in range(target, updates + 1, target)]
    return dict(first=first, updates=updates, examples=updates * settings["BatchSize"], copies=copies)


def verify_draws(cfg, settings, summary, group=None):
    """Расписание для прогретого n-шагового буфера с достаточным числом переходов."""
    plan = schedule(settings, cfg["steps"])
    if "batchPlans" in cfg or cfg["round"] in (31, 32, 37, 38):
        from batch_schedule import verify_plan
        plan["examples"] = verify_plan(cfg, settings, summary, group, plan)
    draws = cfg["replayDrawsPerStep"]
    if (summary["totalUpdates"] != plan["updates"] or summary["replayDrawsPerStep"] != draws
            or summary["extraReplayDraws"] != cfg["steps"] * draws - plan["examples"]):
        raise ValueError("Расход генератора или число обновлений расходятся с планом")
    if cfg["round"] in (18, 19, 20) and plan["copies"] != list(range(2024, 81025, 1000)):
        raise ValueError("Не совпали моменты копирования целевой сети")
    if "explorationModes" in cfg or cfg["round"] in (35, 36):
        from routing_study import verify_summary
        verify_summary(cfg, settings, summary, group)


def group_stats(rows, cfg):
    seeds = cfg["trainingSeeds"]
    hard = [r for r in rows if r["family"] != 0]
    totals = [sum(r["captures"] for r in hard if r["trainSeed"] == s) for s in seeds]
    scores = [statistics.mean(r["captures"] for r in hard if r["trainSeed"] == s) for s in seeds]
    return dict(count=len(hard), goals=sum(r["captures"] for r in hard),
                late=sum(r["tailCaptures"] >= 2 for r in hard),
                active=sum(sum(v > 0 for v in r["bins"]) for r in hard),
                allGoals=sum(r["captures"] for r in rows), means=scores, totals=totals)


def retention(a, b):
    """Проверка сохранения качества при переходе к более дешёвому способу обучения."""
    paired = sum(i > 0 and j * 10 >= i * 9 for i, j in zip(a["totals"], b["totals"], strict=True))
    count = a["count"]
    if count != b["count"] or count <= 0:
        raise ValueError("Сравнение требует одинакового ненулевого числа условий")
    ok = (b["goals"] * 10 >= a["goals"] * 9 and b["allGoals"] * 10 >= a["allGoals"] * 9 and paired >= 4
          and 20 * (a["late"] - b["late"]) <= count and 20 * (a["active"] - b["active"]) <= 40 * count)
    return dict(preservedSeeds=paired, retained=ok)


def improvement(a, b):
    wins = sum(j > i for i, j in zip(a["means"], b["means"], strict=True))
    return (wins >= 4 and b["goals"] * 10 >= a["goals"] * 11 and b["allGoals"] >= a["allGoals"]
            and b["late"] >= a["late"] and b["active"] >= a["active"])


def timings(cfg, left, right):
    times = cfg["trainMs"]
    ratios = [times[f"{right}-seed{s}"] / times[f"{left}-seed{s}"] for s in cfg["trainingSeeds"]]
    return dict(pairedTimeRatios=ratios, medianTimeRatio=statistics.median(ratios))


def cheaper_models(arms, cfg, max_ratio):
    """Единые пороги сравнения заранее назначенного контроля и компактных вариантов."""
    control, primary = [arm.split("/")[0] for arm in cfg["pair"]]
    mode = "/" + cfg["pair"][0].split("/", 1)[1]
    groups = cfg["groups"]
    stats = {g: group_stats(arms[g + mode], cfg) for g in groups}
    decisions = {}
    for g in groups:
        if g == control:
            continue
        speed = timings(cfg, control, g)
        quality = retention(stats[control], stats[g])
        def average(arm, family):
            return statistics.mean(r["captures"] for r in arms[arm] if r["family"] == family)
        better = all(average(g + mode, f) > average("uniform", f) for f in (0, 1, 2))
        limit = max_ratio[g] if isinstance(max_ratio, dict) else max_ratio
        decisions[g] = dict(**speed, **quality, beatsUniformOnAllFamilies=better,
                            criterionMet=quality["retained"] and speed["medianTimeRatio"] <= limit and better,
                            excludingMap=omit_each_map(arms[control + mode], arms[g + mode]))
    return dict(pairedDomain="family>0", primary=stats, comparisons=decisions,
                criterionMet=decisions[primary]["criterionMet"],
                hardGoals=[stats[g]["goals"] for g in (control, primary)],
                hardLate=[stats[g]["late"] for g in (control, primary)])


def architecture_batch(arms, cfg):
    """Два уровня ширины и два размера пакета, основной контраст B против A."""
    result = cheaper_models(arms, cfg, {"B": .80, "C": .75, "D": .50})
    a, b, c, d = (result["primary"][g]["means"] for g in "ABCD")
    interaction = [(w - z) - (y - x) for x, y, z, w in zip(a, b, c, d, strict=True)]
    small = dict(cfg, groups=["C", "D"], pair=["C/normalized:1.8", "D/normalized:1.8"])
    result.update(interactionBySeed=interaction, interaction=statistics.mean(interaction),
                  smallBatchArchitecture=cheaper_models(arms, small, .80)["comparisons"]["D"])
    return result


def omit_each_map(left, right):
    def without(rows, omitted):
        return statistics.mean(r["captures"] for r in rows if r["family"] and r["mapSeed"] != omitted)
    return {str(m): without(right, m) - without(left, m) for m in sorted(
        {r["mapSeed"] for r in left if r["family"]})}


def factorial_replay(arms, cfg, positive):
    primary = {g: group_stats(arms[g + "/normalized:1.8"], cfg) for g in cfg["groups"]}
    secondary = {g: group_stats(arms[g + "/adaptive:1.15"], cfg) for g in cfg["groups"]}
    a, b, c, d = (primary[g] for g in "ABCD")
    speed = timings(cfg, "A", "B")
    quality = retention(a, b)
    interaction = [(w - z) - (y - x) for x, y, z, w in zip(
        a["means"], b["means"], c["means"], d["means"], strict=True)]
    left, right = cfg["pair"]
    return dict(pairedDomain="family>0", primary=primary, secondary=secondary,
                **speed, **quality, hardGoals=[a["goals"], b["goals"]], hardLate=[a["late"], b["late"]],
                criterionMet=quality["retained"] and speed["medianTimeRatio"] <= .95 and positive,
                removeShaping=dict(prioritized=improvement(a, c), uniform=improvement(b, d)),
                interactionBySeed=interaction, interaction=statistics.mean(interaction),
                excludingMap=omit_each_map(arms[left], arms[right]),
                adaptiveWins=sum(secondary[g]["goals"] > primary[g]["goals"] for g in primary))
