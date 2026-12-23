using System.Text;
using System.Text.Json.Nodes;

internal static partial class TransferTests
{
    private const string RecoveryFlag = "--recovery-pause";
    private static readonly string[] RecoveryKeys =
        ["recoveryPause", "pauseStep", "prefixSha256", "recoveryStep", "actionRepeat"];

    // После завершения эталонного заезда ищем разрыв между соседними захватами.
    // Границы 0 и horizon + 1 позволяют одинаково проверить начало и незаконченный интервал.
    private static void AddRecoveryExpected(JsonNode expected, int[] captures, byte[] trace, int threshold, int repeat)
    {
        int[] hits = [0, .. Enumerable.Range(1, captures.Length).Where(i => captures[i - 1] > 0), captures.Length + 1];
        var gap = hits.Zip(hits.Skip(1)).FirstOrDefault(pair => pair.Second - pair.First > threshold);
        int pause = gap.Second == 0 ? 0 : gap.First + threshold;
        int recovery = gap.Second > captures.Length ? 0 : gap.Second;
        Check(trace.Length == 24 * captures.Length, "Нарушена ширина записи контрольного маршрута.");
        expected["recoveryPause"] = threshold;
        expected["pauseStep"] = pause;
        expected["recoveryStep"] = recovery;
        expected["prefixSha256"] = Hash(pause == 0 ? trace : trace[..(pause * 24)]);
        expected["actionRepeat"] = repeat;
    }

    private static string[] RecoveryPolicy(string policy, int threshold) => policy switch
    {
        "uniform" => ["--policy", policy],
        "normalized" => ["--policy", policy, "--temperature", "1.15"],
        "adaptive" => ["--policy", policy, "--temperature", "1.15", "--hot-temperature", "1.8",
                       "--patience", threshold.ToString()],
        _ => throw new ArgumentOutOfRangeException(nameof(policy))
    };

    private static JsonArray RecoveryPair(int threshold, int repeat, params string[] args)
    {
        byte[] plain = File.ReadAllBytes(RunCommand("eval", 0, args));
        var observed = Run(0, [.. args, RecoveryFlag, threshold.ToString()]);
        var stripped = observed.DeepClone().AsArray();
        foreach (var row in stripped)
        {
            Check((int)row["recoveryPause"] == threshold && (int)row["actionRepeat"] == repeat,
                "Неверны длительность паузы или повтор действия.");
            foreach (string key in RecoveryKeys)
                Check(row.AsObject().Remove(key), $"Нет обязательного поля {key}.");
        }
        Check(plain.SequenceEqual(Encoding.UTF8.GetBytes(stripped.ToJsonString())),
            $"Наблюдатель изменил маршрут или прежние поля результата в сценарии {runs}.");
        return observed;
    }

