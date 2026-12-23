"""Сколько длится ожидание при двух режимах одной сети. Вторичный анализ полных заездов."""
import argparse
from collections import Counter
from itertools import product
import json
from statistics import mean

from audit_transfer import read_cases
from recovery import ADAPTIVE, CONTROL, CUTOFF, HORIZON, PAUSE
from transfer_round import DOCS, check, digest, read_json


ROUNDS = (29, 30, 37, 38, 39, 40, 41, 42, 43, 44)
WINDOWS = (1000, 10000)


def waiting(record, limit):
    """Пропущенное событие получает полное окно. На его границе ожидание тоже равно длине окна."""
    tau, event = record["pauseStep"], record["recoveryStep"]
    check(limit in WINDOWS and PAUSE <= tau <= CUTOFF and tau + limit <= HORIZON, "Неполное окно")
    check(not event or tau < event <= HORIZON, "Событие вне траектории")
    return min(event - tau, limit) if event else limit


def summarize_segment(pairs, limit):
    x, y = [], []
    for a, b in pairs:
        x.append(waiting(a, limit))
        y.append(waiting(b, limit))
    check(x, "В блоке нет подходящих пауз")
    # Разность берём до округления. Нуль означает лишь совпадение с учётом ограничения.
    return dict(control=sum(x), adaptive=sum(y), saved=sum(x) - sum(y),
                earlier=sum(v < u for u, v in zip(x, y)), later=sum(v > u for u, v in zip(x, y)),
                same=sum(v == u for u, v in zip(x, y)),
                lostThousand=sum(v - u >= 1000 for u, v in zip(x, y)),
                fasterButFewer=sum(v < u and b["captures"] < a["captures"]
                                   for u, v, (a, b) in zip(x, y, pairs, strict=True)),
                controlHits=sum(0 < a["recoveryStep"] <= a["pauseStep"] + limit for a, b in pairs),
                adaptiveHits=sum(0 < b["recoveryStep"] <= b["pauseStep"] + limit for a, b in pairs))


def matched_pairs(rows, cfg, group):
    keys = set(product(cfg["trainingSeeds"], (m for f, m in cfg["maps"] if f), cfg["starts"]))
    check(len(keys) == 144, "Ожидались 144 пары")
    index = {}
    for mode in (CONTROL, ADAPTIVE):
        table = index[mode] = {}
        for r in rows:
            if not r["family"] or r["arm"] != group + "/" + mode:
                continue
            key = seed, m, start = (r["trainSeed"], r["mapSeed"], r["start"])
            check(key in keys and key not in table and [r["family"], m] in cfg["maps"],
                  "Чужое или повторное условие")
            check(r["checkpointSha256"] == cfg["weights"][f"{group}-seed{seed}.gz"] and
                  r["policySeed"] == (cfg["policySeed"] + start) % 2**32 and
                  r["targetCount"] == cfg["evaluationTargets"], "Изменён профиль или старт")
            table[key] = r
        check(keys == table.keys(), "Недостающие заезды")
    for key in sorted(keys):
        a, b = [index[mode][key] for mode in (CONTROL, ADAPTIVE)]
        check(all(a[k] == b[k] for k in ("pauseStep", "prefixSha256", "checkpointSha256", "policySeed")),
              "Не совпало состояние до паузы")
        if a["pauseStep"] in (0, HORIZON):
            check(a["traceSha256"] == b["traceSha256"] and a["captures"] == b["captures"],
                  "Расхождение до первого действия со сменой")
        yield a, b


def group_stats(rows, cfg, group, recorded):
    pairs = list(matched_pairs(rows, cfg, group))
    blocks = []
    for seed in cfg["trainingSeeds"]:
        all_runs = [(a, b) for a, b in pairs if a["trainSeed"] == seed]
        sub = [(a, b) for a, b in all_runs if 0 < a["pauseStep"] <= CUTOFF]
        check(len(all_runs) == 24 and sub, "Пустой блок или нарушен состав пар")
        windows = {str(k): summarize_segment(sub, k) for k in WINDOWS}
        actual = windows["1000"]
        past = recorded["blocks"][len(blocks)]
        check((seed, len(sub), actual["controlHits"], actual["adaptiveHits"]) ==
              (past["seed"], past["eligible"], past["control"], past["adaptive"]),
              "Количество событий расходится с проверенным раундом")
        goals = [b["captures"]-a["captures"] for a, b in all_runs]
        blocks.append(dict(seed=seed, eligible=len(sub), windows=windows, goals=sum(goals),
                           better=sum(d > 0 for d in goals), worse=sum(d < 0 for d in goals)))
    check(sum(b["goals"] for b in blocks) == recorded["adaptive"]["goals"]-recorded["control"]["goals"],
          "Разошёлся полный счёт")
    result = dict(round=cfg["round"], targets=cfg["evaluationTargets"], profile=group,
                  eligible=sum(b["eligible"] for b in blocks), blocks=blocks,
                  noPause=sum(a["pauseStep"] == 0 for a, b in pairs),
                  tooLate=sum(a["pauseStep"] > CUTOFF for a, b in pairs),
                  control=recorded["control"]["goals"], adaptive=recorded["adaptive"]["goals"],
                  better=sum(b["better"] for b in blocks), worse=sum(b["worse"] for b in blocks),
                  betterSeeds=sum(b["goals"] > 0 for b in blocks))
    for k in WINDOWS:
        name = str(k)
        def values(field):
            return [b["windows"][name][field] for b in blocks]
        def equal_weight(field):
            return mean(x/b["eligible"] for x, b in zip(values(field), blocks, strict=True))
        changes = values("saved")
        result[name] = dict(control=equal_weight("control"), adaptive=equal_weight("adaptive"),
                            saved=equal_weight("saved"), earlierSeeds=sum(d > 0 for d in changes),
                            laterSeeds=sum(d < 0 for d in changes),
                            **{field: sum(values(field)) for field in
                               ("earlier", "later", "same", "controlHits", "adaptiveHits", "lostThousand", "fasterButFewer")})
    return result


