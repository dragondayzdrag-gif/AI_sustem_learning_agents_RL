using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using TanksAI.Core;

internal static class NightProgram
{
    private static int Main(string[] args)
    {
        try
        {
            switch (args.FirstOrDefault())
            {
                case "eval":
                case "pack":
                    return NightEvaluation.Run(args);
                case "self-check" when args.Length == 1:
                    CheckResume();
                    return 0;
                case "train" when args.Length == 6:
                    Train(args);
                    return 0;
                default:
                    throw new ArgumentException("Команды: train <settings.json> <previous.gz или -> <абсолютный шаг> <new.gz> <stats.json>, self-check, eval, pack.");
            }
        }
        catch (Exception error)
        {
            Console.Error.WriteLine(error);
            return 1;
        }
    }

    private static string Hash(byte[] bytes) =>
        Convert.ToHexString(SHA256.HashData(bytes)).ToLowerInvariant();

    // Порядок float32 соответствует блокам параметров релизной сети, без моментов Adam.
    private static string WeightHash(QNetwork network)
    {
        using var hash = IncrementalHash.CreateHash(HashAlgorithmName.SHA256);
        foreach (var block in network.ParameterBlocks)
            hash.AppendData(MemoryMarshal.AsBytes(block.Value.AsSpan()));
        return Convert.ToHexString(hash.GetHashAndReset()).ToLowerInvariant();
    }

    private static void CheckLoss(TrainingEngine engine)
    {
        if (!float.IsFinite(engine.LastLoss) || !float.IsFinite(engine.LastTdError))
            throw new InvalidDataException($"Неконечная потеря или TD-ошибка на шаге {engine.Steps}.");
    }

    private static void Train(string[] args)
    {
        string settingsPath = Path.GetFullPath(args[1]);
        string previous = args[2] == "-" ? null : Path.GetFullPath(args[2]);
        string output = Path.GetFullPath(args[4]), statsPath = Path.GetFullPath(args[5]);
        if (!long.TryParse(args[3], NumberStyles.None, CultureInfo.InvariantCulture, out long end))
            throw new ArgumentException("Абсолютный шаг должен быть целым положительным числом.");
        var paths = new[] { settingsPath, previous, output, statsPath }.Where(p => p != null).ToArray();
        var comparer = OperatingSystem.IsWindows() ? StringComparer.OrdinalIgnoreCase : StringComparer.Ordinal;
        if (paths.Distinct(comparer).Count() != paths.Length)
            throw new ArgumentException("Исходные настройки, входной checkpoint и два выходных файла должны иметь разные пути.");

        var settings = ExperimentSettings.FromJson(File.ReadAllText(settingsPath));
        var settingsJson = settings.ToJson();
        string settingsHash = Hash(Encoding.UTF8.GetBytes(settingsJson));
        byte[] input = previous == null ? null : File.ReadAllBytes(previous);
        string inputHash = input == null ? null : Hash(input);
        var engine = input == null ? new TrainingEngine(settings) : TrainingEngine.Restore(input);
        if (engine.Settings.ToJson() != settingsJson)
            throw new InvalidDataException("Параметры входного checkpoint отличаются от settings.json.");
        long start = engine.Steps;
        if (end <= start || end > settings.TotalSteps)
            throw new ArgumentOutOfRangeException(nameof(end), $"Требуется {start} < конечный шаг ≤ {settings.TotalSteps}.");
        CheckLoss(engine);
        Directory.CreateDirectory(Path.GetDirectoryName(output));
        Directory.CreateDirectory(Path.GetDirectoryName(statsPath));
        if (File.Exists(statsPath))
        {
            VerifyReceipt(statsPath, output, start, end, settingsHash, inputHash);
            return;
        }

        string tempStats = statsPath + "." + Guid.NewGuid().ToString("N") + ".tmp";
        try
        {
            using (var stream = new FileStream(tempStats, FileMode.CreateNew, FileAccess.Write, FileShare.None))
            {
                using var writer = new Utf8JsonWriter(stream);
                writer.WriteStartObject();
                writer.WriteStartArray("episodes");
                long startEpisodes = engine.Episodes, startUpdates = engine.Online.Updates;
                long captures = 0, successful = 0;
                double returns = 0;
                engine.EpisodeCompleted += e =>
                {
                    if (!float.IsFinite(e.Return)) throw new InvalidDataException("Неконечный возврат учебного эпизода.");
                    captures += e.Score;
                    returns += e.Return;
                    if (e.Success) successful++;
                    JsonSerializer.Serialize(writer, new
                    {
                        sequence = e.Sequence, step = e.Step, environment = e.Environment,
                        length = e.Length, score = e.Score, @return = e.Return, success = e.Success
                    });
                };

                var samples = new List<object>();
                void RecordSample() => samples.Add(new
                {
                    step = engine.Steps, updates = engine.Online.Updates, loss = engine.LastLoss,
                    td_error = engine.LastTdError, epsilon = engine.Epsilon, replay_count = engine.Replay.Count
                });
                long interval = Math.Max(1, (end - start + 15) / 16);
                long nextSample = start + interval;
                RecordSample();
                using var process = Process.GetCurrentProcess();
                var cpuStart = process.TotalProcessorTime;
                var utcStart = DateTimeOffset.UtcNow;
                var watch = Stopwatch.StartNew();
                while (engine.Steps < end)
                {
                    engine.Step();
                    CheckLoss(engine);
                    if (engine.Steps == nextSample || engine.Steps == end)
                    {
                        RecordSample();
                        nextSample += interval;
                    }
                }
                watch.Stop();
                var cpu = process.TotalProcessorTime - cpuStart;
                writer.WriteEndArray();

                byte[] checkpoint = engine.Checkpoint();
                string weightsHash = WeightHash(engine.Online), checkpointHash = Hash(checkpoint);
                // Restore проверяет размер и конечность весов, моментов Adam и массивов обеих сетей.
                var restored = TrainingEngine.Restore(checkpoint);
                if (restored.Steps != end || restored.Online.Updates != engine.Online.Updates ||
                    restored.Episodes != engine.Episodes || restored.Replay.Count != engine.Replay.Count ||
                    restored.Settings.ToJson() != settingsJson || WeightHash(restored.Online) != weightsHash)
                    throw new InvalidDataException("Восстановленная модель расходится с результатом блока.");

                long updates = engine.Online.Updates - startUpdates;
                var metadata = JsonSerializer.SerializeToElement(new
                {
                    schema_version = 1, start_step = start, end_step = end, environment_steps = end - start,
                    training_started_utc = utcStart, train_ms = watch.Elapsed.TotalMilliseconds, cpu_ms = cpu.TotalMilliseconds,
                    seed = settings.Seed, n_step = settings.NStep, updates, total_updates = engine.Online.Updates,
                    gradient_examples = updates * settings.BatchSize, episode_count = engine.Episodes - startEpisodes,
                    total_episodes = engine.Episodes, completed_episode_captures = captures, successful_episodes = successful,
                    completed_episode_return_sum = returns, samples, parameter_count = engine.Online.ParameterCount,
                    checkpoint_bytes = checkpoint.Length, checkpoint_sha256 = checkpointHash, weights_sha256 = weightsHash,
                    input_checkpoint_sha256 = inputHash, settings_sha256 = settingsHash
                });
                foreach (var field in metadata.EnumerateObject()) field.WriteTo(writer);
                writer.WriteEndObject();
                writer.Flush();
                stream.Flush(true);
                PublishCheckpoint(output, checkpoint, checkpointHash);
            }
            // Готовая статистика — последняя запись. После прерывания блок можно воспроизвести из предыдущей точки.
            try { File.Move(tempStats, statsPath); }
            catch (IOException) when (File.Exists(statsPath))
            {
                VerifyReceipt(statsPath, output, start, end, settingsHash, inputHash);
            }
        }
        finally { File.Delete(tempStats); }
        Console.WriteLine($"Готово: шаги {start}–{end}, всего обновлений {engine.Online.Updates}.");
    }

