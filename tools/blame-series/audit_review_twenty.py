"""Пересчитать опубликованные измерения 012–020 и проверить снимок памяти без локального архива."""
from audit_transfer import audit, read_cases
from forecast_errors import evaluate, reference_table
from scientist_review import digest, read_json
from transfer_round import check, DOCS, PROJECT


def check_release(folder, record):
    check(record["through"] == 20 and digest(folder / "review.md") == record["report_sha256"],
          "Изменился накопительный отчёт 020")
    for key in ("word", "ai_handoff", "channel_post"):
        output = record["outputs"][key]
        path = (PROJECT / output["path"]).resolve()
        check(path.parent == folder.resolve() and digest(path) == output["sha256"],
              "Изменился один из трёх материалов")
    data = read_json(folder / "measurements.json")
    check(data["inventorySha256"] == record["inventory_sha256"]
          and data["evidenceSha256"] == record["evidence_sha256"]
          and digest(folder / "measurements.json") == record["measurements_sha256"],
          "Контрольные суммы исходных данных разошлись")
    return data


def check_snapshot(memo, ledger, history):
    check(memo.count(ledger) == 1, "Таблица сверки должна встречаться ровно один раз")
    check([row["number"] for row in history] == list(range(1, 21)), "Нарушена нумерация")
    for item in history:
        check(item["forecast"] and item["forecast"] in memo, "В снимке нет полного прогноза")
        if item["number"] >= 11:
            check(item["support_criterion"] and item["support_criterion"] in memo, "Утрачен критерий")


def verify_rows(entries, inputs):
    check([s["round"] for s in entries] == list(range(12, 21)), "Не хватает заездов раунда")
    check([s["number"] for s in inputs] == list(range(1, 21)), "Нарушен состав входов")
    for s in entries:
        n = s["round"]
        audit(n)
        folder = DOCS / f"review-{n:03}"
        reg = read_json(folder / "registration.json")
        cases = read_cases(folder / "Заезды.csv", reg)
        count = len(cases)
        report = read_json(folder / "Итог.json")
        trained = 0 if n in (12, 15) else len(reg["weights"])
        goals = sum(r["captures"] for r in cases)
        check(reg["files"]["request.md"] == inputs[n - 1]["sha256"], "Другая версия запроса")
        expected = dict(round=n, networks=len(reg["weights"]), packets=count // len(reg["starts"]),
                        cases=count, steps=count * reg["horizon"], forecasts=n - 1,
                        criterion=report["criterionMet"], primary=report["pair"],
                        trained=trained, learningSteps=trained * reg.get("steps", 0),
                        differentTraces=len({r["traceSha256"] for r in cases}),
                        fractionAfter500=(goals - sum(r["bins"][0] for r in cases)) / goals)
        check(expected == s, f"Нарушена сводка раунда {n:03}")


def main():
    folder = DOCS / "scientist-review-020"
    receipt = read_json(folder / "result.json")
    data = check_release(folder, receipt)
    ledger = reference_table()
    check(data["forecastErrors"] == evaluate(20) and
          (folder / "forecasts.md").read_text(encoding="utf-8") == ledger + "\n",
          "Измерения или прогнозы не совпали")
    memo = (folder / "memory.md").read_text(encoding="utf-8")
    check_snapshot(memo, ledger, read_json(DOCS / "research-evidence.json")["rounds"][:20])
    verify_rows(data["transfer"], data["registrationInputs"]["inputs"])
    print("Сверены три материала, снимок памяти, 26 прогнозов счёта и 24 прогноза позднего сбора.")


if __name__ == "__main__":
    main()
