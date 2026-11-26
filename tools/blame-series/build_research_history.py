"""Собирает проверяемую память раундов из исходных запросов и независимых прогонов."""
import argparse
import csv
import hashlib
import json
import os
import re
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

from scientist_review import verified_reviews


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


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


def collect(series, notes):
    papers, rounds = {}, []
    for folder in sorted(series.glob("round-*")):
        if not re.fullmatch(r"round-\d+", folder.name):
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
        name = {"baseline": "контроль", "candidate": "кандидат"}.get(arm, arm.upper())
        parts.append(f"{name} — {m['goals']} целей за {m['shows']} прогонов, {m['after128']} после шага 128, "
                     f"{m['last5000']} в последние 5 000, выходов из повтора {m['exits']}, из них с захватом {m['exits_with_capture']}")
    return ". ".join(parts) + "."


def takeaway(rnd):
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
        sources = ", ".join(papers[k]["title"] for k in r["selected"]) or "Источник не указан"
        line = f"**{r['number']:03} · {r['method']}**. {sources}. {effect(r)} {takeaway(r)}"
        lines += [line, ""]
        context += [line, ""]
        if r["forecast"]:
            context += [f"Исходная гипотеза {r['number']:03}. {r['forecast']}", ""]
    lines += ["## Источники", ""]
    for key, paper in sorted(papers.items(), key=lambda e:e[1]["title"].casefold()):
        apps = paper["appearances"]
        chosen = sorted({v["round"] for v in apps if v["selected"]})
        sources = ("Поиск arXiv в раундах " + nums(v["round"] for v in apps if v["origin"] == "arXiv") +
                   ". Каталог в раундах " + nums(v["round"] for v in apps if v["origin"] == "каталог") + ".")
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("series", type=Path)
    parser.add_argument("docs", type=Path)
    parser.add_argument("--evidence-only", action="store_true",
                        help="Сохранить данные для аудита без выпуска контекста следующего опыта")
    args = parser.parse_args()
    data = collect(args.series, read_json(Path(__file__).with_name("paper-notes.json")))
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
