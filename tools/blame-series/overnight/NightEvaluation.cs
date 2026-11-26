using System;
using System.Collections.Generic;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Reflection;
using System.Security.Cryptography;
using System.Text.Json;
using System.Threading;
using TanksAI.Core;

// Работает только с зафиксированным игровым Core. Учитель и обучение не вызываются.
internal static class NightEvaluation
{
    private const int MinimumPeriodLength = 256;
    private const int ExitWindow = 128;
    private static readonly FieldInfo SettingsField = typeof(CheckpointPlayback).GetField("settings", BindingFlags.Instance | BindingFlags.NonPublic)
        ?? throw new MissingFieldException("CheckpointPlayback.settings");
    private static readonly MethodInfo StartMethod = typeof(CheckpointPlayback).GetMethod("Start", BindingFlags.Instance | BindingFlags.NonPublic)
        ?? throw new MissingMethodException("CheckpointPlayback.Start");
    private static readonly JsonSerializerOptions JsonOptions = new JsonSerializerOptions { WriteIndented = true, PropertyNameCaseInsensitive = true };

    private sealed class SuiteCase
    {
        public string name { get; set; }
        public int family { get; set; }
        public int mapSeed { get; set; }
        public int[] starts { get; set; }
        public int horizon { get; set; }
    }

    private sealed class Period
    {
        public int start { get; set; }
        public int end { get; set; }
        public int period { get; set; }
        public int distinctPositions { get; set; }
        public string endReason { get; set; }
        public int observedAfterExit { get; set; }
        public int? firstCaptureAfterExit { get; set; }
    }

    private sealed class PeriodTracker
    {
        private readonly float[] x, y;
        private readonly int[] streak = new int[17];
        private int active, activeStart, activeDistinct;
        public readonly List<Period> periods = new List<Period>();
        public PeriodTracker(float[] x, float[] y) { this.x = x; this.y = y; }
        public void Add(int step)
        {
            int best = 0;
            for (int p = 1; p <= 16; p++)
            {
                streak[p] = step > p && x[step] == x[step - p] && y[step] == y[step - p] ? streak[p] + 1 : 0;
                if (best == 0 && streak[p] + p >= MinimumPeriodLength) best = p;
            }
            if (active != 0 && best != active)
            {
                bool stillValid = streak[active] + active >= MinimumPeriodLength;
                periods.Add(new Period { start = activeStart, end = step - 1, period = active,
                    distinctPositions = activeDistinct, endReason = stillValid ? "minimum-period-changed" : "pattern-ended" });
                active = 0;
            }
            if (best != 0 && active == 0)
            {
                active = best;
                activeStart = step - streak[best] - best + 1;
                var distinct = new HashSet<(float, float)>();
                for (int j = step - best + 1; j <= step; j++) distinct.Add((x[j], y[j]));
                activeDistinct = distinct.Count;
            }
        }
        public void Finish(int horizon)
        {
            if (active != 0) periods.Add(new Period { start = activeStart, end = horizon, period = active,
                distinctPositions = activeDistinct, endReason = "horizon" });
        }
    }

    private static (int exits, int withCapture, int uniqueSteps, int truncated) AnalyzeExits(List<Period> periods, int[] score, int horizon)
    {
        var uniqueCaptureStepsAfterExit = new HashSet<int>();
        int exits = 0, exitsWithCapture = 0, truncatedExitWindows = 0;
        foreach (var period in periods.Where(p => p.endReason == "pattern-ended"))
        {
            exits++;
            period.observedAfterExit = Math.Min(ExitWindow, horizon - period.end);
            if (period.observedAfterExit < ExitWindow) truncatedExitWindows++;
            for (int step = period.end + 1; step <= period.end + period.observedAfterExit; step++)
                if (score[step] > score[step - 1])
                {
                    if (!period.firstCaptureAfterExit.HasValue) period.firstCaptureAfterExit = step - period.end;
                    uniqueCaptureStepsAfterExit.Add(step);
                }
            if (period.firstCaptureAfterExit.HasValue) exitsWithCapture++;
        }
        return (exits, exitsWithCapture, uniqueCaptureStepsAfterExit.Count, truncatedExitWindows);
    }

