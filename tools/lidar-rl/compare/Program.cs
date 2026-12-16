using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text.Json;
using TanksAI.Core;

internal static class Program
{
    private const int DefaultBudget = 196608;
    private static readonly JsonSerializerOptions Json = new JsonSerializerOptions { WriteIndented = true };

    static int Main(string[] args)
    {
        CultureInfo.CurrentCulture = CultureInfo.InvariantCulture;
        try
        {
            if ((args.Length == 4 || args.Length == 5) && args[0] == "dqn")
                Train(args[1], int.Parse(args[2]), args[3], args.Length == 5 ? int.Parse(args[4]) : DefaultBudget);
            else if (args.Length == 4 && args[0] == "validate") Validate(args[1], args[2], args[3]);
            else throw new ArgumentException("dqn <исходный профиль> <seed> <новый каталог> [бюджет] или validate <каталог весов> <температуры через запятую> <результат.json>");
            return 0;
        }
        catch (Exception error) { Console.Error.WriteLine(error); return 1; }
    }

    private static void Train(string template, int seed, string output, int budget)
    {
        if (budget < 1024 || budget > 1000000000) throw new ArgumentOutOfRangeException(nameof(budget));
        if (Directory.Exists(output)) throw new IOException("Укажите новый каталог для этого опыта.");
        Directory.CreateDirectory(output);
        var s = ExperimentSettings.FromJson(File.ReadAllText(template));
        s.Name = "Лидар · Double DQN · меняющиеся стены";
        s.Notes = "Обучение с нуля по захватам целей и столкновениям. На входе только расстояния и типы объектов на лучах.";
        s.Seed = seed; s.LidarOnly = true; s.LidarPosition = false;
        s.RandomizeWalls = true; s.WallLayoutSeed = seed;
        s.Shooting = false; s.EndOnCapture = false; s.RandomTankSpawn = true;
        s.EpisodeSteps = 256; s.TotalSteps = budget; s.EnvironmentCount = 4;
        s.CaptureReward = 1; s.CollisionReward = -0.03f; s.StepReward = -0.001f; s.ApproachReward = false;
        s.HiddenLayers = new[] { 64 }; s.Activation = ActivationKind.Relu;
        s.Dueling = true; s.DoubleDqn = true; s.Noisy = false;
        s.BatchSize = 32; s.ReplayCapacity = 32768; s.WarmupSteps = 1024;
        s.PrioritizedReplay = true; s.NStep = 3; s.TrainEvery = 4; s.GradientSteps = 1;
        s.TargetUpdateInterval = 250; s.LearningRate = 0.0005f;
        s.Policy = ActionPolicy.EpsilonGreedy; s.EpsilonStart = 1; s.EpsilonEnd = 0.12f; s.EpsilonDecaySteps = 110000;
        var engine = new TrainingEngine(s);
        var layouts = new HashSet<int>();
        int captures = 0;
        engine.EpisodeCompleted += e => {
            captures += e.Score;
            if (e.WallLayoutSeed.HasValue) layouts.Add(e.WallLayoutSeed.Value);
        };
        var clock = Stopwatch.StartNew();
        while (engine.Steps < budget)
        {
            engine.Step();
            if (engine.Steps % 32768 == 0)
                Console.WriteLine($"Double DQN {seed}: {engine.Steps}/{budget}, захватов {captures}, время {clock.Elapsed.TotalSeconds:F0} с");
        }
        using (var writer = new BinaryWriter(File.Create(Path.Combine(output, "weights.bin"))))
            foreach (var block in engine.Online.ParameterBlocks) BinaryArrays.Write(writer, block.Value);
        File.WriteAllBytes(Path.Combine(output, "learner.checkpoint"), engine.Checkpoint());
        File.WriteAllText(Path.Combine(output, "profile.json"), s.ToJson());
        var report = new { algorithm = "Double DQN", trainingSeed = seed, trainingTransitions = engine.Steps,
            updates = engine.Online.Updates, captures, seconds = clock.Elapsed.TotalSeconds, layoutSeeds = layouts.OrderBy(n => n).ToArray() };
        File.WriteAllText(Path.Combine(output, "training.json"), JsonSerializer.Serialize(report, Json));
    }

    private static void Validate(string folder, string temperatures, string result)
    {
        var s = ExperimentSettings.FromJson(File.ReadAllText(Path.Combine(folder, "profile.json")));
        if (!s.LidarOnly || s.Shooting || s.LidarPosition) throw new ArgumentException("Нужен профиль чистого лидара для сбора корпусом.");
        var network = new QNetwork(s, new RandomSource(1));
        using (var reader = new BinaryReader(File.OpenRead(Path.Combine(folder, "weights.bin"))))
        {
            foreach (var block in network.ParameterBlocks) BinaryArrays.Read(reader, block.Value);
            if (reader.BaseStream.Position != reader.BaseStream.Length) throw new InvalidDataException("Лишние данные в файле весов.");
        }
        var rows = new List<object>();
        foreach (float temperature in temperatures.Split(',').Select(t => float.Parse(t, CultureInfo.InvariantCulture)))
        {
            for (int m = 0; m <= 6; m++)
            {
                var map = s.Copy();
                map.RandomizeWalls = false; map.PlaybackTemperature = temperature;
                int layout = m == 0 ? 0 : 710100 + m;
                if (m > 0) { map.Walls = s.GenerateWallLayout(layout); map.UsePythonL1Layout = false; }
                map.RequireValid();
                for (int seed = 51000; seed < 51004; seed++)
                {
                    var arena = new TankEnvironment(map, seed);
                    var rng = new RandomSource(seed);
                    var obs = new float[s.ObservationSize];
                    int collisions = 0, stationary = 0, longest = 0, localWindows = 0;
                    int action = 0;
                    float xmin = arena.Tank.X, xmax = xmin, ymin = arena.Tank.Y, ymax = ymin;
                    for (int i = 1; i <= 1500; i++)
                    {
                        var before = arena.Tank;
                        action = TrainingEngine.EvaluationStepAction(map, arena, obs, network, rng, action);
                        arena.StepDemonstration(action);
                        var after = arena.Tank;
                        if (before.X == after.X && before.Y == after.Y) { collisions++; stationary++; } else stationary = 0;
                        longest = Math.Max(longest, stationary);
                        xmin = Math.Min(xmin, after.X); xmax = Math.Max(xmax, after.X);
                        ymin = Math.Min(ymin, after.Y); ymax = Math.Max(ymax, after.Y);
                        if (i % 250 == 0)
                        {
                            if ((xmax-xmin)*(xmax-xmin) + (ymax-ymin)*(ymax-ymin) < map.TankSize * map.TankSize) localWindows++;
                            xmin = xmax = after.X; ymin = ymax = after.Y;
                        }
                    }
                    rows.Add(new { temperature, layout, seed, steps = 1500, captures = arena.Score, collisions, longest, localWindows });
                }
            }
        }
        File.WriteAllText(result, JsonSerializer.Serialize(rows, Json));
        Console.WriteLine($"{folder}: {rows.Count} заездов сохранены.");
    }
}
