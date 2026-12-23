"""Перенос расписания температуры между стартами, 039–040."""
import json
from statistics import mean

from hot_masks import check_mask, check_donor
from paired_training import omit_each_map
from recovery import ADAPTIVE, CONTROL, HOT_FIELDS, recovery_outcomes
from transfer_round import check, digest, paired_interval


YOKED = "yoked:1.8"
MASKS = ("hotMask", "captureMask", "multiCaptures")
DONOR = ("donorStart", "donorTraceSha256", "donorFileSha256")
PACKET = "adaptivePacketSha256"
COLUMNS = MASKS + DONOR + (PACKET,)


def design_fields():
    return dict(starts=[839201, 839223, 839247], policySeed=220039,
                maps=[[i // 4, 39122000 + d] for i, d in enumerate((1, 2, 3, 4, 26, 27, 30, 31, 49, 50, 53, 54))],
                recoveryPause=1000, adaptive=dict(hotTemperature=6, patience=1000),
                yokedOffset=1, modes=[CONTROL, ADAPTIVE, YOKED, "uniform"],
                pair=["D/" + YOKED, "D/" + ADAPTIVE],
                forecastArms=[g + "/" + mode for g in "ABCD" for mode in (CONTROL, ADAPTIVE, YOKED)])


def arguments(policy, model, family, map_seed, dst):
    if policy == "adaptive":
        return ["--record-masks", "1"]
    if policy == "yoked":
        source = dst / f"{model}-adaptive-1.8-f{family}-m{map_seed}.json"
        check(source.is_file() and source.with_suffix(".sha256").read_text("ascii").strip() == digest(source),
              "Отсутствует проверенное расписание температуры для донора")
        return ["--yoked-from", str(source)]
    return []


def fields(case, model, mode, dst):
    if mode == ADAPTIVE:
        data = {k: case[k] for k in MASKS}
        source = dst / f"{model}-adaptive-1.8-f{case['family']}-m{case['mapSeed']}.json"
        data[PACKET] = digest(source)
        return data
    if mode == YOKED:
        return {k: case[k] for k in MASKS + DONOR}
    return {}


def parse_row(row):
    """Пустые колонки CSV относятся только к другим режимам."""
    mode = row["arm"].split("/")[-1]
    contract = {ADAPTIVE: MASKS + (PACKET,), YOKED: MASKS + DONOR}.get(mode, ())
    check(all(k in row and type(row[k]) is str and bool(row[k]) == (k in contract) for k in COLUMNS),
          "Нарушена схема связей расписаний")
    for k in COLUMNS:
        if k not in contract:
            del row[k]
    if contract:
        row["multiCaptures"] = json.loads(row["multiCaptures"])
    if mode == YOKED:
        row["donorStart"] = int(row["donorStart"])


def validate_raw(row, cfg):
    policy = row["policy"]
    if policy not in ("adaptive", "yoked"):
        check(not any(k in row for k in COLUMNS), "Неожиданная маска у контроля")
        return
    check(row["policy"] in ("adaptive", "yoked") and row["hotTemperature"] == 6 and row["patience"] == 1000
          and row["temperature"] == 1.8 and row["targetCount"] == cfg["evaluationTargets"],
          "Другая политика в исходном пакете")
    check_mask(dict(row, bins=[w["captures"] for w in row["windows"]]), cfg["evaluationTargets"], policy == "yoked")


def verify_links(arms, cfg):
    starts = cfg["starts"]
    check(len(starts) == 3 and cfg["yokedOffset"] == 1, "Не совпала перестановка стартов")
    def index(rows, yoked):
        result = {}
        for r in rows:
            check_mask(r, cfg["evaluationTargets"], yoked)
            key = r["trainSeed"], r["mapSeed"], r["start"]
            check(key not in result, "Повтор траектории для проверки расписания")
            result[key] = r
        return result
    for g in cfg["groups"]:
        own, other = (index(arms[g + "/" + m], m == YOKED) for m in (ADAPTIVE, YOKED))
        check(own.keys() == other.keys() and len(own) == 216, "Неполный набор расписаний")
        for (s, m, start), r in other.items():
            neighbor = starts[(starts.index(start) + 1) % 3]
            donor = own[s, m, neighbor]
            reference = own[s, m, start]
            check_donor(r, donor, starts, reference[PACKET])
            check(reference[PACKET] == donor[PACKET] and r["policySeed"] == reference["policySeed"]
                  and r["checkpointSha256"] == reference["checkpointSha256"], "Другая сеть или поток получателя")
            if reference["hotMask"] == r["hotMask"]:
                check(reference["traceSha256"] == r["traceSha256"],
                      "На одном старте при том же расписании получились разные траектории")


def scores(rows, seeds):
    hard = [r for r in rows if r["family"]]
    totals = [sum(r["captures"] for r in hard if r["trainSeed"] == s) for s in seeds]
    return dict(count=len(hard), totals=totals, goals=sum(totals), allGoals=sum(r["captures"] for r in rows),
                late=sum(r["tailCaptures"] >= 2 for r in hard),
                active=sum(sum(v > 0 for v in r["bins"]) for r in hard),
                **{k: sum(r[k] for r in hard) for k in HOT_FIELDS})


def contrast(other, own, cfg):
    seeds = cfg["trainingSeeds"]
    a, b = [scores(rows, seeds) for rows in (other, own)]
    n = a["count"]
    block = n // 6
    check(n == b["count"] and block in (24, 96) and all(a[k] == b[k] for k in ("hotSteps", "hotSwitches")),
          "Не совпадает бюджет высокой температуры")
    diffs = [(q-p)/block for p, q in zip(a["totals"], b["totals"], strict=True)]
    wins = sum(d > 0 for d in diffs)
    limits = dict(hard=a["goals"] > 0 and 10*b["goals"] >= 11*a["goals"], wins=wins >= 4,
                  all=a["allGoals"] > 0 and 10*b["allGoals"] >= 9*a["allGoals"],
                  late=20*(a["late"]-b["late"]) <= n, active=20*(a["active"]-b["active"]) <= 40*n)
    return dict(donor=a, own=b, differences=diffs, mean=mean(diffs), interval95=paired_interval(diffs),
                improvedSeeds=wins, thresholds=limits, criterionMet=all(limits.values()),
                excludingMap=omit_each_map(other, own),
                excludingSeed={str(s): mean(diffs[:i]+diffs[i+1:]) for i, s in enumerate(seeds)})


def outcomes(arms, cfg):
    from train_transfer import design
    check(cfg["round"] in (39, 40) and all(cfg[k] == v for k, v in design(cfg["round"]).items()),
          "Неверная схема передачи расписаний")
    verify_links(arms, cfg)
    controls = {k: v for k, v in arms.items() if not k.endswith("/" + YOKED)}
    original = dict(cfg, modes=[CONTROL, ADAPTIVE, "uniform"], pair=["A/" + CONTROL, "A/" + ADAPTIVE])
    recovery = recovery_outcomes(controls, original)["recovery"]
    reports = {}
    for group in [*cfg["groups"], "all"]:
        groups = cfg["groups"] if group == "all" else [group]
        other, own = ([r for g in groups for r in arms[g + "/" + mode]] for mode in (YOKED, ADAPTIVE))
        reports[group] = contrast(other, own, cfg)
    return dict(pairedDomain="family>0", recovery=recovery, schedules=reports, criterionMet=reports["D"]["criterionMet"])
