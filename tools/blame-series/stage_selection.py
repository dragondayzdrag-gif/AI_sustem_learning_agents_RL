"""Последовательный выбор размера сети и пакета в независимых блоках обучения."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import shutil
import sqlite3
import statistics

from paired_training import group_stats, omit_each_map, retention
from scientist_review import digest, read_json
from short_probe import check_design, collect, validate_packet
from stage_training import materialize, train_to, validate_stages
from transfer_round import check, DOCS, publish_new, save


def block_choices(cfg, previous, scores):
    """Решения в одном блоке используют только его оценки на текущем и прошлых этапах."""
    index = len(previous)
    check(index < 3 and cfg["groups"] == list("ABCD") and len(set(cfg["trainingSeeds"])) == 6,
          "Нужны шесть блоков и четыре варианта")
    check(set(scores) == {f"{g}-seed{s}" for s in cfg["trainingSeeds"] for g in cfg["groups"]} and
          all(type(v) is int and v >= 0 for v in scores.values()), "Неполный набор оценок")
    result = {}
    for s in cfg["trainingSeeds"]:
        name = str(s)
        def rank(groups):
            return sorted(groups, key=lambda g: (-scores[f"{g}-seed{s}"], g))
        all_groups = rank(cfg["groups"])
        if index == 0:
            result[name] = dict(retained=all_groups[:2])
        elif index == 1:
            kept = previous[0]["choices"][name]["retained"]
            result[name] = dict(early=rank(kept)[0], delayed=all_groups[0])
        else:
            result[name] = dict(full=all_groups[0])
    return result


def selection_cfg(cfg, step):
    return dict(cfg, steps=step, weights=cfg["stageResults"][str(step)]["weights"])


def public_pin(cfg, step):
    return DOCS / f"picks-{cfg['round']:03}-{step}.json"


def screen_database(path, packets, create):
    if create and not path.exists():
        with publish_new(path) as tmp, closing(sqlite3.connect(tmp)) as db, db:
            db.execute("CREATE TABLE packets(model TEXT PRIMARY KEY, payload TEXT NOT NULL)")
            db.executemany("INSERT INTO packets VALUES (?,?)", [
                (model, json.dumps(packet, allow_nan=False)) for model, packet in packets.items()])
    check(path.is_file() and all(not path.with_name(path.name + s).exists() for s in ("-wal", "-journal")),
          "Нет целостной БД показов")
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        check(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)], "Ошибка в базе показов")
        check({m: json.loads(p) for m, p in db.execute("SELECT model,payload FROM packets")} == packets,
              "Оценки отбора отличаются от базы")
    return digest(path)


def screen_record(cfg, folder, step, prior, local, create=False):
    root = folder / "stages" / str(step) / "screen"
    data = root / "selection.json"
    packets = read_json(data)
    scores, ms = {}, {}
    view = selection_cfg(cfg, step)
    for model in cfg["profileHashes"]:
        packet = packets[model]
        scores[model] = validate_packet(view, model, 500, packet)
        ms[model] = packet["wallMs"]
        if local:
            source = root / f"{model}-500.json"
            check(digest(source) == source.with_suffix(".sha256").read_text("ascii").strip() and
                  read_json(source) == packet, "Оценка отличается от первичного пакета")
    check(set(scores) == set(packets), "Лишняя модель в показах")
    db = (screen_database(root / "probes.sqlite3", packets, create) if local else
          cfg["stageScreens"][str(step)]["database"])
    return dict(stage=step, results=cfg["stageResults"][str(step)], design=cfg["designSha256"],
                evidence=digest(data), database=db, scores=scores, wallMs=ms,
                choices=block_choices(cfg, prior, scores))


def read_prefix(cfg, folder, count, local):
    geo = folder / ("screen-selection.json" if local else "Карты отбора.json")
    check(digest(geo) == cfg["probeGeometry"], "Изменились карты отбора")
    check_design(cfg, read_json(geo))
    pins = {}
    for step in cfg["stages"][:count]:
        pins[str(step)] = read_json(public_pin(cfg, step))
    info = dict(cfg, stageResults={k: p["results"] for k, p in pins.items()}, stageScreens=pins)
    if "stageResults" in cfg or "stageScreens" in cfg:
        check(info["stageResults"] == cfg["stageResults"] and pins == cfg["stageScreens"], "Заменены решения")
    reports = validate_stages(info, folder, local)
    history = []
    for key, pin in pins.items():
        check(pin == screen_record(info, folder, int(key), history, local), "Не воспроизвёлся выбор сети")
        history.append(pin)
    return info, reports


def run_step(cfg, folder, dotnet, dll, step):
    stages = cfg["stages"]
    index = stages.index(step)
    check(not any((folder / p).exists() for p in ("results", "engine.json", "raw")),
          "Сначала нужно завершить отбор")
    if public_pin(cfg, step).exists():
        state, _ = read_prefix(cfg, folder, index + 1, True)
        return state["stageScreens"][str(step)]
    check(not any((folder / "stages" / str(t)).exists() for t in stages[index + 1:]) and
          not (folder / "direct").exists(), "Поздняя регистрация решения")
    state, _ = read_prefix(cfg, folder, index, True)
    state["stageResults"][str(step)] = train_to(state, folder, dotnet, dll, step)
    root = folder / "stages" / str(step)
    view = selection_cfg(state, step)
    order = read_json(root / "report.json")["order"]
    packets = {m: collect(view, root, m, 500, dotnet, dll) for m in order}
    save(root / "screen/selection.json", packets)
    record = screen_record(state, folder, step, list(state["stageScreens"].values()), True, True)
    save(public_pin(cfg, step), record)
    read_prefix(cfg, folder, index + 1, True)
    return record


def direct_config(cfg):
    """Независимый запуск с нуля до той же полной отметки, без промежуточного сохранения."""
    omit = {"stageResults", "stageScreens", "directResult", "trainMs", "trainingDatabase", "weights"}
    return dict({k: v for k, v in cfg.items() if k not in omit}, stages=[cfg["steps"]], stageResults={})


def validate_direct(cfg, folder, local):
    ref = direct_config(cfg)
    key = str(cfg["steps"])
    ref["stageResults"][key] = cfg["directResult"]
    direct = validate_stages(ref, folder / "direct", local)[key]
    check(direct["weights"] == cfg["stageResults"][key]["weights"],
          "Прямой и составной запуски не дали одинаковых снимков")
    return direct


def direct_run(cfg, folder, dotnet, dll):
    root = folder / "direct"
    ref = direct_config(cfg)
    for model, sha in cfg["profileHashes"].items():
        name = model + ".json"
        p, q = folder / "profiles" / name, root / "profiles" / name
        if not q.exists():
            with publish_new(q) as tmp:
                shutil.copyfile(p, tmp)
        check(digest(p) == sha == digest(q), "Несовпадение профиля для непрерывного запуска")
    result = train_to(ref, root, dotnet, dll, cfg["steps"])
    check(result["weights"] == cfg["stageResults"][str(cfg["steps"])]["weights"],
          "Не совпали снимки на конечной отметке")
    return result


def schedules(cfg, reports, direct):
    """Фактически измеренные части запусков. Отдельно учтены контрольные продолжения."""
    q, half, end = [str(n) for n in cfg["stages"]]
    screens = cfg["stageScreens"]
    first, second, last = (screens[k]["choices"] for k in (q, half, end))
    blocks = {}
    groups = cfg["groups"]
    for s in map(str, cfg["trainingSeeds"]):
        def charge(paths, probes, straight=False):
            wall = train = validation = 0.0
            samples = updates = steps = 0
            for key, selected in paths:
                source = direct if straight else reports[key]
                for g in selected:
                    row = source["models"][f"{g}-seed{s}"]
                    summary = row["summary"]
                    wall += row["wallMs"]
                    train += summary["trainMs"]
                    samples += summary["updates"] * cfg["profiles"][g]["BatchSize"]
                    updates += summary["updates"]
                    steps += summary["steps"] - summary["initialSteps"]
            for key, selected in probes:
                validation += sum(screens[key]["wallMs"][f"{g}-seed{s}"] for g in selected)
            return dict(wallMs=wall + validation, trainingWallMs=wall, trainMs=train, probeMs=validation,
                        steps=steps, samples=samples, updates=updates, probeSteps=sum(12000 * len(x) for k, x in probes))
        kept = first[s]["retained"]
        choices = dict(second[s], **last[s])
        early = charge([(q, groups), (half, kept), (end, [choices["early"]])], [(q, groups), (half, kept)])
        full = charge([(end, groups)], [(end, groups)], True)
        delayed = charge([(q, groups), (half, groups), (end, [choices["delayed"]])], [(half, groups)])
        measured = charge([(t, groups) for t in (q, half, end)], [(t, groups) for t in (q, half, end)])
        check((early["steps"], early["probeSteps"]) == (163840, 72000)
              and (full["steps"], full["probeSteps"]) == (327680, 48000)
              and (delayed["steps"], delayed["probeSteps"]) == (204800, 48000), "Другой бюджет выбора")
        blocks[s] = dict(choices=choices, early=early, full=full, delayed=delayed, measured=measured)
    return blocks


def validate_selection(cfg, folder, local):
    state, reports = read_prefix(cfg, folder, 3, local)
    direct = validate_direct(state, folder, local)
    check(schedules(state, reports, direct) == cfg["schedules"], "Расчёт затрат не воспроизводится")
    return reports


def import_training(cfg, folder, dotnet, dll):
    cfg = dict(cfg, designSha256=digest(folder / "registration/design.json"))
    state, reports = read_prefix(cfg, folder, 3, True)
    state["directResult"] = direct_run(state, folder, dotnet, dll)
    state["schedules"] = schedules(state, reports, validate_direct(state, folder, True))
    materialize(state, folder)
    return state


def selected_rows(rows, cfg):
    """Представления одной таблицы. Их нельзя засчитывать как дополнительные заезды."""
    for r in rows:
        seed, arm = r["trainSeed"], r["arm"]
        if arm == "uniform":
            continue
        for key, group in cfg["schedules"][str(seed)]["choices"].items():
            if arm == group + "/normalized:1.8":
                yield dict(r, arm=key + "/normalized:1.8")


def compare_schedules(arms, cfg):
    source = "full/normalized:1.8"
    selections = cfg["schedules"]
    labels = ["full", "early", "delayed"]
    primary = {g: group_stats(arms[g + "/normalized:1.8"], cfg) for g in labels + cfg["groups"]}
    full = primary["full"]
    check(all(x["count"] == 144 for x in primary.values()), "Не все варианты имеют шесть полных блоков")
    comparisons = {}
    for key in ("early", "delayed"):
        arm = key + "/normalized:1.8"
        ratios = [selections[str(s)][key]["wallMs"] / selections[str(s)]["full"]["wallMs"] for s in cfg["trainingSeeds"]]
        median = statistics.median(ratios)
        kept = retention(full, primary[key])
        uniform = all(statistics.mean(r["captures"] for r in arms[arm] if r["family"] == f) >
                      statistics.mean(r["captures"] for r in arms["uniform"] if r["family"] == f) for f in (0, 1, 2))
        matches = sum(block["choices"][key] == block["choices"]["full"] for block in selections.values())
        comparisons[key] = dict(**kept, beatsUniformOnAllFamilies=uniform, matchedFull=matches,
                                pairedTimeRatios=ratios, medianTimeRatio=median,
                                excludingMap=omit_each_map(arms[source], arms[arm]),
                                criterionMet=uniform and kept["retained"] and median <= .75)
    return dict(pairedDomain="family>0", primary=primary, comparisons=comparisons,
                criterionMet=comparisons["early"]["criterionMet"],
                hardGoals=[primary[k]["goals"] for k in labels[:2]],
                hardLate=[primary[k]["late"] for k in labels[:2]])


if __name__ == "__main__":
    from train_transfer import prepare
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("round", type=int)
    cli.add_argument("step", type=int, choices=[20480, 40960, 81920])
    cli.add_argument("dll", type=Path)
    cli.add_argument("--dotnet", default="dotnet")
    args = cli.parse_args()
    binary = args.dll.resolve(strict=True)
    config, destination = prepare(args.round, binary)
    config["designSha256"] = digest(destination / "registration/design.json")
    record = run_step(config, destination, args.dotnet, binary, args.step)
    print(args.round, args.step, record["choices"], digest(public_pin(config, args.step)))
