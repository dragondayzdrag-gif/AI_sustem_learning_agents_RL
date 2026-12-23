"""Проверка полных прогнозов и критериев по зарегистрированным исходникам."""
import re

from scientist_review import digest, read_json


def sections(text):
    """Отдельный заголовок завершает раздел. Сохраняем и таблицы внутри него."""
    forecast, decision = "Прогноз до просмотра результатов", "Сравнение и решение"
    parts = re.split(r"^## (.+?)\s*$", text.replace("\r\n", "\n"), flags=re.M)
    headings = parts[1::2]
    if headings.count(forecast) != 1 or headings.count(decision) != 1 or headings.index(forecast) >= headings.index(decision):
        raise ValueError("Разделы прогноза и решения неоднозначны или нарушен порядок")
    values = tuple(parts[2 * headings.index(title) + 2].strip() for title in (forecast, decision))
    if not all(values):
        raise ValueError("Пустой прогноз или критерий решения")
    return values


def registered_sections(text, receipt, number):
    forecast, criterion = sections(text)
    # У выпущенных 012–016 квитанция сохраняла только первый абзац.
    # Их исходники и хеши неприкосновенны. Память восстанавливаем из протокола.
    expected = criterion.split("\n\n")[0] if 12 <= number <= 16 else criterion
    if receipt["forecast"] != forecast or receipt["support_criterion"] != expected:
        raise ValueError(f"{number:03}: квитанция не совпадает с зарегистрированным протоколом")
    return forecast, criterion


def verify_tables(memo, number):
    """Проверяем содержимое каждой завершённой таблицы до следующего обучения."""
    if number <= 20:
        return
    from forecast_errors import reference_table
    previous = -1
    for first, last in ((12, 20), (21, 30), (31, 40)):
        if number <= last:
            break
        table = reference_table(last, first).encode("utf-8")
        if memo.count(table) != 1 or memo.find(table) <= previous:
            raise ValueError(f"Пропущена, продублирована или перемещена сверка численных прогнозов {first:03}–{last:03}")
        previous = memo.find(table)


def verify_memory(series, memo, evidence, number):
    if [r["number"] for r in evidence] != list(range(1, number)):
        raise ValueError("Память должна включать все предыдущие раунды по порядку")
    verify_tables(memo, number)
    for entry in evidence:
        prior = entry["number"]
        forecast, criterion = entry["forecast"], entry.get("support_criterion")
        if prior >= 12:
            folder = series / f"round-{prior:03}"
            source = folder / "registration"
            registration = source / "registration.json"
            protocol = source / "protocol.md"
            if (digest(registration) != entry["registration_sha256"]
                    or digest(protocol) != read_json(registration)["files"]["protocol.md"]
                    or (forecast, criterion) != sections(protocol.read_text(encoding="utf-8"))):
                raise ValueError(f"{prior:03}: в сводке отсутствует полный текст протокола решения")
        if not forecast or forecast.encode() not in memo:
            raise ValueError(f"{prior:03}: пропущен прогноз из предыдущего раунда")
        if prior >= 11 and (not criterion or criterion.encode() not in memo):
            raise ValueError(f"{prior:03}: отсутствует полный критерий решения")
