using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Threading.Tasks;
using TanksAI.Core;

internal sealed record ModelCase(string Name, string Database, string Checkpoint, string[] Modes);
internal sealed record FrozenModel(ModelCase Model, string Sha256, long Steps, string Runtime, int Inputs, float Temperature, int ActionRepeat);
internal sealed record StartState(float X, float Y, int Direction, string TargetsHash);
internal sealed record Episode(string Model, string Mode, string Map, string Family, string Kind, int Seed,
    StartState Start, int Captures, double Distance, int LongestStationary, int LongestAlternation,
    double SmallestSpan500, int VisitedCells, int LongestWithoutCapture, int UnreachableTargets, int FewestReachableTargets, int Respawns);
internal sealed record Interval(double Low, double High);

internal static class Program
{
    private const int Window = 500;
    private const int CellSize = 100;
    private const BindingFlags PrivateInstance = BindingFlags.NonPublic | BindingFlags.Instance;
    private static readonly FieldInfo Arena = typeof(CheckpointPlayback).GetField("environment", PrivateInstance);
    private static readonly FieldInfo Settings = typeof(CheckpointPlayback).GetField("settings", PrivateInstance);
    private static readonly FieldInfo Tank = typeof(TankEnvironment).GetField("tank", PrivateInstance);
    private static readonly FieldInfo Direction = typeof(TankEnvironment).GetField("direction", PrivateInstance);
    private static readonly MethodInfo Spawn = typeof(TankEnvironment).GetMethod("Spawn", PrivateInstance);
    private static readonly JsonSerializerOptions Json = new() { WriteIndented = true, PropertyNameCaseInsensitive = true };

    private static int Main(string[] args)
    {
        try
        {
            if (args is ["prepare", var profile, var suite])
                Prepare(profile, suite, BitConverter.ToInt32(RandomNumberGenerator.GetBytes(sizeof(int))));
            else if (args is ["prepare", var reproductionProfile, var reproductionSuite, var seed])
                Prepare(reproductionProfile, reproductionSuite, int.Parse(seed, CultureInfo.InvariantCulture));
            else if (args is ["evaluate", var input, var models, var output, var steps, var parallelism])
                Evaluate(input, models, output, Parse(steps, 1500), Parse(parallelism, 1));
            else
                throw new ArgumentException("Используйте prepare <профиль> <новый-набор.json> [seed] или evaluate <набор.json> <модели.json> <новый-отчёт.json> <шаги> <параллелизм>.");
            return 0;
        }
        catch (Exception error)
        {
            Console.Error.WriteLine(error);
            return 1;
        }
    }

    private static int Parse(string value, int minimum) =>
        int.TryParse(value, NumberStyles.None, CultureInfo.InvariantCulture, out int result) && result >= minimum
        ? result : throw new ArgumentOutOfRangeException(nameof(value), $"Требуется целое число от {minimum}.");

    private static string Sha256(byte[] bytes) => Convert.ToHexString(SHA256.HashData(bytes)).ToLowerInvariant();

    private static void WriteNew<T>(string path, T value)
    {
        using var stream = new FileStream(SqliteDatabase.WritablePath(path), FileMode.CreateNew);
        JsonSerializer.Serialize(stream, value, Json);
    }

    private static void Prepare(string profile, string path, int seed)
    {
        var settings = ExperimentSettings.FromJson(File.ReadAllText(profile));
        var plan = AuditSuite.Create(settings, seed);
        WriteNew(path, plan);
        Console.WriteLine(JsonSerializer.Serialize(new
        {
            suiteSha256 = Sha256(File.ReadAllBytes(path)),
            maps = plan.Maps.Length,
            starts = plan.Maps.Sum(map => map.Starts.Length)
        }));
    }

