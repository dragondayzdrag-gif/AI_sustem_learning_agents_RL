"""Независимая сверка масок нагрева и захватов в раундах 039–040."""

from base64 import b64decode, b64encode
from binascii import Error as Base64Error
from re import fullmatch


_HORIZON, _PAUSE, _WINDOW = 20_000, 1_000, 500
_SIZE = _HORIZON // 8
_DONOR = {"donorStart", "donorTraceSha256", "donorFileSha256"}


def _require(condition, field):
    if not condition:
        raise ValueError(f"Неверные данные заезда в {field}")


def _sha(value):
    return type(value) is str and fullmatch("[0-9a-f]{64}", value) is not None and value != "0" * 64


def _int32(value):
    return type(value) is int and -(1 << 31) <= value < 1 << 31


def _decode(value, field):
    _require(type(value) is str and value.isascii() and len(value) == 4 * ((_SIZE + 2) // 3), field)
    try:
        raw = b64decode(value, validate=True)
    except Base64Error as error:
        raise ValueError(f"Повреждён base64 в {field}") from error
    _require(len(raw) == _SIZE and b64encode(raw).decode("ascii") == value, field)
    return int.from_bytes(raw, "little")


def _steps(bits):
    """Номера ходов с установленным битом. Младший бит первого байта — первый ход."""
    for index, byte in enumerate(bits.to_bytes(_SIZE, "little")):
        while byte:
            yield index * 8 + (byte & -byte).bit_length()
            byte &= byte - 1


def _identity(row, targets, yoked):
    _require(type(row) is dict and type(yoked) is bool, "row/yoked")
    _require(type(targets) is int and targets in (1, 3) and type(row.get("targetCount")) is int
             and row["targetCount"] == targets, "targetCount")
    for field in ("start", "mapSeed"):
        _require(_int32(row.get(field)), field)
    _require(type(row.get("family")) is int and -1 <= row["family"] <= 2, "family")
    _require(type(row.get("policySeed")) is int and 0 <= row["policySeed"] < 2**32, "policySeed")
    for field in ("checkpointSha256", "traceSha256", "prefixSha256"):
        _require(_sha(row.get(field)), field)
    if yoked:
        _require(_int32(row.get("donorStart")) and row["donorStart"] != row["start"], "donorStart")
        for field in ("donorTraceSha256", "donorFileSha256"):
            _require(_sha(row.get(field)), field)
    else:
        _require(_DONOR.isdisjoint(row), "полях донора у adaptive")
    # Полная строка CLI дополнительно содержит параметры, отсутствующие в сокращённом CSV.
    if "basePolicySeed" in row:
        _require(_int32(row["basePolicySeed"]) and
                 (row["basePolicySeed"] + row["start"]) % 2**32 == row["policySeed"], "basePolicySeed")
    for key, value in dict(horizon=_HORIZON, patience=_PAUSE, tailWindow=5000, temperature=1.8,
                           hotTemperature=6, policy="yoked" if yoked else "adaptive", epsilon=None).items():
        if key in row:
            _require(row[key] == value and (type(row[key]) is type(value)
                     or key == "hotTemperature" and type(row[key]) is float), key)


def _multiples(pairs, captures, targets):
    _require(type(pairs) is list and len(pairs) <= _HORIZON, "multiCaptures")
    counts = {}
    previous = 0
    for pair in pairs:
        _require(type(pair) is list and len(pair) == 2 and all(type(n) is int for n in pair),
                 "multiCaptures")
        step, count = pair
        _require(previous < step <= _HORIZON and 2 <= count <= targets
                 and captures & (1 << (step - 1)), "multiCaptures")
        counts[step] = count
        previous = step
    return counts


def check_mask(row, targets, yoked: bool):
    """Проверить типизированную строку CSV. У yoked расписание связывается с донором отдельно."""
    _identity(row, targets, yoked)
    hot = _decode(row.get("hotMask"), "hotMask")
    captures = _decode(row.get("captureMask"), "captureMask")
    counts = _multiples(row.get("multiCaptures"), captures, targets)
    bins = [0] * (_HORIZON // _WINDOW)
    first = hot_captures = 0
    hits = list(_steps(captures))
    for step in hits:
        number = counts.get(step, 1)
        bins[(step - 1) // _WINDOW] += number
        if step <= 128:
            first += number
        if hot & (1 << (step - 1)):
            hot_captures += number

    # Пауза до захвата на правой границе. Этот захват ещё выполняется при высокой
    # температуре. Последняя фиктивная граница позволяет учесть паузу на самом финише.
    pause = recovery = own_heat = 0
    for left, right in zip([0, *hits], [*hits, _HORIZON + 1]):
        threshold = left + _PAUSE
        if right > threshold:
            if not pause:
                pause = threshold
                recovery = right if right <= _HORIZON else 0
            own_heat |= (1 << min(right, _HORIZON)) - (1 << threshold)

    starts = hot & ~(hot << 1)
    if yoked:
        # Между сериями у донора обязательно есть хотя бы 1000 холодных ходов.
        ends = hot & ~(hot >> 1)
        previous = 0
        for start, end in zip(_steps(starts), _steps(ends)):
            _require(start - previous > _PAUSE, "hotMask донора")
            previous = end
    else:
        _require(hot == own_heat, "hotMask adaptive")

    _require(type(row.get("bins")) is list and row["bins"] == bins
             and all(type(n) is int for n in row["bins"]), "bins")
    total = sum(bins)
    for field, expected in dict(actionRepeat=1, recoveryPause=_PAUSE, pauseStep=pause, recoveryStep=recovery,
                                captures=total, first128=first, after128=total - first, tailCaptures=sum(bins[-10:]),
                                hotSteps=hot.bit_count(), hotSwitches=starts.bit_count(), hotCaptures=hot_captures).items():
        _require(type(row.get(field)) is int and row[field] == expected, field)
    _require((row["traceSha256"] == row["prefixSha256"]) == (pause in (0, _HORIZON)), "prefixSha256")


def check_donor(receiver, donor, starts, source_sha256):
    """Связать две уже проверенные строки с порядком стартов и SHA исходного adaptive.json."""
    _require(type(starts) in (tuple, list) and len(starts) == 3 and all(_int32(s) for s in starts)
             and len(set(starts)) == 3, "starts")
    _require(type(receiver) is dict and type(donor) is dict, "receiver/donor")
    targets = donor.get("targetCount")
    _identity(receiver, targets, True)
    _identity(donor, targets, False)
    _require(receiver["start"] in starts and donor["start"] == receiver["donorStart"]
             == starts[(starts.index(receiver["start"]) + 1) % 3], "donorStart")
    _require(_sha(source_sha256) and receiver["donorFileSha256"] == source_sha256, "donorFileSha256")
    _require(receiver["donorTraceSha256"] == donor["traceSha256"], "donorTraceSha256")
    _require((receiver["policySeed"] - receiver["start"]) % 2**32
             == (donor["policySeed"] - donor["start"]) % 2**32, "policySeed")

    same = ["checkpointSha256", "family", "mapSeed", "hotMask", "hotSteps", "hotSwitches"]
    same += [key for key in ("trainSeed", "checkpointStep", "inputEncoding") if key in receiver or key in donor]
    # Разные старты не обязаны давать разные траектории. Для одной трассы все
    # сведения о захватах и восстановлении обязаны совпасть, включая случай без нагрева.
    if receiver["traceSha256"] == donor["traceSha256"]:
        same += ["captureMask", "multiCaptures", "hotCaptures", "bins", "pauseStep", "recoveryStep", "prefixSha256"]
    for field in same:
        _require(field in receiver and field in donor and type(receiver[field]) is type(donor[field])
                 and receiver[field] == donor[field], field)
