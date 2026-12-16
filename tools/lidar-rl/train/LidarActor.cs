using System;
using System.IO;
using System.Linq;
using System.Numerics;
using TanksAI.Core;

// Один поворот лучей на 90° соответствует перестановке четырёх выходов.
// Знак и сила связи каждого признака с действием обучаются по возврату.
internal sealed class LidarActor
{
    internal const int Rays = 16, Channels = 6, Angles = 7;
    internal const int Width = Rays * Channels, Dim = Angles * Channels + 4;
    internal readonly float[] Weights;
    private readonly int[] ring;
    private readonly float[,,] kernel = new float[4, Rays, Angles];
    private readonly float[] first = new float[Width * (Rays * 2 + 1)];
    private static readonly float[] ranges = { 0, 500, 96, 180, 450, 1200 };
    private static readonly int[] centers = { 12, 4, 0, 8 };
    internal LidarActor(ExperimentSettings s, float[] weights)
    {
        Weights = weights;
        var degrees = s.LidarAngles();
        ring = degrees.Select(angle => ((int)Math.Round(angle / 22.5) + Rays) % Rays).ToArray();
        if (s.LidarRotate || ring.Length != Rays || ring.Distinct().Count() != Rays)
            throw new ArgumentException("Требуются 16 равноотстоящих неподвижных лучей.");
        for (int i = 0; i < Rays; i++)
        {
            for (int c = 0; c < Channels; c++)
            {
                int j = i * Channels + c;
                first[j * 32 + i * 2] = c == 0 ? 0 : -s.LidarDistance / ranges[c];
                first[j * 32 + i * 2 + 1] = c <= 1 ? 2.5f : 0;
                first[Width * 32 + j] = c <= 1 ? -1.5f : 1;
            }
            for (int a = 0; a < 4; a++)
            {
                int offset = (ring[i] - centers[a] + 24) % Rays - 8;
                int abs = Math.Abs(offset);
                for (int k = 0; k < 5; k++)
                    kernel[a,i,k] = Math.Max(0, 1f - Math.Abs(abs - 2*k) * 0.5f);
                kernel[a,i,5] = abs > 0 && abs < 4 ? Math.Sign(offset) : 0;
                kernel[a,i,6] = abs >= 4 && abs < 8 ? Math.Sign(offset) : 0;
            }
        }
    }
    internal void Encode(float[] observation, float[] features, int start = 0)
    {
        Array.Clear(features, start, 4 * Dim);
        Span<float> hidden = stackalloc float[Channels];
        for (int i = 0; i < Rays; i++)
        {
            for (int c = 0; c < Channels; c++)
            {
                int j = i * Channels + c;
                hidden[c] = Math.Max(0, first[Width*32 + j] + first[j*32 + i*2] * observation[i*2]
                    + first[j*32+i*2+1] * observation[i*2+1]);
            }
            for (int a = 0; a < 4; a++)
            {
                int pos = start + a*Dim;
                for (int k = 0; k < Angles; k++)
                {
                    float coeff = kernel[a,i,k];
                    if (coeff == 0) continue;
                    for (int c = 0; c < Channels; c++) features[pos + Channels*k + c] += coeff * hidden[c];
                }
            }
        }
        for (int a = 0; a < 4; a++) features[start + a*Dim + Dim - 4 + a] = 1;
    }
    internal static float Dot(float[] x, int start, float[] w)
    {
        int i = 0, n = Vector<float>.Count;
        var sum = Vector<float>.Zero;
        for (; i <= w.Length - n; i += n) sum += new Vector<float>(x, start+i) * new Vector<float>(w, i);
        float value = Vector.Dot(sum, Vector<float>.One);
        for (; i < w.Length; i++) value += x[start+i] * w[i];
        return value;
    }
    internal static void Distribution(float[] x, int start, float[] w, Span<float> p)
    {
        float max = float.NegativeInfinity;
        for (int a = 0; a < 4; a++) max = Math.Max(max, p[a] = Dot(x, start+a*Dim, w));
        float sum = 0;
        for (int a = 0; a < 4; a++) sum += p[a] = MathF.Exp(p[a] - max);
        for (int a = 0; a < 4; a++) p[a] /= sum;
    }
    internal static int Sample(ReadOnlySpan<float> p, RandomSource noise)
    {
        double u = noise.Unit();
        for (int a = 0; a < 3; a++) { u -= p[a]; if (u <= 0) return a; }
        return 3;
    }
    internal QNetwork Export(ExperimentSettings s, string file)
    {
        var network = new QNetwork(s, new RandomSource(1));
        Array.Copy(first, network.ParameterBlocks[0].Value, first.Length);
        float[] last = network.ParameterBlocks[1].Value;
        for (int a = 0; a < 4; a++)
        {
            for (int i = 0; i < Rays; i++)
                for (int c = 0; c < Channels; c++)
                {
                    float sum = 0;
                    for (int k = 0; k < Angles; k++) sum += kernel[a,i,k] * Weights[Channels*k+c];
                    last[a*Width+i*Channels+c] = sum;
                }
            last[4*Width+a] = Weights[Dim-4+a];
        }
        using var writer = new BinaryWriter(File.Create(file));
        foreach (var b in network.ParameterBlocks) BinaryArrays.Write(writer, b.Value);
        return network;
    }
}
