using System.Numerics;
using TanksAI.Core;

internal static partial class TransferTests
{
    private static void VerifyAdamParity()
    {
        int width = Vector<float>.Count;
        var settings = Profile();
        settings.Sensor = SensorKind.Lidar;
        settings.HiddenLayers = [width + 1];
        var net = new QNetwork(settings, new RandomSource(307));
        var reference = new QNetwork(settings, new RandomSource(307)).ParameterBlocks;
        int length = reference[0].Value.Length;
        Check(length > 2 * width && length % width != 0, "Для Adam нужны две полные группы и хвост.");

        const float rate = 0.003f, tightClip = 0.1f, looseClip = 1000;
        var rng = new RandomSource(123);
        int updates = 0;

        // Скалярный эталон. При сбое моменты ошибочного параметра уже изменены, у следующих ещё нет.
        bool ScalarStep(float clip)
        {
            double norm = 0;
            foreach (var p in reference)
                foreach (float g in p.Gradient) norm += (double)g * g;
            if (!double.IsFinite(norm)) return false;
            float scale = (float)Math.Min(1, clip / (Math.Sqrt(norm) + 1e-12));
            Check((scale < 1) == (clip == tightClip), "Неверно выбран предел нормы для проверки Adam.");
            updates++;
            double c1 = 1 - Math.Pow(0.9, updates), c2 = 1 - Math.Pow(0.999, updates);
            foreach (var p in reference)
            for (int i = 0; i < p.Value.Length; i++)
            {
                float g = ScalarProduct(p.Gradient[i], scale);
                float m = ScalarProduct(0.9f, p.FirstMoment[i]) + ScalarProduct(0.1f, g);
                float v = ScalarProduct(0.999f, p.SecondMoment[i]) + ScalarProduct(ScalarProduct(0.001f, g), g);
                p.FirstMoment[i] = m;
                p.SecondMoment[i] = v;
                float delta = (float)((m / c1) / (Math.Sqrt(v / c2) + 1e-8));
                p.Value[i] -= ScalarProduct(rate, delta);
                if (!float.IsFinite(p.Value[i])) return false;
            }
            return true;
        }

        void Step(float clip, bool badGradient = false, bool badWeight = false)
        {
            for (int b = 0; b < reference.Count; b++)
                for (int i = 0; i < reference[b].Gradient.Length; i++)
                    reference[b].Gradient[i] = net.ParameterBlocks[b].Gradient[i] = rng.Uniform(-2, 2);
            int mid = width + width / 2;
            if (badGradient) reference[0].Gradient[mid] = net.ParameterBlocks[0].Gradient[mid] = float.PositiveInfinity;
            if (badWeight) reference[0].Value[mid] = net.ParameterBlocks[0].Value[mid] = float.NaN;

            bool expected = ScalarStep(clip);
            bool success = true;
            try { net.Optimize(rate, clip); }
            catch (ArithmeticException) { success = false; }
            Check(expected == !(badGradient || badWeight) && success == expected && net.Updates == updates,
                "Adam изменил момент отказа или счётчик обновлений.");
            for (int b = 0; b < reference.Count; b++)
            {
                var want = reference[b];
                var got = net.ParameterBlocks[b];
                void CompareBits(float[] expectedValues, float[] actualValues, string name)
                {
                    for (int i = 0; i < expectedValues.Length; i++)
                        if (BitConverter.SingleToInt32Bits(expectedValues[i]) != BitConverter.SingleToInt32Bits(actualValues[i]))
                            throw new InvalidOperationException($"Adam, шаг {updates}, блок {b}, параметр {i}, {name}.");
                }
                CompareBits(want.Value, got.Value, "вес");
                CompareBits(want.FirstMoment, got.FirstMoment, "первый момент");
                CompareBits(want.SecondMoment, got.SecondMoment, "второй момент");
            }
        }

        Step(looseClip);
        Step(tightClip);
        Step(looseClip, badGradient: true);
        Step(tightClip, badWeight: true);
        Console.WriteLine($"Веса и моменты Adam совпали побитно. SIMD {Vector.IsHardwareAccelerated}, ширина {width}.");
    }
}
