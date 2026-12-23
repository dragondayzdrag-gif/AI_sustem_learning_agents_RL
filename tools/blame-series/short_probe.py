"""Короткие заезды на отдельных картах. Выбор кандидатов фиксируется до полной проверки."""
from contextlib import closing
from itertools import product
import json
import math
import sqlite3
import statistics
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
import time

from input_signal import check_encoding
from scientist_review import digest, read_json
from transfer_round import DOCS, check, evaluation_targets, publish_new, save, validate_case


def probe_maps(probe, steps):
    maps = probe["maps"]
    check(steps in (500, 2000), "Неверная длина показа")
    return maps if steps == 500 else [maps[0], maps[4]]


def check_design(cfg, layout):
    probe = cfg["probe"]
    check([f for f, m in probe["maps"]] == [1] * 4 + [2] * 4 and len(set(probe["starts"])) == 3
          and len(probe["starts"]) == 3 and len({m for f, m in probe["maps"]}) == 8,
          "Ожидаются по четыре карты из двух семейств, три старта")
    check(set(cfg["starts"]).isdisjoint(probe["starts"])
          and {m for f, m in cfg["maps"]}.isdisjoint(m for f, m in probe["maps"])
          and {cfg["policySeed"] + s for s in cfg["starts"]}.isdisjoint(probe["policySeed"] + s for s in probe["starts"]),
          "Карты, старты и случайные потоки должны быть отложенными")
    count = evaluation_targets(cfg)
    pool = [[f, layout["first"] + f * layout["pool"] + i] for f in (0, 1, 2) for i in range(layout["pool"])]
    check(layout["pool"] == 24 and layout["starts"] == probe["starts"] and layout["targetCount"] == count and layout["perFamily"] == 4
          and [(r["family"], r["mapSeed"], r["start"], r["initial"]) for r in layout["results"]]
          == [(f, m, start, count) for (f, m), start in product(pool, probe["starts"])], "Неполная проверка геометрии")
    excluded = {r["mapSeed"] for r in layout["results"] if r["unreachable"]}
    selected = [m for f in (0, 1, 2) for m in [p for p in pool if p[0] == f and p[1] not in excluded][:4]]
    check(layout["rejected"] == sorted(excluded) and len(selected) == 12
          and layout["selected"] == selected and probe["maps"] == selected[4:],
          "Не соблюдено правило отбора валидационных карт")


def observation_budget(cfg, variant):
    """В первых сериях варьируется горизонт, при повторе на 031–032 число стартов."""
    starts = cfg["probe"]["starts"]
    if "probeWidths" in cfg:
        check(cfg["round"] in (37, 38) and cfg["probeWidths"] == [2, 3]
              and variant in (2, 3) and len(starts) == 3, "Неизвестный бюджет стартов")
        return 500, starts[:variant], variant * 4000
    check(variant in (500, 2000), "Нет такого горизонта")
    return variant, starts, 12000


def validate_packet(cfg, model, steps, packet):
    probe = cfg["probe"]
    steps, starts, budget = observation_budget(cfg, steps)
    maps = probe_maps(probe, steps)
    check(packet["model"] == model and packet["steps"] == steps
          and type(packet["wallMs"]) in (int, float) and math.isfinite(packet["wallMs"]) and packet["wallMs"] > 0, "Другая сеть или длина показа")
    rows = packet["cases"]
    check([(r["family"], r["mapSeed"], r["start"]) for r in rows] ==
          [(f, m, s) for (f, m), s in product(maps, starts)] and len(rows) * steps == budget,
          "Нарушена выборка или бюджет отбора")
    for r in rows:
        check(r["policy"] == "normalized" and r["temperature"] == 1.8 and r["epsilon"] is None
              and not {"hotSteps", "hotSwitches", "hotCaptures", "hotTemperature", "patience"}.intersection(r)
              and r["basePolicySeed"] == probe["policySeed"] and r["policySeed"] == probe["policySeed"] + r["start"]
              and r["checkpointSha256"] == cfg["weights"][model + ".gz"] and r["checkpointStep"] == cfg["steps"]
              and type(r["targetCount"]) is int and r["targetCount"] == evaluation_targets(cfg), "Условия короткой проверки изменились")
        if "inputEncodings" in cfg:
            check_encoding(cfg, model.split("-")[0], r.get("inputEncoding"))
        validate_case(r, steps, evaluation_targets(cfg), short=True)
    return sum(r["captures"] for r in rows)


