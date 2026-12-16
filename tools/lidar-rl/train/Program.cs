using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text.Json;
using System.Threading.Tasks;
using TanksAI.Core;

internal static class Program
{
    internal const int Horizon = 256;
    internal static readonly JsonSerializerOptions Format = new JsonSerializerOptions { WriteIndented = true };
    internal static int EpisodeSeed(int seed, int group, int episode)
        => unchecked(seed * 1000003 + group * 719 + episode * 31);

    private static void Main(string[] args)
    {
        if (args.Length < 4 || args.Length > 6)
            throw new ArgumentException("Укажите алгоритм, seed, исходный JSON, каталог результата, затем при необходимости число переходов и число потоков. Для PPO с сырыми лучами доступны ppo-raw, ppo-horizon, ppo-repeat2, ppo-repeat, ppo-repeat8.");
        string algorithm = args[0], directory = args[3];
        int seed = int.Parse(args[1]), budget = args.Length > 4 ? int.Parse(args[4]) : 196608;
        int workers = args.Length > 5 ? int.Parse(args[5]) : 2;
        if (workers <= 0 || budget <= 0 || budget % (24*Horizon) != 0)
            throw new ArgumentException("Число переходов должно быть положительным кратным 6144.");
        var s = ExperimentSettings.FromJson(File.ReadAllText(args[2]));
        s.Name = $"Лидар · {algorithm.ToUpperInvariant()} · seed {seed}";
        s.Notes = "Сбор целей по 16 неподвижным лучам. Политика обучена по награде на случайных планировках.";
        s.Seed = seed; s.RandomTankSpawn = true; s.RandomizeWalls = true; s.WallLayoutSeed = 1;
        s.Sensor = SensorKind.Lidar; s.LidarPosition = false; s.LidarOnly = true;
        s.LidarDistance = 3000; s.LidarAngle = 90; s.LidarLevel = 4; s.LidarMirrored = true; s.LidarRotate = false;
        s.HiddenLayers = new[]{LidarActor.Width}; s.Activation = ActivationKind.Relu; s.Dueling = s.Noisy = false;
        s.EpisodeSteps = Horizon; s.Shooting = false; s.EndOnCapture = false;
        s.TotalSteps = budget; s.ApproachReward = false; s.CaptureReward = 1; s.StepReward = -.001f;
        s.Policy = ActionPolicy.Softmax; s.PlaybackTemperature = 1; s.Temperature = 1; s.RequireValid();
        if (Directory.Exists(directory) && Directory.EnumerateFileSystemEntries(directory).Any())
            throw new IOException("Для обучения укажите пустой или новый каталог.");
        Directory.CreateDirectory(directory);
        int repeat = algorithm switch { "ppo-raw" or "ppo-horizon" => 1, "ppo-repeat2" => 2, "ppo-repeat" => 4, "ppo-repeat8" => 8, _ => 0 };
        if (repeat > 0)
        {
            RawPpo.Run(s,budget,workers,directory,repeat,algorithm == "ppo-raw" ? Horizon : 1024);
            return;
        }
        var history = new List<object>();
        var timer = Stopwatch.StartNew();
        float[] weights;
        if (algorithm == "cem") weights = Cem(s, budget, workers, history);
        else if (algorithm == "ppo") weights = Ppo.Train(s, budget, workers, history);
        else throw new ArgumentException("Алгоритм должен быть cem или ppo.");
        var actor = new LidarActor(s, weights);
        s.RandomizeWalls = false;
        var network = actor.Export(s, Path.Combine(directory, "weights.bin"));
        var arena = new TankEnvironment(s, seed+101);
        float[] obs = new float[32], features = new float[4*LidarActor.Dim];
        float maxError = 0;
        for (int t = 0; t < Horizon; t++)
        {
            arena.Observe(obs); actor.Encode(obs, features);
            float[] scores = network.Forward(obs);
            for (int a = 0; a < 4; a++)
                maxError = Math.Max(maxError, Math.Abs(scores[a] - LidarActor.Dot(features, a*LidarActor.Dim, weights)));
            var result = arena.Step(t%4);
            if (result.Done != (t==Horizon-1)) throw new InvalidOperationException("Неверная граница эпизода.");
        }
        if (!float.IsFinite(maxError) || maxError > 0.001f) throw new InvalidOperationException($"Экспорт изменил logits: {maxError}");
        using var profile = JsonDocument.Parse(s.ToJson());
        File.WriteAllText(Path.Combine(directory, "profile.json"), JsonSerializer.Serialize(profile.RootElement, Format));
        File.WriteAllText(Path.Combine(directory, "training.json"), JsonSerializer.Serialize(new {
            algorithm, trainingTransitions = budget, trainingSeed = seed, trainingSeconds = timer.Elapsed.TotalSeconds,
            trainingEpisodeSteps = Horizon, randomizeTrainingWalls = true, wallLayoutSeed = s.WallLayoutSeed,
            policy = "32 → 96 ReLU → 4 logits", learnedActorParameters = weights.Length, initialMean = 0,
            playbackTemperature = s.PlaybackTemperature, gradientCheck = Ppo.GradientCheck(), maxExportLogitError = maxError,
            details = algorithm == "cem" ? "12 выборок × 2 общих эпизода за поколение; 4 элиты, сглаживание 0,7." :
                "PPO-Clip 0,2; GAE λ=0,95, γ=0,98; 8 эпизодов, 4 эпохи, минибатч 256; Adam; bootstrap при тайм-ауте.",
            history, weights
        }, Format));
        Console.WriteLine($"{algorithm} seed={seed}, переходов={budget}, сек={timer.Elapsed.TotalSeconds:F1}, погрешность экспорта={maxError:G3}");
    }
    private static float[] Cem(ExperimentSettings s, int budget, int workers, List<object> history)
    {
        const int population = 12, elite = 4, repeats = 2;
        var noise = new RandomSource(s.Seed);
        int dim = LidarActor.Dim;
        var mean = new float[dim];
        var std = Enumerable.Repeat(1.8f, dim).ToArray();
        var codec = new LidarActor(s, mean);
        var parallel = new ParallelOptions { MaxDegreeOfParallelism = workers };
        int rounds = budget / (population * repeats * Horizon);
        for (int g = 0; g < rounds; g++)
        {
            var populationWeights = new float[population][];
            var returns = new float[population];
            var captures = new int[population];
            for (int c = 0; c < population; c++)
            {
                populationWeights[c] = new float[dim];
                for (int j = 0; j < dim; j++) populationWeights[c][j] = mean[j] + std[j] * noise.Normal();
            }
            Parallel.For(0, population, parallel, c =>
            {
                float[] obs = new float[32], x = new float[dim*4];
                Span<float> p = stackalloc float[4];
                for (int e = 0; e < repeats; e++)
                {
                    int envSeed = EpisodeSeed(s.Seed,g,e);
                    var env = new TankEnvironment(s,envSeed);
                    var actionNoise = new RandomSource(unchecked(envSeed*971 + 917));
                    for (int t = 0; t < Horizon; t++)
                    {
                        env.Observe(obs); codec.Encode(obs,x);
                        LidarActor.Distribution(x,0,populationWeights[c],p);
                        var result = env.Step(LidarActor.Sample(p,actionNoise));
                        returns[c] += result.Reward; captures[c] += result.Captures;
                    }
                }
            });
            int[] ranked = Enumerable.Range(0,population).OrderByDescending(c=>returns[c]).Take(elite).ToArray();
            for (int j = 0; j < dim; j++)
            {
                float m = ranked.Average(c=>populationWeights[c][j]);
                float deviation = MathF.Sqrt(ranked.Average(c=>MathF.Pow(populationWeights[c][j]-m,2)));
                mean[j] = .3f * mean[j] + .7f * m;
                std[j] = Math.Max(.6f, .3f*std[j] + .7f*deviation);
            }
            history.Add(new { transitions = (g+1)*population*repeats*Horizon, meanReturn = returns.Average()/repeats,
                capturesPer1000 = 1000.0*captures.Sum()/(population*repeats*Horizon) });
        }
        return mean;
    }
}
