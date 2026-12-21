"""Независимая сверка открытой части раунда без Unity и личной базы."""
import argparse
import csv
import json
from itertools import product
from pathlib import Path

from scientist_review import digest, read_json
from transfer_round import check, summarize, DOCS


def read_cases(csv_path, cfg):
    groups = cfg.get("groups", ["n3", "n12"])
    models = [(g + "/" + mode, seed) for g, mode, seed in product(
        groups, cfg["modes"], cfg["trainingSeeds"]) if mode != "uniform"] + [("uniform", 0)]
    expected = {(arm, seed, f, m, start)
                for (arm, seed), (f, m), start in product(models, cfg["maps"], cfg["starts"])}
    with csv_path.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    for row in rows:
        for field in ("trainSeed", "family", "mapSeed", "start", "policySeed", "captures", "first128",
                      "after128", "tailCaptures", "stationarySteps", "maxStationaryRun", "stationaryTail"):
            row[field] = int(row[field])
        row["bins"] = list(map(int, row["bins"].split()))
        key = (row["arm"], row["trainSeed"], row["family"], row["mapSeed"], row["start"])
        check(key in expected, "Лишнее или повторное условие проверки")
        expected.remove(key)
        model = (groups[0], cfg["trainingSeeds"][0]) if row["arm"] == "uniform" else (
                 row["arm"].split("/")[0], row["trainSeed"])
        check(cfg["weights"][f"{model[0]}-seed{model[1]}.gz"] == row["checkpointSha256"]
              and row["policySeed"] == (cfg["policySeed"] + row["start"]) % 2**32,
              "Нарушена привязка к весам или потоку выбора")
        check(len(row["bins"]) == 40 and min(row["bins"]) >= 0 and sum(row["bins"]) == row["captures"]
              and sum(row["bins"][-10:]) == row["tailCaptures"] and 0 <= row["first128"] <= row["bins"][0]
              and row["first128"] + row["after128"] == row["captures"], "Нарушена арифметика окон")
        check(0 <= row["stationaryTail"] <= row["maxStationaryRun"] <= row["stationarySteps"] <= cfg["horizon"]
              and len(bytes.fromhex(row["traceSha256"])) == 32 and row["traceSha256"] != "0"*64,
              "Неверная запись траектории")
    check(not expected, "Пропущены условия проверки")
    return rows


def audit(number):
    folder = DOCS / f"review-{number:03}"
    reg = read_json(folder / "registration.json")
    status = read_json(folder / "status.json")
    check(reg["round"] == number and reg["format"] == "transfer-v1", "Другая серия или номер раунда")
    check(digest(folder / "registration.json") == status["registration"], "Регистрация изменилась")
    text = (DOCS / f"round-{number:03}-preregistration.md").read_text(encoding="utf-8")
    check(status["forecast"] in text and status["support_criterion"] in text, "Не совпали прогноз и критерий")
    if number != 12:
        design = read_json(folder / "design.json")
        check(digest(folder / "design.json") == reg["designSha256"] and all(reg[k] == v for k, v in design.items()),
              "Настройки отличаются от исходного дизайна")
        train = read_json(folder / "Обучение.json")
        check(len(train) == len(reg["weights"]) and len({r["model"] for r in train}) == len(train),
              "Повторы или пропуски обучения")
        for r in train:
            check(r["checkpointSha256"] == reg["weights"][r["model"] + ".gz"]
                  and r["trainMs"] == reg["trainMs"][r["model"]] and r["steps"] == reg["steps"],
                  "Неверная запись обучения")
    for item in status["outputs"].values():
        file = DOCS.parents[1] / item["path"]
        check(file.resolve().is_relative_to(folder.resolve()) and digest(file) == item["sha256"],
              "Изменился материал отчёта")
    rows = read_cases(folder / "Заезды.csv", reg)
    result = summarize(rows, reg)
    check(result == read_json(folder / "Итог.json"), "Решение расходится с таблицей")
    print(f"Раунд {number:03}. Проверено заездов {len(rows)}, выполнен критерий: {result['criterionMet']}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("round", type=int, nargs="+")
    for n in parser.parse_args().round:
        audit(n)
