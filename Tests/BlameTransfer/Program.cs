using System.Globalization;
using System.Security.Cryptography;
using System.Text.Json;
using System.Text.Json.Nodes;
using TanksAI.Core;

// dotnet run --project Tests/BlameTransfer -- <новый каталог для синтетических данных>
internal static partial class TransferTests
{
    private const int BaseSeed = int.MaxValue;
    private static int runs;

    private static void Check(bool ok, string detail)
    {
        if (!ok) throw new InvalidOperationException(detail);
    }

    private static string Hash(byte[] bytes) => Convert.ToHexString(SHA256.HashData(bytes)).ToLowerInvariant();

    private static ExperimentSettings Profile() => new()
    {
        EnvironmentCount = 1, WarmupSteps = 16, BatchSize = 4, ReplayCapacity = 64,
        HiddenLayers = [4], Dueling = false, Sensor = SensorKind.Coordinates,
        UsePythonL1Layout = false, Width = 256, Height = 256, TankSize = 24, MoveSpeed = 12,
        TargetSize = 20, TargetCount = 8, EpisodeSteps = 7, EvaluationActionRepeat = 3
    };

    // У сети нулевые веса. Только четыре смещения выхода задают известные Q для любого наблюдения.
    private static string Fixture(string file, float[] q, bool terminal = false, int targets = 8, int repeat = 3)
    {
        var settings = Profile();
        settings.EndOnCapture = terminal;
        settings.TargetCount = targets;
        settings.EvaluationActionRepeat = repeat;
        using var engine = new TrainingEngine(settings, net =>
        {
            foreach (var block in net.ParameterBlocks) Array.Clear(block.Value);
            q.CopyTo(net.ParameterBlocks[^1].Value.AsSpan()[^q.Length..]);
        }, initialSteps: 42);
        Check(engine.Online.Forward(new float[settings.ObservationSize]).SequenceEqual(q), "Не заданы контрольные Q.");
        using var stream = new FileStream(file, FileMode.CreateNew);
        stream.Write(engine.Checkpoint());
        return file;
    }

    // Запускаем точку входа собранного CLI со штатным разбором аргументов и записью JSON.
    private static string RunCommand(string verb, int expected, params string[] args) =>
        CheckCommand(verb, expected, null, args);

    private static (int Code, string Error) InvokeCli(string[] command)
    {
        runs++;
        var original = Console.Error;
        using var errors = new StringWriter();
        try
        {
            Console.SetError(errors);
            int code = (int)typeof(TrainingEngine).Assembly.EntryPoint.Invoke(null, [command]);
            return (code, errors.ToString());
        }
        finally { Console.SetError(original); }
    }

    private static string CheckCommand(string verb, int expected, string diagnostic, params string[] args)
    {
        string output = Path.GetFullPath(verb == "eval" ? $"case-{runs + 1}.json" : $"train-{runs + 1}");
        var (code, errors) = InvokeCli([verb, "--out", output, .. args]);
        Check(code == expected && (expected == 0
                ? (verb == "eval" ? File.Exists(output) : Directory.Exists(output)) : !Path.Exists(output)),
            $"Сценарий {runs}, ожидался код {expected}, получен {code}. {errors}");
        if (code == 0) return output;
        Check(errors.Length > 0, $"Нет сообщения об отказе в сценарии {runs}.");
        if (diagnostic != null)
            Check(errors.Contains(diagnostic), $"В сценарии {runs} ожидалось «{diagnostic}». {errors}");
        return null;
    }

    private static JsonArray Run(int expected, params string[] args)
    {
        string output = RunCommand("eval", expected, args);
        return output == null ? null : JsonNode.Parse(File.ReadAllBytes(output)).AsArray();
    }

    // Независимое вычисление дисперсии через попарные расстояния и выбор по накопленным вероятностям.
    private static Func<int> Sampler(float[] q, string policy, double? arg, RandomSource rng)
    {
        int best = Array.IndexOf(q, q.Max());
        if (policy == "greedy") return () => best;
        if (policy == "uniform") return () => rng.Next(q.Length);
        if (policy == "epsilon") return () => rng.Unit() < arg.Value ? rng.Next(q.Length) : best;
        double variance = q.Sum(x => q.Sum(y => Math.Pow((double)x - y, 2))) / (2 * q.Length * q.Length);
        double scale = policy == "normalized" ? Math.Max(1e-8, Math.Sqrt(variance)) : 1;
        var weights = q.Select(x => Math.Exp(((double)x - q[best]) / (arg.Value * scale))).ToArray();
        var cdf = Enumerable.Range(1, q.Length).Select(i => weights.Take(i).Sum() / weights.Sum()).ToArray();
        return () =>
        {
            double u = rng.Unit();
            return Array.FindIndex(cdf, p => p >= u);
        };
    }

