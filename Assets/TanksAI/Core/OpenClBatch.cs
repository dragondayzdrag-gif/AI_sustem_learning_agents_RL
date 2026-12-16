using System;

namespace TanksAI.Core
{
    // Один комплект буферов и заранее связанных ядер на весь запуск.
    // Состояния идут по строкам. Для Double DQN после текущих строк идут следующие.
    internal sealed class OpenClBatch : IDisposable
    {
        private readonly OpenClDevice device;
        private readonly IntPtr input, samples, onlineWeights, targetWeights, gradients, errors;
        private readonly int batch, hiddenCount, dimension, actionCount;
        private readonly bool dueling;
        private readonly float[] inputData, sampleData, weightData;
        internal string DeviceName => device.Name;

        internal OpenClBatch(ExperimentSettings settings)
        {
            batch = settings.BatchSize;
            dimension = settings.ObservationSize;
            hiddenCount = settings.HiddenLayers.Length;
            dueling = settings.Dueling;
            actionCount = settings.ActionCount;
            int heads = actionCount + (dueling ? 1 : 0);
            var sizes = new int[hiddenCount + 2];
            sizes[0] = dimension;
            settings.HiddenLayers.CopyTo(sizes, 1);
            sizes[hiddenCount + 1] = heads;
            var offsets = new int[hiddenCount + 1];
            int total = 0;
            for (int i = 0; i <= hiddenCount; i++)
            {
                offsets[i] = total;
                total = checked(total + (sizes[i] + 1) * sizes[i + 1]);
            }
            weightData = new float[total];
            inputData = new float[2 * batch * dimension];
            sampleData = new float[4 * batch];
            device = new OpenClDevice(Source);
            try
            {
                input = device.Allocate(inputData.Length);
                samples = device.Allocate(sampleData.Length);
                onlineWeights = device.Allocate(total);
                targetWeights = device.Allocate(total);
                gradients = device.Allocate(total);
                errors = device.Allocate(batch);

                int onlineRows = settings.DoubleDqn ? batch * 2 : batch;
                var outputs = new IntPtr[sizes.Length];
                var deltas = new IntPtr[sizes.Length];
                outputs[0] = input;
                IntPtr targetInput = input;
                for (int i = 0; i <= hiddenCount; i++)
                {
                    int n = sizes[i], m = sizes[i + 1];
                    int activation = i == hiddenCount ? -1 : (int)settings.Activation;
                    outputs[i + 1] = device.Allocate(onlineRows * m);
                    deltas[i + 1] = device.Allocate(batch * m);
                    var targetOutput = device.Allocate(batch * m);
                    device.Schedule("dense", onlineRows * m, outputs[i], onlineWeights, outputs[i + 1], n, m, activation, offsets[i], 0);
                    device.Schedule("dense", batch * m, targetInput, targetWeights, targetOutput, n, m, activation, offsets[i], i == 0 ? batch * n : 0);
                    targetInput = targetOutput;
                }
                device.Schedule("td_delta", batch, outputs[hiddenCount + 1], targetInput, samples, errors, deltas[hiddenCount + 1],
                    batch, actionCount, dueling ? 1 : 0, settings.DoubleDqn ? 1 : 0, settings.HuberDelta);
                for (int i = hiddenCount; i >= 0; i--)
                {
                    int n = sizes[i], m = sizes[i + 1];
                    device.Schedule("gradient", (n + 1) * m, outputs[i], deltas[i + 1], gradients, batch, n, m, offsets[i]);
                    if (i > 0) device.Schedule("propagate", batch * n, outputs[i], onlineWeights, deltas[i + 1], deltas[i],
                        n, m, (int)settings.Activation, offsets[i]);
                }
            }
            catch { device.Dispose(); throw; }
        }

        // У последнего слоя объединяем advantage и value в одну матрицу с общим хвостом смещений.
        // Шум генерирует тот же RNG, что и на CPU. Производная по sigma равна dW * noise.
        private void Transfer(QNetwork network, bool unpack)
        {
            int offset = 0;
            var layers = network.Layers;
            for (int i = 0; i < layers.Count; i++)
            {
                var layer = layers[i];
                int n = layer.InputSize, m = layer.OutputSize;
                int weights = n * m;
                int bias = offset + weights + (dueling && i == hiddenCount ? n : 0);
                if (dueling && i > hiddenCount) bias += layers[hiddenCount].OutputSize;
                if (unpack)
                {
                    var g = layer.Mean.Gradient;
                    Array.Copy(weightData, offset, g, 0, weights);
                    Array.Copy(weightData, bias, g, weights, m);
                    if (layer.Sigma != null)
                    {
                        var noise = layer.Noise;
                        var sigma = layer.Sigma.Gradient;
                        for (int j = 0; j < g.Length; j++) sigma[j] = noise == null ? 0 : g[j] * noise[j];
                    }
                }
                else
                {
                    Array.Copy(layer.Weights, 0, weightData, offset, weights);
                    Array.Copy(layer.Weights, weights, weightData, bias, m);
                }
                offset += weights + (dueling && i == hiddenCount ? 0 : m);
            }
        }

