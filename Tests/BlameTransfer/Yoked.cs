using System.Collections;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using TanksAI.Core;

internal static partial class TransferTests
{
    private static void VerifyYoked(float[] q, float[] flat)
    {
        // Маленькая арена с тремя целями и равными Q даёт контроль без длинных пауз.
        VerifyYokedTriplet(1, q, 256);
        VerifyYokedTriplet(3, flat, 128);
    }

    private static void VerifyYokedTriplet(int count, float[] q, int side)
    {
        int[] starts = [5, -3, 100];
        var settings = Profile();
        settings.Width = settings.Height = side;
        settings.TargetCount = count;
        settings.EvaluationActionRepeat = 1;
        string checkpoint = $"yoked-{count}.gz";
        using (var engine = new TrainingEngine(settings, net =>
        {
            foreach (var block in net.ParameterBlocks) Array.Clear(block.Value);
            q.CopyTo(net.ParameterBlocks[^1].Value.AsSpan()[^q.Length..]);
        }, initialSteps: 42))
        using (var file = new FileStream(checkpoint, FileMode.CreateNew))
            file.Write(engine.Checkpoint());
        string[] common = ["--checkpoint", checkpoint, "--family", "-1", "--seed", "17",
            "--starts", string.Join(",", starts), "--policy-seed", BaseSeed.ToString(), "--steps", "20000",
            "--temperature", "1.8", "--hot-temperature", "6", "--patience", "1000",
            "--recovery-pause", "1000", "--target-count", count.ToString()];
        string[] adaptive = [.. common, "--policy", "adaptive"];
        string donor = RunCommand("eval", 0, [.. adaptive, "--record-masks", "1"]);
        var original = File.ReadAllBytes(donor);
        var rows = JsonNode.Parse(original).AsArray();
        var stripped = rows.DeepClone().AsArray();
        foreach (var row in stripped)
            foreach (string key in new[] { "hotMask", "captureMask", "multiCaptures" })
                Check(row.AsObject().Remove(key), $"Не записано поле {key}.");
        Check(Encoding.UTF8.GetBytes(stripped.ToJsonString()).SequenceEqual(
                File.ReadAllBytes(RunCommand("eval", 0, adaptive))),
            "Запись масок изменила обычную оценку adaptive.");

        string[] yoked = [.. common, "--policy", "yoked", "--yoked-from", donor];
        var recipients = Run(0, yoked);
        Check(rows.Count == 3 && recipients.Count == 3, "Неполная тройка заездов.");
        var schedule = new bool[3][];
        settings.EpisodeSteps = 20001;
        for (int i = 0; i < 3; i++)
            schedule[i] = CheckYokedReference(rows[i], settings, starts[i], q, null);
        for (int i = 0; i < 3; i++)
        {
            int next = (i + 1) % 3;
            var source = rows[next];
            var row = recipients[i];
            Check((int)row["donorStart"] == starts[next] && (string)row["donorFileSha256"] == Hash(original)
                && (string)row["donorTraceSha256"] == (string)source["traceSha256"]
                && (string)row["hotMask"] == (string)source["hotMask"]
                && (int)row["hotSteps"] == (int)source["hotSteps"]
                && (int)row["hotSwitches"] == (int)source["hotSwitches"],
                "Неверная привязка расписания к следующему старту.");
            CheckYokedReference(row, settings, starts[i], q, schedule[next]);
        }
        bool diverged = recipients.Zip(rows).Any(p => (string)p.First["traceSha256"] != (string)p.Second["traceSha256"]);
        if (count == 1)
        {
            Check(diverged && recipients.Any(row => (int)row["hotCaptures"] > (int)row["hotSwitches"]),
                "Не проверена работа по чужому расписанию после собственного захвата.");
            RejectYokedOptions(common, donor);
        }
        else
        {
            Check(!diverged && rows.All(row => (int)row["hotSteps"] == 0) &&
                rows.Any(row => row["multiCaptures"].AsArray().Count > 0),
                "Не проверены нулевой нагрев и несколько захватов за ход.");
            var defaults = Run(0, [.. common[..^2], "--policy", "yoked", "--yoked-from", donor]);
            Check(JsonNode.DeepEquals(defaults, recipients), "Не совпала плотность целей из снимка.");

            var repeated = rows.First(r => r["multiCaptures"].AsArray().Count > 0)["multiCaptures"].AsArray();
            repeated.Insert(0, repeated[0].DeepClone());
            using (var stream = new FileStream("duplicate-capture.json", FileMode.CreateNew))
                JsonSerializer.Serialize(stream, rows);
            Run(1, [.. yoked[..^1], "duplicate-capture.json"]);
        }
        Check(File.ReadAllBytes(donor).SequenceEqual(original), "Изменён входной файл донора.");
    }

