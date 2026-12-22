"""Проверка ручной пары по открытому снимку сайта без обращения к базе лаборатории."""
import json
from pathlib import Path
from statistics import mean

from transfer_round import check, digest, read_json


def reproduce(folder):
    index = read_json(folder / "index.json")
    experiments = {e["id"]: e for e in index["experiments"]}
    runs = {r["id"]: r for r in index["runs"]}
    available = [experiments[f"E{n:03}"]["settings"] for n in range(41, 149)
                 if experiments[f"E{n:03}"]["runIds"]]
    result = dict(profiles=len(available), prioritized=sum(bool(s["PrioritizedReplay"]) for s in available),
                  replaySettings=sorted({(s["PriorityAlpha"], s["PriorityBeta"]) for s in available}),
                  checks=[], indexSha256=digest(folder / "index.json"))
    base = experiments["E112"]["settings"]
    for eid, rid, shaping in (("E112", "R114", True), ("E113", "R115", False)):
        experiment, run = experiments[eid], runs[rid]
        check(experiment["settings"] == dict(base, ApproachReward=shaping) and run["experimentId"] == eid
              and experiment["runIds"] == [rid] and run["seed"] == 42, "Пара изменилась")
        file = folder / "runs" / (rid + ".json")
        data = read_json(file)
        rows = [r for r in data["eval"] if r["step"] <= 400000]
        check(data["id"] == rid and [r["step"] for r in rows] == list(range(10000, 400001, 10000))
              and all(r["episodes"] == 5 for r in rows), "Проверки неполны")
        early = [r for r in data["train"] if r["step"] <= 80000]
        check([r["step"] for r in early] == [25000, 50000, 75000] and all(r["episodes"] == 1 for r in early),
              "Учебные эпизоды неполны")
        def goals(block):
            count = sum(r["episodes"] * r["meanScore"] for r in block)
            check(abs(count - round(count)) < 1e-4, "Средние не дают целого числа захватов")
            return round(count)
        result["checks"].append(dict(experiment=eid, run=rid, seed=run["seed"], shaping=shaping,
            evalEpisodes=sum(r["episodes"] for r in rows), goals=goals(rows),
            by100k=[goals(rows[n:n+10]) for n in range(0, 40, 10)], meanReturn=mean(r["meanReturn"] for r in rows),
            evalFirst80k=goals(rows[:8]), trainFirst80k=goals(early), eval390k=rows[38], sha256=digest(file)))
    return result


if __name__ == "__main__":
    print(json.dumps(reproduce(Path(__file__).resolve().parents[2] / "web/data"), ensure_ascii=False, indent=2))
