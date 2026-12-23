"""Парная проверка длительности продолжения и совместимости снимков из 027."""
import argparse
import gzip
import json
import statistics
import subprocess
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from transfer_round import check, digest, read_json, SERIES


def compare_outputs(a, b):
    """Время учебного цикла может измениться. Данные и численный результат должны совпасть."""
    left, right = (read_json(d / "summary.json") for d in (a, b))
    for record, folder in ((left, a), (right, b)):
        check(record["trainMs"] > 0 and digest(folder / "checkpoint.gz") == record["checkpointSha256"],
              "Не подтверждён снимок продолжения")
    pa, pb = (d / "checkpoint.gz" for d in (a, b))
    check(pa.read_bytes() == pb.read_bytes(), "Изменились байты сжатого снимка")
    with gzip.open(pa) as x, gzip.open(pb) as y:
        check(x.read() == y.read(), "Изменилось состояние движка")
    check({k: v for k, v in left.items() if k != "trainMs"} ==
          {k: v for k, v in right.items() if k != "trainMs"}, "Изменилось продолжение обучения")
    return left


def compare(dotnet, reference, candidate, scratch):
    """Два порядка запуска на каждой ступени, обе архитектуры и оба размера пакета."""
    source = SERIES / "round-027"
    cfg = read_json(source / "registration/registration.json")
    # Сравниваем с прежней сборкой того же наблюдателя. Данные для продолжения получены ещё в 027.
    previous = "109e62fc79e8744ac2e76f91892c6b3c185bc5ac062726a245939c22fcc3b189"
    check(digest(reference) == previous and digest(candidate) != previous, "Проверьте сборки сравнения")
    check(cfg["steps"] == 81920 and cfg["stages"] == [20480, 40960, 81920] and
          cfg["replayDrawsPerStep"] == 32, "Требуются снимки со всех трёх ступеней 027")
    paths = dict(reference=reference, candidate=candidate)
    hashes = {k: digest(v) for k, v in paths.items()}
    measurements = []
    for i, step in enumerate(cfg["stages"]):
        for j, g in enumerate("ABCD"):
            seed = 1041 + (j + i) % 6
            model = f"{g}-seed{seed}"
            profile = source / f"profiles/{model}.json"
            origin = source / f"stages/{step}/training/{model}/checkpoint.gz"
            sha = cfg["stageResults"][str(step)]["weights"][model + ".gz"]
            check(digest(profile) == cfg["profileHashes"][model] and digest(origin) == sha,
                  "Не совпали данные источника")
            sequence = list(paths) if (i + j) % 2 == 0 else list(reversed(paths))
            times = {}
            with TemporaryDirectory(dir=scratch, prefix="replay-") as work:
                tmp = Path(work)
                for label in sequence:
                    out = tmp / label
                    args = [dotnet, str(paths[label]), "train", "--settings", str(profile),
                            "--checkpoint", str(origin), "--steps", str(step + 128),
                            "--replay-draws-per-step", "32", "--out", str(out)]
                    start = time.perf_counter_ns()
                    subprocess.run(args, check=True, stdout=subprocess.DEVNULL, timeout=300)
                    times[label] = (time.perf_counter_ns() - start) / 1e6
                row = compare_outputs(tmp / "reference", tmp / "candidate")
                check(row["initialSteps"] == step and row["steps"] == step + 128 and
                      row["inputCheckpointSha256"] == sha and row["updates"] == 32,
                      "Проверено другое число переходов")
            check(digest(origin) == sha and digest(profile) == cfg["profileHashes"][model],
                  "Нарушена целостность исходной модели")
            measurements.append(dict(model=model, step=step, first=sequence[0], wallMs=times,
                                     ratio=times["candidate"] / times["reference"],
                                     checkpoint=row["checkpointSha256"], source=sha))
    check(all(digest(v) == hashes[k] for k, v in paths.items()), "Изменилась сборка во время проверки")
    ratios = [r["ratio"] for r in measurements]
    return dict(binaries=hashes, runs=measurements, medianRatio=statistics.median(ratios),
                faster=sum(r < 1 for r in ratios), medianMs={
                    k: statistics.median(r["wallMs"][k] for r in measurements) for k in paths})


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("reference", type=Path)
    cli.add_argument("candidate", type=Path)
    cli.add_argument("--scratch", type=Path, required=True, help="Существующая папка для временных результатов")
    cli.add_argument("--dotnet", default="dotnet")
    args = cli.parse_args()
    print(json.dumps(compare(args.dotnet, args.reference.resolve(strict=True),
                             args.candidate.resolve(strict=True), args.scratch.resolve(strict=True)),
                     indent=2, allow_nan=False, ensure_ascii=False))