def one_round(n):
    check(n in ROUNDS, "Вне сводки")
    base = DOCS / f"review-{n:03}"
    status = read_json(base / "status.json")
    cfg = read_json(base / "registration.json")
    checks = read_json(base / "verification.json")
    csv, conclusion = base / "Заезды.csv", base / "Итог.json"
    check(cfg["round"] == n and cfg["horizon"] == HORIZON and cfg["recoveryPause"] == PAUSE and
          cfg["adaptive"] == {"hotTemperature": 6, "patience": PAUSE}, "Неподходящая политика")
    check(digest(base / "registration.json") == status["registration"] and
          digest(base / "verification.json") == status["verification"] and
          digest(csv) == checks["cases.csv"] and digest(conclusion) == checks["conclusion.json"],
          "Не подтверждены исходные данные")
    rows = read_cases(csv, cfg)
    recorded = read_json(conclusion)["recovery"]
    return [group_stats(rows, cfg, group, recorded[group]) for group in cfg["groups"]]


def overview(groups):
    """Каждый профиль внутри раунда имеет один голос. Числа событий суммируются отдельно."""
    result = dict(groups=len(groups), paired=len(groups)*144, eligible=sum(g["eligible"] for g in groups),
                  scoreUp=sum(g["adaptive"] > g["control"] for g in groups),
                  scoreChange=mean((g["adaptive"]-g["control"])/144 for g in groups))
    for field in ("better", "worse", "betterSeeds", "control", "adaptive", "noPause", "tooLate"):
        result[field] = sum(g[field] for g in groups)
    check(result["eligible"] + result["noPause"] + result["tooLate"] == result["paired"],
          "Количество пар до и после отбора не сходится")
    for k in WINDOWS:
        v = [g[str(k)] for g in groups]
        totals = {field: sum(b[field] for b in v) for field in
                  ("earlier", "same", "later", "earlierSeeds", "laterSeeds", "controlHits", "adaptiveHits",
                   "lostThousand", "fasterButFewer")}
        averages = {field: mean(b[field] for b in v) for field in ("control", "adaptive", "saved")}
        nr = result["eligible"]
        windows = [b["windows"][str(k)] for g in groups for b in g["blocks"]]
        raw = {s: sum(x[s] for x in windows) for s in ("control", "adaptive", "saved")}
        rounds = sorted({g["round"] for g in groups})
        by_round = [mean(g[str(k)]["saved"] for g in groups if g["round"] == r) for r in rounds]
        check(totals["earlier"] + totals["same"] + totals["later"] == nr, "Потеряны сравнения")
        result[str(k)] = dict(**totals, **averages, sums=raw, pairMean=raw["saved"]/nr,
                              roundMean=mean(by_round), improved=sum(b["saved"] > 0 for b in v),
                              minSaved=min(b["saved"] for b in v), maxSaved=max(b["saved"] for b in v))
    return result


def report():
    groups = [r for n in ROUNDS for r in one_round(n)]
    check(len(groups) == 34 and Counter(g["targets"] for g in groups) == {1: 17, 3: 17}, "Неполный набор")
    return dict(groups=groups, all=overview(groups), byTargets={str(t): overview(
        [g for g in groups if g["targets"] == t]) for t in (1, 3)},
        baseline=overview([g for g in groups if g["profile"] == "A"]))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify", action="store_true")
    args = cli.parse_args()
    data = report()
    if args.verify:
        check(data == read_json(DOCS / "waiting-time.json"), "Изменилась сводка ожиданий")
        print("Проверено пар на сложных картах", data["all"]["paired"])
    else:
        print(json.dumps(data, ensure_ascii=False, indent=2))
