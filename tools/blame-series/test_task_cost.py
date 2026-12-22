"""Время повторной проверки весов, пороги в отдельных задачах и защита состава пар."""
from unittest import TestCase

from task_cost import costs, enumerate_plans, linked, quality
from transfer_round import DOCS, read_json


class TaskCostTests(TestCase):
    def setUp(self):
        self.seeds = list(range(6))
        self.ms = {f"{g}-seed{s}": t for s in self.seeds for g, t in (("x", 10), ("y", 20))}
        self.base = dict(goals=120, allGoals=180, count=12, totals=[20] * 6, active=300, late=10,
                         beatsUniform=True)

    def test_pay_once(self):
        self.assertEqual(costs(("x", "x"), self.seeds, self.ms), [10] * 6)
        self.assertEqual(costs(("x", "y"), self.seeds, self.ms), [30] * 6)
        task = {"x": self.base, "y": self.base}
        plans = enumerate_plans([task, task], ["x", "y"], self.seeds, self.ms)
        self.assertEqual(len(plans["plans"]), 4)
        self.assertEqual(plans["cheapest"]["models"], ["x", "x"])
        self.assertEqual(plans["cheapest"]["costRatio"], 1 / 3)

    def test_no_compensation_across_tasks(self):
        first = {"x": self.base, "y": dict(self.base, allGoals=300)}
        second = {"x": dict(self.base, allGoals=161), "y": self.base}
        result = enumerate_plans([first, second], ["x", "y"], self.seeds, self.ms)
        self.assertEqual(result["cheapest"]["models"], ["y", "y"])
        self.assertFalse(quality(self.base, dict(self.base, late=9))["accepted"])
        self.assertFalse(quality(self.base, dict(self.base, beatsUniform=False))["accepted"])
        self.assertTrue(quality(self.base, dict(self.base, active=276))["accepted"])

    def test_groups_and_starts_are_paired(self):
        regs = [read_json(DOCS / f"review-{n:03}/registration.json") for n in (21, 22)]
        linked(regs)
        for key in ("starts", "weights", "sourceGroups", "trainMs", "policySeed", "evaluationTargets"):
            with self.assertRaises(ValueError):
                linked([regs[0], dict(regs[1], **{key: None})])
