"""Контрольные маски и повреждённые сводки без симуляции или обучения."""

import base64
import copy
from hashlib import sha256
import struct
import unittest

from exploration_routing import _mask, _pair, verify_routing


_SEED = 350941
_MASK = "9dfe59021af764eb663b92863a40a1a124b274268e3b759b91c0f17d468ddf72"
_APPLIED = "ca8fc48cc1f9904d3ac74ae1570d537b2aac2af776c8a646ba2b92ac03494f22"
# Как в Tests/BlameTransfer/ExplorationParity.cs, захваты с заданными периодами.
_HISTORY = b"".join(struct.pack("<4H", t % 256, t % 64, t, t % 101) for t in range(1024)) * 8


def _encode(raw):
    return base64.b64encode(raw).decode("ascii")


def _summary(mode="pause128"):
    active = mode == "pause128"
    routing = dict(mode=mode, randomCount=35369, randomByAction=[8941, 8656, 8886, 8886],
                   windowRandomCount=17257, opportunities=3341, swaps=3341 if active else 0,
                   maskSha256=_MASK, appliedSha256=_APPLIED if active else _MASK,
                   pauseHistory=_encode(_HISTORY))
    return dict(schemaVersion=1, initialSteps=0, steps=81920, nStep=3, seed=941, samplingSeed=_SEED,
                inputCheckpointSha256=None, replayDrawsPerStep=32, extraReplayDraws=1974272,
                updates=20224, totalUpdates=20224, episodeCount=80, totalEpisodes=80,
                successfulEpisodes=60, completedEpisodeCaptures=600, epsilon=0.050000012,
                explorationRouting=routing)


