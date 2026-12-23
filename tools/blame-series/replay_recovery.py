"""Независимый последовательный повтор 029–030. Только чтение архива и eval, без SQLite."""
import argparse
import csv
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

PROJECT = Path(__file__).resolve().parents[2]
SERIES = PROJECT / "artifacts/blame-release/navigation-loop-20261126"
DOCS = PROJECT / "docs/blame-series"
MODEL = "A-seed941"
STARTS = [829201, 829223, 829247]
MAPS = [[i // 4, 29122000 + d] for i, d in enumerate((1, 2, 3, 4, 26, 27, 30, 31, 51, 56, 58, 64))]
MODES = ["normalized:1.8", "adaptive:1.8", "normalized:6", "uniform"]
TARGETS = {29: 3, 30: 1}
HOT = ("hotSteps", "hotSwitches", "hotCaptures")
FIELDS = ("family", "mapSeed", "start", "policySeed", "checkpointSha256", "traceSha256",
          "captures", "first128", "after128", "tailCaptures", "stationarySteps", "maxStationaryRun",
          "stationaryTail", "recoveryPause", "pauseStep", "recoveryStep", "prefixSha256", "actionRepeat",
          "targetCount")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def plan(number):
    # Фиксируем до просмотра заездов. Первая карта в каждом семействе, включая две сложные.
    return dict(round=number, format="transfer-v1", sourceRound=number - 4, groups=["A", "B"],
                trainingSeeds=list(range(941, 947)), maps=MAPS, starts=STARTS, policySeed=220029,
                pair=["A/normalized:1.8", "A/adaptive:1.8"], modes=MODES, horizon=20000, steps=81920,
                recoveryPause=1000, adaptive=dict(hotTemperature=6, patience=1000),
                evaluationTargets=TARGETS[number])


def inputs(number, dll_sha, series, docs):
    folder = series / f"round-{number:03}"
    reg = folder / "registration/registration.json"
    cfg = read(reg)
    engine = read(folder / "engine.json")
    design = reg.with_name("design.json")
    require(digest(reg) == engine["registration"] and dll_sha == engine["dll"] == cfg["dll"],
            "Неверная регистрация или сборка")
    require(digest(design) == cfg["designSha256"] and all(cfg[k] == v for k, v in read(design).items())
            and all(cfg[k] == v for k, v in plan(number).items()), "Другое условие проверки восстановления")
    origin = series / f"round-{number - 4:03}"
    prior = origin / "registration/registration.json"
    original = read(prior)
    checkpoint = origin / "weights" / (MODEL + ".gz")
    require(digest(prior) == cfg["sourceRegistration"] == read(origin / "status.json")["registration"]
            and original["round"] == number - 4 and original["steps"] == 81920
            and original["defaults"]["TargetCount"] == cfg["defaults"]["TargetCount"] == TARGETS[number]
            and digest(checkpoint) == original["weights"][checkpoint.name] == cfg["weights"][checkpoint.name],
            "Нарушена связь с исходным обучением")
    table = (folder / "results/cases.csv").read_bytes()
    csv_sha = hashlib.sha256(table).hexdigest()
    require(csv_sha == read(folder / "verification.json")["cases.csv"], "Изменился CSV заездов")
    public = docs / f"review-{number:03}"
    published = public / "Заезды.csv"
    if published.exists():
        require(digest(published) == csv_sha and digest(public / "registration.json") == engine["registration"],
                "Опубликованные заезды или регистрация расходятся с архивом")
    rows = {}
    reader = csv.DictReader(io.StringIO(table.decode("utf-8"), newline=""))
    columns = {"arm", "trainSeed", "bins", *FIELDS, *HOT}
    require(set(reader.fieldnames) == columns and len(reader.fieldnames) == len(columns), "Другие поля CSV")
    for row in reader:
        key = tuple(row[k] for k in ("arm", "trainSeed", "family", "mapSeed", "start"))
        require(key not in rows and None not in row and None not in row.values(), "Повтор или неполная строка CSV")
        rows[key] = row
    require(len(rows) == 1332, "Ожидаются 1332 заезда")
    metadata = dict(round=number, registrationSha256=engine["registration"], casesSha256=csv_sha,
                    publicCsvChecked=published.exists(), model=MODEL, targetCount=TARGETS[number],
                    checkpointSha256=cfg["weights"][checkpoint.name])
    return folder, checkpoint, rows, metadata


def command(dotnet, dll, checkpoint, family, seed, mode, targets, output):
    policy, _, temperature = mode.partition(":")
    args = [dotnet, str(dll), "eval", "--checkpoint", str(checkpoint),
            "--family", str(family), "--seed", str(seed), "--starts", ",".join(map(str, STARTS)),
            "--policy", policy, "--policy-seed", "220029", "--steps", "20000",
            "--recovery-pause", "1000", "--target-count", str(targets), "--out", str(output)]
    if temperature:
        args += ["--temperature", temperature]
    if policy == "adaptive":
        args += ["--hot-temperature", "6", "--patience", "1000"]
    return args


def compare_case(case, row, mode, expected, label):
    policy, _, temperature = mode.partition(":")
    expected = dict(expected, horizon=20000, checkpointStep=81920, policy=policy, basePolicySeed=220029,
                    policySeed=220029 + expected["start"], actionRepeat=1, recoveryPause=1000,
                    temperature=float(temperature) if temperature else None)
    if policy == "adaptive":
        expected.update(hotTemperature=6, patience=1000)
    for k, v in expected.items():
        require(case[k] == v and not isinstance(case[k], bool), f"{label}: неверное поле {k}")
    tau, recovery = case["pauseStep"], case["recoveryStep"]
    require(all(re.fullmatch("[0-9a-f]{64}", case[k]) for k in ("prefixSha256", "traceSha256")) and
            type(tau) is int and type(recovery) is int and
            ((tau == recovery == 0) or (1000 <= tau <= 20000 and (recovery == 0 or tau < recovery <= 20000)))
            and (case["prefixSha256"] == case["traceSha256"]) == (tau in (0, 20000)),
            f"{label}: невозможные события или SHA префикса")
    cells = {key: case[key] for key in FIELDS}
    cells.update({key: case[key] if policy == "adaptive" else 0 for key in HOT})
    require(len(case["windows"]) == 40, f"{label}: неполные окна")
    cells["bins"] = " ".join(str(w["captures"]) for w in case["windows"])
    for key, value in cells.items():
        require(row[key] == str(value), f"{label}: повтор расходится с CSV в поле {key}")


def replay(number, dotnet, dll, dll_sha, work, series=SERIES, docs=DOCS):
    folder, checkpoint, rows, report = inputs(number, dll_sha, series, docs)
    packets, cases = [], {}
    env = dict(os.environ, DOTNET_PROCESSOR_COUNT="1", DOTNET_CLI_TELEMETRY_OPTOUT="1",
               DOTNET_CLI_HOME=str(work), TEMP=str(work), TMP=str(work), TMPDIR=str(work))
    for family, seed in MAPS[::4]:
        for mode in MODES:
            name = f"{MODEL}-{mode.replace(':', '-')}-f{family}-m{seed}.json"
            packet = folder / "raw" / name
            sha = packet.with_suffix(".sha256").read_text(encoding="ascii").strip()
            require(digest(packet) == sha, f"Неверная квитанция {name}")
            result = work / f"{number:03}-{name}"
            cmd = command(dotnet, dll, checkpoint, family, seed, mode, TARGETS[number], result)
            subprocess.run(cmd, check=True, cwd=work, env=env, stdout=subprocess.DEVNULL, timeout=600)
            fresh = read(result)
            require(len(fresh) == len(STARTS), f"{name}: неверное число стартов")
            arm, train_seed = ("uniform", "0") if mode == "uniform" else ("A/" + mode, "941")
            events = []
            for start, case in zip(STARTS, fresh, strict=True):
                key = arm, train_seed, str(family), str(seed), str(start)
                require(key in rows, f"Нет строки CSV {key}")
                expected = dict(family=family, mapSeed=seed, start=start, targetCount=TARGETS[number],
                                checkpointSha256=report["checkpointSha256"])
                compare_case(case, rows[key], mode, expected, f"{name}, старт {start}")
                cases[family, start, mode] = case
                events.append({k: case[k] for k in ("start", "pauseStep", "recoveryStep", "prefixSha256", "traceSha256")})
            require(digest(result) == sha, f"{name}: новый пакет отличается от исходного")
            packets.append(dict(family=family, mapSeed=seed, mode=mode, sha256=sha, events=events))

    eligible = control = adaptive = 0
    for family, seed in MAPS[::4]:
        for start in STARTS:
            a, b = (cases[family, start, mode] for mode in MODES[:2])
            tau = a["pauseStep"]
            require((tau, a["prefixSha256"]) == (b["pauseStep"], b["prefixSha256"]),
                    f"Разный префикс пары на карте {seed}, старт {start}")
            if family and 0 < tau <= 10000:
                eligible += 1
                control += tau < a["recoveryStep"] <= tau + 1000
                adaptive += tau < b["recoveryStep"] <= tau + 1000
    require(digest(checkpoint) == report["checkpointSha256"] and digest(dll) == dll_sha,
            "Сборка или веса изменились во время проверки")
    return dict(**report, cases=len(cases), packets=packets,
                primarySample=dict(eligible=eligible, control=control, adaptive=adaptive))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dll", type=Path)
    parser.add_argument("--dotnet", default="dotnet")
    parser.add_argument("--round", type=int, choices=TARGETS)
    parser.add_argument("--out", type=Path, required=True, help="Новый JSON вне проекта, родительская папка существует")
    args = parser.parse_args()
    dll = args.dll.resolve(strict=True)
    dotnet = shutil.which(args.dotnet)
    require(dotnet is not None, "Не найден dotnet")
    parent = args.out.parent.resolve(strict=True)
    output = parent / args.out.name
    require(not parent.is_relative_to(PROJECT) and parent.drive.lower() != "c:" and
            output.suffix.lower() == ".json" and not os.path.lexists(output), "Нужен новый JSON вне проекта и C:")
    sha = digest(dll)
    with TemporaryDirectory(prefix="replay-recovery-", dir=parent) as tmp:
        work = Path(tmp)
        reports = [replay(n, str(Path(dotnet).resolve()), dll, sha, work)
                   for n in ([args.round] if args.round else TARGETS)]
        stage = work / "report.json"
        stage.write_text(json.dumps(dict(dllSha256=sha, rounds=reports), ensure_ascii=False, indent=2) + "\n",
                         encoding="utf-8")
        if os.name == "nt":
            stage.rename(output)
        else:
            os.link(stage, output)
    for r in reports:
        print(f"{r['round']:03}: {r['cases']} заездов, {len(r['packets'])} пакетов, A {r['primarySample']}")
    print(output)


if __name__ == "__main__":
    main()
