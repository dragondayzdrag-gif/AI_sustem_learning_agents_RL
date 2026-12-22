"""Проверки направления переноса, парных порогов и связи с исходными весами."""
from copy import deepcopy
from unittest import TestCase

from frozen_transfer import model_sources, source_data, validate_sources, compare_training_tasks
from train_transfer import design
from scientist_review import read_json, digest
from transfer_round import DOCS


def setup(number):
    cfg = dict(design(number), round=number)
    sources = {n: DOCS / f"review-{n:03}/registration.json" for n in (19, 20)}
    cfg["sourceRegistrations"] = {str(n): digest(p) for n, p in sources.items()}
    originals = {n: read_json(p)["profileHashes"] for n, p in sources.items()}
    cfg["profileHashes"] = {k: originals[n][name] for k, (n, name) in model_sources(cfg).items()}
    fields, _ = source_data(cfg, local=False)
    return dict(cfg, **fields)


def fake_arms(cfg):
    def generate(captures):
        return [dict(family=f, mapSeed=f, trainSeed=s, captures=captures, tailCaptures=captures,
                     bins=[0] * 39 + [captures]) for f in (0, 1, 2) for s in cfg["trainingSeeds"]]
    return {"uniform": generate(1), **{g + "/normalized:1.8": generate(10) for g in cfg["groups"]}}


class FrozenTests(TestCase):
    def test_origins(self):
        for number in (21, 22):
            cfg = setup(number)
            rows = validate_sources(cfg, local=False)
            self.assertEqual(len(rows), 48)
            self.assertEqual(len({(r["sourceRound"], r["sourceModel"]) for r in rows}), 48)
            for row in rows:
                self.assertEqual(row["sourceRound"], 19 if row["model"].startswith("three") else 20)
                self.assertEqual(cfg["weights"][row["model"] + ".gz"], row["checkpointSha256"])

    def test_detect_mixed_sources(self):
        cfg = setup(21)
        for key in ("profileHashes", "weights", "sourceRegistrations", "trainMs", "trainingDatabases"):
            broken = deepcopy(cfg)
            k = next(iter(broken[key]))
            broken[key][k] = "подмена"
            with self.assertRaises(ValueError):
                validate_sources(broken, local=False)
        cfg["sourceGroups"]["oneA"] = [19, "A"]
        with self.assertRaises(ValueError):
            model_sources(cfg)

    def test_direction(self):
        for n in (21, 22):
            cfg = setup(n)
            arms = fake_arms(cfg)
            self.assertTrue(compare_training_tasks(arms, cfg)["criterionMet"])
            cfg["evaluationTargets"] = 4 - cfg["evaluationTargets"]
            with self.assertRaises(ValueError):
                compare_training_tasks(arms, cfg)
            cfg = setup(n)
            cfg["pair"].reverse()
            with self.assertRaises(ValueError):
                compare_training_tasks(arms, cfg)

    def test_retention_and_stability(self):
        cfg = setup(21)
        arms = fake_arms(cfg)
        # Ровно четыре пары удержали 90 %, а среднее в точности равно порогу.
        for r in arms["threeA/normalized:1.8"]:
            k = 7 if r["trainSeed"] in (741, 742) else 10
            r.update(captures=k, tailCaptures=k, bins=[0] * 39 + [k])
        report = compare_training_tasks(arms, cfg)
        self.assertTrue(report["criterionMet"])
        self.assertEqual(report["transferComparisons"]["A"]["preservedSeeds"], 4)
        self.assertEqual(report["transferComparisons"]["A"]["pairedDifferences"], [-3, -3, 0, 0, 0, 0])
        arms["threeA/normalized:1.8"][0].update(captures=6, tailCaptures=6, bins=[0] * 39 + [6])
        self.assertFalse(compare_training_tasks(arms, cfg)["criterionMet"])

    def test_decision_is_for_the_preselected_pair(self):
        cfg = setup(22)
        arms = fake_arms(cfg)
        for r in arms["oneD/normalized:1.8"]:
            r.update(tailCaptures=0, bins=[10] + [0] * 39)
        report = compare_training_tasks(arms, cfg)
        self.assertTrue(report["criterionMet"])
        self.assertFalse(report["transferComparisons"]["D"]["criterionMet"])
        for r in arms["uniform"]:
            if r["family"] == 2:
                r.update(captures=10, tailCaptures=10, bins=[0] * 39 + [10])
        self.assertFalse(compare_training_tasks(arms, cfg)["criterionMet"])
