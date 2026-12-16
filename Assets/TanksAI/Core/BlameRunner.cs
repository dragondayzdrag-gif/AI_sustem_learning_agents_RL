using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.Linq;
using System.Text;
using System.Threading;

namespace TanksAI.Core
{
    public static class BlameRunner
    {
        public static string BuildVersion(string appVersion) =>
            appVersion + " / " + typeof(TrainingEngine).Module.ModuleVersionId.ToString("N");

        public static string Run(string dbPath, string experimentId, BlameBudget budget, string codeVersion,
            CancellationToken cancellationToken, Action<string> progress = null)
        {
            var limits = BlameBudget.FromJson(budget.ToJson());
            var path = SqliteDatabase.WritablePath(dbPath);
            string lockPath = System.IO.Path.DirectorySeparatorChar == '\\' ? path.ToUpperInvariant() : path;
            string hash = ExperimentRepository.Hash(Encoding.UTF8.GetBytes(lockPath));
            using (var gate = new Mutex(false, "TanksAI.Blame." + hash))
            {
                bool acquired;
                try { acquired = gate.WaitOne(0); }
                catch (AbandonedMutexException) { acquired = true; }
                if (!acquired) throw new InvalidOperationException("В этой базе уже выполняется исследование.");
                try
                {
                    using (var repo = new ExperimentRepository(path))
                    using (var deadline = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken))
                    {
                        deadline.CancelAfter(TimeSpan.FromSeconds(limits.MaxSeconds));
                        return new Campaign(repo, limits, deadline.Token, progress).Execute(experimentId, codeVersion, cancellationToken);
                    }
                }
                finally { gate.ReleaseMutex(); }
            }
        }

        private sealed class Campaign
        {
            private readonly ExperimentRepository repo;
            private readonly BlameBudget budget;
            private readonly CancellationToken token;
            private readonly Action<string> progress;
            private readonly string session = Guid.NewGuid().ToString("N");
            private readonly Stopwatch timer = Stopwatch.StartNew();
            private long checkpointBytes;
            private string idea, version;
            private int calls;

            public Campaign(ExperimentRepository repo, BlameBudget budget, CancellationToken token, Action<string> progress)
            { this.repo = repo; this.budget = budget; this.token = token; this.progress = progress; }

