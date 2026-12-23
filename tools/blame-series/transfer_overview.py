"""Сводка решений и качеств сети по каждой паре в открытом архиве «Эры Блейма»."""
import argparse
import statistics
import json

from audit_transfer import audit, read_cases
from transfer_round import check, DOCS, read_json

NAMES = {
    12: "Выбор действий",
    13: "Ширина второго слоя",
    14: "Смена учебных карт",
    15: "Температура после паузы",
    16: "Выборка из памяти",
    17: "Форма скрытых слоёв",
    18: "Размер и частота пакетов",
    19: "Совместимость формы и пакета",
    20: "Повтор при одной цели",
    21: "Перенос с трёх целей на одну",
    22: "Перенос с одной цели на три",
    23: "Представление положения цели",
    24: "Входы при одной цели",
    25: "Повтор при трёх целях и отбор",
    26: "Повтор при одной цели и отбор",
    27: "Отсев при трёх целях",
    28: "Отсев при одной цели",
    29: "Возобновление сбора при трёх целях",
    30: "Возобновление сбора при одной цели",
    31: "Порядок пакетов при трёх целях",
    32: "Порядок пакетов при одной цели",
    33: "Один или два слоя при трёх целях",
    34: "Один или два слоя при одной цели",
    35: "Перенос случайных действий при трёх целях",
    36: "Перенос случайных действий при одной цели",
    37: "Два старта для отбора при трёх целях",
    38: "Два старта для отбора при одной цели",
    39: "Момент смены температуры при трёх целях",
    40: "Момент смены температуры при одной цели",
}


def metrics(rows, arm, cfg):
    if "stages" in cfg:
        from stage_selection import selected_rows
        chosen = [r for r in selected_rows(rows, cfg) if r["arm"] == arm]
    else:
        chosen = [r for r in rows if r["arm"] == arm]
    hard = [r for r in chosen if r["family"] != 0]
    group = arm.split("/")[0]
    times = cfg.get("trainMs", {})
    if "stages" in cfg:
        steps = [cfg["schedules"][str(s)][group]["trainMs"] for s in cfg["trainingSeeds"]]
    else:
        steps = [times[f"{group}-seed{s}"] for s in cfg["trainingSeeds"]] if times else []
    return dict(arm=arm, total=len(chosen), mean=statistics.mean(r["captures"] for r in chosen),
                hard=len(hard), hardMean=statistics.mean(r["captures"] for r in hard),
                hardMedian=statistics.median(r["captures"] for r in hard),
                hardLate=sum(r["tailCaptures"] >= 2 for r in hard),
                hardEmpty=sum(r["tailCaptures"] == 0 for r in hard),
                hardActive=sum(sum(x > 0 for x in r["bins"]) for r in hard) / (40 * len(hard)),
                trainMs=steps)


def study(n):
    folder = DOCS / f"review-{n:03}"
    reg = read_json(folder / "registration.json")
    result = read_json(folder / "Итог.json")
    rows = read_cases(folder / "Заезды.csv", reg)
    left, right = [metrics(rows, k, reg) for k in result["pair"]]
    check(left["hard"] == right["hard"] and left["total"] == right["total"], "Непарные условия")
    frozen = left["arm"].split("/")[0] == right["arm"].split("/")[0]
    ratio = None if frozen or "sourceGroups" in reg else statistics.median(
        b / a for a, b in zip(left["trainMs"], right["trainMs"], strict=True))
    count = 0 if n == 12 or "sourceRound" in reg or "sourceGroups" in reg else len(reg["weights"])
    screen = {}
    if "stages" in reg:
        ratio = result["comparisons"]["early"]["medianTimeRatio"]
        probes = [r for t in reg["stages"]
                  for p in read_json(folder / f"stages/{t}/screen/selection.json").values() for r in p["cases"]]
        screen = dict(screenRuns=len(probes), screenSteps=sum(r["horizon"] for r in probes),
                      repeatedNetworks=count, repeatedSteps=count * reg["steps"])
    elif "probe" in reg:
        packets = read_json(folder / "Короткий отбор.json")["packets"]
        probes = [r for pair in packets.values() for p in pair.values() for r in p["cases"]]
        screen = dict(screenRuns=len(probes), screenSteps=sum(r["horizon"] for r in probes))
    if "routingReceipt" in reg:
        screen.update(repeatedNetworks=2, repeatedSteps=2 * reg["steps"])
    if "probeWidths" in reg:
        choices = reg["probeDecisions"]["chosen"]
        effect = result["selection"]["adaptive:1.8"]
        two, three = (effect["selected"][k] for k in ("2", "3"))
        screen.update(screenCriterion=result["screenCriterion"], recoveryCriterion=result["recoveryCriterion"],
                      chosenSame=sum(choices["2"][g] == choices["3"][g] for g in reg["groups"]),
                      shortToRandom=effect["details"]["2"]["ratio"],
                      shortToFull=two["goals"] / three["goals"] if three["goals"] else None,
                      shortToFullOverall=two["allGoals"] / three["allGoals"] if three["allGoals"] else None,
                      shortWins=two["wins"], shortStable=sum(x["criterionMet"] for x in effect["excludingMap"].values()))
    if "recovery" in result:
        r = result["recovery"]["A"]
        screen.update(recoveryDifference=r["meanDifference"], recoveryInterval95=r["interval95"],
                      recoveryImprovedSeeds=r["improvedSeeds"])
    return dict(number=n, criterionMet=result["criterionMet"], primaryDomain=result.get("pairedDomain", "all"), **screen,
                runs=len(rows), steps=len(rows) * reg["horizon"], newNetworks=count,
                trainingSteps=count * reg.get("steps", 0), timeRatio=ratio, reference=left, candidate=right,
                improvedSeeds=result["improvedSeeds"], difference=result["meanDifference"],
                interval95=result["interval95"], hardDifference=right["hardMean"] - left["hardMean"],
                hardLateChange=right["hardLate"] - left["hardLate"],
                hardActiveChange=right["hardActive"] - left["hardActive"])


