using System.Buffers.Binary;
using System.Reflection;
using System.Text.Json;
using TanksAI.Core;

internal static partial class TransferTests
{
    private const int RoutingSeed = 350941;
    private const string RoutingPrefix = "blame-routing-v1:";
    private static readonly Type Router = typeof(TrainingEngine).Assembly.GetType("TransferExploration", true);

    private static ExperimentSettings RoutingProfile(string mode)
    {
        var p = LidarProfile(RoutingPrefix + mode);
        p.TotalSteps = 1_000_000_000;
        p.EnvironmentCount = 4;
        p.EpisodeSteps = 1024;
        p.EvaluationActionRepeat = 1;
        p.NStep = 3;
        p.BatchSize = 32;
        p.ReplayCapacity = 1152;
        p.WarmupSteps = 1028;
        p.TrainEvery = 4;
        p.GradientSteps = 1;
        p.Policy = ActionPolicy.EpsilonGreedy;
        p.EpsilonStart = 1;
        p.EpsilonEnd = .05f;
        p.EpsilonDecaySteps = 65536;
        p.Noisy = false;
        p.Dueling = false;
        return p;
    }

    private static object NewRouter(ExperimentSettings p, long steps = 81920, string checkpoint = null,
                                    int? seed = RoutingSeed, int? draws = 32) =>
        Router.GetMethod("Resolve").Invoke(null, [p, steps, checkpoint, seed, draws]);

    private static T RoutingMethod<T>(object instance, string name) where T : Delegate =>
        Router.GetMethod(name).CreateDelegate<T>(instance);

    private static void VerifyExplorationParity()
    {
        var p = RoutingProfile("monitor");
        void Reject(Action run)
        {
            try { run(); }
            catch (TargetInvocationException e) when (e.InnerException is InvalidDataException) { return; }
            throw new InvalidOperationException("Принята недопустимая настройка перестановки.");
        }
        foreach (Action<ExperimentSettings> change in new Action<ExperimentSettings>[]
        {
            x => x.Notes = RoutingPrefix + "pause127", x => x.Notes += " ", x => x.Notes += " blame-batch-v1:32-16",
            x => x.EnvironmentCount = 3, x => x.EpisodeSteps = 1023, x => x.EndOnCapture = true,
            x => x.TargetCount = 2, x => x.Device = TrainingDevice.GPU, x => x.Noisy = true,
            x => x.Shooting = true, x => x.NStep = 1, x => x.BatchSize = 16, x => x.TrainEvery = 8,
            x => x.GradientSteps = 2, x => x.WarmupSteps = 1024, x => x.Policy = ActionPolicy.FixedRandom,
            x => x.EpsilonDecaySteps = 65535
        })
        {
            var bad = p.Copy();
            change(bad);
            Reject(() => NewRouter(bad));
        }
        Reject(() => NewRouter(p, 81919));
        Reject(() => NewRouter(p, 81921));
        Reject(() => NewRouter(p, checkpoint: "checkpoint.gz"));
        Reject(() => NewRouter(p, seed: null));
        Reject(() => NewRouter(p, draws: null));
        Reject(() => NewRouter(p, draws: 33));
        RunCommand("train", 1, "--settings", WriteProfile(p), "--steps", "4", "--sampling-seed", "1", DrawsFlag, "32");
        p.Notes = "Сравнение с " + p.Notes;
        Check(NewRouter(p) == null, "Обычное примечание принято за метку.");
        var plain = Train(p, 4, RoutingSeed, draws: 32);
        var summary = Path.Combine(Path.GetDirectoryName(plain.Checkpoint), "summary.json");
        using var old = JsonDocument.Parse(File.ReadAllBytes(summary));
        Check(!old.RootElement.TryGetProperty("explorationRouting", out _), "Изменилась сводка обычного запуска.");

        var route = Router.GetMethod("RouteBlock").CreateDelegate<Func<long, int[], byte[], (int, int)>>();
        foreach (int start in new[] { 16380, 16384, 16388, 16392, 16396, 49148, 49152 })
        foreach (int[] pauses in new int[][] { [127, 128, 127, 128], [3, 900, 2, 1023], [128, 128, 128, 128], [0, 0, 0, 0] })
        for (int pattern = 0; pattern < 16; pattern++)
        {
            var mask = Enumerable.Range(0, 4).Select(i => (byte)((pattern >> i & 1) * (4 - i))).ToArray();
            var expected = ReferencePair(start, pauses, mask);
            Check(route(start, pauses, mask) == expected, $"Нарушена очередь в блоке {start}, маска {pattern}.");
        }
        VerifyRoutingEngine();
        VerifyRoutingStream("monitor");
        VerifyRoutingStream("pause128");
    }