class ExplorationRoutingTests(unittest.TestCase):
    def test_control_vectors_and_cache(self):
        self.assertEqual(sha256(_HISTORY).hexdigest(),
                         "e2dc8ecb875f54ca411ece92e505fcc2930765e7c23dca897ce94b3f713245e3")
        for mode in ("pause128", "monitor"):
            summary = _summary(mode)
            before = copy.deepcopy(summary)
            result = verify_routing(summary, _SEED, mode)
            self.assertEqual(result, {k: v for k, v in before["explorationRouting"].items()
                                      if k != "pauseHistory"})
            result["randomByAction"][0] = 0
            self.assertEqual(before, summary)
        self.assertIs(_mask(_SEED), _mask(_SEED))
        self.assertIs(type(_mask(_SEED)), bytes)

    def test_signed_seed(self):
        # Вторая контрольная последовательность для (uint)-7.
        summary = _summary()
        summary["samplingSeed"] = -7
        with self.assertRaises(ValueError):
            verify_routing(summary, -7, "pause128")
        summary["explorationRouting"].update(
            randomCount=35074, randomByAction=[8778, 8838, 8730, 8728], windowRandomCount=17076,
            opportunities=3292, swaps=3292,
            maskSha256="0ca7e591174ca07528997b5bbfe0655ddeb281acdb0154da8a224c552a846945",
            appliedSha256="8263653c2de580d2222ea0293b824f051c154ff2db33b3bc26122d772c6b9ce6")
        self.assertEqual(verify_routing(summary, -7, "pause128")["swaps"], 3292)

    def test_no_opportunities_and_replacement_of_history(self):
        raw = b"".join(struct.pack("<4H", t, t, t, t) for t in range(1024)) * 8
        summary = _summary()
        summary.update(successfulEpisodes=0, completedEpisodeCaptures=0)
        record = summary["explorationRouting"]
        record.update(pauseHistory=_encode(raw), opportunities=0, swaps=0)
        with self.assertRaisesRegex(ValueError, "appliedSha256"):
            verify_routing(summary, _SEED, "pause128")
        record["appliedSha256"] = _MASK
        self.assertEqual(verify_routing(summary, _SEED, "pause128")["swaps"], 0)

    def test_threshold_priority_and_circular_ties(self):
        commands = [4, 0, 1, 0]
        self.assertEqual([_pair(commands, [127, 128, 127, 128], i) for i in range(4)],
                         [(0, 1), (2, 1), (2, 3), (0, 3)])
        self.assertEqual(_pair(commands, [127, 128, 0, 129], 0), (2, 3))
        self.assertEqual(_pair(commands, [128, 127, 128, 127], 0), (None, None))

    def test_profile_and_types(self):
        for seed in (True, 1.0, "350941", None, [], 2**31, -(2**31) - 1):
            with self.subTest(seed=seed), self.assertRaises(ValueError):
                verify_routing(dict(_summary(), samplingSeed=seed), seed, "pause128")
        for mode in ("pause", "Monitor", None, []):
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                verify_routing(_summary(), _SEED, mode)
        for key, value in (("schemaVersion", True), ("steps", 81920.0), ("initialSteps", 4),
                           ("inputCheckpointSha256", "0" * 64), ("nStep", 1), ("epsilon", 0.05),
                           ("samplingSeed", 941), ("replayDrawsPerStep", 16), ("extraReplayDraws", 1974271),
                           ("updates", 20223), ("totalUpdates", 20223), ("episodeCount", 81),
                           ("totalEpisodes", 79), ("inputEncoding", "xy300"), ("batchPlan", "16-32"),
                           ("explorationRouting", None)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                verify_routing(dict(_summary(), **{key: value}), _SEED, "pause128")
        for bad in (None, {}, []):
            with self.assertRaises(ValueError):
                verify_routing(bad, _SEED, "pause128")

    def test_all_fields_and_hashes(self):
        for key in _summary()["explorationRouting"]:
            summary = _summary()
            del summary["explorationRouting"][key]
            with self.subTest(missing=key), self.assertRaises(ValueError):
                verify_routing(summary, _SEED, "pause128")
        for key, value in (("extra", None), ("mode", "monitor"), ("randomCount", 35370),
                           ("randomByAction", [8656, 8941, 8886, 8886]),
                           ("randomByAction", [8941.0, 8656, 8886, 8886]), ("randomByAction", []),
                           ("windowRandomCount", 17258), ("swaps", 0), ("opportunities", 3340),
                           ("maskSha256", _MASK.upper()), ("appliedSha256", _MASK)):
            summary = _summary()
            summary["explorationRouting"][key] = value
            with self.subTest(field=key), self.assertRaises(ValueError):
                verify_routing(summary, _SEED, "pause128")
        for key, value in (("swaps", False), ("swaps", 3341), ("appliedSha256", _APPLIED)):
            summary = _summary("monitor")
            summary["explorationRouting"][key] = value
            with self.subTest(field=key), self.assertRaises(ValueError):
                verify_routing(summary, _SEED, "monitor")

    def test_history_encoding(self):
        encoded = _encode(_HISTORY)
        # Второй символ последней четвёрки содержит четыре неиспользуемых бита.
        noncanonical = encoded[:-3] + "B=="
        self.assertEqual(base64.b64decode(noncanonical), _HISTORY)
        for value in (None, encoded[:-1], encoded + "\n", "Я" + encoded[1:], "!" + encoded[1:],
                      _encode(_HISTORY + b"\0"), noncanonical):
            summary = _summary()
            summary["explorationRouting"]["pauseHistory"] = value
            with self.assertRaisesRegex(ValueError, "pauseHistory"):
                verify_routing(summary, _SEED, "pause128")

    def test_impossible_pauses_and_missing_resets(self):
        # Порчи ниже порога 128 также должны обнаруживаться без изменения хеша действий.
        for block, env, value in ((0, 0, 1), (1, 0, 2), (7, 3, 5), (65, 1, 2), (1024, 2, 1024),
                                  (7 * 1024, 3, 1), (8191, 2, 65535)):
            raw = bytearray(_HISTORY)
            struct.pack_into("<H", raw, 8 * block + 2 * env, value)
            summary = _summary()
            summary["explorationRouting"]["pauseHistory"] = _encode(raw)
            with self.subTest(block=block, env=env), self.assertRaisesRegex(ValueError, "pauseHistory"):
                verify_routing(summary, _SEED, "pause128")

    def test_captures_visible_in_window(self):
        # В окне видим 224 захвата в 24 эпизодах. Остальные захваты могут быть невидимы.
        summary = dict(_summary(), successfulEpisodes=24, completedEpisodeCaptures=224)
        verify_routing(summary, _SEED, "pause128")
        for successes, captures in ((23, 224), (24, 223), (25, 224), (81, 1000), (24, 1000),
                                    (24.0, 224), (24, True)):
            with self.subTest(successes=successes, captures=captures), self.assertRaises(ValueError):
                verify_routing(dict(summary, successfulEpisodes=successes, completedEpisodeCaptures=captures),
                               _SEED, "pause128")


if __name__ == "__main__":
    unittest.main()