def fmt(v, n=2):
    return f"{v:,.{n}f}".replace(",", " ").replace(".", ",")


def markdown(studies):
    checked = sum(s["runs"] for s in studies)
    steps = sum(s["steps"] for s in studies)
    networks = sum(s["newNetworks"] for s in studies)
    learned = sum(s["trainingSteps"] for s in studies)
    lines = ["# Эра Блейма. Сравнение на новых картах", "",
             f"В раундах 012–{studies[-1]['number']:03} число заездов составило **{fmt(checked, 0)}**. "
             f"Шагов проверки — {fmt(steps, 0)}. Число сетей, обученных с нуля, — {networks}. "
             f"Суммарный бюджет обучения — {fmt(learned, 0)} переходов. Повторное применение замороженных весов в число обучений не входит.", "",
             "В каждой строке сначала показан контроль, затем кандидат. Читайте их как парное сравнение. "
             "Между раундами менялись карты, старты и условия отбора. Ранжировать методы по абсолютному счёту из разных строк нельзя.", "",
             "## Основная проверка каждого раунда", "",
             "| Опыт | Карты | Разница целей за заезд | Интервал по 6 парам | Рост счёта | Время кандидата к контролю | Критерий |",
             "| --- | --- | ---: | ---: | ---: | ---: | --- |"]
    if any("screenRuns" in s for s in studies):
        extra = sum(s.get("screenRuns", 0) for s in studies)
        ticks = sum(s.get("screenSteps", 0) for s in studies)
        lines[4:4] = [f"Отдельно на отбор кандидатов пришлось {fmt(extra, 0)} коротких заездов "
                      f"и {fmt(ticks, 0)} ходов. В общий счёт итоговых испытаний выше они не входят.", ""]
    repeats = sum(s.get("repeatedNetworks", 0) for s in studies)
    if repeats:
        duplicate = sum(s.get("repeatedSteps", 0) for s in studies)
        lines[6:6] = [f"Число сетей, воспроизведённых дополнительным обучением с нуля, — {repeats}. "
                      f"На повторы ушло ещё {fmt(duplicate, 0)} переходов. В 027–028 время стратегии включает запуск, сохранение, "
                      "продолжение и отбор. В остальных строках с обучением приведено время учебного цикла.", ""]
    for s in studies:
        n = s["number"]
        lo, hi = s["interval95"]
        time = ("Без дообучения" if n in (21, 22) else "Те же веса") if s["timeRatio"] is None else fmt(s["timeRatio"] * 100, 1) + " %"
        title = NAMES.get(n, f"Опыт {n:03}")
        lines.append(f"| [{n:03} · {title}](round-{n:03}.md) | "
                     f"{'Все' if s['primaryDomain']=='all' else 'Сложные'} | {fmt(s['difference'])} | "
                     f"{fmt(lo)} … {fmt(hi)} | {s['improvedSeeds']}/6 | {time} | "
                     f"{'Выполнен' if s['criterionMet'] else 'Не выполнен'} |")
    if any("screenCriterion" in s for s in studies):
        lines += ["", "Для 037 и 038 в строке показано сравнение выбора действий на всех шести сетях A. "
                  "Решение дополнительно требует успешного отбора по двум стартам среди четырёх профилей."]
    lines += ["", "Критерий включает все условия, записанные до запуска. Время — медиана шести парных отношений. "
              "В 013 для решения использовано отношение медиан по исходному протоколу. "
              "Интервалы описывают разброс от инициализаций при фиксированных картах и стартах.", "",
              "## Что происходило на картах с перегородками и частыми препятствиями", "",
              "| Раунд | Среднее число целей | Поздний сбор | Пустая последняя четверть | Окна с целью | Заездов на вариант |",
              "| --- | ---: | ---: | ---: | ---: | ---: |"]
    for s in studies:
        a, b = s["reference"], s["candidate"]
        lines.append(f"| {s['number']:03} | {fmt(a['hardMean'])} → {fmt(b['hardMean'])} | "
                     f"{a['hardLate']} → {b['hardLate']} | {a['hardEmpty']} → {b['hardEmpty']} | "
                     f"{fmt(100*a['hardActive'], 1)} → {fmt(100*b['hardActive'], 1)} % | {a['hard']} |")
    lines += ["", "Заезд длится 20 000 шагов. Для позднего сбора нужны хотя бы две цели в последние 5 000 шагов. "
              "Пустая последняя четверть означает ноль целей за те же 5 000 шагов. Доля окон с захватом считается "
              "по сорока неперекрывающимся отрезкам длиной 500. Эти признаки помогают отличить высокий счёт в начале "
              "от регулярного сбора до конца.", "", "## Какие варианты сравнивались", "",
              "| Раунд | Контроль | Кандидат | Заранее заданные условия |", "| --- | --- | --- | --- |"]
    for s in studies:
        n = s["number"]
        lines.append(f"| {n:03} | " + "`" + s["reference"]["arm"] + "`" + " | " +
                     "`" + s["candidate"]["arm"] + "`" + f" | [Протокол](round-{n:03}-preregistration.md) |")
    recovery = [s for s in studies if "recoveryDifference" in s]
    if recovery:
        lines += ["", "## Возобновление сбора", "",
                  "В верхней таблице указана разность полного счёта. Здесь показана группа A и изменение вероятности "
                  "захвата за тысячу ходов после первой общей паузы на сложных картах. Каждое обучение имеет равный вес. "
                  "В 029–030 это главный показатель. В 037–038 решение дополнительно зависит от отбора сетей. "
                  "В проверке по чужому расписанию сопоставление с постоянной температурой вспомогательное.", "",
                  "| Раунд | Разность, п. п. | Интервал 95 %, п. п. | Улучшений |", "| --- | ---: | ---: | ---: |"]
        for s in recovery:
            delta, bounds = s["recoveryDifference"], s["recoveryInterval95"]
            estimate = fmt(100 * delta) if delta is not None else "Нет оценки"
            interval = " … ".join(fmt(100 * x) for x in bounds) if bounds else "Нет оценки"
            lines.append(f"| {s['number']:03} | {estimate} | {interval} | {s['recoveryImprovedSeeds']}/6 |")
    screens = [s for s in studies if "shortToRandom" in s]
    if screens:
        lines += ["", "## Выбор сети по двум стартам", "",
                  "В каждом из четырёх профилей выбираем одну из шести готовых сетей до итоговой оценки. "
                  "Сравниваем с равновероятным выбором внутри профиля и выбором по трём стартам. "
                  "Оцениваем со сменой температуры. В последнем столбце число положительных решений об отборе "
                  "при восьми отдельных исключениях по одной сложной итоговой карте.", "",
                  "| Раунд | Возврат A | Отбор | Совпало сетей | К случайной сети¹ | Побед¹ | К трём стартам¹ | К трём на всех | Без карты |",
                  "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
        def percent(r):
            return fmt(100 * r, 2) + " %" if r is not None else "Нет оценки"
        for s in screens:
            lines.append(f"| {s['number']:03} | {'Да' if s['recoveryCriterion'] else 'Нет'} | "
                         f"{'Да' if s['screenCriterion'] else 'Нет'} | {s['chosenSame']}/4 | {percent(s['shortToRandom'])} | "
                         f"{s['shortWins']}/4 | {percent(s['shortToFull'])} | {percent(s['shortToFullOverall'])} | "
                         f"{s['shortStable']}/8 |")
        lines += ["", "¹ Средний счёт на сложных картах. Победа требует превысить среднее по шести сетям профиля."]
    lines += ["", "[Сводка в JSON](transfer-overview.json) · [Итоги с первоисточниками](literature.md) · "
              "[Команды воспроизведения](../../tools/blame-series/transfer/README.md)", ""]
    return "\n".join(lines)


def generate(through, write=False):
    check(through >= 12, "Сводка начинается с раунда 012")
    studies = []
    for n in range(12, through + 1):
        audit(n)
        studies.append(study(n))
    files = {"transfer-overview.md": markdown(studies),
             "transfer-overview.json": json.dumps(studies, ensure_ascii=False, indent=2, allow_nan=False) + "\n"}
    for name, value in files.items():
        path = DOCS / name
        if write:
            path.write_text(value, encoding="utf-8", newline="\n")
        check(path.read_text(encoding="utf-8") == value, f"Сводка {name} устарела")
    print("Сверены решения, число сетей, шагов обучения и заездов", len(studies))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("through", type=int, nargs="?")
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    last = max(r["number"] for r in read_json(DOCS / "research-evidence.json")["rounds"])
    check(args.through is None or args.through == last, "Сводка должна доходить до последнего проверенного раунда")
    generate(last, args.write)
