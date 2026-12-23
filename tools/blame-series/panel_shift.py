"""Разведочный анализ смены условий для тех же сетей в 031→037 и 032→038.

Запуск из корня проекта через python -B tools/blame-series/panel_shift.py.
Все разности измеряются в целях за 20 000 ходов. Исходные решения не меняются.
"""

from collections import defaultdict
from fractions import Fraction
from itertools import combinations, product
import json
from statistics import correlation, mean
import sys

from audit_transfer import read_cases
from layout_isolation import audit_layout
from train_transfer import design
from transfer_round import DOCS, check, digest, read_json


FIXED = "normalized:1.8"
SWITCH = "adaptive:1.8"
HARD = (1, 2)
ALL = (0, 1, 2)
SPOTLIGHT = (37122055, 37122056)


def _read(n, docs):
    folder = docs / f"review-{n:03}"
    status = read_json(folder / "status.json")
    cfg = read_json(folder / "registration.json")
    csv = folder / "Заезды.csv"
    verification = folder / "verification.json"
    check(status["phase"] == "completed" and cfg["round"] == n and cfg["horizon"] == 20000
          and status["registration"] == digest(folder / "registration.json")
          and status["verification"] == digest(verification)
          and read_json(verification)["cases.csv"] == digest(csv),
          f"Не подтверждены регистрация или таблица {n:03}")
    check(all(cfg[k] == v for k, v in design(n).items()), f"Подмена условий {n:03}")
    layout = folder / "Отбор карт.json"
    maps = read_json(layout)
    check(digest(layout) == cfg["mapSelection"] and maps["selected"] == cfg["maps"]
          and maps["starts"] == cfg["starts"] and maps["targetCount"] == cfg["defaults"]["TargetCount"],
          f"Другие карты, старты или число целей в {n:03}")
    if n in (37, 38):
        isolation = folder / "Разделение карт.json"
        check(digest(isolation) == status["isolation"], "Изменён отчёт о разделении геометрий")
        audit_layout(cfg, read_json(isolation))

    training = read_json(folder / "Обучение.json")
    models = {f"{g}-seed{s}" for g, s in product("ABCD", cfg["trainingSeeds"])}
    check(len(training) == len(models) == 24 and {r["model"] for r in training} == models
          and {m + ".gz" for m in models} == set(cfg["weights"])
          and len(set(cfg["weights"].values())) == 24 and all(
              r["checkpointSha256"] == cfg["weights"][r["model"] + ".gz"]
              and r["model"].endswith(f"-seed{r['seed']}") and r["steps"] == 81920 for r in training),
          "Не подтверждены 24 исходных снимка")
    # read_cases проверяет каждое сочетание сети, карты и старта, хеш снимка,
    # поток действий, 40 окон и последние 5000 ходов.
    rows = read_cases(csv, cfg)
    source = dict(registrationSha256=status["registration"], csvSha256=digest(csv), dll=cfg["dll"],
                  starts=cfg["starts"], policySeed=cfg["policySeed"], maps=cfg["maps"], rows=len(rows))
    return cfg, training, rows, source


def _ranks(old, new):
    """Ранг 1 у лучшего. Связкам присваиваем средний ранг, без выбора по номеру."""
    seeds = sorted(old)
    check(old.keys() == new.keys() and len(seeds) == 6, "Неполная пара шестёрок")

    def ranks(scores):
        values = list(scores.values())
        return [1 + sum(x > scores[s] for x in values) + (values.count(scores[s]) - 1) / 2 for s in seeds]

    def leader(scores):
        best = [s for s in seeds if scores[s] == max(scores.values())]
        return best[0] if len(best) == 1 else None

    a, b = ranks(old), ranks(new)
    rho = correlation(a, b) if len(set(a)) > 1 and len(set(b)) > 1 else None
    order = [(old[i] - old[j]) * (new[i] - new[j]) for i, j in combinations(seeds, 2)]
    return dict(spearman=rho, concordant=sum(x > 0 for x in order), discordant=sum(x < 0 for x in order),
                tied=order.count(0), oldLeader=leader(old), newLeader=leader(new))


def _score(rows, families, omitted=(), *, pooled=False):
    """При исключениях сохраняем равный вес семейств независимо от числа карт."""
    sums = []
    for f in families:
        values = [r["captures"] for r in rows if r["family"] == f and r["mapSeed"] not in omitted]
        check(values, "Исключено целое семейство")
        sums.append((sum(values), len(values)))
    if pooled:
        return Fraction(sum(s for s, _ in sums), sum(k for _, k in sums))
    return mean(Fraction(s, k) for s, k in sums)