def decisions(cfg, packets):
    seeds, groups = cfg["trainingSeeds"], cfg["groups"]
    check(len(set(seeds)) == len(seeds) == 6 and len(set(groups)) == len(groups) == 4, "Проверьте группы отбора")
    models = [f"{g}-seed{s}" for g, s in product(groups, seeds)]
    check(set(packets) == set(models), "Не совпали модели короткой проверки")
    choices = {}
    for model in models:
        block = packets[model]
        if "probeWidths" in cfg:
            check(set(block) == {"2", "3"}, "Нет обоих вариантов отбора по стартам")
            for width in (2, 3):
                choices.setdefault(str(width), {})[model] = validate_packet(cfg, model, width, block[str(width)])
            nested = [row for row in block["3"]["cases"] if row["start"] in cfg["probe"]["starts"][:2]]
            check(nested == block["2"]["cases"], "Общие короткие показы дали разные траектории")
            continue
        check(set(block) == {"500", "2000"}, "Не хватает режима отбора")
        for steps in (500, 2000):
            score = validate_packet(cfg, model, steps, block[str(steps)])
            choices.setdefault(str(steps), {})[model] = score
        first = {(r["mapSeed"], r["start"]): r for r in block["500"]["cases"]}
        for case in block["2000"]["cases"]:
            early = first[case["mapSeed"], case["start"]]
            check(case["windows"][0] == early["windows"][0] and case["first128"] == early["first128"],
                  "Начало короткого и длинного показа различается")
    chosen = {}
    for length, values in choices.items():
        chosen[length] = {g: min(seeds, key=lambda s: (-values[f"{g}-seed{s}"], s)) for g in groups}
    return dict(scores=choices, chosen=chosen)


def collect(cfg, folder, model, steps, dotnet, dll):
    probe = cfg["probe"]
    variant = steps
    steps, starts, _ = observation_budget(cfg, variant)
    source = folder.parent / f"round-{cfg['sourceRound']:03}" if "sourceRound" in cfg else folder
    checkpoint = source / f"weights/{model}.gz"
    check(digest(checkpoint) == cfg["weights"][model + ".gz"], "Изменились веса до отбора")
    maps = ",".join(f"{f}:{m}" for f, m in probe_maps(probe, steps))
    dst = folder / f"screen/{model}-{variant}.json"
    receipt = dst.with_suffix(".sha256")
    if not receipt.exists():
        dst.parent.mkdir(exist_ok=True)
        with TemporaryDirectory(dir=dst.parent, prefix=".packet-") as tmp:
            out = Path(tmp) / "output.json"
            command = [dotnet, str(dll), "eval", "--maps", maps, "--checkpoint", str(checkpoint),
                       "--policy", "normalized", "--temperature", "1.8", "--policy-seed", str(probe["policySeed"]),
                       "--starts", ",".join(map(str, starts)), "--steps", str(steps),
                       "--target-count", str(evaluation_targets(cfg)), "--out", str(out)]
            start = time.perf_counter_ns()
            subprocess.run(command, check=True, stdout=subprocess.DEVNULL, timeout=300)
            ms = (time.perf_counter_ns() - start) / 1e6
            packet = dict(model=model, steps=steps, wallMs=ms, cases=read_json(out))
            validate_packet(cfg, model, variant, packet)
            if dst.exists():
                old = read_json(dst)
                validate_packet(cfg, model, variant, old)
                check(packet["cases"] == old["cases"], "Повтор не подтвердил незавершённый пакет")
            else:
                save(dst, packet)
            with publish_new(receipt) as stage:
                stage.write_text(digest(dst) + "\n", encoding="ascii")
    check(receipt.read_text("ascii").strip() == digest(dst), "Изменился исходный пакет отбора")
    return read_json(dst)


