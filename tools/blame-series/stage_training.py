"""Ступени обучения с неизменяемыми исходными снимками и проверяемой цепочкой отчётов."""
import hashlib
import json
import math
import re
import shutil
import sqlite3
import subprocess
import time
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from scientist_review import digest
from transfer_round import check, publish_new, save


_SUMS = ("updates", "extraReplayDraws", "episodeCount", "successfulEpisodes",
         "completedEpisodeCaptures", "completedEpisodeReturnSum", "trainMs")
_COUNTS = ("initialSteps", "steps", "totalUpdates", "totalEpisodes", "replayCount",
           "updates", "extraReplayDraws", "episodeCount", "successfulEpisodes",
           "completedEpisodeCaptures", "parameterCount", "checkpointBytes", "nStep", "replayDrawsPerStep")
_NUMBERS = ("completedEpisodeReturnSum", "trainMs", "epsilon", "lastLoss", "lastTdError")


def _unique(items):
    obj = dict(items)
    check(len(obj) == len(items), "Повтор ключа в JSON ступени")
    return obj


def _finite(value):
    check(math.isfinite(float(value)), "Неконечное число в JSON ступени")
    return float(value)


def _parse(text):
    obj = json.loads(text, object_pairs_hook=_unique, parse_float=_finite, parse_constant=_finite)
    check(type(obj) is dict, "Ожидается объект JSON ступени")
    return obj


def _plain(path):
    check(path.absolute() == path.resolve(), f"Ссылка в пути к {path.name}")
    return path


def _raw(path):
    check(_plain(path).is_file(), f"Нет файла {path.name}")
    return path.read_bytes().decode("utf-8")


def _sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _hash(value):
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value) is not None


def _verify_file(path, expected):
    check(_plain(path).is_file() and _hash(expected) and digest(path) == expected,
          f"Не совпал SHA-256 файла {path.name}")


def _int32(value):
    return type(value) is int and -(2 ** 31) <= value < 2 ** 31


def _order(cfg):
    stages, groups, seeds = cfg["stages"], cfg["groups"], cfg["trainingSeeds"]
    check(stages and all(type(n) is int and n > 0 for n in stages)
          and sorted(set(stages)) == stages and stages[-1] == cfg["steps"]
          and cfg["replayDrawsPerStep"] == 32 and _hash(cfg["dll"]), "Неверный план ступеней")
    check(groups and all(isinstance(g, str) and g.isascii() and g.isalnum() for g in groups)
          and len(set(g.lower() for g in groups)) == len(groups), "Недопустимые имена групп")
    check(seeds and len(seeds) == len(set(seeds)) == len(cfg["orders"])
          and all(_int32(s) and _int32(cfg["samplingSeeds"].get(str(s))) for s in seeds),
          "Не совпали блоки и зерна обучения")
    names = []
    for seed, row in zip(seeds, cfg["orders"], strict=True):
        check(sorted(row) == sorted(groups), "Нарушен состав блока обучения")
        names.extend(f"{g}-seed{seed}" for g in row)
    check(set(names) == set(cfg["profileHashes"]) and all(map(_hash, cfg["profileHashes"].values())),
          "Не совпал набор профилей")
    return names


def _settings(cfg, model):
    group, seed = model.rsplit("-seed", 1)
    return {**cfg["defaults"], **cfg["profiles"][group], "Seed": int(seed)}


def _profile(cfg, folder, model):
    text = _raw(folder / "profiles" / (model + ".json"))
    check(_sha(text) == cfg["profileHashes"][model], "Изменился профиль " + model)
    profile = _parse(text)
    check(all(profile.get(k) == v for k, v in _settings(cfg, model).items()),
          "Профиль расходится с планом " + model)
    return text


def _header(cfg, step, order, previous):
    start = previous["steps"] if previous else 0
    return dict(round=cfg["round"], steps=step, initialSteps=start, dllSha256=cfg["dll"],
                previousReportSha256=cfg["stageResults"][str(start)]["stageReport"] if previous else None,
                order=order)


