"""Собирает измерения повторного разбора 020 из первичных файлов в локальном архиве."""
import argparse
import hashlib
import json
import statistics
from collections import Counter

from audit_archive import audit_archive
from audit_history import early, original_transitions, overnight
from audit_transfer import audit, read_cases
from forecast_errors import evaluate
from memory_coverage import memory_coverage
from robustness import compare
from scientist_review import digest, read_json
from transfer_round import check, save, SERIES, DOCS


def summarize(rows):
    x = [r["captures"] for r in rows]
    return dict(cases=len(rows), goals=sum(x), mean=statistics.mean(x), median=statistics.median(x),
                late=sum(r["tailCaptures"] >= 2 for r in rows), tailGoals=sum(r["tailCaptures"] for r in rows),
                active=sum(sum(v > 0 for v in r["bins"]) for r in rows),
                activeRate=statistics.mean(v > 0 for r in rows for v in r["bins"]),
                first500=sum(r["bins"][0] for r in rows),
                last500=sum(r["bins"][-1] for r in rows), empty=sum(r["tailCaptures"] == 0 for r in rows))


def transfers(through):
    def screen(path, stage, sha, models, horizons, probe=None):
        """Пакеты 025–026 различаются по длине, 027–028 по ступени, 037–038 по числу стартов."""
        from audit_archive import archive_db

        check(digest(path) == sha, "Изменена база показов отбора")
        variable_starts = probe is not None
        variants = (2, 3) if variable_starts else horizons
        missing = {(m, v) for m in models for v in variants}
        runs, by_starts = Counter(), Counter()
        with archive_db(path) as db:
            query = ("SELECT model,starts,payload FROM packets" if variable_starts
                     else "SELECT model,NULL,payload FROM packets")
            for model, width, payload in db.execute(query):
                packet = json.loads(payload)
                h, cases = packet["steps"], packet["cases"]
                key = model, width if variable_starts else h
                check(packet["model"] == model and key in missing and h in horizons
                      and all(r["horizon"] == h for r in cases), "Неверная модель, длина или бюджет показа")
                if variable_starts:
                    check(type(width) is int and len(cases) * h == 4000 * width
                          and [(r["family"], r["mapSeed"], r["start"]) for r in cases]
                          == [(f, m, s) for f, m in probe["maps"] for s in probe["starts"][:width]],
                          "Состав показов расходится с числом стартов")
                    by_starts[str(width)] += len(cases)
                else:
                    check(len(cases) * h == 12000, "Неверный бюджет показа")
                missing.remove(key)
                runs[h] += len(cases)
        check(not missing, "Не хватает пакетов отбора")
        result = dict(stage=stage, database=sha, packets=len(models) * len(variants), runs=sum(runs.values()),
                      steps=sum(h * count for h, count in runs.items()),
                      byHorizon={str(h): runs[h] for h in horizons})
        if variable_starts:
            result["byStarts"] = dict(by_starts)
        return result

    result = []
    for n in range(12, through + 1):
        audit(n)
        local = audit_archive(n)
        folder = DOCS / f"review-{n:03}"
        cfg = read_json(folder / "registration.json")
        raw = SERIES / f"round-{n:03}/results/cases.csv"
        check(digest(raw) == digest(folder / "Заезды.csv"), "Публичная таблица изменилась")
        data = read_cases(raw, cfg)
        report = read_json(folder / "Итог.json")
        # Выборки трёх стратегий ссылаются на те же заезды. Счётчики нагрузки берём только из data.
        views = data
        if "stages" in cfg:
            from stage_selection import selected_rows
            views = data + list(selected_rows(data, cfg))
        arms = {}
        for arm in sorted(report["metrics"]):
            full = [r for r in views if r["arm"] == arm]
            check(len(full) == report["metrics"][arm]["shows"]
                  and sum(r["captures"] for r in full) == report["metrics"][arm]["goals"], "Итог не сходится")
            hard = [r for r in full if r["family"] > 0]
            arms[arm] = dict(all=summarize(full), hard=summarize(hard),
                             family=[summarize([r for r in full if r["family"] == f]) for f in (0, 1, 2)])
        if n in (37, 38, 39, 40):
            check(cfg.get("sourceRound") == n - 6, "Неверный источник замороженных сетей")
        trained = 0 if n == 12 or "sourceRound" in cfg or "sourceGroups" in cfg else len(cfg["weights"])
        goals = sum(r["captures"] for r in data)
        local.update(trained=trained, learningSteps=trained * cfg.get("steps", 0), metrics=arms,
                     differentTraces=len({r["traceSha256"] for r in data}), primary=report["pair"],
                     fractionAfter500=(goals - sum(r["bins"][0] for r in data)) / goals if goals else None)
        if n >= 14:
            local["hardSensitivity"] = compare(views, *report["pair"])
        if n >= 21:
            screens, repeated = [], 0
            base = SERIES / f"round-{n:03}"
            if "stages" in cfg:
                direct = cfg["directResult"]["weights"]
                check(direct == cfg["weights"], "Не совпали снимки непрерывных повторов")
                repeated = len(direct)
                for step in cfg["stages"]:
                    archive = base / "stages" / str(step) / "screen/probes.sqlite3"
                    sha = cfg["stageScreens"][str(step)]["database"]
                    screens.append(screen(archive, step, sha, cfg["profileHashes"], (500,)))
            elif n in (37, 38):
                check(cfg.get("probeWidths") == [2, 3], "Ожидаются два и три старта отбора")
                screens.append(screen(base / "screen/probes.sqlite3", cfg["steps"], cfg["probeDatabase"],
                                      cfg["profileHashes"], (500,), cfg["probe"]))
            elif "probe" in cfg:
                screens.append(screen(base / "screen/probes.sqlite3", cfg["steps"], cfg["probeDatabase"],
                                      cfg["profileHashes"], (500, 2000)))
            if n in (35, 36):
                replay = read_json(base / "replay-training/report.json")
                check(replay == read_json(folder / "Повтор обучения.json") and replay["round"] == n
                      and [(r["model"], r["steps"]) for r in replay["checks"]] ==
                      [(g + "-seed1341", cfg["steps"]) for g in ("A", "B")], "Не подтверждены повторы обучения")
                repeated = len(replay["checks"])
            repeated_steps = repeated * cfg["steps"]
            total_learning = local["learningSteps"] + repeated_steps
            screen_steps = sum(s["steps"] for s in screens)
            local.update(repeatedNetworks=repeated, repeatedSteps=repeated_steps, totalLearningSteps=total_learning,
                         screenRuns=sum(s["runs"] for s in screens), screenSteps=screen_steps,
                         screenPackets=sum(s["packets"] for s in screens), screenDatabases=len(screens),
                         screens=screens, totalSteps=total_learning + screen_steps + local["steps"])
            if n in (35, 36):
                from recovery import check_observation
                from routing_study import pause_counts
                for row in data:
                    check_observation(row, cfg)
                pauses = {g: pause_counts([r for r in data if r["arm"] == arm])
                          for g, arm in zip(cfg["groups"], cfg["pair"], strict=True)}
                check(pauses == report["pauses"], "Не совпали наблюдения пауз")
                local["pauses"] = pauses
            elif "recoveryPause" in cfg:
                groups = {arm: [r for r in data if r["arm"] == arm] for arm in arms}
                if n in (39, 40):
                    from yoked_study import outcomes
                    result_yoked = outcomes(groups, cfg)
                    check(result_yoked["schedules"] == report["schedules"], "Не совпали результаты чужого расписания")
                    local["schedules"] = result_yoked["schedules"]
                    recovery = result_yoked["recovery"]
                else:
                    from recovery import recovery_outcomes
                    recovery = recovery_outcomes(groups, cfg)["recovery"]
                check(recovery == report["recovery"], "Не совпали результаты восстановления")
                local["recovery"] = recovery
        result.append(local)
    return result


