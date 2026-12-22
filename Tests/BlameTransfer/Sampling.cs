using System.Reflection;
using System.Text.Json.Nodes;
using TanksAI.Core;

internal static partial class TransferTests
{
    private sealed record TrainingResult(string Profile, string Checkpoint, ulong State);

    // Восстанавливаем точку через штатный API, не привязываясь к смещению поля в gzip.
    private static RandomSource Generator(TrainingEngine engine) =>
        (RandomSource)typeof(TrainingEngine).GetField("rng", BindingFlags.Instance | BindingFlags.NonPublic)
            .GetValue(engine);

    private static ulong StateOf(RandomSource source)
    {
        using var buffer = new MemoryStream();
        using var writer = new BinaryWriter(buffer);
        source.Write(writer);
        return BitConverter.ToUInt64(buffer.ToArray());
    }

    // Сравниваем всё состояние, включая среды, обе сети и replay, заменив лишь генератор у копии в памяти.
    private static byte[] WithoutGenerator(string checkpoint)
    {
        using var copy = TrainingEngine.Restore(File.ReadAllBytes(checkpoint));
        using var reader = new BinaryReader(new MemoryStream(BitConverter.GetBytes(StateOf(new RandomSource(0)))));
        Generator(copy).Read(reader);
        return copy.Checkpoint();
    }

    private static ulong ExpectedState(ExperimentSettings profile, int steps, int seed)
    {
        // Профиль теста содержит один скрытый слой, одну среду и постоянную вероятность исследования.
        // Каждый слой NoisyNet берёт по нормальной величине для каждого входа и выхода.
        var rng = new RandomSource(seed);
        int normals = profile.ObservationSize + 2 * profile.HiddenLayers.Single() + profile.ActionCount;
        void Noise()
        {
            if (profile.Noisy)
                for (int i = 0; i < normals; i++) rng.Normal();
        }
        for (int step = 1; step <= steps; step++)
        {
            if (!profile.Noisy && profile.EpsilonStart > 0 && rng.Unit() < profile.EpsilonStart)
                rng.Next(profile.ActionCount);
            Noise();
            if (step < 16 || step % 4 != 0) continue;
            Noise(); // Обучаемая сеть.
            Noise(); // Целевая сеть.
            for (int i = 0; i < profile.BatchSize; i++) rng.Unit();
        }
        return StateOf(rng);
    }

    private static string WriteProfile(ExperimentSettings settings)
    {
        string file = $"profile-{runs + 1}.json";
        using (var writer = new StreamWriter(new FileStream(file, FileMode.CreateNew))) writer.Write(settings.ToJson());
        return file;
    }

    private static TrainingResult Train(ExperimentSettings settings, int steps, int? seed = null, string parent = null,
                                        int? draws = null)
    {
        string file = WriteProfile(settings);
        string[] sampling = seed.HasValue ? ["--sampling-seed", seed.ToString()] : [];
        string[] resume = parent == null ? [] : ["--checkpoint", parent];
        string[] budget = draws.HasValue ? ["--replay-draws-per-step", draws.ToString()] : [];
        string directory = RunCommand("train", 0, ["--settings", file, "--steps", steps.ToString(),
            .. sampling, .. resume, .. budget]);
        var summary = JsonNode.Parse(File.ReadAllBytes(Path.Combine(directory, "summary.json"))).AsObject();
        string checkpoint = Path.Combine(directory, "checkpoint.gz");
        byte[] bytes = File.ReadAllBytes(checkpoint);
        using var engine = TrainingEngine.Restore(bytes);
        Check(summary.ContainsKey("samplingSeed") == seed.HasValue && (int?)summary["samplingSeed"] == seed,
            $"Неверное поле samplingSeed в сценарии {runs}.");
        // Во всех проверяемых профилях к концу прогрева уже накоплен полный пакет.
        int updates = Math.Max(0, steps / settings.TrainEvery - (settings.WarmupSteps - 1) / settings.TrainEvery)
            * settings.GradientSteps;
        Check((string)summary["checkpointSha256"] == Hash(bytes) && (int)summary["seed"] == settings.Seed &&
            engine.Settings.ToJson() == settings.ToJson() && engine.Steps == steps &&
            engine.Online.Updates == updates && (long)summary["totalUpdates"] == updates,
            $"Неверное состояние в сценарии {runs}.");
        ulong state = StateOf(Generator(engine));
        Check(summary.ContainsKey("replayDrawsPerStep") == draws.HasValue &&
            summary.ContainsKey("extraReplayDraws") == draws.HasValue, $"Неверные поля резерва в сценарии {runs}.");
        if (draws.HasValue)
        {
            using var previous = parent == null ? null : TrainingEngine.Restore(File.ReadAllBytes(parent));
            long first = previous?.Steps ?? 0, batches = updates - (previous?.Online.Updates ?? 0);
            long extra = (steps - first) * draws.Value - batches * settings.BatchSize;
            Check((long)summary["initialSteps"] == first && (long)summary["updates"] == batches &&
                (int)summary["replayDrawsPerStep"] == draws && (long)summary["extraReplayDraws"] == extra,
                $"Неверный расход резерва за сегмент в сценарии {runs}.");
            if (parent == null)
                Check(state == ReservedState(settings, steps, seed, draws.Value), $"Разошёлся резерв RNG в сценарии {runs}.");
        }
        else if (seed.HasValue)
            Check(state == ExpectedState(settings, steps, seed.Value), $"Разошёлся поток RNG в сценарии {runs}.");
        return new TrainingResult(file, checkpoint, state);
    }

