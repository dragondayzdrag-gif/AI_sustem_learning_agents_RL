"""Перепроверка десяти входов и решений 031–040, анализа прежних выпусков и памяти."""
import argparse
import json
import re
from statistics import mean

from audit_history import early, original_transitions, overnight
from audit_transfer import audit, read_cases
from control_forecast import report as control_report
from forecast_binding import table_forecasts
from forecast_errors import describe, evaluate, reference_table
from forty_decisions import score_gate
from manual_hits import read_manual
from protocol_memory import registered_sections
from review_twenty import compare_inventory, compare_memory, transfers
from transfer_round import check, digest, read_json, save, SERIES, DOCS, PROJECT


# Выражения относятся только к основному решению. Остальные прогнозы не голосуют.
PREDICTIONS = {
    31: ("принятия замены A на C", True),
    32: ("отказа от замены A на C", False),
    33: ("отказ по основному решению", False),
    34: ("отказ по основному решению", False),
    35: ("отказа по основному критерию", False),
    36: ("отказа по основному критерию", False),
    37: ("отказ по отбору и в целом", False),
    38: ("прохождения отбора и всей проверки", True),
}


def prediction(n, text):
    if n in PREDICTIONS:
        phrase, expected = PREDICTIONS[n]
        check(text.count(phrase) == 1, "Не совпала формулировка решения")
        return expected
    check(n in (39, 40), "Неизвестный прогноз")
    values = [f"Для D ожидаю {phrase} в главной проверке" in text
              for phrase in ("отказ по порогу сложного счёта", "прохождение")]
    check(sum(values) == 1, "Нужен один прогноз решения")
    return values[1]


def verify_points(n, cfg, text, rows, scored, brief):
    """Независимая сверка всех строк. Воспроизводится и в публичном архиве."""
    lines = [line.strip() for line in text.splitlines() if line.strip().startswith("|")]
    catalogue = [s[1:-1].split("|") for s in lines[2:]]
    entries = [(tag.strip(), int(s), int(late)) for tag, s, late in catalogue]
    check(entries == table_forecasts(text, cfg), "Не все строки таблицы попали в прогноз")
    groups = "AB" if n in (35, 36) else "ABCD"
    modes = ["normalized:1.8"]
    if n >= 37:
        modes.append("adaptive:1.8")
    if n >= 39:
        modes.append("yoked:1.8")
    names = [g + "/" + mode for g in groups for mode in modes]
    check(names == [r[0] for r in entries] == [r["arm"] for r in scored], "Прогноз отнесён к другой сети")
    expected = {(seed, m, start) for seed in cfg["trainingSeeds"] for f, m in cfg["maps"]
                for start in cfg["starts"] if f != 0}
    check(len(expected) == 144, "У одного режима нет 144 уникальных условий")
    for (name, forecast, late), record in zip(entries, scored, strict=True):
        sample = [r for r in rows if r["arm"] == name and r["family"] in (1, 2)]
        check(len(sample) == 144 and {(r["trainSeed"], r["mapSeed"], r["start"]) for r in sample} == expected,
              "Пропуск, повтор или смена задания в прогнозе " + name)
        actual = sum(r["captures"] for r in sample) / 144
        observed_late = sum(sum(r["bins"][-10:]) >= 2 for r in sample)
        check((record["number"], record["domain"], record["cases"], record["forecastMean"],
               record["forecastLate"], record["actualMean"], record["actualLate"]) ==
              (n, "hard", 144, forecast, late, actual, observed_late), "Неверная привязка показателей")
    # Числа в квитанции обязаны идти в порядке режимов. Проверяем всю серию, включая повторы значений.
    sep = " и " if n in (35, 36) else ", "
    for key in ("forecastMean", "actualMean", "forecastLate", "actualLate"):
        values = [f"{r[key]:.2f}".replace(".", ",") if key == "actualMean" else str(r[key]) for r in scored]
        check(sep.join(values) in brief, f"{n:03} — не воспроизвёлся ряд {key}")


