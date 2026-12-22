"""Найти самый дешёвый план из уже измеренных моделей при ограничениях в каждой задаче."""
import argparse
import itertools
import json
import statistics

from audit_transfer import audit, read_cases
from paired_training import group_stats, retention
from scientist_review import read_json
from transfer_round import check, DOCS


def measure(rows, model, cfg):
    arm = model + "/normalized:1.8"
    relevant = [r for r in rows if r["arm"] == arm]
    stats = group_stats(relevant, cfg)
    def mean(label, family):
        return statistics.mean(r["captures"] for r in rows if r["arm"] == label and r["family"] == family)
    stats["beatsUniform"] = all(mean(arm, f) > mean("uniform", f) for f in (0, 1, 2))
    return stats


def quality(reference, candidate):
    """Все доли определяются внутри одного домена. Отношения относятся к суммам равных выборок."""
    check(reference["goals"] > 0 and reference["allGoals"] > 0, "Контроль должен иметь ненулевой счёт")
    gates = retention(reference, candidate)
    count = reference["count"]
    return dict(allRatio=candidate["allGoals"] / reference["allGoals"],
                hardRatio=candidate["goals"] / reference["goals"],
                latePP=100 * (candidate["late"] - reference["late"]) / count,
                activePP=100 * (candidate["active"] - reference["active"]) / (40 * count),
                preservedSeeds=gates["preservedSeeds"], beatsUniform=candidate["beatsUniform"],
                accepted=gates["retained"] and candidate["beatsUniform"])


def costs(models, seeds, training_ms):
    """Один и тот же результат обучения используется повторно без оплаты второго обучения."""
    unique = sorted(set(models))
    costs_ms = [sum(training_ms[f"{g}-seed{s}"] for g in unique) for s in seeds]
    check(costs_ms and min(costs_ms) > 0, "Требуются положительные времена каждой пары")
    return costs_ms


def enumerate_plans(tasks, controls, seeds, times):
    check(len(tasks) == len(controls) > 0 and len(set(seeds)) == len(seeds) == 6, "Нужны шесть пар")
    budget = costs(controls, seeds, times)
    comparisons = [{k: quality(task[ref], task[k]) for k in task}
                   for task, ref in zip(tasks, controls, strict=True)]
    plans = []
    for group in itertools.product(*(sorted(task) for task in tasks)):
        time = costs(group, seeds, times)
        ratios = [x / y for x, y in zip(time, budget, strict=True)]
        items = [q[k] for q, k in zip(comparisons, group, strict=True)]
        floor = min(min(item["allRatio"], item["hardRatio"]) for item in items)
        plans.append(dict(models=list(group), trainings=len(set(group)), costRatio=statistics.median(ratios),
                          pairedRatios=ratios, minimumRatio=floor, accepted=all(q["accepted"] for q in items)))
    feasible = [p for p in plans if p["accepted"]]
    return dict(controls=list(controls), comparisons=comparisons, plans=plans,
                cheapest=min(feasible, key=lambda p: p["costRatio"]) if feasible else None)


def linked(regs):
    a, b = regs
    check((a["round"], b["round"]) == (21, 22) and (a["evaluationTargets"], b["evaluationTargets"]) == (1, 3),
          "Перепутаны задачи проверки")
    for key in ("groups", "trainingSeeds", "maps", "starts", "policySeed", "modes", "horizon",
                "sourceRegistrations", "sourceGroups", "trainMs", "trainingDatabases", "weights", "dll"):
        check(a[key] == b[key], f"Нет парного соответствия по полю {key}")
    check(len(a["weights"]) == len(set(a["weights"].values())) == 48, "Нужны 48 разных снимков")


def build():
    regs, tasks = [], []
    for n in (21, 22):
        audit(n)
        folder = DOCS / f"review-{n:03}"
        cfg = read_json(folder / "registration.json")
        regs.append(cfg)
        cases = read_cases(folder / "Заезды.csv", cfg)
        tasks.append({g: measure(cases, g, cfg) for g in cfg["groups"]})
    linked(regs)
    return enumerate_plans(tasks, ("oneA", "threeA"), regs[0]["trainingSeeds"], regs[0]["trainMs"])


def fmt(value):
    return f"{100 * value:.1f}".replace(".", ",") + " %"