    private static int Longest(IEnumerable<bool> stopped)
    {
        int current = 0, longest = 0;
        foreach (bool value in stopped)
        {
            current = value ? current + 1 : 0;
            longest = Math.Max(current, longest);
        }
        return longest;
    }

    private sealed record Adaptive(double HotTemperature, int Patience, int Targets);

    private static void Compare(JsonNode row, int start, int horizon, string policy, double? arg,
                                float[] q, string checkpointSha256, Adaptive adaptive = null, int? targetCount = null,
                                int? recoveryPause = null, int repeat = 3)
    {
        int seed = unchecked(BaseSeed + start);
        var rng = new RandomSource(seed);
        var decide = Sampler(q, adaptive == null ? policy : "normalized", arg, rng);
        var heated = adaptive == null ? null : Sampler(q, "normalized", adaptive.HotTemperature, rng);
        var settings = Profile();
        settings.TargetCount = targetCount ?? adaptive?.Targets ?? settings.TargetCount;
        settings.EvaluationActionRepeat = repeat;
        // У CLI учебный лимит равен семи. В эталоне используем обычный Step с заведомо большим лимитом.
        settings.EpisodeSteps = horizon + 1;
        var env = new TankEnvironment(settings, start);
        var captures = new int[horizon];
        var stopped = new bool[horizon];
        using var trace = new MemoryStream();
        using var writer = new BinaryWriter(trace);
        int action = 0, remaining = adaptive?.Patience ?? -1;
        var hot = new bool[horizon];
        for (int i = 0; i < horizon; i++)
        {
            // Обратный отсчёт по завершённым физическим шагам. Решение при смене режима вне очереди.
            hot[i] = remaining == 0;
            if (i % settings.EvaluationActionRepeat == 0 || (i > 0 && hot[i] != hot[i - 1]))
                action = hot[i] ? heated() : decide();
            var before = env.Tank;
            captures[i] = env.Step(action).Captures;
            if (adaptive != null)
                remaining = captures[i] > 0 ? adaptive.Patience : Math.Max(0, remaining - 1);
            stopped[i] = before.X == env.Tank.X && before.Y == env.Tank.Y;
            writer.Write(i + 1);
            writer.Write(env.Tank.X);
            writer.Write(env.Tank.Y);
            writer.Write(env.Snapshot().Direction);
            writer.Write(action);
            writer.Write(env.Score);
        }
        var windows = captures.Chunk(500).Select((chunk, index) =>
        {
            int offset = index * 500, end = offset + chunk.Length;
            var local = stopped[offset..end];
            return new { fromStep = offset + 1, toStep = end, captures = chunk.Sum(),
                score = captures.Take(end).Sum(), stationarySteps = local.Count(x => x), maxStationaryRun = Longest(local) };
        });
        var expected = JsonSerializer.SerializeToNode(new
        {
            family = -1, mapSeed = 17, start, horizon, policy,
            epsilon = policy == "epsilon" ? arg : null,
            temperature = policy is "normalized" or "softmax" or "adaptive" ? arg : null,
            basePolicySeed = BaseSeed, policySeed = unchecked((uint)seed), checkpointStep = 42, checkpointSha256,
            traceSha256 = Hash(trace.ToArray()), captures = captures.Sum(), first128 = captures.Take(128).Sum(),
            after128 = captures.Skip(128).Sum(), tailWindow = Math.Min(5000, horizon),
            tailCaptures = captures.TakeLast(5000).Sum(), stationarySteps = stopped.Count(x => x),
            maxStationaryRun = Longest(stopped), stationaryTail = stopped.Reverse().TakeWhile(x => x).Count(), windows
        });
        if (adaptive != null)
        {
            expected["hotTemperature"] = adaptive.HotTemperature;
            expected["patience"] = adaptive.Patience;
            expected["hotSteps"] = hot.Count(x => x);
            expected["hotSwitches"] = hot.Zip(hot.Skip(1)).Count(pair => !pair.First && pair.Second);
            expected["hotCaptures"] = captures.Where((_, i) => hot[i]).Sum();
        }
        if (targetCount.HasValue) expected["targetCount"] = targetCount.Value;
        else Check(!row.AsObject().ContainsKey("targetCount"), "Без флага появилось поле targetCount.");
        if (recoveryPause.HasValue)
            AddRecoveryExpected(expected, captures, trace.ToArray(), recoveryPause.Value, repeat);
        else Check(!RecoveryKeys.Any(row.AsObject().ContainsKey), "Без флага появились поля паузы.");
        foreach (var (key, value) in expected.AsObject())
            Check(row.AsObject().ContainsKey(key) && JsonNode.DeepEquals(value, row[key]),
                $"{policy}, старт {start}, длина {horizon}, расхождение в поле {key}.");
    }

