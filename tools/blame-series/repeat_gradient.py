"""Сверка и независимые повторы замера обратного прохода в отдельных процессах."""
import argparse
import math
from pathlib import Path
import shutil
from statistics import median
import subprocess
from tempfile import TemporaryDirectory

from transfer_round import check, digest, read_json, DOCS, save


def verify_probe(report):
    modes = ["00", "01", "10", "11"]
    shapes = [[64, 64], [40, 64], [160], [104]]
    check(report["modes"] == modes and report["mode"] == "measure" and report["inputs"] == 38
          and report["batchSize"] == 32 and report["activation"] == "Relu"
          and not report["noisy"] and report["dueling"], "Другая схема замера")
    measured = report["measurement"]
    order = measured["modeOrder"]
    check(len(order) == 4 and all(sorted(row) == modes for row in order)
          and all(sorted(col) == modes for col in zip(*order))
          and len({(i, j) for row in order for i, j in zip(row, row[1:])}) == 12,
          "Нарушена балансировка режимов")
    check(measured["rounds"] == measured["warmupBatches"] == 8 and measured["batchesPerSample"] == 32
          and [x["hidden"] for x in report["checks"]] == [x["hidden"] for x in measured["shapes"]] == shapes,
          "Изменились шаги или формы")
    for item in measured["shapes"]:
        values = item["batchUs"]
        check(len(values) == 8 and all(len(row) == 4 and all(math.isfinite(x) and x > 0 for x in row)
                                      for row in values), "Неверны значения времени")
        times = {key: median(r[i] for r in values) for i, key in enumerate(modes)}
        ratios = {f"{modes[i]}/{modes[j]}": median(r[i]/r[j] for r in values)
                  for i in range(4) for j in range(i)}
        check(times == item["medianUs"] and ratios == item["pairedRatios"], "Ошибка расчёта медиан")


def summarize(base, repeats):
    check(len(repeats) == 4, "Ожидаются четыре повтора")
    verify_probe(base)
    series = [base["measurement"], *repeats]
    for entry in repeats:
        verify_probe(dict(base, measurement=entry))
    summary = []
    for i, shape in enumerate(series[0]["shapes"]):
        def stats(key):
            row = [x["shapes"][i]["pairedRatios"][key] for x in series]
            return dict(ratios=row, median=median(row), faster=sum(x < 1 for x in row))
        summary.append(dict(hidden=shape["hidden"], paired={k: stats(k) for k in shape["pairedRatios"]}))
    return summary


def repeat(folder, scratch, dotnet, base):
    verify_probe(base)
    check(digest(folder / "Probe.dll").upper() == base["sources"]["assemblySha256"]
          and read_json(folder / "manifest.json") == base["sources"]
          and read_json(folder / "report.json") == base, "Не совпала исходная сборка")
    result = []
    for _ in range(4):
        with TemporaryDirectory(prefix="backward-", dir=scratch) as root:
            work = Path(root)
            for name in ("Probe.dll", "Probe.runtimeconfig.json", "manifest.json"):
                shutil.copyfile(folder / name, work / name)
            check(digest(work / "Probe.dll").upper() == base["sources"]["assemblySha256"], "Сборка изменилась")
            subprocess.run([dotnet, str(work / "Probe.dll"), "measure"], check=True, timeout=60, cwd=work)
            report = read_json(work / "report.json")
            measurement = report.pop("measurement")
            check(dict(report, measurement=base["measurement"]) == base, "Изменились условия или значения массивов")
            result.append(measurement)
    return dict(repeats=result, summary=summarize(base, result))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--folder", type=Path)
    cli.add_argument("--scratch", type=Path)
    cli.add_argument("--base", type=Path, default=DOCS / "gradient-probe.json")
    cli.add_argument("--out", type=Path, default=DOCS / "gradient-repeats.json")
    cli.add_argument("--dotnet", default="dotnet")
    args = cli.parse_args()
    base = read_json(args.base)
    if args.folder and args.scratch:
        check(not args.out.exists(), "Укажите новое имя файла")
        data = repeat(args.folder.resolve(strict=True), args.scratch.resolve(strict=True), args.dotnet, base)
        save(args.out, data)
    elif args.folder or args.scratch:
        cli.error("Для замера укажите и --folder, и --scratch")
    data = read_json(args.out)
    check(data["summary"] == summarize(base, data["repeats"]), "Разошлись сводки повторных замеров")
    for row in data["summary"]:
        print(row["hidden"], {k: round(v["median"], 4) for k, v in row["paired"].items()})
