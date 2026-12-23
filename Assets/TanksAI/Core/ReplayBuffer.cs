using System;
using System.IO;

namespace TanksAI.Core
{
    public struct ReplaySample
    {
        public int Index, Action;
        public float Reward, Discount, Weight;
    }
    public sealed class ReplayBuffer
    {
        private readonly int capacity, dimension, leafCount;
        private readonly float[] states, nextStates, rewards, discounts;
        private readonly int[] actions;
        private readonly double[] sumTree, minTree;
        private int position;
        private double maxPriority = 1;
        public int Count { get; private set; }
        public ReplayBuffer(int capacity, int dimension)
        {
            this.capacity = capacity; this.dimension = dimension;
            states = new float[capacity * dimension]; nextStates = new float[states.Length]; rewards = new float[capacity]; discounts = new float[capacity]; actions = new int[capacity];
            leafCount = 1; while (leafCount < capacity) leafCount *= 2;
            sumTree = new double[leafCount * 2]; minTree = new double[leafCount * 2];
            for (int i = 0; i < minTree.Length; i++) minTree[i] = double.PositiveInfinity;
        }
        public void Add(float[] state, int action, float reward, float[] nextState, float discount)
        {
            int offset = position * dimension; Array.Copy(state, 0, states, offset, dimension); Array.Copy(nextState, 0, nextStates, offset, dimension);
            rewards[position] = reward; discounts[position] = discount; actions[position] = action; SetPriority(position, maxPriority);
            position = (position + 1) % capacity; Count = Math.Min(Count + 1, capacity);
        }
        public void SetPriority(int index, double priority)
        {
            if (index < 0 || index >= capacity || priority <= 0 || double.IsNaN(priority) || double.IsInfinity(priority)) throw new ArgumentOutOfRangeException(nameof(priority));
            maxPriority = Math.Max(maxPriority, priority); int node = leafCount + index; sumTree[node] = minTree[node] = priority;
            for (node /= 2; node >= 1; node /= 2) { sumTree[node] = sumTree[node * 2] + sumTree[node * 2 + 1]; minTree[node] = Math.Min(minTree[node * 2], minTree[node * 2 + 1]); }
        }
        public ReplaySample Sample(RandomSource rng, bool prioritized, float beta, int stratum, int batchSize, float[] state, float[] nextState)
        {
            if (Count == 0) throw new InvalidOperationException("Replay is empty.");
            int index; float weight = 1;
            if (prioritized)
            {
                double mass = (stratum + rng.Unit()) / batchSize * sumTree[1]; int node = 1;
                while (node < leafCount) { node *= 2; if (mass >= sumTree[node]) { mass -= sumTree[node]; node++; } }
                index = node - leafCount;
                weight = (float)Math.Pow(sumTree[node] / minTree[1], -beta);
            }
            else index = rng.Next(Count);
            Array.Copy(states, index * dimension, state, 0, dimension); Array.Copy(nextStates, index * dimension, nextState, 0, dimension);
            return new ReplaySample { Index = index, Action = actions[index], Reward = rewards[index], Discount = discounts[index], Weight = weight };
        }
        // Действие, награда, скидка, приоритет и два вектора наблюдений. Размеры блоков в снимок не входят.
        private long RecordBytes => sizeof(int) + 2 * sizeof(float) + sizeof(double) + 2L * dimension * sizeof(float);
        private int RecordsPerBlock => (int)Math.Min(Count, 64 * 1024 / RecordBytes);

