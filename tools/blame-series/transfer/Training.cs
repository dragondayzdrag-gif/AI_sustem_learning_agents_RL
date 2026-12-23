using System;
using System.Buffers.Binary;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Runtime.CompilerServices;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using TanksAI.Core;

internal static class Training
{
    private const string CheckpointFile = "checkpoint.gz";

    private readonly record struct State(string Settings, long Steps, long Updates, long Episodes,
        int ReplayCount, float Loss, float TdError, string WeightsSha256);

    [UnsafeAccessor(UnsafeAccessorKind.Field, Name = "rng")]
    private static extern ref RandomSource TrainingRandom(TrainingEngine engine);

    public static void Run(string settingsPath, long steps, string checkpointPath, string outputDirectory,
        int? samplingSeed = null, int? replayDrawsPerStep = null)
    {
        if (samplingSeed.HasValue && checkpointPath != null)
            throw new InvalidDataException("Параметр --sampling-seed допустим только при обучении с нуля.");
        string output = Path.TrimEndingDirectorySeparator(Path.GetFullPath(outputDirectory));
        if (Path.Exists(output))
            throw new InvalidDataException("Для обучения нужен новый каталог результата.");

        var settings = ReadSettings(settingsPath);
        if (steps <= 0 || steps > settings.TotalSteps)
            throw new InvalidDataException("Конечный шаг должен быть положительным и не превышать TotalSteps.");
        if (replayDrawsPerStep is int draws)
        {
            if (settings.Device != TrainingDevice.CPU || settings.Noisy ||
                settings.Policy is not (ActionPolicy.EpsilonGreedy or ActionPolicy.LinearRandom or ActionPolicy.FixedRandom))
                throw new InvalidDataException("Для --replay-draws-per-step нужны CPU, Noisy=false и политика EpsilonGreedy, LinearRandom или FixedRandom.");
            if (draws < (long)settings.BatchSize * settings.GradientSteps || draws > 1024)
                throw new InvalidDataException("Требуется BatchSize × GradientSteps ≤ --replay-draws-per-step ≤ 1024.");
        }

        // После возврата из Train исходный replay можно освободить до загрузки проверочной копии.
        var (checkpoint, summary, expected) = Train(settings, steps, checkpointPath, samplingSeed, replayDrawsPerStep);
        using (var restored = TrainingEngine.Restore(checkpoint))
        {
            if (Capture(restored) != expected)
                throw new InvalidDataException("Восстановленная контрольная точка расходится с результатом обучения.");
        }
        Publish(output, checkpoint, summary);
    }

    private static ExperimentSettings ReadSettings(string path)
    {
        using var document = JsonDocument.Parse(File.ReadAllText(path, new UTF8Encoding(false, true)));
        if (document.RootElement.ValueKind != JsonValueKind.Object)
            throw new InvalidDataException("Ожидается JSON-объект с настройками эксперимента.");

        // Core дополняет старые профили стандартными значениями, но также пропускает опечатки в ключах.
        var known = ExperimentSettings.JsonObjectMembers(new ExperimentSettings().ToJson());
        var fields = new Dictionary<string, JsonElement>(StringComparer.Ordinal);
        foreach (var field in document.RootElement.EnumerateObject())
            if (!known.ContainsKey(field.Name) || !fields.TryAdd(field.Name, field.Value))
                throw new InvalidDataException("В профиле есть неизвестное или повторное имя настройки.");
        return ExperimentSettings.FromJson(JsonSerializer.Serialize(fields));
    }

