"""Проверки масок за 20 000 ходов на синтетических последовательностях захватов."""
from base64 import b64decode, b64encode
from copy import deepcopy
from hashlib import sha256
from unittest import TestCase

from hot_masks import check_donor, check_mask


STARTS = (7, -(2**31), 2**31 - 1)
SOURCE = sha256(b"adaptive.json").hexdigest()
BAD_HASHES = (None, "", "0" * 64, "A" * 64, "g" * 64, "b" * 63, "d" * 65, "a" * 63 + "\n")


def mask(steps):
    data = bytearray(2500)
    for step in steps:
        byte, bit = divmod(step - 1, 8)
        data[byte] |= 1 << bit
    return b64encode(data).decode("ascii")


def row(hits, targets=1, start=STARTS[0], donor=None, forced=None):
    """Моделируем каждый ход. Нагрев выбирается до действия, пауза фиксируется после."""
    schedule = b64decode(donor["hotMask"]) if donor else None
    hot, bins, multiples = [], [0] * 40, []
    misses = pause = recovery = switches = hot_captures = 0
    was_hot = False
    for step in range(1, 20001):
        heating = misses >= 1000
        if schedule is not None:
            heating = bool(schedule[(step - 1) // 8] >> ((step - 1) % 8) & 1)
        if forced is not None:
            heating = step in forced
        count = hits.get(step, 0)
        if heating:
            hot.append(step)
            switches += not was_hot
            hot_captures += count
        was_hot = heating
        if count:
            misses = 0
            bins[(step - 1) // 500] += count
            if count > 1:
                multiples.append([step, count])
            if pause and not recovery:
                recovery = step
        else:
            misses += 1
            if misses == 1000 and not pause:
                pause = step

    trace = sha256(f"trace-{start}".encode()).hexdigest()
    result = dict(start=start, mapSeed=-131, family=1, policySeed=(start - 7) % 2**32,
                  targetCount=targets, checkpointSha256="a" * 64, traceSha256=trace,
                  prefixSha256=trace if pause in (0, 20000) else "b" * 64,
                  actionRepeat=1, recoveryPause=1000, pauseStep=pause, recoveryStep=recovery,
                  bins=bins, captures=sum(hits.values()), captureMask=mask(hits), multiCaptures=multiples,
                  first128=sum(n for t, n in hits.items() if t <= 128),
                  after128=sum(n for t, n in hits.items() if t > 128),
                  tailCaptures=sum(n for t, n in hits.items() if t > 15000),
                  hotMask=mask(hot), hotSteps=len(hot), hotSwitches=switches, hotCaptures=hot_captures)
    if donor:
        result.update(donorStart=donor["start"], donorFileSha256=SOURCE, donorTraceSha256=donor["traceSha256"])
    return result


def every(period, end=20000, count=1):
    return dict.fromkeys(range(period, end + 1, period), count)


class MaskTests(TestCase):
    def valid(self, record, yoked=False):
        original = deepcopy(record)
        self.assertIsNone(check_mask(record, record["targetCount"], yoked))
        self.assertEqual(original, record)

    def reject(self, record, field, values):
        for i, bad in enumerate(values):
            with self.subTest(field=field, mutation=i), self.assertRaises(ValueError):
                check_mask({**record, field: bad}, record["targetCount"], "donorStart" in record)

    def test_pause_edges_and_last_capture(self):
        for hits, expected in (
            ({}, (1000, 0, 19000, 1, 0)),
            (every(1000), (0, 0, 0, 0, 0)),
            (every(1000, 19000), (20000, 0, 0, 0, 0)),
            (every(1000, 18000) | {18999: 1, 20000: 1}, (19999, 20000, 1, 1, 1)),
            (every(1001, count=3), (1000, 1001, 19, 19, 57)),
        ):
            with self.subTest(expected=expected):
                record = row(hits, 3 if expected[-1] == 57 else 1)
                self.assertEqual(tuple(record[k] for k in ("pauseStep", "recoveryStep", "hotSteps",
                                                           "hotSwitches", "hotCaptures")), expected)
                self.valid(record)
                wrong = "c" * 64 if expected[0] in (0, 20000) else record["traceSha256"]
                self.reject(record, "prefixSha256", [wrong])

    def test_bit_order_windows_and_multiple_captures(self):
        hits = {1: 1, 8: 1, 9: 1, 128: 3, 129: 1, 500: 2, 501: 1, 15000: 2, 15001: 3, 20000: 3}
        record = row(hits, 3)
        data = b64decode(record["captureMask"])
        self.assertEqual((data[:2], data[-1]), (b"\x81\x01", 128))
        self.assertEqual([record[k] for k in ("first128", "after128", "tailCaptures", "hotCaptures")],
                         [6, 12, 6, 5])
        self.assertEqual(record["bins"][:2], [9, 1])
        self.valid(record)
        for key in ("first128", "after128", "tailCaptures", "hotCaptures", "hotSteps", "hotSwitches",
                    "captures", "pauseStep", "recoveryStep", "actionRepeat", "recoveryPause"):
            self.reject(record, key, [record[key] + 1, float(record[key]), None])
        bins = record["bins"]
        self.reject(record, "bins", [bins[:-1], bins + [0], [8, 2] + bins[2:], [9, True] + bins[2:]])
        self.reject(record, "captureMask", [mask((hits.keys() - {128}) | {127}), mask([])])

    def test_maximum_density(self):
        for n in (1, 3):
            record = row(every(1, count=n), n)
            self.assertEqual(record["captures"], 20000 * n)
            self.assertEqual(b64decode(record["captureMask"]), b"\xff" * 2500)
            self.valid(record)

    def test_multiple_capture_encoding(self):
        record = row({1: 2, 2: 3}, 3)
        self.valid(record)
        self.reject(record, "multiCaptures", [
            None, {}, [], [[1, 2, 3]], [(1, 2), [2, 3]], [[True, 2], [2, 3]], [[1, 2.0], [2, 3]],
            [[2, 3], [1, 2]], [[1, 2], [1, 2], [2, 3]], [[0, 2]], [[20001, 2]],
            [[1, 2], [2, 3], [3, 2]], [[1, 1], [2, 3]], [[1, 4], [2, 3]],
        ])
        with self.assertRaises(ValueError):
            check_mask(row({1: 2}, targets=1), 1, False)

    def test_canonical_base64_and_length(self):
        record = row({1: 1, 20000: 1})
        alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
        for key in ("hotMask", "captureMask"):
            text = record[key]
            alias = text[:-3] + alphabet[alphabet.index(text[-3]) + 1] + "=="
            self.assertEqual(b64decode(alias), b64decode(text))
            self.reject(record, key, [alias, None, "", text.encode(), text + "\n", text.rstrip("="),
                                      "Я" + text[1:], "!" + text[1:], mask(range(1, 20001)),
                                      *(b64encode(bytes(n)).decode() for n in (2499, 2501, 2502))])

    def test_adaptive_schedule_even_when_counters_are_consistent(self):
        hits = every(1001)
        for forced in (set(), set(hits) - {1001} | {1002}, set(range(1000, 20001))):
            with self.assertRaises(ValueError):
                check_mask(row(hits, forced=forced), 1, False)

    def test_identity_types_hashes_and_mode(self):
        donor = row({}, start=STARTS[1])
        receiver = row({}, donor=donor)
        self.valid(donor)
        self.valid(receiver, True)
        for key in ("traceSha256", "prefixSha256", "checkpointSha256", "donorTraceSha256", "donorFileSha256"):
            self.reject(receiver, key, BAD_HASHES)
        for key in ("donorStart", "donorTraceSha256", "donorFileSha256"):
            with self.assertRaises(ValueError):
                check_mask({k: v for k, v in receiver.items() if k != key}, 1, True)
            with self.assertRaises(ValueError):
                check_mask({**donor, key: None}, 1, False)
        for key in ("start", "mapSeed", "donorStart"):
            self.reject(receiver, key, [True, -(2**31) - 1, 2**31])
        self.reject(receiver, "donorStart", [receiver["start"]])
        self.reject(receiver, "policySeed", [False, -1, 2**32])
        self.reject(receiver, "family", [True, -2, 3])
        self.reject(receiver, "targetCount", [True, 3])
        self.reject(receiver, "basePolicySeed", [-6, -7.0])
        for targets in (True, 0, 2, 4):
            with self.assertRaises(ValueError):
                check_mask(dict(donor, targetCount=targets), targets, False)
        with self.assertRaises(ValueError):
            check_mask(donor, 1, 0)

    def test_yoked_own_pause_and_captures(self):
        for own, other, expected in [
            ({}, every(1000), (1000, 0, 0, 0)),
            (every(500, count=3), {}, (0, 0, 1, 114)),
            ({1200: 2, 1400: 3, 20000: 1}, {}, (1000, 1200, 1, 6)),
        ]:
            donor = row(other, 3, STARTS[1])
            receiver = row(own, 3, donor=donor)
            self.valid(donor)
            self.valid(receiver, True)
            self.assertEqual(tuple(receiver[k] for k in ("pauseStep", "recoveryStep", "hotSwitches",
                                                         "hotCaptures")), expected)
            self.assertIsNone(check_donor(receiver, donor, STARTS, SOURCE))
            for key in ("pauseStep", "recoveryStep", "hotCaptures"):
                if receiver[key] != donor[key]:
                    self.reject(receiver, key, [donor[key]])

    def test_yoked_minimum_cold_gap(self):
        donor = row(every(1001), start=STARTS[1])
        self.valid(row({}, donor=donor, forced={1001, 2002}), True)
        for forced in ({1000}, {1001, 2001}, {1001, 1002, 2002}, {19998, 20000}):
            with self.assertRaises(ValueError):
                check_mask(row({}, donor=donor, forced=forced), 1, True)

    def test_cyclic_pairing_and_seed_wrap(self):
        for i, start in enumerate(STARTS):
            donor = row(every(1001), start=STARTS[(i + 1) % 3])
            receiver = row({1200: 1}, start=start, donor=donor)
            self.valid(receiver, True)
            self.valid(donor)
            self.assertIsNone(check_donor(receiver, donor, list(STARTS), SOURCE))
            for starts in (STARTS[::-1], STARTS[:2], STARTS + (0,), (start, donor["start"], start),
                           (start, donor["start"], False), (start, donor["start"], 2**31), (1, 2, 3)):
                with self.subTest(starts=starts), self.assertRaises(ValueError):
                    check_donor(receiver, donor, starts, SOURCE)

    def test_donor_binding_and_same_length_shifted_mask(self):
        donor = row(every(1001), start=STARTS[1])
        receiver = row({}, donor=donor)
        for key, value in dict(family=2, mapSeed=131, policySeed=1, targetCount=3, checkpointSha256="c" * 64,
                               donorStart=STARTS[2], donorFileSha256="d" * 64, donorTraceSha256="e" * 64).items():
            changed = {**receiver, key: value}
            self.valid(changed, True)
            with self.subTest(field=key), self.assertRaises(ValueError):
                check_donor(changed, donor, STARTS, SOURCE)
        shifted = row({}, donor=donor, forced={t + 1 for t in every(1001)})
        self.valid(shifted, True)
        self.assertEqual(shifted["hotSteps"], donor["hotSteps"])
        with self.assertRaises(ValueError):
            check_donor(shifted, donor, STARTS, SOURCE)
        for source in (*BAD_HASHES, "f" * 64):
            with self.assertRaises(ValueError):
                check_donor(receiver, donor, STARTS, source)

    def test_equal_trace_requires_equal_hits_including_positions(self):
        hits = every(500) | {1: 2, 2: 3}
        donor = row(hits, 3, STARTS[1])
        shifted = dict(hits)
        shifted[19999] = shifted.pop(20000)
        for events in (hits, hits | {1: 3, 2: 2}, hits | {500: 2}, shifted):
            same = donor["traceSha256"]
            receiver = dict(row(events, 3, donor=donor), traceSha256=same, prefixSha256=same)
            self.valid(receiver, True)
            if events == hits:
                self.assertIsNone(check_donor(receiver, donor, STARTS, SOURCE))
            else:
                with self.assertRaises(ValueError):
                    check_donor(receiver, donor, STARTS, SOURCE)

    def test_full_cli_fields_and_checkpoint_identity(self):
        fields = dict(basePolicySeed=-7, horizon=20000, patience=1000, tailWindow=5000, temperature=1.8,
                      hotTemperature=6.0, epsilon=None, inputEncoding="xy300", checkpointStep=81920, trainSeed=37)
        donor = dict(row({}, start=STARTS[1]), policy="adaptive", **fields)
        receiver = dict(row({1001: 1}, donor=donor), policy="yoked", **fields)
        self.valid(donor)
        self.valid(receiver, True)
        self.assertIsNone(check_donor(receiver, donor, STARTS, SOURCE))
        for key, value in dict(horizon=19999, patience=500, tailWindow=4999, temperature=1.9,
                               hotTemperature=5.9, policy="adaptive", epsilon=0).items():
            self.reject(receiver, key, [value])
        for key, value in dict(inputEncoding="xy1200", checkpointStep=40960, trainSeed=38).items():
            with self.subTest(field=key), self.assertRaises(ValueError):
                check_donor({**receiver, key: value}, donor, STARTS, SOURCE)
            with self.assertRaises(ValueError):
                check_donor({k: v for k, v in receiver.items() if k != key}, donor, STARTS, SOURCE)
