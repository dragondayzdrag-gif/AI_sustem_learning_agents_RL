using System;
using System.IO;
using TanksAI.Core;

internal sealed record TransferBatchPlan(string Name, int InitialSize, int FinalSize)
{
    private const string Prefix = "blame-batch-v1:";
    public const int SwitchStep = 41_472;

    public static TransferBatchPlan Resolve(ExperimentSettings settings, int? replayDrawsPerStep)
    {
        string notes = settings.Notes;
        if (notes == null || !notes.StartsWith(Prefix, StringComparison.Ordinal)) return null;
        var plan = notes switch
        {
            Prefix + "16-32" => new TransferBatchPlan("16-32", 16, 32),
            Prefix + "32-16" => new TransferBatchPlan("32-16", 32, 16),
            _ => throw new InvalidDataException("Неизвестный план blame-batch-v1 в Notes.")
        };
        if (settings.BatchSize != plan.InitialSize)
            throw new InvalidDataException("BatchSize должен совпадать с первым размером пакета в blame-batch-v1.");
        if (settings.Device != TrainingDevice.CPU || settings.Noisy || replayDrawsPerStep != 32 ||
            settings.GradientSteps != 1 || settings.TrainEvery != 4 || settings.WarmupSteps != 1028 || settings.NStep != 3)
            throw new InvalidDataException("Для blame-batch-v1 нужны CPU, Noisy=false, --replay-draws-per-step 32, GradientSteps=1, TrainEvery=4, WarmupSteps=1028 и NStep=3.");
        return plan;
    }

    // Step увеличивает счётчик перед обновлением сети. На самом шаге 41 472 ещё действует первый размер.
    public int SizeForNextStep(long completedSteps) => completedSteps < SwitchStep ? InitialSize : FinalSize;
}
