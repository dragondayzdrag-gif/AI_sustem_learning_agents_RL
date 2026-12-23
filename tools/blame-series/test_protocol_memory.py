"""Проверка потери второго решения 016 и отказа до обучения."""
import json
import tempfile
import unittest
from pathlib import Path

from protocol_memory import registered_sections, sections, verify_memory
from scientist_review import digest, read_json

DOCS = Path(__file__).resolve().parents[2] / "docs/blame-series"


class ProtocolMemoryTest(unittest.TestCase):
    def test_tables_keep_earlier_snapshot_and_isolate_next_range(self):
        from forecast_errors import reference_table
        prior = (DOCS / "scientist-review-020/forecasts.md").read_text(encoding="utf-8")
        self.assertEqual(reference_table() + "\n", prior)
        recent = reference_table(22, 21)
        self.assertIn("| 021 |", recent)
        self.assertIn("| 022 |", recent)
        self.assertNotIn("| 020 |", recent)
        self.assertNotIn("| 023 |", recent)
        with self.assertRaises(ValueError):
            reference_table(20, 21)

    def test_reject_incomplete_or_repeated_history_before_round_031(self):
        from unittest.mock import patch
        from protocol_memory import verify_tables
        def table(last, first):
            return {(12, 20): "first", (21, 30): "second"}[first, last]
        with patch("forecast_errors.reference_table", side_effect=table):
            verify_tables(b"", 20)
            verify_tables(b"first", 30)
            verify_tables(b"first\nsecond", 31)
            for bad in (b"first", b"first\nseco", b"second", b"second\nfirst", b"first\nsecond\nsecond"):
                with self.assertRaisesRegex(ValueError, "сверка численных прогнозов"):
                    verify_tables(bad, 31)

    def test_check_new_ledger_only_after_040(self):
        from unittest.mock import patch
        from protocol_memory import verify_tables
        def table(last, first):
            return {(12, 20): "first", (21, 30): "second", (31, 40): "third"}[first, last]
        with patch("forecast_errors.reference_table", side_effect=table):
            verify_tables(b"first\nsecond", 40)
            verify_tables(b"first\nsecond\nthird", 41)
            for bad in (b"first second", b"first second thir", b"first third second",
                        b"third first second third", b"first third", b"second third"):
                with self.assertRaisesRegex(ValueError, "сверка численных прогнозов"):
                    verify_tables(bad, 41)

    def test_forecast_scoring_uses_declared_domains_and_missing_values(self):
        from forecast_errors import evaluate, for_round, reference_table
        report = evaluate(16)
        self.assertEqual(report["score"]["count"], 11)
        self.assertAlmostEqual(report["score"]["mae"], 37.8108164983165)
        self.assertAlmostEqual(report["latePP"]["mae"], 14.856902356902358)
        self.assertEqual([r["cases"] for r in report["rows"][:4]], [72, 108, 72, 72])
        self.assertEqual([r["actualLate"] for r in report["rows"][-4:]], [88, 87, 77, 88])
        self.assertEqual([r["forecastLate"] for r in for_round(17)], [80, 75, None, None])
        table = reference_table(17)
        self.assertIn("| 016 | D/normalized:1.8 | сложные | 65 | 107,68 | 50 | 88 | 144 |", table)
        self.assertIn("| 017 | expand/normalized:1.8 | сложные | 145 | 143,96 | — | 110 | 144 |", table)

    def test_recover_original_016_without_changing_receipt(self):
        old = read_json(DOCS / "review-016/status.json")
        text = (DOCS / "round-016-preregistration.md").read_text(encoding="utf-8")
        forecast, decision = registered_sections(text, old, 16)
        self.assertNotIn("Второй вопрос", old["support_criterion"])
        self.assertIn("Второй вопрос", decision)
        self.assertIn("Взаимодействие".lower(), decision)
        self.assertNotIn("## Научные основания", decision)
        self.assertEqual(forecast, old["forecast"])
        with self.assertRaisesRegex(ValueError, "квитанция"):
            registered_sections(text, old, 17)
        with self.assertRaisesRegex(ValueError, "квитанция"):
            registered_sections(text, dict(old, forecast=forecast[:-1]), 16)

    def test_synthetic_multi_paragraph(self):
        raw = ("## Прогноз до просмотра результатов\n\nодин\n\nдва\n\n"
               "## Сравнение и решение\n\nтри\n\nчетыре\n\n## Условия\n\nпять")
        self.assertEqual(sections(raw.replace("\n", "\r\n")), ("один\n\nдва", "три\n\nчетыре"))
        for bad in (raw * 2, raw.replace("три\n\nчетыре", ""), raw.replace("## Сравнение", "### Сравнение")):
            with self.assertRaises(ValueError):
                sections(bad)

    def test_verify_registered_text_even_if_both_history_and_memo_are_truncated(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            reg = folder / "round-012/registration"
            reg.mkdir(parents=True)
            protocol = reg / "protocol.md"
            protocol.write_text("## Прогноз до просмотра результатов\n\nожидание\n\n"
                                "## Сравнение и решение\n\nрешение 1\n\nрешение 2", encoding="utf-8")
            registration = reg / "registration.json"
            registration.write_text(json.dumps(dict(files={"protocol.md": digest(protocol)})))
            entries = [dict(number=i, forecast=f"прогноз {i}") for i in range(1, 12)]
            entries[-1]["support_criterion"] = "порог"
            entries.append(dict(number=12, forecast="ожидание", support_criterion="решение 1\n\nрешение 2",
                                registration_sha256=digest(registration)))
            memo = ("\n".join(r["forecast"] for r in entries) + "\nпорог\nрешение 1\n\nрешение 2").encode()
            verify_memory(folder, memo, entries, 13)
            truncated = memo.split(b"\n\n")[0]
            with self.assertRaisesRegex(ValueError, "отсутствует полный критерий"):
                verify_memory(folder, truncated, entries, 13)
            entries[-1]["support_criterion"] = "решение 1"
            with self.assertRaisesRegex(ValueError, "в сводке"):
                verify_memory(folder, truncated, entries, 13)
            with self.assertRaisesRegex(ValueError, "по порядку"):
                verify_memory(folder, memo, entries[1:], 13)
