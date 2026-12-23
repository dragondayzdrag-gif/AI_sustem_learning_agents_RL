using System.Numerics;
using System.Reflection;
using System.Runtime.CompilerServices;
using TanksAI.Core;

internal static partial class TransferTests
{
    // Умножение в эталоне всегда округляется до сложения, включая накопление по примерам.
    [MethodImpl(MethodImplOptions.NoInlining)]
    private static float ScalarProduct(float a, float b) => a * b;

    private static void VerifyGradientParity()
    {
        int w = Vector<float>.Count, cases = 0, compared = 0;
        (SensorKind Sensor, int[] Shape)[] shapes =
        [
            (SensorKind.Coordinates, [4]), (SensorKind.Coordinates, [w]), (SensorKind.Coordinates, [w + 1]),
            (SensorKind.Lidar, [w - 1, w, w + 1]), (SensorKind.Lidar, [2 * w - 1, 2 * w, 2 * w + 1]),
            (SensorKind.Lidar, [64, 64]), (SensorKind.Lidar, [40, 64]),
            (SensorKind.Lidar, [104]), (SensorKind.Lidar, [160])
        ];
        foreach (var (sensor, shape) in shapes)
        foreach (var activation in Enum.GetValues<ActivationKind>())
        foreach (bool noisy in new[] { false, true })
        foreach (bool dueling in new[] { false, true })
        {
            var settings = Profile();
            settings.HiddenLayers = shape;
            settings.Activation = activation;
            settings.Noisy = noisy;
            settings.Dueling = dueling;
            settings.Sensor = sensor;
            if (sensor == SensorKind.Lidar)
                Check(settings.ObservationSize == 38, "Для проверки градиентов Lidar требуется 38 входов.");
            var rng = new RandomSource(402);
            var net = new QNetwork(settings, rng);
            var expected = net.ParameterBlocks.Select(p => new float[p.Value.Length]).ToArray();

            // Из сети берём только состояние прямого прохода. Все градиенты вычисляем отдельно.
            const BindingFlags flags = BindingFlags.Instance | BindingFlags.NonPublic;
            var layers = ((IEnumerable<object>)typeof(QNetwork).GetProperty("Layers", flags).GetValue(net)).ToArray();
            var type = layers[0].GetType();
            var outputs = layers.Select(layer => (float[])type.GetField("Output").GetValue(layer)).ToArray();
            var weights = type.GetProperty("Weights", flags);
            var noise = type.GetProperty("Noise", flags);

            float[] ScalarLayer(int index, float[] input, float[] upstream)
            {
                var weight = (float[])weights.GetValue(layers[index]);
                var perturbation = (float[])noise.GetValue(layers[index]);
                int block = index * (noisy ? 2 : 1);
                var local = new float[upstream.Length];
                for (int o = 0; o < local.Length; o++)
                {
                    float y = outputs[index][o];
                    float slope = index >= shape.Length ? 1f : activation switch
                    {
                        ActivationKind.Tanh => 1f - ScalarProduct(y, y),
                        ActivationKind.Relu => y > 0 ? 1f : 0f,
                        ActivationKind.LeakyRelu => y > 0 ? 1f : 0.01f,
                        _ => throw new ArgumentOutOfRangeException()
                    };
                    local[o] = ScalarProduct(upstream[o], slope);
                    Accumulate(input.Length * local.Length + o, local[o]);
                }

                // Один столбец целиком за раз, с сохранением порядка суммы по выходам.
                var previous = new float[input.Length];
                for (int i = 0; i < input.Length; i++)
                for (int o = 0; o < local.Length; o++)
                {
                    int p = o * input.Length + i;
                    Accumulate(p, ScalarProduct(local[o], input[i]));
                    previous[i] += ScalarProduct(local[o], weight[p]);
                }
                return previous;

                void Accumulate(int p, float gradient)
                {
                    expected[block][p] += gradient;
                    if (perturbation != null) expected[block + 1][p] += ScalarProduct(gradient, perturbation[p]);
                }
            }

            float[] Sample(int n) => Enumerable.Range(0, n).Select(_ => rng.Uniform(-1f, 1f)).ToArray();
            var a = Sample(settings.ObservationSize);
            var b = Sample(settings.ObservationSize);
            var derivatives = Sample(net.ActionCount);
            net.ResetNoise(rng, noisy);
            net.ZeroGradients();
            for (int example = 0; example < 4; example++)
            {
                // Первые два примера идентичны. Потом отключаем шум и снова включаем без сброса градиентов.
                if (example >= 2) net.ResetNoise(rng, noisy && example == 3);
                var input = example == 2 ? b : a;
                net.Forward(input);
                var delta = example == 2 ? new float[net.ActionCount] : derivatives;
                if (example == 2) delta[1] = -0.371f;
                float sum = 0f;
                foreach (float d in delta) sum += d;
                float mean = dueling ? sum / delta.Length : 0f;
                float[] hidden = outputs[shape.Length - 1];
                var shared = ScalarLayer(shape.Length, hidden, delta.Select(d => d - mean).ToArray());
                if (dueling)
                {
                    var value = ScalarLayer(shape.Length + 1, hidden, [sum]);
                    for (int i = 0; i < shared.Length; i++) shared[i] += value[i];
                }
                for (int h = shape.Length - 1; h >= 0; h--)
                    shared = ScalarLayer(h, h == 0 ? input : outputs[h - 1], shared);

                if (example == 2) net.BackwardAction(1, delta[1]);
                else net.Backward(delta);
                for (int k = 0; k < expected.Length; k++)
                {
                    float[] actual = net.ParameterBlocks[k].Gradient;
                    for (int p = 0; p < actual.Length; p++)
                    {
                        int want = BitConverter.SingleToInt32Bits(expected[k][p]);
                        int got = BitConverter.SingleToInt32Bits(actual[p]);
                        if (want != got) throw new InvalidOperationException(
                            $"Градиент {string.Join(",", shape)} {activation} Noisy={noisy} Dueling={dueling} " +
                            $"пример {example}, блок {k}, параметр {p}: {got:X8} вместо {want:X8}.");
                        compared++;
                    }
                }
            }
            cases++;
        }
        Console.WriteLine($"Градиенты совпали побитно. Сетей {cases}, примеров на сеть 4, сравнений {compared}, SIMD {Vector.IsHardwareAccelerated}, ширина {w}.");
    }
}