def markdown(report):
    plans = report["plans"]
    single = [p for p in plans if p["trainings"] == 1]
    viable = [p for p in plans if p["accepted"]]
    best = report["cheapest"]
    common = max(single, key=lambda p: p["minimumRatio"])
    check(best is not None, "В таблице не прошёл даже исходный контроль")
    lines = ["# Одна сеть или две. Цена покрытия обеих задач", "",
             "Дополнительный разбор уже завершённых [021](round-021.md) и [022](round-022.md). "
             "Критерии каждого исходного опыта остаются прежними. Здесь меняется контроль. "
             "В обеих задачах все варианты сравниваются с широкой сетью A, обученной специально для данной задачи.", "",
             "В начале имени one или three показывает число целей при обучении. "
             "A и B имеют пакет 32, C и D — 16. Слои A и C имеют по 64 нейрона. В B и D первый слой уменьшен до 40.", "",
             "## Если учить только одну сеть", "",
             "| Сеть | Время | Одна цель, все | Сложные | Три цели, все | Сложные | Худшая доля | Прошла |",
             "| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |"]
    for p in single:
        name = p["models"][0]
        a, b = [v[name] for v in report["comparisons"]]
        values = [p["costRatio"], a["allRatio"], a["hardRatio"], b["allRatio"], b["hardRatio"], p["minimumRatio"]]
        lines.append("| " + name + " | " + " | ".join(map(fmt, values)) +
                     (" | Да |" if p["accepted"] else " | Нет |"))
    lines += ["", f"Наибольшая из худших долей у {common['models'][0]} — **{fmt(common['minimumRatio'])}**. "
              "Берём минимум по двум задачам и двум наборам карт. Это четыре связанных отношения средних. "
              "За 100 % во времени принято суммарное время двух отдельных обучений A. "
              "Одна сеть обучается один раз и используется дважды.", "",
              "## Если разрешить разные сети", "",
              f"Проверили все {len(plans)} варианта выбора сети для двух задач. "
              f"Число вариантов, прошедших все условия, — {len(viable)}. Самый дешёвый из них — "
              f"**{best['models'][0]}** при одной цели и **{best['models'][1]}** при трёх. "
              f"Его время — {fmt(best['costRatio'])} от двух A, экономия {fmt(1 - best['costRatio'])}.", "",
              "| Одна цель | Три цели | Время | Худшая доля счёта |", "| --- | --- | ---: | ---: |"]
    for p in sorted(viable, key=lambda item: item["costRatio"]):
        lines.append(f"| {p['models'][0]} | {p['models'][1]} | {fmt(p['costRatio'])} | {fmt(p['minimumRatio'])} |")
    lines += ["", "## Ограничения и пересчёт", "",
              "В каждой задаче нужны 90 % общего и сложного счёта, сохранение 90 % на сложных картах минимум в четырёх "
              "из шести пар, потери частоты позднего сбора и непустых окон не более пяти процентных пунктов каждой, "
              "а также превосходство над равномерным выбором по среднему счёту в каждом семействе. "
              "Время — медиана шести отношений сумм длительностей, с учётом только разных обучений в каждом блоке.", "",
              "Варианты сопоставлены после просмотра результатов. Вывод требует независимой проверки. "
              "Архитектура и обучение для задачи выбираются один раз для всех номеров. "
              "Метод не видит текущую карту и не выбирает лучшую инициализацию на каждом старте. "
              "Оценка времени относится к обучению на этой машине, без показов и стоимости хранения.", "",
              "[Все показатели и назначения](task-cost.json). Для проверки из корня проекта вызовите "
              "`python -B tools/blame-series/task_cost.py`. Пересчёт не требует локальных контрольных точек.", ""]
    return "\n".join(lines)


def verify(report, write=False):
    for name, body in (("task-cost.json", json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n"),
                       ("task-cost.md", markdown(report))):
        path = DOCS / name
        if write:
            path.write_text(body, encoding="utf-8", newline="\n")
        check(path.read_text(encoding="utf-8") == body, f"Устарел расчёт {name}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    result = build()
    verify(result, args.write)
    print("Схем", len(result["plans"]), "из них допущено", sum(p["accepted"] for p in result["plans"]))
