using System;
using System.Globalization;
using System.IO;
using System.Reflection;
using TanksAI.Core;

// Сверяет оценки и действия реально загруженной сети с ответами исходной политики.
internal static class VerifyPlaybackPolicy
{
    private static float ReadFinite(BinaryReader reader)
    {
        float value = reader.ReadSingle();
        if (float.IsNaN(value) || float.IsInfinity(value))
            throw new InvalidDataException("Нечисловое значение в наблюдении или эталонном выходе.");
        return value;
    }

    public static int Main(string[] args)
    {
        CultureInfo.CurrentCulture = CultureInfo.InvariantCulture;
        if (args.Length != 3) throw new ArgumentException("Нужны база, ID весов и файл исходных проб.");
        using (var db = new ExperimentRepository(args[0], true))
        using (var file = File.OpenRead(args[2]))
        using (var input = new BinaryReader(file))
        {
            var view = db.LoadCheckpointPlayback(args[1]);
            const BindingFlags fields = BindingFlags.Instance | BindingFlags.NonPublic;
            var network = (QNetwork)typeof(CheckpointPlayback).GetField("network", fields).GetValue(view);
            var rules = typeof(CheckpointPlayback).GetField("arenaRules", fields).GetValue(view);
            var map = rules.GetType().GetMethod("MapAction");
            int version = input.ReadInt32(), count = input.ReadInt32();
            int inputs = input.ReadInt32(), outputs = input.ReadInt32();
            if (version != 1 || count != 384 || inputs != 38 || outputs != 4 ||
                file.Length != 16L + count * (inputs + outputs + 1L) * 4)
                throw new InvalidDataException("Заголовок или длина файла не соответствует протоколу 008.");
            for (int action = 0; action < outputs; ++action)
                if ((int)map.Invoke(rules, new object[] { action }) != action)
                    throw new InvalidDataException("Порядок игровых действий отличается от исходной политики.");

            var observation = new float[inputs];
            var reference = new float[outputs];
            double maxError = 0;
            for (int sample = 0; sample < count; ++sample)
            {
                for (int i = 0; i < inputs; ++i) observation[i] = ReadFinite(input);
                for (int i = 0; i < outputs; ++i) reference[i] = ReadFinite(input);
                int expected = input.ReadInt32();
                var actual = network.Forward(observation);
                if (actual.Length != outputs || QNetwork.ArgMax(reference) != expected || QNetwork.ArgMax(actual) != expected)
                    throw new InvalidDataException($"Проба {sample}: расходится жадное действие.");
                for (int i = 0; i < outputs; ++i)
                {
                    double error = Math.Abs((double)actual[i] - reference[i]);
                    double tolerance = 0.00001 + 0.0001 * Math.Abs(reference[i]);
                    if (double.IsNaN(error) || error > tolerance)
                        throw new InvalidDataException($"Проба {sample}, действие {i}: {actual[i]:R} вместо {reference[i]:R}.");
                    maxError = Math.Max(maxError, error);
                }
            }
            Console.WriteLine($"PASS checkpoint={args[1]} probes={count} actions_equal={count} max_abs_error={maxError:R}");
        }
        return 0;
    }
}
