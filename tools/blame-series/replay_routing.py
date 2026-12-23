"""Сверка всего состояния обучения 035 и 036 для первого номера A и B."""
import argparse
import gzip
from hashlib import sha256
from pathlib import Path
import subprocess

from exploration_routing import verify_routing
from routing_study import receipt
from transfer_round import SERIES, check, digest, read_json, save


def payload(file):
    """Формат TrainingEngine 1. Заголовок с двумя байтами размера настроек для профиля 011."""
    data = gzip.decompress(file.read_bytes())
    check(data[:12] == b"\x07TANKSAI\x01\0\0\0" and data[12] >= 128 > data[13] > 0,
          "Нужен снимок с двухбайтовой длиной профиля")
    end = 14 + (data[12] & 127) + (data[13] << 7)
    check(end < len(data), "Неполный снимок")
    return data[14:end], data[end:]


def verify_pair(folder, reg, model, repeat):
    group = model[0]
    origin = folder / "training" / model
    source = origin / "checkpoint.gz"
    actual = repeat / "checkpoint.gz"
    x, y = [read_json(p / "summary.json") for p in (origin, repeat)]
    check(digest(source) == x["checkpointSha256"] == reg["weights"][model + ".gz"]
          and digest(actual) == y["checkpointSha256"], "Неверная связь со снимком")
    verify_routing(x, reg["samplingSeeds"][str(x["seed"])], reg["explorationModes"][group])
    check(reg["routingReceipt"][model] == receipt(x), "Журнал распределения изменён")
    skip = {"trainMs"}
    a, left = payload(source)
    b, right = payload(actual)
    if group == "A":
        # В повторе A даже наблюдатель выключен. Всё состояние после настроек должно остаться тем же.
        signature = b'"Notes":"blame-routing-v1:monitor"'
        check(a.count(signature) == 1 and a.replace(signature, b'"Notes":""') == b
              and "explorationRouting" not in y, "Не воспроизведён штатный режим")
        skip |= {"explorationRouting", "checkpointBytes", "checkpointSha256", "settingsSha256"}
    else:
        check(source.read_bytes() == actual.read_bytes(), "Повтор переноса не воспроизводит снимок")
    def kept(z):
        return {k: v for k, v in z.items() if k not in skip}
    check(left == right and kept(x) == kept(y), "Обучение не воспроизвелось")
    return dict(model=model, steps=x["steps"], weightsSha256=x["weightsSha256"], original=digest(source),
                repeated=digest(actual), equalPayloadBytes=len(left), payloadSha256=sha256(left).hexdigest(),
                captures=x["completedEpisodeCaptures"], repeatMode="stock" if group == "A" else "pause128")


def audit_replay(report, reg, train, folder=None):
    """По открытому отчёту сверить исходные веса, а локально заново сравнить снимки."""
    check(report["round"] == reg["round"] and report["dll"] == reg["dll"]
          and [r["model"] for r in report["checks"]] == ["A-seed1341", "B-seed1341"],
          "Не подтверждены контрольные повторы")
    for row in report["checks"]:
        model = row["model"]
        control = model.startswith("A")
        check(row["original"] == reg["weights"][model + ".gz"] and row["steps"] == reg["steps"]
              and (row["original"] == row["repeated"]) == (not control)
              and row["repeatMode"] == ("stock" if control else "pause128")
              and type(row["equalPayloadBytes"]) is int and row["equalPayloadBytes"] > 0
              and all(len(row[key]) == 64 and len(bytes.fromhex(row[key])) == 32
                      for key in ("payloadSha256", "repeated")), "Ошибочный повтор " + model)
        if folder is not None:
            check(verify_pair(folder, reg, model, folder / "replay-training" / model) == row,
                  "Сводка и повторный снимок расходятся")
        else:
            original, = (r for r in train if r["model"] == model)
            check(original["weightsSha256"] == row["weightsSha256"]
                  and original["completedEpisodeCaptures"] == row["captures"], "Не совпали данные повтора")


def replay(number, dll, dotnet):
    folder = SERIES / f"round-{number:03}"
    reg = read_json(folder / "registration/registration.json")
    check(number in (35, 36) and reg["round"] == number and digest(dll) == reg["dll"]
          and reg["trainingSeeds"][0] == 1341, "Неверная регистрация повтора")
    logs = []
    for group in ("A", "B"):
        model = f"{group}-seed1341"
        profile = folder / "profiles" / (model + ".json")
        check(digest(profile) == reg["profileHashes"][model], "Профиль изменён")
        settings = read_json(profile)
        if group == "A":
            settings["Notes"] = ""
        work = folder / "replay-training"
        cfg = work / (model + ".json")
        save(cfg, settings)
        output = work / model
        if not output.exists():
            subprocess.run([dotnet, str(dll), "train", "--settings", str(cfg), "--steps", "81920",
                            "--out", str(output), "--sampling-seed", str(reg["samplingSeeds"]["1341"]),
                            "--replay-draws-per-step", "32"], check=True, timeout=3600)
        logs.append(verify_pair(folder, reg, model, output))
    save(work / "report.json", dict(round=number, dll=reg["dll"], checks=logs))
    print("Оба состояния воспроизведены", number, logs)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("round", type=int, choices=[35, 36])
    parser.add_argument("dll", type=Path)
    parser.add_argument("--dotnet", default="dotnet")
    args = parser.parse_args()
    replay(args.round, args.dll.resolve(strict=True), args.dotnet)
