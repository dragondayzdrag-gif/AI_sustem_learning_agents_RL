using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Text.Json;
using System.Threading.Tasks;
using TanksAI.Core;

internal static class Program
{
    private const int CellSize = 100;
    private const int WindowSteps = 500;
    private const BindingFlags PrivateInstance = BindingFlags.NonPublic | BindingFlags.Instance;
    private static readonly MethodInfo Start = typeof(CheckpointPlayback).GetMethod("Start", PrivateInstance);
    private static readonly FieldInfo Arena = typeof(CheckpointPlayback).GetField("environment", PrivateInstance);
    private static readonly FieldInfo PlaybackSettings = typeof(CheckpointPlayback).GetField("settings", PrivateInstance);
    private static readonly FieldInfo PlaybackRules = typeof(CheckpointPlayback).GetField("arenaRules", PrivateInstance);
    private static readonly FieldInfo Tank = typeof(TankEnvironment).GetField("tank", PrivateInstance);
    private static readonly FieldInfo Direction = typeof(TankEnvironment).GetField("direction", PrivateInstance);
    private static readonly MethodInfo Spawn = typeof(TankEnvironment).GetMethod("Spawn", PrivateInstance);

    private sealed record StartCase(int Seed, string Kind, Box Placement, int Direction);
    private sealed record Episode(
        int Seed, string Kind, float StartX, float StartY, int StartDirection,
        float EndX, float EndY, int Steps, int Captures, double Distance,
        int LongestStationary, int LastMovingStep, int LongestCloseToAnchor,
        int FewestCellsInWindow, int VisitedCells, int ReachableCells, int ReachablePositions,
        double Coverage, double FinalWindowSpan, int LastCaptureStep, int? LoopStart, int? LoopPeriod, double? LoopSpan);

    private static int Main(string[] args)
    {
        try
        {
            Audit(args);
            return 0;
        }
        catch (Exception error)
        {
            Console.Error.WriteLine(error);
            return 1;
        }
    }

    private static void Audit(string[] args)
    {
        if (args.Length % 2 != 0)
            throw new ArgumentException("Каждому аргументу требуется значение.");
        var options = new Dictionary<string, string>(StringComparer.Ordinal);
        for (int i = 0; i < args.Length; i += 2)
        {
            if (args[i] is not ("--db" or "--run" or "--step" or "--starts" or "--steps" or "--seed" or "--output" or "--trace" or "--parallel" or "--coordinates"))
                throw new ArgumentException("Неизвестный аргумент: " + args[i]);
            options.Add(args[i], args[i + 1]);
        }

        string run = options["--run"];
        int count = ReadInt(options, "--starts", 64, 0);
        int steps = ReadInt(options, "--steps", 5000, 1);
        int seed = ReadInt(options, "--seed", 73901, int.MinValue);
        int workers = Math.Min(count, ReadInt(options, "--parallel", 1, 1));
        string coordinates = options.TryGetValue("--coordinates", out string mode) ? mode : "integer";
        if (coordinates is not ("integer" or "fractional"))
            throw new ArgumentException("Координаты старта задаются как integer или fractional.");
        using var repository = new ExperimentRepository(options["--db"], readOnly: true);
        var checkpoints = repository.Checkpoints(run);
        long requestedStep = options.TryGetValue("--step", out string stepText)
            ? long.Parse(stepText, CultureInfo.InvariantCulture)
            : Convert.ToInt64(checkpoints.First()["step"]);
        string checkpoint = (string)checkpoints.First(row => Convert.ToInt64(row["step"]) == requestedStep)["id"];
        var playback = repository.LoadCheckpointPlayback(checkpoint);
        var settings = (ExperimentSettings)PlaybackSettings.GetValue(playback);
        var rules = (CheckpointArenaRules)PlaybackRules.GetValue(playback);
        if (settings.EndOnCapture)
            throw new InvalidOperationException("Проверка одной непрерывной арены требует отключённого завершения при захвате.");
        Box[] walls = playback.Snapshot().Walls;
        var cases = CreateStarts(settings, walls, rules, count, seed, coordinates == "integer");
        var results = new Episode[cases.Count + 1];
        if (workers > 1 && options.ContainsKey("--trace"))
            throw new ArgumentException("Для записи траекторий CSV задайте одного исполнителя.");
        using var trace = options.TryGetValue("--trace", out string tracePath) ? File.CreateText(tracePath) : null;
        trace?.WriteLine("episode,step,x,y,direction,score");

        results[0] = Simulate(playback, settings, walls, rules, "natural", steps, trace, 0);
        if (workers == 1)
        {
            EvaluateStarts(0, playback);
        }
        else if (workers > 1)
        {
            var copies = new CheckpointPlayback[workers];
            copies[0] = playback;
            for (int i = 1; i < workers; i++)
                copies[i] = repository.LoadCheckpointPlayback(checkpoint);
            Parallel.For(0, workers, worker => EvaluateStarts(worker, copies[worker]));
        }

        var coverage = results.Select(row => row.Coverage).OrderBy(value => value).ToArray();
        var summary = new
        {
            Episodes = results.Length,
            TotalSteps = results.Sum(row => (long)row.Steps),
            StationaryAtLeast100 = results.Count(row => row.LongestStationary >= 100),
            CloseToAnchorAtLeast500 = results.Count(row => row.LongestCloseToAnchor >= 500),
            WorstStationary = results.Max(row => row.LongestStationary),
            WorstCloseToAnchor = results.Max(row => row.LongestCloseToAnchor),
            WorstWindowCells = results.Min(row => row.FewestCellsInWindow),
            WorstCoverage = coverage[0],
            MedianCoverage = (coverage[(coverage.Length - 1) / 2] + coverage[coverage.Length / 2]) / 2,
            AverageCoverage = results.Average(row => row.Coverage),
            AverageCaptures = results.Average(row => row.Captures),
            ExactLoops = results.Count(row => row.LoopPeriod.HasValue),
            LocalExactLoops = results.Count(row => row.LoopSpan < settings.TankSize)
        };
        string sourceRuntime = (string)repository.Database.Scalar("SELECT runtime FROM runs WHERE id=?", run);
        var report = new
        {
            Run = run,
            Checkpoint = checkpoint,
            CheckpointStep = playback.CheckpointStep,
            SourceRuntime = sourceRuntime,
            LidarRoundForPlayback = rules.RoundLidar,
            AuditSeed = seed,
            Coordinates = coordinates,
            StepsPerStart = steps,
            CellSize,
            WindowSteps,
            AnchorDistance = settings.TankSize,
            Map = new { settings.Width, settings.Height, settings.TankSize, settings.MoveSpeed, settings.TargetCount, settings.LidarDistance, WallCount = walls.Length },
            Summary = summary,
            StartKinds = results.GroupBy(row => row.Kind).ToDictionary(group => group.Key, group => group.Count()),
            Episodes = results
        };
        var jsonOptions = new JsonSerializerOptions { WriteIndented = true };
        if (options.TryGetValue("--output", out string path))
            File.WriteAllText(path, JsonSerializer.Serialize(report, jsonOptions));
        Console.WriteLine(JsonSerializer.Serialize(summary, jsonOptions));

        void EvaluateStarts(int worker, CheckpointPlayback session)
        {
            for (int index = worker; index < cases.Count; index += workers)
            {
                StartCase test = cases[index];
                SetStart(session, settings, test);
                results[index + 1] = Simulate(session, settings, walls, rules, test.Kind, steps, trace, index + 1);
            }
        }
    }

