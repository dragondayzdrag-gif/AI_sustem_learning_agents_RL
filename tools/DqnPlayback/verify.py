"""Проверка протокола заездов E130. Python 3.10+, стандартная библиотека."""
import csv
import statistics
import sys
from pathlib import Path

# Средний счёт, число результативных отрезков, средний охват из 96 участков.
EXPECTED = {
    "G": (4.35, 16, 5.45),
    "R": (38.70, 410, 50.60),
    "E": (101.65, 226, 53.15),
    "N": (115.65, 138, 52.45),
    "S0.001": (410.70, 404, 74.45),
    "S0.003": (423.75, 757, 79.90),
    "B0.2": (43.80, 434, 53.25),
    "B0.001": (542.75, 529, 75.45),
    "B0.003": (474.00, 858, 84.50),
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def verify(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = [{k: v if k == "mode" else int(v) for k, v in row.items()}
                for row in csv.DictReader(stream)]
    require(len(rows) == 180, "Ожидается 9 режимов по 20 заездов")
    for row in rows:
        require(row["step"] == 4600000 and row["length"] == 25000, "Другой срез или длина")
        require(0 <= row["first500"] <= row["half"] <= row["score"], "Счёт уменьшился")
        require(0 <= row["active500"] <= min(50, row["score"]), "Ошибка счётчика отрезков")
        require(1 <= row["visited100"] <= 96 and row["visited100"] <= row["visited50"] <= 384,
                "Неверный охват арены")
    for mode, expected in EXPECTED.items():
        subset = [r for r in rows if r["mode"] == mode]
        require(sorted(r["seed"] for r in subset) == list(range(40001, 40021)), mode)
        mean = statistics.mean(r["score"] for r in subset)
        active = sum(r["active500"] for r in subset)
        area = statistics.mean(r["visited100"] for r in subset)
        require((mean, active, area) == expected, f"{mode}: пересмотрите результаты на этом компьютере")
    by_key = {(r["mode"], r["seed"]): r for r in rows}
    continuous = by_key["B0.003", 40008]
    best = by_key["B0.001", 40012]
    require((continuous["first500"], continuous["score"], continuous["active500"]) == (12, 510, 50),
            "Проверьте первый пример")
    require(best["score"] == max(r["score"] for r in rows if r["mode"] == "B0.001") == 1008,
            "Проверьте второй пример")
    print("Подтверждены 180 заездов, 9 режимов и оба примера E130.")


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
