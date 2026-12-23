using System.IO.Compression;
using TanksAI.Core;

internal static partial class TransferTests
{
    // Поток без перемотки. Возвращает не более limit байт за запрос, даже в середине числа.
    private sealed class ReplayStream(Stream inner, int limit) : Stream
    {
        public int Reads, Writes, Flushes;
        public override bool CanRead => inner.CanRead;
        public override bool CanSeek => false;
        public override bool CanWrite => inner.CanWrite;
        public override long Length => throw new NotSupportedException();
        public override long Position { get => throw new NotSupportedException(); set => throw new NotSupportedException(); }
        public override long Seek(long offset, SeekOrigin origin) => throw new NotSupportedException();
        public override void SetLength(long value) => throw new NotSupportedException();
        public override void Flush() { Flushes++; inner.Flush(); }
        public override int Read(byte[] buffer, int offset, int count)
        {
            Reads++;
            return inner.Read(buffer, offset, Math.Min(limit, count));
        }
        public override void Write(byte[] buffer, int offset, int count)
        {
            Writes++;
            inner.Write(buffer, offset, count);
        }
    }

    private const ulong ReplayTrailer = 0xFE102734891ABC05;

    private static byte[] ReplayBytes(Action<BinaryWriter> write, bool compressed)
    {
        using var buffer = new MemoryStream();
        Stream target = compressed ? new GZipStream(buffer, CompressionLevel.Fastest, true) : buffer;
        using (var writer = new BinaryWriter(target))
        {
            write(writer);
            writer.Write(ReplayTrailer);
        }
        return buffer.ToArray();
    }

    private static void VerifyReplayStorage()
    {
        // Запись из 38 входов занимает 324 байта. В 64 КиБ помещается ровно 202 записи.
        foreach (var (capacity, width, added) in new[]
                 { (409, 38, 0), (409, 38, 201), (409, 38, 202), (409, 38, 203),
                   (409, 38, 409), (409, 38, 963), (3, 8190, 4) })
        {
            var replay = new ReplayBuffer(capacity, width);
            var slots = new (int action, float reward, float discount, double priority, float[] state, float[] next)[capacity];
            for (int i = 0; i < added; i++)
            {
                int slot = i % capacity;
                var state = new float[width];
                var next = new float[width];
                for (int j = 0; j < width; j++)
                {
                    state[j] = (i - j) / 7f;
                    next[j] = j == 0 ? -0f : (i + 2 * j) / 13f;
                }
                // После оборота исторический максимум отсутствует среди текущих записей.
                double priority = i == 0 ? 1000 : (i % 31 + 1) / 9.0;
                slots[slot] = (i % 5, (i - 7) / 11f, i % 7 == 0 ? 0f : .97f, priority, state, next);
                replay.Add(state, slots[slot].action, slots[slot].reward, next, slots[slot].discount);
                replay.SetPriority(slot, priority);
            }

            // Эталон старого формата строится из входных данных в физическом порядке ячеек.
            void Scalar(BinaryWriter writer)
            {
                writer.Write(Math.Min(added, capacity));
                writer.Write(added % capacity);
                writer.Write(added == 0 ? 1.0 : 1000.0);
                foreach (var row in slots.Take(Math.Min(added, capacity)))
                {
                    writer.Write(row.action);
                    writer.Write(row.reward);
                    writer.Write(row.discount);
                    writer.Write(row.priority);
                    foreach (float x in row.state) writer.Write(x);
                    foreach (float x in row.next) writer.Write(x);
                }
            }

            var original = ReplayBytes(Scalar, false);
            var gzip = ReplayBytes(Scalar, true);
            Check(original.SequenceEqual(ReplayBytes(replay.Write, false)) &&
                  gzip.SequenceEqual(ReplayBytes(replay.Write, true)), $"Изменился формат replay при {added} добавлениях.");
            int length = original.Length - sizeof(ulong);
            foreach (int end in new[] { 0, 3, 7, 15, 16, 17, 16 + 202 * 324 - 1, 16 + 202 * 324, length - 1 })
            {
                if (end >= length) continue;
                using var truncated = new BinaryReader(new MemoryStream(original, 0, end, false));
                try
                {
                    new ReplayBuffer(capacity, width).Read(truncated);
                    throw new InvalidOperationException($"Не обнаружен обрыв replay на байте {end} из {length}.");
                }
                catch (EndOfStreamException) { }
            }

            using var compressed = new MemoryStream(gzip);
            using var input = new GZipStream(compressed, CompressionMode.Decompress);
            using var reader = new BinaryReader(new ReplayStream(input, 7));
            var restored = new ReplayBuffer(capacity, width);
            restored.Read(reader);
            Check(reader.ReadUInt64() == ReplayTrailer && restored.Count == replay.Count &&
                  original.SequenceEqual(ReplayBytes(restored.Write, false)), "Неверные границы или содержимое replay.");
            if (added == 409)
            {
                using var counter = new ReplayStream(new MemoryStream(original, false), int.MaxValue);
                using var source = new BinaryReader(counter);
                restored.Read(source);
                using var sink = new ReplayStream(Stream.Null, int.MaxValue);
                using var writer = new BinaryWriter(sink);
                restored.Write(writer);
                Check(counter.Reads <= 8 && sink.Writes <= 8 && sink.Flushes == 0,
                      "Вместо блоков replay появились поэлементные вызовы или промежуточный Flush.");
            }

            // Добавление проверяет позицию кольца и приоритет новой записи. Обе выборки должны совпасть.
            var a = new float[width]; var b = new float[width];
            var c = new float[width]; var d = new float[width];
            replay.Add(a, 2, 1, b, 0);
            restored.Add(c, 2, 1, d, 0);
            Check(ReplayBytes(replay.Write, false).SequenceEqual(ReplayBytes(restored.Write, false)),
                  "После продолжения изменилось состояние кольца replay.");
            var left = new RandomSource(143);
            var right = new RandomSource(143);
            foreach (bool per in new[] { false, true })
            for (int i = 0; i < 32; i++)
            {
                var x = replay.Sample(left, per, .65f, i, 32, a, b);
                var y = restored.Sample(right, per, .65f, i, 32, c, d);
                Check(x.Equals(y) && a.SequenceEqual(c) && b.SequenceEqual(d), "Выборка replay изменилась.");
            }
            Check(left.NextUInt() == right.NextUInt(), "Изменился расход генератора при выборке replay.");
        }
    }
}