    private static (byte[] Checkpoint, byte[] Summary, State Expected) Train(
        ExperimentSettings settings, long steps, string checkpointPath, int? samplingSeed, int? replayDrawsPerStep)
    {
        string inputEncoding = TransferInputEncoding.Resolve(settings);
        var batchPlan = TransferBatchPlan.Resolve(settings, replayDrawsPerStep);
        var exploration = TransferExploration.Resolve(settings, steps, checkpointPath, samplingSeed, replayDrawsPerStep);
        string settingsJson = settings.ToJson();
        string inputCheckpointSha256 = null;
        using var engine = checkpointPath == null
            ? new TrainingEngine(settings)
            : LoadCheckpoint(checkpointPath, out inputCheckpointSha256);
        if (samplingSeed.HasValue)
        {
            // Обе сети и среды уже созданы. Этот генератор обслуживает действия, шум сети и выборку replay.
            using var state = new MemoryStream();
            using (var writer = new BinaryWriter(state, Encoding.UTF8, leaveOpen: true))
                new RandomSource(samplingSeed.Value).Write(writer);
            state.Position = 0;
            using var reader = new BinaryReader(state);
            TrainingRandom(engine).Read(reader);
        }
        if (engine.Settings.ToJson() != settingsJson)
            throw new InvalidDataException("Настройки не совпадают с профилем входной контрольной точки.");
        if (checkpointPath != null)
            CheckReplayResume(checkpointPath, inputCheckpointSha256, replayDrawsPerStep);

        long initialSteps = engine.Steps, initialUpdates = engine.Online.Updates, initialEpisodes = engine.Episodes;
        if (initialSteps < 0 || initialUpdates < 0 || initialEpisodes < 0 || initialEpisodes > initialSteps ||
            engine.Replay.Count > initialSteps)
            throw new InvalidDataException("Некорректные счётчики входной контрольной точки.");
        if (steps <= initialSteps)
            throw new InvalidDataException("Конечный шаг должен быть больше шага входной контрольной точки.");
        CheckLoss(engine);

        long successfulEpisodes = 0, completedEpisodeCaptures = 0;
        double completedEpisodeReturnSum = 0;
        // Как и в overnight, подписка нужна также для счётчика последовательности эпизодов в Core.
        engine.EpisodeCompleted += episode =>
        {
            if (!float.IsFinite(episode.Return))
                throw new InvalidDataException("Неконечный возврат учебного эпизода.");
            if (episode.Success) successfulEpisodes++;
            completedEpisodeCaptures += episode.Score;
            completedEpisodeReturnSum += episode.Return;
        };
        long extraReplayDraws = 0, batchExamples = 0;
        var random = replayDrawsPerStep.HasValue ? TrainingRandom(engine) : null;
        var timer = Stopwatch.StartNew();
        engine.ExplorationRouting = exploration;
        while (engine.Steps < steps)
        {
            if (batchPlan != null) engine.Settings.BatchSize = batchPlan.SizeForNextStep(engine.Steps);
            long before = engine.Online.Updates;
            engine.Step();
            if (replayDrawsPerStep is int draws)
            {
                // Обе ветви Replay.Sample расходуют одно число на пример. До прогрева дополняем весь резерв.
                long updates = checked(engine.Online.Updates - before);
                long examples = checked(updates * engine.Settings.BatchSize);
                long extra = checked(draws - examples);
                if (updates < 0 || extra < 0)
                    throw new InvalidDataException("Расход генератора replay вышел за пределы резерва шага.");
                if (batchPlan != null) batchExamples = checked(batchExamples + examples);
                for (long i = 0; i < extra; i++) random.NextUInt();
                extraReplayDraws += extra;
                exploration?.CheckReserve(engine.Steps, random);
            }
            CheckLoss(engine);
        }
        timer.Stop();

        // В снимке остаётся исходный профиль. При продолжении размер снова определят Notes и engine.Steps.
        if (batchPlan != null) engine.Settings.BatchSize = settings.BatchSize;
        var expected = Capture(engine);
        byte[] checkpoint = engine.Checkpoint();
        var metadata = new
        {
            schemaVersion = 1, checkpointFile = CheckpointFile, checkpointSha256 = Hash(checkpoint),
            weightsSha256 = expected.WeightsSha256, settingsSha256 = Hash(Encoding.UTF8.GetBytes(settingsJson)),
            inputCheckpointSha256, steps = engine.Steps, initialSteps, seed = settings.Seed, nStep = settings.NStep,
            totalUpdates = engine.Online.Updates, totalEpisodes = engine.Episodes, replayCount = engine.Replay.Count,
            updates = engine.Online.Updates - initialUpdates, episodeCount = engine.Episodes - initialEpisodes,
            successfulEpisodes, completedEpisodeCaptures, completedEpisodeReturnSum,
            parameterCount = engine.Online.ParameterCount, checkpointBytes = checkpoint.Length,
            lastLoss = engine.LastLoss, lastTdError = engine.LastTdError, epsilon = engine.Epsilon,
            trainMs = timer.Elapsed.TotalMilliseconds
        };
        byte[] summary;
        if (samplingSeed.HasValue || replayDrawsPerStep.HasValue || inputEncoding != null)
        {
            var extended = JsonSerializer.SerializeToNode(metadata).AsObject();
            if (inputEncoding != null) extended["inputEncoding"] = inputEncoding;
            if (samplingSeed.HasValue) extended["samplingSeed"] = samplingSeed.Value;
            if (replayDrawsPerStep.HasValue)
            {
                extended["replayDrawsPerStep"] = replayDrawsPerStep.Value;
                extended["extraReplayDraws"] = extraReplayDraws;
            }
            if (batchPlan != null)
            {
                extended["batchPlan"] = batchPlan.Name;
                extended["batchSwitchStep"] = TransferBatchPlan.SwitchStep;
                extended["batchExamples"] = batchExamples;
            }
            if (exploration != null) extended["explorationRouting"] = JsonSerializer.SerializeToNode(exploration.Summary());
            summary = JsonSerializer.SerializeToUtf8Bytes(extended);
        }
        else summary = JsonSerializer.SerializeToUtf8Bytes(metadata);
        return (checkpoint, summary, expected);
    }