    private static void VerifyAdaptive(string[] common, string checkpoint, float[] q, float[] flat)
    {
        var mode = new Adaptive(1.8, 500, 1);
        string sparse = Fixture("sparse.gz", q, targets: 1);
        string equal = Fixture("equal.gz", flat, targets: 1);
        void Verify(string file, float[] values, int start, int steps, Adaptive options,
                    int hotSteps, int switches, int hotCaptures, int captures)
        {
            var rows = Run(0, [.. common, "--checkpoint", file, "--steps", steps.ToString(), "--start", start.ToString(),
                "--policy", "adaptive", "--temperature", "1.15", "--hot-temperature", options.HotTemperature.ToString(),
                "--patience", options.Patience.ToString()]);
            Check(rows.Count == 1, "Ожидался один адаптивный заезд.");
            var row = rows[0];
            Compare(row, start, steps, "adaptive", 1.15, values, Hash(File.ReadAllBytes(file)), options);
            Check(((int)row["hotSteps"], (int)row["hotSwitches"], (int)row["hotCaptures"], (int)row["captures"])
                == (hotSteps, switches, hotCaptures, captures), $"Неверные счётчики adaptive на шаге {steps}.");
        }

        // На старте 5 смена режима прерывает повтор на ходах 501 и 1620.
        // Следующие плановые решения остаются на ходах 502 и 1621. Захват на 1619 ещё горячий.
        foreach (var (steps, hotSteps, switches, goals) in new[]
        {
            (499, 0, 0, 0), (500, 0, 0, 0), (501, 1, 1, 0), (502, 2, 1, 0),
            (1618, 1118, 1, 0), (1619, 1119, 1, 1), (1620, 1119, 1, 1), (1621, 1119, 1, 1),
            (2119, 1119, 1, 1), (2120, 1120, 2, 1), (2121, 1121, 2, 1)
        })
            Verify(sparse, q, 5, steps, mode, hotSteps, switches, goals, goals);

        // Равные Q дают равномерный выбор при обеих температурах. Захват на пороге отменяет нагрев.
        Verify(equal, flat, 4, 1026, mode, 525, 1, 1, 1);
        Verify(checkpoint, q, 1, 28, new Adaptive(1.8, 27, 8), 0, 0, 0, 1);

        string[] input = [.. common, "--checkpoint", sparse, "--steps", "501", "--start", "5", "--policy"];
        foreach (string options in new[]
        {
            "adaptive --hot-temperature 1.8 --patience 500", "adaptive --temperature 1.15 --patience 500",
            "adaptive --temperature 1.15 --hot-temperature 1.8", "normalized --temperature 1.15 --patience 500",
            "softmax --temperature 1.15 --hot-temperature 1.8"
        })
            Run(2, [.. input, .. options.Split(' ')]);
        foreach (string temperature in new[] { "0", "1.14", "1.15", "NaN", "Infinity" })
            Run(2, [.. input, "adaptive", "--temperature", "1.15", "--hot-temperature", temperature, "--patience", "500"]);
        foreach (string patience in new[] { "-1", "0", "0.5", "2147483648" })
            Run(2, [.. input, "adaptive", "--temperature", "1.15", "--hot-temperature", "1.8", "--patience", patience]);
    }

