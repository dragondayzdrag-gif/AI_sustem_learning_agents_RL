"""Сверка публичного каталога и адресов демоверсии. Запуск с --write обновляет реестры."""
import argparse
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
URL = "https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/"
GIT = "https://github.com/dragondayzdrag-gif/AI_sustem_learning_agents_RL"
BEGIN = "<!-- tanksAI-public-links:start -->"
END = "<!-- tanksAI-public-links:end -->"


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def catalogue():
    data = read(WEB / "data/index.json")
    require(data["schemaVersion"] == 1, "Неизвестный формат снимка.")
    records = {r["id"]: r for r in data["runs"]}
    ids = {e["id"] for e in data["experiments"]}
    manual = data["manual"]
    require(len(records) == len(data["runs"]) == data["summary"]["runs"], "Проверьте номера запусков.")
    require(len(ids) == len(data["experiments"]) == data["summary"]["experiments"], "Проверьте номера экспериментов.")
    featured = [f"E{n}" for n in range(148, 128, -1)]
    require(manual["ids"] == featured and ids.issuperset(featured)
            and [r["experimentId"] for r in manual["rows"]] == featured, "Изменился состав подборки E129–E148.")
    summary = manual["summary"]
    rows = manual["rows"]
    require(len(rows) == summary["experiments"] and sum(bool(r["runId"]) for r in rows) == summary["runs"],
            "Неверное число конфигураций или запусков в подборке.")
    require(sum(bool(r["full"]) for r in rows) == summary["withFullChecks"]
            and sum((r["full"] or {}).get("episodes", 0) for r in rows) == summary["episodes"]
            and summary["episodes"] == 5 * summary["fullChecks"], "Проверьте полные серии оценки.")
    for row in rows:
        rid = row["runId"]
        require(rid is None or records.get(rid, {}).get("experimentId") == row["experimentId"],
                "Ссылка из подборки ведёт к другому эксперименту.")
    links = []
    used = set()
    for e in data["experiments"]:
        exp = e["id"]
        require(re.fullmatch(r"E[0-9]+", exp), "Некорректный номер эксперимента.")
        href = URL + "#experiments/" + exp
        items = []
        for rid in e["runIds"]:
            require(re.fullmatch(r"R[0-9]+", rid) and rid in records and rid not in used, "Ошибка связи с запуском.")
            used.add(rid)
            r = records[rid]
            filename = "data/runs/" + rid + ".json"
            require(r["experimentId"] == exp and r["detail"] == filename, f"Неверный путь {rid}.")
            detail = read(WEB / filename)
            require(detail["id"] == rid, f"Неверный идентификатор в {filename}.")
            for key in ("metrics", "train", "eval"):
                steps = [pt["step"] for pt in detail[key]]
                require(len(steps) <= 1000 and steps == sorted(steps), f"Неверный ряд {key} в {rid}.")
            items.append(f"[{rid}]({href}/{rid}) ([JSON]({URL}{filename}))")
        links.append(f"| [{exp}]({href}) | " + (", ".join(items) or "Только настройки") + " |")
    require(used == set(records), "Запуск без родительского эксперимента.")
    require({x.stem for x in (WEB / "data/runs").glob("*.json")} == used, "Лишние файлы запусков.")
    return links


def registry():
    links = catalogue()
    assets = {
        "site.css": "Оформление", "app.js": "Навигация и графики", "builder.js": "Конструктор",
        "arena.js": "Управление на арене", "media/mark.svg": "Знак проекта",
        "media/arena.mp4": "E130, старт 40008, первые 500 ходов", "media/arena.jpg": "Начало заезда 40008",
        "media/transfer.mp4": "E130, старт 40012, последние 500 ходов", "media/transfer.jpg": "Финиш заезда 40012",
        **{f"media/tank_{i}.png": f"Спрайт {i}" for i in range(1, 5)},
    }
    static = {p.relative_to(WEB).as_posix() for p in WEB.rglob("*")
              if p.is_file() and "data" not in p.relative_to(WEB).parts}
    require(static == set(assets) | {".nojekyll", "index.html"}, "Состав ресурсов изменился. Обновите адреса.")
    intro = [
        BEGIN, "## Адреса демоверсии tanksAI", "",
        f"[Открыть демоверсию]({URL}) · [Исходный код]({GIT}) · [Ветка публикации]({GIT}/tree/gh-pages)",
        "", "Все страницы и файлы открыты для чтения без входа. У сайта один домен. "
        "Ссылки из меню, кнопок и счётчиков ведут в разделы ниже. Внешних переходов из приложения нет.", "",
        f"- [Обзор, запись агента и ручное управление]({URL}#overview) · [Прямой адрес страницы]({URL}index.html)",
        f"- [Каталог экспериментов и результаты]({URL}#experiments)",
        f"- [Конструктор]({URL}#constructor). Форма сохраняет черновики в браузере без HTTP-запроса. Обучение отключено.",
        f"- [Показатели и настройки всех опытов]({URL}data/index.json). Браузер загружает индекс и отдельные JSON по GET без авторизации.",
        f"- [Девять режимов поиска целей в E130]({URL}#manual). Средний счёт, регулярность поиска и охват арены после обучения.",
        f"- [Ручные эксперименты DQN с E129 по E148]({URL}#collection). Сравнение на равной дистанции, прогресс и переходы к графикам.",
        "", "<details><summary>Прямые ссылки на параметры, запуски и графики</summary>", "",
        "Номера действуют в пределах снимка. Нажмите номер запуска, чтобы увидеть его результаты, или JSON, чтобы скачать данные для графика.", "",
        "| Параметры | Запуски и данные |", "| --- | --- |", *links,
        "", "</details>", "", "<details><summary>Видео и файлы интерфейса</summary>", "",
        "Все ресурсы загружаются методом GET без авторизации.", "",
        *[f"- [{label}]({URL}{file})" for file, label in assets.items()], "", "</details>", END
    ]
    text = "\n".join(intro)
    html = (WEB / "index.html").read_text(encoding="utf-8")
    for route in re.findall(r'<a\b[^>]*\bhref="([^"]+)"', html):
        require("(" + URL + route + ")" in text, f"В реестре отсутствует {route}.")
    return text


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="Заменить только блоки публичных адресов.")
    args = parser.parse_args()
    block = registry()
    for name in ("README.md", "LINKS.md", ".obsidian/README.md"):
        path = ROOT / name
        before = path.read_text(encoding="utf-8")
        require(before.count(BEGIN) == before.count(END) == 1 and before.index(BEGIN) < before.index(END),
                f"Проверьте границы реестра в {name}.")
        after = before.split(BEGIN)[0] + block + before.split(END)[1]
        if before != after:
            require(args.write, f"Устарел реестр в {name}. Обновите его с --write.")
            path.write_text(after, encoding="utf-8")
    print("Снимок и три реестра сверены.")


if __name__ == "__main__":
    main()
