"""Сверка переданных прогнозов с историческими входами и исходными критериями."""
import argparse

from protocol_memory import registered_sections, verify_memory
from scientist_review import digest, read_json
from transfer_round import check, SERIES, DOCS


def raw_input(series, n):
    folder = series / f"round-{n:03}"
    reg = folder / ("codex-request" if n < 11 else "registration")
    if n < 11:
        path = reg / "request.json"
        request = read_json(path)
        history = "\n".join(str(v) for k, v in request.items() if k.lower() in ("history", "situation"))
        memo = (folder / "history.txt").read_text(encoding="utf-8-sig")
        check(memo.strip() in history.replace("\r\n", "\n"), "Пропуск истории в раннем запросе")
        return history, path, read_json(reg / "response.json")["hypothesis"], None, "early"
    memo = (reg / "next-context.md").read_bytes()
    registration = read_json(reg / "registration.json")
    if n == 11:
        path = reg / "request.txt"
        receipt = read_json(reg / "cli-receipt.json")
        check(receipt["exit_code"] == 0 and digest(path) == receipt["request_sha256"]
              and registration["request_sha256"] == digest(path) and path.read_bytes().count(memo) == 1,
              "Не подтверждён запрос 011")
        result = read_json(reg / "response.json")
        return path.read_text(encoding="utf-8-sig"), path, result["forecast"], result["support_criterion"], "cli"
    path = reg / "request.md"
    check(path.read_bytes() == memo + b"\n" + (reg / "protocol.md").read_bytes() and
          all(digest(reg / file) == registration["files"][file]
              for file in ("next-context.md", "protocol.md", "request.md")), "Не подтверждён вход передачи")
    forecast, decision = registered_sections((reg / "protocol.md").read_text(encoding="utf-8"),
                                              read_json(folder / "status.json"), n)
    return memo.decode("utf-8"), path, forecast, decision, "registered"


def memory_coverage(through, series=SERIES):
    history = read_json(DOCS / "research-evidence.json")["rounds"]
    check([r["number"] for r in history[:through]] == list(range(1, through + 1)), "Разрыв научного журнала")
    result, forecasts, decisions = [], {}, {}
    for n in range(1, through + 1):
        memo, path, forecast, criterion, kind = raw_input(series, n)
        record = history[n - 1]
        check(digest(path) == record["request_sha256"] and record["forecast"] == forecast
              and record.get("support_criterion") == criterion, f"Первичный текст {n:03} отличается от сводки")
        if n >= 18:
            verify_memory(series, memo.encode("utf-8"), history[:n-1], n)
        present = [k for k, s in forecasts.items() if s in memo]
        lead = [k for k, s in decisions.items() if s.split("\n\n")[0] in memo]
        full = [k for k, s in decisions.items() if s in memo]
        result.append(dict(number=n, input=kind, source=path.relative_to(series).as_posix(), sha256=digest(path),
                           forecasts=len(forecasts), present=present, decisions=len(decisions),
                           firstParagraph=lead, fullSection=full))
        forecasts[n] = forecast
        if criterion:
            decisions[n] = criterion
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("through", type=int)
    args = parser.parse_args()
    for r in memory_coverage(args.through):
        print(f"{r['number']:03} {r['input']} прогнозов {len(r['present'])}/{r['forecasts']}, "
              f"первых абзацев решений {len(r['firstParagraph'])}/{r['decisions']}, "
              f"разделов целиком {len(r['fullSection'])}/{r['decisions']}")
