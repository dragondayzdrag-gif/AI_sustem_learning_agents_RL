using System;
using System.IO;
using System.Text.Json;
using TanksAI.Core;

internal static class Program
{
    private static int Main(string[] args)
    {
        try
        {
            if (args.Length != 2) throw new ArgumentException("Укажите каталог с результатом обучения и путь к новой БД.");
            string directory = args[0], database = args[1];
            if (File.Exists(database)) throw new IOException("Файл БД уже существует. Укажите новый путь.");
            var settings = ExperimentSettings.FromJson(File.ReadAllText(Path.Combine(directory, "profile.json")));
            string report = File.ReadAllText(Path.Combine(directory, "training.json"));
            const int rolloutSteps = 100;
            if (settings.Policy != ActionPolicy.Greedy || settings.Noisy || settings.WarmupSteps <= rolloutSteps)
                throw new InvalidDataException("Для начального пробега нужны жадная политика и прогрев длиннее 100 шагов.");
            var engine = new TrainingEngine(settings, network =>
            {
                using var reader = new BinaryReader(File.OpenRead(Path.Combine(directory, "weights.bin")));
                foreach (var block in network.ParameterBlocks) BinaryArrays.Read(reader, block.Value);
                if (reader.BaseStream.Position != reader.BaseStream.Length)
                    throw new InvalidDataException("В файле весов остались лишние блоки.");
            });
            using var repository = new ExperimentRepository(database);
            string experiment = repository.CreateExperiment(settings);
            string run = repository.StartRun(experiment, settings.Seed, "patrol-supervised-v1");
            repository.Event(run, "supervised", report);
            var records = new System.Collections.Generic.List<EpisodeRecord>();
            engine.EpisodeCompleted += records.Add;
            for (int i = 0; i < rolloutSteps; i++) engine.Step();
            engine.Evaluate();
            repository.Flush(run, engine, records, 0, "running");
            string checkpoint = repository.SaveCheckpoint(run, engine);
            repository.Finish(run, "completed", engine.Steps);
            var restored = repository.LoadCheckpoint(checkpoint);
            if (restored.Steps != rolloutSteps) throw new InvalidDataException("Не удалось восстановить шаг пробега.");
            restored.Step();
            var playback = repository.LoadCheckpointPlayback(checkpoint);
            playback.AdvanceDemonstration();
            Console.WriteLine(JsonSerializer.Serialize(new { experiment, run, checkpoint, step = engine.Steps }));
            return 0;
        }
        catch (Exception e)
        {
            Console.Error.WriteLine(e);
            return 1;
        }
    }
}
