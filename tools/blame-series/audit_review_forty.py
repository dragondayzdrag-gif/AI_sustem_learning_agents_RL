"""Сверка итогов разбора 040 по открытой части архива, включая ошибки прогноза и повторы."""
from audit_review_thirty import main as previous_review, recount, totals
from forecast_errors import describe, evaluate, reference_table
from protocol_memory import verify_tables
from review_forty import available_controls, decisions, perturbed
from transfer_round import check, digest, read_json, DOCS, PROJECT


def verify_inputs(history, receipts, through):
    check([r["number"] for r in history] == list(range(1, through + 1)), "Нарушена нумерация запросов")
    check([r["number"] for r in receipts] == list(range(31, through + 1)), "Не хватает проверок входа")
    for x in history[11:]:
        n = x["number"]
        reg = read_json(DOCS / f"review-{n:03}/registration.json")
        check(x["sha256"] == reg["files"]["request.md"] and x["present"] == list(range(1, n)),
              "Версия или охват входа расходятся с архивом")
        if n >= 31:
            check(x["fullSection"] == list(range(11, n)) and
                  receipts[n - 31] == dict(number=n, prior=n - 1, decisions=n - 11, tables=2, request=x["sha256"]),
                  "Не подтверждены предыдущие решения")


def check_release(folder, record):
    check(record["through"] == 40 and digest(folder / "review.md") == record["report_sha256"],
          "Изменился отчёт 040")
    check(digest(folder / "measurements.json") == record["measurements_sha256"], "Изменились измерения")
    data = read_json(folder / "measurements.json")
    check(data["through"] == 40 and data["inventorySha256"] == record["inventory_sha256"]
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
    folder = DOCS / "scientist-review-040"
    record = read_json(folder / "result.json")
    data = check_release(folder, record)
    memo = (folder / "memory.md").read_text(encoding="utf-8")
    verify_tables(memo.encode("utf-8"), 41)
    for k in ("finding", "change", "validation", "follow_up"):
        check(record[k] and record[k] in memo, "В память не попали итоги разбора")
    sources = read_json(DOCS / "research-evidence.json")["rounds"][:40]
    check([r["number"] for r in sources] == list(range(1, 41)), "Недостаёт научных записей")
    for r in sources:
        check(r["forecast"] and r["forecast"] in memo and
              (r["number"] < 11 or r["support_criterion"] in memo), "Неполный текст предыдущего решения")
    verify_inputs(data["history"]["inputs"], data["checkedInputs"], 40)
    predictions = evaluate(40)
    recent = [r for r in predictions["rows"] if r["number"] >= 31]
    check(data["forecasts"] == predictions and data["recentScore"] == describe(recent, "errorMean")
          and data["recentLate"] == describe(recent, "errorLatePP")
          and (folder / "forecasts.md").read_text(encoding="utf-8") == reference_table(40, 31) + "\n",
          "Ошибка привязки прогнозов к измерениям")
    check(data["decisions"] == decisions(40, predictions), "Не совпали пороги или решения четвёртой десятки")
    check(data["mutations"] == perturbed(40), "Не воспроизвелись контрольные искажения")
    check(data["control"] == available_controls(36), "Сравнение с доступной историей расходится")
    check(len(recent) == 60 and sum(r["cases"] for r in recent) == 8640,
          "Неполный набор прогнозов")
    entries = [recount(n) for n in range(12, 41)]
    check(data["transfer"] == entries and data["totals"] == totals(entries, 40), "Неверный учёт затрат или заездов")
    print("Сверены 040, три таблицы прогнозов, три документа и итоговые заезды", data["totals"]["cases"])


if __name__ == "__main__":
    main()