    public static void Main(string[] args)
    {
        CultureInfo.CurrentCulture = CultureInfo.InvariantCulture;
        Check(args.Length == 1 && !Path.Exists(args[0]), "Укажите новый каталог для проверки.");
        Environment.CurrentDirectory = Directory.CreateDirectory(args[0]).FullName;
        VerifyExplorationParity();
        VerifyGradientParity();
        VerifyAdamParity();
        VerifyReplayStorage();
        VerifyBatchPlan();
        float[] q = [-4, 2, -1, 1], flat = [3, 3, 3, 3], tiny = [0, 1e-9f, -2e-9f, 4e-9f];
        string checkpoint = Fixture("network.gz", q);
        string[] common = ["--family", "-1", "--seed", "17", "--policy-seed", BaseSeed.ToString()];

        void Verify(string file, float[] values, int n, string policy, double? arg = null)
        {
            string[] extra = arg.HasValue ? [policy == "epsilon" ? "--epsilon" : "--temperature", arg.ToString()] : [];
            // На равномерной политике старты 4, 100, 73 и 54 дают захваты на 1, 128/501, 129 и 500-м ходу.
            int[] starts = [4, 100, 73, 54, -3];
            var rows = Run(0, [.. common, "--checkpoint", file, "--steps", n.ToString(), "--starts", string.Join(',', starts),
                "--policy", policy, .. extra]);
            Check(rows.Count == starts.Length, "Неверное число стартов.");
            string sha = Hash(File.ReadAllBytes(file));
            for (int i = 0; i < starts.Length; i++)
                Compare(rows[i], starts[i], n, policy, arg, values, sha);
        }

        foreach (int n in new[] { 1, 127, 128, 129, 499, 500, 501, 4999, 5000, 5001, 20000 })
            Verify(checkpoint, q, n, "uniform");
        Verify(checkpoint, q, 1001, "greedy");
        foreach (double e in new[] { 0, 0.37, 1 }) Verify(checkpoint, q, 501, "epsilon", e);
        Verify(checkpoint, q, 501, "softmax", 1.7);
        Verify(checkpoint, q, 501, "normalized", 0.7);
        Verify(Fixture("flat.gz", flat), flat, 501, "normalized", 0.03);
        Verify(Fixture("tiny.gz", tiny), tiny, 501, "normalized", 0.5);

        string[] input = [.. common, "--checkpoint", checkpoint, "--steps", "64"];
        string[] valid = [.. input, "--start", "1", "--policy", "greedy"];
        var single = Run(0, valid);
        Check(single.Count == 1, "Ожидался один старт.");
        Compare(single[0], 1, 64, "greedy", null, q, Hash(File.ReadAllBytes(checkpoint)));
        var traces = new HashSet<string>();
        foreach (int family in new[] { 0, 1, 2 })
        {
            // Короткое прямолинейное движение может вообще не встретить изменённую стену.
            var row = Run(0, "--family", family.ToString(), "--seed", "17", "--policy-seed", BaseSeed.ToString(),
                "--checkpoint", checkpoint, "--steps", "501", "--start", "1", "--policy", "uniform")[0];
            Check((int)row["family"] == family && traces.Add((string)row["traceSha256"]),
                $"Карта семейства {family} совпала с другой картой.");
        }
        foreach (string options in new[] { "other", "uniform --epsilon 0", "greedy --temperature 1",
            "epsilon", "epsilon --epsilon NaN", "epsilon --epsilon -0.01", "epsilon --epsilon 1.01",
            "normalized", "normalized --temperature 0", "softmax --temperature Infinity",
            "softmax --temperature -1", "greedy --start 2", "greedy --starts 2", "greedy --unknown 1" })
            Run(2, [.. input, "--start", "1", "--policy", .. options.Split(' ')]);
        Run(2, [.. input, "--policy", "greedy"]);
        Run(2, [.. input, "--policy", "greedy", "--starts", "1,1"]);
        foreach (var (flag, value) in new[] { ("--steps", "0"), ("--steps", "2000001"), ("--family", "-2"),
            ("--family", "3"), ("--policy-seed", "2147483648"), ("--start", "a") })
        {
            var bad = valid.ToArray();
            bad[Array.IndexOf(bad, flag) + 1] = value;
            Run(2, bad);
        }
        valid[Array.IndexOf(valid, "--checkpoint") + 1] = Fixture("terminal.gz", q, terminal: true);
        Run(1, valid);
        using (var broken = new FileStream("broken.gz", FileMode.CreateNew))
            broken.Write(File.ReadAllBytes(checkpoint).AsSpan(0, 12));
        valid[Array.IndexOf(valid, "--checkpoint") + 1] = "broken.gz";
        Run(1, valid);
        VerifyAdaptive(common, checkpoint, q, flat);
        VerifySampling(common, checkpoint);
        VerifyReplayDraws(common, checkpoint);
        VerifyTargetCount(common, checkpoint, q);
        VerifyInputEncoding(common);
        VerifyMaps(checkpoint);
        VerifyRecovery(common, checkpoint, q);
        VerifyYoked(q, flat);
        Check(!Directory.EnumerateFileSystemEntries(".", "*.tmp").Any(), "После отказа остались временные файлы.");
        Console.WriteLine($"BlameTransfer — успешно проверено сценариев: {runs}.");
    }
}
