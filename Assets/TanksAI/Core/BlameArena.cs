using System;
using System.Collections.Generic;
using System.Linq;

namespace TanksAI.Core
{
    // Семейства используют отдельные ячейки. Длина, толщина, координаты и ориентация зависят от seed.
    internal sealed class BlameArena
    {
        public const int FamilyCount = 3;
        private static readonly string[] Names = { "Редкие блоки", "Перегородки", "Частые препятствия" };
        public readonly int Seed;
        public readonly string Name;
        public readonly List<WallSpec> Walls = new List<WallSpec>();

        public BlameArena(ExperimentSettings source, int family, int seed)
        {
            Seed = seed;
            Name = Names[family];
            var random = new RandomSource(seed);
            var cells = Enumerable.Range(0, 12).ToArray();
            int count = 1 + 3 * family + random.Next(2);
            float cw = source.Width / 4f, ch = source.Height / 3f;
            for (int i = 0; i < count; i++)
            {
                int next = i + random.Next(cells.Length - i);
                int cell = cells[next]; cells[next] = cells[i];
                bool vertical = random.Next(2) == 0;
                float length = family == 0 ? random.Uniform(.18f, .36f) : random.Uniform(.38f, .68f);
                float thickness = random.Uniform(.09f, .20f);
                float w = cw * (vertical ? thickness : length), h = ch * (vertical ? length : thickness);
                float x = cell % 4 * cw + random.Uniform(.12f * cw, .88f * cw - w);
                float y = cell / 4 * ch + random.Uniform(.12f * ch, .88f * ch - h);
                Walls.Add(new WallSpec(x, y, w, h));
            }
        }

        public void Apply(ExperimentSettings settings)
        {
            settings.UsePythonL1Layout = false;
            settings.RandomTankSpawn = true;
            settings.Walls = Walls;
            // В профилях с расширением перестановки стен фиксируем именно сохранённую карту.
            typeof(ExperimentSettings).GetField("RandomizeWalls")?.SetValue(settings, false);
        }

        // Все гипотезы одной конфигурации смотрят одни и те же карты. Обучение использует отдельный диапазон.
        public static int SeedFor(int seed, int index, bool training)
        {
            long mixed = (long)seed * 7919 + (long)index * 104729;
            return (int)(mixed % 900000000) + (training ? 1 : 1000000001);
        }
    }
}
