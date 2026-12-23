"""Парные обучения на профиле 011. Параметры, история и семена фиксируются до запуска."""
import argparse
import json
import shutil
import sqlite3
import subprocess
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from protocol_memory import sections, verify_memory
from scientist_review import completed_rounds, digest, read_json, verified_reviews
from transfer_round import check, evaluation_targets, publish_new, save, SERIES, DOCS


def design(number):
    if number == 13:
        return dict(groups=["wide", "compact", "small"], steps=81920, trainingSeeds=list(range(241, 247)),
                    profiles=dict(wide={"HiddenLayers": [64, 64]}, compact={"HiddenLayers": [64, 32]},
                                  small={"HiddenLayers": [24, 24]}),
                    defaults=dict(EpsilonDecaySteps=65536), starts=[813201, 813223, 813247],
                    maps=[[i // 2, 13122001 + i] for i in range(6)], policySeed=220013,
                    modes=["normalized:0.65", "normalized:1.15", "uniform", "greedy"],
                    pair=["wide/normalized:0.65", "compact/normalized:0.65"])
    if number == 14:
        # Прямой результат GenerateWallLayout(GetWallLayoutSeed(seed + 7919, 0))
        # у исходного профиля с четырьмя стенами и WallLayoutSeed = 220014.
        xy = {
            "341": [[349, 69], [139, 184], [283, 179], [213, 62]],
            "342": [[268, 146], [47, 124], [395, 179], [91, 210]],
            "343": [[325, 64], [69, 188], [394, 144], [88, 123]],
            "344": [[84, 78], [162, 204], [318, 132], [244, 47]],
            "345": [[45, 191], [61, 95], [178, 167], [332, 81]],
            "346": [[234, 87], [180, 234], [73, 164], [265, 177]],
        }
        return dict(groups=["single", "varied", "original"], steps=81920, trainingSeeds=list(range(341, 347)),
                    profiles=dict(single={}, varied={"RandomizeWalls": True}, original={}), frozenXY={"single": xy},
                    defaults=dict(EpsilonDecaySteps=65536, WallLayoutSeed=220014, RandomizeWalls=False),
                    starts=[814201, 814223, 814247], maps=[[i // 2, 14122001 + i] for i in range(6)],
                    policySeed=220014, modes=["normalized:1.15", "normalized:1.8", "uniform", "greedy"],
                    pair=["single/normalized:1.15", "varied/normalized:1.15"])
    if number == 15:
        return dict(groups=["wide"], steps=81920, trainingSeeds=list(range(241, 247)), sourceRound=13,
                    starts=[815201, 815223, 815247],
                    maps=[[i // 4, 15122000 + d] for i, d in enumerate((2, 3, 4, 5, 28, 30, 31, 32, 50, 51, 52, 54))],
                    policySeed=220015, modes=["normalized:1.15", "normalized:1.8", "adaptive:1.15", "uniform"],
                    adaptive={"hotTemperature": 1.8, "patience": 500},
                    pair=["wide/normalized:1.15", "wide/adaptive:1.15"])
    if number == 16:
        return dict(groups=["A", "B", "C", "D"], steps=81920, trainingSeeds=list(range(441, 447)),
                    defaults=dict(EpsilonDecaySteps=65536, PriorityAlpha=0.4, PriorityBeta=1),
                    profiles={g: dict(PrioritizedReplay=g in "AC", ApproachReward=g in "AB") for g in "ABCD"},
                    starts=[816201, 816223, 816247], policySeed=220016,
                    maps=[[i // 4, 16122000 + d] for i, d in enumerate((1, 2, 3, 4, 26, 27, 29, 30, 49, 53, 61, 62))],
                    modes=["normalized:1.8", "adaptive:1.15", "uniform"],
                    adaptive={"hotTemperature": 1.8, "patience": 500},
                    pair=["A/normalized:1.8", "B/normalized:1.8"])
    if number == 17:
        layers = {"wide": [64, 64], "balanced": [48, 48], "expand": [40, 64], "narrow": [64, 28]}
        seeds = list(range(541, 547))
        return dict(groups=list(layers), steps=81920, trainingSeeds=seeds,
                    orders=[[list(layers)[ord(letter) - ord("A")] for letter in order]
                            for order in ("ABCD", "DCBA", "BDAC", "CADB", "ACBD", "DBCA")],
                    samplingSeeds={str(seed): seed + 170000 for seed in seeds},
                    defaults=dict(EpsilonDecaySteps=65536),
                    profiles={name: dict(HiddenLayers=widths) for name, widths in layers.items()},
                    starts=[817201, 817223, 817247], policySeed=220017,
                    maps=[[i // 4, 17122000 + d] for i, d in enumerate((1, 2, 3, 4, 25, 27, 29, 34, 49, 51, 59, 61))],
                    modes=["normalized:1.8", "adaptive:1.15", "uniform"],
                    adaptive={"hotTemperature": 1.8, "patience": 500},
                    pair=["wide/normalized:1.8", "balanced/normalized:1.8"])
    if number == 18:
        seeds = list(range(641, 647))
        return dict(groups=["A", "B", "C"], steps=81920, trainingSeeds=seeds,
                    orders=[list(order) for order in ("ABC", "ACB", "BAC", "BCA", "CAB", "CBA")],
                    samplingSeeds={str(seed): seed + 180000 for seed in seeds}, replayDrawsPerStep=32,
                    defaults=dict(EpsilonDecaySteps=65536, WarmupSteps=1028),
                    profiles={g: dict(BatchSize=batch, TrainEvery=period, TargetUpdateInterval=target)
                              for g, batch, period, target in (("A", 32, 4, 250), ("B", 16, 4, 250), ("C", 32, 8, 125))},
                    starts=[818201, 818223, 818247], policySeed=220018,
                    maps=[[i // 4, 18122000 + d] for i, d in enumerate((2, 3, 4, 6, 25, 26, 27, 29, 51, 53, 56, 59))],
                    modes=["normalized:1.8", "adaptive:1.15", "uniform"],
                    adaptive={"hotTemperature": 1.8, "patience": 500},
                    pair=["A/normalized:1.8", "B/normalized:1.8"])
    if number == 19:
        seeds = list(range(741, 747))
        return dict(groups=list("ABCD"), steps=81920, trainingSeeds=seeds,
                    orders=[list(order) for order in ("ABCD", "DCBA", "BDAC", "CADB", "ACBD", "DBCA")],
                    samplingSeeds={str(seed): seed + 190000 for seed in seeds}, replayDrawsPerStep=32,
                    defaults=dict(EpsilonDecaySteps=65536, WarmupSteps=1028, TrainEvery=4, TargetUpdateInterval=250),
                    profiles={g: dict(HiddenLayers=[40 if g in "BD" else 64, 64], BatchSize=32 if g in "AB" else 16)
                              for g in "ABCD"},
                    starts=[819201, 819223, 819247], policySeed=220019,
                    maps=[[i // 4, 19122000 + d] for i, d in enumerate((1, 2, 4, 5, 25, 26, 27, 28, 54, 57, 60, 61))],
                    modes=["normalized:1.8", "adaptive:1.15", "uniform"],
                    adaptive={"hotTemperature": 1.8, "patience": 500},
                    pair=["A/normalized:1.8", "B/normalized:1.8"])
    if number == 20:
        # Парный перенос способа обучения. Во всех группах меньше целей,
        # сохранены номера инициализаций, параметры и порядок запусков 019.
        cfg = design(19)
        cfg["defaults"]["TargetCount"] = 1
        cfg.update(starts=[820201, 820223, 820247], policySeed=220020,
                   maps=[[i // 4, 20122000 + d] for i, d in enumerate((1, 2, 3, 4, 25, 26, 30, 31, 50, 51, 54, 55))])
        return cfg
    if number in (21, 22):
        cfg = design(19)
        del cfg["orders"], cfg["adaptive"]
        links = {prefix + g: [n, g] for prefix, n in (("one", 20), ("three", 19)) for g in "ABCD"}
        profiles = {alias: dict(cfg["profiles"][g], TargetCount=1 if n == 20 else 3)
                    for alias, (n, g) in links.items()}
        pair = ["oneA/normalized:1.8", "threeA/normalized:1.8"]
        cfg.update(sourceGroups=links, groups=list(links), profiles=profiles, evaluationTargets=1 if number == 21 else 3,
                   starts=[821201, 821223, 821247], policySeed=220021, modes=["normalized:1.8", "uniform"],
                   maps=[[i // 4, 21122000 + d] for i, d in enumerate((1, 2, 4, 5, 25, 26, 29, 30, 49, 52, 53, 55))],
                   pair=pair if number == 21 else pair[::-1])
        return cfg
    if number in (23, 24):
        cfg = design(19)
        seeds = list(range(841, 847))
        encodings = dict(A="", B="xy1200", C="polar300", D="xy300")
        cfg["defaults"]["TargetCount"] = 3 if number == 23 else 1
        del cfg["adaptive"]
        cfg.update(trainingSeeds=seeds, samplingSeeds={str(s): 230000 + s for s in seeds},
                   inputEncodings=encodings,
                   profiles={g: dict(HiddenLayers=[64, 64], BatchSize=32,
                                     Notes=("blame-input-v1:" + tag if tag else ""))
                             for g, tag in encodings.items()},
                   modes=["normalized:1.8", "greedy", "uniform"], starts=[823201, 823223, 823247],
                   maps=[[i // 4, 23122000 + d] for i, d in enumerate((1, 2, 3, 4, 25, 26, 27, 28, 49, 50, 52, 53))],
                   policySeed=220023, pair=["A/normalized:1.8", "D/normalized:1.8"],
                   contrasts=["AD", "AB", "CD", "AC", "BD"], interaction=["B-A", "D-C"])
        return cfg
    if number in (25, 26):
        cfg = design(19)
        seeds = list(range(941, 947))
        cfg["defaults"]["TargetCount"] = 3 if number == 25 else 1
        del cfg["adaptive"]
        screening = [[1 + i // 4, 25122500 + d] for i, d in enumerate((26, 29, 30, 31, 50, 51, 52, 53))]
        cfg.update(trainingSeeds=seeds, samplingSeeds={str(s): 250000 + s for s in seeds},
                   modes=["normalized:1.8", "uniform"], starts=[825201, 825223, 825247],
                   maps=[[i // 4, 25122000 + d] for i, d in enumerate((1, 2, 4, 5, 26, 28, 29, 32, 51, 54, 55, 58))],
                   policySeed=220025, probe=dict(maps=screening, starts=[925201, 925223, 925247], policySeed=320025))
        return cfg
    if number in (27, 28):
        cfg = design(number - 2)
        seeds = list(range(1041, 1047))
        screening = [[1 + i // 4, 27122500 + d] for i, d in enumerate((25, 26, 27, 28, 51, 52, 54, 56))]
        cfg.update(trainingSeeds=seeds, samplingSeeds={str(s): 270000 + s for s in seeds},
                   stages=[20480, 40960, 81920], starts=[827201, 827223, 827247],
                   maps=[[i // 4, 27122000 + d] for i, d in enumerate((1, 2, 3, 4, 25, 27, 28, 30, 50, 52, 53, 55))],
                   policySeed=220027, probe=dict(maps=screening, starts=[927201, 927223, 927247], policySeed=320027),
                   pair=["full/normalized:1.8", "early/normalized:1.8"])
        return cfg
    if number in (29, 30):
        source = number - 4
        cfg = design(source)
        del cfg["probe"], cfg["orders"]
        groups = ["A", "B"]
        cfg.update(sourceRound=source, groups=groups, profiles={g: cfg["profiles"][g] for g in groups},
                   starts=[829201, 829223, 829247], policySeed=220029,
                   maps=[[i // 4, 29122000 + d] for i, d in enumerate((1, 2, 3, 4, 26, 27, 30, 31, 51, 56, 58, 64))],
                   evaluationTargets=cfg["defaults"]["TargetCount"], recoveryPause=1000,
                   adaptive=dict(hotTemperature=6, patience=1000),
                   modes=["normalized:1.8", "adaptive:1.8", "normalized:6", "uniform"],
                   pair=["A/normalized:1.8", "A/adaptive:1.8"])
        return cfg
    if number in (31, 32):
        from batch_schedule import design_fields
        cfg = design(number - 6)
        del cfg["probe"]
        seeds = list(range(1141, 1147))
        cfg.update(trainingSeeds=seeds, samplingSeeds={str(s): 310000 + s for s in seeds},
                   starts=[831201, 831223, 831247], policySeed=220031,
                   maps=[[i // 4, 31122000 + d] for i, d in enumerate((1, 3, 4, 5, 25, 27, 28, 30, 53, 54, 55, 57))],
                   **design_fields())
        return cfg
    if number in (33, 34):
        from network_depth import design_fields
        cfg = design(number - 8)
        del cfg["probe"]
        seeds = list(range(1241, 1247))
        cfg.update(trainingSeeds=seeds, samplingSeeds={str(s): 330000 + s for s in seeds},
                   starts=[833201, 833223, 833247], policySeed=220033,
                   maps=[[i // 4, 33122000 + d] for i, d in enumerate((1, 2, 3, 4, 25, 27, 29, 30, 52, 54, 56, 57))],
                   **design_fields())
        return cfg
    if number in (35, 36):
        from routing_study import design_fields
        cfg = design(number - 10)
        del cfg["probe"]
        cfg.update(design_fields())
        return cfg
    if number in (37, 38):
        source = number - 6
        cfg = design(source)
        cfg.update(sourceRound=source, probeWidths=[2, 3],
                   probe=dict(maps=[[1 + i // 4, 37122500 + d] for i, d in
                                    enumerate((25, 26, 28, 29, 49, 52, 55, 56))],
                              starts=[937201, 937223, 937247], policySeed=320037),
                   starts=[837201, 837223, 837247], policySeed=220037,
                   maps=[[i // 4, 37122000 + d] for i, d in
                         enumerate((1, 2, 3, 5, 26, 28, 29, 31, 51, 54, 55, 56))],
                   evaluationTargets=cfg["defaults"]["TargetCount"], recoveryPause=1000,
                   adaptive=dict(hotTemperature=6, patience=1000),
                   modes=["normalized:1.8", "adaptive:1.8", "uniform"],
                   pair=["A/normalized:1.8", "A/adaptive:1.8"],
                   forecastArms=[g + "/" + mode for g in cfg["groups"]
                                 for mode in ("normalized:1.8", "adaptive:1.8")])
        return cfg
    if number in (39, 40):
        from yoked_study import design_fields
        source = number - 6
        cfg = design(source)
        del cfg["orders"]
        cfg.update(sourceRound=source, evaluationTargets=cfg["defaults"]["TargetCount"], **design_fields())
        return cfg
    if number in (41, 42):
        from compact_transfer import compact_fields
        cfg = design(number - 8)
        seeds = list(range(1441, 1447))
        cfg.update(trainingSeeds=seeds, samplingSeeds={str(s): 410000 + s for s in seeds},
                   starts=[841201, 841223, 841247], policySeed=220041,
                   maps=[[i // 4, 41122000 + d] for i, d in enumerate((0, 1, 2, 3, 25, 26, 29, 30, 49, 60, 61, 62))],
                   evaluationTargets=cfg["defaults"]["TargetCount"], **compact_fields())
        return cfg
    if number in (43, 44):
        from shape_batch import setup
        cfg = design(number - 2)
        seeds = list(range(1541, 1547))
        cfg.update(trainingSeeds=seeds, samplingSeeds={str(s): 430000 + s for s in seeds},
                   starts=[843201, 843223, 843247], policySeed=220043,
                   maps=[[i // 4, 43122000 + d] for i, d in enumerate((1, 2, 3, 5, 24, 25, 29, 30, 53, 56, 59, 63))],
                   **setup())
        return cfg
    if number in (45, 46):
        from density_cross import prior, references
        source, home = references(number)
        cfg = design(source)
        del cfg["orders"]
        native, _, checksum = prior(home)
        cfg.update(sourceRound=source, evaluationTargets=native["evaluationTargets"], nativeConclusion=checksum)
        return cfg
    raise ValueError("Нет заранее зафиксированного дизайна")


def make_profile(base, cfg, group, seed, name):
    settings = {**base, **cfg["defaults"], **cfg["profiles"][group], "Seed": seed, "Name": name}
    if group in cfg.get("frozenXY", {}):
        coords = cfg["frozenXY"][group][str(seed)]
        check(not settings["RandomizeWalls"], "Фиксированная карта не должна меняться")
        settings["Walls"] = [dict(wall, X=x, Y=y)
                             for wall, (x, y) in zip(settings["Walls"], coords, strict=True)]
    return settings


def prepare(number, dll):
    folder = SERIES / f"round-{number:03}"
    reg = folder / "registration"
    verified_reviews(SERIES)
    check(completed_rounds(SERIES) == list(range(1, number)), "Нужно проверить предыдущие раунды")
    evidence = read_json(DOCS / "research-evidence.json")["rounds"]
    memo = (SERIES / "knowledge/next-context.md").read_bytes()
    verify_memory(SERIES, memo, evidence, number)
    protocol = (DOCS / f"round-{number:03}-preregistration.md").read_bytes()
    forecast, _ = sections(protocol.decode("utf-8"))
    cfg = design(number)
    if number >= 21:
        from forecast_binding import bind_forecasts
        from forecast_errors import POINTS
        bind_forecasts(number, forecast, cfg, POINTS.get(number))
    files = {"next-context.md": memo, "protocol.md": protocol, "request.md": memo + b"\n" + protocol}
    for name, data in files.items():
        path = reg / name
        if not path.exists():
            with publish_new(path) as stage:
                stage.write_bytes(data)
        check(path.read_bytes() == data, "Изменились входные данные опыта")
    if number >= 15:
        selection = folder / "map-selection.json"
        selection_data = read_json(selection)
        check(selection_data.get("targetCount", 3) == evaluation_targets(cfg)
              and all(r["initial"] == evaluation_targets(cfg) for r in selection_data["results"]),
              "Раскладки построены для другого числа целей")
        check(selection_data["selected"] == cfg["maps"] and selection_data["starts"] == cfg["starts"],
              "Не подтверждён исходный набор карт и стартов")
        cfg["mapSelection"] = digest(selection)
    if "probe" in cfg:
        from short_probe import check_design
        screening = folder / "screen-selection.json"
        check_design(cfg, read_json(screening))
        cfg["probeGeometry"] = digest(screening)
    source = SERIES / "round-011/profiles/n3-seed141.json"
    hashes = {}
    base = read_json(source)
    if "sourceGroups" in cfg:
        from frozen_transfer import prepare_sources
        cfg["round"] = number
        hashes = prepare_sources(cfg, folder)
    if "sourceRound" in cfg:
        prior = SERIES / f"round-{cfg['sourceRound']:03}"
        origin = read_json(prior / "registration/registration.json")
        cfg["sourceRegistration"] = digest(prior / "registration/registration.json")
        check(cfg["sourceRegistration"] == read_json(prior / "status.json")["registration"]
              and origin["steps"] == cfg["steps"], "Исходное обучение не подтверждено")
    for group in ([] if "sourceGroups" in cfg else cfg["groups"]):
        for seed in cfg["trainingSeeds"]:
            model = f"{group}-seed{seed}"
            path = folder / "profiles" / (model + ".json")
            if "sourceRound" in cfg:
                profile = prior / "profiles" / (model + ".json")
                check(digest(profile) == origin["profileHashes"][model], "Изменился исходный профиль")
                settings = read_json(profile)
            else:
                settings = make_profile(base, cfg, group, seed, f"Эра Блейма {number:03} · {model}")
            save(path, settings)
            hashes[model] = digest(path)
    existing = reg / "design.json"
    timestamp = read_json(existing)["registeredUtc"] if existing.exists() else datetime.now(timezone.utc).isoformat()
    cfg.update(format="transfer-v1", round=number, registeredUtc=timestamp, files={k: digest(reg / k) for k in files},
               forecasts=len(evidence), horizon=20000, profileHashes=hashes, dll=digest(dll), baseProfile=digest(source))
    save(existing, cfg)
    return cfg, folder


def train(number, dotnet, dll):
    cfg, folder = prepare(number, dll)
    if "stages" in cfg and "probe" in cfg:
        from stage_selection import import_training
        cfg = import_training(cfg, folder, dotnet, dll)
    if "sourceGroups" in cfg:
        from frozen_transfer import source_data
        fields, _ = source_data(cfg, local=True)
        save(folder / "registration/registration.json", dict(cfg, **fields,
             designSha256=digest(folder / "registration/design.json")))
        print("Проверены источники готовых весов, обучений 0, сетей", len(fields["weights"]))
        return
    if "sourceRound" in cfg:
        prior = SERIES / f"round-{cfg['sourceRound']:03}"
        origin = read_json(prior / "registration/registration.json")
        models = cfg["profileHashes"]
        weights = {model + ".gz": origin["weights"][model + ".gz"] for model in models}
        check(digest(prior / "training.sqlite3") == origin["trainingDatabase"] and all(
              digest(prior / "weights" / name) == sha for name, sha in weights.items()), "Повреждён исходный архив")
        final = dict(cfg, weights=weights,
             designSha256=digest(folder / "registration/design.json"), trainingDatabase=origin["trainingDatabase"],
             trainMs={k: origin["trainMs"][k] for k in models})
        if "probe" in cfg:
            from short_probe import run_screen
            final = run_screen(final, folder, dotnet, dll)
        save(folder / "registration/registration.json", final)
        print("Зарегистрированы замороженные сети", len(weights), "повторное обучение не проводилось")
        return
    weights, stats = {}, {}
    for j, seed in enumerate(cfg["trainingSeeds"]):
        groups = cfg["groups"]
        k = j % len(groups)
        order = cfg["orders"][j] if "orders" in cfg else groups[k:] + groups[:k]
        check(sorted(order) == sorted(groups), "Порядок блока не содержит все группы ровно по одному разу")
        for group in order:
            model = f"{group}-seed{seed}"
            profile = folder / "profiles" / (model + ".json")
            target = folder / "training" / model
            sampling = cfg.get("samplingSeeds", {}).get(str(seed))
            extra = ["--sampling-seed", str(sampling)] if sampling is not None else []
            if "replayDrawsPerStep" in cfg:
                extra += ["--replay-draws-per-step", str(cfg["replayDrawsPerStep"])]
            if not target.exists():
                check("stages" not in cfg, "Нет подтверждённого итога всех ступеней")
                subprocess.run([dotnet, str(dll), "train", "--settings", str(profile), "--steps", str(cfg["steps"]),
                                "--out", str(target), *extra], check=True, timeout=3600)
            s = read_json(target / "summary.json")
            check(s.get("samplingSeed") == sampling, "Неверное зерно выборки учебных примеров")
            if "inputEncodings" in cfg:
                from input_signal import check_encoding
                check_encoding(cfg, group, s.get("inputEncoding"), read_json(profile))
            if "replayDrawsPerStep" in cfg:
                from paired_training import verify_draws
                verify_draws(cfg, read_json(profile), s, group)
            if "HiddenLayers" in cfg["profiles"][group]:
                from network_depth import geometry
                expected = geometry(cfg["profiles"][group]["HiddenLayers"])["parameters"]
                check(s["parameterCount"] == expected, "Архитектура не совпадает с зарегистрированной")
            cp = target / "checkpoint.gz"
            check(s["steps"] == cfg["steps"] and s["seed"] == seed and s["initialSteps"] == 0
                  and s["checkpointSha256"] == digest(cp) and s["trainMs"] > 0
                  and s["parameterCount"] > 0 and s["updates"] > 0, "Некорректный результат обучения")
            dst = folder / "weights" / (model + ".gz")
            if not dst.exists():
                with publish_new(dst) as stage:
                    shutil.copyfile(cp, stage)
            check(digest(dst) == s["checkpointSha256"], "Копия весов изменилась")
            weights[dst.name] = digest(dst)
            stats[model] = s
            print(model, s["steps"], s["parameterCount"], round(s["trainMs"] / 1000, 3), flush=True)
    # Полные снимки и параметры сохраняем в отдельной БД исследования для восстановления и аудита.
    db_path = folder / "training.sqlite3"
    if not db_path.exists():
        with publish_new(db_path) as stage, closing(sqlite3.connect(stage)) as db, db:
            db.execute("CREATE TABLE models(name TEXT PRIMARY KEY, profile TEXT, stats TEXT, checkpoint BLOB)")
            for name, summary in stats.items():
                db.execute("INSERT INTO models VALUES (?,?,?,?)", (name,
                           (folder / "profiles" / (name + ".json")).read_text(encoding="utf-8"),
                           json.dumps(summary), (folder / "weights" / (name + ".gz")).read_bytes()))
    with closing(sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True)) as db:
        check(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)], "Ошибка архива")
        check(db.execute("SELECT COUNT(*) FROM models").fetchone()[0] == len(stats), "Неполный архив")
        for name, profile, metrics, payload in db.execute("SELECT * FROM models"):
            check(json.loads(metrics) == stats[name] and json.loads(profile) == read_json(folder / "profiles" / (name + ".json"))
                  and payload == (folder / "weights" / (name + ".gz")).read_bytes(), "Повреждение снимка в БД")
    final = dict(cfg, weights=weights, designSha256=digest(folder / "registration/design.json"),
                 trainMs={k: v["trainMs"] for k, v in stats.items()}, trainingDatabase=digest(db_path))
    if "explorationModes" in cfg:
        from routing_study import receipt
        final["routingReceipt"] = {name: receipt(s) for name, s in stats.items()}
    if "stages" in cfg and "probe" in cfg:
        from stage_selection import validate_selection
        validate_selection(final, folder, local=True)
    elif "stages" in cfg:
        from stage_training import validate_stages
        validate_stages(final, folder, local=True)
    elif "probe" in cfg:
        from short_probe import run_screen
        final = run_screen(final, folder, dotnet, dll)
    save(folder / "registration/registration.json", final)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("round", type=int)
    parser.add_argument("dll", type=Path)
    parser.add_argument("--dotnet", default="dotnet")
    args = parser.parse_args()
    train(args.round, args.dotnet, args.dll.resolve(strict=True))
