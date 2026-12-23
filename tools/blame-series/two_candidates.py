"""Можно ли заменить одну A выбором из двух более дешёвых сетей на фиксированных показах?"""
import argparse
from collections import Counter
import json
from itertools import permutations
from statistics import mean

from audit_transfer import read_cases
from profile_transfer import read_task
from selection_sensitivity import _read_probes
from transfer_round import check, digest, read_json, DOCS


def selection(seeds, scores):
    """Именно первое зерно задаёт пару с контролем A. Оба порядка имеют одинаковую вероятность."""
    check(len(set(seeds)) == len(seeds) == 6 and set(seeds) == set(scores), "Требуются шесть разных оценок")
    return [(s, t, min((s, t), key=lambda k: (-scores[k], k))) for s, t in permutations(seeds, 2)]


def brief(rows):
    hard = [r for r in rows if r["family"]]
    check(len(rows) == 36 and len(hard) == 24, "Ожидаются 36 заездов и 24 сложных")
    return dict(total=sum(r["captures"] for r in rows), hard=sum(r["captures"] for r in hard),
                late=sum(r["tailCaptures"] >= 2 for r in hard),
                active=sum(sum(v > 0 for v in r["bins"]) for r in hard))


def dual_cost(choices, costs):
    """Суммарные затраты на случайную упорядоченную пару. Контроль обучает первую сеть из пары."""
    base = sum(costs["A", s] for s, t, w in choices)
    team = sum(costs["D", s] + costs["D", t] for s, t, w in choices)
    return dict(singleMs=base / len(choices), dualMs=team / len(choices), ratio=team / base)


def evaluate(seeds, records, scores, training, probe, wall=None):
    picks = selection(seeds, scores)
    labels = [("A", s) for s, t, winner in picks]
    chosen = [("D", winner) for s, t, winner in picks]
    random = [("D", s) for s, t, winner in picks]

    def metrics(ordered):
        sums = {field: sum(records[label][field] for label in ordered) for field in ("total", "hard", "late", "active")}
        return dict(allMean=sums["total"] / (36 * len(ordered)), hardMean=sums["hard"] / (24 * len(ordered)),
                    lateRate=sums["late"] / (24 * len(ordered)), activeRate=sums["active"] / (960 * len(ordered)),
                    sums=sums)
    a, d, x = map(metrics, (labels, random, chosen))
    same = {s: [w for i, t, w in picks if i == s] for s in seeds}
    keeps = sum(records["A", s]["hard"] > 0 and
                10 * sum(records["D", w]["hard"] for w in others) >= 9 * len(others) * records["A", s]["hard"]
                for s, others in same.items())
    check(a["sums"]["hard"] > 0 and a["sums"]["total"] > 0, "Контроль должен быть положительным")
    def ratio(key):
        return x["sums"][key] / a["sums"][key]
    duration = dual_cost(picks, training)
    screen = mean(probe[i] + probe[j] for i, j, w in picks)
    costs = None
    if wall is not None:
        costs = dual_cost(picks, wall)
        costs["withScreen"] = (costs["dualMs"] + screen) / costs["singleMs"]
        paired = [(wall["D", i] + wall["D", j] + probe[i] + probe[j]) / wall["A", i] for i, j, w in picks]
        costs["paired"] = dict(orders=len(paired), minRatio=min(paired), maxRatio=max(paired),
                               faster=sum(v < 1 for v in paired))
    weights = Counter(w for i, j, w in picks)
    return dict(reference=a, randomD=d, chosenD=x, winners={str(s): weights[s] // 2 for s in seeds},
                hardGainToD=x["hardMean"] - d["hardMean"], allRatio=ratio("total"), hardRatio=ratio("hard"),
                latePP=(x["lateRate"] - a["lateRate"]) * 100, activePP=(x["activeRate"] - a["activeRate"]) * 100,
                retainedFirst=keeps, training=duration, meanProbeMs=screen, wall=costs,
                ties=sum(scores[s] == scores[t] for s, t, w in picks) // 2)


def study(n, docs=DOCS):
    check(n in (25, 26, 27, 28), "Нет одинаковой серии коротких показов")
    folder = docs / f"review-{n:03}"
    task = read_task(n, docs)
    cfg = read_json(folder / "registration.json")
    _read_probes(folder, cfg, read_json(folder / "Обучение.json"))
    seeds = task["seeds"]
    labels = {g: task["profiles"][g]["label"] for g in ("A", "D")}
    rows = read_cases(folder / "Заезды.csv", cfg)
    training = {(g, s): v for g in ("A", "D") for s, v in zip(seeds, task["profiles"][g]["trainMs"], strict=True)}
    records = {(g, s): brief([r for r in rows if r["arm"] == labels[g] + "/normalized:1.8" and r["trainSeed"] == s])
               for g in ("A", "D") for s in seeds}
    wall = None
    if n <= 26:
        archive = read_json(folder / "Короткий отбор.json")
        screenings = {k: v["500"] for k, v in archive["packets"].items()}
        captured = cfg["probeDecisions"]["scores"]["500"]
    else:
        screenings = read_json(folder / "stages/81920/screen/selection.json")
        captured = cfg["stageScreens"]["81920"]["scores"]
        direct = folder / "direct/stages/81920/report.json"
        check(digest(direct) == cfg["directResult"]["stageReport"], "Не совпала сводка непрерывных запусков")
        direct_rows = read_json(direct)["models"]
        wall = {(g, s): direct_rows[f"{labels[g]}-seed{s}"]["wallMs"] for g, s in training}
    times, scores = {}, {}
    for s in seeds:
        name = f"{labels['D']}-seed{s}"
        packet = screenings[name]
        cases = packet["cases"]
        expected = {(m, start) for f, m in cfg["probe"]["maps"] for start in cfg["probe"]["starts"]}
        check(len(cases) == len(expected) == 24 and {(r["mapSeed"], r["start"]) for r in cases} == expected
              and all(r["checkpointSha256"] == cfg["weights"][name + ".gz"] and r["horizon"] == 500 for r in cases),
              "Нарушена выборка отбора")
        times[s] = packet["wallMs"]
        scores[s] = sum(r["captures"] for r in cases)
        check(scores[s] == captured[name] and times[s] > 0, "Не совпала проверка " + name)
    return dict(round=n, **evaluate(seeds, records, scores, training, times, wall))


def calculate(through=28):
    check(through in (26, 28), "Требуется полная пара проверок")
    return [study(n) for n in range(25, through + 1)]


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--through", choices=(26, 28), type=int, default=28)
    args = cli.parse_args()
    print(json.dumps(calculate(args.through), ensure_ascii=False, indent=2, allow_nan=False))