    public static int Run(string[] args)
    {
        try
        {
            if (args.Length != 3 && args.Length != 4)
                throw new ArgumentException("Expected eval <checkpoint.gz> <suite.json> <output.json> or pack <checkpoint.gz> <output-player.db>.");
            if (args[0] == "eval" && args.Length == 4) Evaluate(args[1], args[2], args[3]);
            else if (args[0] == "pack" && args.Length == 3) Pack(args[1], args[2]);
            else throw new ArgumentException("Unknown operation or argument count.");
            return 0;
        }
        catch (Exception error)
        {
            Console.Error.WriteLine(error);
            return 1;
        }
    }

    // Ночные checkpoint создаются под .NET 8. Штатный загрузчик БД в таком случае включает RoundLidar.
    private static CheckpointPlayback Playback(byte[] checkpoint) => TrainingEngine.RestorePlayback(checkpoint, true, CancellationToken.None);
    private static ExperimentSettings Settings(CheckpointPlayback playback) => (ExperimentSettings)SettingsField.GetValue(playback);
    private static void Start(CheckpointPlayback playback, int seed) => StartMethod.Invoke(playback, new object[] { seed });
    private static string Hash(byte[] data) => Convert.ToHexString(SHA256.HashData(data)).ToLowerInvariant();

    private static void Evaluate(string checkpointPath, string suitePath, string outputPath)
    {
        byte[] payload = File.ReadAllBytes(checkpointPath);
        var suite = JsonSerializer.Deserialize<SuiteCase[]>(File.ReadAllText(suitePath), JsonOptions)
            ?? throw new InvalidDataException("The suite is null.");
        if (suite.Length == 0) throw new InvalidDataException("The suite is empty.");
        string checkpointHash = Hash(payload);
        string suiteName = Path.GetFileName(suitePath);
        bool saveTrace = string.Equals(suiteName, "holdout.json", StringComparison.OrdinalIgnoreCase) ||
                         string.Equals(suiteName, "known-start.json", StringComparison.OrdinalIgnoreCase);
        string output = Path.GetFullPath(outputPath);
        string directory = Path.GetDirectoryName(output) ?? throw new IOException("Output directory is missing.");
        if (!Directory.Exists(directory)) throw new DirectoryNotFoundException(directory);
        var results = new List<object>();
        foreach (var item in suite)
        {
            if (item == null || string.IsNullOrWhiteSpace(item.name) || item.family < -1 || item.family >= BlameArena.FamilyCount ||
                item.starts == null || item.starts.Length == 0 || item.starts.Distinct().Count() != item.starts.Length ||
                item.horizon < 1 || item.horizon > 2000000)
                throw new InvalidDataException("Invalid suite entry, duplicate start, family, or horizon.");
            // Каждая карта восстанавливается из одного и того же checkpoint, чтобы не перенести стены предыдущей.
            var playback = Playback(payload);
            var settings = Settings(playback);
            if (settings.EndOnCapture) throw new InvalidDataException("Continuous playback requires EndOnCapture=false.");
            if (item.family >= 0) new BlameArena(settings, item.family, item.mapSeed).Apply(settings);
            foreach (int seed in item.starts)
            {
                Start(playback, seed);
                string tracePath = saveTrace ? output + ".case-" + results.Count.ToString("D4") +
                    ".f" + item.family + ".m" + item.mapSeed + ".s" + seed + ".trace.bin.gz" : null;
                results.Add(Simulate(playback, item, seed, checkpointHash, tracePath));
            }
        }
        byte[] outputBytes = System.Text.Encoding.UTF8.GetBytes(JsonSerializer.Serialize(results, JsonOptions) + "\n");
        PublishBytes(output, outputBytes);
        Console.WriteLine($"EVAL_PASS cases={results.Count} checkpoint_sha256={checkpointHash} output={output} raw_traces={saveTrace}");
    }

