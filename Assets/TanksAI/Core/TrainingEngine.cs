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
        public int? WallLayoutSeed;
        public string Phase = "train";
    }
    public sealed class TrainingEngine : IDisposable
    {
        // Рабочие массивы существуют только у обучающей сессии GPU и переиспользуются между шагами.
        private sealed class GpuBatch
        {
            public readonly OpenClBatch Backend;
            public readonly bool DoubleDqn;
            public readonly float[] States, NextStates, Rewards, Discounts, Weights, TdErrors;
            public readonly int[] Actions;
            public GpuBatch(ExperimentSettings settings)
            {
                int n = settings.BatchSize;
                DoubleDqn = settings.DoubleDqn;
                States = new float[checked(n * settings.ObservationSize)]; NextStates = new float[States.Length];
                Actions = new int[n]; Rewards = new float[n]; Discounts = new float[n]; Weights = new float[n]; TdErrors = new float[n];
                Backend = new OpenClBatch(settings);
            }
        }
        private GpuBatch gpu;
        public string DeviceName => gpu?.Backend.DeviceName ?? (Settings.Device == TrainingDevice.CPU ? "CPU" : null);
        // Чтение снимка и просмотр модели не должны требовать драйвера видеокарты.
        public void ActivateTrainingDevice(TrainingDevice device)
        {
            if (device != TrainingDevice.CPU && device != TrainingDevice.GPU) throw new ArgumentOutOfRangeException(nameof(device));
            if (device == TrainingDevice.GPU)
            {
                if (gpu == null) gpu = new GpuBatch(Settings);
            }
            else ReleaseGpu();
            Settings.Device = device;
        }
        private void ReleaseGpu()
        {
            gpu?.Backend.Dispose();
            gpu = null;
        }
        public void Dispose() => ReleaseGpu();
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
        public TrainingEngine(ExperimentSettings settings, Action<QNetwork> initializeOnline) : this(settings, initializeOnline, 0) { }
        public TrainingEngine(ExperimentSettings settings, Action<QNetwork> initializeOnline, long initialSteps)
        {
            if (initialSteps < 0) throw new ArgumentOutOfRangeException(nameof(initialSteps));
            settings.RequireValid(); Settings = settings.Copy(); rng = new RandomSource(settings.Seed);
            Steps = initialSteps;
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
            get { return ExplorationProbability(Settings, Steps); }
        }
        public static float ExplorationProbability(ExperimentSettings settings, long steps)
        {
            if (settings.Policy == ActionPolicy.Greedy || settings.Policy == ActionPolicy.Softmax || settings.Noisy) return 0;
            if (settings.Policy == ActionPolicy.FixedRandom) return settings.RandomProbability;
            return settings.EpsilonStart + Math.Min(1f, (float)steps / settings.EpsilonDecaySteps) * (settings.EpsilonEnd - settings.EpsilonStart);
        }
        public static int SelectAction(ExperimentSettings settings, long steps, float[] state, QNetwork network, RandomSource random)
        {
            // Warmup определяет начало оптимизации replay, но не подменяет выбранную пользователем стратегию действий.
            float probability = ExplorationProbability(settings, steps);
            if (probability > 0 && random.Unit() < probability)
            {
                // Python get_action_random исследовал только четыре действия движения даже при включённой стрельбе.
                return random.Next(settings.Policy == ActionPolicy.LinearRandom ? Math.Min(4, settings.ActionCount) : settings.ActionCount);
            }
            network.ResetNoise(random, settings.Noisy); var q = network.Forward(state);
            float temperature = settings.Policy == ActionPolicy.Softmax && !settings.Noisy ? settings.Temperature : 0;
            return SelectByTemperature(q, temperature, random);
        }
        public static int SelectEvaluationAction(ExperimentSettings settings, float[] observation, QNetwork network, RandomSource random)
        {
            return SelectByTemperature(network.Forward(observation), settings.PlaybackTemperature, random);
        }
        internal static int EvaluationStepAction(ExperimentSettings settings, TankEnvironment environment,
            float[] observation, QNetwork network, RandomSource random, int previousAction)
        {
            if (environment.Steps % settings.EvaluationActionRepeat != 0) return previousAction;
            environment.Observe(observation);
            return SelectEvaluationAction(settings, observation, network, random);
        }
        private static int SelectByTemperature(float[] q, float temperature, RandomSource random)
        {
            int greedy = QNetwork.ArgMax(q);
            if (temperature == 0) return greedy;
            float max = q[greedy]; double total = 0;
            for (int i = 0; i < q.Length; i++) total += Math.Exp((q[i] - max) / temperature);
            double pick = random.Unit() * total;
            for (int i = 0; i < q.Length; i++) { pick -= Math.Exp((q[i] - max) / temperature); if (pick <= 0) return i; }
            return q.Length - 1;
        }
        private int Action(float[] state) { return SelectAction(Settings, Steps, state, Online, rng); }
#if BLAME_TRANSFER
        internal global::TransferExploration ExplorationRouting;
#endif
        public void Step()
        {
            if (Settings.Device == TrainingDevice.GPU && gpu == null) ActivateTrainingDevice(TrainingDevice.GPU);
            int env = environmentCursor; environmentCursor = (environmentCursor + 1) % environments.Length;
            int action =
#if BLAME_TRANSFER
                ExplorationRouting != null ? ExplorationRouting.Action(Settings, Steps, env, observations[env], Online, rng) :
#endif
                Action(observations[env]);
            var outcome = environments[env].Step(action); environments[env].Observe(nextObservations[env]);
#if BLAME_TRANSFER
            ExplorationRouting?.Observe(env, outcome.Captures, outcome.Done);
#endif
            accumulators[env].Push(observations[env], action, outcome.Reward, nextObservations[env], outcome.Terminated, outcome.Truncated, Replay);
            Steps++; episodeReturns[env] += outcome.Reward; episodeLengths[env]++;
            if (outcome.Done)
            {
                Episodes++;
                EpisodeCompleted?.Invoke(new EpisodeRecord { Sequence = ++episodeSequence, Step = Steps, Environment = env, Length = episodeLengths[env], Score = environments[env].Score, Return = episodeReturns[env], Success = environments[env].Score > 0, WallLayoutSeed = environments[env].WallLayoutSeed });
                environments[env].Reset(); environments[env].Observe(nextObservations[env]); episodeReturns[env] = 0; episodeLengths[env] = 0;
            }
            var swap = observations[env]; observations[env] = nextObservations[env]; nextObservations[env] = swap;
            if (Steps >= Settings.WarmupSteps && Replay.Count >= Settings.BatchSize && Steps % Settings.TrainEvery == 0)
                for (int i = 0; i < Settings.GradientSteps; i++) TrainBatch();
        }
        private void TrainBatch()
        {
            // Программа Блейма может переключить Double DQN между фазами. У OpenCL меняется число строк online.
            if (gpu != null && gpu.DoubleDqn != Settings.DoubleDqn)
            {
                ReleaseGpu();
                gpu = new GpuBatch(Settings);
            }
            if (gpu == null) Online.ZeroGradients();
            Online.ResetNoise(rng, Settings.Noisy); target.ResetNoise(rng, Settings.Noisy);
            float beta = Settings.PriorityBeta + (1 - Settings.PriorityBeta) * Math.Min(1f, (float)Steps / Settings.TotalSteps);
            double loss = 0, error = 0;
            // До завершения выборки всего минибатча распределение приоритетов остаётся неизменным.
            for (int i = 0; i < Settings.BatchSize; i++)
            {
                var sample = Replay.Sample(rng, Settings.PrioritizedReplay, beta, i, Settings.BatchSize, batchState, batchNext);
                batchIndices[i] = sample.Index;
                if (gpu != null)
                {
                    int offset = i * batchState.Length;
                    Array.Copy(batchState, 0, gpu.States, offset, batchState.Length);
                    Array.Copy(batchNext, 0, gpu.NextStates, offset, batchNext.Length);
                    gpu.Actions[i] = sample.Action; gpu.Rewards[i] = sample.Reward;
                    gpu.Discounts[i] = sample.Discount; gpu.Weights[i] = sample.Weight;
                    continue;
                }
                var nextQ = target.Forward(batchNext);
                int best = Settings.DoubleDqn ? QNetwork.ArgMax(Online.Forward(batchNext)) : QNetwork.ArgMax(nextQ);
                float expected = sample.Reward + sample.Discount * nextQ[best];
                float td = Online.Forward(batchState)[sample.Action] - expected;
                AccumulateError(i, td, sample.Weight, ref loss, ref error);
                float derivative = Math.Max(-Settings.HuberDelta, Math.Min(Settings.HuberDelta, td)) * sample.Weight / Settings.BatchSize;
                Online.BackwardAction(sample.Action, derivative);
            }
            if (gpu != null)
            {
                gpu.Backend.Train(Online, target, gpu.States, gpu.NextStates, gpu.Actions, gpu.Rewards, gpu.Discounts, gpu.Weights, gpu.TdErrors);
                for (int i = 0; i < Settings.BatchSize; i++) AccumulateError(i, gpu.TdErrors[i], gpu.Weights[i], ref loss, ref error);
            }
            Online.Optimize(Settings.LearningRate, Settings.GradientClip);
            if (Settings.PrioritizedReplay) for (int i = 0; i < Settings.BatchSize; i++) Replay.SetPriority(batchIndices[i], batchPriorities[i]);
            if (Online.Updates % Settings.TargetUpdateInterval == 0) target.CopyWeightsFrom(Online, Settings.TargetTau);
            LastLoss = (float)(loss / Settings.BatchSize); LastTdError = (float)(error / Settings.BatchSize);
        }
        private void AccumulateError(int i, float td, float weight, ref double loss, ref double error)
        {
            float absolute = Math.Abs(td);
            float huber = absolute <= Settings.HuberDelta ? 0.5f * td * td : Settings.HuberDelta * (absolute - 0.5f * Settings.HuberDelta);
            loss += weight * huber; error += absolute;
            if (Settings.PrioritizedReplay) batchPriorities[i] = Math.Pow(absolute + Settings.PriorityEpsilon, Settings.PriorityAlpha);
        }
        private readonly int[] batchIndices = new int[1024];
        private readonly double[] batchPriorities = new double[1024];
        public bool EvaluationDue { get { return Settings.EvaluationInterval > 0 && Steps - LastEvaluationStep >= Settings.EvaluationInterval; } }
        public List<EpisodeRecord> Evaluate(Func<bool> shouldStop = null)
        {
            var result = new List<EpisodeRecord>();
            Online.ResetNoise(null, false); float[] state = new float[Settings.ObservationSize];
            for (int i = 0; i < Settings.EvaluationEpisodes; i++)
            {
                int seed = unchecked(Settings.EvaluationSeed + i);
                var environment = new TankEnvironment(Settings, seed); float reward = 0;
                var actionRandom = CheckpointPlayback.CreateActionRandom(seed);
                int action = 0;
                while (true)
                {
                    if (shouldStop != null && shouldStop()) return result;
                    action = EvaluationStepAction(Settings, environment, state, Online, actionRandom, action);
                    var outcome = environment.Step(action); reward += outcome.Reward;
                    if (outcome.Done) break;
                }
                var episode = new EpisodeRecord { Sequence = ++episodeSequence, Step = Steps, Environment = i, Length = environment.Steps, Score = environment.Score, Return = reward, Success = environment.Score > 0, Phase = "eval", WallLayoutSeed = environment.WallLayoutSeed };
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