    private static int ReadInt(Dictionary<string, string> options, string key, int fallback, int minimum)
    {
        if (!options.TryGetValue(key, out string value))
            return fallback;
        if (!int.TryParse(value, NumberStyles.Integer, CultureInfo.InvariantCulture, out int number) || number < minimum)
            throw new ArgumentOutOfRangeException(key, value, $"Минимальное допустимое значение {minimum}.");
        return number;
    }

    private static List<StartCase> CreateStarts(ExperimentSettings settings, Box[] walls, CheckpointArenaRules rules,
        int count, int seed, bool integer)
    {
        var random = new RandomSource(seed);
        var result = new List<StartCase>(count);
        float size = settings.TankSize;
        float width = settings.Width - size;
        float height = settings.Height - size;
        if (integer)
        {
            width = MathF.Floor(width);
            height = MathF.Floor(height);
        }

        var corners = new[]
        {
            (X: 0f, Y: 0f, Direction: TankEnvironment.LeftAction),
            (X: width, Y: 0f, Direction: TankEnvironment.UpAction),
            (X: 0f, Y: height, Direction: TankEnvironment.DownAction),
            (X: width, Y: height, Direction: TankEnvironment.RightAction)
        };
        foreach (var corner in corners)
        {
            var box = new Box(corner.X, corner.Y, size, size);
            if (result.Count < count && IsFree(box, settings, walls))
                result.Add(new StartCase(unchecked((int)random.NextUInt()), "corner", box, corner.Direction));
        }
        if (count >= 128)
        {
            foreach (var corner in corners)
            {
                var box = new Box(corner.X, corner.Y, size, size);
                if (!IsFree(box, settings, walls))
                    continue;
                for (int direction = 0; direction < 4; direction++)
                {
                    if (direction != corner.Direction)
                        result.Add(new StartCase(unchecked((int)random.NextUInt()), "corner", box, direction));
                }
            }
        }

        // Разные прямоугольники арены, включая узкие проезды и зоны с препятствиями.
        int remaining = count - result.Count;
        int strata = (remaining + 3) / 4 * 3;
        strata = Math.Min(remaining, strata);
        int columns = Math.Max(1, (int)Math.Ceiling(Math.Sqrt(strata * settings.Width / settings.Height)));
        int rows = Math.Max(1, (int)Math.Ceiling((double)strata / columns));
        var areas = new List<(int Column, int Row)>();
        for (int row = 0; row < rows; row++)
            for (int column = 0; column < columns; column++)
                areas.Add((column, row));
        while (areas.Count > 0 && strata > 0)
        {
            int index = random.Next(areas.Count);
            var area = areas[index];
            areas.RemoveAt(index);
            bool added = TryRandom(
                width * area.Column / columns, width * (area.Column + 1) / columns,
                height * area.Row / rows, height * (area.Row + 1) / rows, nearWall: false);
            if (added) strata--;
        }

        while (result.Count < count)
        {
            if (!TryRandom(0, width, 0, height, nearWall: true) &&
                !TryRandom(0, width, 0, height, nearWall: false))
                throw new InvalidOperationException("Не удалось найти свободную стартовую позицию.");
        }
        return result;

        bool TryRandom(float left, float right, float top, float bottom, bool nearWall)
        {
            int firstX = (int)Math.Ceiling(left), lastX = (int)Math.Floor(right);
            int firstY = (int)Math.Ceiling(top), lastY = (int)Math.Floor(bottom);
            if (integer && (firstX > lastX || firstY > lastY))
                return false;
            for (int attempt = 0; attempt < 256; attempt++)
            {
                float x = integer ? firstX + random.Next(lastX - firstX + 1) : random.Uniform(left, right);
                float y = integer ? firstY + random.Next(lastY - firstY + 1) : random.Uniform(top, bottom);
                var box = new Box(x, y, size, size);
                if (!IsFree(box, settings, walls))
                    continue;
                if (nearWall && Enumerable.Range(0, 4).All(direction => TryMove(box, direction, settings, walls, rules, out _)))
                    continue;
                string kind = "stratum";
                if (nearWall)
                {
                    float edgeDistance = Math.Min(Math.Min(box.X, width - box.X), Math.Min(box.Y, height - box.Y));
                    kind = edgeDistance < settings.MoveSpeed ? "edge" : "near-wall";
                }
                result.Add(new StartCase(unchecked((int)random.NextUInt()), kind, box, random.Next(4)));
                return true;
            }
            return false;
        }
    }

