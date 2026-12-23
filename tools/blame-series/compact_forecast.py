"""Прогноз 041–042 строго по данным, доступным при общей регистрации после 040."""
import json
from statistics import mean

from control_forecast import report
from transfer_round import check, digest, read_json, DOCS


def previous(number):
    folder = DOCS / f"review-{number:03}"
    path = folder / "Итог.json"
    check(digest(folder / "verification.json") == read_json(folder / "status.json")["verification"]
          and digest(path) == read_json(folder / "verification.json")["conclusion.json"],
          "Изменились измерения до регистрации")
    return read_json(path)


def estimates(n, history):
    check(n in (41, 42), "Укажите проверяемую плотность")
    a = history["three" if n == 41 else "one"]
    check(a["sources"] == [x + n - 41 for x in (19, 23, 25, 27, 31, 33, 35)],
          "Вместо прежних семи задач использованы другие данные")
    source = previous(n - 8)["primary"]
    old = previous(n - 2)["recovery"]
    anchor = [previous(i)["recovery"]["A"] for i in [n - 12, n - 4, n - 2]]

    def relative(x, y):
        return x["goals"] / y["goals"], (144 - x["late"]) / (144 - y["late"])

    def change(x):
        return relative(x["adaptive"], x["control"])

    # Переносим отношение счёта и отношение числа поздних неудач раздельно.
    k, f = [mean(values) for values in zip(*(change(z) for z in anchor), strict=True)]

    def fixed(g):
        original = relative(source[g], source["A"])
        repeated = relative(old[g]["control"], old["A"]["control"])
        s, l = [mean(pair) for pair in zip(original, repeated, strict=True)]
        return [a["mean"] * s, 144 - (144 - a["late"]) * l]

    def adaptive(g):
        s, late = fixed(g)
        x, y = change(old[g]), change(old["A"])
        return [s * k * x[0] / y[0], 144 - (144 - late) * f * x[1] / y[1]]

    def interpolate(fn):
        return [(4 * x + 3 * y) / 7 for x, y in zip(fn("D"), fn("C"), strict=True)]

    values = [[a["mean"], a["late"]], [a["mean"] * k, 144 - (144 - a["late"]) * f],
              fixed("D"), adaptive("D"), interpolate(fixed), interpolate(adaptive)]
    check(all(0 <= late <= 144 and score >= 0 for score, late in values), "Прогноз вне допустимых границ")
    return dict(rows=[[round(x) for x in row] for row in values],
                meanRatio=k, failureRatio=f, sources=a["sources"], values=values)


def forecasts():
    history = report(36)["nextForecasts"]
    return [estimates(n, history) for n in (41, 42)]


if __name__ == "__main__":
    print(json.dumps(forecasts(), indent=2))
