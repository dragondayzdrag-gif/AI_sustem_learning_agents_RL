"""Выбор алгоритма, температуры и seed только по открытому проверочному набору."""
import argparse
import json
from collections import defaultdict
from pathlib import Path
from statistics import mean, median


def metrics(rows):
    per_layout = defaultdict(list)
    for row in rows:
        per_layout[row["layout"]].append(row["captures"] * 1000 / row["steps"])
    layout_means = sorted(mean(values) for values in per_layout.values())
    return {
        "capturesPer1000": mean(layout_means),
        "worstLayout": layout_means[0],
        "medianLayout": median(layout_means),
        "startsWithCapture": mean(row["captures"] > 0 for row in rows),
        "localWindows": sum(row["localWindows"] for row in rows) / sum(row["steps"] // 250 for row in rows),
        "blockedSteps": sum(row["collisions"] for row in rows) / sum(row["steps"] for row in rows),
    }


def rank(score):
    passes = score["startsWithCapture"] >= 0.90 and score["localWindows"] <= 0.10
    return passes, score["capturesPer1000"], score["worstLayout"]


def summarize(root):
    families = defaultdict(list)
    for validation in sorted(root.glob("*/validation.json")):
        family, separator, raw_seed = validation.parent.name.rpartition("-")
        if separator and raw_seed in {"42", "43", "44"}:
            rows = json.loads(validation.read_text(encoding="utf-8-sig"))
            families[family].append((int(raw_seed), rows))
    selected = []
    for family, runs in sorted(families.items()):
        if len(runs) != 3:
            continue
        temperatures = set.intersection(*[{r["temperature"] for r in rows} for _, rows in runs])
        choices = []
        for t in sorted(temperatures):
            rows_by_seed = [(seed, [r for r in rows if r["temperature"] == t]) for seed, rows in runs]
            for _, rows in rows_by_seed:
                assert {(r["layout"], r["seed"]) for r in rows} == {
                    (layout, start) for layout in (0, *range(710101, 710107)) for start in range(51000, 51004)
                } and len(rows) == 28
            overall = metrics([r for _, rows in rows_by_seed for r in rows])
            per_seed = {seed: metrics(rows) for seed, rows in rows_by_seed}
            seed = max(per_seed, key=lambda k: rank(per_seed[k]))
            choices.append(dict(family=family, temperature=t, **overall, seeds=per_seed, selectedSeed=seed))
        selected.append(max(choices, key=rank))
    return sorted(selected, key=rank, reverse=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("training", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    table = summarize(args.training)
    args.output.write_text(json.dumps(table, indent=2), encoding="utf-8")
    for row in table:
        print(f"{row['family']:20s} T={row['temperature']:<5} {row['capturesPer1000']:6.2f} целей/1000, "
              f"локальных окон {row['localWindows']:.1%}, стартов с захватом {row['startsWithCapture']:.1%}")
