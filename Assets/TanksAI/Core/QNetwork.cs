using System;
using System.Collections.Generic;
using System.IO;
using System.Numerics;
using System.Threading;

namespace TanksAI.Core
{
    public static class BinaryArrays
    {
        public static void Write(BinaryWriter w, float[] a) { w.Write(a.Length); foreach (float v in a) w.Write(v); }
        public static void Read(BinaryReader r, float[] a)
        {
            if (r.ReadInt32() != a.Length) throw new InvalidDataException("Некорректный размер блока параметров checkpoint.");
            ReadValues(r, a, default);
        }
        internal static void ReadValues(BinaryReader reader, float[] values, CancellationToken cancellationToken)
        {
            for (int i = 0; i < values.Length; i++)
            {
                if ((i & 4095) == 0) cancellationToken.ThrowIfCancellationRequested();
                values[i] = reader.ReadSingle();
                if (!ExperimentSettings.Finite(values[i])) throw new InvalidDataException("Параметр checkpoint не является конечным числом.");
            }
        }
        internal static void Skip(BinaryReader r, int length, byte[] buffer, CancellationToken cancellationToken)
        {
            if (r.ReadInt32() != length) throw new InvalidDataException("Некорректный размер блока параметров checkpoint.");
            int remaining = checked(length * sizeof(float));
            while (remaining > 0)
            {
                cancellationToken.ThrowIfCancellationRequested();
                int read = r.Read(buffer, 0, Math.Min(remaining, buffer.Length));
                if (read == 0) throw new EndOfStreamException();
                remaining -= read;
            }
        }
    }
    public sealed class Parameters
    {
        public readonly float[] Value, Gradient, FirstMoment, SecondMoment;
        public Parameters(int length) : this(length, true) { }
        internal Parameters(int length, bool training)
        {
            Value = new float[length];
            if (!training) return;
            Gradient = new float[length];
            FirstMoment = new float[length];
            SecondMoment = new float[length];
        }
        public void Write(BinaryWriter w) { BinaryArrays.Write(w, Value); BinaryArrays.Write(w, FirstMoment); BinaryArrays.Write(w, SecondMoment); }
        public void Read(BinaryReader r) { BinaryArrays.Read(r, Value); BinaryArrays.Read(r, FirstMoment); BinaryArrays.Read(r, SecondMoment); }
    }
    internal sealed class DenseLayer
    {
        public readonly int InputSize, OutputSize;
        public readonly Parameters Mean, Sigma;
        public readonly float[] Output, InputGradient;
        private readonly float[] effective, noise, inputNoise, outputNoise;
        private float[] input;
        private readonly bool hidden;
        private readonly ActivationKind activation;
        private bool usingNoise;
        internal float[] Weights => usingNoise ? effective : Mean.Value;
        internal float[] Noise => usingNoise ? noise : null;
        public DenseLayer(int inputSize, int outputSize, bool hidden, bool noisy, ActivationKind activation, float sigma, RandomSource rng)
        {
            InputSize = inputSize; OutputSize = outputSize; this.hidden = hidden; this.activation = activation;
            Output = new float[outputSize];
            Mean = new Parameters(inputSize * outputSize + outputSize, rng != null);
            if (rng == null) return;
            if (noisy) Sigma = new Parameters(Mean.Value.Length);
            InputGradient = new float[inputSize]; effective = new float[Mean.Value.Length];
            noise = new float[Mean.Value.Length]; inputNoise = new float[inputSize]; outputNoise = new float[outputSize];
            float scale = (float)Math.Sqrt((hidden && activation != ActivationKind.Tanh ? 2.0 : 1.0) / inputSize);
            for (int i = 0; i < inputSize * outputSize; i++) Mean.Value[i] = rng.Normal() * scale;
            if (noisy)
            {
                for (int i = 0; i < inputSize * outputSize; i++) Sigma.Value[i] = sigma / (float)Math.Sqrt(inputSize);
                for (int i = inputSize * outputSize; i < Sigma.Value.Length; i++) Sigma.Value[i] = sigma / (float)Math.Sqrt(outputSize);
            }
        }
        private static float Factor(float x) { return Math.Sign(x) * (float)Math.Sqrt(Math.Abs(x)); }
        public void ResetNoise(RandomSource rng, bool enabled)
        {
            usingNoise = Sigma != null && enabled;
            if (!usingNoise) return;
            for (int i = 0; i < InputSize; i++) inputNoise[i] = Factor(rng.Normal());
            for (int o = 0; o < OutputSize; o++) outputNoise[o] = Factor(rng.Normal());
            for (int o = 0; o < OutputSize; o++)
            {
                for (int i = 0; i < InputSize; i++) noise[o * InputSize + i] = outputNoise[o] * inputNoise[i];
                noise[InputSize * OutputSize + o] = outputNoise[o];
            }
            Refresh();
        }
        public void Refresh() { if (usingNoise) for (int i = 0; i < effective.Length; i++) effective[i] = Mean.Value[i] + Sigma.Value[i] * noise[i]; }
        // Для 38 входов оставляем четыре векторные группы и шесть последовательных сложений.
        private float[] Forward38(float[] x, float[] weights)
        {
            var a = new Vector<float>(x, 0);
            var b = new Vector<float>(x, 8);
            var c = new Vector<float>(x, 16);
            var d = new Vector<float>(x, 24);
            float e = x[32], f = x[33], g = x[34], h = x[35], j = x[36], k = x[37];
            for (int o = 0; o < OutputSize; o++)
            {
                int offset = o * 38;
                float sum = weights[38 * OutputSize + o];
                var v = Vector<float>.Zero;
                v += a * new Vector<float>(weights, offset);
                v += b * new Vector<float>(weights, offset + 8);
                v += c * new Vector<float>(weights, offset + 16);
                v += d * new Vector<float>(weights, offset + 24);
                sum += Vector.Dot(v, Vector<float>.One);
                sum += e * weights[offset + 32];
                sum += f * weights[offset + 33];
                sum += g * weights[offset + 34];
                sum += h * weights[offset + 35];
                sum += j * weights[offset + 36];
                sum += k * weights[offset + 37];
                Output[o] = sum >= 0 ? sum : 0;
            }
            return Output;
        }
        public float[] Forward(float[] x)
        {
            input = x; var weights = Weights; int vectorWidth = Vector<float>.Count;
            if (InputSize == 38 && vectorWidth == 8 && Vector.IsHardwareAccelerated && hidden && activation == ActivationKind.Relu && Sigma == null)
                return Forward38(x, weights);
            for (int o = 0; o < OutputSize; o++)
            {
                int offset = o * InputSize, i = 0; float sum = weights[InputSize * OutputSize + o];
                if (Vector.IsHardwareAccelerated)
                {
                    var v = Vector<float>.Zero;
                    for (; i <= InputSize - vectorWidth; i += vectorWidth) v += new Vector<float>(x, i) * new Vector<float>(weights, offset + i);
                    sum += Vector.Dot(v, Vector<float>.One);
                }
                for (; i < InputSize; i++) sum += x[i] * weights[offset + i];
                Output[o] = !hidden ? sum : activation == ActivationKind.Tanh ? (float)Math.Tanh(sum) : sum >= 0 ? sum : activation == ActivationKind.LeakyRelu ? sum * 0.01f : 0;
            }
            return Output;
        }
        // Первому слою не нужен dX. Колонки 30 и 31 есть в двух векторах.
        // Оба читаем до обеих записей, поэтому в эти колонки попадут одинаковые биты.
        private float[] Backward38(float[] upstream, float[] gradient)
        {
            var a = new Vector<float>(input, 0);
            var b = new Vector<float>(input, 8);
            var c = new Vector<float>(input, 16);
            var d = new Vector<float>(input, 24);
            var e = new Vector<float>(input, 30);
            for (int o = 0; o < OutputSize; o++)
            {
                float derivative = Output[o] > 0 ? 1 : 0;
                float g = upstream[o] * derivative;
                int p = 38 * o;
                var scale = new Vector<float>(g);
                (new Vector<float>(gradient, p) + scale * a).CopyTo(gradient, p);
                (new Vector<float>(gradient, p + 8) + scale * b).CopyTo(gradient, p + 8);
                (new Vector<float>(gradient, p + 16) + scale * c).CopyTo(gradient, p + 16);
                var penultimate = new Vector<float>(gradient, p + 24) + scale * d;
                var last = new Vector<float>(gradient, p + 30) + scale * e;
                penultimate.CopyTo(gradient, p + 24);
                last.CopyTo(gradient, p + 30);
                gradient[38 * OutputSize + o] += g;
            }
            return null;
        }
        public float[] Backward(float[] upstream) => Backward(upstream, true);
        internal float[] Backward(float[] upstream, bool needInputGradient)
        {
            if (needInputGradient) Array.Clear(InputGradient, 0, InputGradient.Length);
            var weights = Weights;
            var gradient = Mean.Gradient;
            if (InputSize == 38 && Vector<float>.Count == 8 && Vector.IsHardwareAccelerated && hidden && activation == ActivationKind.Relu && Sigma == null && !needInputGradient)
                return Backward38(upstream, gradient);
            int width = Vector<float>.Count;
            bool vectorize = !usingNoise && Vector.IsHardwareAccelerated && InputSize >= width;
            for (int o = 0; o < OutputSize; o++)
            {
                float derivative = !hidden ? 1 : activation == ActivationKind.Tanh ? 1 - Output[o] * Output[o] : Output[o] > 0 ? 1 : activation == ActivationKind.LeakyRelu ? 0.01f : 0;
                float g = upstream[o] * derivative; int offset = o * InputSize;
                int i = 0;
                if (vectorize)
                {
                    // Соседние столбцы независимы. Умножение и сложение раздельные, порядок суммирования по o прежний.
                    var scale = new Vector<float>(g);
                    for (; i <= InputSize - width; i += width)
                    {
                        int p = offset + i;
                        var dw = scale * new Vector<float>(input, i);
                        (new Vector<float>(gradient, p) + dw).CopyTo(gradient, p);
                        if (needInputGradient)
                        {
                            var dx = scale * new Vector<float>(weights, p);
                            (new Vector<float>(InputGradient, i) + dx).CopyTo(InputGradient, i);
                        }
                    }
                }
                for (; i < InputSize; i++)
                {
                    int p = offset + i; float dw = g * input[i]; gradient[p] += dw;
                    if (usingNoise) Sigma.Gradient[p] += dw * noise[p];
                    if (needInputGradient) InputGradient[i] += g * weights[p];
                }
                int bias = InputSize * OutputSize + o; gradient[bias] += g;
                if (usingNoise) Sigma.Gradient[bias] += g * noise[bias];
            }
            return needInputGradient ? InputGradient : null;
        }
    }
    public sealed class QNetwork
    {
        private readonly List<DenseLayer> all = new List<DenseLayer>(), trunk = new List<DenseLayer>();
        private readonly List<Parameters> parameters = new List<Parameters>();
        private readonly DenseLayer value, advantage;
        private readonly float[] q, qGradient, valueGradient = new float[1], advantageGradient, sharedGradient;
        private long adamStep;
        internal IReadOnlyList<DenseLayer> Layers => all;
        public IReadOnlyList<Parameters> ParameterBlocks { get { return parameters; } }
        public int ParameterCount { get; private set; }
        public int ActionCount { get { return q.Length; } }
        public long Updates { get { return adamStep; } }
        public QNetwork(ExperimentSettings s, RandomSource rng) : this(s, rng ?? throw new ArgumentNullException(nameof(rng)), s.ObservationSize) { }
        private QNetwork(ExperimentSettings s, RandomSource rng, int input)
        {
            foreach (int h in s.HiddenLayers) { var layer = new DenseLayer(input, h, true, s.Noisy, s.Activation, s.NoiseSigma, rng); trunk.Add(layer); all.Add(layer); input = h; }
            advantage = new DenseLayer(input, s.ActionCount, false, s.Noisy, s.Activation, s.NoiseSigma, rng); all.Add(advantage);
            if (s.Dueling) { value = new DenseLayer(input, 1, false, s.Noisy, s.Activation, s.NoiseSigma, rng); all.Add(value); }
            q = new float[s.ActionCount];
            if (rng != null)
            {
                qGradient = new float[q.Length]; advantageGradient = new float[q.Length]; sharedGradient = new float[input];
            }
            foreach (var l in all) { parameters.Add(l.Mean); if (l.Sigma != null) parameters.Add(l.Sigma); }
            foreach (var p in parameters) ParameterCount += p.Value.Length;
        }
        public void ResetNoise(RandomSource rng, bool enabled) { foreach (var l in all) l.ResetNoise(rng, enabled); }
        public float[] Forward(float[] input)
        {
            foreach (var l in trunk) input = l.Forward(input);
            var a = advantage.Forward(input); float v = value != null ? value.Forward(input)[0] : 0, mean = 0;
            if (value != null) { for (int i = 0; i < a.Length; i++) mean += a[i]; mean /= a.Length; }
            for (int i = 0; i < q.Length; i++) q[i] = v + a[i] - mean;
            return q;
        }
        public static int ArgMax(float[] values)
        { int best = 0; for (int i = 1; i < values.Length; i++) if (values[i] > values[best]) best = i; return best; }
        public void ZeroGradients() { foreach (var p in parameters) Array.Clear(p.Gradient, 0, p.Gradient.Length); }
        public void BackwardAction(int action, float derivative)
        {
            Array.Clear(qGradient, 0, qGradient.Length); qGradient[action] = derivative; Backward(qGradient);
        }
        public void Backward(float[] derivatives)
        {
            float sum = 0; foreach (float g in derivatives) sum += g;
            for (int i = 0; i < derivatives.Length; i++) advantageGradient[i] = derivatives[i] - (value != null ? sum / derivatives.Length : 0);
            var gShared = advantage.Backward(advantageGradient); Array.Copy(gShared, sharedGradient, gShared.Length);
            if (value != null) { valueGradient[0] = sum; var gv = value.Backward(valueGradient); for (int i = 0; i < gv.Length; i++) sharedGradient[i] += gv[i]; }
            // У первого слоя нет обучаемого предшественника, которому нужен градиент наблюдения.
            gShared = sharedGradient;
            for (int i = trunk.Count - 1; i >= 0; i--) gShared = trunk[i].Backward(gShared, i != 0);
        }
        public void Optimize(float learningRate, float clip)
        {
            double norm = 0; foreach (var p in parameters) foreach (float g in p.Gradient) norm += (double)g * g;
            if (double.IsNaN(norm) || double.IsInfinity(norm)) throw new ArithmeticException("Градиент не является конечным числом.");
            float scale = (float)Math.Min(1, clip / (Math.Sqrt(norm) + 1e-12)); adamStep++;
            double correction1 = 1 - Math.Pow(0.9, adamStep), correction2 = 1 - Math.Pow(0.999, adamStep);
            var scales = new Vector<float>(scale);
            var rates = new Vector<float>(learningRate);
            var c1 = new Vector<double>(correction1);
            var c2 = new Vector<double>(correction2);
            var epsilon = new Vector<double>(1e-8);
            int width = Vector<float>.Count;
            foreach (var p in parameters)
            {
                int i = 0;
                if (Vector.IsHardwareAccelerated)
                {
                    for (; i <= p.Value.Length - width; i += width)
                    {
                        var g = new Vector<float>(p.Gradient, i) * scales;
                        var first = new Vector<float>(0.9f) * new Vector<float>(p.FirstMoment, i) + new Vector<float>(0.1f) * g;
                        var second = new Vector<float>(0.999f) * new Vector<float>(p.SecondMoment, i) + new Vector<float>(0.001f) * g * g;

                        // Как в скалярной формуле, поправка вычисляется в double и округляется до умножения на скорость.
                        Vector.Widen(first, out var firstLo, out var firstHi);
                        Vector.Widen(second, out var secondLo, out var secondHi);
                        var lo = (firstLo / c1) / (Vector.SquareRoot(secondLo / c2) + epsilon);
                        var hi = (firstHi / c1) / (Vector.SquareRoot(secondHi / c2) + epsilon);
                        var delta = rates * Vector.Narrow(lo, hi);
                        var next = new Vector<float>(p.Value, i) - delta;

                        // При ошибке повторяем всю незаписанную группу по одному параметру до первого сбоя.
                        if (!Vector.LessThanOrEqualAll(Vector.Abs(next), new Vector<float>(float.MaxValue))) break;
                        first.CopyTo(p.FirstMoment, i);
                        second.CopyTo(p.SecondMoment, i);
                        next.CopyTo(p.Value, i);
                    }
                }
                for (; i < p.Value.Length; i++)
                {
                    float g = p.Gradient[i] * scale;
                    p.FirstMoment[i] = 0.9f * p.FirstMoment[i] + 0.1f * g;
                    p.SecondMoment[i] = 0.999f * p.SecondMoment[i] + 0.001f * g * g;
                    p.Value[i] -= learningRate * (float)((p.FirstMoment[i] / correction1) / (Math.Sqrt(p.SecondMoment[i] / correction2) + 1e-8));
                    if (!ExperimentSettings.Finite(p.Value[i])) throw new ArithmeticException("Параметр сети не является конечным числом.");
                }
            }
            foreach (var l in all) l.Refresh();
        }
        public void CopyWeightsFrom(QNetwork source, float tau = 1)
        {
            if (source.parameters.Count != parameters.Count) throw new ArgumentException("Network shape mismatch.");
            for (int b = 0; b < parameters.Count; b++)
            {
                var dst = parameters[b].Value; var src = source.parameters[b].Value;
                if (dst.Length != src.Length) throw new ArgumentException("Network shape mismatch.");
                for (int i = 0; i < dst.Length; i++) dst[i] = tau == 1 ? src[i] : tau * src[i] + (1 - tau) * dst[i];
            }
            foreach (var l in all) l.Refresh();
        }
        public void Write(BinaryWriter w) { w.Write(adamStep); w.Write(parameters.Count); foreach (var p in parameters) p.Write(w); }
        public void Read(BinaryReader r)
        { adamStep = r.ReadInt64(); if (r.ReadInt32() != parameters.Count) throw new InvalidDataException("Network shape mismatch."); foreach (var p in parameters) p.Read(r); }
        internal static QNetwork ReadEvaluationWeights(ExperimentSettings settings, BinaryReader reader, CancellationToken cancellationToken, out int observationSize)
        {
            cancellationToken.ThrowIfCancellationRequested();
            if (reader.ReadInt64() < 0) throw new InvalidDataException("Некорректный шаг Adam в checkpoint.");
            int storedBlocks = reader.ReadInt32();
            int firstBlockSize = reader.ReadInt32();
            int firstLayerSize = settings.HiddenLayers[0];
            observationSize = firstBlockSize / firstLayerSize - 1;
            if (firstBlockSize % firstLayerSize != 0 || observationSize < 1 || observationSize > 8192)
                throw new InvalidDataException("Некорректный размер входа сохранённой сети.");
            var network = new QNetwork(settings, null, observationSize);
            int layers = network.parameters.Count;
            int hiddenLayers = settings.HiddenLayers.Length;
            // В checkpoint v1 встречаются шумовые блоки только у выходных слоёв и у всех слоёв.
            bool noisyHiddenLayers = settings.Noisy && storedBlocks == 2 * layers;
            int noisyLayers = !settings.Noisy ? 0 : noisyHiddenLayers ? layers : layers - hiddenLayers;
            if (storedBlocks != layers + noisyLayers) throw new InvalidDataException("Структура весов checkpoint не соответствует настройкам модели.");

            var buffer = new byte[8192];
            for (int i = 0; i < layers; i++)
            {
                cancellationToken.ThrowIfCancellationRequested();
                var weights = network.parameters[i].Value;
                if (i > 0 && reader.ReadInt32() != weights.Length)
                    throw new InvalidDataException("Размер слоя сохранённой сети не соответствует настройкам модели.");
                BinaryArrays.ReadValues(reader, weights, cancellationToken);
                bool hasSigma = settings.Noisy && (noisyHiddenLayers || i >= hiddenLayers);
                int arraysToSkip = hasSigma ? 5 : 2; // Два момента Adam для весов, при наличии также Sigma и её моменты.
                for (int j = 0; j < arraysToSkip; j++) BinaryArrays.Skip(reader, weights.Length, buffer, cancellationToken);
            }
            return network;
        }
    }
}