    // Эталон упорядочивает кандидатов по длине паузы и расстоянию от начала текущего обхода.
    private static (int donor, int receiver) ReferencePair(int start, int[] pauses, byte[] mask)
    {
        if (start < 16384 || start >= 49152) return (-1, -1);
        int Rank(int i) => (i - start / 4) & 3;
        int from = Enumerable.Range(0, 4).Where(i => pauses[i] < 128 && mask[i] != 0)
            .OrderBy(i => pauses[i]).ThenBy(Rank).FirstOrDefault(-1);
        int to = Enumerable.Range(0, 4).Where(i => pauses[i] >= 128 && mask[i] == 0)
            .OrderByDescending(i => pauses[i]).ThenBy(Rank).FirstOrDefault(-1);
        return from < 0 || to < 0 ? (-1, -1) : (from, to);
    }

    private static void VerifyRoutingEngine()
    {
        var p = RoutingProfile("monitor");
        p.EpsilonStart = .6f;
        var planner = NewRouter(p);
        var reserve = RoutingMethod<Action<long, RandomSource>>(planner, "CheckReserve");
        using var ordinary = new TrainingEngine(p);
        using var monitor = new TrainingEngine(p);
        typeof(TrainingEngine).GetField("ExplorationRouting", BindingFlags.Instance | BindingFlags.NonPublic)
            .SetValue(monitor, planner);
        var environments = (TankEnvironment[])typeof(TrainingEngine)
            .GetField("environments", BindingFlags.Instance | BindingFlags.NonPublic).GetValue(monitor);
        var pauses = (int[])Router.GetField("pauses", BindingFlags.Instance | BindingFlags.NonPublic).GetValue(planner);
        int[] previousScore = new int[4], lastCapture = new int[4];
        foreach (var engine in new[] { ordinary, monitor })
        {
            using var seed = new BinaryReader(new MemoryStream(BitConverter.GetBytes(StateOf(new RandomSource(RoutingSeed)))));
            var rng = Generator(engine);
            rng.Read(seed);
            while (engine.Steps < 1032)
            {
                long before = engine.Online.Updates;
                engine.Step();
                if (before == engine.Online.Updates)
                    for (int i = 0; i < 32; i++) rng.NextUInt();
                if (engine == monitor)
                {
                    reserve(engine.Steps, rng);
                    int i = (int)((engine.Steps - 1) % 4);
                    var env = environments[i];
                    if (env.Score != previousScore[i]) lastCapture[i] = env.Steps;
                    previousScore[i] = env.Score;
                    Check(pauses[i] == env.Steps - lastCapture[i], "Неверная локальная длина паузы.");
                }
            }
        }
        Check(ordinary.Online.Updates == 2 && ordinary.Checkpoint().AsSpan().SequenceEqual(monitor.Checkpoint()),
              "Наблюдатель изменил состояние среды, replay, генератора или сети.");

        // При нулевой ε штатный выбор не расходует монету. Недобор резерва не должен остаться незамеченным.
        p.EpsilonStart = p.EpsilonEnd = 0;
        var empty = NewRouter(p);
        var choose = RoutingMethod<Func<ExperimentSettings, long, int, float[], QNetwork, RandomSource, int>>(empty, "Action");
        var random = new RandomSource(RoutingSeed);
        var initial = StateOf(random);
        choose(p, 0, 0, new float[p.ObservationSize], ordinary.Online, random);
        Check(StateOf(random) == initial, "При нулевой ε израсходовано случайное число.");
        for (int i = 0; i < 31; i++) random.NextUInt();
        try { RoutingMethod<Action<long, RandomSource>>(empty, "CheckReserve")(1, random); }
        catch (InvalidDataException) { return; }
        throw new InvalidOperationException("Не обнаружен неполный резерв генератора.");
    }