def screen_order(cfg):
    """Порядок двух процессов сбалансирован по профилям и позициям внутри блока."""
    short_first = ("AB", "CD", "AB", "BD", "CD", "AC")
    for j, s in enumerate(cfg["trainingSeeds"]):
        for i, g in enumerate(cfg["orders"][j]):
            if "probeWidths" in cfg:
                check(cfg["round"] in (37, 38) and cfg["probeWidths"] == [2, 3], "Неизвестный отбор")
                lengths = (2, 3) if g in short_first[j] else (3, 2)
            else:
                lengths = (500, 2000) if (i + j) % 2 == 0 else (2000, 500)
            yield f"{g}-seed{s}", lengths


def validate_screen(cfg, folder, local):
    evidence = folder / ("screen/selection.json" if local else "Короткий отбор.json")
    geometry = folder / ("screen-selection.json" if local else "Карты отбора.json")
    check(digest(evidence) == cfg["probeReport"] and digest(geometry) == cfg["probeGeometry"],
          "Изменился исходный отбор кандидатов")
    check_design(cfg, read_json(geometry))
    data = read_json(evidence)
    packets = data["packets"]
    if "probeWidths" in cfg:
        expected = [(model, list(map(str, order))) for model, order in screen_order(cfg)]
        check([(model, list(block)) for model, block in packets.items()] == expected,
              "Изменён порядок показов двух и трёх стартов")
    check(data["design"] == cfg["designSha256"] and data["decisions"] == cfg["probeDecisions"]
          == decisions(cfg, packets), "Не удалось воспроизвести выбор до полной проверки")
    if local:
        archive = folder / "screen/probes.sqlite3"
        check(digest(archive) == cfg["probeDatabase"], "Изменена БД коротких заездов")
        with closing(sqlite3.connect(archive.resolve(strict=True).as_uri() + "?mode=ro", uri=True)) as db:
            check(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)], "Ошибка архива отбора")
            column = "starts" if "probeWidths" in cfg else "steps"
            restored = {(model, variant): json.loads(body) for model, variant, body in db.execute(
                f"SELECT model,{column},payload FROM packets")}
        check(len(restored) == len(packets) * 2, "Неполная база заездов отбора")
        for model, block in packets.items():
            for length, packet in block.items():
                source = folder / f"screen/{model}-{length}.json"
                check(digest(source) == source.with_suffix(".sha256").read_text("ascii").strip() and
                      packet == restored[model, int(length)] == read_json(source), "Отбор не совпадает с исходным пакетом")
    return data


def run_screen(cfg, folder, dotnet, dll):
    registration = folder / "registration/registration.json"
    if registration.exists():
        previous = read_json(registration)
        check(all(previous[k] == v for k, v in cfg.items()), "Ранее зарегистрированы другие сети")
        validate_screen(previous, folder, local=True)
        return previous
    check(not (folder / "engine.json").exists() and not (folder / "raw").exists() and
          not (folder / "results").exists(), "Сначала требуется выбрать модели")
    geometry = folder / "screen-selection.json"
    check(cfg["probeGeometry"] == digest(geometry) and digest(dll) == cfg["dll"], "Смена геометрии или движка")
    check_design(cfg, read_json(geometry))
    store = folder / "screen"
    packets = {}
    for model, lengths in screen_order(cfg):
        packets[model] = {str(h): collect(cfg, folder, model, h, dotnet, dll) for h in lengths}
    result = decisions(cfg, packets)
    evidence = store / "selection.json"
    save(evidence, dict(design=cfg["designSha256"], packets=packets, decisions=result))
    archive = store / "probes.sqlite3"
    if not archive.exists():
        with publish_new(archive) as tmp, closing(sqlite3.connect(tmp)) as db, db:
            column = "starts" if "probeWidths" in cfg else "steps"
            db.execute(f"CREATE TABLE packets(model TEXT,{column} INTEGER,payload TEXT NOT NULL, "
                       f"PRIMARY KEY(model, {column}))")
            db.executemany("INSERT INTO packets VALUES (?,?,?)", [
                (model, int(h), json.dumps(packet, ensure_ascii=False, allow_nan=False))
                for model, block in packets.items() for h, packet in block.items()])
    registered = dict(cfg, probeReport=digest(evidence), probeDecisions=result, probeDatabase=digest(archive))
    validate_screen(registered, folder, local=True)
    print("Выбор до итоговых заездов", result["chosen"], flush=True)
    return registered


