using System;
using System.IO;

namespace TanksAI.Core
{
    // Explicit state makes checkpoint continuation reproducible across UI/headless hosts.
    public sealed class RandomSource
    {
        private ulong state;
        public RandomSource(int seed) { state = (ulong)(uint)seed + 0x9E3779B97F4A7C15UL; }
        public uint NextUInt()
        {
            state ^= state >> 12; state ^= state << 25; state ^= state >> 27;
            return (uint)((state * 2685821657736338717UL) >> 32);
        }
        public double Unit() { return (NextUInt() + 0.5) / 4294967296.0; }
        public int Next(int max) { if (max <= 0) throw new ArgumentOutOfRangeException(nameof(max)); return (int)(Unit() * max); }
        public float Uniform(float min, float max) { return min + (max - min) * (float)Unit(); }
        public float Normal() { return (float)(Math.Sqrt(-2 * Math.Log(Unit())) * Math.Cos(2 * Math.PI * Unit())); }
        public void Write(BinaryWriter writer) { writer.Write(state); }
        public void Read(BinaryReader reader) { state = reader.ReadUInt64(); if (state == 0) throw new InvalidDataException("Invalid RNG state."); }
    }
}
