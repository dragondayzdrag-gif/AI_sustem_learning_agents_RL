"""Проверяет границы 10/20 и восстановление целостной памяти после разбора."""
import json
import tempfile
import unittest
from pathlib import Path

from scientist_review import digest, verified_reviews


class ReviewBoundaryTest(unittest.TestCase):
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