    private static void PublishCheckpoint(string output, byte[] checkpoint, string expectedHash)
    {
        string temp = output + "." + Guid.NewGuid().ToString("N") + ".tmp";
        try
        {
            using (var file = new FileStream(temp, FileMode.CreateNew, FileAccess.Write, FileShare.None))
            {
                file.Write(checkpoint);
                file.Flush(true);
            }
            try { File.Move(temp, output); }
            catch (IOException) when (File.Exists(output))
            {
                if (Hash(File.ReadAllBytes(output)) != expectedHash)
                    throw new IOException("Выходной checkpoint уже существует и содержит другой результат.");
            }
        }
        finally { File.Delete(temp); }
    }

    private static void VerifyReceipt(string statsPath, string output, long start, long end,
                                      string settingsHash, string inputHash)
    {
        using var doc = JsonDocument.Parse(File.ReadAllBytes(statsPath));
        var root = doc.RootElement;
        if (root.GetProperty("start_step").GetInt64() != start || root.GetProperty("end_step").GetInt64() != end ||
            root.GetProperty("settings_sha256").GetString() != settingsHash ||
            root.GetProperty("input_checkpoint_sha256").GetString() != inputHash ||
            root.GetProperty("checkpoint_sha256").GetString() != Hash(File.ReadAllBytes(output)))
            throw new IOException("Существующие результаты относятся к другой конфигурации, входу или рубежу.");
        Console.WriteLine($"Сохранённый блок {start}–{end} проверен.");
    }

    private static void CheckResume()
    {
        foreach (int n in new[] { 3, 12 })
        {
            var settings = new ExperimentSettings
            {
                Seed = 913, HiddenLayers = new[] { 8 }, EnvironmentCount = 2,
                ReplayCapacity = 64, WarmupSteps = 16, BatchSize = 8, NStep = n,
                EpisodeSteps = 19, TotalSteps = 193, PrioritizedReplay = true,
                UsePythonL1Layout = false, RandomTankSpawn = true
            };
            void Advance(TrainingEngine engine, long target, List<EpisodeRecord> episodes)
            {
                engine.EpisodeCompleted += episodes.Add;
                try { while (engine.Steps < target) engine.Step(); }
                finally { engine.EpisodeCompleted -= episodes.Add; }
            }
            var expected = new TrainingEngine(settings);
            var split = new TrainingEngine(settings);
            var expectedEpisodes = new List<EpisodeRecord>();
            var splitEpisodes = new List<EpisodeRecord>();
            Advance(expected, settings.TotalSteps, expectedEpisodes);
            Advance(split, 85, splitEpisodes);
            split = TrainingEngine.Restore(split.Checkpoint());
            Advance(split, settings.TotalSteps, splitEpisodes);
            var options = new JsonSerializerOptions { IncludeFields = true };
            if (split.Online.Updates == 0 || splitEpisodes.Count == 0 ||
                !expected.Checkpoint().AsSpan().SequenceEqual(split.Checkpoint()) ||
                JsonSerializer.Serialize(expectedEpisodes, options) != JsonSerializer.Serialize(splitEpisodes, options))
                throw new InvalidDataException($"Прерванное обучение n={n} не воспроизвело непрерывный ход.");
            Console.WriteLine($"PASS n={n}: 85+108 шагов, {split.Online.Updates} обновлений, {split.Episodes} эпизодов, SHA-256 {Hash(split.Checkpoint())}.");
        }
    }
}
