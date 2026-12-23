"""Ориентир для A по завершённым парам той же плотности целей.

python -B tools/blame-series/control_forecast.py --through 26
Ошибка — факт минус прогноз. Счёт дан за заезд, поздние успехи — из 144.
Погрешность описана по старым последовательным прогнозам, интервалы не строятся.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
from statistics import mean
import sys

from audit_transfer import read_cases
from forecast_binding import bind_forecasts
from forecast_errors import POINTS
from protocol_memory import registered_sections
from scientist_review import digest, read_json
from transfer_round import DOCS, check, evaluation_targets


PAIRS = ((19, 20), (23, 24), (25, 26), (27, 28), (31, 32), (33, 34), (35, 36))
TASKS = ("three", "one")
ARM = "A/normalized:1.8"
# SHA-256 исходного round-011/profiles/n3-seed141.json с NStep=3, GradientSteps=1, TargetCount=3.
BASE = "cd638f361976554ccb2329c26b2127ef5b8f281beb13428d3639a30f85017249"


def _registered(n, text, cfg):
    """В 027–028 прогнозы расписаний отбора не относятся к исходной шестёрке A."""
    entries = bind_forecasts(n, text, cfg, POINTS.get(n))
    control = [(score, late) for arm, score, late in entries if arm in ("A", ARM)]
    if n in (19, 20):
        prefix = r"На сложных картах при постоянной T = 1,8 ожидаю средний счёт A (\d+), B "
        end = r"Ожидаю соответственно (\d+), " if n == 19 else r"Прогноз поздних успехов A (\d+), B "
        check(len(control) == 1 and re.findall(prefix, text) == [str(control[0][0])]
              and re.findall(end, text) == [str(control[0][1])], "Изменена привязка прогноза A")
    check(len(control) <= 1, "Неоднозначный прогноз контроля")
    return dict(mean=control[0][0], late=control[0][1]) if control else None


def _conditions(n, cfg):
    targets = 3 if n % 2 else 1
    monitor = n in (35, 36)
    if monitor:
        check(cfg.get("explorationModes") == {"A": "monitor", "B": "pause128"},
              "Контролю разрешено только наблюдение")
    else:
        check("explorationModes" not in cfg, "Неожиданный режим исследования")
    expected = dict(EpsilonDecaySteps=65536, WarmupSteps=1028, TrainEvery=4,
                    TargetUpdateInterval=250, TargetCount=targets)
    check(cfg["round"] == n and cfg["format"] == "transfer-v1" and cfg["baseProfile"] == BASE
          and not {"sourceRound", "sourceGroups", "sourceRegistrations", "sourceRegistration"}.intersection(cfg)
          and cfg["steps"] == 81920 and cfg["horizon"] == 20000 and cfg["replayDrawsPerStep"] == 32
          and {"TargetCount": 3, **cfg["defaults"]} == expected and evaluation_targets(cfg) == targets
          and {"Notes": "", **cfg["profiles"]["A"]} == dict(HiddenLayers=[64, 64], BatchSize=32,
                Notes="blame-routing-v1:monitor" if monitor else "")
          and not cfg.get("inputEncodings", {}).get("A") and "A" not in cfg.get("batchPlans", {})
          and cfg["groups"].count("A") == 1 and cfg["modes"].count("normalized:1.8") == 1
          and len(set(cfg["trainingSeeds"])) == len(cfg["trainingSeeds"]) == 6
          and len(cfg["samplingSeeds"]) == len(set(cfg["samplingSeeds"].values())) == 6
          and len(set(cfg["starts"])) == len(cfg["starts"]) == 3 and ("stages" in cfg) == (n in (27, 28)),
          f"{n:03} — не сопоставимый с контролем профиль или повторное использование обучения")


def _geometry(cfg, layout):
    """Пересобрать первые четыре допустимые карты каждого семейства по архиву проверок."""
    count = evaluation_targets(cfg)
    pool = [[i // 24, layout["first"] + i] for i in range(72)]
    rows = layout["results"]
    rejected = {x["mapSeed"] for x in rows if x["unreachable"]}
    selected = [m for f in range(3) for m in [p for p in pool if p[0] == f and p[1] not in rejected][:4]]
    check(layout["pool"] == 24 and layout["perFamily"] == 4 and layout.get("targetCount", 3) == count
          and layout["starts"] == cfg["starts"] and layout["rejected"] == sorted(rejected)
          and [(x["family"], x["mapSeed"], x["start"], x["initial"]) for x in rows]
          == [(f, m, s, count) for f, m in pool for s in cfg["starts"]]
          and len(selected) == 12 and selected == layout["selected"] == cfg["maps"],
          "Не воспроизвёлся отбор карт")


def _training(cfg, folder):
    training = read_json(folder / "Обучение.json")
    if cfg["round"] in (35, 36):
        from replay_routing import audit_replay
        from routing_study import interventions, receipt
        interventions(cfg)
        check(all(cfg["routingReceipt"][r["model"]] == receipt(r) for r in training),
              "Изменена запись случайных действий")
        # Сохранённое состояние контроля 1341 сравнили с повторным запуском без наблюдателя.
        replay = folder / "Повтор обучения.json"
        check(digest(replay) == read_json(folder / "status.json")["trainingReplay"],
              "Нет подтверждения эквивалентности обычному обучению")
        audit_replay(read_json(replay), cfg, training)
    if "stages" in cfg:
        from stage_selection import validate_direct
        from stage_training import check_public_training, validate_stages
        check_public_training(cfg, validate_stages(cfg, folder, local=False), training)
        validate_direct(cfg, folder, local=False)  # Повторный запуск тех же весов не добавляет наблюдений.
    rows = [r for r in training if r["model"].startswith("A-seed")]
    check(len(rows) == 6 and {r["seed"] for r in rows} == set(cfg["trainingSeeds"]), "Не шесть обучений A")
    for r in rows:
        m = f"A-seed{r['seed']}"
        check(m == r["model"] and r["steps"] == 81920 and r["totalUpdates"] == 20224
              and r["totalEpisodes"] == 80 and r["parameterCount"] == 6981
              and r["samplingSeed"] == cfg["samplingSeeds"][str(r["seed"])]
              and r["replayDrawsPerStep"] == 32 and r["extraReplayDraws"] == 81920 * 32 - 20224 * 32
              and r["checkpointSha256"] == cfg["weights"][m + ".gz"] and r["trainMs"] == cfg["trainMs"][m] > 0
              and all(re.fullmatch("[0-9a-f]{64}", r[k]) and r[k] != "0" * 64
                      for k in ("checkpointSha256", "weightsSha256")), "Нарушена привязка обучения A")
    return {k: [r[k] for r in rows] for k in ("checkpointSha256", "weightsSha256")}


def read_control(n, docs=DOCS):
    check(n in {v for pair in PAIRS for v in pair}, "Раунд не входит в список независимых обучений")
    folder = Path(docs) / f"review-{n:03}"
    status = read_json(folder / "status.json")
    cfg = read_json(folder / "registration.json")
    design, verification = folder / "design.json", folder / "verification.json"
    csv, layout = folder / "Заезды.csv", folder / "Отбор карт.json"
    text = (folder.parent / f"round-{n:03}-preregistration.md").read_text(encoding="utf-8")
    check(status["phase"] == "completed" and digest(folder / "registration.json") == status["registration"]
          and digest(design) == cfg["designSha256"] and all(cfg[k] == v for k, v in read_json(design).items())
          and hashlib.sha256(text.encode("utf-8")).hexdigest() == cfg["files"]["protocol.md"]
          and digest(verification) == status["verification"] and digest(csv) == read_json(verification)["cases.csv"]
          and digest(layout) == cfg["mapSelection"], f"{n:03} — нарушена целостность архива")
    _conditions(n, cfg)
    _geometry(cfg, read_json(layout))
    hashes = _training(cfg, folder)
    registered = _registered(n, registered_sections(text, status, n)[0], cfg)
    hard = [r for r in read_cases(csv, cfg) if r["arm"] == ARM and r["family"] in (1, 2)]
    check(len(hard) == 144, "Для контроля нужны 6 × 8 × 3 заезда")
    actual = dict(mean=mean(r["captures"] for r in hard), late=sum(r["tailCaptures"] >= 2 for r in hard))
    return dict(number=n, actual=actual, registered=registered, seeds=sorted(cfg["trainingSeeds"]),
                sampling=[cfg["samplingSeeds"][str(s)] for s in sorted(cfg["trainingSeeds"])],
                maps=[m for f, m in cfg["maps"]], starts=cfg["starts"], **hashes)


def _validate_pair(current, previous):
    a, b = current
    check(a["seeds"] == b["seeds"] and a["sampling"] == b["sampling"], "Номера задач должны быть парными")
    for field in ("weightsSha256", "checkpointSha256", "seeds", "sampling", "maps", "starts"):
        ids = {x for r in current for x in r[field]}
        if field.endswith("Sha256"):
            check(len(ids) == 12, "Повторные веса внутри пары")
        check(ids.isdisjoint(x for r in previous for x in r[field]), "Повтор между наборами по полю " + field)


def _error(actual, forecast):
    if forecast is None:
        return None
    late = actual["late"] - forecast["late"]
    return dict(mean=actual["mean"] - forecast["mean"], late=late, latePP=100 * late / 144)


def _describe(errors):
    if not errors:
        return None
    return {field: dict(count=len(errors), mae=mean(abs(e[field]) for e in errors),
                        bias=mean(e[field] for e in errors)) for field in ("mean", "late", "latePP")}


def predict(history):
    if not history:
        return None
    check(len({r["targets"] for r in history}) == 1, "Смешаны разные плотности")
    return dict(mean=mean(r["actual"]["mean"] for r in history),
                late=mean(r["actual"]["late"] for r in history), sources=[r["number"] for r in history],
                previousErrors=_describe([r["error"] for r in history if r["error"] is not None]))


def _comparison(rows):
    matched = [r for r in rows if r["error"] is not None and r["registeredError"] is not None]
    return dict(rounds=[r["number"] for r in matched], baseline=_describe([r["error"] for r in matched]),
                registered=_describe([r["registeredError"] for r in matched]))


def report(through=26, docs=DOCS):
    check(through in {b for a, b in PAIRS}, "Допускаются только завершённые пары из списка")
    rows, seen = [], []
    histories = {t: [] for t in TASKS}
    for left, right in PAIRS:
        if right > through:
            break
        forecasts = {k: predict(v) for k, v in histories.items()}
        try:
            current = [read_control(n, docs) for n in (left, right)]
        except FileNotFoundError as e:
            raise ValueError(f"В архиве пары {left:03}–{right:03} отсутствует {e.filename}") from e
        _validate_pair(current, seen)
        seen.extend(current)
        for task, data in zip(TASKS, current, strict=True):
            actual, registered = data["actual"], data["registered"]
            row = dict(number=data["number"], targets=3 if task == "three" else 1, actual=actual,
                       forecast=forecasts[task], error=_error(actual, forecasts[task]),
                       registered=registered, registeredError=_error(actual, registered))
            histories[task].append(row)
            rows.append(row)
    return dict(through=through, arm=ARM, hardRuns=144, pairs=len(seen) // 2, rows=rows,
                nextForecasts={k: predict(v) for k, v in histories.items()}, comparison=_comparison(rows),
                byTask={k: _comparison(v) for k, v in histories.items()},
                missingRegistered=[r["number"] for r in rows if r["registered"] is None],
                missingHistory=[r["number"] for r in rows if r["forecast"] is None])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--through", type=int, choices=[b for a, b in PAIRS], default=26)
    parser.add_argument("--docs", type=Path, default=DOCS, help="Каталог docs/blame-series")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(report(args.through, args.docs), ensure_ascii=False, indent=2, allow_nan=False))
