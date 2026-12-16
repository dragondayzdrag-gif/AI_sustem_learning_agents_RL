using System;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text.Json;
using TanksAI.Core;

internal static class Program
{
    private static int Main(string[] args)
    {
        try
        {
            Pack(args);
            return 0;
        }
        catch (Exception error)
        {
            Console.Error.WriteLine(error);
            return 1;
        }
    }

    private static void Pack(string[] args)
    {
        if (args.Length != 2)
            throw new ArgumentException("Укажите каталог результата обучения и путь к новой БД.");

        string destination = SqliteDatabase.WritablePath(args[1]);
        if (File.Exists(destination))
            throw new IOException("БД уже существует. Укажите новый путь.");

        string directory = args[0];
        var settings = ExperimentSettings.FromJson(File.ReadAllText(Path.Combine(directory, "profile.json")));
        if (settings.Sensor != SensorKind.Lidar || settings.ObservationSize != settings.LidarAngles().Length * 2
            || settings.LidarPosition || settings.Shooting || settings.Noisy || settings.EndOnCapture
            || settings.EvaluationEpisodes != 30)
            throw new InvalidDataException("Нужны профиль только с лидарами, четыре действия движения, непрерывный сбор и 30 эпизодов оценки.");

        string trainingJson = File.ReadAllText(Path.Combine(directory, "training.json"));
        using var training = JsonDocument.Parse(trainingJson);
        string algorithm = training.RootElement.GetProperty("algorithm").GetString();
        int seed = training.RootElement.GetProperty("trainingSeed").GetInt32();
        long steps = training.RootElement.GetProperty("trainingTransitions").GetInt64();
        if (string.IsNullOrWhiteSpace(algorithm) || seed != settings.Seed || steps <= 0)
            throw new InvalidDataException("Алгоритм, seed и число переходов в метаданных внешнего обучения недействительны.");

        var weights = File.ReadAllBytes(Path.Combine(directory, "weights.bin"));
        var engine = new TrainingEngine(settings, network => LoadWeights(network, weights), steps);
        string temporary = destination + "." + Guid.NewGuid().ToString("N") + ".tmp";
        string experiment, run, checkpoint;
        var evaluations = engine.Evaluate();
        try
        {
            using (var repository = new ExperimentRepository(temporary))
            {
                experiment = repository.CreateExperiment(settings);
                run = repository.StartRun(experiment, seed, "lidar-rl-import-v1");
                repository.Event(run, "external_rl_training", trainingJson);
                repository.Event(run, "external_rl_weights", JsonSerializer.Serialize(new
                {
                    sha256 = Convert.ToHexString(SHA256.HashData(weights)).ToLowerInvariant(),
                    inputSize = settings.ObservationSize,
                    settings.PlaybackTemperature,
                    state = "Сохранены веса и шаг внешнего обучения. Продолжение использует DQN с новыми Adam и replay."
                }));
                repository.RecordEpisodes(run, evaluations);
                checkpoint = repository.SaveCheckpoint(run, engine);
                VerifyCheckpoint(repository, checkpoint, engine, evaluations);
                repository.Finish(run, "completed", steps);
                repository.Database.Execute("PRAGMA wal_checkpoint(TRUNCATE)");
                repository.Database.Execute("PRAGMA journal_mode=DELETE");
            }
            File.Move(temporary, destination);
        }
        finally
        {
            File.Delete(temporary);
            File.Delete(temporary + "-shm");
            File.Delete(temporary + "-wal");
        }

        Console.WriteLine(JsonSerializer.Serialize(new
        {
            experiment, run, checkpoint, step = steps, algorithm,
            evaluationEpisodes = evaluations.Count,
            meanScore = evaluations.Average(episode => episode.Score)
        }));
    }

    private static void LoadWeights(QNetwork network, byte[] weights)
    {
        using var reader = new BinaryReader(new MemoryStream(weights));
        foreach (var block in network.ParameterBlocks)
        {
            BinaryArrays.Read(reader, block.Value);
            if (block.Value.Any(value => float.IsInfinity(value) || float.IsNaN(value)))
                throw new InvalidDataException("В файле весов есть недопустимое число.");
        }
        if (reader.BaseStream.Position != reader.BaseStream.Length)
            throw new InvalidDataException("В файле весов остались лишние данные.");
    }

    private static void VerifyCheckpoint(ExperimentRepository repository, string checkpoint,
        TrainingEngine engine, System.Collections.Generic.List<EpisodeRecord> evaluations)
    {
        var restored = repository.LoadCheckpoint(checkpoint);
        if (restored.Steps != engine.Steps || restored.LastEvaluationStep != engine.Steps || restored.Online.Updates != 0
            || restored.Replay.Count != 0 || restored.Settings.ToJson() != engine.Settings.ToJson()
            || !restored.Online.ParameterBlocks.Zip(engine.Online.ParameterBlocks).All(pair => pair.First.Value.SequenceEqual(pair.Second.Value)))
            throw new InvalidDataException("Восстановленные веса, настройки или счётчики не совпали.");

        var playback = repository.LoadCheckpointPlayback(checkpoint);
        foreach (var evaluation in evaluations)
        {
            while (!playback.Done)
                playback.Step();
            if (playback.Steps != evaluation.Length || playback.Score != evaluation.Score || playback.Return != evaluation.Return)
                throw new InvalidDataException($"Оценка контрольной точки на seed {playback.Seed} разошлась с оценкой перед упаковкой.");
            playback.NextSeed();
        }
    }
}
