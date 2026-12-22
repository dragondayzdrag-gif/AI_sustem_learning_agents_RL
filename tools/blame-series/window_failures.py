"""Разбор пауз в архиве. Признаки только из начальной половины заезда."""
import argparse
import json
from collections import defaultdict

from audit_transfer import read_cases
from transfer_round import check, DOCS, read_json


def longest_pause(windows):
    longest = current = 0
    for v in windows:
        current = current + 1 if v == 0 else 0
        longest = max(longest, current)
    return longest


def summarize(rows):
    check(len(rows) > 0 and all(len(r["bins"]) == 40 for r in rows), "Нужны полные заезды")
    points = [(longest_pause(r["bins"][:20]), r["tailCaptures"] < 2) for r in rows]
    failed = [r for r in rows if r["tailCaptures"] < 2]
    def risk(k):
        n = sum(p >= k for p, _ in points)
        fail = sum(y and p >= k for p, y in points)
        return dict(n=n, failed=fail, risk=fail / n if n else None,
                    remainingRisk=(len(failed) - fail) / (len(rows) - n) if n < len(rows) else None,
                    recall=fail / len(failed) if failed else None)
    return dict(n=len(rows), failed=len(failed), empty=sum(not r["tailCaptures"] for r in rows),
                earlySuccess=sum(sum(r["bins"][:2]) > 0 for r in failed),
                stationary32=sum(r["maxStationaryRun"] >= 32 for r in failed),
                stationary500=sum(r["maxStationaryRun"] >= 500 for r in failed),
                byPause={str(500 * k): risk(k) for k in (1, 2, 4, 8)})


def analyze(through):
    pools = defaultdict(list)
    by_round = {}
    for n in range(16, through + 1):
        folder = DOCS / f"review-{n:03}"
        cases = read_cases(folder / "Заезды.csv", read_json(folder / "registration.json"))
        normalized = [r for r in cases if r["arm"].endswith("/normalized:1.8") and r["family"]]
        check(normalized, "Нет основного режима")
        by_round[n] = summarize(normalized)
        for r in normalized:
            pools["all"].append(r)
            pools["family" + str(r["family"])].append(r)
        pools["greedy"].extend(r for r in cases if r["arm"].endswith("/greedy") and r["family"])
    return dict(byRound=by_round, pools={k: summarize(v) for k, v in pools.items() if v})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--through", default=24, type=int)
    args = parser.parse_args()
    print(json.dumps(analyze(args.through), ensure_ascii=False, indent=2))
