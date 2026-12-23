"""Синтетические проверки отбора сетей с одинаковым бюджетом."""
import copy
from contextlib import chdir
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from paired_training import group_stats
from short_probe import (check_design, check_receipt, decisions, probe_maps, receipt, run_screen,
                         selection_outcomes, validate_packet, validate_screen)
from train_transfer import design
from transfer_round import save, digest, validate_case


def configured(number=25):
    cfg = design(number)
    cfg.update(round=number, designSha256="03" * 32, weights={
        f"{g}-seed{s}.gz": "02" * 32 for g, s in product(cfg["groups"], cfg["trainingSeeds"])})
    return cfg


def make_packet(cfg, model, steps, *args):
    probe = cfg["probe"]
    rows = []
    for (f, m), start in product(probe_maps(probe, steps), probe["starts"]):
        count = steps // 500
        windows = [dict(fromStep=i * 500 + 1, toStep=i * 500 + 500, captures=1, score=i + 1,
                        stationarySteps=2, maxStationaryRun=2) for i in range(count)]
        rows.append(dict(family=f, mapSeed=m, start=start, horizon=steps, policy="normalized",
                         epsilon=None, temperature=1.8, basePolicySeed=probe["policySeed"],
                         policySeed=probe["policySeed"] + start, checkpointStep=cfg["steps"],
                         checkpointSha256="02" * 32, traceSha256="01" * 32,
                         captures=count, first128=1, after128=count - 1, tailWindow=steps, tailCaptures=count,
                         stationarySteps=2 * count, maxStationaryRun=2, stationaryTail=0, windows=windows,
                         targetCount=cfg["defaults"]["TargetCount"]))
    return dict(model=model, steps=steps, wallMs=1, cases=rows)


