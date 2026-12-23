using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Numerics;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text.Json;
using TanksAI.Core;

internal interface ITrial
{
    void Batch();
    float[][] Snapshot();
    void Adam();
}

internal static class Probe
{
    private const int DataSeed = 5731, WeightSeed = 9137;
    private static readonly int[][] Shapes = [[64, 64], [40, 64], [160], [104]];
    // Первый бит включает SIMD в Backward, второй пропускает градиент наблюдения.
    private static readonly string[] Modes = ["00", "01", "10", "11"];

    private static void Compare(float[][] reference, float[][] actual, string label)
    {
        if (reference.Length != actual.Length) throw new InvalidDataException(label);
        for (int i = 0; i < reference.Length; i++)
        {
            if (actual[i].Any(x => !float.IsFinite(x)) ||
                !MemoryMarshal.AsBytes(reference[i].AsSpan()).SequenceEqual(MemoryMarshal.AsBytes(actual[i].AsSpan())))
                throw new InvalidDataException($"{label}, блок {i / 4}, массив {i % 4}.");
        }
    }

    private static object Digests(float[][] snapshot)
    {
        string Hash(int column)
        {
            using var hash = IncrementalHash.CreateHash(HashAlgorithmName.SHA256);
            for (int i = column; i < snapshot.Length; i += 4)
                hash.AppendData(MemoryMarshal.AsBytes(snapshot[i].AsSpan()));
            return Convert.ToHexString(hash.GetHashAndReset());
        }
        return new { gradients = Hash(0), weights = Hash(1), firstMoment = Hash(2), secondMoment = Hash(3) };
    }

    private static object Check(int[] hidden, ITrial[] trials)
    {
        int count = 0, inputs = 38;
        foreach (int outputs in hidden)
        {
            count += (inputs + 1) * outputs;
            inputs = outputs;
        }
        count += (inputs + 1) * 5; // Четыре выхода advantage и один value.
        float[][] before = null, after = null;
        for (int m = 0; m < trials.Length; m++)
        {
            var trial = trials[m];
            trial.Batch();
            var first = trial.Snapshot();
            trial.Adam();
            var second = trial.Snapshot();
            if (m == 0)
            {
                before = first;
                after = second;
                if (before.Sum(a => a.Length) != count * 4 ||
                    !before.Where((_, i) => i % 4 == 0).Any(block => block.Any(x => x != 0)) ||
                    !Enumerable.Range(0, before.Length / 4).Any(k =>
                        !before[4 * k + 1].AsSpan().SequenceEqual(after[4 * k + 1]) &&
                        after[4 * k + 2].Any(x => x != 0) && after[4 * k + 3].Any(x => x != 0)))
                    throw new InvalidDataException("Пустой градиент, неверное число параметров или нет обновления Adam.");
            }
            string label = $"{string.Join("×", hidden)}, режим {Modes[m]}";
            Compare(before, first, label + " до Adam");
            Compare(after, second, label + " после Adam");
        }
        return new { hidden, parameters = count, beforeAdam = Digests(before), afterAdam = Digests(after) };
    }

    private static double Median(IEnumerable<double> observations)
    {
        var sorted = observations.Order().ToArray();
        return (sorted[(sorted.Length - 1) / 2] + sorted[sorted.Length / 2]) / 2;
    }

    private static object Summary(int[] hidden, double[][] rows)
    {
        var medianUs = new Dictionary<string, double>();
        var pairedRatios = new Dictionary<string, double>();
        for (int m = 0; m < Modes.Length; m++)
        {
            medianUs[Modes[m]] = Median(rows.Select(r => r[m]));
            for (int baseline = 0; baseline < m; baseline++)
                pairedRatios[$"{Modes[m]}/{Modes[baseline]}"] = Median(rows.Select(r => r[m] / r[baseline]));
        }
        return new { hidden, batchUs = rows, medianUs, pairedRatios };
    }

    private static object Measure(ITrial[][] sets)
    {
        // Каждая последовательная пара разных режимов встречается один раз за четыре строки.
        int[][] orders = [[0, 1, 3, 2], [1, 2, 0, 3], [2, 3, 1, 0], [3, 0, 2, 1]];
        const int rounds = 8, warmupBatches = 8, batchesPerSample = 32;
        var times = sets.Select(_ => Enumerable.Range(0, rounds).Select(_ => new double[4]).ToArray()).ToArray();
        var budget = Stopwatch.StartNew();
        void CheckTime()
        {
            if (budget.Elapsed.TotalSeconds >= 55)
                throw new TimeoutException("Исчерпан бюджет. Неполные измерения не публикуются.");
        }

