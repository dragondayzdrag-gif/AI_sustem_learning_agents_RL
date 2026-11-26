using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Threading;
using System.Threading.Tasks;

namespace TanksAI.Core
{
    public sealed class SessionSnapshot
    {
        public string RunId, Status, Error;
        public long Steps, BudgetEnd, Episodes, Updates;
        public double StepsPerSecond;
        public float Loss, Epsilon, EvaluationReturn;
        public int ReplayCount;
        public WorldSnapshot World;
    }
    public sealed class TrainingSession
    {
        private const int MetricInterval = 1000;
        private volatile bool stop, paused, saveRequested, evaluateRequested, watchPolicy;
        private readonly object snapshotLock = new object();
        private SessionSnapshot snapshot = new SessionSnapshot { Status = "starting" };
        private Task task;
        public bool IsRunning { get { return task != null && !task.IsCompleted; } }
        public Task Completion { get { return task ?? Task.CompletedTask; } }
        public SessionSnapshot Snapshot { get { lock (snapshotLock) return snapshot; } }
        public bool Paused { get { return paused; } }
        public bool Watching { get { return watchPolicy; } }
        public void Stop() { stop = true; }
        public void Pause(bool value) { paused = value; if (!value) watchPolicy = false; }
        public void Watch(bool value) { watchPolicy = value; if (value) paused = true; }
        public void Save() { saveRequested = true; }
        public void Evaluate() { evaluateRequested = true; }
        public void Start(string dbPath, string experimentId, string checkpointId = null, int? seed = null, long additionalSteps = 0, string codeVersion = "development")
        {
            if (IsRunning) throw new InvalidOperationException("Обучение уже запущено.");
            if (additionalSteps < 0 || additionalSteps > 1000000000) throw new ArgumentOutOfRangeException(nameof(additionalSteps));
            stop = paused = saveRequested = evaluateRequested = watchPolicy = false;
            lock (snapshotLock) snapshot = new SessionSnapshot { Status = "starting" };
            task = Task.Run(() => Run(dbPath, experimentId, checkpointId, seed, additionalSteps, codeVersion));
        }
        private void Run(string path, string experiment, string checkpoint, int? seed, long additionalSteps, string codeVersion)
        {
            string runId = null; TrainingEngine engine = null; ExperimentRepository repo = null;
            var episodes = new List<EpisodeRecord>(); var clock = Stopwatch.StartNew();
            double lastFlushTime = 0, lastPublish = 0, lastRateTime = 0, rate = 0; long lastRateStep = 0, lastSaveStep = -1; float evalReturn = 0;
            string status = "running"; long budgetEnd = 0; bool wasPaused = false;
            TankEnvironment preview = null; QNetwork previewNetwork = null; float[] previewState = null; RandomSource previewRng = null; WorldSnapshot previewWorld = null;
            Action publish = () =>
            {
                lock (snapshotLock) snapshot = new SessionSnapshot { RunId = runId, Status = status, Steps = engine?.Steps ?? 0, BudgetEnd = budgetEnd, Episodes = engine?.Episodes ?? 0, Updates = engine?.Online.Updates ?? 0, StepsPerSecond = rate, Loss = engine?.LastLoss ?? 0, Epsilon = engine?.Epsilon ?? 0, ReplayCount = engine?.Replay.Count ?? 0, EvaluationReturn = evalReturn, World = watchPolicy && previewWorld != null ? previewWorld : engine?.Snapshot() };
            };
            try
            {
                repo = new ExperimentRepository(path); var settings = repo.LoadExperiment(experiment); string parent = null;
                if (checkpoint != null)
                {
                    parent = repo.CheckpointRun(checkpoint);
                    if (repo.RunExperiment(parent) != experiment) throw new ArgumentException("Checkpoint принадлежит другому эксперименту.");
                    engine = repo.LoadCheckpoint(checkpoint);
                    if (seed.HasValue && seed.Value != engine.Settings.Seed) throw new ArgumentException("При восстановлении seed берётся из checkpoint.");
                }
                else { if (seed.HasValue) settings.Seed = seed.Value; engine = new TrainingEngine(settings); }
                budgetEnd = additionalSteps > 0 ? engine.Steps + additionalSteps : engine.Settings.TotalSteps;
                if (budgetEnd <= engine.Steps) throw new ArgumentException("Этот checkpoint достиг бюджета. Укажите дополнительные шаги.");
                runId = repo.StartRun(experiment, engine.Settings.Seed, codeVersion, parent, checkpoint);
                repo.Event(runId, "budget", "End step: " + budgetEnd);
                engine.EpisodeCompleted += e => episodes.Add(e); lastRateStep = engine.Steps; lastSaveStep = engine.Steps;
                // A step-zero checkpoint makes a run recoverable even before its first periodic save.
                repo.SaveCheckpoint(runId, engine); publish();
                long nextMetricStep = engine.Steps - engine.Steps % MetricInterval + MetricInterval;
                while (!stop && engine.Steps < budgetEnd)
                {
                    double now = clock.Elapsed.TotalSeconds;
                    if (paused != wasPaused) { repo.Event(runId, paused ? "paused" : "resumed", "UI"); wasPaused = paused; }
                    status = paused ? "paused" : "running";
                    if (!paused) { engine.Step(); preview = null; previewWorld = null; }
                    else if (watchPolicy)
                    {
                        if (preview == null)
                        {
                            previewRng = new RandomSource(engine.Settings.EvaluationSeed); preview = new TankEnvironment(engine.Settings, engine.Settings.EvaluationSeed);
                            previewNetwork = new QNetwork(engine.Settings, previewRng); previewNetwork.CopyWeightsFrom(engine.Online); previewNetwork.ResetNoise(previewRng, false); previewState = new float[engine.Settings.ObservationSize];
                        }
                        preview.Observe(previewState); var outcome = preview.Step(QNetwork.ArgMax(previewNetwork.Forward(previewState))); previewWorld = preview.Snapshot(); if (outcome.Done) preview.Reset(); Thread.Sleep(33);
                    }
                    else Thread.Sleep(10);
                    if (evaluateRequested || (!paused && engine.EvaluationDue))
                    {
                        evaluateRequested = false; status = "evaluating"; publish(); var evaluation = engine.Evaluate(() => stop);
                        if (evaluation.Count > 0) { evalReturn = 0; foreach (var e in evaluation) evalReturn += e.Return; evalReturn /= evaluation.Count; }
                    }
                    bool saveCheckpoint = saveRequested || engine.Steps - lastSaveStep >= engine.Settings.CheckpointInterval;
                    if (saveCheckpoint) { saveRequested = false; status = "checkpoint"; publish(); }
                    if (now - lastRateTime >= 1)
                    { rate = (engine.Steps - lastRateStep) / (now - lastRateTime); lastRateTime = now; lastRateStep = engine.Steps; }
                    if (saveCheckpoint || engine.Steps >= nextMetricStep || now - lastFlushTime >= 2 || episodes.Count >= 128)
                    { repo.Flush(runId, engine, episodes, rate, paused ? "paused" : "running"); lastFlushTime = now; }
                    if (engine.Steps >= nextMetricStep) nextMetricStep += MetricInterval;
                    if (saveCheckpoint) { repo.SaveCheckpoint(runId, engine); lastSaveStep = engine.Steps; }
                    if (now - lastPublish >= 0.1) { publish(); lastPublish = now; }
                }
                if (!stop && engine.LastEvaluationStep != engine.Steps)
                {
                    status = "evaluating"; publish(); var evaluation = engine.Evaluate(() => stop);
                    if (evaluation.Count > 0) { evalReturn = 0; foreach (var e in evaluation) evalReturn += e.Return; evalReturn /= evaluation.Count; }
                }
                status = stop ? "stopped" : "completed";
                repo.Flush(runId, engine, episodes, rate, status); repo.SaveCheckpoint(runId, engine); repo.Finish(runId, status, engine.Steps); publish();
            }
            catch (Exception error)
            {
                if (runId != null && repo != null)
                {
                    try { if (engine != null) repo.Flush(runId, engine, episodes, rate, "failed"); repo.Finish(runId, "failed", engine?.Steps ?? 0, error.ToString()); }
                    catch (Exception storageError) { error = new AggregateException(error, storageError); }
                }
                lock (snapshotLock) snapshot = new SessionSnapshot { RunId = runId, Status = "failed", Error = error.ToString(), Steps = engine?.Steps ?? 0, BudgetEnd = budgetEnd };
            }
            finally { repo?.Dispose(); }
        }
    }
}