def _check_summary(cfg, model, step, prior, s):
    settings = _settings(cfg, model)
    seed = settings["Seed"]
    start = prior["steps"] if prior else 0
    keys = {"schemaVersion", "checkpointFile", "checkpointSha256", "settingsSha256",
            "weightsSha256", "inputCheckpointSha256", "seed", *_COUNTS, *_NUMBERS}
    if not prior:
        keys.add("samplingSeed")
    check(set(s) == keys and type(s["schemaVersion"]) is int and s["schemaVersion"] == 1
          and s["checkpointFile"] == "checkpoint.gz"
          and all(_hash(s[k]) for k in ("checkpointSha256", "settingsSha256", "weightsSha256"))
          and all(type(s[k]) is int and s[k] >= 0 for k in _COUNTS)
          and all(type(s[k]) in (int, float) and math.isfinite(s[k]) for k in _NUMBERS),
          "Некорректный формат сводки " + model)
    check(s["steps"] == step and s["initialSteps"] == start and _int32(s["seed"]) and s["seed"] == seed
          and s["inputCheckpointSha256"] == (prior["checkpointSha256"] if prior else None)
          and s["nStep"] == settings.get("NStep", 3) and s["trainMs"] > 0
          and s["checkpointBytes"] > 0 and s["parameterCount"] > 0
          and s["replayCount"] <= step and s["successfulEpisodes"] <= s["episodeCount"] <= step - start,
          "Не совпали границы или источник обучения " + model)
    if prior:
        check(all(prior[k] == s[k] for k in ("settingsSha256", "parameterCount", "nStep")),
              "Изменились настройки продолжения " + model)
    else:
        check(_int32(s["samplingSeed"]) and s["samplingSeed"] == cfg["samplingSeeds"][str(seed)],
              "Неверное зерно выборки " + model)
    check(s["totalUpdates"] == s["updates"] + (prior["totalUpdates"] if prior else 0)
          and s["totalEpisodes"] == s["episodeCount"] + (prior["totalEpisodes"] if prior else 0)
          and s["replayDrawsPerStep"] == cfg["replayDrawsPerStep"]
          and s["extraReplayDraws"] + s["updates"] * settings["BatchSize"] == (step - start) * 32,
          "Нарушен баланс счётчиков или расход replay " + model)
    if "HiddenLayers" in settings:
        from network_depth import geometry
        expected = geometry(settings["HiddenLayers"])["parameters"]
        check(s["parameterCount"] == expected, "Не совпала архитектура " + model)
    if "TrainEvery" in settings and "WarmupSteps" in settings:
        # В профилях 019 и 020 к моменту прогрева уже собрана полная партия.
        period = settings["TrainEvery"]
        first = max(1, settings["WarmupSteps"])
        count = max(0, step // period - (first - 1) // period)
        check(s["totalUpdates"] == count * settings.get("GradientSteps", 1),
              "Не совпало расписание обновлений " + model)


def _entry(cfg, model, header, previous, text, wall):
    check(type(wall) in (float, int) and math.isfinite(wall) and wall > 0, "Неверное время процесса " + model)
    summary = _parse(text)
    prior = previous["models"][model]["summary"] if previous else None
    _check_summary(cfg, model, header["steps"], prior, summary)
    check(wall + 0.001 >= summary["trainMs"], "Время обучения превышает время процесса " + model)
    return dict(profileSha256=cfg["profileHashes"][model], summarySha256=_sha(text),
                wallMs=wall, summary=summary, summaryJson=text)


def _receipt(header, model, record):
    return dict(round=header["round"], steps=header["steps"], model=model, dllSha256=header["dllSha256"],
                previousReportSha256=header["previousReportSha256"], profileSha256=record["profileSha256"],
                summarySha256=record["summarySha256"], wallMs=record["wallMs"])


def _checkpoint(target, record):
    check(_raw(target / "summary.json") == record["summaryJson"], "Изменена исходная сводка " + target.name)
    cp = target / "checkpoint.gz"
    _verify_file(cp, record["summary"]["checkpointSha256"])
    check(cp.stat().st_size == record["summary"]["checkpointBytes"], "Не совпал размер снимка " + target.name)
    return cp


def _local_model(target, header, model, record):
    check(_parse(_raw(target / "receipt.json")) == _receipt(header, model, record),
          "Не совпала запись о запуске " + model)
    return _checkpoint(target, record)


def _database(cfg, folder, root, records, create):
    from audit_archive import archive_db

    path = _plain(root / "training.sqlite3")
    if create and not path.exists():
        with publish_new(path) as stage, closing(sqlite3.connect(stage)) as db, db:
            db.execute("CREATE TABLE models(name TEXT PRIMARY KEY, profile TEXT, stats TEXT, checkpoint BLOB, "
                       "wallMs REAL, summarySha256 TEXT)")
            for name, row in records.items():
                cp = root / "training" / name / "checkpoint.gz"
                db.execute("INSERT INTO models VALUES (?,?,?,?,?,?)",
                           (name, _profile(cfg, folder, name), row["summaryJson"], cp.read_bytes(),
                            row["wallMs"], row["summarySha256"]))
    try:
        with archive_db(path) as db:
            check(db.execute("SELECT COUNT(*) FROM models").fetchone()[0] == len(records), "Неполная БД ступени")
            for name, row in records.items():
                result = db.execute("SELECT profile,stats,checkpoint,wallMs,summarySha256 FROM models WHERE name=?",
                                    (name,)).fetchone()
                check(result is not None, "В архиве отсутствует модель " + name)
                profile, stats, cp, wall, sha = result
                check(profile == _profile(cfg, folder, name) and stats == row["summaryJson"]
                      and wall == row["wallMs"] and sha == row["summarySha256"]
                      and isinstance(cp, bytes) and hashlib.sha256(cp).hexdigest() == row["summary"]["checkpointSha256"],
                      "Не совпала запись в архиве ступени " + name)
    except sqlite3.DatabaseError as exc:
        raise ValueError("Повреждена БД ступени") from exc
    return digest(path)


def _read_stage(cfg, folder, header, previous, local, pin):
    root = folder / "stages" / str(header["steps"])
    raw = _raw(root / "report.json")
    report = _parse(raw)
    models, weights = report.get("models"), report.get("weights")
    database = report.get("stageDatabase")
    result = dict(weights=weights, stageReport=_sha(raw), stageDatabase=database)
    check(pin is None or pin == result, "Отчёт, база или веса расходятся с регистрацией ступени")
    check(report == dict(header, models=models, weights=weights, stageDatabase=database)
          and _hash(database) and isinstance(models, dict) and set(models) == set(header["order"])
          and isinstance(weights, dict) and set(weights) == {m + ".gz" for m in models},
          "Не совпали план, предшественник или состав ступени")
    for model in header["order"]:
        row = models[model]
        check(isinstance(row, dict) and isinstance(row.get("summaryJson"), str),
              "Нет исходного текста сводки " + model)
        entry = _entry(cfg, model, header, previous, row["summaryJson"], row.get("wallMs"))
        check(row == entry and all(type(row["summary"][k]) is type(v) for k, v in entry["summary"].items())
              and weights[model + ".gz"] == entry["summary"]["checkpointSha256"],
              "Сводка и контрольные суммы расходятся " + model)
        if local:
            _local_model(root / "training" / model, header, model, row)
            _verify_file(root / "weights" / (model + ".gz"), weights[model + ".gz"])
    if local:
        _verify_file(root / "training.sqlite3", database)
        check(_database(cfg, folder, root, models, False) == database, "Изменение базы во время сверки")
    return report, result


def _merged(cfg, reports, model):
    parts = [report["models"][model]["summary"] for report in reports.values()]
    summary = dict(parts[-1], initialSteps=0, inputCheckpointSha256=None, samplingSeed=parts[0]["samplingSeed"],
                   stageReports=[cfg["stageResults"][step]["stageReport"] for step in reports])
    for field in _SUMS:
        summary[field] = sum(part[field] for part in parts)
    return summary


def check_public_training(cfg, reports, rows):
    """Восстанавливаем каждую открытую строку из уже проверенных отчётов ступеней."""
    fields = ("seed", "steps", "totalUpdates", "totalEpisodes", "parameterCount", "trainMs",
              "completedEpisodeCaptures", "weightsSha256", "checkpointSha256", "samplingSeed",
              "replayDrawsPerStep", "extraReplayDraws")
    expected = []
    for model in sorted(cfg["profileHashes"]):
        merged = _merged(cfg, reports, model)
        expected.append(dict(model=model, **{k: merged[k] for k in fields}))
    check(rows == expected, "Общая таблица обучения расходится со ступенями")


def _verify_merged(target, summary):
    check(_parse(_raw(target / "summary.json")) == summary, "Изменена итоговая сводка " + target.name)
    _verify_file(target / "checkpoint.gz", summary["checkpointSha256"])


def validate_stages(cfg, folder, local):
    """Проверить зарегистрированный префикс. Открытой проверке достаточно cfg и отчётов."""
    order = _order(cfg)
    pins = cfg.get("stageResults", {})
    check(isinstance(pins, dict), "Ожидается список закреплённых ступеней по номерам шагов")
    steps = cfg["stages"][:len(pins)]
    check(set(pins) == {str(step) for step in steps}
          and all(isinstance(pin, dict) for pin in pins.values()), "Пропуск в регистрации ступеней")
    reports = {}
    previous = None
    for step in steps:
        header = _header(cfg, step, order, previous)
        previous, _ = _read_stage(cfg, Path(folder), header, previous, local, pins[str(step)])
        reports[str(step)] = previous
    if "trainingDatabase" in cfg or "trainMs" in cfg:
        check(steps == cfg["stages"] and previous["weights"] == cfg.get("weights"),
              "Итоговые веса расходятся с последней ступенью")
        summaries = {model: _merged(cfg, reports, model) for model in order}
        check(cfg.get("trainMs") == {m: s["trainMs"] for m, s in summaries.items()},
              "Итоговое время не равно сумме времени обучения по ступеням")
        if local:
            for model, summary in summaries.items():
                _verify_merged(Path(folder) / "training" / model, summary)
    return reports


def _run(cfg, folder, dotnet, dll, header, previous, model, target):
    profile = folder / "profiles" / (model + ".json")
    _profile(cfg, folder, model)
    _verify_file(dll, cfg["dll"])
    if previous:
        src = folder / "stages" / str(previous["steps"]) / "training" / model
        checkpoint = _checkpoint(src, previous["models"][model])
        extra = ["--checkpoint", str(checkpoint)]
    else:
        seed = model.rsplit("-seed", 1)[1]
        extra = ["--sampling-seed", str(cfg["samplingSeeds"][seed])]
    # Только полный набор из двух файлов CLI и квитанции становится видим как готовая модель.
    with TemporaryDirectory(dir=target.parent.parent, prefix=".run-") as tmp:
        out = Path(tmp) / model
        command = [str(dotnet), str(dll), "train", "--settings", str(profile), "--steps", str(header["steps"]),
                   "--replay-draws-per-step", "32", "--out", str(out), *extra]
        start = time.perf_counter_ns()
        subprocess.run(command, check=True, timeout=3600)
        wall = (time.perf_counter_ns() - start) / 1e6
        _verify_file(dll, cfg["dll"])
        _profile(cfg, folder, model)
        row = _entry(cfg, model, header, previous, _raw(out / "summary.json"), wall)
        _checkpoint(out, row)
        save(out / "receipt.json", _receipt(header, model, row))
        out.rename(target)
    return row


def train_to(cfg, folder, dotnet, dll, step):
    """Выполнить одну ступень. До перехода дальше вызывающий закрепляет результат в stageResults."""
    folder, dll = Path(folder), Path(dll)
    order = _order(cfg)
    check(type(step) is int and step in cfg["stages"], "Шаг отсутствует в плане")
    _verify_file(dll, cfg["dll"])
    reports = validate_stages(cfg, folder, local=True)
    if str(step) in reports:
        return cfg["stageResults"][str(step)]
    check(cfg["stages"].index(step) == len(reports), "Сначала закрепите все предыдущие ступени")
    previous = next(reversed(reports.values()), None)
    header = _header(cfg, step, order, previous)
    root = _plain(folder / "stages" / str(step))
    for model in order:
        _profile(cfg, folder, model)
    if (root / "report.json").exists():
        # Сбой после публикации, но до сохранения вызывающим внешней контрольной суммы.
        return _read_stage(cfg, folder, header, previous, True, None)[1]

    training = _plain(root / "training")
    training.mkdir(parents=True, exist_ok=True)
    done = {p.name for p in training.iterdir()}
    check(done == set(order[:len(done)]), "Готовые модели не соответствуют началу плана")
    check(not (root / "training.sqlite3").exists() or len(done) == len(order),
          "Обнаружена база без полного набора моделей")
    weights_dir = _plain(root / "weights")
    if weights_dir.exists():
        check({p.name for p in weights_dir.iterdir()} <= {m + ".gz" for m in done},
              "Обнаружены веса без исходной модели")
    records, weights = {}, {}
    for model in order:
        target = _plain(training / model)
        if model in done:
            receipt = _parse(_raw(target / "receipt.json"))
            row = _entry(cfg, model, header, previous, _raw(target / "summary.json"), receipt.get("wallMs"))
            _local_model(target, header, model, row)
        else:
            row = _run(cfg, folder, dotnet, dll, header, previous, model, target)
        dst = _plain(weights_dir / (model + ".gz"))
        if not dst.exists():
            with publish_new(dst) as tmp:
                shutil.copyfile(target / "checkpoint.gz", tmp)
        _verify_file(dst, row["summary"]["checkpointSha256"])
        records[model] = row
        weights[dst.name] = row["summary"]["checkpointSha256"]
    database = _database(cfg, folder, root, records, True)
    report = dict(header, models=records, weights=weights, stageDatabase=database)
    save(root / "report.json", report)
    return dict(weights=weights, stageReport=digest(root / "report.json"), stageDatabase=database)


def materialize(cfg, folder):
    """Получить совместимый с обычным импортом итог. Исходные сводки остаются в архиве ступеней."""
    folder = Path(folder)
    reports = validate_stages(cfg, folder, local=True)
    check(len(reports) == len(cfg["stages"]), "Для импорта нужны все ступени")
    training = _plain(folder / "training")
    training.mkdir(parents=True, exist_ok=True)
    for model in _order(cfg):
        summary = _merged(cfg, reports, model)
        target = _plain(training / model)
        if not target.exists():
            source = folder / "stages" / str(cfg["steps"]) / "training" / model / "checkpoint.gz"
            with TemporaryDirectory(dir=training, prefix=".import-") as tmp:
                out = Path(tmp) / model
                save(out / "summary.json", summary)
                shutil.copyfile(source, out / "checkpoint.gz")
                _verify_file(out / "checkpoint.gz", summary["checkpointSha256"])
                out.rename(target)
        _verify_merged(target, summary)
