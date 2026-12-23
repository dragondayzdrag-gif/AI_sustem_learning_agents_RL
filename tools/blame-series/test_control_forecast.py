"""Контроль A. Реальные таблицы только до 026, более новые форматы проверяются на синтетике."""
from copy import deepcopy
import json
import unittest
from unittest.mock import patch

import control_forecast as cf
from forecast_binding import HEADER, DIVIDER


class ControlForecastTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = cf.report(26)

    def test_primary_data(self):
        r = self.report
        self.assertEqual(r["missingHistory"], [19, 20])
        self.assertEqual(r["missingRegistered"], [])
        self.assertEqual(r["pairs"], 3)
        self.assertEqual([x["number"] for x in r["rows"]], [19, 20, 23, 24, 25, 26])
        for x, total, late in zip(r["rows"], [26312, 11723, 18211, 9877, 12926, 8179],
                                  [89, 91, 86, 56, 56, 35], strict=True):
            self.assertAlmostEqual(x["actual"]["mean"], total / 144)
            self.assertEqual(x["actual"]["late"], late)
        three = r["nextForecasts"]["three"]
        one = r["nextForecasts"]["one"]
        self.assertEqual(three["sources"], [19, 23, 25])
        self.assertEqual(one["sources"], [20, 24, 26])
        self.assertAlmostEqual(three["mean"], (26312 + 18211 + 12926) / 432)
        self.assertAlmostEqual(one["mean"], (11723 + 9877 + 8179) / 432)
        self.assertEqual(three["late"], 77)
        self.assertAlmostEqual(one["late"], 182 / 3)
        json.dumps(r, allow_nan=False)

    def test_matched_errors_only(self):
        c = self.report["comparison"]
        self.assertEqual(c["rounds"], [23, 24, 25, 26])
        self.assertAlmostEqual(c["baseline"]["mean"]["mae"], 38.02690972222)
        self.assertAlmostEqual(c["registered"]["mean"]["mae"], 34.34548611111)
        self.assertEqual(c["baseline"]["late"]["bias"], -27)
        self.assertEqual(c["registered"]["late"]["mae"], 29.25)
        self.assertEqual(c["baseline"]["latePP"]["mae"], 18.75)
        self.assertEqual(self.report["byTask"]["three"]["rounds"], [23, 25])
        first = cf.report(20)
        self.assertIsNone(first["nextForecasts"]["one"]["previousErrors"])
        self.assertIsNone(first["comparison"]["registered"])
        with self.assertRaises(ValueError):
            cf.predict(self.report["rows"])

    def test_whole_pairs_no_lookahead(self):
        events = []
        predict = cf.predict
        read = cf.read_control

        def prefix(history):
            events.append(tuple(r["number"] for r in history))
            return predict(history)

        def observed(n, docs):
            events.append(n)
            data = read(n, docs)
            if n == 23:
                data.update(actual=dict(mean=0, late=0), registered=None)
            return data

        with patch.object(cf, "read_control", observed), patch.object(cf, "predict", prefix):
            result = cf.report(24)
        self.assertEqual(events, [(), (), 19, 20, (19,), (20,), 23, 24, (19, 23), (20, 24)])
        self.assertEqual(result["rows"][2]["forecast"], self.report["rows"][2]["forecast"])
        self.assertEqual(result["missingRegistered"], [23])
        self.assertEqual(result["comparison"]["rounds"], [24])
        self.assertEqual(result["nextForecasts"]["three"]["previousErrors"]["late"]["mae"], 89)
        with self.assertRaises(ValueError):
            cf.report(25)
        with self.assertRaises(ValueError):
            cf.read_control(21)
        with patch.object(cf, "read_control", side_effect=FileNotFoundError(2, "нет", "Заезды.csv")):
            with self.assertRaisesRegex(ValueError, "019–020.*Заезды.csv"):
                cf.report(20)

    def test_no_substitution_for_fixed_control(self):
        text = ("ожидаю средний счёт 165 у полного отбора, 148 у раннего и 154 при первом исключении "
                "только на половине. Поздних успехов из 144 соответственно 92, 88, 90.")
        self.assertIsNone(cf._registered(27, text, {}))
        cfg = dict(pair=[cf.ARM, "D/normalized:1.8"], trainingSeeds=list(range(6)),
                   starts=[1, 2, 3], maps=[[1, i] for i in range(8)])
        table = "\n".join((HEADER, DIVIDER, "| A/normalized:1.8 | 150 | 72 |", "| D/normalized:1.8 | 85 | 43 |"))
        self.assertEqual(cf._registered(33, table, cfg), dict(mean=150, late=72))
        with self.assertRaises(ValueError):
            cf._registered(33, table.replace("A/", "B/"), cfg)
        with self.assertRaises(ValueError):
            cf._registered(19, "ожидаю 150, 90", {})

    def test_repeated_weights_or_sets(self):
        data = [cf.read_control(n) for n in (19, 20, 23, 24)]
        for k in ("checkpointSha256", "weightsSha256", "seeds", "sampling", "maps", "starts"):
            pair = deepcopy(data[2:])
            for entry in pair:
                entry[k][0] = data[0][k][0]
            with self.assertRaises(ValueError):
                cf._validate_pair(pair, data[:2])
        data[1]["weightsSha256"][1] = data[0]["weightsSha256"][0]
        with self.assertRaises(ValueError):
            cf._validate_pair(data[:2], [])

    def test_profile_and_geometry(self):
        folder = cf.DOCS / "review-023"
        cfg = cf.read_json(folder / "registration.json")
        for changes in (dict(sourceRound=19), dict(baseProfile="1" * 64), dict(batchPlans={"A": "32-16"}),
                        dict(defaults=dict(cfg["defaults"], WarmupSteps=1024)),
                        dict(profiles=dict(A=dict(HiddenLayers=[64, 64], BatchSize=16)))):
            with self.assertRaises(ValueError):
                cf._conditions(23, dict(cfg, **changes))
        layout = cf.read_json(folder / "Отбор карт.json")
        layout["results"].pop()
        with self.assertRaises(ValueError):
            cf._geometry(cfg, layout)

    def test_monitor_only_equivalent_control(self):
        previous = cf.report(34)
        extended = cf.report(36)
        self.assertEqual(extended["rows"][:-2], previous["rows"])
        for i, task in enumerate(("three", "one")):
            row = extended["rows"][12+i]
            self.assertEqual(row["forecast"], previous["nextForecasts"][task])
            self.assertEqual(row["registered"], {k: round(row["forecast"][k]) for k in ("mean", "late")})
            folder = cf.DOCS / f"review-{35+i:03}"
            cfg = cf.read_json(folder / "registration.json")
            for bad in (dict(explorationModes={"A": "pause128", "B": "monitor"}),
                        dict(profiles=dict(cfg["profiles"], A=dict(cfg["profiles"]["A"], Notes="")))):
                with self.assertRaises(ValueError):
                    cf._conditions(35+i, dict(cfg, **bad))
            cfg["routingReceipt"]["A-seed1341"]["swaps"] = 1
            with self.assertRaises(ValueError):
                cf._training(cfg, folder)


if __name__ == "__main__":
    unittest.main()