            public string Execute(string experiment, string codeVersion, CancellationToken external)
            {
                var baseline = repo.LoadExperiment(experiment);
                baseline.TotalSteps = budget.StepsPerArm;
                version = codeVersion;
                string protocol = string.Join("/", "арены-v1", budget.SeedCount, budget.StepsPerArm, budget.EvalEpisodes, budget.EvalHorizon);
                repo.RecoverBlameSessions();
                repo.Database.Transaction(() => {
                    repo.SaveBlameBudget(experiment, budget);
                    repo.Database.Execute(@"INSERT INTO blame_sessions(id,experiment_id,started_utc,status,code_version,protocol,budget_json)
                        VALUES(?,?,?,'В работе',?,?,?)", session, experiment, ExperimentRepository.Utc, version, protocol, budget.ToJson());
                });
                string status = "Завершено", reason = "Исчерпан бюджет гипотез";
                try
                {
                    token.ThrowIfCancellationRequested();
                    CheckResources(baseline);
                    var history = repo.BlameHistory(experiment, version, protocol);
                    var discovery = LoadLiterature();
                    for (int n = 1; n <= budget.MaxHypotheses; n++)
                    {
                        token.ThrowIfCancellationRequested();
                        idea = Guid.NewGuid().ToString("N");
                        bool cli = calls < budget.MaxAgentCalls;
                        repo.Database.Execute(@"INSERT INTO blame_ideas(id,session_id,ordinal,source,prompt_version,status)
                            VALUES(?,?,?,?,?,'В работе')", idea, session, n, cli ? "Codex CLI" : "Локальная гипотеза", BlameResearchAgent.PromptVersion);
                        progress?.Invoke("Гипотеза " + n + " из " + budget.MaxHypotheses + " · подготовка программы обучения");
                        if (cli) repo.Database.Execute("UPDATE blame_sessions SET agent_calls=? WHERE id=?", ++calls, session);
                        var proposal = BlameResearchAgent.ProposeAsync(baseline, n, history, cli, token, discovery).GetAwaiter().GetResult();
                        repo.Database.Execute("UPDATE blame_ideas SET source=?,article=?,url=?,hypothesis=?,program=? WHERE id=?",
                            proposal.Origin, proposal.ArticleTitle, proposal.ArticleUrl, proposal.Hypothesis, proposal.Program, idea);
                        var observation = Compare(baseline, proposal, n);
                        history.Add(observation);
                        repo.Database.Execute(@"UPDATE blame_ideas SET status='Завершено',reason=?,quality_diff=?,paired_json=?,time_ratio=?,update_ratio=? WHERE id=?",
                            "Сопоставлены все карты и seed", observation.Difference, BlameJson.Write(observation.PairedDifferences),
                            observation.TimeRatio, observation.UpdateRatio, idea);
                        idea = null;
                    }
                }
                catch (OperationCanceledException)
                {
                    status = "Остановлено"; reason = external.IsCancellationRequested ? "Остановлено пользователем" : "Исчерпан бюджет времени";
                }
                catch (Exception e) { status = "Ошибка"; reason = e.Message; }
                repo.Database.Transaction(() => {
                    if (idea != null) repo.Database.Execute("UPDATE blame_ideas SET status=?,reason=? WHERE id=?", status, reason, idea);
                    repo.Database.Execute("UPDATE blame_sessions SET status=?,reason=?,ended_utc=?,elapsed_ms=? WHERE id=?",
                        status, reason, ExperimentRepository.Utc, timer.ElapsedMilliseconds, session);
                });
                progress?.Invoke(reason);
                return session;
            }

            private IReadOnlyList<BlamePaper> LoadLiterature()
            {
                repo.RecordBlamePapers(session, BlameResearchAgent.Catalog, "Каталог");
                if (budget.MaxPaperQueries == 0) return Array.Empty<BlamePaper>();
                progress?.Invoke("Поиск открытых аннотаций по обучению с подкреплением");
                repo.Database.Execute("UPDATE blame_sessions SET paper_queries=1 WHERE id=?", session);
                try
                {
                    var papers = BlameResearchAgent.DiscoverAsync(token).GetAwaiter().GetResult();
                    repo.RecordBlamePapers(session, papers, "Поиск");
                    repo.Database.Execute("UPDATE blame_sessions SET papers_found=?,paper_note=? WHERE id=?", papers.Count, "Поиск завершён", session);
                    return papers;
                }
                catch (Exception e) when (!token.IsCancellationRequested)
                {
                    repo.Database.Execute("UPDATE blame_sessions SET paper_note=? WHERE id=?", "Поиск недоступен: " + e.Message, session);
                    return Array.Empty<BlamePaper>();
                }
            }

            private BlameResearchObservation Compare(ExperimentSettings baseline, BlameResearchProposal proposal, int ordinal)
            {
                var candidate = proposal.Apply(baseline);
                CheckResources(candidate);
                var differences = new double[budget.SeedCount];
                long[] trainMs = new long[2], updates = new long[2];
                for (int i = 0; i < differences.Length; i++)
                {
                    int seed = 1 + (int)(((long)baseline.Seed - 1 + i) % int.MaxValue);
                    var train = new BlameArena(baseline, i % BlameArena.FamilyCount, BlameArena.SeedFor(seed, i, true));
                    var maps = Enumerable.Range(0, BlameArena.FamilyCount).Select(f =>
                        new BlameArena(baseline, f, BlameArena.SeedFor(baseline.EvaluationSeed, f, false))).ToArray();
                    double[] scores = new double[2];
                    for (int pos = 0; pos < 2; pos++)
                    {
                        token.ThrowIfCancellationRequested();
                        int arm = (pos + i + ordinal - 1) % 2;
                        progress?.Invoke("Гипотеза " + ordinal + " · seed " + seed + " · " + (arm == 0 ? "контроль" : "кандидат") + " · " + train.Name);
                        var result = Train(arm == 0 ? baseline : candidate, arm == 0 ? null : proposal, seed, train, maps);
                        scores[arm] = result.Score; trainMs[arm] += result.TrainMs; updates[arm] += result.Updates;
                    }
                    differences[i] = scores[1] - scores[0];
                }
                return new BlameResearchObservation { Program = proposal.Program, Difference = differences.Average(), PairedDifferences = differences,
                    TimeRatio = trainMs[0] > 0 ? (double?)trainMs[1] / trainMs[0] : null,
                    UpdateRatio = updates[0] > 0 ? (double?)updates[1] / updates[0] : null };
            }

            private sealed class Measurement { public double Score; public long TrainMs, Updates; }

            private Measurement Train(ExperimentSettings model, BlameResearchProposal proposal, int seed, BlameArena train, BlameArena[] maps)
            {
                var settings = model.Copy();
                settings.Seed = seed;
                train.Apply(settings);
                settings.Name = (proposal == null ? "Блейм · контроль · " : "Блейм · кандидат · ") + model.Name.Substring(0, Math.Min(model.Name.Length, 165));
                long bytes = CheckResources(settings);
                token.ThrowIfCancellationRequested();
                using var engine = new TrainingEngine(settings);
                engine.ActivateTrainingDevice(settings.Device);
                string profile = repo.GetOrCreateExperiment(settings, out _);
                string run = null;
                repo.Database.Transaction(() => {
                    run = repo.StartRun(profile, seed, version);
                    repo.Event(run, "training_device", settings.Device.ToString());
                    repo.Database.Execute(@"INSERT INTO blame_models(run_id,idea_id,seed,arm,train_map,train_seed,predicted_bytes,status)
                        VALUES(?,?,?,?,?,?,?,'В работе')", run, idea, seed, proposal == null ? "baseline" : "candidate", train.Name, train.Seed, bytes);
                });
                var watch = Stopwatch.StartNew();
                var pending = new List<EpisodeRecord>();
                var measurement = new Measurement();
                string status = "Завершено", runStatus = "completed", reason = "Достигнут бюджет шагов";
                try
                {
                    token.ThrowIfCancellationRequested();
                    engine.EpisodeCompleted += pending.Add;
                    while (engine.Steps < budget.StepsPerArm)
                    {
                        token.ThrowIfCancellationRequested();
                        proposal?.Advance(engine.Settings, engine.Steps, settings.TotalSteps);
                        engine.Step();
                        if (engine.Steps % 512 == 0)
                            repo.Flush(run, engine, pending, engine.Steps / Math.Max(.001, watch.Elapsed.TotalSeconds), "running");
                    }
                    measurement.TrainMs = watch.ElapsedMilliseconds;
                    measurement.Updates = engine.Online.Updates;
                    if (measurement.Updates == 0) throw new InvalidOperationException("Модель не получила обновлений. Увеличьте шаги на модель относительно прогрева и минибатча.");
                    repo.Flush(run, engine, pending, engine.Steps / Math.Max(.001, watch.Elapsed.TotalSeconds), "running");
                    engine.Online.ResetNoise(new RandomSource(seed), false);
                    foreach (var map in maps) measurement.Score += Evaluate(run, model, engine.Online, map) / maps.Length;
                    token.ThrowIfCancellationRequested();
                    if (proposal != null && budget.MaxCheckpointMiB > 0)
                    {
                        long remaining = budget.MaxCheckpointMiB * 1048576L - checkpointBytes;
                        if (remaining > 0)
                        {
                            byte[] payload = engine.Checkpoint();
                            if (payload.LongLength <= remaining)
                            {
                                repo.StoreCheckpoint(run, engine.Steps, payload);
                                checkpointBytes += payload.LongLength;
                            }
                            else remaining = 0;
                        }
                        if (remaining <= 0) reason += " · checkpoint превышает остаток дискового бюджета";
                    }
                    return measurement;
                }
                catch (OperationCanceledException) { status = "Остановлено"; runStatus = "stopped"; reason = "Серия остановлена"; throw; }
                catch (Exception e) { status = "Ошибка"; runStatus = "failed"; reason = e.Message; throw; }
                finally
                {
                    if (status != "Завершено")
                        repo.Flush(run, engine, pending, engine.Steps / Math.Max(.001, watch.Elapsed.TotalSeconds), "running");
                    repo.Database.Transaction(() => {
                        repo.Database.Execute("UPDATE blame_models SET status=?,reason=?,steps=?,updates=?,elapsed_ms=?,train_ms=? WHERE run_id=?",
                            status, reason, engine.Steps, engine.Online.Updates, watch.ElapsedMilliseconds, measurement.TrainMs, run);
                        repo.Finish(run, runStatus, engine.Steps, runStatus == "completed" ? null : reason);
                        repo.Database.Execute("UPDATE blame_sessions SET elapsed_ms=? WHERE id=?", timer.ElapsedMilliseconds, session);
                    });
                }
            }

            private double Evaluate(string run, ExperimentSettings source, QNetwork policy, BlameArena map)
            {
                var watch = Stopwatch.StartNew();
                var settings = source.Copy();
                map.Apply(settings);
                settings.EpisodeSteps = Math.Min(settings.EpisodeSteps, budget.EvalHorizon);
                float[] state = new float[settings.ObservationSize];
                var records = new List<BlameEpisode>();
                for (int i = 0; i < budget.EvalEpisodes; i++)
                {
                    token.ThrowIfCancellationRequested();
                    var record = new BlameEpisode { Seed = map.Seed + i };
                    var env = new TankEnvironment(settings, record.Seed);
                    do
                    {
                        token.ThrowIfCancellationRequested();
                        env.Observe(state);
                        var outcome = env.Step(QNetwork.ArgMax(policy.Forward(state)));
                        record.Return += outcome.Reward;
                        if (outcome.Done) break;
                    } while (true);
                    record.Score = env.Score; record.Length = env.Steps;
                    records.Add(record);
                }
                double score = records.Average(r => r.Score);
                repo.Database.Execute("INSERT INTO blame_maps VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", run, map.Seed, map.Name, map.Walls.Count,
                    BlameJson.Write(map.Walls), records.Count, score, records.Average(r => r.Return),
                    records.Average(r => r.Score > 0 ? 1 : 0), records.Sum(r => r.Length), watch.ElapsedMilliseconds, BlameJson.Write(records));
                return score;
            }

            private long CheckResources(ExperimentSettings settings)
            {
                if (settings.WarmupSteps > budget.StepsPerArm)
                    throw new ArgumentException("Прогрев превышает бюджет шагов на модель.");
                long size = settings.ObservationSize, weights = 0;
                foreach (var layer in settings.HiddenLayers) { weights += (size + 1) * layer; size = layer; }
                weights += (size + 1) * (settings.ActionCount + (settings.Dueling ? 1 : 0));
                // Консервативная оценка основной/целевой сети, Adam, replay, n-step и временного снимка.
                long replay = settings.ReplayCapacity * (8L * settings.ObservationSize + 80L);
                long bytes = 2097152L + replay + weights * (settings.Noisy ? 192L : 112L)
                    + 16L * settings.EnvironmentCount * (settings.NStep + 2) * settings.ObservationSize
                    + Math.Min(settings.ReplayCapacity, budget.StepsPerArm) * (24L * settings.ObservationSize + 96);
                if (settings.Device == TrainingDevice.GPU)
                {
                    // Данные минибатча, веса и промежуточные слои на хосте и в OpenCL.
                    long outputs = settings.HiddenLayers.Sum() + settings.ActionCount + (settings.Dueling ? 1 : 0);
                    // Берём максимум, поскольку программа может включить Double DQN в следующей фазе.
                    bytes += 4L * (4 * weights + settings.BatchSize * (6L * settings.ObservationSize + 14 + 4 * outputs));
                }
                if (bytes > budget.MaxMemoryMiB * 1048576L)
                    throw new ArgumentException("Расчётная память модели " + Math.Ceiling(bytes / 1048576.0).ToString(CultureInfo.InvariantCulture) + " МиБ превышает бюджет.");
                return bytes;
            }
        }

        [Serializable]
        private sealed class BlameEpisode
        {
            public int Seed, Length, Score;
            public double Return;
        }
    }
}
