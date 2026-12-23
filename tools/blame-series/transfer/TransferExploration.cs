using System;
using System.Buffers.Binary;
using System.IO;
using System.Runtime.CompilerServices;
using System.Security.Cryptography;
using TanksAI.Core;

internal sealed class TransferExploration
{
    private const string Prefix = "blame-routing-v1:";
    private const int Horizon = 81_920, Start = 16_384, End = 49_152, Threshold = 128;
    private const int Environments = 4, Reserve = 32;

    private readonly string mode;
    private readonly RandomSource predictor;
    private readonly int[] pauses = new int[Environments], randomByAction = new int[4];
    private readonly byte[] mask = new byte[Environments];
    private readonly double[] coins = new double[Environments];
    private readonly ulong[] predictedStates = new ulong[Environments];
    private readonly byte[] original = new byte[Horizon], applied = new byte[Horizon];
    private readonly byte[] history = new byte[(End - Start) * sizeof(ushort)];
    private int verifiedSteps, randomCount, windowRandomCount, opportunities, swaps;

    [UnsafeAccessor(UnsafeAccessorKind.Field, Name = "state")]
    private static extern ref ulong State(RandomSource random);

    private TransferExploration(string mode, int samplingSeed)
    {
        this.mode = mode;
        predictor = new RandomSource(samplingSeed);
    }

    public static TransferExploration Resolve(ExperimentSettings settings, long steps, string checkpointPath,
        int? samplingSeed, int? replayDrawsPerStep)
    {
        string notes = settings.Notes;
        if (notes == null || !notes.StartsWith(Prefix, StringComparison.Ordinal)) return null;
        string mode = notes switch
        {
            Prefix + "monitor" => "monitor",
            Prefix + "pause128" => "pause128",
            _ => throw new InvalidDataException("Для blame-routing-v1 нужна одна точная метка monitor или pause128 в Notes.")
        };
        if (checkpointPath != null || steps != Horizon || !samplingSeed.HasValue || replayDrawsPerStep != Reserve)
            throw new InvalidDataException("Для blame-routing-v1 нужны 81920 шагов с нуля, --sampling-seed и --replay-draws-per-step 32.");
        if (settings.EnvironmentCount != Environments || settings.EpisodeSteps != 1024 || settings.EndOnCapture ||
            settings.Shooting || settings.TargetCount is not (1 or 3))
            throw new InvalidDataException("Для blame-routing-v1 нужны 4 среды, эпизоды по 1024 шага, 1 или 3 цели, EndOnCapture=false и Shooting=false.");
        if (settings.Device != TrainingDevice.CPU || settings.Noisy || settings.NStep != 3 ||
            settings.BatchSize != 32 || settings.TrainEvery != 4 || settings.WarmupSteps != 1028 ||
            settings.GradientSteps != 1 || settings.EpsilonDecaySteps != 65_536 ||
            settings.Policy is not (ActionPolicy.LinearRandom or ActionPolicy.EpsilonGreedy))
            throw new InvalidDataException("Для blame-routing-v1 нужны CPU, Noisy=false, NStep=3, BatchSize=32, TrainEvery=4, WarmupSteps=1028, GradientSteps=1, EpsilonDecaySteps=65536 и LinearRandom или EpsilonGreedy.");
        return new TransferExploration(mode, samplingSeed.Value);
    }

    // В исходном порядке сред 0 означает жадный выбор, 1…4 кодируют уже выбранное случайное действие.
    public static (int Donor, int Receiver) RouteBlock(long start, int[] pauses, byte[] mask)
    {
        if (start < Start || start >= End) return (-1, -1);
        int first = (int)(start / Environments % Environments);
        int donor = -1, receiver = -1;
        for (int j = 0; j < Environments; j++)
        {
            int i = (first + j) % Environments;
            if (mask[i] != 0 && pauses[i] < Threshold && (donor < 0 || pauses[i] < pauses[donor]))
                donor = i;
            if (mask[i] == 0 && pauses[i] >= Threshold && (receiver < 0 || pauses[i] > pauses[receiver]))
                receiver = i;
        }
        return donor >= 0 && receiver >= 0 ? (donor, receiver) : (-1, -1);
    }

    private static byte Draw(ExperimentSettings settings, long step, RandomSource random, out double coin)
    {
        float probability = TrainingEngine.ExplorationProbability(settings, step);
        // Штатный SelectAction не бросает монету при нулевой вероятности.
        coin = probability > 0 ? random.Unit() : -1;
        return probability > 0 && coin < probability ? (byte)(random.Next(4) + 1) : (byte)0;
    }

    private void Plan(ExperimentSettings settings, int start)
    {
        bool inWindow = start >= Start && start < End;
        for (int env = 0; env < Environments; env++)
        {
            int step = start + env;
            if (inWindow)
                BinaryPrimitives.WriteUInt16LittleEndian(history.AsSpan((step - Start) * sizeof(ushort)),
                    checked((ushort)pauses[env]));
            byte command = Draw(settings, step, predictor, out coins[env]);
            mask[env] = original[step] = applied[step] = command;
            if (command != 0)
            {
                randomCount++;
                randomByAction[command - 1]++;
                if (inWindow) windowRandomCount++;
            }
            for (int i = 0; i < Reserve; i++) predictor.NextUInt();
            predictedStates[env] = State(predictor);
        }
        var (donor, receiver) = RouteBlock(start, pauses, mask);
        if (donor < 0) return;
        opportunities++;
        if (mode == "pause128")
        {
            applied[start + receiver] = mask[donor];
            applied[start + donor] = 0;
            swaps++;
        }
    }

    public int Action(ExperimentSettings settings, long steps, int env, float[] state, QNetwork network, RandomSource random)
    {
        if (steps != verifiedSteps || steps >= Horizon || env != steps % Environments)
            throw new InvalidDataException("Нарушена очерёдность четырёх сред при распределении разведки.");
        if (env == 0) Plan(settings, (int)steps);
        // Генератор обучения всегда расходует числа в исходной среде, независимо от перестановки.
        byte command = Draw(settings, steps, random, out double coin);
        if (command != mask[env] || coin != coins[env])
            throw new InvalidDataException("Монета или случайная команда не совпала с прогнозом разведки.");
        byte assigned = applied[(int)steps];
        if (assigned != 0) return assigned - 1;
        network.ResetNoise(random, false);
        return QNetwork.ArgMax(network.Forward(state));
    }

    public void Observe(int environment, int captures, bool done)
    {
        pauses[environment] = done || captures > 0 ? 0 : pauses[environment] + 1;
    }

    public void CheckReserve(long completedSteps, RandomSource random)
    {
        if (completedSteps != verifiedSteps + 1 || State(random) != predictedStates[verifiedSteps % Environments])
            throw new InvalidDataException("Состояние генератора после резерва replay не совпало с прогнозом.");
        verifiedSteps++;
    }

    public object Summary()
    {
        if (verifiedSteps != Horizon) throw new InvalidDataException("Не завершена проверка разведки.");
        return new
        {
            mode, randomCount, randomByAction, windowRandomCount, opportunities, swaps,
            maskSha256 = Convert.ToHexString(SHA256.HashData(original)).ToLowerInvariant(),
            appliedSha256 = Convert.ToHexString(SHA256.HashData(applied)).ToLowerInvariant(),
            pauseHistory = Convert.ToBase64String(history)
        };
    }
}
