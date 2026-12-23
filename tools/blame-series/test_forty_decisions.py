"""Контрольные примеры для независимого разбора 031–040. Только открытые данные и синтетика."""

import json
from itertools import product
from pathlib import Path
from unittest import TestCase

from audit_transfer import read_cases
from forty_decisions import score_gate


FIXED = "A/normalized:1.8"
SWITCH = "A/adaptive:1.8"
SEEDS = list(range(11, 17))


def _set(row, goals, late=2, active=10):
    row.update(captures=goals, tailCaptures=late, bins=[0] * 40)
    if late:
        row["bins"][-1] = late
    if row.get("pauseStep"):
        # Девять захватов к 9000, при поздней паузе ещё один на шаге 9001.
        early = 9 + int(row["pauseStep"] > 10000)
        for i in range(9):
            row["bins"][2 * i + 1] = 1
        row["bins"][18] = early - 9
        row["bins"][(row["recoveryStep"] - 1) // 500] = 1
        row["bins"][29] = goals - late - early - 1
        return
    early = active - int(late > 0)
    row["bins"][29] = goals - late - early + 1
    for i in range(early - 1):
        row["bins"][i] = 1


def _pauses(rows, blocks):
    # В каждом блоке задаём число общих пауз и число дополнительных успехов.
    for row in rows:
        if row["arm"] not in (FIXED, SWITCH):
            continue
        count, wins = blocks[SEEDS.index(row["trainSeed"])]
        i = (row["mapSeed"] - 4) * 3 + row["start"]
        row["pauseStep"] = 10000 if 0 <= i < count else 10001
        row["prefixSha256"] = "a" * 64
        won = row["arm"] == SWITCH and 0 <= i < wins
        row["recoveryStep"] = row["pauseStep"] + (1000 if won else 1001)
        _set(row, row["captures"])


def _fixture(n):
    if n <= 36:
        group, limit = ("C", 85) if n < 33 else ("D", 80) if n < 35 else ("B", 105)
        pair = [FIXED, f"{group}/normalized:1.8"]
        arms = pair
    elif n <= 38:
        pair = [FIXED, SWITCH]
        arms = [FIXED] + [f"{g}/adaptive:1.8" for g in "ABCD"]
    else:
        pair = ["D/yoked:1.8", "D/adaptive:1.8"]
        arms = pair
    cfg = dict(round=n, trainingSeeds=SEEDS, pair=pair,
               maps=[[i // 4, i] for i in range(12)], starts=[0, 1, 2])
    if n <= 36:
        cfg["trainMs"] = {f"{g}-seed{s}": value for s in SEEDS for g, value in (("A", 100), (group, limit))}
    elif n <= 38:
        cfg["probeDecisions"] = dict(
            chosen={k: dict.fromkeys("ABCD", winner) for k, winner in (("2", 11), ("3", 12))},
            scores={k: {f"{g}-seed{s}": 10 + int(s == winner) for g, s in product("ABCD", SEEDS)}
                    for k, winner in (("2", 11), ("3", 12))})
    rows = []
    for arm in [*arms, "uniform"]:
        for seed, (family, m), start in product([0] if arm == "uniform" else SEEDS, cfg["maps"], cfg["starts"]):
            row = dict(arm=arm, trainSeed=seed, family=family, mapSeed=m, start=start)
            goals = 20 if arm == "uniform" else 100
            if n in (37, 38) and arm.endswith("/adaptive:1.8"):
                goals = {11: 110, 16: 90}.get(seed, 100)
            elif arm == pair[1]:
                goals = 90 if n <= 34 else 110
            if n in (39, 40):
                row.update(hotSteps=100, hotSwitches=1)
            _set(row, goals)
            rows.append(row)
    if n in (37, 38):
        _pauses(rows, [(8, 2), (8, 2), (20, 1), (20, 1), (24, 0), (24, 0)])
    return cfg, rows


def _hard(cfg, rows):
    return [r for r in rows if r["arm"] == cfg["pair"][1] and r["family"]]


class FortyDecisions(TestCase):
    def test_published_decisions(self):
        base = Path(__file__).resolve().parents[2] / "docs/blame-series"
        for n in range(31, 37):
            with self.subTest(n=n):
                folder = base / f"review-{n:03}"
                cfg = json.loads((folder / "registration.json").read_text(encoding="utf-8-sig"))
                rows = read_cases(folder / "Заезды.csv", cfg)
                expected = json.loads((folder / "Итог.json").read_text(encoding="utf-8-sig"))
                self.assertIs(score_gate(n, cfg, rows), expected["criterionMet"])
                if n == 31:
                    # Отношение 0,84981283 проходит. Увеличение времени C на 0,1 % меняет решение.
                    for seed in cfg["trainingSeeds"]:
                        cfg["trainMs"][f"C-seed{seed}"] *= 1.001
                    self.assertFalse(score_gate(n, cfg, rows))

    def test_exact_time_and_score(self):
        for n in range(31, 37):
            cfg, rows = _fixture(n)
            with self.subTest(n=n):
                name = cfg["pair"][1][0]
                times = cfg["trainMs"]
                for s in SEEDS:
                    times[f"{name}-seed{s}"] += -1 if s < 14 else 1
                self.assertTrue(score_gate(n, cfg, rows))
                times[f"{name}-seed{11}"] += 0.0001
                self.assertFalse(score_gate(n, cfg, rows))
                times[f"{name}-seed{11}"] -= 0.0001
                r = _hard(cfg, rows)[0]
                _set(r, r["captures"] - 1)
                self.assertFalse(score_gate(n, cfg, rows))

    def test_block_counts(self):
        for n in (31, 34, 35, 40):
            cfg, rows = _fixture(n)
            scores = [92, 92, 90, 90, 88, 88] if n <= 34 else [120, 120, 120, 120, 100, 100]
            for r in _hard(cfg, rows):
                _set(r, scores[SEEDS.index(r["trainSeed"])])
            self.assertTrue(score_gate(n, cfg, rows))
            for r in _hard(cfg, rows):
                if r["trainSeed"] == 14:
                    _set(r, 89 if n <= 34 else 100)
                elif r["trainSeed"] == 11 and n <= 34:
                    _set(r, 93)
            self.assertFalse(score_gate(n, cfg, rows))

    def test_strict_wins_do_not_replace_the_overall_threshold(self):
        for n in (35, 40):
            cfg, rows = _fixture(n)
            rare = [r for r in rows if r["arm"] == cfg["pair"][1] and not r["family"]]
            for r in rare:
                _set(r, 50)
            self.assertTrue(score_gate(n, cfg, rows))  # (110 + 110 + 50) / 3 = 90
            _set(rare[0], 49)
            self.assertFalse(score_gate(n, cfg, rows))

    def test_late_and_active_are_separate(self):
        for n in (32, 35, 39):
            cfg, rows = _fixture(n)
            hard = _hard(cfg, rows)
            for i, r in enumerate(hard):
                _set(r, r["captures"], late=int(i >= 7) * 2, active=8)
            self.assertTrue(score_gate(n, cfg, rows))
            _set(hard[7], hard[7]["captures"], late=1, active=8)
            self.assertFalse(score_gate(n, cfg, rows))
            _set(hard[7], hard[7]["captures"], late=2, active=7)
            self.assertFalse(score_gate(n, cfg, rows))

    def test_uniform_must_lose_in_every_family_except_in_yoked_study(self):
        for n in (31, 33, 36, 37, 40):
            cfg, rows = _fixture(n)
            for r in rows:
                if r["arm"] == "uniform" and r["family"] == 0:
                    _set(r, 90 if n <= 34 else 100 if n == 37 else 110)
            self.assertIs(score_gate(n, cfg, rows), n == 40)

    def test_equal_block_weight_and_inclusive_cutoffs(self):
        cfg, rows = _fixture(37)
        # 6/104 по строкам, ровно 10 п.п. по блокам. Паузы на 10001 не входят.
        self.assertTrue(score_gate(37, cfg, list(reversed(rows))))
        for blocks in ([(7, 7)] + [(10, 5)] * 5, [(10, 3)] * 3 + [(10, 0)] * 3,
                       [(10, 1)] * 5 + [(10, 0)], [(0, 0)] * 6):
            _pauses(rows, blocks)
            self.assertFalse(score_gate(37, cfg, rows))
        _hard(cfg, rows)[0]["prefixSha256"] = "b" * 64
        with self.assertRaises(ValueError):
            score_gate(37, cfg, rows)

    def test_screen_winners_and_ties(self):
        cfg, rows = _fixture(38)
        decisions = cfg["probeDecisions"]
        decisions["scores"]["2"]["A-seed12"] = 11
        self.assertTrue(score_gate(38, cfg, rows))
        decisions["chosen"]["2"]["A"] = 12
        with self.assertRaises(ValueError):
            score_gate(38, cfg, rows)
        decisions["scores"]["2"]["A-seed12"] = 12
        self.assertFalse(score_gate(38, cfg, rows))

    def test_short_vs_full_hard_and_all(self):
        for family in (0, 2):
            cfg, rows = _fixture(37)
            for r in rows:
                if r["arm"].endswith("/adaptive:1.8"):
                    _set(r, [114, 120, 100, 90, 90, 86][r["trainSeed"] - 11])
            self.assertTrue(score_gate(37, cfg, rows))
            one = next(r for r in rows if r["trainSeed"] == 11 and r["family"] == family and r["arm"] == SWITCH)
            _set(one, 113)
            self.assertFalse(score_gate(37, cfg, rows))

    def test_short_vs_full_late(self):
        cfg, rows = _fixture(38)
        chosen = [r for r in _hard(cfg, rows) if r["trainSeed"] == 11]
        for r in chosen[:4]:
            _set(r, 110, late=1)
        self.assertTrue(score_gate(38, cfg, rows))
        _set(chosen[4], 110, late=1)
        self.assertFalse(score_gate(38, cfg, rows))

    def test_short_vs_full_windows(self):
        cfg, rows = _fixture(37)
        for r in rows:
            if r["trainSeed"] == 11 and r["arm"][0] in "BCD":
                _set(r, 110, active=8 if r["arm"][0] == "D" else 7)
        self.assertTrue(score_gate(37, cfg, rows))  # Потеря 192 из 3840 окон.
        one = next(r for r in rows if r["trainSeed"] == 11 and r["family"] and r["arm"] == "D/adaptive:1.8")
        _set(one, 110, active=7)
        self.assertFalse(score_gate(37, cfg, rows))

    def test_at_least_three_groups_must_beat_their_own_average(self):
        cfg, rows = _fixture(38)
        for gains, expected in [([10, 30, 10, 0], True), ([10, 30, 0, 0], False)]:
            for r in rows:
                if r["arm"].endswith("/adaptive:1.8"):
                    gain = gains["ABCD".index(r["arm"][0])]
                    _set(r, 100 + {11: gain, 16: -gain}.get(r["trainSeed"], 0))
            self.assertIs(score_gate(38, cfg, rows), expected)

    def test_yoked_budget_and_protocol(self):
        cfg, rows = _fixture(39)
        self.assertTrue(score_gate(39, cfg, rows))
        with self.assertRaises(ValueError):
            score_gate(39, dict(cfg, pair=[FIXED, SWITCH]), rows)
        with self.assertRaises(ValueError):
            score_gate(39, cfg, [*rows, rows[0]])
        _hard(cfg, rows)[0]["hotSteps"] += 1
        with self.assertRaises(ValueError):
            score_gate(39, cfg, rows)