def compare_inventory(current, prior):
    before = read_json(prior)["files"]
    after = {x["path"]: x["sha256"] for x in read_json(current)["files"]}
    known = set(after.values())
    counts = Counter()
    for item in before:
        if item["path"] in after:
            counts["same" if after[item["path"]] == item["sha256"] else "changed"] += 1
        else:
            counts["equivalentElsewhere" if item["sha256"] in known else "notRecovered"] += 1
    return dict(before=len(before), beforeUnique=len({i["sha256"] for i in before}), current=len(after),
                currentUnique=len(known), correspondence=counts)


def compare_memory(series, through):
    result = memory_coverage(through, series)
    old = series / "round-017/registration/next-context.md"
    new = series / "round-018/registration/next-context.md"
    decision = (series / "round-016/registration/protocol.md").read_text(encoding="utf-8").split(
        "## Сравнение и решение\n\n")[1].split("\n\n")[1]
    check(decision not in old.read_text(encoding="utf-8") and decision in new.read_text(encoding="utf-8"),
          "Не воспроизведена потеря второго условия 016")
    change = dict(old=digest(old), new=digest(new), missingParagraph=hashlib.sha256(decision.encode()).hexdigest())
    return dict(inputs=result, repair=change)


def assemble(through):
    check(18 <= through <= 20, "Ожидается текущая граница от 018 до 020")
    report = dict(through=through, early=early(SERIES), transitions=original_transitions(SERIES),
                  overnight=overnight(SERIES), transfer=transfers(through), history=compare_memory(SERIES, through),
                  forecasts=evaluate(through))
    reviews = SERIES / "knowledge/reviews"
    if through == 20:
        report["inventory"] = compare_inventory(reviews / "020/inventory.json", reviews / "010/inventory.json")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--through", type=int, default=20)
    parser.add_argument("--save", action="store_true", help="Сохранить проверенный итог локально на границе 020")
    args = parser.parse_args()
    evidence = assemble(args.through)
    if args.save:
        check(args.through == 20, "Промежуточный разбор нельзя принять за полный")
        # Ключи словаря переходов — номера раундов. При чтении JSON они всегда строки.
        save(SERIES / "knowledge/reviews/020/evidence.json", json.loads(json.dumps(evidence)))
    print(json.dumps({k: evidence.get(k) for k in ("through", "inventory", "transitions")}, ensure_ascii=False))
    print("Контрольные точки 011", evidence["overnight"]["checkpoints"])
    print("Заезды с 012", sum(r["cases"] for r in evidence["transfer"]))
    print("Ошибки прогнозов", evidence["forecasts"]["score"], evidence["forecasts"]["latePP"])
