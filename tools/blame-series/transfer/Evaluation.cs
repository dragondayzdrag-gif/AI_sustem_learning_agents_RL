using System;
using System.Buffers.Binary;
using System.Collections.Generic;
using System.IO;
using System.Runtime.CompilerServices;
using System.Security.Cryptography;
using System.Text.Json;
using System.Threading;
using TanksAI.Core;

internal static class Evaluation
{
    private const int WindowSize = 500, RecordBytes = 24;
    private readonly record struct Window(int fromStep, int toStep, int captures, int score,
        int stationarySteps, int maxStationaryRun);

    // Используем только данные штатного проигрывателя, в том числе правила старых форматов.
    [UnsafeAccessor(UnsafeAccessorKind.Field, Name = "settings")]
    private static extern ref ExperimentSettings Settings(CheckpointPlayback playback);
    [UnsafeAccessor(UnsafeAccessorKind.Field, Name = "arenaRules")]
    private static extern ref CheckpointArenaRules Rules(CheckpointPlayback playback);
    [UnsafeAccessor(UnsafeAccessorKind.Field, Name = "network")]
    private static extern ref QNetwork Network(CheckpointPlayback playback);

    public static void Run(EvaluationOptions options)
    {
        byte[] payload = File.ReadAllBytes(options.CheckpointPath);
        string checkpointSha256 = Convert.ToHexString(SHA256.HashData(payload)).ToLowerInvariant();
        var playback = TrainingEngine.RestorePlayback(payload, true, CancellationToken.None);
        var settings = Settings(playback);
        var rules = Rules(playback);
        string inputEncoding = TransferInputEncoding.Resolve(settings, rules.ObservationSize, rules.LegacyObservations);
        if (settings.EndOnCapture)
            throw new InvalidDataException("Для непрерывной оценки требуется EndOnCapture=false.");
        if (options.TargetCount is int targetCount)
        {
            if (rules.LegacyObservations || settings.Shooting)
                throw new InvalidDataException("Для --target-count нужен современный формат наблюдений и отключённая стрельба.");
            settings.TargetCount = targetCount;
        }
        if (options.RecordMasks && (settings.Shooting || settings.TargetCount is not (1 or 3) ||
                                    playback.EvaluationActionRepeat != 1))
            throw new InvalidDataException("Для масок нужны одна или три цели, Shooting=false и EvaluationActionRepeat=1.");
        var donors = options.YokedFrom == null ? null : EvaluationMasks.ReadDonors(options, checkpointSha256,
            playback.CheckpointStep, settings.TargetCount, inputEncoding);
        string temporary = Path.Combine(Path.GetDirectoryName(options.OutputPath), $".eval-{Guid.NewGuid():N}.tmp");
        var file = new FileStream(temporary, FileMode.CreateNew, FileAccess.Write, FileShare.None);
        try
        {
            using (file)
            using (var json = new Utf8JsonWriter(file))
            {
                json.WriteStartArray();
                foreach (var map in options.Maps)
                {
                    // Карты пакета получают независимые копии исходного профиля и общие замороженные веса.
                    var mapSettings = options.Maps.Length == 1 ? settings : settings.Copy();
                    if (map.Family >= 0)
                        new BlameArena(mapSettings, map.Family, map.Seed).Apply(mapSettings);
                    for (int i = 0; i < options.Starts.Length; i++)
                    {
                        var donor = donors?[(i + 1) % options.Starts.Length];
                        var result = Simulate(options, map, mapSettings, options.Starts[i], playback, checkpointSha256,
                                              inputEncoding, donor);
                        JsonSerializer.Serialize(json, result);
                        json.Flush();
                    }
                }
                json.WriteEndArray();
                json.Flush();
                file.Flush(true);
            }
            File.Move(temporary, options.OutputPath);
        }
        catch
        {
            // При отказе CreateNew до этого блока не доходим.
            File.Delete(temporary);
            throw;
        }
    }