        internal void Train(QNetwork online, QNetwork target, float[] states, float[] nextStates,
            int[] actions, float[] rewards, float[] discounts, float[] weights, float[] tdErrors)
        {
            int count = batch * dimension;
            if (tdErrors.Length != batch) throw new ArgumentException("Неверная длина массива ошибок минибатча.");
            Array.Copy(states, inputData, count);
            Array.Copy(nextStates, 0, inputData, count, count);
            for (int i = 0; i < batch; i++)
            {
                if ((uint)actions[i] >= (uint)actionCount)
                    throw new GpuException("В сохранённом опыте обнаружен недопустимый номер действия.");
                sampleData[i * 4] = actions[i];
                sampleData[i * 4 + 1] = rewards[i];
                sampleData[i * 4 + 2] = discounts[i];
                sampleData[i * 4 + 3] = weights[i];
            }
            device.Write(input, inputData);
            device.Write(samples, sampleData);
            Transfer(online, false);
            device.Write(onlineWeights, weightData);
            Transfer(target, false);
            device.Write(targetWeights, weightData);
            device.Execute();
            device.Read(errors, tdErrors);
            for (int i = 0; i < batch; i++)
                if (!ExperimentSettings.Finite(tdErrors[i])) throw new GpuException("GPU вернул некорректную ошибку обучения.");
            device.Read(gradients, weightData);
            Transfer(online, true);
        }

        public void Dispose() => device.Dispose();

        // Исходник фиксирован. Параметры эксперимента передаются только типизированными аргументами.
        private const string Source = @"
#pragma OPENCL FP_CONTRACT OFF
__kernel void dense(__global const float *x, __global const float *w, __global float *y,
                    int n, int m, int activation, int baseW, int baseX) {
    int index = get_global_id(0), row = index / m, o = index % m;
    float sum = w[baseW + n*m + o];
    for (int i = 0; i < n; ++i) sum += x[baseX + row*n + i] * w[baseW + o*n + i];
    y[index] = activation < 0 ? sum : activation == 2 ? tanh(sum) :
               sum >= 0 ? sum : activation == 1 ? 0.01f * sum : 0.0f;
}

float q_value(__global const float *head, int action, int actions, int dueling) {
    if (!dueling) return head[action];
    float sum = 0;
    for (int i = 0; i < actions; ++i) sum += head[i];
    return head[actions] + head[action] - sum / actions;
}

__kernel void td_delta(__global const float *online, __global const float *target,
                       __global const float4 *samples, __global float *td, __global float *delta,
                       int batch, int actions, int dueling, int doubleDqn, float huber) {
    int b = get_global_id(0), stride = actions + dueling, start = b * stride;
    __global const float *choice = doubleDqn ? online + batch*stride + start : target + start;
    int best = 0;
    float maximum = q_value(choice, 0, actions, dueling);
    for (int a = 1; a < actions; ++a) {
        float q = q_value(choice, a, actions, dueling);
        if (q > maximum) { maximum = q; best = a; }
    }
    float4 sample = samples[b];
    int action = (int)sample.x;
    float expected = sample.y + sample.z * q_value(target + start, best, actions, dueling);
    float error = q_value(online + start, action, actions, dueling) - expected;
    td[b] = error;
    float g = clamp(error, -huber, huber) * sample.w / batch;
    for (int a = 0; a < actions; ++a)
        delta[start+a] = (a == action ? g : 0.0f) - (dueling ? g / actions : 0.0f);
    if (dueling) delta[start+actions] = g;
}

__kernel void gradient(__global const float *x, __global const float *delta, __global float *grad,
                       int batch, int n, int m, int baseW) {
    int p = get_global_id(0), bias = p >= n*m, o = bias ? p - n*m : p / n, i = p % n;
    float sum = 0;
    for (int b = 0; b < batch; ++b) sum += delta[b*m+o] * (bias ? 1.0f : x[b*n+i]);
    grad[baseW+p] = sum;
}

__kernel void propagate(__global const float *x, __global const float *w, __global const float *dy,
                        __global float *dx, int n, int m, int activation, int baseW) {
    int p = get_global_id(0), b = p/n, i = p%n;
    float g = 0;
    for (int o = 0; o < m; ++o) g += dy[b*m+o] * w[baseW+o*n+i];
    float v = x[p];
    dx[p] = g * (activation == 2 ? 1.0f-v*v : v > 0 ? 1.0f : activation == 1 ? 0.01f : 0.0f);
}";
    }
}