    private static void Evaluate(string path, string manifest, string destination, int steps, int workers)
    {
        if (File.Exists(destination))
            throw new IOException("Отчёт уже существует. Укажите новый путь.");
        byte[] raw = File.ReadAllBytes(path);
        var suite = JsonSerializer.Deserialize<AuditSuite>(raw, Json);
        var canonical = ExperimentSettings.FromJson(suite.Profile);
        if (suite.Maps.Select(map => AuditSuite.GeometryKey(map.Walls)).Distinct().Count() != suite.Maps.Length)
            throw new InvalidDataException("Набор содержит одинаковые планировки.");
        byte[] manifestBytes = File.ReadAllBytes(manifest);
        var models = JsonSerializer.Deserialize<ModelCase[]>(manifestBytes, Json);
        if (models.Length == 0 || models.Select(model => model.Name).Distinct().Count() != models.Length)
            throw new ArgumentException("Укажите хотя бы одну модель и уникальные имена всех моделей.");
        var frozen = models.Select(model => Freeze(canonical, model)).ToArray();
        var cases = suite.Maps.SelectMany(map => map.Starts.Select(start => (Map: map, Start: start))).ToArray();
        var modeResults = new List<Episode[]>();
        foreach (var model in frozen)
            foreach (string mode in model.Model.Modes)
            {
                var episodes = EvaluateMode(model, mode, steps, workers, cases);
                if (modeResults.Count > 0 && !episodes.Select(episode => episode.Start).SequenceEqual(modeResults[0].Select(episode => episode.Start)))
                    throw new InvalidDataException("Положение танка, курс или начальные цели различаются у сравниваемых моделей.");
                modeResults.Add(episodes);
                Console.Error.WriteLine($"Проверено {episodes.Length} заездов: {model.Model.Name} / {mode}");
            }

        var random = modeResults.Where(group => group[0].Mode is "random" or "random-repeat").ToArray();
        if (random.GroupBy(group => group[0].Mode).Any(group => group.Count() > 1))
            throw new ArgumentException("В одном сравнении у каждого вида случайного контроля должен быть один запуск.");
        var summary = modeResults.Select(group => Summarize(group, random, steps)).ToArray();
        WriteNew(destination, new
        {
            SuiteSha256 = Sha256(raw),
            ManifestSha256 = Sha256(manifestBytes),
            StepsPerEpisode = steps,
            LatticeSpacing = canonical.MoveSpeed,
            LocalSpanThreshold = canonical.TankSize,
            LocalWindow = Window,
            CoverageCellSize = CellSize,
            FrozenModels = frozen.Select(model => new
            {
                model.Model.Name, model.Model.Checkpoint, model.Sha256, model.Steps, model.Runtime, model.Inputs,
                model.Temperature, model.ActionRepeat
            }),
            Suite = suite.Maps.Select(map => new {
                map.Name, map.Family, map.Walls, GeometrySha256 = Sha256(Encoding.UTF8.GetBytes(AuditSuite.GeometryKey(map.Walls))),
                StartCounts = map.Starts.GroupBy(start => start.Kind).ToDictionary(group => group.Key, group => group.Count()),
            }),
            Summary = summary,
            Episodes = modeResults.SelectMany(group => group)
        });
        Console.WriteLine(JsonSerializer.Serialize(summary, Json));
    }

