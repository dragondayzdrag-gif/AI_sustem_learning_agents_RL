"""Повторно проверить ранние кампании и все рубежи обучения 011 без записи в исходные БД."""
import csv
import gzip
import hashlib
import json
import math
import sqlite3
import struct
from collections import Counter
from contextlib import closing
from itertools import product

from scientist_review import digest, read_json
from transfer_round import SERIES, check


def database(folder, baseline):
    path = folder / baseline["db_file"]
    check(path.is_file() and all(not p.exists() or p.stat().st_size == 0
          for p in (path.with_name(path.name + s) for s in ("-wal", "-journal"))), "Есть активный журнал")
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        check(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)], str(folder))
        db.row_factory = sqlite3.Row
        weights = {}
        for key, run, sha, payload in db.execute("SELECT id,run_id,sha256,payload FROM checkpoints"):
            check(hashlib.sha256(payload).hexdigest() == sha.lower(), "Не совпали веса")
            weights[key] = dict(run=run, sha256=sha.lower(), bytes=len(payload))
        check(weights == baseline["checkpoints"], "Изменились веса с прошлого разбора")
        for field, query in (
            ("sessions", "SELECT id,status,reason,agent_calls,paper_queries,papers_found,code_version "
                         "FROM blame_sessions ORDER BY started_utc"),
            ("ideas", "SELECT session_id,source,prompt_version,status,article,url,program,hypothesis "
                      "FROM blame_ideas ORDER BY session_id,ordinal"),
            ("papers", "SELECT session_id,paper_id,title,origin FROM blame_papers ORDER BY session_id,paper_id"),
            ("training", "SELECT arm,count(*) models,sum(steps) steps,sum(updates) updates,sum(train_ms) train_ms "
                         "FROM blame_models GROUP BY arm"),
            ("short", "SELECT i.program,m.arm,sum(p.eval_count) episodes,avg(p.mean_score) score "
                      "FROM blame_models m JOIN blame_maps p USING(run_id) JOIN blame_ideas i ON i.id=m.idea_id "
                      "GROUP BY i.id,m.arm"),
        ):
            check([dict(r) for r in db.execute(query)] == baseline[field], f"{field} расходится с 010")
        return [v["sha256"] for v in weights.values()]


def early(series):
    review = series / "knowledge/reviews/010"
    records = read_json(review / "research-inventory.json")["campaigns"]
    previous = {r["path"]: r for r in read_json(review / "evidence.json")["full_trajectories"]}
    checks, hashes, weights, scored, total = [], Counter(), [], Counter(), Counter()
    for item in records:
        root = series.parent / item["folder"]
        weights.extend(database(root, item))
        numbered = root.parent == series
        total["db"] += 1
        for model in item["training"]:
            total["steps"] += model["steps"]
            total["models"] += model["models"]
        out = root / "evaluation/results"
        table = out / "all-cases.csv"
        if not table.is_file():
            check(not numbered, "Утерян протокол")
            continue
        with table.open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream))
        grouped = Counter((r["label"], r["phase"]) for r in rows)
        amount, local = 0, Counter()
        for (label, phase), size in grouped.items():
            source = out / f"{label}-{phase}-trajectory.csv.gz"
            h = hashlib.sha256()
            count = -1
            with gzip.open(source, "rb") as stream:
                while chunk := stream.read(1024 * 1024):
                    h.update(chunk)
                    count += chunk.count(b"\n")
            check(count == size * 20000, f"Длина траектории {source}")
            amount += count
            if numbered:
                name = source.relative_to(series).as_posix()
                expected = previous.pop(name)
                check(h.hexdigest() == expected["raw_sha256"] and count == expected["rows"],
                      "Содержимое траекторий расходится с 010")
                hashes[h.hexdigest()] += 1
                with gzip.open(out / f"{label}-{phase}-periods.csv.gz", "rt", encoding="utf-8-sig") as file:
                    for period in csv.DictReader(file):
                        local[period["end_reason"]] += 1
        if numbered:
            check(dict(local) == item["long"]["period_end_reasons"], "Изменились события выхода")
            for r in rows:
                if r["label"] == "old145" or r["phase"] != "holdout":
                    continue
                scored["cases"] += 1
                for field in ("total_captures", "captures_after_128", "captures_15001_20000",
                              "stationary_steps", "blocked_wall_steps", "blocked_boundary_steps"):
                    scored[field] += int(r[field])
                p = int(r["period_at_end"])
                scored["p1" if p == 1 else "p2to16" if 2 <= p <= 16 else "other"] += 1
        checks.append(dict(folder=root.name, cases=len(rows), files=len(grouped), records=amount))
    check(not previous, "Не учтены траектории")
    return dict(training=total, checkpoints=len(weights), distinctCheckpointPayloads=len(set(weights)),
                coverage=checks, numberedDistinctTrajectories=len(hashes), holdout=scored)


