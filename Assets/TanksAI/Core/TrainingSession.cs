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
        public TrainingDevice Device;
        public string DeviceName;
        public long Steps, BudgetEnd, Episodes, Updates;
        public double StepsPerSecond;
        public float Loss, Epsilon, EvaluationReturn;
        public int ReplayCount;
        public WorldSnapshot World;
    }
    public sealed class TrainingSession
    {
        private const int MetricInterval = 1000;
        private enum PreviewMode { Off, Playing, Paused }
        private volatile PreviewMode previewMode;
        private volatile bool stop, paused, saveRequested, evaluateRequested;
        private readonly object snapshotLock = new object();
        private SessionSnapshot snapshot = new SessionSnapshot { Status = "starting" };
        private volatile Task task;
        public bool IsRunning { get { return task != null && !task.IsCompleted; } }
        public Task Completion { get { return task ?? Task.CompletedTask; } }
        public SessionSnapshot Snapshot { get { lock (snapshotLock) return snapshot; } }
        public bool Paused { get { return paused; } }
        public bool Watching { get { return previewMode != PreviewMode.Off; } }
        public bool PreviewPaused { get { return previewMode == PreviewMode.Paused; } }
        public void Stop() { stop = true; }
        public void Pause(bool value) { if (!value) previewMode = PreviewMode.Off; paused = value; }
        public void Watch(bool value)
        {
            if (value) paused = true;
            previewMode = value ? PreviewMode.Playing : PreviewMode.Off;
        }
        public void PausePreview(bool value)
        {
            if (Watching) previewMode = value ? PreviewMode.Paused : PreviewMode.Playing;
        }
        public void Save() { saveRequested = true; }
        public void Evaluate() { evaluateRequested = true; }
        public void Start(string dbPath, string experimentId, string checkpointId = null, int? seed = null, long additionalSteps = 0, string codeVersion = "development", TrainingDevice? device = null)
        {
            if (additionalSteps < 0 || additionalSteps > 1000000000) throw new ArgumentOutOfRangeException(nameof(additionalSteps));
            StartBackground(() => Run(dbPath, experimentId, checkpointId, seed, additionalSteps, codeVersion, null, device), device);
        }
        public void ResumeStopped(string dbPath, string experimentId, string runId, string codeVersion = "development", TrainingDevice? device = null)
        {
            if (string.IsNullOrWhiteSpace(runId)) throw new ArgumentException("Выберите запуск для продолжения.", nameof(runId));
            StartBackground(() => Run(dbPath, experimentId, null, null, 0, codeVersion, runId, device), device);
        }
        private void StartBackground(Action run, TrainingDevice? device)
        {
            if (device.HasValue && device != TrainingDevice.CPU && device != TrainingDevice.GPU) throw new ArgumentOutOfRangeException(nameof(device));
            lock (snapshotLock)
            {
                if (IsRunning) throw new InvalidOperationException("Обучение уже запущено.");
                stop = paused = saveRequested = evaluateRequested = false;
                previewMode = PreviewMode.Off;
                snapshot = new SessionSnapshot { Status = "starting", Device = device ?? TrainingDevice.CPU };
                task = Task.Run(run);
            }
        }
        private void Run(string path, string experiment, string checkpoint, int? seed, long additionalSteps, string codeVersion, string resumeRun, TrainingDevice? device)
        {
            string runId = null; TrainingEngine engine = null; ExperimentRepository repo = null;
            TrainingDevice selectedDevice = device ?? TrainingDevice.CPU; string deviceName = null;
            var episodes = new List<EpisodeRecord>(); var clock = Stopwatch.StartNew();
            double lastFlushTime = 0, lastPublish = 0, lastRateTime = 0, rate = 0; long lastRateStep = 0, lastSaveStep = -1; float evalReturn = 0;
            string status = "running"; long budgetEnd = 0; bool wasPaused = false;
            TankEnvironment preview = null; QNetwork previewNetwork = null; float[] previewState = null; RandomSource previewRng = null; WorldSnapshot previewWorld = null;
            Action publish = () =>
            {
                lock (snapshotLock) snapshot = new SessionSnapshot { RunId = runId, Status = status, Device = selectedDevice, DeviceName = deviceName, Steps = engine?.Steps ?? 0, BudgetEnd = budgetEnd, Episodes = engine?.Episodes ?? 0, Updates = engine?.Online.Updates ?? 0, StepsPerSecond = rate, Loss = engine?.LastLoss ?? 0, Epsilon = engine?.Epsilon ?? 0, ReplayCount = engine?.Replay.Count ?? 0, EvaluationReturn = evalReturn, World = Watching && previewWorld != null ? previewWorld : engine?.Snapshot() };
            };
            try
            {
                if (resumeRun != null && !System.IO.File.Exists(path))
                    throw new ResumeException("База экспериментов недоступна. Выберите существующую базу.");
                repo = new ExperimentRepository(path); var settings = repo.LoadExperiment(experiment); string parent = resumeRun;
                if (resumeRun != null)
                    engine = repo.RestoreStopped(experiment, resumeRun, out checkpoint, out budgetEnd);
                else if (checkpoint != null)
                {
                    parent = repo.CheckpointRun(checkpoint);
                    if (repo.RunExperiment(parent) != experiment) throw new ArgumentException("Checkpoint принадлежит другому эксперименту.");
                    engine = repo.LoadCheckpoint(checkpoint);
                    if (seed.HasValue && seed.Value != engine.Settings.Seed) throw new ArgumentException("При восстановлении seed берётся из checkpoint.");
                }
                else { if (seed.HasValue) settings.Seed = seed.Value; engine = new TrainingEngine(settings); }
                if (resumeRun == null) budgetEnd = additionalSteps > 0 ? engine.Steps + additionalSteps : engine.Settings.TotalSteps;
                if (budgetEnd <= engine.Steps) throw new ArgumentException("Этот checkpoint достиг бюджета. Укажите дополнительные шаги.");
                selectedDevice = device ?? engine.Settings.Device;
                engine.ActivateTrainingDevice(selectedDevice);
                deviceName = engine.DeviceName;
                runId = repo.StartTrainingRun(experiment, engine.Settings.Seed, codeVersion, parent, checkpoint, budgetEnd, resumeRun != null, selectedDevice);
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
                    else if (previewMode == PreviewMode.Playing)
                    {
                        if (preview == null)
                        {
                            previewRng = new RandomSource(engine.Settings.EvaluationSeed); preview = new TankEnvironment(engine.Settings, engine.Settings.EvaluationSeed);
                            previewNetwork = new QNetwork(engine.Settings, previewRng); previewNetwork.CopyWeightsFrom(engine.Online); previewNetwork.ResetNoise(previewRng, false); previewState = new float[engine.Settings.ObservationSize];
                        }
                        preview.Observe(previewState);
                        int action = TrainingEngine.SelectAction(engine.Settings, engine.Steps, previewState, previewNetwork, previewRng);
                        var outcome = preview.StepDemonstration(action);
                        previewWorld = preview.Snapshot();
                        if (outcome.Terminated) { publish(); preview.Reset(); }
                        Thread.Sleep(33);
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
                string message = error is GpuException || error is ResumeException ? error.Message : resumeRun == null ? error.ToString() :
                    runId == null ? "Не удалось восстановить запуск. Проверьте базу и целостность последнего сохранения." :
                    "Обучение прервано из-за ошибки. Проверьте доступ к базе и свободное место.";
                lock (snapshotLock) snapshot = new SessionSnapshot { RunId = runId, Status = "failed", Error = message, Device = selectedDevice, DeviceName = deviceName, Steps = engine?.Steps ?? 0, BudgetEnd = budgetEnd };
            }
            finally { try { engine?.Dispose(); } finally { repo?.Dispose(); } }
        }
    }
}
