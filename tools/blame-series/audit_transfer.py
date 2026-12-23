"""Независимая сверка открытой части раунда без Unity и личной базы."""
import argparse
import csv
import hashlib
import math
from itertools import product

from protocol_memory import registered_sections
from scientist_review import digest, read_json
from transfer_round import check, evaluation_targets, summarize, validate_hot, DOCS
from check_geometry import diagnose


def geometry_sensitivity(rows, cfg, evidence):
    results = [diagnose(case) for case in evidence["cases"]]
    check(results == evidence["results"] and [(r["family"], r["mapSeed"], r["start"]) for r in results]
          == [(f, m, start) for f, m in cfg["maps"] for start in cfg["starts"]],
          "Не совпала геометрия, карта или старт")
    excluded = {(r["mapSeed"], r["start"]) for r in results if r["unreachable"]}
    keep = [r for r in rows if (r["mapSeed"], r["start"]) not in excluded]
    check({r["family"] for r in keep} == {0, 1, 2}, "После исключения отсутствует семейство карт")
    other = summarize(keep, cfg)
    return dict(excluded=len(excluded), conditions=len(results), rows=len(keep),
                hardPerArm=sum(r["arm"] == cfg["pair"][0] and r["family"] != 0 for r in keep),
                hardGoals=other["hardGoals"], hardLate=other["hardLate"], wins=other["improvedSeeds"],
                meanDifference=other["meanDifference"], interval95=other["interval95"],
                criterionMet=other["criterionMet"])


def read_cases(csv_path, cfg):
    groups = cfg.get("groups", ["n3", "n12"])
    targets = evaluation_targets(cfg)
    models = [(g + "/" + mode, seed) for g, mode, seed in product(
        groups, cfg["modes"], cfg["trainingSeeds"]) if mode != "uniform"] + [("uniform", 0)]
    expected = {(arm, seed, f, m, start)
                for (arm, seed), (f, m), start in product(models, cfg["maps"], cfg["starts"])}
    check(len(expected) == len(models) * len(cfg["starts"]) * len(cfg["maps"])
          and len(set(cfg["trainingSeeds"])) == len(cfg["trainingSeeds"]) == 6 and cfg["horizon"] == 20000,
          "Неоднозначные условия сравнения")
    with csv_path.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    for row in rows:
        for field in ("trainSeed", "family", "mapSeed", "start", "policySeed", "captures", "first128",
                      "after128", "tailCaptures", "stationarySteps", "maxStationaryRun", "stationaryTail"):
            row[field] = int(row[field])
        row["bins"] = list(map(int, row["bins"].split()))
        if "evaluationTargets" in cfg:
            row["targetCount"] = int(row["targetCount"])
            check(row["targetCount"] == targets, "Иное число целей в заезде")
        if "adaptive" in cfg:
            for field in ("hotSteps", "hotSwitches", "hotCaptures"):
                row[field] = int(row[field])
            if "yokedOffset" not in cfg or "/yoked:" not in row["arm"]:
                validate_hot(row, cfg, "/adaptive:" in row["arm"])
        if "yokedOffset" in cfg:
            from yoked_study import parse_row
            parse_row(row)
        if "recoveryPause" in cfg:
            from recovery import read_recovery
            read_recovery(row)
        key = (row["arm"], row["trainSeed"], row["family"], row["mapSeed"], row["start"])
        check(key in expected, "Лишнее или повторное условие проверки")
        expected.remove(key)
        model = (groups[0], cfg["trainingSeeds"][0]) if row["arm"] == "uniform" else (
                 row["arm"].split("/")[0], row["trainSeed"])
        if "inputEncodings" in cfg:
            from input_signal import check_encoding
            check_encoding(cfg, model[0], row["inputEncoding"])
        check(cfg["weights"][f"{model[0]}-seed{model[1]}.gz"] == row["checkpointSha256"]
              and row["policySeed"] == (cfg["policySeed"] + row["start"]) % 2**32,
              "Нарушена привязка к весам или потоку выбора")
        check(len(row["bins"]) == 40 and 0 <= min(row["bins"]) <= max(row["bins"]) <= 500 * targets
              and sum(row["bins"]) == row["captures"]
              and sum(row["bins"][-10:]) == row["tailCaptures"] and 0 <= row["first128"] <= min(128 * targets, row["bins"][0])
              and row["first128"] + row["after128"] == row["captures"], "Нарушена арифметика окон")
        check(0 <= row["stationaryTail"] <= row["maxStationaryRun"] <= row["stationarySteps"] <= cfg["horizon"]
              and len(row["traceSha256"]) == 64 and len(bytes.fromhex(row["traceSha256"])) == 32
              and row["traceSha256"] != "0"*64,
              "Неверная запись траектории")
    check(not expected, "Пропущены условия проверки")
    return rows