def original_transitions(series):
    """Независимо разобрать логи 008–010 и связать их с итогами эпизодов в архивной БД."""
    counts = Counter()
    layout = struct.Struct("<iiiifiBBfff152s152s")
    methods = {"dqn": 0, "ppo": 1, "a2c": 2, "baseline": 1, "candidate": 1}
    for n in (8, 9, 10):
        folder = series / f"round-{n:03}"
        dbfile = folder / "campaign.db"
        with closing(sqlite3.connect(dbfile.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            db.execute("PRAGMA query_only=ON")
            for model in read_json(folder / "checkpoints.json"):
                path = (folder / model["original_path"] / "training-transitions.bin.gz").resolve()
                check(path.is_relative_to(folder.resolve()) and digest(path) == model["training_log_sha256"],
                      "Неверная ссылка или хеш журнала переходов")
                content = gzip.decompress(path.read_bytes())
                raw = memoryview(content)
                seed, arm = model["seed"], model["arm"]
                check(struct.unpack_from("<8s5i", raw) == (b"TANKTR01", 1, 38, 32768, seed, methods[arm])
                      and len(raw) == 28 + 32768 * layout.size, "Ошибочный заголовок переходов")
                episodes = db.execute("SELECT sequence,length,score,return_value FROM episodes "
                                      "WHERE run_id=? ORDER BY sequence", (model["run_id"],)).fetchall()
                check(len(episodes) == 256, "Неполный список эпизодов")
                last = None
                score = reward = 0
                for index, row in enumerate(layout.iter_unpack(raw[28:])):
                    step, ep, inside, act, rew, points, term, trunc, prob, value, eps, obs, nxt = row
                    check((step, ep, inside) == (index + 1, index // 128 + 1, index % 128 + 1)
                          and 0 <= act < 4 and math.isfinite(rew) and points >= 0 and not term
                          and trunc == (inside == 128) and (inside == 1 or last == obs), "Нарушена цепочка переходов")
                    if arm == "dqn":
                        check(math.isnan(prob) and math.isnan(value) and 0 <= eps <= 1, "Неверная политика DQN")
                    else:
                        check(0 < prob <= 1 and math.isfinite(value) and math.isnan(eps), "Неверная политика AC")
                    last = nxt
                    score += points
                    reward += rew
                    if trunc:
                        stored = episodes[ep-1]
                        check(stored[:3] == (ep, 128, score) and abs(stored[3] - reward) < .001,
                              "Переходы расходятся с итогом эпизода")
                        score = reward = 0
                counts[n] += 32768
    check(sum(counts.values()) == 1376256, "Неполные журналы переходов")
    return counts


def overnight(series):
    root = series / "round-011"
    previous, seen, totals = {}, set(), Counter()
    for folder in sorted((root / "rungs").iterdir()):
        if not folder.is_dir() or not (folder / "complete.json").is_file():
            continue
        marker = read_json(folder / "complete.json")
        totals["rungs"] += 1
        for n, seed in product((3, 12), range(141, 147)):
            name = f"n{n}-seed{seed}"
            results = read_json(folder / (name + ".stats.json"))
            sha = digest(folder / (name + ".gz"))
            check(results["end_step"] == marker["step"] and results["checkpoint_sha256"] == sha
                  and results["input_checkpoint_sha256"] == previous.get(name)
                  and results["seed"] == seed and results["n_step"] == n, "Разрыв цепочки весов")
            previous[name] = sha
            episodes = results["episodes"]
            goals = sum(r["score"] for r in episodes)
            check(goals == results["completed_episode_captures"] and len(episodes) == results["episode_count"]
                  and all(r["length"] == 1024 for r in episodes), "Итоги обучения не сходятся")
            totals["checkpoints"] += 1
            totals[f"episodes_n{n}"] += len(episodes)
            totals[f"captures_n{n}"] += goals
            totals["steps"] += results["environment_steps"]
            validation = read_json(folder / (name + ".validation.json"))
            check(len(validation) == 4 and all(r["checkpointSha256"] == sha for r in validation),
                  "Валидация других весов")
            for row in validation:
                check(row["captures"] == len(row["captureSteps"]) and row["tailCaptures"] == sum(
                      step > row["horizon"] - row["tailWindow"] for step in row["captureSteps"]), "Неверный хвост")
                totals["validation"] += 1
                totals["validationLateCaptures"] += row["tailCaptures"]
    for folder in ("results", "selected-comparison", "preview-0816"):
        for path in (root / folder).glob("*.json"):
            rows = read_json(path)
            if not isinstance(rows, list) or not rows or "captureSteps" not in rows[0]:
                continue
            for r in rows:
                if not r.get("traceFile"):
                    totals["missingTrace"] += 1
                    continue
                data = gzip.decompress((path.parent / r["traceFile"]).read_bytes())
                check(hashlib.sha256(data).hexdigest() == r["traceSha256"] and len(data) == r["horizon"] * 24,
                      "Не подтверждена трасса 011")
                score, steps = 0, []
                for i, (step, value) in enumerate(struct.iter_unpack("<i16xi", data), 1):
                    check(i == step and score <= value <= score + 3, "Неверное событие")
                    steps.extend([step] * (value - score))
                    score = value
                check(score == r["captures"] and steps == r["captureSteps"], "Моменты захватов не совпадают")
                seen.add(r["traceSha256"])
                totals["traces"] += 1
                if folder == "results" and path.stem.endswith("-holdout"):
                    key = path.stem.split("-")[0]
                    totals[key + "_holdout"] += 1
                    totals[key + "_captures"] += score
                    totals[key + "_after128"] += sum(step > 128 for step in steps)
                    totals[key + "_last5000"] += sum(step > 15000 for step in steps)
    totals["distinctTraces"] = len(seen)
    check(totals["checkpoints"] == 552 and totals["traces"] == 156, "Неполный архив 011")
    # Отдельная проверка архивной сети 004 не входит в число показов сетей 011.
    replay = root / "verification/round004-seed145"
    case, = read_json(replay / "result.json")
    trace = gzip.decompress((replay / case["traceFile"]).read_bytes())
    check(digest(replay / "checkpoint.gz") == case["checkpointSha256"]
          and hashlib.sha256(trace).hexdigest() == case["traceSha256"], "Неверная запись воспроизведения 004")
    steps = list(struct.iter_unpack("<iffiii", trace))
    captures = [r[0] for i, r in enumerate(steps) if r[-1] > (steps[i-1][-1] if i else 0)]
    tail = [r[1:3] for r in steps[158:]]
    check(len(steps) == 20000 and all(r[0] == i for i, r in enumerate(steps, 1))
          and captures == case["captureSteps"] and captures[-1] == 137 and len(set(tail)) == 4
          and tail[4:] == tail[:-4] and steps[157][1:3] != tail[3], "Период 004 не совпал")
    totals["separate004PeriodSteps"] = len(tail)
    return totals


if __name__ == "__main__":
    print(json.dumps(dict(early=early(SERIES), transitions=original_transitions(SERIES),
                          overnight=overnight(SERIES)), ensure_ascii=False, indent=2))