    // В распакованной траектории каждая запись — little-endian 24 байта:
    // int32 step, float32 x, float32 y, int32 direction, int32 action, int32 score.
    // SHA-256 относится именно к распакованным байтам; initial state не включён.
    private static object Simulate(CheckpointPlayback playback, SuiteCase item, int seed, string checkpointHash, string tracePath)
    {
        int horizon = item.horizon, previousScore = 0;
        var x = new float[horizon + 1];
        var y = new float[horizon + 1];
        var score = new int[horizon + 1];
        var initial = playback.Snapshot();
        x[0] = initial.Tank.X; y[0] = initial.Tank.Y;
        if (initial.Score != 0 || playback.Steps != 0) throw new InvalidDataException("Expected a fresh initial state.");
        var captures = new List<int>();
        var tracker = new PeriodTracker(x, y);
        using var trace = new MemoryStream();
        using var binary = new BinaryWriter(trace);
        for (int step = 1; step <= horizon; step++)
        {
            playback.AdvanceDemonstration();
            if (playback.Steps != step || playback.Done) throw new InvalidDataException("Unexpected reset or termination during continuous playback.");
            var snapshot = playback.Snapshot();
            x[step] = snapshot.Tank.X; y[step] = snapshot.Tank.Y; score[step] = snapshot.Score;
            if (score[step] < previousScore) throw new InvalidDataException("Score decreased during a continuous run.");
            for (int n = previousScore; n < score[step]; n++) captures.Add(step);
            previousScore = score[step];
            binary.Write(step); binary.Write(x[step]); binary.Write(y[step]);
            binary.Write(snapshot.Direction); binary.Write(playback.LastAction ?? -1); binary.Write(score[step]);

            tracker.Add(step);
        }
        tracker.Finish(horizon);
        var periods = tracker.periods;
        var exitCounts = AnalyzeExits(periods, score, horizon);
        int stationaryTail = 0;
        while (stationaryTail < horizon && x[horizon - stationaryTail] == x[horizon - stationaryTail - 1] && y[horizon - stationaryTail] == y[horizon - stationaryTail - 1]) stationaryTail++;
        var tailPeriod = periods.LastOrDefault(p => p.endReason == "horizon");
        int tailWindow = Math.Min(5000, horizon / 4);
        binary.Flush();
        byte[] traceBytes = trace.ToArray();
        string traceHash = Hash(traceBytes);
        if (tracePath != null) PublishTrace(tracePath, traceBytes, traceHash);
        return new
        {
            name = item.name, family = item.family, mapSeed = item.mapSeed, start = seed, horizon,
            checkpointSha256 = checkpointHash, checkpointStep = playback.CheckpointStep,
            captures = score[horizon], captureSteps = captures, after128 = captures.Count(s => s > 128),
            tailWindow, tailCaptures = captures.Count(s => s > horizon - tailWindow),
            stationaryTail, stationaryTailAtLeast256 = stationaryTail >= MinimumPeriodLength,
            tailPeriod = tailPeriod?.period, tailDistinctPositions = tailPeriod?.distinctPositions,
            exits = exitCounts.exits, exitsWithCapture = exitCounts.withCapture, uniqueCaptureStepsAfterExit = exitCounts.uniqueSteps,
            truncatedExitWindows = exitCounts.truncated, periods, traceSha256 = traceHash,
            traceFile = tracePath == null ? null : Path.GetFileName(tracePath), traceRecordBytes = 24,
            traceLayout = "le:int32 step,float32 x,float32 y,int32 direction,int32 action,int32 score"
        };
    }

    private static void PublishBytes(string path, byte[] content)
    {
        if (File.Exists(path))
        {
            if (!File.ReadAllBytes(path).SequenceEqual(content)) throw new IOException("Existing output differs: " + path);
            return;
        }
        string temporary = path + ".tmp-" + Guid.NewGuid().ToString("N");
        try
        {
            using (var f = new FileStream(temporary, FileMode.CreateNew, FileAccess.Write, FileShare.None)) f.Write(content, 0, content.Length);
            try { File.Move(temporary, path); }
            catch (IOException) when (File.Exists(path) && File.ReadAllBytes(path).SequenceEqual(content)) { }
        }
        finally { if (File.Exists(temporary)) File.Delete(temporary); }
    }