        foreach (var group in sets)
        foreach (var trial in group)
        {
            for (int i = 0; i < warmupBatches; i++) trial.Batch();
            CheckTime();
        }
        for (int row = 0; row < rounds; row++)
        for (int slot = 0; slot < sets.Length; slot++)
        {
            int shape = (row + slot) % sets.Length;
            foreach (int m in orders[row % orders.Length])
            {
                ITrial trial = sets[shape][m];
                long start = Stopwatch.GetTimestamp();
                for (int i = 0; i < batchesPerSample; i++) trial.Batch();
                long ticks = Stopwatch.GetTimestamp() - start;
                CheckTime();
                if (ticks <= 0) throw new InvalidDataException("Неверное показание таймера.");
                times[shape][row][m] = ticks * 1e6 / Stopwatch.Frequency / batchesPerSample;
            }
        }
        budget.Stop();
        return new
        {
            warmupBatches, batchesPerSample, rounds, elapsedMs = budget.Elapsed.TotalMilliseconds,
            modeOrder = orders.Select(row => row.Select(i => Modes[i]).ToArray()).ToArray(),
            shapes = Shapes.Select((shape, i) => Summary(shape, times[i])).ToArray()
        };
    }

    public static void Main(string[] args)
    {
        if (args.Length != 1 || args[0] is not ("smoke" or "measure")) throw new ArgumentException("Режим smoke или measure.");
        if (!Vector.IsHardwareAccelerated || !BitConverter.IsLittleEndian)
            throw new PlatformNotSupportedException("Нужны аппаратный SIMD и little-endian.");
        var data = new RandomSource(DataSeed);
        var inputs = Enumerable.Range(0, 32).Select(_ => Enumerable.Range(0, 38).Select(_ => data.Uniform(-1, 1)).ToArray()).ToArray();
        var actions = Enumerable.Range(0, 32).Select(i => i % 4).ToArray();
        var derivatives = Enumerable.Range(0, 32).Select(_ => data.Uniform(-1, 1)).ToArray();
        ITrial[] Create(int[] hidden)
        {
            var s = new ExperimentSettings
            {
                Sensor = SensorKind.Lidar, HiddenLayers = hidden, Activation = ActivationKind.Relu, BatchSize = 32,
                Device = TrainingDevice.CPU, Dueling = true, Shooting = false, Noisy = false
            };
            if (s.ObservationSize != 38 || s.ActionCount != 4) throw new InvalidDataException("Ожидались 38 входов и 4 действия.");
            return
            [
                new TanksAI.Core.A.Trial(s, WeightSeed, inputs, actions, derivatives),
                new TanksAI.Core.B.Trial(s, WeightSeed, inputs, actions, derivatives),
                new TanksAI.Core.C.Trial(s, WeightSeed, inputs, actions, derivatives),
                new TanksAI.Core.D.Trial(s, WeightSeed, inputs, actions, derivatives)
            ];
        }

        var checks = Shapes.Select(shape => Check(shape, Create(shape))).ToArray();
        // Свежие сети с исходными весами. В режиме smoke не вызываем даже прогрев.
        object measurement = args[0] == "measure" ? Measure(Shapes.Select(Create).ToArray()) : null;
        using var manifest = JsonDocument.Parse(File.ReadAllBytes(Path.Combine(AppContext.BaseDirectory, "manifest.json")));
        var result = new
        {
            schema = 1, mode = args[0], sources = manifest.RootElement,
            runtime = RuntimeInformation.FrameworkDescription, architecture = RuntimeInformation.ProcessArchitecture.ToString(),
            simdWidth = Vector<float>.Count, timerHz = Stopwatch.Frequency, modes = Modes,
            dataSeed = DataSeed, weightSeed = WeightSeed, batchSize = 32, inputs = 38, actions = 4,
            activation = "Relu", dueling = true, noisy = false, checks, measurement
        };
        byte[] report = JsonSerializer.SerializeToUtf8Bytes(result, new JsonSerializerOptions { WriteIndented = true });
        using var stream = new FileStream(Path.Combine(AppContext.BaseDirectory, "report.json"), FileMode.CreateNew, FileAccess.Write, FileShare.None);
        stream.Write(report);
    }
}
