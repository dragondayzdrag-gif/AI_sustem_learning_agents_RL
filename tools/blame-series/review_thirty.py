"""Независимый пересчёт решений 021–030 и проверка обещаний накопительного разбора 020."""
import argparse
import json
import re
from fractions import Fraction
from statistics import median, mean

from audit_history import early, original_transitions, overnight
from audit_transfer import audit, read_cases
from forecast_errors import describe, evaluate, reference_table, for_round
from manual_hits import read_manual
from review_twenty import compare_inventory, compare_memory, transfers
from selection_sensitivity import report as selection_report
from transfer_round import check, digest, read_json, save, SERIES, DOCS, PROJECT


# Ручная сверка качественного прогноза главного решения с текстами протоколов.
# Отдельные решения об отборе, времени двух задач и сравнении с T = 6 сюда не входят.
PREDICTED = {21: False, 22: False, 23: True, 24: True, 25: False, 26: True,
             27: False, 28: False, 29: True, 30: True}


def score_gate(n, cfg, rows):
    """По исходным строкам, не используя готовые primary, thresholds и criterionMet."""
    seeds = cfg["trainingSeeds"]
    left, right = cfg["pair"]

    def subset(arm):
        if n not in (27, 28):
            return [r for r in rows if r["arm"] == arm]
        # Одна и та же траектория может быть выбрана обоими способами.
        rule = arm.split("/")[0]
        return [r for r in rows if r["arm"] != "uniform" and
                cfg["schedules"][str(r["trainSeed"])]["choices"][rule] + "/normalized:1.8" == r["arm"]]

    def summarize(data):
        hard = [r for r in data if r["family"]]
        check(len(data) == 216 and len(hard) == 144, "Неполная группа проверки")
        return dict(total=sum(r["captures"] for r in data), hard=sum(r["captures"] for r in hard),
                    perSeed=[sum(r["captures"] for r in hard if r["trainSeed"] == s) for s in seeds],
                    active=sum(x > 0 for r in hard for x in r["bins"]),
                    late=sum(r["tailCaptures"] >= 2 for r in hard))

    x, y = subset(left), subset(right)
    a, b = summarize(x), summarize(y)
    uniform = [r for r in rows if r["arm"] == "uniform"]
    def family(subset, f):
        return mean(r["captures"] for r in subset if r["family"] == f)
    gates = dict(uniform=all(family(y, f) > family(uniform, f) for f in (0, 1, 2)),
                 late=20 * (a["late"] - b["late"]) <= 144)
    pairs = list(zip(a["perSeed"], b["perSeed"], strict=True))
    if n in (23, 24):
        gates.update(hard=a["hard"] > 0 and b["hard"] * 10 >= a["hard"] * 11,
                     total=b["total"] * 20 >= a["total"] * 19, seeds=sum(j > i for i, j in pairs) >= 4)
    else:
        gates.update(hard=a["hard"] > 0 and b["hard"] * 10 >= a["hard"] * 9,
                     total=a["total"] > 0 and b["total"] * 10 >= a["total"] * 9)
        if n < 29:
            gates["seeds"] = sum(i > 0 and j * 10 >= i * 9 for i, j in pairs) >= 4
    if n < 29:
        gates["active"] = 20 * (a["active"] - b["active"]) <= 144 * 40
    if n in (23, 24, 25, 26):
        group = "D" if n <= 24 else "B"
        times = cfg["trainMs"]
        ratios = [times[f"{group}-seed{s}"] / times[f"A-seed{s}"] for s in seeds]
        gates["time"] = median(ratios) <= (1.10 if n <= 24 else .80)
    if n in (27, 28):
        ratios = [block["early"]["wallMs"] / block["full"]["wallMs"] for block in cfg["schedules"].values()]
        gates["time"] = median(ratios) <= .75
    if n in (29, 30):
        def eligible(subset):
            return {(r["trainSeed"], r["mapSeed"], r["start"]): r for r in subset
                    if r["family"] and 0 < r["pauseStep"] <= 10000}
        c, d = eligible(x), eligible(y)
        check(c.keys() == d.keys() and all((c[k]["pauseStep"], c[k]["prefixSha256"]) ==
                                           (d[k]["pauseStep"], d[k]["prefixSha256"]) for k in c),
              "Разные исходные состояния")
        def success(r):
            return int(1 <= r["recoveryStep"] - r["pauseStep"] <= 1000)
        diffs = []
        sizes = []
        for s in seeds:
            outcomes = [success(d[k]) - success(c[k]) for k in c if k[0] == s]
            sizes.append(len(outcomes))
            if outcomes:
                diffs.append(Fraction(sum(outcomes), len(outcomes)))
        gates.update(coverage=min(sizes) >= 8, recovery=len(diffs) == 6 and mean(diffs) >= Fraction(1, 10),
                     wins=sum(v > 0 for v in diffs) >= 4)
    return dict(number=n, control=a, candidate=b, gates=gates, actual=all(gates.values()),
                forecast=PREDICTED[n], correct=PREDICTED[n] == all(gates.values()))