        public void Write(BinaryWriter w)
        {
            w.Write(Count); w.Write(position); w.Write(maxPriority);
            int batch = RecordsPerBlock;
            // Пустой буфер или запись шире блока не требуют промежуточного массива.
            if (batch == 0) { WriteRecords(w, 0, Count); return; }
            var bytes = new byte[(int)(batch * RecordBytes)];
            using (var stream = new MemoryStream(bytes, true))
            using (var block = new BinaryWriter(stream))
            {
                for (int first = 0; first < Count; first += batch)
                {
                    stream.Position = 0;
                    WriteRecords(block, first, Math.Min(first + batch, Count));
                    w.Write(bytes, 0, (int)stream.Position);
                }
            }
        }
        private void WriteRecords(BinaryWriter w, int first, int end)
        {
            for (int i = first; i < end; i++)
            {
                w.Write(actions[i]); w.Write(rewards[i]); w.Write(discounts[i]); w.Write(sumTree[leafCount + i]);
                for (int j = 0; j < dimension; j++) w.Write(states[i * dimension + j]);
                for (int j = 0; j < dimension; j++) w.Write(nextStates[i * dimension + j]);
            }
        }
        public void Read(BinaryReader r)
        {
            Count = r.ReadInt32(); position = r.ReadInt32(); maxPriority = r.ReadDouble();
            if (Count < 0 || Count > capacity || position < 0 || position >= capacity || (Count < capacity && position != Count)) throw new InvalidDataException("Invalid replay header.");
            Array.Clear(sumTree, 0, sumTree.Length); for (int i = 0; i < minTree.Length; i++) minTree[i] = double.PositiveInfinity;
            int batch = RecordsPerBlock;
            if (batch == 0) { ReadRecords(r, 0, Count); return; }
            var bytes = new byte[(int)(batch * RecordBytes)];
            using (var stream = new MemoryStream(bytes, false))
            using (var block = new BinaryReader(stream))
            {
                for (int first = 0; first < Count; first += batch)
                {
                    int end = Math.Min(first + batch, Count);
                    // GZipStream может вернуть неполный блок. После последней записи сразу идут данные среды.
                    int length = (int)((end - first) * RecordBytes);
                    int offset = 0;
                    while (offset < length)
                    {
                        int read = r.Read(bytes, offset, length - offset);
                        if (read == 0) throw new EndOfStreamException();
                        offset += read;
                    }
                    stream.Position = 0;
                    ReadRecords(block, first, end);
                }
            }
        }
        private void ReadRecords(BinaryReader r, int first, int end)
        {
            for (int i = first; i < end; i++)
            {
                actions[i] = r.ReadInt32(); rewards[i] = r.ReadSingle(); discounts[i] = r.ReadSingle(); SetPriority(i, r.ReadDouble());
                for (int j = 0; j < dimension; j++) states[i * dimension + j] = r.ReadSingle();
                for (int j = 0; j < dimension; j++) nextStates[i * dimension + j] = r.ReadSingle();
            }
        }
    }
    public sealed class NStepAccumulator
    {
        private readonly float[][] states, nextStates;
        private readonly float[] rewards;
        private readonly int[] actions;
        private readonly bool[] terminals;
        private readonly float gamma;
        private int head, count;
        public NStepAccumulator(int n, int dimension, float gamma)
        {
            this.gamma = gamma; states = new float[n][]; nextStates = new float[n][]; rewards = new float[n]; actions = new int[n]; terminals = new bool[n];
            for (int i = 0; i < n; i++) { states[i] = new float[dimension]; nextStates[i] = new float[dimension]; }
        }
        public void Push(float[] state, int action, float reward, float[] next, bool terminated, bool truncated, ReplayBuffer replay)
        {
            int slot = (head + count) % states.Length; Array.Copy(state, states[slot], state.Length); Array.Copy(next, nextStates[slot], next.Length);
            actions[slot] = action; rewards[slot] = reward; terminals[slot] = terminated; count++;
            if (terminated || truncated) { while (count > 0) Emit(replay); }
            else if (count == states.Length) Emit(replay);
        }
        private void Emit(ReplayBuffer replay)
        {
            float reward = 0, discount = 1; int last = head;
            for (int i = 0; i < count; i++)
            {
                last = (head + i) % states.Length; reward += discount * rewards[last]; discount *= gamma;
                if (terminals[last]) { discount = 0; break; }
            }
            replay.Add(states[head], actions[head], reward, nextStates[last], discount); head = (head + 1) % states.Length; count--;
        }
        public void Write(BinaryWriter w)
        {
            w.Write(head); w.Write(count);
            for (int i = 0; i < states.Length; i++) { BinaryArrays.Write(w, states[i]); BinaryArrays.Write(w, nextStates[i]); w.Write(actions[i]); w.Write(rewards[i]); w.Write(terminals[i]); }
        }
        public void Read(BinaryReader r)
        {
            head = r.ReadInt32(); count = r.ReadInt32(); if (head < 0 || head >= states.Length || count < 0 || count >= states.Length) throw new InvalidDataException("Invalid N-step state.");
            for (int i = 0; i < states.Length; i++) { BinaryArrays.Read(r, states[i]); BinaryArrays.Read(r, nextStates[i]); actions[i] = r.ReadInt32(); rewards[i] = r.ReadSingle(); terminals[i] = r.ReadBoolean(); }
        }
    }
}
