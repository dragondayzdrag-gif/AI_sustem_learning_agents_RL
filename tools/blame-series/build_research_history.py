"""Собирает проверяемую память раундов из исходных запросов и независимых прогонов."""
import argparse
import csv
import hashlib
import json
import os
import re
import tempfile
import zipfile
from pathlib import Path
from urllib.parse import urlsplit

from scientist_review import completed_overnight, digest, verified_reviews


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def publish(path, text):
    data = text.encode("utf-8")
    if path.is_file() and path.read_bytes() == data:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        temp.write(data)
        name = temp.name
    try:
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def csv_rows(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def paper_key(item):
    url = urlsplit(item["url"])
    if url.hostname == "proceedings.mlr.press" and url.path == "/v119/mei20b.html":
        return "2005.06392"
    if url.hostname in ("arxiv.org", "www.arxiv.org") and url.path.startswith("/abs/"):
        return re.sub(r"v\d+$", "", url.path[5:])
    return item["id"]


def measure(folder, status):
    if status.get("state") != "complete":
        return {}, {}
    base = folder / "evaluation" / "results"
    case_file, period_file = base / "all-cases.csv", base / "all-periods.csv"
    cases, periods = csv_rows(case_file), csv_rows(period_file)
    held = [r for r in cases if r["phase"] == "holdout" and r["label"] != "old145"]
    keys = {(r["label"], r["map"], r["start_seed"]) for r in held}
    if len(keys) != len(held) or not held:
        raise ValueError(f"Некорректные независимые прогоны в {folder}")
    metrics = {}
    for arm in sorted({r["label"].rsplit("-", 1)[0] for r in held}):
        arm_cases = [r for r in held if r["label"].rsplit("-", 1)[0] == arm]
        arm_periods = [r for r in periods if r["phase"] == "holdout" and r["label"].rsplit("-", 1)[0] == arm]
        exits = [r for r in arm_periods if r["end_reason"] == "pattern-ended"]
        metrics[arm] = {
            "shows": len(arm_cases),
            "goals": sum(int(r["total_captures"]) for r in arm_cases),
            "after128": sum(int(r["captures_after_128"]) for r in arm_cases),
            "last5000": sum(int(r["captures_15001_20000"]) for r in arm_cases),
            "two_late": sum(int(r["captures_15001_20000"]) >= 2 for r in arm_cases),
            "stationary_end": sum(int(r["stationary_tail_length"]) >= 256 for r in arm_cases),
            "moving_cycle_end": sum(2 <= int(r["period_at_end"]) <= 16 and int(r["period_at_end_distinct"]) > 1 for r in arm_cases),
            "exits": len(exits),
            "exits_with_capture": sum(r["post_exit_outcome"] == "capture" for r in exits),
        }
    return metrics, {"all-cases.csv": digest(case_file), "all-periods.csv": digest(period_file)}


def overnight_round(folder, papers, notes):
    source, results = folder / "registration", folder / "results"
    reg = read_json(source / "registration.json")
    protocol, answer = read_json(source / "protocol.json"), read_json(source / "response.json")
    report = read_json(results / "conclusion.json")
    number = int(folder.name.split("-")[1])
    if (report["round"] != number or reg["round"] != number
            or report["sourceRegistration"] != digest(source / "registration.json")
            or any(digest(source / name) != value for name, value in reg["sha256"].items())):
        raise ValueError(f"{folder.name}: итог не соответствует предрегистрации")

    registered_sources = []
    for item in read_json(source / "sources.json"):
        authors, _, citation = item["source"].partition(", ")
        title, _, publication = citation.rpartition(", ")
        key = paper_key({"url": item["url"], "id": item["url"]})
        note = notes.get(key, {})
        paper = papers.setdefault(key, dict(title=title, authors=authors, url=item["url"],
                                  year=int(publication.split()[-1]), publication=note.get("publication"),
                                  topic=note.get("topic", title), relevance=note.get("relevance", item["validated_claim"]),
                                  appearances=[]))
        paper["appearances"].append(dict(round=number, id=key, url=item["url"], origin="предрегистрация",
                                         selected=False, citation=item["source"], locator=item["locator"],
                                         validated_claim=item["validated_claim"]))
        registered_sources.append(key)

    holdout = protocol["holdout"]
    conditions = {(m["family"], m["map_seed"], s, holdout["horizon"]) for m in holdout["maps"] for s in holdout["starts"]}
    keys = (protocol["baseline_n"], protocol["candidate_n"])
    by_seed = {n: {} for n in keys}
    metrics = {}
    files = {p.relative_to(folder).as_posix(): digest(p) for p in sorted(results.rglob("*")) if p.is_file()}
    for model in report["models"]:
        n, seed = model["n"], model["seed"]
        rows = read_json(results / (model["id"] + "-holdout.json"))
        if (len(rows) != len(conditions) or {(r["family"], r["mapSeed"], r["start"], r["horizon"]) for r in rows} != conditions
                or seed in by_seed[n]):
            raise ValueError(f"{folder.name}: неполный либо повторный набор условий {model['id']}")
        k = sum(r["tailCaptures"] >= holdout["show_success_min_captures"] for r in rows)
        if k != model["k"]:
            raise ValueError(f"{folder.name}: K расходится с данными {model['id']}")
        by_seed[n][seed] = k
        values = dict(shows=len(rows), goals=sum(r["captures"] for r in rows), after128=sum(r["after128"] for r in rows),
                      last5000=sum(r["tailCaptures"] for r in rows), two_late=k,
                      stationary_end=sum(r["tailPeriod"] == 1 for r in rows),
                      moving_cycle_end=sum((r["tailPeriod"] or 0) > 1 for r in rows),
                      exits=sum(r["exits"] for r in rows), exits_with_capture=sum(r["exitsWithCapture"] for r in rows))
        totals = metrics.setdefault(f"n={n}", {})
        for field, value in values.items():
            totals[field] = totals.get(field, 0) + value
    seeds = protocol["training_seeds"]
    if any(set(arm) != set(seeds) for arm in by_seed.values()):
        raise ValueError(f"{folder.name}: неполные пары обучающих seed")
    baseline, candidate = (by_seed[n] for n in keys)
    paired = {str(seed): candidate[seed] - baseline[seed] for seed in seeds}
    delta, positive = sum(paired.values()), sum(d > 0 for d in paired.values())
    matches = (delta, positive) == (answer["expected_delta_k"], answer["expected_positive_seeds"])
    supported = delta >= holdout["minimum_difference_k_candidate_minus_baseline"] and positive >= holdout["minimum_strictly_improved_seeds"]
    if (paired, delta, positive, matches, supported) != (report["pairedDifferences"], report["deltaK"], report["improvedSeeds"],
                                                           report["forecastMatched"], report["criterionMet"]):
        raise ValueError(f"{folder.name}: вывод не соответствует парным измерениям")
    return dict(number=number, method=f"DQN n={keys[0]} / n={keys[1]}", checked=True,
                forecast=answer["forecast"], support_criterion=answer["support_criterion"],
                forecast_matched=matches, criterion_met=supported, delta_k=delta, improved_seeds=positive,
                paired_differences=paired, common_step=report["commonStep"], selected=[], registered_sources=registered_sources,
                metrics=metrics, source=folder.name + "/registration", request_sha256=digest(source / "request.txt"),
                response_sha256=digest(source / "response.json"), history_sha256=digest(source / "next-context.md"),
                registration_sha256=report["sourceRegistration"], conclusion=folder.name + "/results/conclusion.json",
                finished_utc=report["finishedUtc"], validation_selection=report["validationSelection"], result_sha256=files)


def transfer_entry(folder, papers):
    """Пересчитать результат из таблицы заездов до включения прогноза в память."""
    from transfer_round import summarize
    reg = folder / "registration"
    cfg = read_json(reg / "registration.json")
    receipt = read_json(folder / "status.json")
    number = int(folder.name.split("-")[1])
    results = folder / "results"
    if cfg["round"] != number or receipt["registration"] != digest(reg / "registration.json"):
        raise ValueError(f"{folder.name}: не совпала регистрация")
    for name in ("next-context.md", "protocol.md", "request.md"):
        if digest(reg / name) != cfg["files"][name]:
            raise ValueError(f"{folder.name}: изменён протокол или память")
    if (reg / "request.md").read_bytes() != ((reg / "next-context.md").read_bytes() + b"\n"
                                             + (reg / "protocol.md").read_bytes()):
        raise ValueError(f"{folder.name}: память не передана целиком")
    hashes = read_json(folder / "verification.json")
    if receipt["verification"] != digest(folder / "verification.json") or any(
            digest(results / k) != hashes[k] for k in ("cases.csv", "conclusion.json", "runs.sqlite3")):
        raise ValueError(f"{folder.name}: изменились данные заездов")
    project = folder.resolve().parents[3]
    for kind in ("word", "ai_handoff", "channel_post"):
        item = receipt["outputs"][kind]
        path = (project / item["path"]).resolve()
        if not path.is_relative_to(project) or digest(path) != item["sha256"]:
            raise ValueError(f"{folder.name}: изменились материалы отчёта")
    rows = csv_rows(results / "cases.csv")
    groups = cfg.get("groups", ["n3", "n12"])
    expected = {(g + "/" + mode, s, f, m, start)
                for g in groups for mode in cfg["modes"] if mode != "uniform" for s in cfg["trainingSeeds"]
                for f, m in cfg["maps"] for start in cfg["starts"]}
    expected |= {("uniform", 0, f, m, start) for f, m in cfg["maps"] for start in cfg["starts"]}
    for r in rows:
        for field in ("trainSeed", "family", "mapSeed", "start", "captures", "first128", "after128",
                      "tailCaptures", "stationarySteps", "maxStationaryRun"):
            r[field] = int(r[field])
        r["bins"] = list(map(int, r["bins"].split()))
        if (len(r["bins"]) != 40 or min(r["bins"]) < 0 or sum(r["bins"]) != r["captures"]
                or sum(r["bins"][-10:]) != r["tailCaptures"] or r["first128"] + r["after128"] != r["captures"]):
            raise ValueError(f"{folder.name}: нарушена арифметика окон")
    if len(rows) != len(expected) or {(r["arm"], r["trainSeed"], r["family"], r["mapSeed"], r["start"])
                                      for r in rows} != expected:
        raise ValueError(f"{folder.name}: неполный или повторный набор заездов")
    report = summarize(rows, cfg)
    if report != read_json(results / "conclusion.json"):
        raise ValueError(f"{folder.name}: вывод не подтверждён данными по заездам")
    text = (reg / "protocol.md").read_text(encoding="utf-8")
    forecast, criterion = receipt["forecast"], receipt["support_criterion"]
    if not forecast or not criterion or forecast not in text or criterion not in text:
        raise ValueError(f"{folder.name}: отсутствует исходный прогноз или критерий")
    sources = []
    for item in receipt["papers"]:
        key = item["url"]
        if key not in text:
            raise ValueError(f"{folder.name}: нет источника в протоколе")
        paper = papers.setdefault(key, dict(title=item["title"], authors=item["authors"], url=key,
                                           topic=item["topic"], relevance=item["relevance"], appearances=[]))
        paper["appearances"].append(dict(round=number, selected=False, origin="предрегистрация",
                                        citation=item["title"], locator=item["locator"], validated_claim=item["topic"]))
        sources.append(key)
    return dict(number=number, method=receipt["method"], checked=True, transfer=True,
                forecast=forecast, support_criterion=criterion, selected=[], registered_sources=sources,
                metrics=report["metrics"], comparison=report["pair"], improved_seeds=report["improvedSeeds"],
                mean_difference=report["meanDifference"], interval=report["interval95"],
                criterion_met=report["criterionMet"], forecast_check=receipt["forecast_check"],
                limitations=receipt["limitations"], outputs=receipt["outputs"], result_sha256=hashes,
                history_sha256=cfg["files"]["next-context.md"], request_sha256=cfg["files"]["request.md"],
                registration_sha256=receipt["registration"], source=folder.name + "/registration")


def collect(series, notes):
    papers, rounds = {}, []
    for folder in sorted(series.glob("round-*")):
        if not re.fullmatch(r"round-\d+", folder.name):
            continue
        if (folder / "registration").is_dir():
            if completed_overnight(folder):
                registration = read_json(folder / "registration/registration.json")
                if registration.get("format") == "transfer-v1":
                    rounds.append(transfer_entry(folder, papers))
                else:
                    rounds.append(overnight_round(folder, papers, notes))
            continue
        source = folder / "codex-request"
        req, ans = source / "request.json", source / "response.json"
        if not (req.is_file() and ans.is_file()):
            continue
        request, answer = read_json(req), read_json(ans)
        number = int(folder.name.split("-")[1])
        chosen = {answer[k] for k in ("source", "ppo_source", "ac_source") if answer.get(k)}
        selected, observed = [], set()
        for raw in request["papers"]:
            item = {k.lower(): v for k, v in raw.items()}
            key = paper_key(item)
            if key not in papers:
                note = notes.get(key, {})
                papers[key] = dict(title=item["title"], authors=item["authors"], url=item["url"],
                                   year=item["year"], publication=note.get("publication"), topic=note.get("topic", item["title"]),
                                   relevance=note.get("relevance", "Тематическая заметка ожидает разбора."),
                                   appearances=[])
            entry = papers[key]
            if len(item["authors"]) > len(entry["authors"]):
                entry["authors"] = item["authors"]
            used = item["id"] in chosen
            entry["appearances"].append(dict(round=number, id=item["id"], url=item["url"],
                                             origin="arXiv" if item["id"].startswith("arxiv:") else "каталог",
                                             selected=used))
            observed.add(item["id"])
            if used and key not in selected:
                selected.append(key)
        if not chosen <= observed:
            raise ValueError(f"{folder.name}: выбранный источник отсутствует во входе Codex")
        status_file = folder / "evaluation" / "status.json"
        status = read_json(status_file) if status_file.is_file() else {}
        metrics, checksums = measure(folder, status)
        memo_file = folder / "paper-notes.ru.json"
        if memo_file.is_file():
            for note in read_json(memo_file)["статьи"]:
                cited = note["источник"]["id"]
                matches = [paper for paper in papers.values()
                           if any(a["id"] == cited and a["round"] == number for a in paper["appearances"])]
                if len(matches) != 1:
                    raise ValueError(f"{folder.name}: неоднозначная ссылка на статью {cited}")
                matches[0].setdefault("method_notes", []).append({"round": number, "note": note})
                if matches[0]["topic"] == matches[0]["title"]:
                    matches[0]["topic"] = note["тема"]
                    matches[0]["relevance"] = note["почему"]
        history = folder / "history.txt"
        method = answer.get("program") or ("DQN / PPO / A2C" if "ppo_source" in answer else answer.get("method", ""))
        if not method:
            method = request.get("protocol", "").split(".", 1)[0] or "См. исходный протокол"
        rounds.append(dict(number=number, method=method.splitlines()[-1], recorded_result=status.get("forecast"),
                           forecast=answer.get("hypothesis", ""), selected=selected, metrics=metrics,
                           checked=status.get("state") == "complete", audit=status.get("trajectory_audit"),
                           source=folder.name + "/codex-request", request_sha256=digest(req), response_sha256=digest(ans),
                           history_sha256=digest(history) if history.is_file() else None, csv_sha256=checksums))
    return {"schema_version": 1, "rounds": rounds, "papers": papers}


def nums(values):
    return ", ".join(f"{n:03}" for n in sorted(set(values))) or "—"


def effect(rnd):
    if not rnd["checked"]:
        return "Независимый результат ожидается."
    parts = []
    for arm, m in rnd["metrics"].items():
        if rnd.get("transfer"):
            parts.append(f"{arm} — {m['goals']} целей за {m['shows']} заездов, {m['last5000']} в последние "
                         f"5 000 ходов, поздний сбор в {m['two_late']}/{m['shows']}")
            continue
        name = {"baseline": "контроль", "candidate": "кандидат"}.get(arm, arm.upper())
        parts.append(f"{name} — {m['goals']} целей за {m['shows']} прогонов, {m['after128']} после шага 128, "
                     f"{m['last5000']} в последние 5 000, выходов из повтора {m['exits']}, из них с захватом {m['exits_with_capture']}")
    return ". ".join(parts) + "."


def takeaway(rnd):
    if rnd.get("transfer"):
        return (f"Разница в среднем {rnd['mean_difference']:+.2f} цели, улучшившихся пар "
                f"{rnd['improved_seeds']}/6. Критерий поддержки "
                f"{'выполнен' if rnd['criterion_met'] else 'не выполнен'}. "
                f"{rnd['forecast_check']} {rnd['limitations']}")
    if "criterion_met" in rnd:
        arms = ", ".join(f"{arm}: {m['two_late']}/{m['shows']}" for arm, m in rnd["metrics"].items())
        return (f"Основной K ({arms}), ΔK={rnd['delta_k']}, положительных пар seed: {rnd['improved_seeds']}. "
                f"Точечный прогноз {'совпал' if rnd['forecast_matched'] else 'не совпал'}. "
                f"Критерий поддержки {'выполнен' if rnd['criterion_met'] else 'не выполнен'}.")
    metrics = rnd["metrics"]
    if not metrics:
        return "Рано судить об устойчивом сборе."
    if all(m["last5000"] == 0 for m in metrics.values()):
        return "Устойчивый поздний сбор не наблюдался ни у одного метода."
    return "Поздние захваты зарегистрированы. Для вывода о переносе нужно учитывать число стартов и обучающих seed."


def render(data):
    rounds, papers = data["rounds"], data["papers"]
    by_num = {r["number"]: r for r in rounds}
    lines = ["# Статьи и результаты «Эры Блейма»", "",
             "Реестр восстановлен по сохранённым запросам и ответам Codex. Запись «поиск» означает получение аннотации arXiv. "
             "Запись «каталог» означает, что источник передали во входном списке. Выбор источника подтверждает поле в ответе Codex. "
             "Оценка здесь относится к адаптации идеи в tanksAI при указанном бюджете.", "",
             "## Проверенные идеи", ""]
    context = ["# Контекст следующей гипотезы", "",
               "Сначала учитывай проверенные результаты. Отличай короткий счёт от позднего сбора. "
               "Сопоставляй методы только внутри раунда на общих стартах. "
               "Проверочные данные служат анализу гипотез и не входят в учебные переходы.", ""]
    for r in rounds:
        sources = ", ".join(papers[k]["title"] for k in r.get("registered_sources", r["selected"])) or "Источник не указан"
        line = f"**{r['number']:03} · {r['method']}**. {sources}. {effect(r)} {takeaway(r)}"
        lines += [line, ""]
        context += [line, ""]
        if r["forecast"]:
            context += [f"Исходная гипотеза {r['number']:03}. {r['forecast']}", ""]
        if "support_criterion" in r:
            lines += [f"Исходный прогноз. {r['forecast']}", ""]
            for output in (context, lines):
                output += [f"Критерий поддержки. {r['support_criterion']}", ""]
                if r.get("transfer"):
                    output += ["Материалы раунда. " + " · ".join(i["path"] for i in r["outputs"].values()), ""]
    lines += ["## Источники", ""]
    for key, paper in sorted(papers.items(), key=lambda e:e[1]["title"].casefold()):
        apps = paper["appearances"]
        chosen = sorted({v["round"] for v in apps if v["selected"]})
        sources = ("Поиск arXiv в раундах " + nums(v["round"] for v in apps if v["origin"] == "arXiv") +
                   ". Каталог в раундах " + nums(v["round"] for v in apps if v["origin"] == "каталог") + ".")
        for appearance in apps:
            if appearance["origin"] == "предрегистрация":
                detail = (f"Источник предрегистрации {appearance['round']:03}. {appearance['citation']}. "
                          f"{appearance['locator']}. {appearance['validated_claim']}")
                sources += " " + detail
                context += [detail]
        lines += ["### " + paper["title"], "", f"{paper['authors']}. {paper['topic']} [Работа авторов]({paper['url']}).", "",
                  sources + " " + paper["relevance"], ""]
        publication = paper.get("publication")
        if publication:
            lines += [f"Сведения о публикации см. в записи издателя. [{publication['name']}]({publication['url']}).", ""]
        if chosen:
            for n in chosen:
                rnd = by_num[n]
                lines += [f"**Применение в раунде {n:03}.** {rnd['forecast']}", "", effect(rnd) + " " + takeaway(rnd), ""]
        else:
            lines += ["Самостоятельный эффект этой работы в данных серии не установлен.", ""]
        for memo in paper.get("method_notes", []):
            num, detail = memo["round"], memo["note"]
            lines += [f"**Заметки исследователя, раунд {num:03}.** {detail['результат_авторов']} "
                      f"{detail['почему']} {detail['что_использовали']}", "",
                      f"{detail['проверяли_отдельно']} {detail['метод_в_оригинале']}", "",
                      f"Наблюдение в игре. {detail['помогло_ли']} {detail['открыто']}", ""]
            context += [f"- Разбор {num:03}, {paper['title']}. {detail['почему']} {detail['что_использовали']} "
                        f"{detail['проверяли_отдельно']} {detail['помогло_ли']} {detail['открыто']}"]
        context += [f"- {paper['title']} ({key}). {paper['topic']} {paper['relevance']} "
                    f"Поиск {nums(v['round'] for v in apps if v['origin']=='arXiv')}. Выбор {nums(chosen)}."]
    return "\n".join(lines).rstrip()+"\n", "\n".join(context).rstrip()+"\n"


def preserve_011_snapshot(series, previous, data):
    """Не заменять байты и контрольные суммы прежнего отчёта после открытия SQLite."""
    old = next((r for r in previous["rounds"] if r["number"] == 11), None)
    if not old or "result_sha256" not in old:
        return
    current = next((r for r in data["rounds"] if r["number"] == 11), None)
    if not current:
        raise ValueError("Исчез завершённый раунд 011")
    key = "results/n3-seed145-selected.db"
    archive_key = key[:-3] + ".zip"
    before, after = old["result_sha256"], current["result_sha256"]
    if key not in before or before == after:
        return
    changed = {k for k in before.keys() | after.keys() if before.get(k) != after.get(k)}
    if not changed <= {key, key + "-wal", key + "-shm"} or before[archive_key] != after[archive_key]:
        raise ValueError("Изменились архивные результаты 011. Нужна отдельная сверка")
    root = series / "round-011"
    with zipfile.ZipFile(root / archive_key) as archive:
        original = archive.read(Path(key).name)
    live = (root / key).read_bytes()
    # Допускаем только парные счётчики заголовка SQLite. Любые изменения страниц требуют проверки.
    if (hashlib.sha256(original).hexdigest() != before[key] or len(original) != len(live)
            or any(original[a:b] != live[a:b] for a, b in ((0, 24), (28, 92), (96, None)))
            or original[24:28] != original[92:96] or live[24:28] != live[92:96]
            or (key + "-wal" in after and after[key + "-wal"] != hashlib.sha256(b"").hexdigest())):
        raise ValueError("Снимок просмотра 011 расходится с архивом")
    current["result_sha256"] = before


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("series", type=Path)
    parser.add_argument("docs", type=Path)
    parser.add_argument("--evidence-only", action="store_true",
                        help="Сохранить данные для аудита без выпуска контекста следующего опыта")
    args = parser.parse_args()
    data = collect(args.series, read_json(Path(__file__).with_name("paper-notes.json")))
    previous = args.docs / "research-evidence.json"
    if previous.is_file():
        preserve_011_snapshot(args.series, read_json(previous), data)
    if not data["rounds"]:
        raise ValueError("Нет зафиксированных запросов и ответов")
    literature, context = render(data)
    machine = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    publish(args.docs / "research-evidence.json", machine)
    publish(args.docs / "literature.md", literature)
    if args.evidence_only:
        return
    reviews = verified_reviews(args.series)
    if reviews:
        sections = ["", "## Выводы о работе исследователя", ""]
        for review in reviews:
            sections.append(f"Разбор всей истории по эксперимент {review['through']}.")
            sections.extend(review[key] for key in ("finding", "change", "validation", "follow_up"))
            sections.extend(item["path"] for item in review["outputs"].values())
            sections.append("")
        context += "\n".join(sections)
    target = args.series / "knowledge"
    sha = hashlib.sha256(context.encode("utf-8")).hexdigest()
    publish(target / "snapshots" / (sha + ".md"), context)
    publish(target / "next-context.md", context)
    print(f"rounds={len(data['rounds'])} papers={len(data['papers'])} context_sha256={sha}")


if __name__ == "__main__":
    main()