def decisions(through):
    results = []
    for n in range(21, through + 1):
        audit(n)
        d = DOCS / f"review-{n:03}"
        cfg = read_json(d / "registration.json")
        entry = score_gate(n, cfg, read_cases(d / "Заезды.csv", cfg))
        check(entry["actual"] == read_json(d / "Итог.json")["criterionMet"],
              f"Итоговый порог {n:03} не воспроизвёлся")
        brief = read_json(d / "status.json")["forecast_check"]
        for r in for_round(n):
            # Точка в текстах разделяет предложения, в числах применена запятая.
            actual = f"{r['actualMean']:.2f}".replace(".", ",")
            check(actual in brief and re.search(r"(?<!\d)" + str(r["actualLate"]) + r"(?!\d)", brief),
                  f"Нет пары фактических значений для {n:03} {r['arm']}")
        results.append(entry)
    return results


def check_inputs(through, history):
    ledger = reference_table()
    receipts = []
    for r in history["inputs"][20:through]:
        n = r["number"]
        reg = SERIES / f"round-{n:03}/registration"
        request = (reg / "request.md").read_bytes()
        memo = (reg / "next-context.md").read_bytes()
        check(request == memo + b"\n" + (reg / "protocol.md").read_bytes() and
              memo.count(ledger.encode("utf-8")) == 1 and r["present"] == list(range(1, n))
              and r["fullSection"] == list(range(11, n)), f"Пропуск материалов в {n:03}")
        receipts.append(dict(number=n, prior=n - 1, decisions=n - 11, tables=1, request=r["sha256"]))
    check(len(receipts) == through - 20, "Не хватает входов третьей десятки")
    return receipts


def assemble(through):
    check(21 <= through <= 30, "Номер вне третьей десятки")
    history = compare_memory(SERIES, through)
    forecasts = evaluate(through)
    third = [r for r in forecasts["rows"] if r["number"] > 20]
    public = dict(through=through, history=history, checkedInputs=check_inputs(through, history),
                  decisions=decisions(through), forecasts=forecasts, recentScore=describe(third, "errorMean"),
                  recentLate=describe(third, "errorLatePP"))
    if through >= 25:
        public["selection"] = selection_report(range(25, min(through, 28) + 1))
    if through < 30:
        return public
    reviews = SERIES / "knowledge/reviews"
    prior = read_json(reviews / "020/evidence.json")
    full = dict(early=early(SERIES), transitions=original_transitions(SERIES), overnight=overnight(SERIES),
                transfer=transfers(through), manual=read_manual(PROJECT / "data/tanksai.db"))
    # Переход к строковым ключам как в сохранённой квитанции.
    full = json.loads(json.dumps(full, allow_nan=False))
    check(all(full[k] == prior[k] for k in ("early", "transitions", "overnight")) and
          full["transfer"][:9] == prior["transfer"] and history["inputs"][:20] == prior["history"]["inputs"],
          "Старые измерения изменились при повторе")
    check(full["manual"] == read_json(DOCS / "manual-hits.json"), "Не совпали ручные эпизоды")
    snapshots = {tag: compare_inventory(reviews / "030/inventory.json", reviews / tag / "inventory.json")
                 for tag in ("010", "020")}
    return dict(**public, **full, inventory=snapshots)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--through", default=30, type=int)
    cli.add_argument("--save", action="store_true")
    args = cli.parse_args()
    evidence = assemble(args.through)
    if args.save:
        check(args.through == 30, "Промежуточный разбор нельзя принять за полный")
        save(SERIES / "knowledge/reviews/030/evidence.json", evidence)
    print(json.dumps({k: evidence.get(k) for k in ("through", "inventory", "recentScore", "recentLate")},
                     indent=2, ensure_ascii=False))
    print("Сверены входы и решения", len(evidence["checkedInputs"]), len(evidence["decisions"]))