def decisions(through, predictions):
    results = []
    for n in range(31, through + 1):
        audit(n)
        d = DOCS / f"review-{n:03}"
        cfg = read_json(d / "registration.json")
        protocol = (DOCS / f"round-{n:03}-preregistration.md").read_text("utf-8")
        status = read_json(d / "status.json")
        text, criterion = registered_sections(protocol, status, n)
        rows = read_cases(d / "Заезды.csv", cfg)
        scored = [r for r in predictions["rows"] if r["number"] == n]
        verify_points(n, cfg, text, rows, scored, status["forecast_check"])
        actual = score_gate(n, cfg, rows)
        check(actual == read_json(d / "Итог.json")["criterionMet"], "Различаются решения по порогам")
        forecast = prediction(n, text)
        results.append(dict(number=n, actual=actual, forecast=forecast, correct=forecast == actual,
                            arms=len(scored), cases=sum(r["cases"] for r in scored)))
    return results


def check_inputs(through, history):
    ledgers = [reference_table().encode(), reference_table(30, 21).encode()]
    receipts = []
    for r in history["inputs"][30:through]:
        n = r["number"]
        reg = SERIES / f"round-{n:03}/registration"
        request = (reg / "request.md").read_bytes()
        memo = (reg / "next-context.md").read_bytes()
        check(request == memo + b"\n" + (reg / "protocol.md").read_bytes() and
              all(memo.count(item) == 1 for item in ledgers) and memo.index(ledgers[0]) < memo.index(ledgers[1])
              and r["present"] == list(range(1, n)) and r["fullSection"] == list(range(11, n))
              and r["sha256"] == digest(reg / "request.md"), f"Пропуск материалов в {n:03}")
        receipts.append(dict(number=n, prior=n - 1, decisions=n - 11, tables=2, request=r["sha256"]))
    check(len(receipts) == through - 30, "Не хватает входов четвёртой десятки")
    return receipts


# Копия функции из 5b3f939 для контрольных примеров. Никогда не применяется для регистрации.
HEADER = "| Режим | Целей на сложных картах | Поздних из 144 |"
DIVIDER = "| --- | ---: | ---: |"


def _previous_reader(text, cfg):
    """С 031 источником значений служит только таблица протокола, без ручной копии."""
    lines = text.splitlines()
    check(lines.count(HEADER) == 1, "Нужна одна таблица точечных прогнозов")
    offset = lines.index(HEADER)
    check(lines[offset + 1:offset + 2] == [DIVIDER], "Не заданы столбцы прогноза")
    rows = []
    pos = offset + 2
    while pos < len(lines) and lines[pos].strip():
        m = re.fullmatch(r"\| ([a-zA-Z0-9._/-]+(?::[0-9.]+)?) \| (0|[1-9]\d*) \| (0|[1-9]\d*) \|", lines[pos])
        check(m is not None, "Ожидаются название режима и два целых числа")
        mode, score, late = m.groups()
        check(int(late) <= 144, "Поздних успехов больше, чем заездов")
        rows.append((mode, int(score), int(late)))
        pos += 1
    names = [name for name, *_ in rows]
    requested = list(cfg.get("forecastArms", cfg["pair"]))
    check(len(names) == len(set(names)) and names == requested and set(cfg["pair"]) <= set(names),
          "Состав или порядок прогнозов отличается от плана")
    check(len(cfg["trainingSeeds"]) == 6 and len(cfg["starts"]) == 3
          and sum(f > 0 for f, m in cfg["maps"]) == 8,
          "Таблица рассчитана на 144 заезда на сложных картах")
    return rows


def mutations(n, cfg, text):
    # Минимальное воспроизведение четырёх пропусков в версии до исправления.
    # Остальной код в обоих вариантах совпадает на исходной таблице.
    rows = table_forecasts(text, cfg)
    trial = text + "\n\n| " + rows[0][0] + " | 0 | 144 |"
    trials = [(trial, cfg)]
    for k, size in (("trainingSeeds", 6), ("starts", 3), ("maps", 8)):
        trials.append((text, dict(cfg, **{k: [cfg[k][-1]] * size})))
    accepted_before, rejected_after = 0, 0
    for altered, params in trials:
        if _previous_reader(altered, params) == rows:
            accepted_before += 1
        try:
            table_forecasts(altered, params)
        except ValueError:
            rejected_after += 1
    check(accepted_before == rejected_after == 4, f"Неверный результат контрольных подмен {n:03}")
    return dict(number=n, previouslyAccepted=accepted_before, nowRejected=rejected_after)