    private static object Simulate(EvaluationOptions options, EvaluationMap map, ExperimentSettings mapSettings,
        int start, CheckpointPlayback playback, string checkpointSha256, string inputEncoding, EvaluationMasks.Donor donor)
    {
        var rules = Rules(playback);
        var network = Network(playback);
        var environment = new TankEnvironment(mapSettings, start, rules);
        var observation = new float[rules.ObservationSize];
        int policySeed = unchecked(options.BasePolicySeed + start);
        var random = new RandomSource(policySeed);
        int horizon = options.Steps, tailWindow = Math.Min(5000, horizon);
        int first128 = 0, tailCaptures = 0, stationarySteps = 0, stationaryTail = 0, maxStationaryRun = 0;
        int action = 0, direction = environment.Snapshot().Direction;
        bool adaptive = options.Policy is "adaptive" or "yoked", hot = false;
        var masks = options.RecordMasks ? new EvaluationMasks() : null;
        int lastCaptureStep = 0, hotSteps = 0, hotSwitches = 0, hotCaptures = 0;
        int pauseStep = 0, recoveryStep = 0;
        string prefixSha256 = null;
        var windows = new List<Window>((horizon + WindowSize - 1) / WindowSize);
        using var trace = IncrementalHash.CreateHash(HashAlgorithmName.SHA256);
        Span<byte> block = stackalloc byte[WindowSize * RecordBytes];
        for (int from = 1; from <= horizon; from += WindowSize)
        {
            int to = Math.Min(from + WindowSize - 1, horizon);
            int initialScore = environment.Score, stopped = 0, longest = 0;
            for (int step = from; step <= to; step++)
            {
                // Учитываем только завершённые ходы. Смена режима прерывает повтор действия.
                bool useHot = donor != null ? donor.IsHot(step) :
                    adaptive && environment.Steps - lastCaptureStep >= options.Patience.Value;
                if (useHot != hot || environment.Steps % playback.EvaluationActionRepeat == 0)
                    action = rules.MapAction(ChooseAction(options, network, environment, observation, random, useHot));
                if (useHot && !hot) hotSwitches++;
                hot = useHot;
                var previous = environment.Tank;
                var result = environment.StepDemonstration(action);
                if (result.Done || environment.Steps != step)
                    throw new InvalidDataException("Во время непрерывной оценки произошёл сброс или завершение эпизода.");
                masks?.Record(step, hot, result.Captures);
                if (result.Captures > 0)
                {
                    lastCaptureStep = step;
                    if (pauseStep != 0 && recoveryStep == 0) recoveryStep = step;
                }
                else if (options.RecoveryPause is int pause && pauseStep == 0 && step - lastCaptureStep >= pause)
                    pauseStep = step;
                if (hot)
                {
                    hotSteps++;
                    hotCaptures += result.Captures;
                }
                if (action < TankEnvironment.ShotAction) direction = action;
                var tank = environment.Tank;
                if (step <= 128) first128 += result.Captures;
                if (step > horizon - tailWindow) tailCaptures += result.Captures;
                if (tank.X == previous.X && tank.Y == previous.Y)
                {
                    stopped++;
                    stationaryTail++;
                    maxStationaryRun = Math.Max(maxStationaryRun, stationaryTail);
                    longest = Math.Max(longest, Math.Min(stationaryTail, step - from + 1));
                }
                else stationaryTail = 0;

                // Формат NightEvaluation, без записи начального состояния.
                var record = block.Slice((step - from) * RecordBytes, RecordBytes);
                BinaryPrimitives.WriteInt32LittleEndian(record, step);
                BinaryPrimitives.WriteSingleLittleEndian(record[4..], tank.X);
                BinaryPrimitives.WriteSingleLittleEndian(record[8..], tank.Y);
                BinaryPrimitives.WriteInt32LittleEndian(record[12..], direction);
                BinaryPrimitives.WriteInt32LittleEndian(record[16..], action);
                BinaryPrimitives.WriteInt32LittleEndian(record[20..], environment.Score);
            }
            var bytes = block[..((to - from + 1) * RecordBytes)];
            if (pauseStep >= from && pauseStep <= to)
            {
                // Снимок хеша включает ход паузы. Продолжаем ту же трассу с первого байта следующего хода.
                int length = (pauseStep - from + 1) * RecordBytes;
                trace.AppendData(bytes[..length]);
                prefixSha256 = Convert.ToHexString(trace.GetCurrentHash()).ToLowerInvariant();
                bytes = bytes[length..];
            }
            trace.AppendData(bytes);
            stationarySteps += stopped;
            windows.Add(new Window(from, to, environment.Score - initialScore, environment.Score, stopped, longest));
        }
        var summary = new
        {
            family = map.Family, mapSeed = map.Seed, start, horizon, policy = options.Policy,
            epsilon = options.Epsilon, temperature = options.Temperature,
            basePolicySeed = options.BasePolicySeed, policySeed = unchecked((uint)policySeed),
            checkpointStep = playback.CheckpointStep, checkpointSha256,
            traceSha256 = Convert.ToHexString(trace.GetHashAndReset()).ToLowerInvariant(),
            captures = environment.Score, first128, after128 = environment.Score - first128,
            tailWindow, tailCaptures, stationarySteps, maxStationaryRun, stationaryTail, windows
        };
        if (!adaptive && !options.TargetCount.HasValue && !options.RecoveryPause.HasValue && inputEncoding == null)
            return summary;
        var extended = JsonSerializer.SerializeToNode(summary).AsObject();
        if (inputEncoding != null) extended["inputEncoding"] = inputEncoding;
        if (adaptive)
        {
            extended["hotTemperature"] = options.HotTemperature.Value;
            extended["patience"] = options.Patience.Value;
            extended["hotSteps"] = hotSteps;
            extended["hotSwitches"] = hotSwitches;
            extended["hotCaptures"] = hotCaptures;
        }
        if (options.TargetCount.HasValue || options.RecordMasks) extended["targetCount"] = environment.Targets.Count;
        if (options.RecoveryPause is int recoveryPause)
        {
            extended["recoveryPause"] = recoveryPause;
            extended["pauseStep"] = pauseStep;
            extended["prefixSha256"] = prefixSha256 ?? summary.traceSha256;
            extended["recoveryStep"] = recoveryStep;
            extended["actionRepeat"] = playback.EvaluationActionRepeat;
        }
        masks?.Write(extended);
        if (donor != null)
        {
            extended["donorStart"] = donor.Start;
            extended["donorTraceSha256"] = donor.TraceSha256;
            extended["donorFileSha256"] = donor.FileSha256;
        }
        return extended;
    }

