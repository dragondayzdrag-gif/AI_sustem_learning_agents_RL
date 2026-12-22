"""Проверка достижимости целей для среды с целочисленным размещением без стрельбы."""
import argparse
import json
import math
import struct
import subprocess
from collections import deque
from pathlib import Path
from tempfile import TemporaryDirectory

from transfer_round import check, save


def single(x):
    return struct.unpack("<f", struct.pack("<f", x))[0]


def integer(x):
    check(type(x) in (float, int) and int(x) == x, "Нужны целые размеры и координаты")
    return int(x)


def mask(width, height, size, walls):
    """Бит (x, y) установлен, если квадрат там помещается внутри поля и не пересекает стен."""
    columns = width - size + 1
    rows = [(1 << columns) - 1] * (height - size + 1)
    for wall in walls:
        # Box.Intersects исключает прикосновение к границе. Правая граница — сумма двух float32.
        x, y = single(wall["X"]), single(wall["Y"])
        x0, y0 = max(0, math.floor(x - size) + 1), max(0, math.floor(y - size) + 1)
        x1 = min(columns, math.ceil(single(x + single(wall["W"]))))
        y1 = min(len(rows), math.ceil(single(y + single(wall["H"]))))
        if x1 <= x0:
            continue
        blocked = ((1 << (x1 - x0)) - 1) << x0
        for line in range(y0, y1):
            rows[line] &= ~blocked
    return rows


def diagnose(case):
    w, h, stride = map(integer, (case["width"], case["height"], case["speed"]))
    tank, targets, walls = case["tank"], case["targets"], case["walls"]
    size, target = integer(tank["W"]), integer(targets[0]["W"])
    check(0 < stride and 0 < min(size, target) <= max(size, target) <= min(w, h)
          and tank["H"] == size and all(t["H"] == t["W"] == target for t in targets),
          "Нужны положительный шаг и квадратные объекты известного размера")
    tank_free = mask(w, h, size, walls)
    free = mask(w, h, target, walls)
    x0, y0 = integer(tank["X"]), integer(tank["Y"])
    check(0 <= y0 <= h - size and 0 <= x0 <= w - size and tank_free[y0] & (1 << x0),
          "Начальная позиция недопустима")
    seen = {(x0, y0)}
    queue = deque(seen)
    covered = [0] * len(free)
    while queue:
        x, y = queue.popleft()
        left = max(0, x - target + 1)
        right = min(w - target + 1, x + size)
        span = ((1 << (right - left)) - 1) << left
        for row in range(max(0, y - target + 1), min(h - target + 1, y + size)):
            covered[row] |= span
        for a, b in ((x - stride, y), (x + stride, y), (x, y - stride), (x, y + stride)):
            if (0 <= a <= w - size and 0 <= b <= h - size and tank_free[b] & (1 << a)
                    and (a, b) not in seen):
                seen.add((a, b))
                queue.append((a, b))
    gap = [allowed & ~hit for allowed, hit in zip(free, covered)]
    initial = [(integer(t["X"]), integer(t["Y"])) for t in targets]
    check(all(0 <= y < len(free) and 0 <= x <= w - target and free[y] & (1 << x) for x, y in initial),
          "Начальные цели должны находиться на свободных клетках")
    return dict(family=case["family"], mapSeed=case["mapSeed"], start=case["start"], reachable=len(seen),
                initial=len(initial), unreachableInitial=sum(bool(gap[y] & (1 << x)) for x, y in initial),
                free=sum(bits.bit_count() for bits in free), unreachable=sum(bits.bit_count() for bits in gap),
                example=next(([(bits & -bits).bit_length() - 1, y] for y, bits in enumerate(gap) if bits), None))


def extract(engine, checkpoint, design):
    result = subprocess.run(["pwsh", "-NoProfile", "-File", str(Path(__file__).with_name("export_geometry.ps1")),
                             "-Engine", str(engine), "-Checkpoint", str(checkpoint), "-Design", str(design)],
                            check=True, stdout=subprocess.PIPE, timeout=120)
    return json.loads(result.stdout)


def select_maps(engine, checkpoint, first, starts, per_family, pool=24, target_count=None):
    """Взять первые подходящие карты по геометрии, не совершая ходов агентом."""
    check(len(set(starts)) == len(starts) > 0 and pool >= per_family > 0, "Проверьте размер выборки")
    maps = [[f, first + f * pool + j] for f in range(3) for j in range(pool)]
    options = {}
    if target_count is not None:
        check(type(target_count) is int and 1 <= target_count <= 32, "Нужно от 1 до 32 целей")
        options["targetCount"] = target_count
    with TemporaryDirectory() as temp:
        design = Path(temp) / "design.json"
        save(design, dict(maps=maps, starts=starts, **options))
        states = extract(engine, checkpoint, design)
    stats = [diagnose(case) for case in states]
    if target_count is not None:
        check(all(r["initial"] == target_count for r in stats), "В среде другое число целей")
    check([(r["family"], r["mapSeed"], r["start"]) for r in stats] ==
          [(f, m, start) for f, m in maps for start in starts], "Пропущенные или повторные измерения")
    unsuitable = {r["mapSeed"] for r in stats if r["unreachable"]}
    selected = []
    for family in range(3):
        chosen = [[f, m] for f, m in maps if f == family and m not in unsuitable][:per_family]
        check(len(chosen) == per_family, "Недостаточно проверенных карт")
        selected.extend(chosen)
    return dict(first=first, starts=starts, perFamily=per_family, pool=pool,
                selected=selected, rejected=sorted(unsuitable), results=stats, **options)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("engine", "checkpoint", "design", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    states = extract(args.engine, args.checkpoint, args.design)
    summary = [diagnose(case) for case in states]
    save(args.output, {"cases": states, "results": summary})
    print("Сочетаний карты и старта", len(states), "с риском", sum(r["unreachable"] > 0 for r in summary),
          "недоступных исходных целей", sum(r["unreachableInitial"] for r in summary))