    private static void SetStart(CheckpointPlayback playback, ExperimentSettings settings, StartCase test)
    {
        // Стартовая поза задаётся только для измерения, дальнейший показ использует штатную политику.
        Start.Invoke(playback, new object[] { test.Seed });
        var arena = (TankEnvironment)Arena.GetValue(playback);
        Tank.SetValue(arena, test.Placement);
        Direction.SetValue(arena, test.Direction);
        var targets = (Box[])arena.Targets;
        Array.Clear(targets, 0, targets.Length);
        for (int i = 0; i < targets.Length; i++)
            targets[i] = (Box)Spawn.Invoke(arena, new object[] { settings.TargetSize, i });
    }

    private static Episode Simulate(CheckpointPlayback playback, ExperimentSettings settings, Box[] walls,
        CheckpointArenaRules rules, string kind, int steps, StreamWriter trace, int episodeIndex)
    {
        var arena = (TankEnvironment)Arena.GetValue(playback);
        Box initial = arena.Tank;
        Box previous = initial;
        Box anchor = initial;
        int initialDirection = (int)Direction.GetValue(arena);
        int stationary = 0, lastMoving = 0, longestStationary = 0;
        int lastAnchor = 0, longestLocal = 0;
        int previousScore = 0, lastCapture = 0;
        int? loopStart = null, loopPeriod = null;
        double? loopSpan = null;
        double distance = 0;
        int windowSize = Math.Min(steps, WindowSteps);
        int minWindow = int.MaxValue;
        var visited = new HashSet<(int, int)> { Cell(initial) };
        var rolling = new Dictionary<(int, int), int>();
        var cells = new Queue<(int, int)>();
        var tail = new Queue<Box>();
        var states = new Dictionary<(float X, float Y, int Direction), int>();
        var positions = new Box[steps + 1];
        states.Add((initial.X, initial.Y, initialDirection), 0);
        positions[0] = initial;
        Trace(0, initialDirection);
        for (int step = 1; step <= steps; step++)
        {
            playback.AdvanceDemonstration();
            Box next = arena.Tank;
            int score = playback.Score;
            int action = playback.LastAction.GetValueOrDefault();
            if (score != previousScore)
            {
                lastCapture = step;
                previousScore = score;
                states.Clear();
            }
            // При выключенной стрельбе и без захвата повтор позиции и курса замыкает траекторию.
            if (!settings.Shooting && !loopPeriod.HasValue)
            {
                positions[step] = next;
                if (!states.TryAdd((next.X, next.Y, action), step))
                {
                    loopStart = states[(next.X, next.Y, action)];
                    loopPeriod = step - loopStart.Value;
                    loopSpan = Span(positions.Skip(loopStart.Value).Take(loopPeriod.Value));
                }
            }
            float dx = next.X - previous.X, dy = next.Y - previous.Y;
            if (dx == 0 && dy == 0)
            {
                stationary++;
                longestStationary = Math.Max(longestStationary, stationary);
            }
            else
            {
                distance += Math.Sqrt(dx * dx + dy * dy);
                stationary = 0;
                lastMoving = step;
            }
            dx = next.X - anchor.X;
            dy = next.Y - anchor.Y;
            if (dx * dx + dy * dy >= settings.TankSize * settings.TankSize)
            {
                anchor = next;
                lastAnchor = step;
            }
            else
            {
                longestLocal = Math.Max(longestLocal, step - lastAnchor);
            }
            var cell = Cell(next);
            visited.Add(cell);
            cells.Enqueue(cell);
            tail.Enqueue(next);
            rolling.TryGetValue(cell, out int visits);
            rolling[cell] = visits + 1;
            if (cells.Count > windowSize)
            {
                var expired = cells.Dequeue();
                tail.Dequeue();
                if (--rolling[expired] == 0)
                    rolling.Remove(expired);
            }
            if (cells.Count == windowSize)
                minWindow = Math.Min(minWindow, rolling.Count);
            previous = next;
            Trace(step, action < 4 ? action : (int)Direction.GetValue(arena));
        }
        var (reachablePositions, reachableCells) = Reachable(initial, settings, walls, rules);
        return new Episode(playback.Seed, kind, initial.X, initial.Y, initialDirection,
            previous.X, previous.Y, steps, playback.Score, distance, longestStationary, lastMoving, longestLocal,
            minWindow, visited.Count, reachableCells, reachablePositions, (double)visited.Count / reachableCells,
            Span(tail), lastCapture, loopStart, loopPeriod, loopSpan);

        void Trace(int step, int direction)
        {
            if (trace != null)
                trace.WriteLine(FormattableString.Invariant($"{episodeIndex},{step},{arena.Tank.X:R},{arena.Tank.Y:R},{direction},{playback.Score}"));
        }
    }

