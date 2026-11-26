using System;
using System.Collections.Generic;
using System.IO;
using System.IO.Compression;
using System.Threading;

namespace TanksAI.Core
{
    public sealed class EpisodeRecord
    {
        public long Sequence, Step;
        public int Environment, Length, Score;
        public float Return;
        public bool Success;
        public string Phase = "train";
    }
    public sealed class TrainingEngine
    {
        private const int CheckpointVersion = 1;
        private readonly RandomSource rng;
        private readonly QNetwork target;
        private readonly TankEnvironment[] environments;
        private readonly NStepAccumulator[] accumulators;
        private readonly float[][] observations, nextObservations;
        private readonly float[] episodeReturns, batchState, batchNext;
        private readonly int[] episodeLengths;
        private int environmentCursor;
        private long episodeSequence;
        public readonly ExperimentSettings Settings;
        public readonly QNetwork Online;
        public readonly ReplayBuffer Replay;
        public long Steps { get; private set; }
        public long LastEvaluationStep { get; private set; }
        public long Episodes { get; private set; }
        public float LastLoss { get; private set; }
        public float LastTdError { get; private set; }
        public event Action<EpisodeRecord> EpisodeCompleted;
        public TrainingEngine(ExperimentSettings settings) : this(settings, null) { }
        public TrainingEngine(ExperimentSettings settings, Action<QNetwork> initializeOnline)
        {
            settings.RequireValid(); Settings = settings.Copy(); rng = new RandomSource(settings.Seed);
            Online = new QNetwork(Settings, rng);
            initializeOnline?.Invoke(Online);
            target = new QNetwork(Settings, rng); target.CopyWeightsFrom(Online);
            int dimension = Settings.ObservationSize;
            Replay = new ReplayBuffer(Settings.ReplayCapacity, dimension);
            environments = new TankEnvironment[Settings.EnvironmentCount]; accumulators = new NStepAccumulator[environments.Length];
            observations = new float[environments.Length][]; nextObservations = new float[environments.Length][];
            episodeReturns = new float[environments.Length]; episodeLengths = new int[environments.Length]; batchState = new float[dimension]; batchNext = new float[dimension];
            for (int i = 0; i < environments.Length; i++)
            {
                environments[i] = new TankEnvironment(Settings, unchecked(Settings.Seed + 7919 * (i + 1)));
                observations[i] = new float[dimension]; nextObservations[i] = new float[dimension]; environments[i].Observe(observations[i]);
                accumulators[i] = new NStepAccumulator(Settings.NStep, dimension, Settings.Gamma);
            }
        }
        public float Epsilon
        {
            get
            {
                if (Settings.Policy == ActionPolicy.Greedy || Settings.Policy == ActionPolicy.Softmax || Settings.Noisy) return 0;
                if (Settings.Policy == ActionPolicy.FixedRandom) return Settings.RandomProbability;
                return Settings.EpsilonStart + Math.Min(1f, (float)Steps / Settings.EpsilonDecaySteps) * (Settings.EpsilonEnd - Settings.EpsilonStart);
            }
        }
        private int Action(float[] state)
        {
            // NoisyNet supplies exploration after warmup, regardless of epsilon policy.
            if (Steps < Settings.WarmupSteps || rng.Unit() < Epsilon) return rng.Next(Settings.ActionCount);
            Online.ResetNoise(rng, Settings.Noisy); var q = Online.Forward(state);
            if (Settings.Policy != ActionPolicy.Softmax || Settings.Noisy) return QNetwork.ArgMax(q);
            float max = q[QNetwork.ArgMax(q)]; double total = 0;
            for (int i = 0; i < q.Length; i++) total += Math.Exp((q[i] - max) / Settings.Temperature);
            double pick = rng.Unit() * total;
            for (int i = 0; i < q.Length; i++) { pick -= Math.Exp((q[i] - max) / Settings.Temperature); if (pick <= 0) return i; }
            return q.Length - 1;
        }
        public void Step()
        {
            int env = environmentCursor; environmentCursor = (environmentCursor + 1) % environments.Length;
            int action = Action(observations[env]); var outcome = environments[env].Step(action); environments[env].Observe(nextObservations[env]);
            accumulators[env].Push(observations[env], action, outcome.Reward, nextObservations[env], outcome.Terminated, outcome.Truncated, Replay);
            Steps++; episodeReturns[env] += outcome.Reward; episodeLengths[env]++;
            if (outcome.Done)
            {
                Episodes++;
                EpisodeCompleted?.Invoke(new EpisodeRecord { Sequence = ++episodeSequence, Step = Steps, Environment = env, Length = episodeLengths[env], Score = environments[env].Score, Return = episodeReturns[env], Success = environments[env].Score > 0 });
                environments[env].Reset(); environments[env].Observe(nextObservations[env]); episodeReturns[env] = 0; episodeLengths[env] = 0;
            }
            var swap = observations[env]; observations[env] = nextObservations[env]; nextObservations[env] = swap;
            if (Steps >= Settings.WarmupSteps && Replay.Count >= Settings.BatchSize && Steps % Settings.TrainEvery == 0)
                for (int i = 0; i < Settings.GradientSteps; i++) TrainBatch();
        }
        private void TrainBatch()
        {
            Online.ZeroGradients(); Online.ResetNoise(rng, Settings.Noisy); target.ResetNoise(rng, Settings.Noisy);
            float beta = Settings.PriorityBeta + (1 - Settings.PriorityBeta) * Math.Min(1f, (float)Steps / Settings.TotalSteps);
            double loss = 0, error = 0;
            // Priorities are updated after sampling the entire batch, keeping its sampling distribution fixed.
            for (int i = 0; i < Settings.BatchSize; i++)
            {
                var sample = Replay.Sample(rng, Settings.PrioritizedReplay, beta, i, Settings.BatchSize, batchState, batchNext);
                var nextQ = target.Forward(batchNext);
                int best = Settings.DoubleDqn ? QNetwork.ArgMax(Online.Forward(batchNext)) : QNetwork.ArgMax(nextQ);
                float expected = sample.Reward + sample.Discount * nextQ[best];
                float predicted = Online.Forward(batchState)[sample.Action]; float td = predicted - expected, absolute = Math.Abs(td);
                float huber = absolute <= Settings.HuberDelta ? 0.5f * td * td : Settings.HuberDelta * (absolute - 0.5f * Settings.HuberDelta);
                loss += sample.Weight * huber; error += absolute;
                float derivative = Math.Max(-Settings.HuberDelta, Math.Min(Settings.HuberDelta, td)) * sample.Weight / Settings.BatchSize;
                Online.BackwardAction(sample.Action, derivative);
                batchIndices[i] = sample.Index; batchPriorities[i] = Math.Pow(absolute + Settings.PriorityEpsilon, Settings.PriorityAlpha);
            }
            Online.Optimize(Settings.LearningRate, Settings.GradientClip);
            if (Settings.PrioritizedReplay) for (int i = 0; i < Settings.BatchSize; i++) Replay.SetPriority(batchIndices[i], batchPriorities[i]);
            if (Online.Updates % Settings.TargetUpdateInterval == 0) target.CopyWeightsFrom(Online, Settings.TargetTau);
            LastLoss = (float)(loss / Settings.BatchSize); LastTdError = (float)(error / Settings.BatchSize);
        }
        private readonly int[] batchIndices = new int[1024];
        private readonly double[] batchPriorities = new double[1024];
        public bool EvaluationDue { get { return Settings.EvaluationInterval > 0 && Steps - LastEvaluationStep >= Settings.EvaluationInterval; } }
        public List<EpisodeRecord> Evaluate(Func<bool> shouldStop = null)
        {
            var result = new List<EpisodeRecord>(); var evaluationRng = new RandomSource(Settings.EvaluationSeed);
            Online.ResetNoise(evaluationRng, false); float[] state = new float[Settings.ObservationSize];
            for (int i = 0; i < Settings.EvaluationEpisodes; i++)
            {
                var environment = new TankEnvironment(Settings, unchecked(Settings.EvaluationSeed + i)); float reward = 0;
                while (true)
                {
                    if (shouldStop != null && shouldStop()) return result;
                    environment.Observe(state); var outcome = environment.Step(QNetwork.ArgMax(Online.Forward(state))); reward += outcome.Reward;
                    if (outcome.Done) break;
                }
                var episode = new EpisodeRecord { Sequence = ++episodeSequence, Step = Steps, Environment = i, Length = environment.Steps, Score = environment.Score, Return = reward, Success = environment.Score > 0, Phase = "eval" };
                result.Add(episode); EpisodeCompleted?.Invoke(episode);
            }
            LastEvaluationStep = Steps; return result;
        }
        public WorldSnapshot Snapshot() { return environments[0].Snapshot(); }
        public byte[] Checkpoint()
        {
            using (var stream = new MemoryStream())
            {
                using (var zip = new GZipStream(stream, CompressionLevel.Fastest, true)) using (var w = new BinaryWriter(zip))
                {
                    w.Write("TANKSAI"); w.Write(CheckpointVersion); w.Write(Settings.ToJson()); w.Write(Steps); w.Write(Episodes); w.Write(episodeSequence); w.Write(LastEvaluationStep);
                    w.Write(environmentCursor); w.Write(LastLoss); w.Write(LastTdError); rng.Write(w); Online.Write(w); target.Write(w); Replay.Write(w);
                    for (int i = 0; i < environments.Length; i++) { environments[i].Write(w); accumulators[i].Write(w); BinaryArrays.Write(w, observations[i]); BinaryArrays.Write(w, nextObservations[i]); w.Write(episodeReturns[i]); w.Write(episodeLengths[i]); }
                }
                return stream.ToArray();
            }
        }
        public static TrainingEngine Restore(byte[] data)
        {
            using (var stream = new MemoryStream(data)) using (var zip = new GZipStream(stream, CompressionMode.Decompress)) using (var r = new BinaryReader(zip))
            {
                var engine = new TrainingEngine(ReadCheckpointSettings(r, out _)); engine.Steps = r.ReadInt64(); engine.Episodes = r.ReadInt64(); engine.episodeSequence = r.ReadInt64(); engine.LastEvaluationStep = r.ReadInt64();
                engine.environmentCursor = r.ReadInt32(); if (engine.environmentCursor < 0 || engine.environmentCursor >= engine.environments.Length) throw new InvalidDataException("Invalid environment cursor.");
                engine.LastLoss = r.ReadSingle(); engine.LastTdError = r.ReadSingle(); engine.rng.Read(r); engine.Online.Read(r); engine.target.Read(r); engine.Replay.Read(r);
                for (int i = 0; i < engine.environments.Length; i++) { engine.environments[i].Read(r); engine.accumulators[i].Read(r); BinaryArrays.Read(r, engine.observations[i]); BinaryArrays.Read(r, engine.nextObservations[i]); engine.episodeReturns[i] = r.ReadSingle(); engine.episodeLengths[i] = r.ReadInt32(); }
                return engine;
            }
        }
        internal static CheckpointPlayback RestorePlayback(byte[] data, bool roundLidar, CancellationToken cancellationToken)
        {
            try
            {
                using (var stream = new MemoryStream(data))
                using (var zip = new GZipStream(stream, CompressionMode.Decompress))
                using (var reader = new BinaryReader(zip))
                {
                    var settings = ReadCheckpointSettings(reader, out string json);
                    long step = reader.ReadInt64();
                    reader.ReadInt64(); // Число завершённых эпизодов.
                    reader.ReadInt64(); // Последовательность записей эпизодов.
                    reader.ReadInt64(); // Шаг последней оценки.
                    int cursor = reader.ReadInt32();
                    if (step < 0 || cursor < 0 || cursor >= settings.EnvironmentCount)
                        throw new InvalidDataException("Некорректный шаг или индекс среды в checkpoint.");
                    reader.ReadSingle(); // Последняя потеря.
                    reader.ReadSingle(); // Последняя TD-ошибка.
                    new RandomSource(0).Read(reader);
                    var network = QNetwork.ReadEvaluationWeights(settings, reader, cancellationToken, out int observationSize);
                    var arenaRules = new CheckpointArenaRules(settings, json, observationSize, roundLidar);
                    cancellationToken.ThrowIfCancellationRequested();
                    return new CheckpointPlayback(settings, network, step, arenaRules);
                }
            }
            catch (EndOfStreamException error)
            {
                throw new InvalidDataException("Checkpoint обрывается до конца сохранённых весов модели.", error);
            }
            catch (IOException error)
            {
                throw new InvalidDataException("Не удалось распаковать контрольную точку.", error);
            }
        }
        private static ExperimentSettings ReadCheckpointSettings(BinaryReader reader, out string json)
        {
            if (reader.ReadString() != "TANKSAI" || reader.ReadInt32() != CheckpointVersion)
                throw new InvalidDataException("Неподдерживаемый формат checkpoint.");
            json = reader.ReadString();
            return ExperimentSettings.FromJson(json);
        }
    }
}
