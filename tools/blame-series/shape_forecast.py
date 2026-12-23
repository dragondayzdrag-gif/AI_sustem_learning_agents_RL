"""Воспроизвести зарегистрированные оценки 043 и 044 по истории до 042."""
import json
from statistics import mean

from compact_forecast import previous
from control_forecast import report
from transfer_round import check


def pair(n, history):
    check(n in (43, 44), "Нужны условия 043 или 044")
    prior = history["three" if n == 43 else "one"]
    sources = prior["sources"] + [n - 2]
    check(sources == [i + n - 43 for i in (19, 23, 25, 27, 31, 33, 35, 41)],
          "Изменился состав исходных обучений")
    shape = previous(n - 2)["recovery"]
    batch = previous(n - 6)["recovery"]
    early = previous(n - 12)["primary"]
    a = shape["A"]["control"]
    reference = [(7 * prior["mean"] + a["goals"] / 144) / 8,
                 144 - (7 * prior["late"] + a["late"]) / 8]

    def ratios(x, y):
        return [x["goals"] / y["goals"], (144 - x["late"]) / (144 - y["late"])]

    def average(pairs):
        return [mean(col) for col in zip(*pairs, strict=True)]

    def multiply(x, y):
        return [a * b for a, b in zip(x, y, strict=True)]

    def soften(x):
        # Одна шестёрка обучений. До нового наблюдения оставляем половину относительного отклонения.
        return [(1 + v) / 2 for v in x]

    anchors = [previous(j)["recovery"]["A"] for j in (n - 14, n - 6, n - 4, n - 2)]
    scale = average([ratios(r["adaptive"], r["control"]) for r in anchors])
    a_fixed, a_adapt = reference, multiply(reference, scale)
    b = soften(average([ratios(early["B"], early["A"]),
                        ratios(batch["B"]["control"], batch["A"]["control"])]))
    b_adapt = soften(ratios(batch["B"]["adaptive"], batch["A"]["adaptive"]))
    e = soften(ratios(shape["E"]["control"], shape["A"]["control"]))
    e_adapt = soften(ratios(shape["E"]["adaptive"], shape["A"]["adaptive"]))
    modes = [a_fixed, a_adapt, multiply(a_fixed, b), multiply(a_adapt, b_adapt),
             multiply(a_fixed, e), multiply(a_adapt, e_adapt)]
    modes += [multiply(modes[4], b), multiply(modes[5], b_adapt)]
    values = [[score, 144 - failed] for score, failed in modes]
    check(all(0 <= late <= 144 and score > 0 for score, late in values), "Прогноз вне допустимых границ")
    return dict(rows=[[round(x) for x in row] for row in values], sources=sources,
                meanRatio=scale[0], failureRatio=scale[1], values=values)


def forecasts():
    history = report(36)["nextForecasts"]
    return [pair(n, history) for n in (43, 44)]


if __name__ == "__main__":
    print(json.dumps(forecasts(), indent=2))