    private static FrozenModel Freeze(ExperimentSettings canonical, ModelCase model)
    {
        if (string.IsNullOrWhiteSpace(model.Name) || model.Modes.Length == 0 ||
            model.Modes.Distinct().Count() != model.Modes.Length ||
            model.Modes.Any(mode => mode is not ("playback" or "greedy" or "random" or "random-repeat")))
            throw new ArgumentException("У модели необходимы имя и уникальные режимы playback, greedy, random или random-repeat.");
        using var repository = new ExperimentRepository(model.Database, readOnly: true);
        var row = repository.Database.Query("""
            SELECT c.sha256,c.step,r.runtime FROM checkpoints c JOIN runs r ON c.run_id=r.id WHERE c.id=?
            """, model.Checkpoint).Single();
        var playback = repository.LoadCheckpointPlayback(model.Checkpoint);
        var settings = (ExperimentSettings)Settings.GetValue(playback);
        if (!settings.RandomTankSpawn || settings.EndOnCapture || settings.Shooting ||
            settings.Width != canonical.Width || settings.Height != canonical.Height || settings.TankSize != canonical.TankSize ||
            settings.MoveSpeed != canonical.MoveSpeed || settings.TargetCount != canonical.TargetCount || settings.TargetSize != canonical.TargetSize)
            throw new InvalidDataException("Число и размеры объектов, шаг движения и правила сбора должны совпадать.");
        return new FrozenModel(model, (string)row["sha256"], Convert.ToInt64(row["step"]), (string)row["runtime"],
            settings.ObservationSize, settings.PlaybackTemperature, settings.EvaluationActionRepeat);
    }

    private static Episode[] EvaluateMode(FrozenModel model, string mode, int steps, int workers, (MapCase Map, StartCase Start)[] cases)
    {
        var result = new Episode[cases.Length];
        Parallel.For(0, Math.Min(workers, cases.Length), index =>
        {
            using var repository = new ExperimentRepository(model.Model.Database, readOnly: true);
            if ((string)repository.Database.Scalar("SELECT sha256 FROM checkpoints WHERE id=?", model.Model.Checkpoint) != model.Sha256)
                throw new InvalidDataException("Контрольная точка изменилась после фиксации.");
            var playback = repository.LoadCheckpointPlayback(model.Model.Checkpoint);
            var settings = (ExperimentSettings)Settings.GetValue(playback);
            if (mode == "greedy")
                settings.PlaybackTemperature = 0;
            for (int i = index; i < cases.Length; i += Math.Min(workers, cases.Length))
                result[i] = Play(playback, settings, model.Model.Name, mode, cases[i].Map, cases[i].Start, steps);
        });
        return result;
    }

