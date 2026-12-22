using System.Text.Json.Nodes;
using TanksAI.Core;

internal static partial class TransferTests
{
    private static void VerifyMaps(string checkpoint)
    {
        (int Family, int Seed)[] first = [(1, 101), (2, 102), (1, 103)];
        (int Family, int Seed)[] second = [(2, int.MaxValue), (0, int.MinValue), (1, int.MinValue)];
        foreach (bool xy in new[] { false, true })
        {
            string file = Train(LidarProfile(xy ? InputPrefix + "xy300" : ""), 48).Checkpoint;
            string sha = Hash(File.ReadAllBytes(file));
            foreach (int count in new[] { 1, 3 })
            foreach (int steps in new[] { 500, 2000 })
            foreach (string policy in new[] { "uniform", "greedy", "adaptive" })
            {
                var maps = count == 1 ? first : second;
                int[] starts = steps == 500 ? [100, -3] : [-3, 100];
                string[] heat = policy == "adaptive"
                    ? ["--temperature", "1.15", "--hot-temperature", "1.8", "--patience", "25"] : [];
                string[] args = ["--checkpoint", file, "--starts", string.Join(',', starts),
                    "--steps", steps.ToString(), "--target-count", count.ToString(), "--policy-seed", BaseSeed.ToString(),
                    "--policy", policy, .. heat];
                var rows = CompareMapBytes(args, maps);
                Check(rows.Count == maps.Length * starts.Length, "Неполный пакет оценок.");
                for (int i = 0; i < rows.Count; i++)
                {
                    var row = rows[i].AsObject();
                    var map = maps[i / starts.Length];
                    Check((int)row["family"] == map.Family && (int)row["mapSeed"] == map.Seed &&
                        (int)row["start"] == starts[i % starts.Length] && (int)row["horizon"] == steps &&
                        (string)row["checkpointSha256"] == sha && (int)row["targetCount"] == count &&
                        (string)row["policy"] == policy && row.ContainsKey("hotSteps") == (policy == "adaptive") &&
                        (xy ? (string)row["inputEncoding"] == "xy300" : !row.ContainsKey("inputEncoding")),
                        $"Неверный порядок карт, стартов или параметры заезда в строке {i}, сценарий {runs}.");
                }
            }
            Check(Hash(File.ReadAllBytes(file)) == sha, "Пакет карт изменил входную контрольную точку.");
        }
        CheckMapArguments(checkpoint);
        CheckInterruptedBatch();
    }

    // Собираем эталон из исходных байтов отдельных массивов, без разбора и повторной сериализации JSON.
    private static JsonArray CompareMapBytes(string[] args, (int Family, int Seed)[] maps)
    {
        string list = string.Join(',', maps.Select(m => $"{m.Family}:{m.Seed}"));
        byte[] all = File.ReadAllBytes(RunCommand("eval", 0, [.. args, "--maps", list]));
        using var expected = new MemoryStream();
        expected.WriteByte((byte)'[');
        foreach (var (family, seed) in maps)
        {
            byte[] part = File.ReadAllBytes(RunCommand("eval", 0,
                [.. args, "--family", family.ToString(), "--seed", seed.ToString()]));
            Check(part[0] == '[' && part[^1] == ']', "Одиночная оценка не вернула массив.");
            if (expected.Length > 1) expected.WriteByte((byte)',');
            expected.Write(part.AsSpan(1, part.Length - 2));
        }
        expected.WriteByte((byte)']');
        Check(all.SequenceEqual(expected.ToArray()), $"Пакет {list} расходится с одиночными оценками, сценарий {runs}.");
        return JsonNode.Parse(all).AsArray();
    }

    private static void CheckMapArguments(string checkpoint)
    {
        string[] args = ["--checkpoint", checkpoint, "--steps", "1", "--start", "5",
            "--policy", "uniform", "--policy-seed", "17"];
        Check(CompareMapBytes(args, [(0, -1)]).Count == 1, "Одна карта дала более одного заезда.");
        string limit = string.Join(',', Enumerable.Range(0, 72).Select(i => $"{i % 3}:{71 - i}"));
        var rows = Run(0, [.. args, "--maps", limit]);
        Check(rows.Count == 72 && rows.Select((row, i) => (int)row["family"] == i % 3 &&
            (int)row["mapSeed"] == 71 - i && (int)row["start"] == 5).All(ok => ok), "Неверная граница 72 карт.");
        var signed = Run(0, [.. args, "--maps", "1:+23,1:-23"]);
        Check(signed.Count == 2 && (int)signed[0]["mapSeed"] == 23 && (int)signed[1]["mapSeed"] == -23,
            "Потерян знак зерна карты.");

        foreach (string list in new[] { "", " ", "1", ":", "1:", ":101", "1:1:2", ",1:1", "0:1,",
            "0:1,,1:1", "0:1,1", "0:1, 1:1", "0: 1", "0:1 ", "1;2", "1:1.0", "0:1e2", "1:NaN",
            "-1:0", "+1:0", "3:0", "1:2147483648", "2:-2147483649", "1:101,2:102,1:101",
            "0:1,00:+01", "1:0,1:-0", limit + ",0:72" })
            Run(2, [.. args, "--maps", list]);
        Run(2, [.. args, "--maps"]);
        foreach (string option in new[] { "--family", "--seed", "--maps", "--starts" })
            Run(2, [.. args, "--maps", "1:101", option, option == "--maps" ? "2:102" : "1"]);
        RunCommand("train", 2, "--settings", WriteProfile(Profile()), "--steps", "1", "--maps", "1:101");

        string existing = RunCommand("eval", 0, [.. args, "--maps", "1:101"]);
        byte[] before = File.ReadAllBytes(existing);
        var (code, error) = InvokeCli(["eval", "--out", existing, .. args, "--maps", "2:102,1:101"]);
        Check(code == 2 && error.Contains("--out") && File.ReadAllBytes(existing).SequenceEqual(before),
            "Оценка нескольких карт повредила занятый выходной файл или не сообщила об отказе.");
    }

    private static void CheckInterruptedBatch()
    {
        // На старте -3 первый луч равен примерно 0,376 на 1:103 и 0,91 на 1:101.
        // Все веса конечны. Произведение 2 × луч × MaxValue переполняется только на второй карте.
        const string file = "map-overflow.gz";
        using (var engine = new TrainingEngine(LidarProfile(""), net =>
        {
            foreach (var block in net.ParameterBlocks) Array.Clear(block.Value);
            net.ParameterBlocks[0].Value[0] = 2;
            net.ParameterBlocks[1].Value[0] = float.MaxValue;
        }))
        using (var output = new FileStream(file, FileMode.CreateNew))
            output.Write(engine.Checkpoint());

        string[] args = ["--checkpoint", file, "--steps", "1", "--start", "-3",
            "--policy", "greedy", "--policy-seed", "1", "--maps"];
        string successful = RunCommand("eval", 0, [.. args, "1:103"]);
        byte[] before = File.ReadAllBytes(successful);
        foreach (string list in new[] { "1:101", "1:103,1:101" })
        {
            CheckCommand("eval", 1, "неконечную оценку", [.. args, list]);
            Check(!Directory.EnumerateFiles(".", "*.tmp").Any() && File.ReadAllBytes(successful).SequenceEqual(before),
                "После сбоя карты остался временный файл или повреждён прежний результат.");
        }
    }
}
