"""Независимая сверка explorationRouting для стандартного профиля 035–036."""

import base64
import binascii
from functools import lru_cache
from hashlib import sha256
import struct


_STEPS = 81_920
_BEGIN, _END = 16_384, 49_152
_EPISODE = 1024
_RESERVE = 32
_UPDATES = (_STEPS - 1028) // 4 + 1
_MASK64 = (1 << 64) - 1
_FLOAT = struct.Struct("<f")
_PAUSES = struct.Struct("<4H")
_FIELDS = {"mode", "randomCount", "randomByAction", "windowRandomCount", "opportunities",
           "swaps", "maskSha256", "appliedSha256", "pauseHistory"}


def _require(condition, field):
    if not condition:
        raise ValueError(f"Неверные данные разведки в {field}")


def _f32(value):
    return _FLOAT.unpack(_FLOAT.pack(value))[0]


def _advance(state):
    state ^= state >> 12
    state ^= (state << 25) & _MASK64
    return state ^ (state >> 27)


def _uint(state):
    return ((state * 2685821657736338717) & _MASK64) >> 32


@lru_cache(maxsize=32)
def _mask(sampling_seed):
    """Маска до перестановок. Кэш содержит только неизменяемые байты."""
    state = (sampling_seed & 0xFFFFFFFF) + 0x9E3779B97F4A7C15
    commands = bytearray(_STEPS)
    span = _f32(_f32(0.05) - 1.0)
    for step in range(_STEPS):
        # Деление на степень двойки точно. Умножение и сложение округляются отдельно.
        epsilon = _f32(1.0 + _f32(min(1.0, step / 65_536) * span))
        state = _advance(state)
        if (_uint(state) + 0.5) / (1 << 32) < epsilon:
            state = _advance(state)
            commands[step] = 1 + (_uint(state) >> 30)  # 1 + RandomSource.Next(4)
        # Резерв расходуется и до прогрева. Умножение xorshift64* на состояние не влияет.
        for _ in range(_RESERVE):
            state = _advance(state)
    return bytes(commands)


def _history(encoded):
    size = 2 * (_END - _BEGIN)
    _require(type(encoded) is str and len(encoded) == 4 * ((size + 2) // 3) and encoded.isascii(),
             "pauseHistory")
    try:
        raw = base64.b64decode(encoded, validate=True)
    except binascii.Error as error:
        raise ValueError("Повреждён base64 в pauseHistory") from error
    _require(len(raw) == size and base64.b64encode(raw).decode("ascii") == encoded, "pauseHistory")
    return _PAUSES.iter_unpack(raw)


def _pair(commands, pauses, first):
    # min и max сохраняют первого среди равных в заданном круговом порядке.
    order = [(first + j) % 4 for j in range(4)]
    donors = (i for i in order if commands[i] and pauses[i] < 128)
    receivers = (i for i in order if not commands[i] and pauses[i] >= 128)
    donor = min(donors, key=pauses.__getitem__, default=None)
    receiver = max(receivers, key=pauses.__getitem__, default=None)
    return donor, receiver


def _replay(mask, history, mode, summary):
    applied = bytearray(mask)
    opportunities = resets = 0
    observed_successes = set()
    previous = (0,) * 4
    for block, pauses in enumerate(history):
        start = _BEGIN + block * 4
        episode, local = divmod(start // 4, _EPISODE)
        for env, pause in enumerate(pauses):
            # До первого действия все таймеры обязаны быть нулевыми.
            _require(pause <= local and pause in (0, previous[env] + 1),
                     f"pauseHistory, шаг {start}, среда {env}")
            if local and pause == 0:
                resets += 1
                observed_successes.add((episode, env))
        previous = pauses
        donor, receiver = _pair(mask[start:start + 4], pauses, (start // 4) % 4)
        if donor is not None and receiver is not None:
            opportunities += 1
            if mode == "pause128":
                applied[start + receiver], applied[start + donor] = applied[start + donor], 0

    # Последнее действие каждого эпизода и захваты вне окна в истории не видны.
    successes, captures = summary.get("successfulEpisodes"), summary.get("completedEpisodeCaptures")
    _require(type(successes) is int and len(observed_successes) <= successes <= _STEPS // _EPISODE,
             "successfulEpisodes")
    extra = successes - len(observed_successes)
    outside = min(extra, (_STEPS - (_END - _BEGIN)) // _EPISODE)
    # Не более трёх целей за ход. Вне окна виден только итог, в окне неизвестен последний ход.
    possible_steps = resets + (successes - outside) + outside * _EPISODE
    _require(type(captures) is int and resets + extra <= captures <= 3 * possible_steps,
             "completedEpisodeCaptures")
    return opportunities, sha256(applied).hexdigest()


def verify_routing(summary: dict, sampling_seed: int, mode: str) -> dict:
    """Сверяет стандартную сводку и возвращает пересчитанные поля без pauseHistory.

    Проверяется допустимость истории пауз. Для доказательства фактических захватов
    необходимы сами траектории, которых в сводке нет. При расхождении — ValueError.
    """
    _require(type(summary) is dict, "summary")
    _require(type(sampling_seed) is int and -(1 << 31) <= sampling_seed < 1 << 31, "sampling_seed")
    _require(type(mode) is str and mode in ("monitor", "pause128"), "mode")
    for key, expected in {
        "schemaVersion": 1, "initialSteps": 0, "steps": _STEPS, "nStep": 3,
        "samplingSeed": sampling_seed, "replayDrawsPerStep": _RESERVE,
        "extraReplayDraws": (_STEPS - _UPDATES) * _RESERVE,
        "totalUpdates": _UPDATES, "updates": _UPDATES,
        "totalEpisodes": _STEPS // _EPISODE, "episodeCount": _STEPS // _EPISODE,
    }.items():
        _require(type(summary.get(key)) is int and summary[key] == expected, key)
    _require(summary.get("inputCheckpointSha256", "") is None, "inputCheckpointSha256")
    _require(not {"inputEncoding", "batchPlan", "batchSwitchStep", "batchExamples"}.intersection(summary),
             "профиле обучения")
    epsilon = summary.get("epsilon")
    _require(type(epsilon) is float and 0 < epsilon < 1 and
             _f32(epsilon) == _f32(1.0 + _f32(_f32(0.05) - 1.0)), "epsilon")

    record = summary.get("explorationRouting")
    _require(type(record) is dict and record.keys() == _FIELDS, "explorationRouting")
    _require(type(record["mode"]) is str and record["mode"] == mode, "mode")
    for key in ("randomCount", "windowRandomCount", "opportunities", "swaps"):
        _require(type(record[key]) is int, key)
    by_action = record["randomByAction"]
    _require(type(by_action) is list and len(by_action) == 4 and all(type(n) is int for n in by_action),
             "randomByAction")
    history = _history(record["pauseHistory"])
    mask = _mask(sampling_seed)
    counts = [mask.count(code) for code in range(1, 5)]
    opportunities, applied_sha = _replay(mask, history, mode, summary)
    result = dict(mode=mode, randomCount=sum(counts), randomByAction=counts,
                  windowRandomCount=_END - _BEGIN - mask.count(0, _BEGIN, _END),
                  opportunities=opportunities, swaps=opportunities if mode == "pause128" else 0,
                  maskSha256=sha256(mask).hexdigest(), appliedSha256=applied_sha)
    for key, expected in result.items():
        _require(type(record[key]) is type(expected) and record[key] == expected, key)
    return result
