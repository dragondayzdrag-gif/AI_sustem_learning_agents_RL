"""Побайтовая проверка и замер полного обучения на профилях 025–026 и 033–034."""
import argparse
import json
from pathlib import Path
from statistics import median
import subprocess
from tempfile import TemporaryDirectory
import time

from benchmark_resume import compare_outputs
from transfer_round import SERIES, DOCS, check, digest, read_json


REFERENCE = "964b3721f437bac683c1687f09e0f955982fee92ce95b17069414352febe8d61"
SIMD_ONLY = "3189a47633d586a1ef2adaa0ef40617f00df3408826928ed17225590d2506cb5"
OPTIMIZED = "de50dfa46235913d73ad7a971000abfb9c8b61342b4acd232e1dab8f14323f7c"
DENSE_REFERENCE = "40f2510953778efe9f9f92a8b81b1c2a891ee56aedcb9afa8049073b90878cb4"
DENSE_OPTIMIZED = "69454b7f89f455d7ba2e7bfe0bc4aaf07e27ad4142ca239a416628a532346bb4"
ADAM_REFERENCE = "9b76d0a1f126558715d5d805e5f4905a7d9f7fb225af6d1f2617edb878937240"
ADAM_OPTIMIZED = "071431657ae255e1a9bcff188bbd7f535dd66b5125b265502cd834e1eaa05e67"
BEFORE_REPLAY = "109e62fc79e8744ac2e76f91892c6b3c185bc5ac062726a245939c22fcc3b189"


def identify(signature):
    if signature == {"reference": BEFORE_REPLAY, "candidate": ADAM_OPTIMIZED}:
        return "combined"
    if signature == {"reference": ADAM_REFERENCE, "candidate": ADAM_OPTIMIZED}:
        return "adam"
    if signature == {"reference": DENSE_REFERENCE, "candidate": DENSE_OPTIMIZED}:
        return "dense38"
    check(signature["reference"] in (REFERENCE, SIMD_ONLY) and signature["candidate"] == OPTIMIZED,
          "Сравниваем только проверенные сборки")
    return "onlySimd" if signature["reference"] == SIMD_ONLY else "original"


def cases(dense=False):
    """Каждый профиль в каждой задаче проверяем дважды, меняем порядок сборок."""
    for i, order in enumerate(("ABCD", "DCBA", "BDAC", "CADB")):
        task = (33 if dense else 25) + int(i in (1, 2))
        for group in order:
            j = "ABCD".index(group)
            name = f"{group}-seed{(1241 if dense else 941) + (i + j) % 6}"
            first = (j + i // 2) % 2
            yield task, name, ("reference", "candidate")[first]


def aggregate(rows, dense=False):
    for row in rows:
        for clock in ("trainMs", "wallMs"):
            values = row[clock]
            check(all(type(values[k]) in (int, float) and 0 < values[k] < float("inf")
                      for k in ("candidate", "reference")), "Неверное время")
    def stats(runs):
        data = {"pairs": len(runs)}
        for clock in ("trainMs", "wallMs"):
            times = [r[clock] for r in runs]
            ratios = [x["candidate"] / x["reference"] for x in times]
            data[clock] = dict(medianRatio=median(ratios), faster=sum(r < 1 for r in ratios),
                               minRatio=min(ratios), maxRatio=max(ratios), medianMs={
                                   k: median(x[k] for x in times) for k in ("candidate", "reference")})
        return data
    check([(r["round"], r["model"], r["first"]) for r in rows] == list(cases(dense)), "Число или порядок запусков")
    tasks = (33, 34) if dense else (25, 26)
    return dict(total=stats(rows),
                profiles={g: stats([r for r in rows if r["model"].split("-")[0] == g]) for g in "ABCD"},
                byRound={str(n): stats([r for r in rows if r["round"] == n]) for n in tasks},
                byFirst={k: stats([r for r in rows if r["first"] == k]) for k in ("reference", "candidate")})


def verify(data):
    dense = identify(data["binaries"]) in ("dense38", "adam", "combined")
    check(data["results"] == aggregate(data["runs"], dense), "Пересчёт времени не совпал")
    for record in data["runs"]:
        cfg = read_json(DOCS / f"review-{record['round']:03}/registration.json")
        model = record["model"]
        check(record["checkpoint"] == cfg["weights"][model + ".gz"] and
              record["settings"] == cfg["profileHashes"][model] and
              record["steps"] == cfg["steps"] and record["updates"] == 20224,
              "Отклонение от полного обучения на профиле " + model)


def compare(dotnet, reference, candidate, scratch, on_pair=None):
    binaries = dict(reference=reference, candidate=candidate)
    signature = {k: digest(v) for k, v in binaries.items()}
    dense = identify(signature) in ("dense38", "adam", "combined")
    runs = []
    for n, model, first in cases(dense):
        folder = SERIES / f"round-{n:03}"
        cfg = read_json(folder / "registration/registration.json")
        profile = folder / f"profiles/{model}.json"
        settings = digest(profile)
        check(settings == cfg["profileHashes"][model] and cfg["steps"] == 81920 and
              cfg["replayDrawsPerStep"] == 32, "Подменён источник")
        seed = model.split("-seed")[1]
        order = list(binaries) if first == "reference" else list(reversed(binaries))
        wall, train = {}, {}
        with TemporaryDirectory(dir=scratch, prefix="gradient-") as work:
            for label in order:
                out = Path(work) / label
                cmd = [dotnet, str(binaries[label]), "train", "--settings", str(profile),
                       "--steps", "81920", "--sampling-seed", str(cfg["samplingSeeds"][seed]),
                       "--replay-draws-per-step", "32", "--out", str(out)]
                start = time.perf_counter_ns()
                subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, timeout=600)
                wall[label] = (time.perf_counter_ns() - start) / 1e6
                train[label] = read_json(out / "summary.json")["trainMs"]
            row = compare_outputs(Path(work) / "reference", Path(work) / "candidate")
            check(row["initialSteps"] == 0 and row["steps"] == 81920 and row["updates"] == 20224 and
                  digest(profile) == settings and row["checkpointSha256"] == cfg["weights"][model + ".gz"],
                  "Результат не совпал с исходной серией")
            runs.append(dict(round=n, model=model, first=first, settings=settings, trainMs=train,
                             wallMs=wall, checkpoint=row["checkpointSha256"], steps=row["steps"], updates=row["updates"]))
            if on_pair is not None:
                on_pair(len(runs), dict(runs[-1]))
    check({k: digest(v) for k, v in binaries.items()} == signature, "Сборка изменилась во время измерения")
    data = dict(binaries=signature, runs=runs, results=aggregate(runs, dense))
    verify(data)
    return data


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify", type=Path, help="Сверить опубликованные измерения без повторного обучения")
    cli.add_argument("--reference", type=Path)
    cli.add_argument("--candidate", type=Path)
    cli.add_argument("--scratch", type=Path, help="Существующая папка для временных снимков")
    cli.add_argument("--dotnet", default="dotnet")
    args = cli.parse_args()
    if args.verify:
        record = read_json(args.verify)
        verify(record)
        print("Сверены контрольные суммы и время в 16 парах", identify(record["binaries"]))
    elif args.reference and args.candidate and args.scratch:
        print(json.dumps(compare(args.dotnet, args.reference.resolve(strict=True), args.candidate.resolve(strict=True),
                                 args.scratch.resolve(strict=True)), indent=2, allow_nan=False, ensure_ascii=False))
    else:
        cli.error("Для замера нужны --reference, --candidate и --scratch")