def receipt(cfg):
    """Публичная фиксация принятого решения до первого длинного заезда."""
    return {k: cfg[k] for k in ("round", "designSha256", "probeGeometry", "probeReport", "probeDecisions", "weights")}


def check_receipt(cfg):
    path = DOCS / f"picks-{cfg['round']:03}.json"
    check(read_json(path) == receipt(cfg), "Другой набор сетей, карт или результатов отбора")


def selection_outcomes(arms, primary, cfg, mode="normalized:1.8"):
    """Один заранее выбранный запуск на группу против равновероятного выбора из шести."""
    selected = cfg["probeDecisions"]["chosen"]
    results = {}
    seeds = cfg["trainingSeeds"]
    for duration, winners in selected.items():
        check(set(winners) == set(cfg["groups"]) and len(winners) == 4, "Неполная четвёрка")
        groups = {}
        for group, seed in winners.items():
            x = primary[group]
            full = x["goals"] / x["count"]
            chosen = x["means"][seeds.index(seed)]
            cases = [r for r in arms[group + "/" + mode] if r["family"] and r["trainSeed"] == seed]
            check(x["count"] == 144 and len(cases) == 24, "Неполный набор сложных карт")
            late = sum(r["tailCaptures"] >= 2 for r in cases)
            active = sum(sum(v > 0 for v in r["bins"]) for r in cases)
            groups[group] = dict(seed=seed, chosen=chosen, baseline=full, gain=chosen - full,
                                 highest=chosen == max(x["means"]), goals=sum(r["captures"] for r in cases),
                                 late=late, active=active, lateBaseline=x["late"] / 6, activeBaseline=x["active"] / 6)
        gains = [v["gain"] for v in groups.values()]
        total = sum(v["goals"] for v in groups.values())
        baseline = sum(x["goals"] for x in primary.values())
        late_delta = 6 * sum(v["late"] for v in groups.values()) - sum(x["late"] for x in primary.values())
        active_delta = 6 * sum(v["active"] for v in groups.values()) - sum(x["active"] for x in primary.values())
        better = sum(v > 0 for v in gains)
        gates = dict(score=baseline > 0 and 60 * total >= 11 * baseline, wins=better >= 3,
                     late=20 * late_delta >= -576, active=20 * active_delta >= -576 * 40)
        results[duration] = dict(groups=groups, meanGain=statistics.mean(gains),
                                 ratio=6 * total / baseline if baseline else None, better=better,
                                 lateGain=late_delta / 576, activeGain=active_delta / (576 * 40),
                                 highest=sum(r["highest"] for r in groups.values()),
                                 thresholds=gates, criterionMet=all(gates.values()))
    return results


def publish_receipt(number):
    """Записать в открытый каталог квитанцию до длинной оценки."""
    from transfer_round import SERIES
    folder = SERIES / f"round-{number:03}"
    cfg = read_json(folder / "registration/registration.json")
    check(cfg["round"] == number and not any((folder / p).exists() for p in ("raw", "engine.json", "results")),
          "Регистрация выбора допускается только до итоговой оценки")
    check(digest(folder / "registration/design.json") == cfg["designSha256"], "Изменена регистрация")
    validate_screen(cfg, folder, local=True)
    target = DOCS / f"picks-{number:03}.json"
    save(target, receipt(cfg))
    check_receipt(cfg)
    print(target.name, digest(target), cfg["probeDecisions"]["chosen"])


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("round", type=int)
    publish_receipt(parser.parse_args().round)