    private static void CheckReplayResume(string checkpointPath, string hash, int? requested)
    {
        string path = Path.Combine(Path.GetDirectoryName(Path.GetFullPath(checkpointPath)), "summary.json");
        JsonDocument summary;
        try
        {
            if ((File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0)
                throw new InvalidDataException("Нельзя читать сводку контрольной точки через ссылку.");
            using var stream = File.OpenRead(path);
            summary = JsonDocument.Parse(stream);
        }
        catch (FileNotFoundException)
        {
            if (!requested.HasValue) return;
            throw new InvalidDataException("Для продолжения с --replay-draws-per-step нужна исходная сводка summary.json.");
        }

        using (summary)
        {
            var root = summary.RootElement;
            // Сначала проверяем все вхождения SHA. Последний дубликат не должен скрыть совпадение первого.
            bool matches = root.ValueKind == JsonValueKind.Object && root.EnumerateObject().Any(field =>
                field.NameEquals("checkpointSha256") && field.Value.ValueKind == JsonValueKind.String &&
                string.Equals(field.Value.GetString(), hash, StringComparison.OrdinalIgnoreCase));
            if (!matches)
            {
                bool hasReplayMetadata = root.ValueKind == JsonValueKind.Object &&
                    (root.TryGetProperty("replayDrawsPerStep", out _) || root.TryGetProperty("extraReplayDraws", out _));
                if (!requested.HasValue && !hasReplayMetadata) return;
                throw new InvalidDataException("Сводка не подтверждает SHA-256 входной контрольной точки.");
            }

            var names = new HashSet<string>(StringComparer.Ordinal);
            foreach (var field in root.EnumerateObject())
                if (!names.Add(field.Name))
                    throw new InvalidDataException("В сводке контрольной точки повторяется имя поля.");
            bool recorded = root.TryGetProperty("replayDrawsPerStep", out var value);
            if (!recorded && !requested.HasValue && !root.TryGetProperty("extraReplayDraws", out _)) return;
            if (!recorded || !requested.HasValue || value.ValueKind != JsonValueKind.Number ||
                !value.TryGetInt32(out int saved) || saved != requested.Value)
                throw new InvalidDataException("Для продолжения требуется тот же режим и значение --replay-draws-per-step.");
        }
    }

    private static TrainingEngine LoadCheckpoint(string path, out string hash)
    {
        byte[] input = File.ReadAllBytes(path);
        // Restore читает ровно поля состояния. Проверим также конец gzip, включая размер распакованных данных.
        if (input.Length < 18) throw new InvalidDataException("Контрольная точка обрывается.");
        using var gzip = new GZipStream(new MemoryStream(input, false), CompressionMode.Decompress);
        Span<byte> block = stackalloc byte[8192];
        long length = 0;
        int read;
        while ((read = gzip.Read(block)) != 0)
        {
            length += read;
            if (length > int.MaxValue) throw new InvalidDataException("Превышен размер контрольной точки.");
        }
        if (length != BinaryPrimitives.ReadUInt32LittleEndian(input.AsSpan(input.Length - 4)))
            throw new InvalidDataException("Повреждён конец контрольной точки gzip.");
        hash = Hash(input);
        return TrainingEngine.Restore(input);
    }

    private static void CheckLoss(TrainingEngine engine)
    {
        if (!float.IsFinite(engine.LastLoss) || !float.IsFinite(engine.LastTdError))
            throw new InvalidDataException("Неконечная потеря или TD-ошибка при обучении.");
    }

    private static string Hash(byte[] bytes) => Convert.ToHexString(SHA256.HashData(bytes)).ToLowerInvariant();

    private static State Capture(TrainingEngine engine)
    {
        // Штатный порядок блоков float32, без градиентов и моментов Adam.
        using var hash = IncrementalHash.CreateHash(HashAlgorithmName.SHA256);
        foreach (var block in engine.Online.ParameterBlocks)
            hash.AppendData(MemoryMarshal.AsBytes(block.Value.AsSpan()));
        return new State(engine.Settings.ToJson(), engine.Steps, engine.Online.Updates, engine.Episodes,
            engine.Replay.Count, engine.LastLoss, engine.LastTdError, Convert.ToHexString(hash.GetHashAndReset()).ToLowerInvariant());
    }

    private static void Publish(string output, byte[] checkpoint, byte[] summary)
    {
        string stage = Path.Combine(Path.GetDirectoryName(output), $".train-{Guid.NewGuid():N}.tmp");
        var created = new HashSet<string>(StringComparer.Ordinal);
        void WriteNew(string name, byte[] content)
        {
            string path = Path.Combine(stage, name);
            using var file = new FileStream(path, FileMode.CreateNew, FileAccess.Write, FileShare.None);
            created.Add(path);
            file.Write(content);
            file.Flush(true);
        }

        Directory.CreateDirectory(stage);
        try
        {
            WriteNew(CheckpointFile, checkpoint);
            WriteNew("summary.json", summary);
            if (!created.SetEquals(Directory.EnumerateFileSystemEntries(stage)))
                throw new InvalidDataException("Состав временного каталога изменился во время записи.");
            Directory.Move(stage, output);
        }
        catch
        {
            // При отказе CreateNew файл с таким именем принадлежит другому процессу.
            if (Directory.Exists(stage) && (File.GetAttributes(stage) & FileAttributes.ReparsePoint) == 0)
            {
                foreach (string path in created) File.Delete(path);
                if (!Directory.EnumerateFileSystemEntries(stage).Any()) Directory.Delete(stage);
            }
            throw;
        }
    }
}
