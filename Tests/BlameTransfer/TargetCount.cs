using System.IO.Compression;
using System.Text.Json.Nodes;
using TanksAI.Core;

internal static partial class TransferTests
{
    // В старом формате пять лучей дают 10 входов, а 19 лучей дают 38.
    // Воспроизведение читает только заголовок и сеть.
    private static string LegacyPlaybackFixture(string checkpoint, int level = 2) =>
        RewritePlayback(checkpoint, $"legacy-{level}.gz", settings =>
        {
            settings.Remove("GridWidth");
            settings.Remove("GridHeight");
            settings["Sensor"] = (int)SensorKind.Lidar;
            settings["LidarLevel"] = level;
            settings["LidarMirrored"] = false;
        });

    private static string RewritePlayback(string checkpoint, string file, Action<JsonObject> change)
    {
        using var input = new BinaryReader(new GZipStream(File.OpenRead(checkpoint), CompressionMode.Decompress));
        using var output = new BinaryWriter(new GZipStream(new FileStream(file, FileMode.CreateNew), CompressionLevel.Fastest));
        output.Write(input.ReadString());
        output.Write(input.ReadInt32());
        var settings = JsonNode.Parse(input.ReadString()).AsObject();
        change(settings);
        output.Write(settings.ToJsonString());
        input.BaseStream.CopyTo(output.BaseStream);
        return file;
    }

    private static void VerifyTargetCount(string[] common, string checkpoint, float[] q)
    {
        string sha = Hash(File.ReadAllBytes(checkpoint));
        const string flag = "--target-count";
        int[] starts = [5, 100, -3];
        foreach (string policy in new[] { "normalized", "adaptive" })
        {
            var mode = policy == "adaptive" ? new Adaptive(1.8, 25, 8) : null;
            string[] heat = mode == null ? [] : ["--hot-temperature", "1.8", "--patience", "25"];
            string[] input = [.. common, "--checkpoint", checkpoint, "--steps", "501", "--policy", policy,
                "--temperature", "1.15", .. heat, "--starts", string.Join(',', starts)];
            byte[] baseline = File.ReadAllBytes(RunCommand("eval", 0, input));
            var original = JsonNode.Parse(baseline).AsArray();
            Check(original.Count == starts.Length && original.All(row => !row.AsObject().ContainsKey("targetCount")),
                $"Изменён исходный формат {policy} без флага.");
            var traces = new HashSet<string>();
            foreach (int count in new[] { 1, 3, 8, 10, 32 })
            {
                var rows = Run(0, [.. input, flag, count.ToString()]);
                Check(rows.Count == starts.Length, "Потерян старт при изменении числа целей.");
                for (int i = 0; i < starts.Length; i++)
                    Compare(rows[i], starts[i], 501, policy, 1.15, q, sha, mode, count);
                Check(traces.Add(string.Join(',', rows.Select(row => (string)row["traceSha256"]))),
                    $"Изменение числа целей до {count} не повлияло на контрольные маршруты.");
                if (count != 8) continue;
                foreach (var row in rows) row.AsObject().Remove("targetCount");
                Check(JsonNode.DeepEquals(original, rows), $"Явное исходное число целей изменило {policy}.");
            }
            Check(baseline.SequenceEqual(File.ReadAllBytes(RunCommand("eval", 0, input))),
                $"После изменения числа целей нельзя побайтово повторить исходный {policy}.");
        }

        // Сопоставляем три цели, заданные при создании сети и при оценке, на двух разных картах.
        string three = Fixture("three.gz", q, targets: 3);
        foreach (int mapSeed in new[] { 17, -33 })
        {
            string[] mapped = ["--family", "1", "--seed", mapSeed.ToString(), "--policy-seed", "71",
                "--steps", "501", "--policy", "uniform", "--starts"];
            var control = Run(0, [.. mapped, "5,100,-3", "--checkpoint", three]);
            var reversed = Run(0, [.. mapped, "-3,100,5", "--checkpoint", checkpoint, flag, "3"]);
            Check(control.Count == 3 && reversed.Count == 3, "Неполный контроль трёх целей.");
            for (int i = 0; i < 3; i++)
            {
                var row = reversed[2 - i].AsObject();
                Check((int)row["targetCount"] == 3 && (int)row["start"] == starts[i] &&
                    (string)row["checkpointSha256"] == sha, "Неверные параметры обратного заезда.");
                row.Remove("targetCount");
                row["checkpointSha256"] = Hash(File.ReadAllBytes(three));
                Check(JsonNode.DeepEquals(control[i], row), "Смена порядка стартов изменила заезд с тремя целями.");
            }
        }

        string[] single = [.. common, "--steps", "1", "--start", "5", "--policy", "greedy", "--checkpoint"];
        foreach (string value in new[] { "-1", "0", "33", "1.5", "NaN", "2147483648" })
            Run(2, [.. single, checkpoint, flag, value]);
        Run(2, [.. single, checkpoint, flag]);
        Run(2, [.. single, checkpoint, flag, "3", flag, "3"]);
        RunCommand("train", 2, "--settings", WriteProfile(Profile()), "--steps", "1", flag, "3");

        var armed = Profile();
        armed.Shooting = true;
        using (var engine = new TrainingEngine(armed))
        using (var stream = new FileStream("armed.gz", FileMode.CreateNew))
            stream.Write(engine.Checkpoint());
        foreach (string file in new[] { "armed.gz", LegacyPlaybackFixture(checkpoint) })
        {
            Run(0, [.. single, file]);
            Run(1, [.. single, file, flag, "3"]);
        }
        Check(Hash(File.ReadAllBytes(checkpoint)) == sha, "Оценка изменила исходную контрольную точку.");
    }
}
