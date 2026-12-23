"""Запуск, проверка и учёт длинных заездов на весах DQN. Python 3.11+."""
import argparse
import csv
import itertools
import json
import math
import os
import sqlite3
import statistics
import subprocess
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from scientist_review import digest, read_json, verified_reviews

PROJECT = Path(__file__).resolve().parents[2]
SERIES = PROJECT / "artifacts/blame-release/navigation-loop-20261126"
DOCS = PROJECT / "docs/blame-series"


def check(ok, message):
    if not ok:
        raise ValueError(message)


@contextmanager
def publish_new(path):
    """Готовить на том же томе и публиковать только полный результат без замены цели."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=path.parent, prefix=".transfer-") as tmp:
        stage = Path(tmp) / path.name
        yield stage
        with stage.open("rb+") as f:
            os.fsync(f.fileno())
        if os.name == "nt":
            stage.rename(path)  # На Windows занятое имя вызывает FileExistsError.
        else:
            os.link(stage, path)


def save(path, data):
    if path.exists():
        check(read_json(path) == data, f"Другое содержимое в {path.name}")
        return
    with publish_new(path) as stage, stage.open("x", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, ensure_ascii=False, indent=2, allow_nan=False)
        f.write("\n")


def evaluation_targets(cfg):
    """До 020 везде три цели. Оценка с другой плотностью задаётся отдельно."""
    count = cfg.get("evaluationTargets", cfg.get("defaults", {}).get("TargetCount", 3))
    check(type(count) is int and 1 <= count <= 32, "Неверное число целей при проверке")
    return count


def validate_case(row, horizon, targets=3, *, short=False):
    blocks = row["windows"]
    fields = ("horizon", "captures", "first128", "after128", "tailWindow", "tailCaptures",
              "stationarySteps", "maxStationaryRun", "stationaryTail")
    check(all(type(row[k]) is int for k in fields), "Счётчики должны быть целыми")
    check((horizon in (500, 2000) if short else horizon == 20000)
          and horizon == row["horizon"] == len(blocks) * 500, "Неполный заезд")
    total = stopped = max_local = max_possible = suffix = 0
    for i, block in enumerate(blocks):
        check(all(type(block[k]) is int for k in ("fromStep", "toStep", "captures", "score",
                                                   "stationarySteps", "maxStationaryRun")),
              "Счётчики окна должны быть целыми")
        longest, idle = block["maxStationaryRun"], block["stationarySteps"]
        check(0 <= longest <= idle <= 500 and idle <= (501 - idle) * longest,
              "Невозможная длительность остановки в окне")
        max_local = max(max_local, longest)
        max_possible = max(max_possible, suffix + longest)
        suffix = suffix + 500 if idle == 500 else longest
        check((block["fromStep"], block["toStep"]) == (500 * i + 1, 500 * i + 500),
              "Нарушена последовательность окон")
        check(0 <= block["captures"] <= 500 * targets and 0 <= block["stationarySteps"] <= 500,
              "Недопустимый счёт или время покоя")
        total += block["captures"]
        stopped += block["stationarySteps"]
        check(block["score"] == total, "Неверная накопительная сумма")
    check(total == row["captures"] == row["first128"] + row["after128"]
          and 0 <= row["first128"] <= min(128 * targets, blocks[0]["captures"]), "Неверная разбивка захватов")
    check(row["tailWindow"] == min(5000, horizon) and row["tailCaptures"] == sum(x["captures"] for x in blocks[-10:]),
          "Неверное последнее окно")
    check(0 <= row["stationaryTail"] <= row["maxStationaryRun"] <= row["stationarySteps"] == stopped,
          "Неверная длительность остановки")
    check(max_local <= row["maxStationaryRun"] <= max_possible and row["stationaryTail"] <= suffix,
          "Остановки не совпадают с разбивкой по окнам")
    h = row["traceSha256"]
    check(isinstance(h, str) and len(h) == 64 and h != "0" * 64 and len(bytes.fromhex(h)) == 32,
          "Отсутствует хеш траектории")


def validate_hot(row, cfg, active):
    steps, starts, captures = (row[k] for k in ("hotSteps", "hotSwitches", "hotCaptures"))
    check(all(type(n) is int and n >= 0 for n in (steps, starts, captures)), "Некорректные счётчики переключений")
    if not active:
        check(steps == starts == captures == 0, "Постоянная политика меняла температуру")
        return
    pause = cfg["adaptive"]["patience"]
    check(starts <= steps and (starts > 0) == (steps > 0) and steps + pause * starts <= cfg["horizon"]
          and max(0, starts - 1) <= captures <= min(row["captures"], evaluation_targets(cfg) * starts),
          "Несовместимые длительности или число захватов при повышенной температуре")


def evaluate(task):
    cfg, dotnet, dll, path, model, mode, family, map_seed, starts, dst = task
    policy, _, arg = mode.partition(":")
    destination = dst / f"{model}-{mode.replace(':', '-')}-f{family}-m{map_seed}.json"
    command = [dotnet, str(dll), "eval", "--checkpoint", str(path), "--family", str(family),
               "--seed", str(map_seed), "--starts", ",".join(map(str, starts)), "--policy", policy,
               "--policy-seed", str(cfg["policySeed"]), "--steps", str(cfg["horizon"]),
               "--out", str(destination)]
    if arg:
        command.extend(["--epsilon" if policy == "epsilon" else "--temperature", arg])
    if "evaluationTargets" in cfg:
        command.extend(["--target-count", str(evaluation_targets(cfg))])
    if "recoveryPause" in cfg:
        command.extend(["--recovery-pause", str(cfg["recoveryPause"])])
    if "yokedOffset" in cfg:
        from yoked_study import arguments
        command.extend(arguments(policy, model, family, map_seed, dst))
    if policy in ("adaptive", "yoked"):
        command.extend(["--hot-temperature", str(cfg["adaptive"]["hotTemperature"]),
                        "--patience", str(cfg["adaptive"]["patience"])])
    receipt = destination.with_suffix(".sha256")
    if not receipt.exists():
        # Повторный запуск после обрыва между публикацией пакета и квитанции.
        # Проверяем содержимое независимым прогоном, не доверяем непроверенному файлу.
        if destination.exists():
            with TemporaryDirectory(dir=dst, prefix=".repeat-") as tmp:
                copy = Path(tmp) / "repeat.json"
                replay = command.copy()
                replay[replay.index("--out") + 1] = str(copy)
                subprocess.run(replay, check=True, stdout=subprocess.DEVNULL, timeout=600)
                check(digest(copy) == digest(destination), "При повторе пакет изменился")
        else:
            subprocess.run(command, check=True, stdout=subprocess.DEVNULL, timeout=600)
        with publish_new(receipt) as stage:
            stage.write_text(digest(destination) + "\n", encoding="ascii")
    check(destination.is_file() and receipt.read_text(encoding="ascii").strip() == digest(destination),
          f"Нет подтверждения целостности пакета {destination.name}")
    cases = read_json(destination)
    check([r["start"] for r in cases] == starts, "Набор стартов не совпадает с заданием")
    for row in cases:
        if "inputEncodings" in cfg:
            from input_signal import check_encoding
            check_encoding(cfg, model.split("-")[0], row.get("inputEncoding"))
        if "evaluationTargets" in cfg:
            check(type(row.get("targetCount")) is int and row["targetCount"] == evaluation_targets(cfg),
                  "Оценка выполнена с другим числом целей")
        check((row["family"], row["mapSeed"], row["policy"]) == (family, map_seed, policy)
              and row["basePolicySeed"] == cfg["policySeed"]
              and row["policySeed"] == (cfg["policySeed"] + row["start"]) % 2**32,
              "Изменились условия заезда")
        if arg:
            check(math.isclose(float(arg), row["epsilon" if policy == "epsilon" else "temperature"],
                               abs_tol=1e-7), "Изменился параметр политики")
        check(row["checkpointSha256"].lower() == cfg["weights"][model + ".gz"]
              and row["checkpointStep"] == cfg.get("steps", 6146048), "Другие веса")
        validate_case(row, cfg["horizon"], evaluation_targets(cfg))
        if "recoveryPause" in cfg:
            from recovery import validate_recovery
            validate_recovery(row, cfg)
        if policy == "adaptive":
            check(row["patience"] == cfg["adaptive"]["patience"]
                  and math.isclose(row["hotTemperature"], cfg["adaptive"]["hotTemperature"], abs_tol=1e-7),
                  "Изменились условия смены температуры")
            validate_hot(row, cfg, True)
    return model, mode, cases


def paired_interval(values):
    """Точное перечисление эмпирического бутстрэпа по шести обученным сетям."""
    check(len(values) == 6, "Для заданного интервала нужны шесть пар")
    samples = sorted(sum(x) / 6 for x in itertools.product(values, repeat=6))
    return [samples[math.ceil(p * len(samples)) - 1] for p in (0.025, 0.975)]


def aggregate(rows):
    n = len(rows)
    check(n > 0, "Нет заездов")
    return dict(shows=n, goals=sum(r["captures"] for r in rows),
                after128=sum(r["after128"] for r in rows), last5000=sum(r["tailCaptures"] for r in rows),
                two_late=sum(r["tailCaptures"] >= 2 for r in rows),
                active500=sum(sum(v > 0 for v in r["bins"]) for r in rows),
                stationary=sum(r["stationarySteps"] for r in rows),
                median_longest_stop=statistics.median(r["maxStationaryRun"] for r in rows),
                by_family=[statistics.mean(r["captures"] for r in rows if r["family"] == f) for f in range(3)])


def summarize(rows, cfg):
    number = cfg["round"]
    check(number in range(12, 47), "Для этого раунда не задан критерий")
    arms = defaultdict(list)
    for r in rows:
        arms[r["arm"]].append(r)
    if number in (27, 28):
        from stage_selection import selected_rows
        for r in selected_rows(rows, cfg):
            arms[r["arm"]].append(r)
    metrics = {arm: aggregate(group) for arm, group in sorted(arms.items())}
    base, candidate = cfg.get("pair", ["n3/epsilon:0.05", "n3/normalized:0.65"])
    a, b = metrics[base], metrics[candidate]
    def seed_mean(arm, seed):
        return statistics.mean(r["captures"] for r in arms[arm]
                               if r["trainSeed"] == seed and (number < 14 or r["family"] != 0))
    diffs = [seed_mean(candidate, s) - seed_mean(base, s) for s in cfg["trainingSeeds"]]
    wins = sum(d > 0 for d in diffs)
    positive = all(x > y for x, y in zip(b["by_family"], metrics["uniform"]["by_family"]))
    supported = (b["goals"] * 10 >= a["goals"] * 11 and b["goals"] > 0 and wins >= 5
                 and b["two_late"] >= a["two_late"] and positive)
    result = dict(round=cfg["round"], metrics=metrics, pair=[base, candidate], pairedDifferences=diffs,
                  meanDifference=statistics.mean(diffs), interval95=paired_interval(diffs),
                  improvedSeeds=wins, beatsUniformOnAllFamilies=positive, criterionMet=supported)
    if number == 16:
        from paired_training import factorial_replay
        result.update(factorial_replay(arms, cfg, positive))
    if number in (17, 18):
        from paired_training import cheaper_models
        result.update(cheaper_models(arms, cfg, .80 if number == 17 else .75))
        if number == 18:
            short, rare = (result["primary"][g]["means"] for g in ("B", "C"))
            paired = [s - r for s, r in zip(short, rare, strict=True)]
            result.update(equalSampleDifferences=paired, equalSampleMean=statistics.mean(paired),
                          equalSampleWins=sum(d > 0 for d in paired))
    if number in (19, 20):
        from paired_training import architecture_batch
        result.update(architecture_batch(arms, cfg))
    if number in (21, 22):
        from frozen_transfer import compare_training_tasks
        result.update(compare_training_tasks(arms, cfg))
    if number in (23, 24):
        from input_signal import contrasts
        result.update(contrasts(arms, cfg))
    if number in (25, 26):
        from short_probe import selection_outcomes
        from paired_training import architecture_batch
        result.update(architecture_batch(arms, cfg))
        result["screen"] = selection_outcomes(arms, result["primary"], cfg)
        if number == 26:
            from repeat_cost import previous_comparison
            result["joint"] = previous_comparison(cfg, result)
    if number in (27, 28):
        from stage_selection import compare_schedules
        result.update(compare_schedules(arms, cfg))
    if number in (29, 30):
        from recovery import recovery_outcomes
        result.update(recovery_outcomes(arms, cfg))
        result["pairedDomain"] = "family>0"
    if number in (31, 32):
        from batch_schedule import outcomes
        result.update(outcomes(arms, cfg))
    if number in (33, 34):
        from network_depth import outcomes
        result.update(outcomes(arms, cfg))
    if number in (35, 36):
        from routing_study import outcomes
        result.update(outcomes(arms, cfg))
    if number in (37, 38):
        from screen_transfer import outcomes
        result.update(outcomes(arms, cfg))
    if number in (39, 40):
        from yoked_study import outcomes
        result.update(outcomes(arms, cfg))
    if number in (41, 42):
        from compact_transfer import outcomes
        result.update(outcomes(arms, cfg))
    if number in (43, 44, 45, 46):
        from shape_batch import outcomes
        result.update(outcomes(arms, cfg))
    if number in (13, 14, 15):
        times = {g: statistics.median(cfg["trainMs"][f"{g}-seed{s}"] for s in cfg["trainingSeeds"])
                 for g in cfg["groups"]}
        def hard(arm, seed=None):
            return [r for r in arms[arm] if r["family"] != 0 and (seed is None or r["trainSeed"] == seed)]
        def score(arm, seed=None):
            return sum(r["captures"] for r in hard(arm, seed))
        def late(arm):
            return sum(r["tailCaptures"] >= 2 for r in hard(arm))
        if number == 15:
            hot = "wide/normalized:1.8"
            groups = [base, candidate, hot]
            def active(arm):
                return sum(sum(x > 0 for x in r["bins"]) for r in hard(arm))
            def by_seed(arm, seed):
                return sum(r["tailCaptures"] >= 2 for r in hard(arm, seed))
            better = sum(by_seed(candidate, s) > by_seed(base, s) for s in cfg["trainingSeeds"])
            meets = (score(candidate) * 10 >= score(base) * 9 and late(candidate) >= late(base) + 8
                     and better >= 4 and active(candidate) > active(base) and positive)
            result.update(criterionMet=meets, pairedDomain="family>0", lateImprovedSeeds=better,
                          hardGoals=[score(k) for k in groups], hardLate=[late(k) for k in groups],
                          hardActive=[active(k) for k in groups], hardOrder=groups,
                          hotTotals={k: sum(r[k] for r in hard(candidate))
                                     for k in ("hotSteps", "hotSwitches", "hotCaptures")},
                          betterThanHot=(score(candidate) > score(hot) and late(candidate) >= late(hot)))
            return result
        if number == 14:
            meets = (score(candidate) * 10 >= score(base) * 11 and wins >= 5 and late(candidate) >= late(base)
                     and positive and b["goals"] * 10 >= a["goals"] * 9)
            result.update(medianTrainMs=times, criterionMet=meets, pairedDomain="family>0",
                          hardGoals=[score(base), score(candidate)], hardLate=[late(base), late(candidate)])
            return result
        retained = sum(10 * score(candidate, s) >= 9 * score(base, s) for s in cfg["trainingSeeds"])
        meets = (times["compact"] <= 0.85 * times["wide"] and b["goals"] * 10 >= a["goals"] * 9
                 and score(candidate) * 10 >= score(base) * 9 and retained >= 4 and late(candidate) >= late(base))
        result.update(medianTrainMs=times, preservedSeeds=retained, criterionMet=meets,
                      generalUse=meets and positive, hardGoals=[score(base), score(candidate)],
                      hardLate=[late(base), late(candidate)])
    return result


def register_results(folder, cfg, rows, summary):
    results = folder / "results"
    csv_path = results / "cases.csv"
    flat = [{**r, "bins": " ".join(map(str, r["bins"]))} for r in rows]
    if "yokedOffset" in cfg:
        from yoked_study import COLUMNS
        for r in flat:
            for key in COLUMNS:
                r.setdefault(key, "")
    if not csv_path.exists():
        with publish_new(csv_path) as stage, stage.open("x", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=flat[0], lineterminator="\n")
            writer.writeheader()
            writer.writerows(flat)
    with csv_path.open(encoding="utf-8", newline="") as stream:
        check(list(csv.DictReader(stream)) == [{k: str(v) for k, v in r.items()} for r in flat],
              "Проверьте исходные заезды и CSV")
    save(results / "conclusion.json", summary)
    # Отдельная исследовательская БД не подключается к пользовательской лаборатории.
    db_path = results / "runs.sqlite3"
    records = [(r["arm"], r["trainSeed"], r["family"], r["mapSeed"], r["start"],
                json.dumps(r, ensure_ascii=False, sort_keys=True)) for r in rows]
    if not db_path.exists():
        with publish_new(db_path) as stage, closing(sqlite3.connect(stage)) as db, db:
            db.execute("CREATE TABLE design (protocol TEXT NOT NULL, conclusion TEXT NOT NULL)")
            db.execute("INSERT INTO design VALUES (?,?)", (json.dumps(cfg), json.dumps(summary)))
            db.execute("""CREATE TABLE cases (arm TEXT, train_seed INTEGER, family INTEGER, map_seed INTEGER,
                        start INTEGER, payload TEXT NOT NULL, PRIMARY KEY(arm,train_seed,family,map_seed,start))""")
            db.executemany("INSERT INTO cases VALUES (?,?,?,?,?,?)", records)
    with closing(sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True)) as db:
        check(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
              and sorted(db.execute("SELECT * FROM cases")) == sorted(records)
              and [json.loads(v) for v in db.execute("SELECT * FROM design").fetchone()] == [cfg, summary],
              "Итог не совпадает с базой заездов")
    hashes = {p.name: digest(p) for p in [csv_path, results / "conclusion.json", db_path]}
    save(folder / "verification.json", hashes)


def run(dotnet, dll, number, workers):
    verified_reviews(SERIES)
    folder = SERIES / f"round-{number:03}"
    reg = folder / "registration"
    cfg = read_json(reg / "registration.json")
    check(number == cfg["round"] and cfg["format"] == "transfer-v1", "Неверная регистрация")
    if "stages" in cfg:
        from stage_selection import validate_selection
        validate_selection(cfg, folder, local=True)
    elif "probe" in cfg:
        from short_probe import check_receipt, validate_screen
        validate_screen(cfg, folder, local=True)
        check_receipt(cfg)
    trained = folder
    if "sourceRound" in cfg:
        source = cfg["sourceRound"]
        check(type(source) is int and 12 < source < number, "Некорректный источник весов")
        trained = SERIES / f"round-{source:03}"
        check(digest(trained / "registration/registration.json") == cfg["sourceRegistration"],
              "Регистрация исходного обучения изменилась")
    if "mapSelection" in cfg:
        check(digest(folder / "map-selection.json") == cfg["mapSelection"], "Изменился отбор карт")
    if number != 12:
        design = read_json(reg / "design.json")
        check(digest(reg / "design.json") == cfg["designSha256"] and all(cfg[k] == v for k, v in design.items())
              and cfg["dll"] == digest(dll),
              "Регистрация не совпадает с исходным дизайном, сборкой или обучением")
        if "sourceGroups" in cfg:
            from frozen_transfer import checkpoint, model_sources, validate_sources
            validate_sources(cfg, local=True)
            origins = model_sources(cfg)
        else:
            check(cfg["trainingDatabase"] == digest(trained / "training.sqlite3"), "Изменилась база обучения")
    for name in ("next-context.md", "protocol.md", "request.md"):
        check(digest(reg / name) == cfg["files"][name], "Изменён вход исследования")
    check((reg / "request.md").read_bytes() == (reg / "next-context.md").read_bytes() + b"\n" +
          (reg / "protocol.md").read_bytes(), "Память не передана целиком")
    check((reg / "protocol.md").read_text(encoding="utf-8") ==
          (DOCS / f"round-{number:03}-preregistration.md").read_text(encoding="utf-8"), "Изменён протокол")
    archive = SERIES / "round-011"
    weights = archive / "rungs/0006146048" if number == 12 else trained / "weights"
    check(len(cfg["weights"]) == len(cfg["trainingSeeds"]) * len(cfg.get("groups", ["n3", "n12"])),
          "Неполный набор весов")
    tasks = []
    groups = cfg.get("groups", ["n3", "n12"])
    check(len(set(groups)) == len(groups) and all(g.isascii() and g.isalnum() for g in groups),
          "Некорректная группа обучения")
    check(len(set(cfg["trainingSeeds"])) == len(cfg["trainingSeeds"]) == 6 and
          all(type(s) is int for s in cfg["trainingSeeds"]), "Ожидаются шесть разных seed")
    check(len(set(cfg["starts"])) == len(cfg["starts"]) > 0 and
          all(type(s) is int for s in cfg["starts"]), "Некорректные старты")
    check(len({tuple(m) for m in cfg["maps"]}) == len(cfg["maps"]) and
          {f for f, m in cfg["maps"]} == {0, 1, 2} and all(type(m) is int for f, m in cfg["maps"]),
          "Нужны разные карты трёх семейств")
    check(len(set(cfg["modes"])) == len(cfg["modes"]) and "uniform" in cfg["modes"]
          and all(set(m) <= set("abcdefghijklmnopqrstuvwxyz0123456789:.") for m in cfg["modes"]),
          "Неверные режимы")
    for group in groups:
        for seed in cfg["trainingSeeds"]:
            model = f"{group}-seed{seed}"
            cp = checkpoint(*origins[model]) if "sourceGroups" in cfg else weights / (model + ".gz")
            check(digest(cp) == cfg["weights"][model + ".gz"], "Контрольная сумма весов изменилась")
            for mode in cfg["modes"]:
                if mode == "uniform" and (group != groups[0] or seed != cfg["trainingSeeds"][0]):
                    continue
                for family, map_seed in cfg["maps"]:
                    tasks.append((cfg, dotnet, dll, cp, model, mode, family, map_seed, cfg["starts"], folder / "raw"))
    for d in ("raw", "replay", "results"):
        (folder / d).mkdir(parents=True, exist_ok=True)
    save(folder / "engine.json", dict(dll=digest(dll), registration=digest(reg / "registration.json")))
    if number == 12:
        source = read_json(archive / "results/n3-seed141-holdout.json")
        for family in (1, 2):
            subset = [r for r in source if r["family"] == family]
            _, _, actual = evaluate((cfg, dotnet, dll, weights / "n3-seed141.gz", "n3-seed141", "greedy",
                                     family, subset[0]["mapSeed"], [r["start"] for r in subset], folder / "replay"))
            check(all(r["traceSha256"].lower() == s["traceSha256"].lower() for r, s in zip(actual, subset)),
                  "Не воспроизведены исходные траектории 011")
    def batches(executor):
        if "yokedOffset" not in cfg:
            yield from executor.map(evaluate, tasks)
            return
        # Отдельный проход гарантирует, что проверена и записана вся тройка доноров.
        for second in (False, True):
            batch = [task for task in tasks if task[5].startswith("yoked:") == second]
            yield from executor.map(evaluate, batch)

    rows = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for i, (model, mode, cases) in enumerate(batches(pool), 1):
            group, seed = model.rsplit("-seed", 1)
            for case in cases:
                row = {k: case[k] for k in ("family", "mapSeed", "start", "policySeed", "checkpointSha256",
                       "traceSha256", "captures", "first128", "after128", "tailCaptures", "stationarySteps",
                       "maxStationaryRun", "stationaryTail")}
                if "adaptive" in cfg:
                    row.update({k: case.get(k, 0) for k in ("hotSteps", "hotSwitches", "hotCaptures")})
                    if "yokedOffset" not in cfg or not mode.startswith("yoked:"):
                        validate_hot(row, cfg, mode.startswith("adaptive:"))
                if "yokedOffset" in cfg:
                    from yoked_study import fields
                    row.update(fields(case, model, mode, folder / "raw"))
                if "recoveryPause" in cfg:
                    from recovery import recovery_fields
                    row.update(recovery_fields(case))
                if "evaluationTargets" in cfg:
                    row["targetCount"] = case["targetCount"]
                if "inputEncodings" in cfg:
                    row["inputEncoding"] = case.get("inputEncoding", "")
                rows.append(dict(arm="uniform" if mode == "uniform" else group + "/" + mode,
                                 trainSeed=0 if mode == "uniform" else int(seed),
                                 **row, bins=[w["captures"] for w in case["windows"]]))
            if i % 12 == 0:
                print(f"{i}/{len(tasks)} пакетов проверено", flush=True)
    check(len(rows) == len(tasks) * len(cfg["starts"]), "Пропуск результата")
    summary = summarize(rows, cfg)
    register_results(folder, cfg, rows, summary)
    print(f"Раунд {number:03}, заездов {len(rows)}, разности {summary['pairedDifferences']}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("round", type=int)
    parser.add_argument("dll", type=Path)
    parser.add_argument("--dotnet", default="dotnet")
    parser.add_argument("--workers", type=int, default=2, choices=[1, 2, 3, 4])
    args = parser.parse_args()
    run(args.dotnet, args.dll.resolve(strict=True), args.round, args.workers)