    private static string HashInflated(string path)
    {
        using var file = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read);
        using var gzip = new GZipStream(file, CompressionMode.Decompress);
        using var hash = SHA256.Create();
        return Convert.ToHexString(hash.ComputeHash(gzip)).ToLowerInvariant();
    }

    private static void PublishTrace(string path, byte[] raw, string expectedHash)
    {
        if (File.Exists(path))
        {
            if (HashInflated(path) != expectedHash) throw new IOException("Existing trace differs: " + path);
            return;
        }
        string temporary = path + ".tmp-" + Guid.NewGuid().ToString("N");
        try
        {
            using (var f = new FileStream(temporary, FileMode.CreateNew, FileAccess.Write, FileShare.None))
            using (var gzip = new GZipStream(f, CompressionLevel.Optimal)) gzip.Write(raw, 0, raw.Length);
            if (HashInflated(temporary) != expectedHash) throw new InvalidDataException("Written trace hash differs.");
            try { File.Move(temporary, path); }
            catch (IOException) when (File.Exists(path) && HashInflated(path) == expectedHash) { }
        }
        finally { if (File.Exists(temporary)) File.Delete(temporary); }
    }

    private static void Pack(string checkpointPath, string outputPath)
    {
        byte[] payload = File.ReadAllBytes(checkpointPath);
        var engine = TrainingEngine.Restore(payload);
        if (engine.Settings.EvaluationSeed != 23017) throw new InvalidDataException("Checkpoint EvaluationSeed must be 23017; payload is not rewritten.");
        if (engine.Settings.EndOnCapture) throw new InvalidDataException("Continuous playback requires EndOnCapture=false.");
        string output = Path.GetFullPath(outputPath);
        if (File.Exists(output)) throw new IOException("Output database already exists.");
        string directory = Path.GetDirectoryName(output) ?? throw new IOException("Output directory is missing.");
        if (!Directory.Exists(directory)) throw new DirectoryNotFoundException(directory);
        string temporary = Path.Combine(directory, ".night-pack-" + Guid.NewGuid().ToString("N") + ".db");
        string runId, checkpointId;
        try
        {
            using (var reservation = new FileStream(temporary, FileMode.CreateNew, FileAccess.Write, FileShare.None)) { }
            using (var repo = new ExperimentRepository(temporary))
            {
                string experimentId = repo.CreateExperiment(engine.Settings);
                runId = repo.StartRun(experimentId, engine.Settings.Seed, "overnight-ae45325");
                checkpointId = repo.StoreCheckpoint(runId, engine.Steps, payload);
                repo.Event(runId, "source", "Original checkpoint SHA-256 " + Hash(payload));
                repo.Finish(runId, "completed", engine.Steps);
                var original = Playback(payload);
                var loaded = repo.LoadCheckpointPlayback(checkpointId);
                for (int step = 1; step <= 128; step++)
                {
                    original.AdvanceDemonstration(); loaded.AdvanceDemonstration();
                    var a = original.Snapshot(); var b = loaded.Snapshot();
                    if (original.LastAction != loaded.LastAction || a.Tank.X != b.Tank.X || a.Tank.Y != b.Tank.Y || a.Score != b.Score)
                        throw new InvalidDataException("Packed playback differs from the input checkpoint at step " + step);
                }
                if (!string.Equals(Convert.ToString(repo.Database.Scalar("PRAGMA integrity_check")), "ok", StringComparison.OrdinalIgnoreCase))
                    throw new InvalidDataException("Packed database failed integrity_check.");
                repo.Database.Execute("PRAGMA wal_checkpoint(TRUNCATE)");
            }
            File.Move(temporary, output);
        }
        finally
        {
            if (File.Exists(temporary)) File.Delete(temporary);
            if (File.Exists(temporary + "-wal")) File.Delete(temporary + "-wal");
            if (File.Exists(temporary + "-shm")) File.Delete(temporary + "-shm");
        }
        Console.WriteLine(JsonSerializer.Serialize(new { status = "PACK_PASS", runId, checkpointId, checkpointSha256 = Hash(payload),
            checkpointStep = engine.Steps, evaluationSeed = engine.Settings.EvaluationSeed, verifiedPlaybackSteps = 128, database = output }, JsonOptions));
    }
}
