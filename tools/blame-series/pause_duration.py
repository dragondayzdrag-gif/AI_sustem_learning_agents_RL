"""Время за порогом 128 ходов в эпизодах 5–12. Сначала выполните audit_transfer.py."""
import argparse
import json
from statistics import mean

from exploration_routing import _history
from routing_study import interventions, receipt
from transfer_round import DOCS, check, paired_interval, read_json


def measure(row):
    """Каждый вход за порог даёт одну запись со значением 128 до конца эпизода."""
    history = _history(row["explorationRouting"]["pauseHistory"])
    observed = [v for block in history for v in block]
    check(len(observed) == 32768, "Неполная история пауз")
    starts = observed.count(128)
    long_steps = sum(v >= 128 for v in observed)
    check(0 <= starts <= long_steps and (starts > 0 or long_steps == 0), "Неверные переходы за порог")
    return dict(observed=len(observed), starts=starts, longSteps=long_steps)


def summarize(rows, cfg):
    interventions(cfg)
    seeds = cfg["trainingSeeds"]
    by_model = {r["model"]: r for r in rows}
    check(len(by_model) == len(rows) == 12 and len(seeds) == 6 and
          set(by_model) == set(cfg["routingReceipt"]), "Подмена списка сводок")
    data = {}
    for model, row in by_model.items():
        check(receipt(row) == cfg["routingReceipt"][model], "Изменена запись пауз")
        data[model] = measure(row)
    result = {}
    for group in ("A", "B"):
        samples = [data[f"{group}-seed{s}"] for s in seeds]
        totals = {k: sum(row[k] for row in samples) for k in ("observed", "starts", "longSteps")}
        result[group] = dict(**totals, share=totals["longSteps"] / totals["observed"],
                             duration=totals["longSteps"] / totals["starts"] if totals["starts"] else None,
                             samples=samples)
    delta = [(b["longSteps"] - a["longSteps"]) / a["observed"]
             for a, b in zip(result["A"]["samples"], result["B"]["samples"], strict=True)]
    return dict(groups=result, differences=delta, mean=mean(delta), interval95=paired_interval(delta),
                increased=sum(value > 0 for value in delta))


def report(number):
    check(number in (35, 36), "Нет наблюдения пауз во время обучения")
    folder = DOCS / f"review-{number:03}"
    return summarize(read_json(folder / "Обучение.json"), read_json(folder / "registration.json"))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("round", type=int, choices=[35, 36])
    args = cli.parse_args()
    print(json.dumps(report(args.round), ensure_ascii=False, indent=2, allow_nan=False))