    private static void VerifySampling(string[] common, string checkpoint)
    {
        const int seed = -23;
        var profile = Profile();
        profile.EpsilonStart = profile.EpsilonEnd = 0;
        var baseline = Train(profile, 1);
        var narrow = Train(profile, 1, seed);
        Check(WithoutGenerator(narrow.Checkpoint).SequenceEqual(WithoutGenerator(baseline.Checkpoint)),
            "При нулевом исследовании изменились данные помимо RNG.");
        profile.HiddenLayers = [13];
        var wide = Train(profile, 1, seed);
        Check(narrow.State == wide.State && wide.State == StateOf(new RandomSource(seed)),
            "Инициализация сети сдвинула поток выборки.");

        profile.EpsilonStart = profile.EpsilonEnd = 0.375f;
        wide = Train(profile, 48, seed);
        profile.HiddenLayers = [4];
        narrow = Train(profile, 48, seed);
        Check(narrow.State == wide.State, "Разные ширины сдвинули поток после девяти обновлений.");
        var prefix = Train(profile, 23, seed);
        var resumed = Train(profile, 48, parent: prefix.Checkpoint);
        Check(File.ReadAllBytes(resumed.Checkpoint).SequenceEqual(File.ReadAllBytes(narrow.Checkpoint)),
            "Возобновление без флага изменило контрольную точку.");
        var states = new HashSet<ulong> { narrow.State };
        foreach (int other in new[] { int.MinValue, 0, int.MaxValue })
            Check(states.Add(Train(profile, 48, other).State), "Разные семена дали один поток.");

        profile.BatchSize = 8;
        Check(Train(profile, 48, seed).State != narrow.State, "Дополнительные выборки replay не сдвинули RNG.");
        profile.BatchSize = 4;
        profile.Noisy = true;
        var noisy = Train(profile, 48, seed);
        profile.HiddenLayers = [13];
        Check(Train(profile, 48, seed).State != noisy.State, "Изменение размера шумового слоя не сдвинуло RNG.");

        string[] input = ["--settings", prefix.Profile, "--steps", "48", "--sampling-seed"];
        foreach (string value in new[] { "-2147483649", "2147483648", "1.5", "NaN", "1e2" })
            RunCommand("train", 2, [.. input, value]);
        RunCommand("train", 2, input);
        RunCommand("train", 2, [.. input, "0", "--sampling-seed", "1"]);
        RunCommand("train", 2, [.. input, "0", "--checkpoint", prefix.Checkpoint]);
        Run(2, [.. common, "--checkpoint", checkpoint, "--steps", "1", "--start", "1", "--policy", "greedy",
            "--sampling-seed", "0"]);
    }
}