def audit(number):
    folder = DOCS / f"review-{number:03}"
    reg = read_json(folder / "registration.json")
    status = read_json(folder / "status.json")
    check(reg["round"] == number and reg["format"] == "transfer-v1", "Другая серия или номер раунда")
    check(digest(folder / "registration.json") == status["registration"], "Регистрация изменилась")
    check(status["phase"] == "completed" and set(status["outputs"]) == {"word", "ai_handoff", "channel_post"}
          and reg["forecasts"] == number - 1, "Отчёт ещё не завершён")
    verification = folder / "verification.json"
    hashes = read_json(verification)
    check(digest(verification) == status["verification"] and digest(folder / "Заезды.csv") == hashes["cases.csv"]
          and digest(folder / "Итог.json") == hashes["conclusion.json"], "Изменились опубликованные данные")
    text = (DOCS / f"round-{number:03}-preregistration.md").read_text(encoding="utf-8")
    check(hashlib.sha256(text.encode("utf-8")).hexdigest() == reg["files"]["protocol.md"],
          "Первоначальный протокол изменился")
    forecast, _ = registered_sections(text, status, number)
    if number >= 21:
        from forecast_binding import bind_forecasts
        from forecast_errors import POINTS
        bind_forecasts(number, forecast, reg, POINTS.get(number))
    if number != 12:
        design = read_json(folder / "design.json")
        check(digest(folder / "design.json") == reg["designSha256"] and all(reg[k] == v for k, v in design.items()),
              "Настройки отличаются от исходного дизайна")
        train = read_json(folder / "Обучение.json")
        if 35 <= number <= 40:
            from layout_isolation import audit_layout
            data = folder / "Разделение карт.json"
            check(digest(data) == status["isolation"], "Сводка геометрии изменена")
            audit_layout(reg, read_json(data))
        if number in (35, 36):
            from replay_routing import audit_replay
            report = folder / "Повтор обучения.json"
            check(digest(report) == status["trainingReplay"], "Изменился отчёт повторного обучения")
            audit_replay(read_json(report), reg, train)
        if "stages" in reg:
            from stage_selection import validate_selection
            from stage_training import check_public_training
            reports = validate_selection(reg, folder, local=False)
            check_public_training(reg, reports, train)
        elif "probe" in reg:
            from short_probe import check_receipt, validate_screen
            validate_screen(reg, folder, local=False)
            check_receipt(reg)
        if "sourceGroups" in reg:
            from frozen_transfer import validate_sources
            check(train == validate_sources(reg, local=False), "Нарушена связь с исходными весами")
        if "sourceRound" in reg:
            origin = DOCS / f"review-{reg['sourceRound']:03}"
            prior = read_json(origin / "registration.json")
            check(digest(origin / "registration.json") == reg["sourceRegistration"] and
                  reg["trainingDatabase"] == prior["trainingDatabase"] and all(
                  prior["weights"][k] == v for k, v in reg["weights"].items()),
                  "Нет связи с исходными весами")
            check(train == [r for r in read_json(origin / "Обучение.json") if r["model"] in reg["profileHashes"]],
                  "Данные о замороженных моделях изменились")
        if "mapSelection" in reg:
            selected = folder / "Отбор карт.json"
            sample = read_json(selected)
            check(sample.get("targetCount", 3) == evaluation_targets(reg)
                  and all(r["initial"] == evaluation_targets(reg) for r in sample["results"]),
                  "При отборе карт было другое число целей")
            check(digest(selected) == reg["mapSelection"] and sample["selected"] == reg["maps"]
                  and sample["starts"] == reg["starts"], "Не совпала выборка карт")
            pool = [[f, sample["first"] + f * sample["pool"] + i] for f in range(3) for i in range(sample["pool"])]
            check([(r["family"], r["mapSeed"], r["start"]) for r in sample["results"]]
                  == [(f, m, start) for f, m in pool for start in reg["starts"]], "Пропуски в исходных данных карт")
            excluded = {r["mapSeed"] for r in sample["results"] if r["unreachable"]}
            check(sorted(excluded) == sample["rejected"] and reg["maps"] == [m for family in range(3)
                  for m in [p for p in pool if p[0] == family and p[1] not in excluded][:sample["perFamily"]]],
                  "Нарушен порядок отбора карт")
        check(len(train) == len(reg["weights"]) and len({r["model"] for r in train}) == len(train),
              "Повторы или пропуски обучения")
        for r in train:
            group, suffix = r["model"].rsplit("-seed", 1)
            if "inputEncodings" in reg:
                from input_signal import check_encoding
                check_encoding(reg, group, r.get("inputEncoding"))
            if "samplingSeeds" in reg:
                check(r["samplingSeed"] == reg["samplingSeeds"][suffix], "Неверное зерно выборки")
            if "sourceRound" not in reg and "HiddenLayers" in reg["profiles"][group]:
                from network_depth import geometry
                expected = geometry(reg["profiles"][group]["HiddenLayers"])["parameters"]
                check(r["parameterCount"] == expected, "Неверное число параметров сети")
            if "replayDrawsPerStep" in reg:
                from paired_training import verify_draws
                settings = {"GradientSteps": 1, **reg["defaults"]}
                settings.update(reg["profiles"][group])
                verify_draws(reg, settings, r, group)
            check(r["model"].endswith("-seed" + str(r["seed"])) and r["seed"] in reg["trainingSeeds"]
                  and math.isfinite(r["trainMs"]) and r["trainMs"] > 0 and r["parameterCount"] > 0
                  and r["totalUpdates"] > 0 and r["completedEpisodeCaptures"] >= 0
                  and r["checkpointSha256"] == reg["weights"][r["model"] + ".gz"]
                  and r["trainMs"] == reg["trainMs"][r["model"]] and r["steps"] == reg["steps"],
                  "Неверная запись обучения")
    for item in status["outputs"].values():
        file = DOCS.parents[1] / item["path"]
        check(file.resolve().is_relative_to(folder.resolve()) and digest(file) == item["sha256"],
              "Изменился материал отчёта")
    rows = read_cases(folder / "Заезды.csv", reg)
    result = summarize(rows, reg)
    check(result == read_json(folder / "Итог.json"), "Решение расходится с таблицей")
    if number == 14:
        sensitivity = geometry_sensitivity(rows, reg, read_json(folder / "Геометрия.json"))
        check(sensitivity == read_json(folder / "Чувствительность.json"), "Повторная оценка не совпадает")
        print("Исключено сочетаний карты и старта", sensitivity["excluded"],
              "дельта на остальных сложных", round(sensitivity["meanDifference"], 2))
    print(f"Раунд {number:03}. Проверено заездов {len(rows)}, выполнен критерий: {result['criterionMet']}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("round", type=int, nargs="+")
    for n in parser.parse_args().round:
        audit(n)
