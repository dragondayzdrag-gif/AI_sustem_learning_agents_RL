"""Проверяет границы 10/20 и восстановление целостной памяти после разбора."""
import json
import tempfile
import unittest
from pathlib import Path

from build_research_history import collect, render
from scientist_review import completed_rounds, digest, verified_reviews


class ReviewBoundaryTest(unittest.TestCase):
    def test_overnight_forecast_and_support_are_recorded_only_after_finalization(self):
        def save(file, value):
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")

        with tempfile.TemporaryDirectory() as folder:
            series = Path(folder)
            root = series / "round-011"
            reg, results = root / "registration", root / "results"
            forecast = "Ожидаю ΔK = 0.\nНи одного улучшенного seed."
            seeds, starts = list(range(141, 147)), [1, 2, 3, 4, 5]
            maps = [dict(family=f, map_seed=10 + f) for f in (1, 2)]
            save(reg / "response.json", dict(forecast=forecast, expected_delta_k=0, expected_positive_seeds=0,
                                             support_criterion="ΔK ≥ 3 и минимум 3 улучшенных seed."))
            save(reg / "protocol.json", dict(baseline_n=3, candidate_n=12, training_seeds=seeds, holdout=dict(
                 maps=maps, starts=starts, horizon=20000, show_success_min_captures=2,
                 minimum_difference_k_candidate_minus_baseline=3, minimum_strictly_improved_seeds=3)))
            save(reg / "sources.json", [dict(source="Hessel et al., Rainbow, AAAI 2018",
                 url="https://arxiv.org/abs/1710.02298", locator="Table 1", validated_claim="Сравнивались n=1,3,5.")])
            (reg / "request.txt").write_text("запрос", encoding="utf-8")
            (reg / "next-context.md").write_text("ранние результаты", encoding="utf-8")
            save(reg / "registration.json", dict(round=11, sha256={p.name: digest(p) for p in reg.iterdir()}))
            save(root / "status.json", dict(phase="training"))
            self.assertEqual(collect(series, {}), {"schema_version": 1, "rounds": [], "papers": {}})
            self.assertEqual(completed_rounds(series), [])
            models = []
            for seed in seeds:
                for n in (3, 12):
                    name = f"n{n}-seed{seed}"
                    rows = [dict(family=m["family"], mapSeed=m["map_seed"], start=s, horizon=20000, tailPeriod=1,
                                 captures=1, after128=0, tailCaptures=0, exits=0, exitsWithCapture=0)
                            for m in maps for s in starts]
                    save(results / (name + "-holdout.json"), rows)
                    models.append(dict(n=n, seed=seed, id=name, k=0))
            conclusion = dict(round=11, commonStep=1024, finishedUtc="2026-11-27T06:30:00Z", validationSelection={},
                              sourceRegistration=digest(reg / "registration.json"), deltaK=0, improvedSeeds=0,
                              pairedDifferences={str(s): 0 for s in seeds}, forecastMatched=True, criterionMet=False,
                              models=models)
            save(results / "conclusion.json", conclusion)
            self.assertEqual(completed_rounds(series), [])
            self.assertEqual(collect(series, {})["rounds"], [])
            save(root / "status.json", dict(phase="completed", conclusion="results/conclusion.json"))
            self.assertEqual(completed_rounds(series), [11])
            data = collect(series, {})
            entry, = data["rounds"]
            self.assertEqual(entry["forecast"], forecast)
            self.assertEqual(entry["metrics"]["n=12"]["shows"], 60)
            self.assertEqual(entry["metrics"]["n=3"]["two_late"], 0)
            self.assertTrue(entry["forecast_matched"])
            self.assertFalse(entry["criterion_met"])
            self.assertEqual(entry["result_sha256"]["results/conclusion.json"], digest(results / "conclusion.json"))
            self.assertEqual(data["papers"]["1710.02298"]["appearances"][0]["origin"], "предрегистрация")
            for text in render(data):
                self.assertIn(forecast, text)
                self.assertIn("Критерий поддержки не выполнен", text)
            save(results / "conclusion.json", dict(conclusion, criterionMet=True))
            with self.assertRaisesRegex(ValueError, "парным измерениям"):
                collect(series, {})

    def test_each_tenth_completed_experiment_needs_its_own_cumulative_review(self):
        with tempfile.TemporaryDirectory() as folder:
            series = Path(folder) / "artifacts/blame-release/series"
            for n in range(1, 21):
                status = series / f"round-{n:03}" / "evaluation/status.json"
                status.parent.mkdir(parents=True)
                status.write_text('{"state":"preparing"}', encoding="utf-8")
                self.assertEqual(len(verified_reviews(series)), (n - 1) // 10)
                status.write_text('{"state":"complete"}', encoding="utf-8")
                if n % 10:
                    continue
                with self.assertRaises(ValueError):
                    verified_reviews(series)
                dest = series / "knowledge/reviews" / f"{n:03}"
                dest.mkdir(parents=True)
                inventory = dest / "inventory.json"
                inventory.write_text(json.dumps(dict(rounds=list(range(1, n + 1)), files=["example"])))
                report = dest / "review.md"
                report.write_text("review")
                entry = dict(through=n, report_sha256=digest(report), inventory_sha256=digest(inventory),
                             finding="evidence", change="change", validation="test", follow_up="metric")
                entry["outputs"] = {}
                for key, extension in (("word", ".docx"), ("ai_handoff", ".txt"), ("channel_post", ".txt")):
                    output = Path(folder) / (f"{key}-{n}" + extension)
                    output.write_text("example")
                    entry["outputs"][key] = dict(path=output.name, sha256=digest(output))
                (dest / "result.json").write_text(json.dumps(entry))
                self.assertEqual(len(verified_reviews(series)), n // 10)
                report.write_text("changed")
                with self.assertRaises(ValueError):
                    verified_reviews(series)
                report.write_text("review")
                output.write_text("different version")
                with self.assertRaises(ValueError):
                    verified_reviews(series)
                output.write_text("example")


if __name__ == "__main__":
    unittest.main()
