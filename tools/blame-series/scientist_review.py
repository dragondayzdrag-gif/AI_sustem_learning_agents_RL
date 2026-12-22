"""Инвентаризация источников и контроль накопительных разборов работы исследователя."""
import argparse
import hashlib
import json
import os
import re
from pathlib import Path


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def completed_overnight(folder):
    status_path = folder / "status.json"
    if not status_path.is_file() or not (folder / "registration/registration.json").is_file():
        return False
    status = read_json(status_path)
    return (status.get("phase") == "completed" and status.get("conclusion") == "results/conclusion.json"
            and (folder / "results/conclusion.json").is_file())


def completed_rounds(series):
    completed = []
    for folder in series.glob("round-*"):
        match = re.fullmatch(r"round-(\d+)", folder.name)
        if match:
            old_status = folder / "evaluation/status.json"
            if completed_overnight(folder) or (old_status.is_file() and read_json(old_status).get("state") == "complete"):
                completed.append(int(match[1]))
    return sorted(completed)


def verified_reviews(series):
    completed = completed_rounds(series)
    entries = []
    for through in range(10, len(completed) + 1, 10):
        folder = series / "knowledge" / "reviews" / f"{through:03}"
        path = folder / "result.json"
        if not path.is_file():
            raise ValueError(f"После {through} экспериментов требуется накопительный разбор. См. {folder}")
        entry = read_json(path)
        if entry.get("through") != through:
            raise ValueError(f"Неверная граница в {path}")
        for field in ("finding", "change", "validation", "follow_up"):
            if not isinstance(entry.get(field), str) or not entry[field].strip():
                raise ValueError(f"Не заполнено {field} в {path}")
        for name, field in (("inventory.json", "inventory_sha256"), ("review.md", "report_sha256")):
            if digest(folder / name) != entry[field]:
                raise ValueError(f"Изменился {folder / name}. Сверьте выводы и обновите контрольную сумму")
        inventory = read_json(folder / "inventory.json")
        if "evidence_sha256" in entry and digest(folder / "evidence.json") != entry["evidence_sha256"]:
            raise ValueError(f"Изменились измерения в {folder}")
        if "measurements_sha256" in entry:
            public = series.resolve().parents[2] / "docs/blame-series" / f"scientist-review-{through:03}"
            if digest(public / "measurements.json") != entry["measurements_sha256"]:
                raise ValueError(f"Изменилась опубликованная сводка в {public}")
        if inventory["rounds"] != completed[:through] or not inventory["files"]:
            raise ValueError(f"Проверьте охват накопительного разбора {folder}")
        for key in ("word", "ai_handoff", "channel_post"):
            output = entry.get("outputs", {}).get(key)
            if not output:
                raise ValueError(f"Отсутствует готовый материал {key} в {path}")
            root = series.resolve().parents[2]
            material = (root / output["path"]).resolve()
            if not material.is_relative_to(root) or not material.is_file() or digest(material) != output["sha256"]:
                raise ValueError(f"Проверьте файл и версию материала {key} в {path}")
        entries.append(entry)
    return entries


def inventory(series, through, extras):
    completed = completed_rounds(series)
    if through < 10 or through % 10 or through > len(completed):
        raise ValueError("Реестр создаётся на границе десяти завершённых экспериментов")
    project = series.parents[2]
    target = series / "knowledge" / "reviews" / f"{through:03}"
    target.mkdir(parents=True, exist_ok=True)
    if (target / "result.json").exists():
        raise ValueError(f"Для этой границы уже есть итог. Сохраните исходный реестр в {target}")
    roots = [series.parent, project / "tools/blame-series"]
    for folder, pattern in (("artifacts", "*blame*"), ("docs", "*blame*"), ("models", "*blame*"),
                            ("Assets", "**/*Blame*"), ("Tests", "*Blame*")):
        roots.extend((project / folder).glob(pattern))
    roots.extend(project / name for name in ("AGENTS.md", "PREFERENCES.md", "PROJECT.md", "CHANGELOG.md",
                 "README.md", "BUGS.md", "STRUCTURED_IDEAS.md", "docs/ARCHITECTURE.md"))
    roots.extend(extras)
    paths = set()
    for root in roots:
        if not root.exists():
            raise FileNotFoundError(root)
        for path in root.rglob("*") if root.is_dir() else [root]:
            if path.is_file() and not path.is_relative_to(target):
                paths.add(path.resolve())
    records = []
    for path in sorted(paths):
        name = path.relative_to(project).as_posix() if path.is_relative_to(project) else str(path)
        records.append(dict(path=name, bytes=path.stat().st_size, sha256=digest(path)))
    manifest = dict(through=through, rounds=completed[:through], roots=sorted({str(p) for p in roots}), files=records)
    data = json.dumps(manifest, indent=2, ensure_ascii=False) + "\n"
    temp = target / f"inventory-{os.getpid()}.tmp"
    try:
        temp.write_bytes(data.encode("utf-8"))
        temp.replace(target / "inventory.json")
    finally:
        temp.unlink(missing_ok=True)
    print(f"{len(records)} файлов в {target}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["status", "inventory"])
    parser.add_argument("series", type=Path)
    parser.add_argument("through", nargs="?", type=int)
    parser.add_argument("--include", type=Path, action="append", default=[])
    args = parser.parse_args()
    series = args.series.resolve()
    if args.command == "inventory":
        if args.through is None:
            parser.error("Укажите границу накопительного разбора")
        inventory(series, args.through, [p.resolve() for p in args.include])
    else:
        print(f"Завершено экспериментов: {len(completed_rounds(series))}")
        for result in verified_reviews(series):
            print(f"Подтверждён разбор до {result['through']}")
