"""Связь точечного прогноза с режимом и метрикой до проверки по заездам."""
import re

from transfer_round import check


# В 021–030 до заездов были написаны абзацы, а не таблицы.
# Каждая регулярная группа привязана к порядку, названному в самом абзаце.
def _numbers(s, pattern):
    hits = list(re.finditer(pattern, s))
    check(len(hits) == 1, "Не найдена однозначная запись прогноза")
    return [int(x) for x in hits[0].groups()]


def block_forecasts(n, text):
    four = r"(\d+), (\d+), (\d+), (\d+)"
    if n in (21, 22):
        score = _numbers(text, r"у контроля в порядке A, B, C, D ожидаю " + four +
                         r"\. Для переноса ожидаю " + four + r"\.")
        late = _numbers(text, r"Число поздних успехов из 144 у контроля ожидаю " + four +
                        r", при переносе " + four + r"\.")
        tasks = ("one", "three") if n == 21 else ("three", "one")
        groups = [task + g for task in tasks for g in "ABCD"]
    elif n in (23, 24, 25, 26):
        order = "A, B, C и D" if n < 25 else "A, B, C, D"
        score = _numbers(text, r"ожидаю средний счёт " + order + " соответственно " + four + r"\.")
        end = " в том же порядке" if n < 25 else ""
        late = _numbers(text, r"Поздних успехов из 144 ожидаю " + four + end + r"\.")
        groups = list("ABCD")
    elif n in (27, 28):
        score = _numbers(text, r"ожидаю средний счёт (\d+) у полного отбора, (\d+) у раннего и "
                         r"(\d+) при первом исключении только на половине\.")
        late = _numbers(text, r"Поздних успехов из 144 соответственно (\d+), (\d+), (\d+)\.")
        groups = ["full", "early", "delayed"]
    elif n in (29, 30):
        score = _numbers(text, r"В группе A на сложных картах за 20 000 ходов ожидаю средний счёт "
                         r"(\d+) при T = 1,8, (\d+) при переключении и (\d+) при постоянной T = 6\.")
        late = _numbers(text, r"Поздних успехов из 144 соответственно (\d+), (\d+) и (\d+)\.")
        groups = ["A/normalized:1.8", "A/adaptive:1.8", "A/normalized:6"]
    else:
        raise ValueError("Разбор абзацев определён только для 021–030")
    return list(zip(groups, score, late, strict=True))


HEADER = "| Режим | Целей на сложных картах | Поздних из 144 |"
DIVIDER = "| --- | ---: | ---: |"


def table_forecasts(text, cfg):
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
    # После пустой строки прежний разбор переставал замечать даже повтор того же режима.
    # Остальной текст прогноза может содержать обоснование, но не второй набор строк таблицы.
    outside = lines[:offset] + lines[pos:]
    check(not any(line.strip().startswith("|") or line.count("|") >= 2 for line in outside),
          "Строки численного прогноза должны быть в одной непрерывной таблице")
    names = [name for name, *_ in rows]
    requested = list(cfg.get("forecastArms", cfg["pair"]))
    check(len(names) == len(set(names)) and names == requested and set(cfg["pair"]) <= set(names),
          "Состав или порядок прогнозов отличается от плана")
    seeds, starts = cfg["trainingSeeds"], cfg["starts"]
    maps = [m for f, m in cfg["maps"] if f > 0]
    check(len(seeds) == len(set(seeds)) == 6 and len(starts) == len(set(starts)) == 3
          and len(maps) == len(set(maps)) == 8 and all(type(v) is int for v in [*seeds, *starts, *maps]),
          "Таблица рассчитана на 144 разных сочетания номера обучения, старта и сложной карты")
    return rows


def bind_forecasts(n, text, cfg, legacy):
    if n >= 31:
        return table_forecasts(text, cfg)
    if n >= 21:
        check(block_forecasts(n, text) == legacy, f"{n:03}: значения не привязаны к своим режимам")
    return legacy