def _fixed(rows):
    by_network = defaultdict(list)
    for r in rows:
        if r["arm"].endswith("/" + FIXED):
            by_network[r["arm"].split("/")[0], r["trainSeed"]].append(r)
    check(len(by_network) == 24 and all(len(v) == 36 for v in by_network.values()),
          "Нужны все сети, включая проигравших отбор")
    return by_network


def _shift(before, after, families):
    a, b = ({k: _score(rows, families) for k, rows in sample.items()} for sample in (before, after))
    changes = [b[k] - a[k] for k in a]
    return dict(before=float(mean(a.values())), after=float(mean(b.values())), delta=float(mean(changes)),
                improved=sum(x > 0 for x in changes), tied=changes.count(0), worse=sum(x < 0 for x in changes))


def _pair(n, source, repeat):
    old, training, original, meta = source
    new, reused, current, _ = repeat
    check(new["sourceRound"] == n and new["sourceRegistration"] == meta["registrationSha256"]
          and training == reused and all(old[k] == new[k] for k in (
              "weights", "trainingDatabase", "profileHashes", "trainingSeeds", "samplingSeeds", "profiles")),
          "При повторной оценке нужна та же исходная шестёрка в каждом профиле")
    before, after = _fixed(original), _fixed(current)
    check(before.keys() == after.keys(), "Наборы сетей различаются")
    fixed = [row for rows in after.values() for row in rows]
    hard = _shift(before, after, HARD)
    hard.update(lateBefore=sum(r["tailCaptures"] >= 2 for rows in before.values() for r in rows if r["family"]),
                lateAfter=sum(r["tailCaptures"] >= 2 for r in fixed if r["family"]), count=576)
    ranks = {}
    for g in "ABCD":
        ranks[g] = _ranks(*({s: _score(data[g, s], HARD) for s in old["trainingSeeds"]}
                            for data in (before, after)))
    # Сравнение двух политик внутри нового набора включает все заезды шести A.
    # Фильтра по факту паузы и выбора победителей здесь нет.
    a, b = ([r for r in current if r["arm"] == f"A/{mode}"] for mode in (FIXED, SWITCH))
    check(len(a) == len(b) == 216, "Неполные данные сравнения политик A")

    def switch(omit):
        def difference(families, pooled=False):
            return float(_score(b, families, omit, pooled=pooled) - _score(a, families, omit, pooled=pooled))
        return dict(aSwitchHard=difference(HARD), aSwitchAll=difference(ALL),
                    aSwitchAllPooled=difference(ALL, True))

    dense = sorted(m for f, m in new["maps"] if f == 2)
    check(len(dense) == 4 and set(SPOTLIGHT) <= set(dense), "Не подтверждены карты с частыми препятствиями")
    base = _score([r for rows in before.values() for r in rows], HARD)
    singles = {str(m): float(_score(fixed, HARD, (m,)) - base) for f, m in new["maps"] if f in HARD}
    exclusions = []
    for omitted in combinations(dense, 2):
        score = _score(fixed, HARD, omitted)
        exclusions.append(dict(omitted=list(omitted), hardAfter=float(score),
                               hardDelta=float(score - base), **switch(omitted)))
    families = {str(f): _shift(before, after, (f,)) for f in ALL}
    for f in ALL:
        for key, rows in (("uniformBefore", original), ("uniformAfter", current)):
            families[str(f)][key] = float(_score([r for r in rows if r["arm"] == "uniform"], (f,)))
    return dict(sourceRound=n, targets=new["evaluationTargets"], networks=len(before),
                hard=hard, all=_shift(before, after, ALL), families=families, ranks=ranks,
                denseMeans={str(m): mean(r["captures"] for r in fixed if r["mapSeed"] == m) for m in dense},
                singleMapDelta=singles, exclusions=exclusions, **switch(()))


def report(docs=DOCS):
    """Четыре публичных таблицы, две плотности и все шесть исключений на каждой."""
    data = {n: _read(n, docs) for n in (31, 32, 37, 38)}
    hashes = [r["weightsSha256"] for n in (31, 32) for r in data[n][1]]
    check(len(set(hashes)) == 48 and all(len(h) == 64 and len(bytes.fromhex(h)) == 32 for h in hashes),
          "Не подтверждены 48 разных наборов весов")
    return dict(exploratory=True, policy=FIXED, horizon=20000, spotlight=list(SPOTLIGHT),
                inputs={f"{n:03}": source[3] for n, source in data.items()},
                pairs={f"{n + 6:03}": _pair(n, data[n], data[n + 6]) for n in (31, 32)})


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(report(), ensure_ascii=False, allow_nan=False, separators=(",", ":")))
