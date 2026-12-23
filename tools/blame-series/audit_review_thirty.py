"""Открытая проверка повторного разбора 030 без лабораторной базы и локальных весов."""
from audit_review_twenty import main as previous_review
from audit_transfer import read_cases
from forecast_errors import describe, evaluate, reference_table
from protocol_memory import verify_tables
from review_thirty import decisions
from transfer_round import check, digest, read_json, DOCS, PROJECT


def concise(row):
    """Проверяемые внешним читателем счётчики работы. Снимки в двух средах считаем один раз."""
    names = ("round", "networks", "packets", "cases", "steps", "forecasts", "criterion",
             "trained", "learningSteps", "differentTraces", "primary", "fractionAfter500")
    numeric = ("screenRuns", "screenSteps", "screenPackets", "repeatedNetworks", "repeatedSteps")
    return {**{k: row[k] for k in names}, **{k: row.get(k, 0) for k in numeric}}


def recount(n):
    """Считаем наблюдения из опубликованных пакетов и CSV без добавления повторно выбранных заездов."""
    folder = DOCS / f"review-{n:03}"
    reg = read_json(folder / "registration.json")
    rows = read_cases(folder / "Заезды.csv", reg)
    outcome = read_json(folder / "Итог.json")
    if n in (37, 38, 39, 40):
        check(reg.get("sourceRound") == n - 6, "Неверный источник замороженных сетей")
    trained = 0 if n == 12 or "sourceRound" in reg or "sourceGroups" in reg else len(reg["weights"])
    repeated = 0
    probes = []
    if n in (25, 26, 37, 38):
        groups = read_json(folder / "Короткий отбор.json")["packets"]
        if n in (37, 38):
            from short_probe import decisions
            check(reg.get("probeWidths") == [2, 3] and decisions(reg, groups) == reg["probeDecisions"],
                  "Не подтверждены показы отбора по двум и трём стартам")
        probes = [p for variants in groups.values() for p in variants.values()]
    if n in (27, 28):
        direct = reg["directResult"]["weights"]
        check(direct == reg["weights"], "Различаются непрерывные запуски")
        repeated = len(direct)
        probes = [p for step in (20480, 40960, 81920)
                  for p in read_json(folder / f"stages/{step}/screen/selection.json").values()]
    if n in (35, 36):
        from replay_routing import audit_replay
        replay = read_json(folder / "Повтор обучения.json")
        audit_replay(replay, reg, read_json(folder / "Обучение.json"))
        repeated = len(replay["checks"])
    count = len(rows)
    captures = sum(r["captures"] for r in rows)
    hit = sum(r["bins"][0] for r in rows)
    return dict(round=n, networks=len(reg["weights"]), packets=count // len(reg["starts"]),
                cases=count, steps=count * reg["horizon"], forecasts=n - 1, criterion=outcome["criterionMet"],
                trained=trained, learningSteps=trained * reg.get("steps", 0), primary=outcome["pair"],
                differentTraces=len({r["traceSha256"] for r in rows}),
                fractionAfter500=(captures - hit) / captures if captures else None,
                screenPackets=len(probes), screenRuns=sum(len(p["cases"]) for p in probes),
                screenSteps=sum(r["horizon"] for p in probes for r in p["cases"]),
                repeatedNetworks=repeated, repeatedSteps=repeated * reg.get("steps", 0))


def totals(entries, through=30):
    check(type(through) is int and through >= 12 and [r["round"] for r in entries] == list(range(12, through + 1)),
          "Неполная последовательность раундов")
    fields = ("trained", "learningSteps", "repeatedNetworks", "repeatedSteps",
              "screenRuns", "screenSteps", "packets", "cases", "steps")
    return {k: sum(row[k] for row in entries) for k in fields}


def verify_inputs(history, receipts, through):
    check([r["number"] for r in history] == list(range(1, through + 1)), "Нарушена нумерация запросов")
    check([r["number"] for r in receipts] == list(range(21, through + 1)), "Не хватает проверок входа")
    for x in history[11:]:
        n = x["number"]
        reg = read_json(DOCS / f"review-{n:03}/registration.json")
        check(x["sha256"] == reg["files"]["request.md"] and x["present"] == list(range(1, n)),
              "Версия или охват входа расходятся с архивом")
        if n >= 21:
            check(x["fullSection"] == list(range(11, n)) and
                  receipts[n - 21] == dict(number=n, prior=n - 1, decisions=n - 11, tables=1, request=x["sha256"]),
                  "Не подтверждены предыдущие решения")


def check_release(folder, record):
    check(record["through"] == 30 and digest(folder / "review.md") == record["report_sha256"],
          "Изменился отчёт 030")
    check(digest(folder / "measurements.json") == record["measurements_sha256"], "Изменились измерения")
    data = read_json(folder / "measurements.json")
    check(data["through"] == 30 and data["inventorySha256"] == record["inventory_sha256"]
          and data["evidenceSha256"] == record["evidence_sha256"], "Разошлись ссылки на первичные данные")
    files = set()
    for key in ("word", "ai_handoff", "channel_post"):
        entry = record["outputs"][key]
        path = (PROJECT / entry["path"]).resolve()
        check(path.parent == folder.resolve() and digest(path) == entry["sha256"] and path not in files,
              "Неверная версия одного из трёх материалов")
        files.add(path)
    return data


def main():
    previous_review()
    folder = DOCS / "scientist-review-030"
    record = read_json(folder / "result.json")
    data = check_release(folder, record)
    memo = (folder / "memory.md").read_text(encoding="utf-8")
    verify_tables(memo.encode("utf-8"), 31)
    for k in ("finding", "change", "validation", "follow_up"):
        check(record[k] and record[k] in memo, "В память не попали итоги разбора")
    sources = read_json(DOCS / "research-evidence.json")["rounds"][:30]
    check([r["number"] for r in sources] == list(range(1, 31)), "Недостаёт научных записей")
    for r in sources:
        check(r["forecast"] and r["forecast"] in memo and
              (r["number"] < 11 or r["support_criterion"] in memo), "Неполный текст предыдущего решения")
    verify_inputs(data["history"]["inputs"], data["checkedInputs"], 30)
    predictions = evaluate(30)
    recent = [r for r in predictions["rows"] if r["number"] >= 21]
    check(data["forecasts"] == predictions and data["recentScore"] == describe(recent, "errorMean")
          and data["recentLate"] == describe(recent, "errorLatePP")
          and (folder / "forecasts.md").read_text(encoding="utf-8") == reference_table(30, 21) + "\n",
          "Ошибка привязки прогнозов к измерениям")
    check(data["decisions"] == decisions(30), "Не совпали пороги или решения третьей десятки")
    entries = [recount(n) for n in range(12, 31)]
    check(data["transfer"] == entries and data["totals"] == totals(entries), "Неверный учёт затрат или заездов")
    print("Сверены 030, две таблицы прогнозов, три документа и итоговые заезды", data["totals"]["cases"])


if __name__ == "__main__":
    main()
