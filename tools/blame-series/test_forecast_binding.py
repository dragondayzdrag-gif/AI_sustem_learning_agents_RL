"""Проверка соответствия прогнозов именам, порядку, показателям и знаменателю."""
import unittest

from forecast_binding import HEADER, DIVIDER, table_forecasts, bind_forecasts
from forecast_errors import POINTS, DOCS
from protocol_memory import sections
from train_transfer import design


def source(n):
    return sections((DOCS / f"round-{n:03}-preregistration.md").read_text(encoding="utf-8"))[0]


class ForecastBindingTest(unittest.TestCase):
    def test_ten_original_sources_and_value_swaps(self):
        for n in range(21, 31):
            with self.subTest(n=n):
                rows = POINTS[n]
                text = source(n)
                self.assertEqual(bind_forecasts(n, text, {}, rows), rows)
                for col in range(3):
                    other = [list(r) for r in rows]
                    other[0][col], other[-1][col] = other[-1][col], other[0][col]
                    self.assertNotEqual(other[0][col], rows[0][col])
                    with self.assertRaisesRegex(ValueError, "не привязаны"):
                        bind_forecasts(n, text, {}, list(map(tuple, other)))

    def test_not_just_presence_of_numbers(self):
        # Прежняя проверка пропустила бы перестановку 84 и 86, а также замену 84 на 8.
        text = source(26)
        rows = POINTS[26]
        for x, y in ((86, 84), (8, 86)):
            bad = [("A", x, 85), ("B", y, 87), *rows[2:]]
            self.assertTrue(all(str(s) in text and str(l) in text for _, s, l in bad))
            with self.assertRaisesRegex(ValueError, "не привязаны"):
                bind_forecasts(26, text, {}, bad)

    def test_future_table_is_the_single_source(self):
        cfg = design(26)
        a, b = cfg["pair"]
        good = "\n".join((HEADER, DIVIDER, f"| {a} | 84 | 85 |", f"| {b} | 86 | 87 |"))
        self.assertEqual(bind_forecasts(31, good, cfg, None), [(a, 84, 85), (b, 86, 87)])
        for bad in (good.replace(a, b), good.replace(b, a), good.replace(b, "X/normalized:1.8"),
                    good.replace(" 85 ", " 145 "), good.replace(" 86 ", " −1 "), good + "\n\n" + good,
                    good.replace("84", "8.4"), HEADER, good.replace(DIVIDER, ""), good.splitlines()[0]):
            with self.subTest(text=bad), self.assertRaises(ValueError):
                table_forecasts(bad, cfg)
        with self.assertRaises(ValueError):
            table_forecasts(good, dict(cfg, starts=cfg["starts"][:2]))
        with self.assertRaises(ValueError):
            table_forecasts(good, dict(cfg, pair=[b, a]))

    def test_stray_rows_and_repeated_conditions(self):
        for n in range(31, 39):
            cfg = design(n)
            text = source(n)
            values = table_forecasts(text, cfg)
            tag = values[0][0]
            row = f"| {tag} | 0 | 144 |"
            for attempt in (row + "\n\n" + text, text + "\n\n" + row, text + "\n\n  " + row,
                            text + "\n\n" + row.strip("|"), text + "\n\n" + row.replace(tag, "X")):
                with self.subTest(n=n), self.assertRaises(ValueError):
                    table_forecasts(attempt, cfg)
            for k, size in (("trainingSeeds", 6), ("starts", 3), ("maps", 8)):
                repeated = [cfg[k][-1]] * size
                with self.subTest(n=n, field=k), self.assertRaises(ValueError):
                    table_forecasts(text, dict(cfg, **{k: repeated}))
            self.assertEqual(values, table_forecasts(text + "\n\nДополнительное объяснение.", cfg))