def perturbed(through):
    result = []
    for n in range(31, through + 1):
        d = DOCS / f"review-{n:03}"
        cfg = read_json(d / "registration.json")
        text = read_json(d / "status.json")["forecast"]
        result.append(mutations(n, cfg, text))
    return result


def available_controls(through):
    """Только уже завершённые пары на дату записи каждого общего протокола."""
    bound = min(36, through - through % 2)
    ref = control_report(bound)
    rows = []
    for r in ref["rows"]:
        n = r["number"]
        if n < 31:
            continue
        # Протоколы 031–034 совместно закреплены в 02e664d, 035–036 в 682c070.
        cutoff = 28 if n <= 34 else 34
        earlier = [x for x in ref["rows"] if x["number"] <= cutoff and x["targets"] == r["targets"]]
        check(len(earlier) == (4 if cutoff == 28 else 6), "Неполный ряд независимых сетей A")
        baseline = {k: mean(x["actual"][k] for x in earlier) for k in ("mean", "late")}
        check(all(round(baseline[k]) == r["registered"][k] for k in baseline),
              "Прогноз A отличается от округлённого среднего доступных пар")
        rows.append(dict(number=n, sources=[x["number"] for x in earlier], actual=r["actual"],
                         registered=r["registered"], baseline=baseline))
    summary = {}
    for key in ("registered", "baseline"):
        summary[key] = dict(score=mean(abs(r["actual"]["mean"] - r[key]["mean"]) for r in rows),
                            latePP=mean(abs(r["actual"]["late"] - r[key]["late"]) * 100 / 144 for r in rows))
    return dict(rows=rows, mae=summary)


def assemble(through):
    check(32 <= through <= 40, "Ожидается завершение как минимум первой пары четвёртой десятки")
    history = compare_memory(SERIES, through)
    forecasts = evaluate(through)
    recent = [r for r in forecasts["rows"] if r["number"] > 30]
    public = dict(through=through, history=history, checkedInputs=check_inputs(through, history),
                  decisions=decisions(through, forecasts), forecasts=forecasts, recentScore=describe(recent, "errorMean"),
                  recentLate=describe(recent, "errorLatePP"), mutations=perturbed(through),
                  control=available_controls(through))
    if through < 40:
        return public
    reviews = SERIES / "knowledge/reviews"
    prior = read_json(reviews / "030/evidence.json")
    full = dict(early=early(SERIES), transitions=original_transitions(SERIES), overnight=overnight(SERIES),
                transfer=transfers(through), manual=read_manual(PROJECT / "data/tanksai.db"))
    full = json.loads(json.dumps(full, allow_nan=False))
    check(all(full[k] == prior[k] for k in ("early", "transitions", "overnight", "manual")) and
          full["transfer"][:19] == prior["transfer"] and history["inputs"][:30] == prior["history"]["inputs"]
          and [r for r in forecasts["rows"] if r["number"] <= 30] == prior["forecasts"]["rows"],
          "Результаты до 030 изменились при повторе")
    check(full["manual"] == read_json(DOCS / "manual-hits.json"), "Не совпали ручные эпизоды")
    snapshots = {tag: compare_inventory(reviews / "040/inventory.json", reviews / tag / "inventory.json")
                 for tag in ("010", "020", "030")}
    return dict(**public, **full, inventory=snapshots)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--through", default=40, type=int)
    cli.add_argument("--save", action="store_true")
    args = cli.parse_args()
    evidence = assemble(args.through)
    if args.save:
        check(args.through == 40, "Нельзя сохранить частичный разбор за всю серию")
        save(SERIES / "knowledge/reviews/040/evidence.json", evidence)
    print(json.dumps({k: evidence.get(k) for k in ("through", "inventory", "recentScore", "recentLate", "control")},
                     indent=2, ensure_ascii=False))
    print("Сверены входы и решения", len(evidence["checkedInputs"]), len(evidence["decisions"]))