    private static int ChooseAction(EvaluationOptions options, QNetwork network, TankEnvironment environment,
        float[] observation, RandomSource random, bool hot)
    {
        if (options.Policy == "uniform" || (options.Policy == "epsilon" && random.Unit() < options.Epsilon.Value))
            return random.Next(network.ActionCount);
        environment.Observe(observation);
        var q = network.Forward(observation);
        foreach (float value in q)
            if (!float.IsFinite(value)) throw new InvalidDataException("Сеть вернула неконечную оценку действия.");
        int greedy = QNetwork.ArgMax(q);
        if (options.Policy is "greedy" or "epsilon") return greedy;

        double scale = 1, maximum = q[greedy];
        if (options.Policy is "normalized" or "adaptive" or "yoked")
        {
            double mean = 0, sumSquares = 0;
            foreach (double value in q) mean += value;
            mean /= q.Length;
            foreach (double value in q) sumSquares += (value - mean) * (value - mean);
            if (sumSquares == 0) return random.Next(q.Length);
            scale = Math.Max(Math.Sqrt(sumSquares / q.Length), 1e-8);
        }
        Span<double> weights = stackalloc double[q.Length];
        double temperature = hot ? options.HotTemperature.Value : options.Temperature.Value;
        double total = 0;
        for (int i = 0; i < q.Length; i++)
        {
            weights[i] = Math.Exp((q[i] - maximum) / scale / temperature);
            total += weights[i];
        }
        double pick = random.Unit() * total;
        for (int i = 0; i < q.Length; i++)
            if ((pick -= weights[i]) <= 0) return i;
        return greedy;
    }
}