    private static Episode Play(CheckpointPlayback playback, ExperimentSettings settings, string model, string mode,
        MapCase map, StartCase start, int steps)
    {
        playback.SetSeed(start.Seed);
        playback.RestartOnWalls(map.Walls.Select(wall => wall.ToSpec()));
        var env = (TankEnvironment)Arena.GetValue(playback);
        var walls = map.Walls.Select(wall => wall.ToBox()).ToArray();
        if (start.Kind != "natural")
        {
            // Меняется только начальная сцена. Расстановка целей и все действия используют движок игры.
            Tank.SetValue(env, new Box(start.X, start.Y, settings.TankSize, settings.TankSize));
            Direction.SetValue(env, start.Direction);
            var targetsToRespawn = (Box[])env.Targets;
            Array.Clear(targetsToRespawn, 0, targetsToRespawn.Length);
            for (int i = 0; i < targetsToRespawn.Length; i++)
                targetsToRespawn[i] = (Box)Spawn.Invoke(env, new object[] { settings.TargetSize, i });
        }

        var arenaStart = env.Tank;
        if (arenaStart.X != (int)arenaStart.X || arenaStart.Y != (int)arenaStart.Y ||
            !Reachability.IsFree(settings, walls, arenaStart.X, arenaStart.Y))
            throw new InvalidDataException("Старт не находится на свободной целочисленной позиции.");
        var reach = new Reachability(settings, walls, (int)arenaStart.X, (int)arenaStart.Y);
        if (reach.Reachable == 0 || reach.Reachable != reach.FreePositions)
            throw new InvalidDataException("В карте обнаружена изолированная область.");
        var targets = env.Targets.ToArray();
        var initial = new StartState(arenaStart.X, arenaStart.Y, (int)Direction.GetValue(env),
            Sha256(Encoding.UTF8.GetBytes(string.Join("|", targets.Select(target =>
                FormattableString.Invariant($"{target.X:R},{target.Y:R},{target.W:R},{target.H:R}"))))));
        int inaccessible = targets.Count(target => !reach.CanCapture(target));
        int fewestReachable = targets.Length - inaccessible;
        var rng = CheckpointPlayback.CreateActionRandom(start.Seed);
        bool randomControl = mode is "random" or "random-repeat";
        int repeat = mode == "random-repeat" ? settings.EvaluationActionRepeat : 1;
        int randomAction = 0;
        Box previous = arenaStart, beforePrevious = arenaStart;
        int stationary = 0, maxStationary = 0, alternating = 0, maxAlternating = 0, captures = 0,
            longestGap = 0, lastCapture = 0, respawns = 0;
        double distance = 0, minDiagonal = double.PositiveInfinity;
        var visited = new HashSet<(int, int)> { Cell(arenaStart) };
        var x = new RollingRange(steps + 1);
        var y = new RollingRange(steps + 1);

        for (int step = 1; step <= steps; step++)
        {
            if (randomControl)
            {
                if ((step - 1) % repeat == 0)
                    randomAction = rng.Next(4);
                env.StepDemonstration(randomAction);
            }
            else
                playback.AdvanceDemonstration();
            if (env.Steps != step)
                throw new InvalidDataException("Непрерывный эпизод неожиданно завершился.");

            if (env.Score != captures)
            {
                respawns += env.Score - captures;
                captures = env.Score;
                int currentlyReachable = 0;
                for (int i = 0; i < targets.Length; i++)
                {
                    Box target = env.Targets[i];
                    bool reachable = reach.CanCapture(target);
                    if (reachable)
                        currentlyReachable++;
                    else if (!SamePosition(target, targets[i]))
                        inaccessible++;
                    targets[i] = target;
                }
                fewestReachable = Math.Min(fewestReachable, currentlyReachable);
                longestGap = Math.Max(longestGap, step - lastCapture - 1);
                lastCapture = step;
            }
            Box next = env.Tank;
            bool moved = !SamePosition(previous, next);
            stationary = moved ? 0 : stationary + 1;
            maxStationary = Math.Max(stationary, maxStationary);
            alternating = moved && SamePosition(beforePrevious, next) ? Math.Max(2, alternating + 1) : 0;
            maxAlternating = Math.Max(maxAlternating, alternating);
            distance += Math.Abs(next.X - previous.X) + Math.Abs(next.Y - previous.Y);

            visited.Add(Cell(next));
            float dx = x.Add(step, next.CenterX), dy = y.Add(step, next.CenterY);
            if (step >= Window)
                minDiagonal = Math.Min(minDiagonal, Math.Sqrt(dx * dx + dy * dy));
            beforePrevious = previous;
            previous = next;
        }
        int gap = Math.Max(longestGap, steps - lastCapture);
        return new Episode(model, mode, map.Name, map.Family, start.Kind, start.Seed, initial, captures, distance,
            maxStationary, maxAlternating, minDiagonal, visited.Count, gap, inaccessible, fewestReachable, respawns);
    }

    private static (int, int) Cell(Box tank) => ((int)tank.CenterX / CellSize, (int)tank.CenterY / CellSize);
    private static bool SamePosition(Box a, Box b) => a.X == b.X && a.Y == b.Y;

    private sealed class RollingRange
    {
        private readonly float[] values;
        private readonly int[] minima, maxima;
        private int firstMin, nextMin, firstMax, nextMax;

        public RollingRange(int size)
        {
            values = new float[size];
            minima = new int[size];
            maxima = new int[size];
        }

        public float Add(int index, float value)
        {
            values[index] = value;
            while (firstMin < nextMin && minima[firstMin] <= index - Window) firstMin++;
            while (firstMax < nextMax && maxima[firstMax] <= index - Window) firstMax++;
            while (nextMin > firstMin && values[minima[nextMin - 1]] >= value) nextMin--;
            while (nextMax > firstMax && values[maxima[nextMax - 1]] <= value) nextMax--;
            minima[nextMin++] = index;
            maxima[nextMax++] = index;
            return values[maxima[firstMax]] - values[minima[firstMin]];
        }
    }

