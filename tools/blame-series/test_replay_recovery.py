"""Синтетический архив и подмена дочернего процесса. Настоящие веса и dotnet не нужны."""
import csv
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import replay_recovery as rr


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")
    return rr.digest(path)


class ReplayTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.dll = self.root / "engine.dll"
        self.dll.write_bytes(b"synthetic-engine")
        self.work = self.root / "work"
        self.work.mkdir()
        self.packets = {}
        self.build(29)
        self.build(30)

    def build(self, n):
        base = self.root / f"round-{n:03}"
        origin = self.root / f"round-{n-4:03}"
        targets = 3 if n == 29 else 1
        cp = origin / "weights/A-seed941.gz"
        weights = {cp.name: save(cp, n)}
        defaults = dict(TargetCount=targets)
        source = save(origin / "registration/registration.json",
                      dict(round=n-4, steps=81920, weights=weights, defaults=defaults))
        save(origin / "status.json", dict(registration=source))
        dll = rr.digest(self.dll)
        design = dict(**rr.plan(n), defaults=defaults, dll=dll, sourceRegistration=source)
        design_sha = save(base / "registration/design.json", design)
        reg_sha = save(base / "registration/registration.json", dict(**design, designSha256=design_sha, weights=weights))
        save(base / "engine.json", dict(registration=reg_sha, dll=dll))
        rows = []
        for f, m in [(0, 29122001), (1, 29122026), (2, 29122051)]:
            for mode in ("normalized:1.8", "adaptive:1.8", "normalized:6", "uniform"):
                packet = []
                policy, _, arg = mode.partition(":")
                for start, tau in [(829201, 1000), (829223, 0), (829247, 20000)]:
                    active = policy == "adaptive"
                    recovery = (2000 if active else 2001) if tau == 1000 else 0
                    data = dict(family=f, mapSeed=m, start=start, policySeed=start+220029,
                                recoveryPause=1000, actionRepeat=1, pauseStep=tau, recoveryStep=recovery,
                                targetCount=targets, prefixSha256="a"*64, traceSha256=("b" if recovery else "a")*64,
                                checkpointSha256=weights[cp.name], stationarySteps=0, maxStationaryRun=0,
                                stationaryTail=0, captures=1, first128=0, after128=1, tailCaptures=0)
                    hot = dict(hotSteps=1000 if active and recovery else 0, hotSwitches=int(active and bool(recovery)),
                               hotCaptures=int(active and bool(recovery)))
                    bins = [int(i == (recovery - 1) // 500) for i in range(40)]
                    rows.append(dict(arm="uniform" if not arg else "A/" + mode, trainSeed=941 if arg else 0,
                                     **data, **hot, bins=" ".join(map(str, bins))))
                    case = dict(**data, policy=policy, temperature=float(arg) if arg else None,
                                basePolicySeed=220029, horizon=20000, checkpointStep=81920,
                                windows=[dict(captures=x) for x in bins])
                    if active:
                        case.update(hot, patience=1000, hotTemperature=6)
                    packet.append(case)
                path = base / "raw" / f"A-seed941-{mode.replace(':', '-')}-f{f}-m{m}.json"
                sha = save(path, packet)
                path.with_suffix(".sha256").write_text(sha, encoding="ascii")
                self.packets[targets, f, mode] = packet
        # Остальные строки нужны только для проверки объёма таблицы и уникальности ключей.
        rows.extend(dict(rows[0], trainSeed=i+2000) for i in range(1332 - len(rows)))
        table = base / "results/cases.csv"
        table.parent.mkdir()
        with table.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=rows[0])
            writer.writeheader()
            writer.writerows(rows)
        save(base / "verification.json", {"cases.csv": rr.digest(table)})

    def fake_eval(self, cmd, **kwargs):
        self.assertEqual(cmd[:3], ["dotnet", str(self.dll), "eval"])
        opts = dict(zip(cmd[3::2], cmd[4::2], strict=True))
        self.assertEqual(opts["--recovery-pause"], "1000")
        self.assertEqual(opts["--starts"], "829201,829223,829247")
        self.assertEqual(opts["--policy-seed"], "220029")
        self.assertEqual(opts["--steps"], "20000")
        self.assertEqual(kwargs["env"]["DOTNET_PROCESSOR_COUNT"], "1")
        self.assertTrue(kwargs["check"])
        policy = opts["--policy"]
        if policy == "adaptive":
            self.assertEqual((opts["--hot-temperature"], opts["--patience"]), ("6", "1000"))
        else:
            self.assertNotIn("--hot-temperature", opts)
        mode = policy if policy == "uniform" else policy + ":" + opts["--temperature"]
        packet = self.packets[int(opts["--target-count"]), int(opts["--family"]), mode]
        self.assertEqual(int(opts["--seed"]), packet[0]["mapSeed"])
        self.assertEqual(rr.digest(Path(opts["--checkpoint"])), packet[0]["checkpointSha256"])
        save(Path(opts["--out"]), packet)

    def replay(self, n):
        with patch.object(rr.subprocess, "run", side_effect=self.fake_eval) as runner:
            result = rr.replay(n, "dotnet", self.dll, rr.digest(self.dll), self.work, self.root, self.root)
            self.assertEqual(runner.call_count, 12)
            return result

    def test_both_densities_and_boundary(self):
        for n in (29, 30):
            result = self.replay(n)
            self.assertEqual(result["cases"], 36)
            self.assertEqual(result["primarySample"], dict(eligible=2, control=0, adaptive=2))

    def test_mismatch_inside_window_and_hashes(self):
        case = self.packets[3, 0, "normalized:1.8"][0]
        for field, value in [("pauseStep", 1001), ("recoveryStep", 2002),
                             ("traceSha256", "d" * 64), ("prefixSha256", "e" * 64)]:
            with self.subTest(field=field), patch.dict(case, {field: value}), self.assertRaisesRegex(ValueError, field):
                self.replay(29)

    def test_unexported_raw_field(self):
        self.packets[3, 0, "normalized:1.8"][0]["windows"][0]["score"] = -1
        with self.assertRaisesRegex(ValueError, "пакет отличается"):
            self.replay(29)

    def test_existing_report_untouched(self):
        destination = self.work / "audit.json"
        destination.write_bytes(b"keep")
        with patch("sys.argv", ["replay_recovery.py", str(self.dll), "--out", str(destination)]), \
                patch.object(rr.shutil, "which", return_value="dotnet"), patch.object(rr, "replay") as run:
            with self.assertRaisesRegex(ValueError, "Нужен новый JSON"):
                rr.main()
            run.assert_not_called()
        self.assertEqual(destination.read_bytes(), b"keep")

    def test_published_csv(self):
        public = self.root / "review-030"
        public.mkdir()
        source = self.root / "round-030"
        (public / "registration.json").write_bytes((source / "registration/registration.json").read_bytes())
        csv_path = public / "Заезды.csv"
        csv_path.write_bytes((source / "results/cases.csv").read_bytes())
        self.assertTrue(self.replay(30)["publicCsvChecked"])
        csv_path.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "Опубликованные"):
            self.replay(30)

    def test_tampering(self):
        folder = self.root / "round-029"
        for file in ("engine.json", "registration/design.json", "results/cases.csv",
                     "raw/A-seed941-normalized-1.8-f0-m29122001.sha256", "../round-025/weights/A-seed941.gz"):
            path = folder / file
            old = path.read_bytes()
            path.write_bytes(b"{}")
            with self.subTest(file=file), self.assertRaises((ValueError, KeyError)):
                self.replay(29)
            path.write_bytes(old)


if __name__ == "__main__":
    unittest.main()
