"""Проверка регистраций, файлов обучения, пакетов оценщика и обеих исследовательских баз."""
import argparse
import json
import math
import sqlite3
from contextlib import contextmanager, closing
from itertools import product

from audit_transfer import read_cases
from protocol_memory import verify_memory
from scientist_review import digest, read_json
from transfer_round import check, evaluation_targets, summarize, validate_case, SERIES, DOCS


@contextmanager
def archive_db(path):
    check(path.is_file() and not any(path.with_name(path.name + suffix).exists() for suffix in ("-wal", "-journal")),
          "Проверка применима к завершённому архиву без активного журнала")
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        check(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)], "Повреждён файл SQLite")
        yield db


def check_training(series, folder, cfg):
    if "sourceGroups" in cfg:
        from frozen_transfer import validate_sources
        validate_sources(cfg, local=True)
        for n in cfg["sourceRegistrations"]:
            origin = series / f"round-{int(n):03}"
            check_training(series, origin, read_json(origin / "registration/registration.json"))
        for alias, sha in cfg["profileHashes"].items():
            check(digest(folder / "profiles" / (alias + ".json")) == sha, "Подмена архивного профиля")
        return
    if cfg["round"] == 12:
        source = series / "round-011/rungs/0006146048"
        for name, sha in cfg["weights"].items():
            check(digest(source / name) == sha, "Изменились веса из 011")
        return
    origin = series / f"round-{cfg.get('sourceRound', cfg['round']):03}"
    db_path = origin / "training.sqlite3"
    expected = {f"{g}-seed{s}" for g, s in product(cfg["groups"], cfg["trainingSeeds"])}
    check(digest(db_path) == cfg["trainingDatabase"] and set(cfg["profileHashes"]) == set(cfg["trainMs"]) == expected
          and set(cfg["weights"]) == {m + ".gz" for m in expected}, "Не подтверждён набор обучений")
    with archive_db(db_path) as db:
        names = {r[0] for r in db.execute("SELECT name FROM models")}
        if "sourceRound" in cfg:
            check(digest(origin / "registration/registration.json") == cfg["sourceRegistration"] and expected <= names,
                  "Не совпала исходная регистрация")
        else:
            check(expected == names, "Список моделей расходится с таблицей")
        for model in sorted(expected):
            group, suffix = model.rsplit("-seed", 1)
            profile, data, checkpoint = db.execute(
                "SELECT profile,stats,checkpoint FROM models WHERE name=?", (model,)).fetchone()
            file = folder / "profiles" / (model + ".json")
            storage = origin / "training" / model
            stats = read_json(storage / "summary.json")
            check(json.loads(profile) == read_json(file) and digest(file) == cfg["profileHashes"][model]
                  and digest(origin / "profiles" / file.name) == digest(file), "Не совпал профиль " + model)
            settings = json.loads(profile)
            if "inputEncodings" in cfg:
                from input_signal import check_encoding
                check_encoding(cfg, group, stats.get("inputEncoding"), settings)
            check(settings["Seed"] == stats["seed"] == int(suffix) and json.loads(data) == stats
                  and cfg["trainMs"][model] == stats["trainMs"] and stats["steps"] == cfg["steps"]
                  and stats["initialSteps"] == 0 and stats["totalUpdates"] == stats["updates"]
                  and stats["episodeCount"] == stats["totalEpisodes"], "Не совпало обучение " + model)
            if "samplingSeeds" in cfg:
                check(stats["samplingSeed"] == cfg["samplingSeeds"][suffix], "Неверное зерно выборки " + model)
            if "replayDrawsPerStep" in cfg:
                from paired_training import verify_draws
                verify_draws(cfg, settings, stats, group)
            check(digest(storage / "checkpoint.gz") == stats["checkpointSha256"] == cfg["weights"][model + ".gz"]
                  and checkpoint == (storage / "checkpoint.gz").read_bytes()
                  and checkpoint == (origin / "weights" / (model + ".gz")).read_bytes(), "Повреждены веса " + model)