    private static object Summarize(Episode[] episodes, Episode[][] baselines, int steps)
    {
        var first = episodes[0];
        var original = episodes.Where(row => row.Family == "original").ToArray();
        var holdout = episodes.Where(row => row.Family != "original").ToArray();
        var means = holdout.GroupBy(row => row.Map).ToDictionary(group => group.Key, group => group.Average(row => row.Captures));
        var paired = baselines.ToDictionary(baseline => baseline[0].Mode, baseline =>
        {
            var reference = baseline.Where(row => row.Family != "original").GroupBy(row => row.Map)
                .ToDictionary(group => group.Key, group => group.Average(row => row.Captures));
            return Bootstrap(means.Select(pair => pair.Value - reference[pair.Key]).ToArray());
        });
        return new
        {
            first.Model,
            first.Mode,
            Original = Aggregate(original),
            Unseen = Aggregate(holdout),
            UnseenMapMeanRange = new Interval(means.Values.Min(), means.Values.Max()),
            UnseenMapBootstrap95 = Bootstrap(means.Values.ToArray()),
            UnseenPairedDifference95 = paired,
            UnseenByFamily = holdout.GroupBy(row => row.Family).ToDictionary(group => group.Key, group => Aggregate(group.ToArray())),
            UnseenByStart = holdout.GroupBy(row => row.Kind).ToDictionary(group => group.Key, group => Aggregate(group.ToArray())),
            Maps = episodes.GroupBy(row => row.Map).ToDictionary(group => group.Key, group => Aggregate(group.ToArray()))
        };

        object Aggregate(Episode[] sample)
        {
            var scores = sample.Select(row => row.Captures).Order().ToArray();
            return new
            {
                Episodes = sample.Length,
                Total = scores.Sum(),
                Mean = scores.Average(),
                RatePer1000 = scores.Average() * 1000 / steps,
                P10 = scores[(int)Math.Ceiling(scores.Length * 0.1) - 1],
                Median = (scores[(scores.Length - 1) / 2] + scores[scores.Length / 2]) / 2.0,
                Minimum = scores[0],
                Zero = scores.Count(score => score == 0),
                Stationary100 = sample.Count(row => row.LongestStationary >= 100),
                Alternating100 = sample.Count(row => row.LongestAlternation >= 100),
                Local500 = sample.Count(row => row.SmallestSpan500 < 96),
                WorstStationary = sample.Max(row => row.LongestStationary),
                WorstAlternation = sample.Max(row => row.LongestAlternation),
                LowestSpan500 = sample.Min(row => row.SmallestSpan500),
                MedianVisited = sample.Select(row => row.VisitedCells).Order().Skip((sample.Length - 1) / 2).Take(sample.Length % 2 == 0 ? 2 : 1).Average(),
                LongestWithoutCapture = sample.Max(row => row.LongestWithoutCapture),
                UnreachableTargets = sample.Sum(row => row.UnreachableTargets),
                FewestReachableTargets = sample.Min(row => row.FewestReachableTargets),
                TargetPlacements = sample.Sum(row => row.Respawns + 10)
            };
        }
    }

    private static Interval Bootstrap(double[] mapMeans)
    {
        const int samples = 10000;
        var rng = new RandomSource(4901973);
        var estimates = new double[samples];
        for (int i = 0; i < estimates.Length; i++)
        {
            double sum = 0;
            for (int j = 0; j < mapMeans.Length; j++)
                sum += mapMeans[rng.Next(mapMeans.Length)];
            estimates[i] = sum / mapMeans.Length;
        }
        Array.Sort(estimates);
        return new Interval(estimates[249], estimates[9749]);
    }
}
