"""Ошибки записанных до обучения численных ожиданий. Строки зависимы."""
import argparse
import json
import statistics

from audit_transfer import read_cases
from forecast_binding import bind_forecasts
from protocol_memory import registered_sections
from scientist_review import read_json
from transfer_round import check, DOCS

# Ручная транскрипция из разделов «Прогноз до просмотра результатов».
# Для неназванных величин не подставляем прогноз, в том числе для двух сетей 017.
POINTS = {
    12: [("n3/normalized:0.65", 300, 65)],
    13: [("compact/normalized:0.65", 150, 45)],
    14: [("single/normalized:1.15", 100, 24), ("varied/normalized:1.15", 125, 32)],
    15: [("wide/normalized:1.15", 120, 50), ("wide/adaptive:1.15", 115, 75),
         ("wide/normalized:1.8", 100, 80)],
    16: [("A", 160, 80), ("B", 155, 78), ("C", 70, 55), ("D", 65, 50)],
    17: [("wide", 165, 80), ("balanced", 150, 75), ("expand", 145, None), ("narrow", 115, None)],
    18: [("A", 150, 85), ("B", 145, 82), ("C", 120, 70)],
    19: [("A", 150, 90), ("B", 140, 100), ("C", 145, 88), ("D", 130, 94)],
    20: [("A", 38, 55), ("B", 34, 50), ("C", 30, 44), ("D", 25, 38)],
    21: [("oneA", 85, 88), ("oneB", 85, 86), ("oneC", 80, 82), ("oneD", 55, 70),
         ("threeA", 70, 77), ("threeB", 60, 72), ("threeC", 65, 76), ("threeD", 58, 71)],
    22: [("threeA", 170, 92), ("threeB", 145, 88), ("threeC", 150, 92), ("threeD", 155, 98),
         ("oneA", 130, 82), ("oneB", 130, 82), ("oneC", 120, 80), ("oneD", 95, 72)],
    23: [("A", 160, 92), ("B", 130, 84), ("C", 165, 94), ("D", 195, 105)],
    24: [("A", 80, 83), ("B", 65, 75), ("C", 84, 84), ("D", 107, 94)],
    25: [("A", 155, 90), ("B", 130, 95), ("C", 128, 88), ("D", 125, 97)],
    26: [("A", 84, 85), ("B", 86, 87), ("C", 80, 86), ("D", 64, 81)],
    27: [("full", 165, 92), ("early", 148, 88), ("delayed", 154, 90)],
    28: [("full", 95, 78), ("early", 83, 75), ("delayed", 90, 77)],
    29: [("A/normalized:1.8", 105, 65), ("A/adaptive:1.8", 118, 87), ("A/normalized:6", 73, 89)],
    30: [("A/normalized:1.8", 65, 50), ("A/adaptive:1.8", 71, 67), ("A/normalized:6", 39, 76)],
}


def for_round(number):
    folder = DOCS / f"review-{number:03}"
    reg = read_json(folder / "registration.json")
    text = (DOCS / f"round-{number:03}-preregistration.md").read_text(encoding="utf-8")
    forecast, _ = registered_sections(text, read_json(folder / "status.json"), number)
    rows = read_cases(folder / "Заезды.csv", reg)
    if "stages" in reg:
        from stage_selection import selected_rows
        rows = list(selected_rows(rows, reg))
    results = []
    for arm, expected, late in bind_forecasts(number, forecast, reg, POINTS.get(number)):
        if "/" not in arm:
            arm += "/normalized:1.8"
        if number <= 20:
            check(str(expected) in forecast and (late is None or str(late) in forecast), "Проверьте транскрипцию")
        hard = number >= 14
        subset = [r for r in rows if r["arm"] == arm and (not hard or r["family"] != 0)]
        n = len(subset)
        check(n == {12: 72, 13: 108, 14: 72}.get(number, 144), "Неверная область прогноза")
        mean = statistics.mean(r["captures"] for r in subset)
        actual = sum(r["tailCaptures"] >= 2 for r in subset)
        results.append(dict(number=number, arm=arm, domain="hard" if hard else "all", cases=n,
                            forecastMean=expected, actualMean=mean, errorMean=mean - expected,
                            forecastLate=late, actualLate=actual,
                            errorLatePP=(actual - late) * 100 / n if late is not None else None))
    return results


def describe(rows, field):
    errors = [r[field] for r in rows if r[field] is not None]
    return dict(count=len(errors), mae=statistics.mean(map(abs, errors)),
                medianAbsoluteError=statistics.median(map(abs, errors)),
                bias=statistics.mean(errors), overestimates=sum(v < 0 for v in errors),
                underestimates=sum(v > 0 for v in errors))


def evaluate(through):
    results = [r for n in range(12, through + 1) for r in for_round(n)]
    return dict(through=through, rows=results, score=describe(results, "errorMean"),
                latePP=describe(results, "errorLatePP"))


def reference_table(through=20, from_number=12):
    """Один фиксированный диапазон, с неизменным заголовком у первой таблицы."""
    check(12 <= from_number <= through, "Пустой или недопустимый диапазон прогнозов")
    title = "## Сверка точечных прогнозов с измерениями"
    if from_number > 12:
        title += f" за {from_number:03}–{through:03}"
    lines = [title, "",
             "Каждая строка — один режим. Одни и те же сети и карты могут участвовать в нескольких строках. "
             "Критерии заданы в предрегистрациях соответствующих раундов. "
             "Отдельно оценивать величину ошибки и прохождение порога.", "",
             "| Раунд | Режим | Карты | Прогноз целей | Факт | Прогноз поздних | Факт поздних | Заезды |",
             "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |"]
    for row in (r for n in range(from_number, through + 1) for r in for_round(n)):
        area = "сложные" if row["domain"] == "hard" else "все"
        late = row["forecastLate"] if row["forecastLate"] is not None else "—"
        actual = f"{row['actualMean']:.2f}".replace(".", ",")
        lines.append(f"| {row['number']:03} | {row['arm']} | {area} | {row['forecastMean']} | {actual} | "
                     f"{late} | {row['actualLate']} | {row['cases']} |")
    lines += ["", "Поздний успех — не менее двух целей за последние 5 000 из 20 000 ходов. "
              "Прочерк означает отсутствие численного прогноза. У каждой строки собственный знаменатель. "
              "Счёт и число поздних успехов проверять отдельно, даже если итоговое решение уже известно."]
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("through", type=int)
    args = parser.parse_args()
    print(json.dumps(evaluate(args.through), ensure_ascii=False, indent=2))