    // Здесь только выбор команд на искусственной истории. Обучение и симуляция среды не запускаются.
    private static void VerifyRoutingStream(string mode)
    {
        var p = RoutingProfile(mode);
        bool enabled = mode == "pause128";
        if (enabled) { p.Policy = ActionPolicy.LinearRandom; p.TargetCount = 3; }
        var planner = NewRouter(p);
        var choose = RoutingMethod<Func<ExperimentSettings, long, int, float[], QNetwork, RandomSource, int>>(planner, "Action");
        var observe = RoutingMethod<Action<int, int, bool>>(planner, "Observe");
        var reserve = RoutingMethod<Action<long, RandomSource>>(planner, "CheckReserve");
        var actual = new RandomSource(RoutingSeed);
        var reference = new RandomSource(RoutingSeed);
        var net = new QNetwork(p, new RandomSource(17));
        foreach (var block in net.ParameterBlocks) Array.Clear(block.Value);
        var states = new float[4][];
        for (int i = 0; i < 4; i++)
        {
            states[i] = new float[p.ObservationSize];
            states[i][i] = 1;
            net.ParameterBlocks[0].Value[i * p.ObservationSize + i] = 1;
            net.ParameterBlocks[1].Value[i * 4 + i] = 1;
        }

        byte[] mask = new byte[81920], applied = new byte[81920], history = new byte[65536];
        int[] pauses = new int[4], periods = [256, 64, 4096, 101];
        int opportunities = 0, swaps = 0;
        for (int t = 0; t < mask.Length; t += 4)
        {
            for (int i = 0; i < 4; i++)
            {
                int k = t + i;
                float epsilon = 1f - .95f * Math.Min(k / 65536f, 1f);
                if (reference.NextUInt() / 4294967296.0 < epsilon)
                    applied[k] = mask[k] = (byte)(1 + (reference.NextUInt() >> 30));
                for (int j = 0; j < 32; j++) reference.NextUInt();
                if (t >= 16384 && t < 49152)
                    BinaryPrimitives.WriteUInt16LittleEndian(history.AsSpan((k - 16384) * 2), (ushort)pauses[i]);
            }
            var (from, to) = ReferencePair(t, pauses, mask[t..(t + 4)]);
            if (from != -1)
            {
                opportunities++;
                if (enabled)
                {
                    swaps++;
                    applied[t + to] = applied[t + from];
                    applied[t + from] = 0;
                }
            }
            for (int i = 0; i < 4; i++)
            {
                int greedy = (t / 4 + i) % 4;
                int command = choose(p, t + i, i, states[greedy], net, actual);
                int expected = applied[t + i] == 0 ? greedy : applied[t + i] - 1;
                if (command != expected) throw new InvalidOperationException($"Неверная команда на шаге {t + i}.");
                int localStep = 1 + t / 4 % 1024;
                int captures = localStep % periods[i] == 0 ? 1 : 0;
                bool done = localStep == 1024;
                observe(i, captures, done);
                pauses[i] = captures != 0 || done ? 0 : pauses[i] + 1;
                for (int j = 0; j < 32; j++) actual.NextUInt();
                reserve(t + i + 1, actual);
            }
        }
        var s = JsonSerializer.SerializeToElement(Router.GetMethod("Summary").Invoke(planner, null));
        // Независимый контроль из Python с явным округлением ε в float32 и целочисленным xorshift64*.
        Check(Hash(mask) == "9dfe59021af764eb663b92863a40a1a124b274268e3b759b91c0f17d468ddf72" &&
              Hash(history) == "e2dc8ecb875f54ca411ece92e505fcc2930765e7c23dca897ce94b3f713245e3" &&
              (!enabled || Hash(applied) == "ca8fc48cc1f9904d3ac74ae1570d537b2aac2af776c8a646ba2b92ac03494f22"),
              "Контрольные маски или паузы разошлись с независимым расчётом.");
        Check(StateOf(actual) == StateOf(reference) && opportunities > 0 &&
              s.GetProperty("mode").GetString() == mode && s.GetProperty("opportunities").GetInt32() == opportunities &&
              s.GetProperty("swaps").GetInt32() == swaps && s.GetProperty("maskSha256").GetString() == Hash(mask) &&
              s.GetProperty("appliedSha256").GetString() == Hash(applied) &&
              s.GetProperty("randomCount").GetInt32() == mask.Count(v => v > 0) &&
              s.GetProperty("windowRandomCount").GetInt32() == mask[16384..49152].Count(v => v > 0) &&
              s.GetProperty("randomByAction").EnumerateArray().Select(x => x.GetInt32())
                  .SequenceEqual(Enumerable.Range(1, 4).Select(i => mask.Count(v => v == i))) &&
              s.GetProperty("pauseHistory").GetBytesFromBase64().AsSpan().SequenceEqual(history),
              $"Изменились распределение команд, паузы или генератор для {mode}.");
        Console.WriteLine($"Разведка {mode}: совпали 81 920 назначений, 8 192 блока пауз, возможностей {opportunities}, обменов {swaps}.");
    }
}
