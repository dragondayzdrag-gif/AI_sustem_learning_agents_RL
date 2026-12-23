"""Проверить на той же игровой задаче готовые сети с другой плотностью целей при обучении."""
import json
from statistics import mean

from paired_training import retention
from transfer_round import check, digest, DOCS, paired_interval, read_json


def references(n):
    check(n in (45, 46), "Нужно одно из направлений переноса 045 или 046")
    return n - 2, 89 - n


def prior(n):
    folder = DOCS / f"review-{n:03}"
    reg = folder / "registration.json"
    status = read_json(folder / "status.json")
    manifest = folder / "verification.json"
    result = folder / "Итог.json"
    check(digest(reg) == status["registration"] and digest(manifest) == status["verification"] and
          digest(result) == read_json(manifest)["conclusion.json"], "Изменились исходные результаты")
    return read_json(reg), read_json(result), digest(result)


def forecast(n):
    """Базовый счёт с поправкой на перенос из 021 или 022 и относительные эффекты исходных весов."""
    source, home = references(n)
    _, native, _ = prior(home)
    _, origin, _ = prior(source)
    cfg, old, _ = prior(n - 24)
    a, b = (old["primary"][x.split("/")[0]] for x in cfg["pair"])
    check(cfg["evaluationTargets"] == (1 if n == 45 else 3), "Не совпало направление")
    def adjust(x, y):
        return [(1+y["goals"]/x["goals"])/2, (1+(144-y["late"])/(144-x["late"]))/2]
    score, late = adjust(a, b)
    values = []
    for g in "ABEF":
        for mode in ("control", "adaptive"):
            base = native["recovery"]["A"][mode]
            profiles = origin["recovery"]
            mult, failures = adjust(profiles["A"][mode], profiles[g][mode])
            values.append([base["goals"]/144*score*mult, 144-(144-base["late"])*late*failures])
    check(all(0 <= y <= 144 and x > 0 for x, y in values), "Оценка за пределами")
    return dict(values=values, rows=[[round(x), round(y)] for x, y in values], score=score, late=late)


def forecasts():
    return [forecast(n) for n in (45, 46)]


def comparison(original, other):
    change = [y-x for x, y in zip(original["means"], other["means"], strict=True)]
    return dict(**retention(original, other), mean=mean(change), interval95=paired_interval(change),
                differences=change, hardRatio=other["goals"]/original["goals"],
                totalRatio=other["allGoals"]/original["allGoals"],
                lateChange=(other["late"]-original["late"])/144,
                activeChange=(other["active"]-original["active"])/5760)


def reports(arms, cfg, adaptive, fixed):
    from audit_transfer import read_cases
    source, home = references(cfg["round"])
    base, observed, checksum = prior(home)
    trained, _, _ = prior(source)
    check(cfg["sourceRound"] == source and cfg["weights"] == trained["weights"] and
          cfg["trainMs"] == trained["trainMs"] and cfg["defaults"] == trained["defaults"] and
          cfg["mapSelection"] == base["mapSelection"] and cfg["nativeConclusion"] == checksum and
          all(base[k] == cfg[k] for k in ("starts", "maps", "policySeed", "horizon", "evaluationTargets",
                                          "profiles", "trainingSeeds", "samplingSeeds", "modes", "adaptive",
                                          "recoveryPause", "steps", "replayDrawsPerStep")),
          "Не совпали условия прямого и перекрёстного испытания")
    folder = DOCS / f"review-{home:03}"
    csv = folder / "Заезды.csv"
    check(digest(csv) == read_json(folder/"verification.json")["cases.csv"], "Сменились исходные заезды")
    def trajectories(rows):
        return sorted((r["mapSeed"], r["start"], r["policySeed"], r["traceSha256"], r["captures"])
                      for r in rows if r["arm"] == "uniform")
    baseline = trajectories(read_cases(csv, base))
    check(len(baseline) == 36 and trajectories(arms["uniform"]) == baseline,
          "Различаются траектории равномерного выбора на тех же картах")
    def contrast(native, cross):
        left, right = native["primary"], cross["primary"]
        diffs = {g: comparison(left[g], right[g]) for g in "ABEF"}
        shifts = [e-a for e, a in zip(diffs["E"]["differences"], diffs["A"]["differences"], strict=True)]
        return dict(withinProfile=diffs, crossEvsNativeA=comparison(left["A"], right["E"]),
                    changeOfGap=dict(differences=shifts, mean=mean(shifts), interval95=paired_interval(shifts)))
    return dict(source=source, home=home, uniformMatches=len(baseline),
                adaptive=contrast(observed, adaptive), fixed=contrast(observed["fixed"], fixed))


if __name__ == "__main__":
    print(json.dumps(forecasts(), indent=2))