    // Воспроизводим заезд с собственным RNG и известными постоянными Q. Для yoked из другого
    // эталонного заезда берётся лишь температура текущего хода. Маски CLI не участвуют.
    private static bool[] CheckYokedReference(JsonNode row, ExperimentSettings settings, int start,
                                             float[] q, bool[] schedule)
    {
        const int steps = 20000;
        var engine = new TankEnvironment(settings, start);
        int seed = unchecked(BaseSeed + start);
        var rng = new RandomSource(seed);
        var cold = Sampler(q, "normalized", 1.8, rng);
        var hot = Sampler(q, "normalized", 6, rng);
        var captures = new int[steps];
        var heated = new bool[steps];
        using var trace = new MemoryStream(24 * steps);
        using var writer = new BinaryWriter(trace);
        int remaining = 1000;
        for (int i = 0; i < steps; i++)
        {
            heated[i] = schedule == null ? remaining == 0 : schedule[i];
            int action = heated[i] ? hot() : cold();
            captures[i] = engine.Step(action).Captures;
            remaining = captures[i] > 0 ? 1000 : Math.Max(0, remaining - 1);
            writer.Write(i + 1);
            writer.Write(engine.Tank.X);
            writer.Write(engine.Tank.Y);
            writer.Write(engine.Snapshot().Direction);
            writer.Write(action);
            writer.Write(engine.Score);
        }

        static string Encode(bool[] bits)
        {
            var bytes = new byte[steps / 8];
            new BitArray(bits).CopyTo(bytes, 0);
            return Convert.ToBase64String(bytes);
        }
        var expected = JsonSerializer.SerializeToNode(new
        {
            start, targetCount = settings.TargetCount, policySeed = unchecked((uint)seed),
            policy = schedule == null ? "adaptive" : "yoked",
            traceSha256 = Hash(trace.ToArray()), captures = captures.Sum(),
            hotSteps = heated.Count(b => b), hotCaptures = captures.Where((_, i) => heated[i]).Sum(),
            hotSwitches = heated.Zip(heated.Skip(1)).Count(pair => !pair.First && pair.Second),
            hotMask = Encode(heated), captureMask = Encode(captures.Select(n => n > 0).ToArray()),
            multiCaptures = Enumerable.Range(0, steps).Where(i => captures[i] > 1).Select(i => new[] { i + 1, captures[i] })
        });
        AddRecoveryExpected(expected, captures, trace.ToArray(), 1000, 1);
        foreach (var field in expected.AsObject())
            Check(JsonNode.DeepEquals(field.Value, row[field.Key]),
                $"Расхождение {field.Key} у {row["policy"]}, старт {start}, целей {settings.TargetCount}.");
        return heated;
    }

    private static void RejectYokedOptions(string[] common, string donor)
    {
        void Reject(params string[] args)
        {
            string output = $"forbidden-yoked-{runs}.json";
            var (code, error) = InvokeCli(["eval", "--out", output, .. args]);
            Check(code != 0 && error.Length != 0 && !Path.Exists(output), $"Не отклонён сценарий {runs}.");
        }

        string[] yoked = [.. common, "--policy", "yoked", "--yoked-from", donor];
        Reject([.. common, "--policy", "yoked"]);
        Reject([.. common, "--policy", "adaptive", "--yoked-from", donor]);
        Reject([.. common, "--policy", "adaptive", "--record-masks", "0"]);
        Reject([.. yoked, "--record-masks", "1"]);
        string[] wrongRepeat = [.. common, "--policy", "adaptive", "--record-masks", "1"];
        wrongRepeat[1] = "network.gz";
        Reject(wrongRepeat);
        foreach (var (flag, value) in new[] {
            ("--starts", "5,-3"), ("--starts", "-3,5,100"), ("--starts", "5,-3,5"), ("--temperature", "1.9"),
            ("--steps", "19999"), ("--hot-temperature", "7"), ("--patience", "999"), ("--recovery-pause", "999"),
            ("--seed", "18"), ("--policy-seed", "17"), ("--target-count", "3"), ("--checkpoint", "network.gz") })
        {
            var bad = yoked.ToArray();
            bad[Array.IndexOf(bad, flag) + 1] = value;
            Reject(bad);
        }
        Reject([.. yoked[..2], "--maps", "1:17,2:17", .. yoked[6..]]);
        Check(InvokeCli(["eval", "--out", donor, .. yoked]).Code != 0, "Допущена перезапись донора.");

        string text = File.ReadAllText(donor);
        void RejectJson(string invalid)
        {
            string path = $"damaged-yoked-{runs}.json";
            using (var stream = new FileStream(path, FileMode.CreateNew))
                stream.Write(Encoding.UTF8.GetBytes(invalid));
            Reject([.. yoked[..^1], path]);
        }
        RejectJson(text.Insert(2, "\"start\":5,"));
        RejectJson(text[..^1]);
        var noncanonical = JsonNode.Parse(text);
        noncanonical[0]["hotMask"] = (string)noncanonical[0]["hotMask"] + "\n";
        RejectJson(noncanonical.ToJsonString());
        foreach (var key in new[] { "checkpointSha256", "policySeed", "actionRepeat", "pauseStep", "recoveryStep",
            "hotCaptures", "hotSteps", "hotSwitches", "captureMask", "hotMask", "multiCaptures", "windows" })
        {
            var data = JsonNode.Parse(text);
            var row = data[2];
            if (key is "captureMask" or "hotMask")
            {
                var bytes = Convert.FromBase64String((string)row[key]);
                bytes[0] ^= 1;
                row[key] = Convert.ToBase64String(bytes);
            }
            else if (key == "multiCaptures") row[key] = JsonNode.Parse("[[1,2]]");
            else if (key == "windows") row[key].AsArray()[^1]["captures"] = -1;
            else if (key == "checkpointSha256") row[key] = new string('0', 64);
            else row[key] = (long)row[key] + 1;
            RejectJson(data.ToJsonString());
        }
    }
}