def check_cases(folder, cfg, rows):
    raw = folder / "raw"
    groups = cfg.get("groups", ["n3", "n12"])
    keyed = {(r["arm"], r["trainSeed"], r["family"], r["mapSeed"], r["start"]): r for r in rows}
    files, starts = set(), cfg["starts"]
    for g, s, mode, (f, m) in product(groups, cfg["trainingSeeds"], cfg["modes"], cfg["maps"]):
        if mode == "uniform" and (g, s) != (groups[0], cfg["trainingSeeds"][0]):
            continue
        model = f"{g}-seed{s}"
        src = raw / f"{model}-{mode.replace(':', '-')}-f{f}-m{m}.json"
        files.add(src)
        check(digest(src) == src.with_suffix(".sha256").read_text(encoding="ascii").strip(),
              "Повреждён пакет " + src.name)
        cases = read_json(src)
        packet_hash = digest(src) if "yokedOffset" in cfg and mode == "adaptive:1.8" else None
        check([r["start"] for r in cases] == starts, "Не совпали старты " + src.name)
        policy, _, arg = mode.partition(":")
        for r in cases:
            validate_case(r, cfg["horizon"], evaluation_targets(cfg))
            if "recoveryPause" in cfg:
                from recovery import validate_recovery
                validate_recovery(r, cfg)
            arm, seed = ("uniform", 0) if mode == "uniform" else (g + "/" + mode, s)
            row = keyed.pop((arm, seed, f, m, r["start"]))
            check(r["policy"] == policy and r["basePolicySeed"] == cfg["policySeed"]
                  and r["checkpointStep"] == cfg.get("steps", 6146048),
                  "Не совпал режим оценки " + src.name)
            if arg:
                check(math.isclose(float(arg), r["epsilon" if policy == "epsilon" else "temperature"], abs_tol=1e-7),
                      "Не совпал параметр " + src.name)
            if policy in ("adaptive", "yoked"):
                check(all(r[k] == v for k, v in cfg["adaptive"].items()), "Ошибочный порог смены температуры")
            for key, value in row.items():
                if key in ("arm", "trainSeed"):
                    continue
                actual = [w["captures"] for w in r["windows"]] if key == "bins" else r.get(key)
                if key == "adaptivePacketSha256":
                    actual = packet_hash
                if key == "inputEncoding":
                    actual = r.get(key, "")
                if key in ("hotSteps", "hotSwitches", "hotCaptures") and policy != "adaptive":
                    actual = r.get(key, 0)
                check(actual == value, f"Данные {src.name} расходятся с таблицей в поле {key}")
    check(not keyed and files == set(raw.glob("*.json")) and
          {p.with_suffix(".sha256") for p in files} == set(raw.glob("*.sha256")), "Пропуски или лишние пакеты")
    return len(files)


def audit_archive(number, series=SERIES):
    folder = series / f"round-{number:03}"
    reg = folder / "registration"
    cfg = read_json(reg / "registration.json")
    engine = read_json(folder / "engine.json")
    check(number == cfg["round"] and cfg["forecasts"] == number - 1
          and engine["registration"] == digest(reg / "registration.json"), "Регистрация не подтверждена")
    if number > 12:
        check(engine["dll"] == cfg["dll"] and digest(reg / "design.json") == cfg["designSha256"]
              and all(cfg[k] == v for k, v in read_json(reg / "design.json").items()), "Изменена сборка или дизайн")
    memo = (reg / "next-context.md").read_bytes()
    check(all(digest(reg / name) == cfg["files"][name] for name in ("next-context.md", "protocol.md", "request.md"))
          and (reg / "request.md").read_bytes() == memo + b"\n" + (reg / "protocol.md").read_bytes(),
          "Не подтверждён контекст до запуска")
    history = read_json(DOCS / "research-evidence.json")["rounds"]
    check(len(history) >= number - 1 and all(r["forecast"].encode() in memo for r in history[:number-1]),
          "В контексте отсутствует прогноз из предыдущего раунда")
    if number >= 18:
        verify_memory(series, memo, history[:number-1], number)
    check_training(series, folder, cfg)
    if number in (35, 36):
        from replay_routing import audit_replay
        audit_replay(read_json(folder / "replay-training/report.json"), cfg, None, folder)
    if "stages" in cfg:
        from stage_selection import validate_selection
        validate_selection(cfg, folder, local=True)
    elif "probe" in cfg:
        from short_probe import check_receipt, validate_screen
        validate_screen(cfg, folder, local=True)
        check_receipt(cfg)
    out = folder / "results"
    hashes = read_json(folder / "verification.json")
    check(all(digest(out / k) == hashes[k] for k in ("cases.csv", "conclusion.json", "runs.sqlite3")),
          "Изменён результат")
    rows = read_cases(out / "cases.csv", cfg)
    packets = check_cases(folder, cfg, rows)
    conclusion = summarize(rows, cfg)
    check(read_json(out / "conclusion.json") == conclusion, "Не воспроизведено решение")
    with archive_db(out / "runs.sqlite3") as db:
        db_design = db.execute("SELECT protocol,conclusion FROM design").fetchall()
        check(len(db_design) == 1 and [json.loads(v) for v in db_design[0]] == [cfg, conclusion],
              "План или итоги расходятся с БД")
        expected = {(r["arm"], r["trainSeed"], r["family"], r["mapSeed"], r["start"]): r for r in rows}
        for entry in db.execute("SELECT arm,train_seed,family,map_seed,start,payload FROM cases"):
            check(expected.pop(entry[:-1], None) == json.loads(entry[-1]), "Запись БД не совпала с заездом")
        check(not expected, "Пропущенные строки в базе заездов")
    return dict(round=number, networks=len(cfg["weights"]), packets=packets, cases=len(rows),
                steps=len(rows) * cfg["horizon"], forecasts=cfg["forecasts"], criterion=conclusion["criterionMet"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("round", type=int, nargs="+")
    for n in parser.parse_args().round:
        print(json.dumps(audit_archive(n), ensure_ascii=False))
