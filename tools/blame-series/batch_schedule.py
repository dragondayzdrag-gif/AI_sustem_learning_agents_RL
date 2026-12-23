"""Бюджет смены пакета и сопоставление разных порядков при равном числе примеров."""
import statistics

from paired_training import cheaper_models, omit_each_map, schedule, timings
from transfer_round import check, paired_interval


SWITCH = 41472
GROUPS = {"A": (32, 32), "B": (24, 24), "C": (16, 32), "D": (32, 16)}
PLANS = {g: f"{a}-{b}" for g, (a, b) in GROUPS.items() if a != b}


def design_fields():
    profiles = {g: dict(HiddenLayers=[64, 64], BatchSize=first,
                        Notes="blame-batch-v1:" + PLANS[g] if g in PLANS else "")
                for g, (first, last) in GROUPS.items()}
    return dict(batchPlans=dict(PLANS), batchSwitchStep=SWITCH, profiles=profiles,
                forecastArms=[g + "/normalized:1.8" for g in GROUPS],
                pair=["A/normalized:1.8", "C/normalized:1.8"])


def verify_plan(cfg, settings, summary, group, full):
    """Совпасть должны фактический расход, расписание, метка сборки и исходный профиль."""
    from train_transfer import design

    number = cfg.get("round")
    check(type(number) is int and number in (31, 32, 37, 38), "Неверный раунд проверки пакетов")
    source = {37: 31, 38: 32}.get(number)
    if source is None:
        check("sourceRound" not in cfg, "Исходное обучение не должно ссылаться на готовые веса")
    else:
        check(type(cfg.get("sourceRound")) is int and cfg["sourceRound"] == source,
              "Не совпал источник весов для проверки отбора")

    # При переносе сохраняются все параметры обучения. Пара и прогнозы относятся к новой оценке.
    training = design(source or number)
    training_fields = ("groups", "trainingSeeds", "orders", "samplingSeeds", "defaults",
                       "profiles", "batchPlans", "batchSwitchStep")
    check(group in GROUPS and cfg["steps"] == 81920 and cfg["replayDrawsPerStep"] == 32
          and all(cfg.get(k) == training[k] for k in training_fields), "Нарушен план сравнения пакетов")
    evaluation = design(number) if source else training
    check(all(cfg.get(k) == evaluation[k] for k in ("pair", "forecastArms", "modes"))
          and (source is None or type(cfg.get("evaluationTargets")) is int
               and cfg["evaluationTargets"] == training["defaults"]["TargetCount"]),
          "Не совпали условия оценки или группы прогнозов")
    profile = {**training["defaults"], **training["profiles"][group]}
    check(all(type(settings.get(k)) is type(v) and settings[k] == v for k, v in profile.items()) and
          (settings["GradientSteps"], settings["TrainEvery"], settings["WarmupSteps"],
           settings["TargetUpdateInterval"]) == (1, 4, 1028, 250), "Неверные параметры обновлений")
    before = schedule(settings, SWITCH)
    half = before["updates"]
    check(half == 10112 and full["updates"] == 2 * half and full["copies"] == list(range(2024, 81025, 1000)),
          "В двух частях обучения разное число обновлений или изменены копирования")
    examples = before["examples"] + (full["updates"] - half) * GROUPS[group][1]
    check(examples == (647168 if group == "A" else 485376), "Не выдержан бюджет примеров")
    fields = ("batchPlan", "batchSwitchStep", "batchExamples")
    if group in PLANS:
        check(tuple(summary.get(k) for k in fields) == (PLANS[group], SWITCH, examples),
              "Сводка не подтверждает порядок смены пакета")
    else:
        check(not any(k in summary for k in fields), "Лишние поля смены постоянного пакета")
    return examples


def relative_advantage(base, candidate, timing):
    """Дополнительный вопрос о выгоде порядка при одном и том же числе примеров."""
    check(base["count"] == candidate["count"] == 144 and
          len(base["totals"]) == len(candidate["totals"]) == 6, "Неполная пара режимов")
    paired = [j - i for i, j in zip(base["totals"], candidate["totals"], strict=True)]
    differences = [x / 24 for x in paired]
    wins = sum(d > 0 for d in paired)
    criteria = dict(hard=base["goals"] > 0 and candidate["goals"] * 20 >= base["goals"] * 21,
                    all=base["allGoals"] > 0 and candidate["allGoals"] * 20 >= base["allGoals"] * 19,
                    late=20 * (base["late"] - candidate["late"]) <= 144,
                    active=20 * (base["active"] - candidate["active"]) <= 5760,
                    wins=wins >= 4, time=timing["medianTimeRatio"] <= 1.05)
    return dict(**timing, differences=differences, meanDifference=statistics.mean(differences),
                interval95=paired_interval(differences), improvedSeeds=wins, thresholds=criteria,
                criterionMet=all(criteria.values()))


def outcomes(arms, cfg):
    check(cfg["groups"] == list(GROUPS) and all(cfg.get(k) == v for k, v in design_fields().items()),
          "Нарушена регистрация режимов")
    result = cheaper_models(arms, cfg, .85)
    contrasts = {}
    for control, candidate in ("BC", "DC", "BD"):
        effect = relative_advantage(result["primary"][control], result["primary"][candidate],
                                    timings(cfg, control, candidate))
        effect["excludingMap"] = omit_each_map(arms[control + "/normalized:1.8"],
                                               arms[candidate + "/normalized:1.8"])
        contrasts[f"{candidate}-{control}"] = effect
    result.update(equalBudget=contrasts, increasingPreferred=all(
        contrasts[key]["criterionMet"] for key in ("C-B", "C-D")))
    return result