def geometry(cfg):
    probe = cfg["probe"]
    good = [[0, 25122501 + i] for i in range(4)] + probe["maps"]
    maps = [[i // 24, 25122501 + i] for i in range(72)]
    count = cfg["defaults"]["TargetCount"]
    return dict(first=25122501, pool=24, perFamily=4, starts=probe["starts"], targetCount=count, selected=good,
                rejected=[m for f, m in maps if [f, m] not in good],
                results=[dict(family=f, mapSeed=m, start=s, initial=count, unreachable=int([f, m] not in good))
                         for (f, m), s in product(maps, probe["starts"])])


class ScreeningTest(unittest.TestCase):
    def test_short_first_balanced_per_profile_position_and_seed(self):
        from short_probe import screen_order
        for n in (37, 38):
            cfg = configured(n)
            plan = list(screen_order(cfg))
            self.assertEqual(len(plan), 24)
            self.assertEqual({name + ".gz" for name, _ in plan}, set(cfg["weights"]))
            self.assertTrue(all(sorted(order) == [2, 3] for _, order in plan))
            def short_first(rows):
                return sum(order[0] == 2 for _, order in rows)
            for i, group in enumerate("ABCD"):
                self.assertEqual(short_first(plan[i::4]), 3)
                self.assertEqual(short_first(row for row in plan if row[0].startswith(group)), 3)
            for j in range(0, 24, 4):
                self.assertEqual(short_first(plan[j:j+4]), 2)

    def test_paired_cost_and_task_guard(self):
        from repeat_cost import joint_cost
        x, y = configured(25), configured(26)
        x["trainMs"] = {f"A-seed{s}": 10 for s in x["trainingSeeds"]}
        y["trainMs"] = {**x["trainMs"], **{f"B-seed{s}": 8 for s in y["trainingSeeds"]}}
        screen = {"500": dict(criterionMet=True, meanGain=2), "2000": dict(criterionMet=False, meanGain=1)}
        first = dict(metrics={"A/normalized:1.8": dict(by_family=[2, 2, 2]), "uniform": dict(by_family=[1, 1, 1])},
                     primary={"A": dict(totals=[2] * 6)}, screen=screen)
        second = dict(comparisons={"B": dict(criterionMet=True)}, screen=copy.deepcopy(screen))
        out = joint_cost(x, y, first, second)
        self.assertEqual(out["medianCost"], .90)
        self.assertTrue(out["criterionMet"] and out["screen500LargerGain"] and out["screen500Transfers"])
        self.assertFalse(out["screen2000Transfers"])
        second["screen"]["500"]["meanGain"] = 1
        self.assertFalse(joint_cost(x, y, first, second)["screen500LargerGain"])
        for s in (941, 942, 943):
            y["trainMs"][f"B-seed{s}"] = 9
        self.assertFalse(joint_cost(x, y, first, second)["criterionMet"])
        with self.assertRaises(ValueError):
            joint_cost(x, dict(y, samplingSeeds={}), first, second)

    def test_isolation(self):
        for n in (25, 26):
            cfg = configured(n)
            geo = geometry(cfg)
            check_design(cfg, geo)
            for key, x in [("maps", cfg["probe"]["maps"]), ("starts", cfg["probe"]["starts"]),
                           ("policySeed", cfg["probe"]["policySeed"] + 100000)]:
                with self.assertRaises(ValueError):
                    check_design(dict(cfg, **{key: x}), geo)
            for key, x in [("targetCount", 2), ("results", geo["results"][:-1]),
                           ("selected", geo["selected"][::-1]), ("rejected", [])]:
                with self.assertRaises(ValueError):
                    check_design(cfg, dict(geo, **{key: x}))

    def test_separate_horizons_and_tampering(self):
        for h in (500, 2000):
            cfg = configured()
            p = make_packet(cfg, "A-seed941", h)
            self.assertEqual(validate_packet(cfg, "A-seed941", h, p), 24)
            r = p["cases"][0]
            with self.assertRaises(ValueError):
                validate_case(r, h)
            for k, v in [("checkpointSha256", "00" * 32), ("checkpointStep", 0), ("policySeed", r["start"]),
                         ("basePolicySeed", 1), ("temperature", 1.5), ("targetCount", 1), ("mapSeed", 2),
                         ("horizon", 20000), ("tailWindow", 5000), ("tailCaptures", 9), ("hotSteps", 1)]:
                bad = dict(p, cases=[dict(r, **{k: v})] + p["cases"][1:])
                with self.assertRaises(ValueError, msg=k):
                    validate_packet(cfg, "A-seed941", h, bad)
            for bad in [dict(p, cases=p["cases"][:-1]), dict(p, cases=p["cases"][::-1]), dict(p, wallMs=float("nan"))]:
                with self.assertRaises(ValueError):
                    validate_packet(cfg, "A-seed941", h, bad)

    def test_chosen_by_score_then_seed_and_prefix(self):
        cfg = configured()
        cfg["trainingSeeds"].reverse()
        packets = {m: {str(h): make_packet(cfg, m, h) for h in (500, 2000)}
                   for m in (key[:-3] for key in cfg["weights"])}
        self.assertEqual(decisions(cfg, packets)["chosen"]["500"], dict.fromkeys("ABCD", 941))
        r = packets["D-seed942"]["500"]["cases"][-1]
        r.update(captures=2, after128=1, tailCaptures=2)
        r["windows"][0].update(score=2, captures=2)
        result = decisions(cfg, packets)
        self.assertEqual(result["chosen"]["500"]["D"], 942)
        self.assertEqual(result["chosen"]["2000"]["D"], 941)
        packets["A-seed941"]["500"]["cases"][0].update(first128=0, after128=1)
        with self.assertRaises(ValueError):
            decisions(cfg, packets)

    def test_outcome_denominators(self):
        cfg = configured()
        cfg["probeDecisions"] = dict(chosen={"500": dict.fromkeys("ABCD", 941), "2000": dict.fromkeys("ABCD", 942)})
        arms = {g + "/normalized:1.8": [
            dict(family=1, trainSeed=s, captures=11 if s == 941 else 9, tailCaptures=3, bins=[1] * 40)
            for s in cfg["trainingSeeds"] for _ in range(24)] for g in cfg["groups"]}
        def calc():
            stats = {k[0]: group_stats(v, cfg) for k, v in arms.items()}
            return selection_outcomes(arms, stats, cfg)
        out = calc()
        self.assertAlmostEqual(out["500"]["ratio"], 66 / 56)
        self.assertTrue(out["500"]["criterionMet"])
        self.assertFalse(out["2000"]["criterionMet"])
        for r in arms["A/normalized:1.8"][:6]:
            r["tailCaptures"] = 0
        self.assertAlmostEqual(calc()["500"]["lateGain"], -30 / 576)
        self.assertFalse(calc()["500"]["criterionMet"])
        arms["A/normalized:1.8"][0]["tailCaptures"] = 2
        self.assertTrue(calc()["500"]["criterionMet"])
        for r in arms["A/normalized:1.8"][:6]:
            r["bins"] = [0] * 40
        self.assertAlmostEqual(calc()["500"]["activeGain"], -30 / 576)
        self.assertFalse(calc()["500"]["criterionMet"])

    def test_registration_receipt_and_database(self):
        cfg = configured(26)
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            dll = folder / "test.bin"
            dll.write_bytes(b"test")
            geo = folder / "screen-selection.json"
            save(geo, geometry(cfg))
            cfg.update(probeGeometry=digest(geo), dll=digest(dll))
            def synthetic(cfg, folder, model, steps, dotnet, dll):
                dst = folder / f"screen/{model}-{steps}.json"
                packet = make_packet(cfg, model, steps)
                save(dst, packet)
                dst.with_suffix(".sha256").write_text(digest(dst), encoding="ascii")
                return packet
            with patch("short_probe.collect", side_effect=synthetic):
                verified = run_screen(cfg, folder, None, dll)
            save(folder / "registration/registration.json", verified)
            with chdir(folder):
                self.assertEqual(validate_screen(verified, Path("."), local=True)["decisions"],
                                 verified["probeDecisions"])
            self.assertEqual(run_screen(cfg, folder, None, dll), verified)
            with patch("short_probe.DOCS", folder):
                save(folder / "picks-026.json", receipt(verified))
                check_receipt(verified)
                with self.assertRaises(ValueError):
                    check_receipt(dict(verified, probeReport="00" * 32))
            bad = copy.deepcopy(verified)
            bad["probeDecisions"]["chosen"]["500"]["A"] = 945
            with self.assertRaises(ValueError):
                validate_screen(bad, folder, local=True)
            with (folder / "screen/probes.sqlite3").open("ab") as out:
                out.write(b"changed")
            with self.assertRaises(ValueError):
                validate_screen(verified, folder, local=True)


if __name__ == "__main__":
    unittest.main()