    private static double Span(IEnumerable<Box> boxes)
    {
        float width = boxes.Max(box => box.X) - boxes.Min(box => box.X);
        float height = boxes.Max(box => box.Y) - boxes.Min(box => box.Y);
        return Math.Sqrt(width * width + height * height);
    }

    private static (int Positions, int Cells) Reachable(Box initial, ExperimentSettings settings, Box[] walls, CheckpointArenaRules rules)
    {
        var visited = new HashSet<(int X, int Y)> { (0, 0) };
        var cells = new HashSet<(int, int)> { Cell(initial) };
        var queue = new Queue<((int X, int Y) Offset, Box Box)>();
        queue.Enqueue(((0, 0), initial));
        while (queue.TryDequeue(out var current))
        {
            for (int direction = 0; direction < 4; direction++)
            {
                TankEnvironment.DirectionVector(direction, out float dx, out float dy);
                var offset = (current.Offset.X + (int)dx, current.Offset.Y + (int)dy);
                if (!visited.Contains(offset) && TryMove(current.Box, direction, settings, walls, rules, out Box next))
                {
                    visited.Add(offset);
                    cells.Add(Cell(next));
                    queue.Enqueue((offset, next));
                }
            }
        }
        return (visited.Count, cells.Count);
    }

    private static bool TryMove(Box box, int direction, ExperimentSettings settings, Box[] walls,
        CheckpointArenaRules rules, out Box next)
    {
        TankEnvironment.DirectionVector(direction, out float dx, out float dy);
        next = box;
        next.X += dx * settings.MoveSpeed;
        next.Y += dy * settings.MoveSpeed;
        if (!rules.LegacyObservations)
            return IsFree(next, settings, walls);
        var passage = new Box(Math.Min(box.X, next.X), Math.Min(box.Y, next.Y),
            box.W + Math.Abs(next.X - box.X), box.H + Math.Abs(next.Y - box.Y));
        return IsFree(passage, settings, walls);
    }

    private static bool IsFree(Box box, ExperimentSettings settings, Box[] walls) =>
        box.X >= 0 && box.Y >= 0 && box.X + box.W <= settings.Width && box.Y + box.H <= settings.Height &&
        !walls.Any(wall => box.Intersects(wall));

    private static (int, int) Cell(Box box) => ((int)(box.CenterX / CellSize), (int)(box.CenterY / CellSize));
}
