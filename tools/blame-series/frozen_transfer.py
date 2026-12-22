"""Связать несколько исходных обучений с общей проверкой при одной плотности целей."""
from itertools import product
import statistics

from paired_training import group_stats, retention, omit_each_map
from scientist_review import digest, read_json
from transfer_round import check, save, SERIES, DOCS


def model_sources(cfg):
    """Сопоставить идентификаторы проверки и исходные имена без копий весов."""
    links, seen = {}, set()
    check(list(cfg["sourceGroups"]) == cfg["groups"], "Нарушен состав или порядок исходных групп")
    check(len(set(cfg["groups"])) == len(cfg["groups"]) and len(set(cfg["trainingSeeds"])) == 6
          and len(cfg["trainingSeeds"]) == 6, "Неполный набор групп или блоков обучения")
    for group, seed in product(cfg["groups"], cfg["trainingSeeds"]):
        source, label = cfg["sourceGroups"][group]
        check(type(source) is int and 12 < source < cfg["round"] and label.isascii() and label.isalnum()
              and group.isascii() and group.isalnum() and type(seed) is int, "Неверная ссылка на модель")
        original = (source, f"{label}-seed{seed}")
        check(original not in seen, "Повторно использована одна и та же исходная сеть")
        seen.add(original)
        links[f"{group}-seed{seed}"] = original
    return links


def prepare_sources(cfg, folder):
    links = model_sources(cfg)
    sources, hashes, profiles = {}, {}, {}
    for n in sorted({n for n, model in links.values()}):
        root = SERIES / f"round-{n:03}"
        reg = root / "registration/registration.json"
        source = read_json(reg)
        check(source["round"] == n and digest(reg) == read_json(root / "status.json")["registration"]
              and source["steps"] == cfg["steps"] and "sourceRound" not in source and "sourceGroups" not in source,
              "Ожидается исходная серия обучения")
        check(source["trainingSeeds"] == cfg["trainingSeeds"] and source["samplingSeeds"] == cfg["samplingSeeds"]
              and source["replayDrawsPerStep"] == cfg["replayDrawsPerStep"], "Не совпали блоки обучения")
        hashes[str(n)] = digest(reg)
        sources[n] = source
    for alias, (n, original) in links.items():
        path = SERIES / f"round-{n:03}/profiles/{original}.json"
        source = sources[n]
        check(digest(path) == source["profileHashes"][original], "Изменён профиль обучения")
        group = alias.split("-")[0]
        profile = read_json(path)
        check(profile["TargetCount"] == cfg["profiles"][group]["TargetCount"] and all(
            profile[k] == v for k, v in {**cfg["defaults"], **cfg["profiles"][group]}.items()),
            "Профиль не соответствует плану")
        dest = folder / f"profiles/{alias}.json"
        save(dest, profile)
        profiles[alias] = digest(dest)
        check(profiles[alias] == digest(path), "Профиль отличается от источника")
    cfg.update(sourceRegistrations=hashes)
    return profiles


def source_data(cfg, local):
    links = model_sources(cfg)
    bases = {n: (SERIES / f"round-{n:03}/registration" if local else DOCS / f"review-{n:03}")
             for n, _ in links.values()}
    meta, runs, weights, times, dbs = {}, {}, {}, {}, {}
    for n, base in bases.items():
        path = base / "registration.json"
        s = read_json(path)
        check(digest(path) == cfg["sourceRegistrations"][str(n)] and s["round"] == n
              and s["trainingSeeds"] == cfg["trainingSeeds"] and s["steps"] == cfg["steps"],
              "Нарушена связь с зарегистрированным обучением")
        meta[n] = s
        dbs[str(n)] = s["trainingDatabase"]
        if local:
            check(digest(base.parent / "training.sqlite3") == s["trainingDatabase"], "Исходная база изменилась")
        else:
            for r in read_json(base / "Обучение.json"):
                runs[n, r["model"]] = r
    records = []
    for alias, (n, original) in links.items():
        source = meta[n]
        check(source["profileHashes"][original] == cfg["profileHashes"][alias], "Подмена профиля")
        weights[alias + ".gz"] = source["weights"][original + ".gz"]
        times[alias] = source["trainMs"][original]
        if local:
            check(digest(checkpoint(n, original)) == weights[alias + ".gz"], "Исходные веса изменились")
        else:
            records.append(dict(runs[n, original], model=alias, sourceRound=n, sourceModel=original))
    return dict(trainingDatabases=dbs, weights=weights, trainMs=times), records


def checkpoint(n, original):
    return SERIES / f"round-{n:03}/weights/{original}.gz"


def validate_sources(cfg, local):
    fields, records = source_data(cfg, local)
    check(all(cfg[k] == v for k, v in fields.items()), "Набор источников несогласован")
    return records


def compare_training_tasks(arms, cfg):
    """Сравниваем с сетью того же размера, обученной на целевой задаче."""
    mode = "/normalized:1.8"
    source, target = ("one", "three") if cfg["round"] == 21 else ("three", "one")
    check(cfg["round"] in (21, 22) and cfg["evaluationTargets"] == (1 if source == "one" else 3),
          "Изменилось направление переноса")
    check(cfg["pair"] == [source + "A" + mode, target + "A" + mode],
          "Основной блок сравнения должен быть A")
    for prefix, n, targets in (("one", 20, 1), ("three", 19, 3)):
        for label in "ABCD":
            alias = prefix + label
            check(cfg["sourceGroups"][alias] == [n, label] and cfg["profiles"][alias]["TargetCount"] == targets,
                  "Перепутаны источник или число учебных целей")
    summaries = {g: group_stats(arms[g + mode], cfg) for g in cfg["groups"]}
    alternatives = {}
    for label in "ABCD":
        left, right = source + label, target + label
        a, b = summaries[left], summaries[right]
        quality = retention(a, b)
        def mean(group, family):
            return statistics.mean(r["captures"] for r in arms[group] if r["family"] == family)
        positive = all(mean(right + mode, f) > mean("uniform", f) for f in (0, 1, 2))
        diffs = [y - x for x, y in zip(a["means"], b["means"], strict=True)]
        alternatives[label] = dict(reference=left, transferred=right, pairedDifferences=diffs, **quality,
                                   beatsUniformOnAllFamilies=positive, criterionMet=quality["retained"] and positive,
                                   excludingMap=omit_each_map(arms[left + mode], arms[right + mode]))
    return dict(pairedDomain="family>0", primary=summaries, transferComparisons=alternatives,
                criterionMet=alternatives["A"]["criterionMet"],
                hardGoals=[summaries[g+"A"]["goals"] for g in (source, target)],
                hardLate=[summaries[g+"A"]["late"] for g in (source, target)])