    private static void VerifyRecovery(string[] common, string checkpoint, float[] q)
    {
        var hashes = new HashSet<string>();
        JsonNode Observe(string policy, int start, int horizon, int threshold, int? targets = null, int repeat = 3)
        {
            string file = repeat == 3 ? checkpoint : $"repeat-{repeat}.gz";
            string[] extra = targets.HasValue ? ["--target-count", targets.ToString()] : [];
            var rows = RecoveryPair(threshold, repeat, [.. common, "--checkpoint", file, "--steps", horizon.ToString(),
                "--start", start.ToString(), .. RecoveryPolicy(policy, threshold), .. extra]);
            Check(rows.Count == 1, "Неверное число заездов с наблюдением паузы.");
            var heat = policy == "adaptive" ? new Adaptive(1.8, threshold, targets ?? 8) : null;
            Compare(rows[0], start, horizon, policy, policy == "uniform" ? null : 1.15, q, Hash(File.ReadAllBytes(file)),
                heat, targets, threshold, repeat);
            return rows[0];
        }

        // На шаге 500 пауза уже наступила. Горячее действие допускается лишь с шага 501.
        // Повторный нагрев на 2120 не меняет ни первую паузу, ни первый захват после неё.
        foreach (int end in new[] { 499, 500, 501, 1618, 1619, 1620, 2119, 2120, 5001 })
        {
            var row = Observe("adaptive", 5, end, 500, 1);
            Check((int)row["pauseStep"] == (end < 500 ? 0 : 500) &&
                (int)row["recoveryStep"] == (end < 1619 ? 0 : 1619),
                $"Неверная граница паузы или восстановления на шаге {end}.");
            if (end <= 501) Check((int)row["hotSteps"] == Math.Max(0, end - 500), "Неверный первый горячий ход.");
            if (end >= 500) hashes.Add((string)row["prefixSha256"]);
            if (end == 2120) Check((int)row["hotSwitches"] == 2, "Не воспроизведён повторный нагрев.");
        }
        hashes.Add((string)Observe("normalized", 5, 2000, 500, 1)["prefixSha256"]);
        Check(hashes.Count == 1, "Общий префикс до нагрева зависит от политики или длины заезда.");
        foreach (int n in new[] { 1, 499, 500, 501, 999, 1000, 1001, 2_000_000 })
            Observe("normalized", 5, 2000, n, 1);
        foreach (int repeat in new[] { 1, 5 })
        {
            Fixture($"repeat-{repeat}.gz", q, repeat: repeat);
            foreach (string mode in new[] { "uniform", "normalized", "adaptive" })
                Observe(mode, 100, 1501, 25, 3, repeat);
        }

        // Захват ровно на пороге завершает интервал, даже если следующий ход уже за границей заезда.
        foreach (var (policy, start, n) in new[] { ("uniform", 4, 1), ("adaptive", 1, 27) })
        {
            var border = Observe(policy, start, n, n);
            Check((int)border["captures"] == 1 && (int)border["pauseStep"] == 0 &&
                (int)border["recoveryStep"] == 0, "Захват на пороге ошибочно засчитан как пауза.");
            Observe(policy, start, n * 3, n);
        }
        CheckRecoveryMaps(checkpoint);
        RejectRecoveryOptions(common, checkpoint);
    }

    private static void CheckRecoveryMaps(string checkpoint)
    {
        const int threshold = 25;
        foreach (string policy in new[] { "normalized", "adaptive", "uniform" })
        foreach (int count in new[] { 1, 3 })
        {
            string[] args = ["--checkpoint", checkpoint, "--target-count", count.ToString(), "--policy-seed", "17",
                .. RecoveryPolicy(policy, threshold)];
            var rows = RecoveryPair(threshold, 3, [.. args, "--steps", "1501", "--starts", "5,-3",
                "--maps", "1:101,2:102,1:103"]);
            Check(rows.Count == 6, "Неполный пакет наблюдений паузы.");
            foreach (var row in rows)
            {
                int pause = (int)row["pauseStep"], recovery = (int)row["recoveryStep"];
                Check(pause is >= threshold and <= 1501 && (recovery == 0 || recovery > pause && recovery <= 1501),
                    "Нарушены границы паузы на карте.");
                // Сверяем префикс с полной трассой отдельной команды, остановленной на самой паузе.
                var prefix = Run(0, [.. args, "--steps", pause.ToString(), "--start", row["start"].ToString(),
                    "--family", row["family"].ToString(), "--seed", row["mapSeed"].ToString()])[0];
                Check((string)prefix["traceSha256"] == (string)row["prefixSha256"],
                    $"Неверный префикс {policy} на карте {row["family"]}:{row["mapSeed"]}.");
            }
        }
    }

    private static void RejectRecoveryOptions(string[] common, string checkpoint)
    {
        string[] input = [.. common, "--checkpoint", checkpoint, "--steps", "50", "--start", "5"];
        foreach (string n in new[] { "-1", "0", "2000001", "2147483648", "1.5", "1e2", "NaN" })
            Run(2, [.. input, "--policy", "uniform", RecoveryFlag, n]);
        Run(2, [.. input, "--policy", "uniform", RecoveryFlag]);
        Run(2, [.. input, "--policy", "uniform", RecoveryFlag, "1", RecoveryFlag, "1"]);
        foreach (string policy in new[] { "greedy", "epsilon --epsilon 0.1", "softmax --temperature 1.15" })
            CheckCommand("eval", 2, RecoveryFlag, [.. input, "--policy", .. policy.Split(' '), RecoveryFlag, "25"]);
        foreach (string n in new[] { "24", "26" })
            CheckCommand("eval", 2, RecoveryFlag, [.. input, .. RecoveryPolicy("adaptive", 25), RecoveryFlag, n]);
        RunCommand("train", 2, "--settings", WriteProfile(Profile()), "--steps", "1", RecoveryFlag, "1");
    }
}
