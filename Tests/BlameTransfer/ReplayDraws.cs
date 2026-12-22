using System.Text.Json.Nodes;
using TanksAI.Core;

internal static partial class TransferTests
{
    private const string DrawsFlag = "--replay-draws-per-step";

    // Эталон не знает ни размера минибатча, ни частоты обновлений. После выбора действия
    // каждый переход расходует ровно N чисел независимо от того, была ли выборка из replay.
    private static ulong ReservedState(ExperimentSettings p, int steps, int? seed, int draws)
    {
        using var baseline = seed.HasValue ? null : new TrainingEngine(p);
        var rng = seed.HasValue ? new RandomSource(seed.Value) : Generator(baseline);
        int explored = 0;
        for (int i = 0; i < steps; i++)
        {
            double probability = p.Policy == ActionPolicy.FixedRandom ? p.RandomProbability :
                p.EpsilonEnd + (p.EpsilonStart - p.EpsilonEnd) * Math.Max(0, 1 - (double)i / p.EpsilonDecaySteps);
            if (probability > 0 && rng.Unit() < probability)
            {
                rng.NextUInt();
                explored++;
            }
            for (int j = 0; j < draws; j++) rng.NextUInt();
        }
        if (steps >= 32) Check(explored > 0 && explored < steps, "Не проверены обе ветви исследования.");
        return StateOf(rng);
    }

    private static void VerifyReplayDraws(string[] common, string checkpoint)
    {
        const int seed = -23, reserve = 32;
        var p = Profile();
        p.NStep = 1;
        p.WarmupSteps = 32;
        p.EpsilonStart = 0.875f;
        p.EpsilonEnd = 0.125f;
        p.EpsilonDecaySteps = 64;
        var states = new Dictionary<int, ulong>();
        foreach (bool per in new[] { true, false })
        foreach (var (batch, every) in new[] { (32, 4), (16, 4), (32, 8) })
        {
            p.PrioritizedReplay = per;
            p.BatchSize = batch;
            p.TrainEvery = every;
            TrainingResult prefix = null;
            foreach (int step in new[] { 1, 31, 32, 33, 49, 64 })
            {
                var result = Train(p, step, seed, draws: reserve);
                states.TryAdd(step, result.State);
                Check(states[step] == result.State, $"Поток зависит от параметров replay на шаге {step}.");
                if (step == 49) prefix = result;
                if (step != 64) continue;
                var resumed = Train(p, 64, parent: prefix.Checkpoint, draws: reserve);
                Check(File.ReadAllBytes(resumed.Checkpoint).SequenceEqual(File.ReadAllBytes(result.Checkpoint)),
                    $"Продолжение с резервом изменило состояние для пакета {batch}, интервала {every}, PER={per}.");
            }
        }

        p.BatchSize = 16;
        p.GradientSteps = 2;
        p.Policy = ActionPolicy.LinearRandom;
        Check(Train(p, 64, seed, draws: reserve).State == states[64], "Два обновления изменили поток.");
        p.Policy = ActionPolicy.FixedRandom;
        p.RandomProbability = 0.375f;
        Train(p, 33, draws: 1024);
        var source = Train(p, 49, seed, draws: reserve);
        CheckReplayMetadata(p, source);

        string[] input = ["--settings", source.Profile, "--steps", "64", DrawsFlag];
        foreach (string value in new[] { "-1", "0", "1025", "1.5", "NaN", "2147483648" })
            RunCommand("train", 2, [.. input, value]);
        RunCommand("train", 2, input);
        RunCommand("train", 2, [.. input, "32", DrawsFlag, "32"]);
        RunCommand("train", 1, [.. input, "31"]);
        RunCommand("train", 2, [.. input, "32", "--sampling-seed", "1", "--checkpoint", source.Checkpoint]);
        Run(2, [.. common, "--checkpoint", checkpoint, "--steps", "1", "--start", "1", "--policy", "greedy",
            DrawsFlag, "32"]);
        foreach (Action<ExperimentSettings> change in new Action<ExperimentSettings>[]
        {
            s => s.Noisy = true, s => s.Device = TrainingDevice.GPU,
            s => s.Policy = ActionPolicy.Greedy, s => s.Policy = ActionPolicy.Softmax
        })
        {
            var invalid = p.Copy();
            change(invalid);
            RunCommand("train", 1, "--settings", WriteProfile(invalid), "--steps", "1", DrawsFlag, "32");
        }
    }

    private static void CheckReplayMetadata(ExperimentSettings p, TrainingResult source)
    {
        string original = Path.Combine(Path.GetDirectoryName(source.Checkpoint), "summary.json");
        string originalJson = File.ReadAllText(original);
        string hash = Hash(File.ReadAllBytes(source.Checkpoint));
        string CopyWithSummary(string json)
        {
            string dir = Directory.CreateDirectory($"metadata-{runs + 1}").FullName;
            string copy = Path.Combine(dir, "checkpoint.gz");
            File.Copy(source.Checkpoint, copy);
            if (json != null)
            {
                using var writer = new StreamWriter(new FileStream(Path.Combine(dir, "summary.json"), FileMode.CreateNew));
                writer.Write(json);
            }
            return copy;
        }
        void Reject(string path, string value = "32")
        {
            string[] mode = value == null ? [] : [DrawsFlag, value];
            RunCommand("train", 1, ["--settings", source.Profile, "--steps", "64", "--checkpoint", path, .. mode]);
        }
        Reject(source.Checkpoint, null);
        Reject(source.Checkpoint, "33");
        string missing = CopyWithSummary(null);
        Reject(missing);
        Train(p, 64, parent: missing);
        string wrong = originalJson.Replace(hash, new string('0', 64));
        Reject(CopyWithSummary(wrong));
        foreach (string key in new[] { "replayDrawsPerStep", "extraReplayDraws" })
        {
            var partial = JsonNode.Parse(wrong).AsObject();
            partial.Remove(key);
            Reject(CopyWithSummary(partial.ToJsonString()), null);
        }
        var bad = JsonNode.Parse(originalJson).AsObject();
        bad["replayDrawsPerStep"] = "32";
        Reject(CopyWithSummary(bad.ToJsonString()));
        bad.Remove("replayDrawsPerStep");
        Reject(CopyWithSummary(bad.ToJsonString()));
        Reject(CopyWithSummary(bad.ToJsonString()), null);
        Reject(CopyWithSummary(originalJson.Insert(1, "\"replayDrawsPerStep\":32,")));
        Reject(CopyWithSummary(originalJson.Insert(1, "\"checkpointSha256\":\"other\",")));
        Reject(CopyWithSummary(originalJson.Insert(originalJson.Length - 1, ",\"checkpointSha256\":\"other\"")), null);

        string linked = CopyWithSummary(null);
        string link = Path.Combine(Path.GetDirectoryName(linked), "summary.json");
        try
        {
            File.CreateSymbolicLink(link, original);
            try { Reject(linked); }
            finally
            {
                if (new FileInfo(link).LinkTarget == original) File.Delete(link);
            }
        }
        catch (IOException error) when (OperatingSystem.IsWindows() && (error.HResult & 0xffff) == 1314)
        {
            Console.WriteLine("Проверка ссылки пропущена. Нет права на создание символических ссылок.");
        }
        Check(originalJson == File.ReadAllText(original) && hash == Hash(File.ReadAllBytes(source.Checkpoint)),
            "Проверка метаданных изменила исходную точку или сводку.");
    }
}
