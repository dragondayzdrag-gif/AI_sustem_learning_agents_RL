"""Пересечения старых и новых геометрий и потоков действий. Без ходов сети."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from check_geometry import extract, mask
from train_transfer import design
from transfer_round import check, digest, read_json, save, SERIES


def layout(width, height, size, walls):
    """Отпечаток допустимых целочисленных левых верхних углов объекта."""
    rows = mask(width, height, size, walls)
    return sha256(json.dumps([width, height, size, rows], separators=(",", ":")).encode("ascii")).hexdigest()


def samples(cfg):
    for name in ("evaluation", "probe"):
        if name == "probe" and name not in cfg:
            continue
        data = cfg if name == "evaluation" else cfg[name]
        yield name, data


def keys(data):
    return ({tuple(p) for p in data["maps"]}, set(data["starts"]),
            {(data["policySeed"] + s) % 2**32 for s in data["starts"]})


def separate(first, second, hashes):
    a, b = keys(first), keys(second)
    for x, y, field in zip(a, b, ("карты", "старты", "потоки действий"), strict=True):
        check(x.isdisjoint(y), "Общие " + field)
    check({hashes[m] for m in a[0]}.isdisjoint(hashes[m] for m in b[0]), "Одинаковые геометрии")


def audit_layout(cfg, report):
    n = cfg["round"]
    check(report["first"] == (n if n % 2 else n - 1) and report["last"] == report["first"] + 1
          and report["engine"] == cfg["dll"] and report["previousFrom"] == 12,
          "Подтверждение геометрии относится к другой паре или сборке")
    expected = dict(samples(cfg))
    check(set(report["checked"]) == set(expected), "Не совпали наборы геометрий")
    used = {report["training"]}
    count = 0
    for name, data in expected.items():
        subset = report["checked"][name]
        hashes = subset["hashes"]
        check(subset["maps"] == data["maps"] and len(hashes) == len(data["maps"]) == len(set(hashes))
              and subset["starts"] == data["starts"] and subset["policySeeds"] == sorted(keys(data)[2])
              and used.isdisjoint(hashes), "Совпадение или пропуск проверяемых карт")
        used.update(hashes)
        count += len(hashes)
    check(all(len(x) == 64 and len(bytes.fromhex(x)) == 32 for x in used) and
          count <= report["distinctLayouts"] <= report["distinctMapKeys"], "Неверные отпечатки геометрии")


def verify(number, dll):
    check(number in (35, 37, 39, 41, 43), "Укажите первый номер проверяемой пары")
    cfg = design(number)
    mate = design(number + 1)
    check(all(cfg.get(k) == mate.get(k) for k in ("maps", "starts", "policySeed", "probe")),
          "В паре требуются одни и те же карты и старты")
    prior = []
    for n in range(12, number):
        reg = read_json(SERIES / f"round-{n:03}/registration/registration.json")
        prior.extend(data for _, data in samples(reg))
    current = list(samples(cfg))
    all_maps = set().union(*(keys(data)[0] for data in prior + [d for _, d in current]))
    checkpoint = SERIES / "round-025/weights/A-seed941.gz"
    registered = read_json(SERIES / "round-025/registration/registration.json")
    check(digest(checkpoint) == registered["weights"][checkpoint.name], "Другие веса источника геометрии")
    with TemporaryDirectory() as work:
        source = Path(work) / "geometry.json"
        save(source, dict(maps=sorted(all_maps), starts=[941], targetCount=3))
        cases = extract(dll, checkpoint, source)
    profile = read_json(SERIES / "round-025/profiles/A-seed941.json")
    check(digest(SERIES / "round-025/profiles/A-seed941.json") == registered["profileHashes"]["A-seed941"],
          "Изменился профиль источника карты")
    width, height, size = profile["Width"], profile["Height"], profile["TankSize"]
    check(size == profile["TargetSize"] and not profile["UsePythonL1Layout"], "Неподходящий профиль")
    training = layout(width, height, size, [dict(X=w["X"], Y=w["Y"], W=w["Width"], H=w["Height"])
                                          for w in profile["Walls"]])
    hashes = {(row["family"], row["mapSeed"]): layout(width, height, size, row["walls"]) for row in cases}
    check(len(cases) == len(hashes) and set(hashes) == all_maps and all(
        r["width"] == width and r["height"] == height and r["tank"]["W"] == size for r in cases),
          "Изменились состав или размеры карт")
    report = {}
    for label, data in current:
        for past in prior:
            separate(data, past, hashes)
        prior.append(data)
        geometry = [hashes[tuple(m)] for m in data["maps"]]
        check(len(set(geometry)) == len(geometry) and training not in geometry,
              "Есть дубликаты внутри набора или совпадение с учебной картой")
        report[label] = dict(maps=data["maps"], hashes=geometry, starts=data["starts"],
                             policySeeds=sorted(keys(data)[2]))
    return dict(first=number, last=number+1, previousFrom=12, engine=digest(dll), training=training,
                distinctMapKeys=len(hashes), distinctLayouts=len(set(hashes.values())), checked=report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("round", type=int)
    parser.add_argument("dll", type=Path)
    args = parser.parse_args()
    evidence = verify(args.round, args.dll)
    print(json.dumps(evidence, ensure_ascii=False, indent=2))
