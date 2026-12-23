using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text.Json;
using System.Text.Json.Nodes;

internal sealed class EvaluationMasks
{
    public const int Horizon = 20_000;
    private const int MaskBytes = Horizon / 8, MaxFileBytes = 1024 * 1024;
    private readonly byte[] hot = new byte[MaskBytes], captures = new byte[MaskBytes];
    private readonly List<int[]> multiCaptures = new();

    // В заезд получателя попадают только расписание температуры и ссылки на источник.
    internal sealed record Donor(int Start, string TraceSha256, string FileSha256, byte[] HotMask)
    {
        public bool IsHot(int step) => Bit(HotMask, step);
    }

    private static bool Bit(byte[] mask, int step) => (mask[(step - 1) / 8] & (1 << ((step - 1) % 8))) != 0;

    public void Record(int step, bool isHot, int count)
    {
        int index = (step - 1) / 8;
        byte bit = (byte)(1 << ((step - 1) % 8));
        if (isHot) hot[index] |= bit;
        if (count > 0) captures[index] |= bit;
        if (count > 1) multiCaptures.Add([step, count]);
    }

    public void Write(JsonObject row)
    {
        row["hotMask"] = Convert.ToBase64String(hot);
        row["captureMask"] = Convert.ToBase64String(captures);
        row["multiCaptures"] = JsonSerializer.SerializeToNode(multiCaptures);
    }

    public static Donor[] ReadDonors(EvaluationOptions options, string checkpointSha256, long checkpointStep,
        int targetCount, string inputEncoding)
    {
        using var stream = File.OpenRead(options.YokedFrom);
        if (stream.Length is < 1 or > MaxFileBytes)
            throw new InvalidDataException("Для --yoked-from нужен непустой JSON размером до 1 МиБ.");
        var bytes = new byte[(int)stream.Length];
        stream.ReadExactly(bytes);
        if (stream.ReadByte() != -1) throw new InvalidDataException("Файл донора изменился при чтении.");
        string fileSha256 = Convert.ToHexString(SHA256.HashData(bytes)).ToLowerInvariant();
        try
        {
            using var document = JsonDocument.Parse(bytes, new JsonDocumentOptions { MaxDepth = 8 });
            var rows = document.RootElement;
            if (rows.GetArrayLength() != 3)
                throw new InvalidDataException("В файле донора требуются три заезда adaptive.");
            CheckNames(rows);
            var result = new Donor[3];
            var map = options.Maps[0];
            for (int i = 0; i < result.Length; i++)
            {
                var row = rows[i];
                int start = options.Starts[i];
                if (Int(row, "start") != start || Int(row, "family") != map.Family || Int(row, "mapSeed") != map.Seed ||
                    Int(row, "basePolicySeed") != options.BasePolicySeed ||
                    row.GetProperty("policySeed").GetUInt32() != unchecked((uint)(options.BasePolicySeed + start)) ||
                    row.GetProperty("checkpointSha256").GetString() != checkpointSha256 ||
                    row.GetProperty("checkpointStep").GetInt64() != checkpointStep ||
                    row.TryGetProperty("inputEncoding", out var encoding) != (inputEncoding != null) ||
                    (inputEncoding != null && encoding.GetString() != inputEncoding))
                    throw new InvalidDataException("Не совпали сеть, карта, порядок стартов или зерно политики донора.");
                if (row.GetProperty("policy").GetString() != "adaptive" || Int(row, "horizon") != Horizon ||
                    row.GetProperty("epsilon").ValueKind != JsonValueKind.Null ||
                    row.GetProperty("temperature").GetDouble() != options.Temperature ||
                    row.GetProperty("hotTemperature").GetDouble() != options.HotTemperature ||
                    Int(row, "patience") != options.Patience || Int(row, "recoveryPause") != options.RecoveryPause ||
                    Int(row, "actionRepeat") != 1 || Int(row, "targetCount") != targetCount ||
                    row.TryGetProperty("donorStart", out _) || row.TryGetProperty("donorFileSha256", out _) ||
                    row.TryGetProperty("donorTraceSha256", out _))
                    throw new InvalidDataException("Режим или параметры adaptive в файле донора не совпадают.");
                string trace = Hash(row, "traceSha256");
                byte[] hotMask = Decode(row, "hotMask");
                CheckSchedule(row, hotMask, targetCount, trace);
                result[i] = new Donor(start, trace, fileSha256, hotMask);
            }
            return result;
        }
        catch (Exception e) when (e is JsonException or KeyNotFoundException or InvalidOperationException or FormatException)
        {
            throw new InvalidDataException("Повреждён JSON донора или отсутствуют обязательные поля.", e);
        }
    }

    private static void CheckNames(JsonElement element)
    {
        if (element.ValueKind == JsonValueKind.Array)
        {
            foreach (var item in element.EnumerateArray()) CheckNames(item);
        }
        else if (element.ValueKind == JsonValueKind.Object)
        {
            var names = new HashSet<string>(StringComparer.Ordinal);
            foreach (var field in element.EnumerateObject())
            {
                if (!names.Add(field.Name)) throw new InvalidDataException("В JSON донора повторяется ключ.");
                CheckNames(field.Value);
            }
        }
    }

    private static int Int(JsonElement row, string name) => row.GetProperty(name).GetInt32();

    private static string Hash(JsonElement row, string name)
    {
        string text = row.GetProperty(name).GetString();
        if (text is not { Length: 64 } || text.All(c => c == '0') ||
            !text.All(c => c is >= '0' and <= '9' or >= 'a' and <= 'f'))
            throw new InvalidDataException("Некорректный SHA-256 трассы донора.");
        return text;
    }

    private static byte[] Decode(JsonElement row, string name)
    {
        string text = row.GetProperty(name).GetString();
        var bytes = new byte[MaskBytes];
        if (text == null || !Convert.TryFromBase64String(text, bytes, out int size) ||
            size != MaskBytes || Convert.ToBase64String(bytes) != text)
            throw new InvalidDataException("Маска донора должна быть канонической строкой base64 для 2500 байт.");
        return bytes;
    }

    private static void CheckSchedule(JsonElement row, byte[] hotMask, int targets, string trace)
    {
        byte[] captureMask = Decode(row, "captureMask");
        var multiple = new byte[Horizon + 1];
        int previous = 0;
        foreach (var pair in row.GetProperty("multiCaptures").EnumerateArray())
        {
            if (pair.GetArrayLength() != 2) throw new InvalidDataException("Для нескольких захватов нужна пара чисел.");
            int step = pair[0].GetInt32(), count = pair[1].GetInt32();
            if (step <= previous || step > Horizon || count < 2 || count > targets || !Bit(captureMask, step))
                throw new InvalidDataException("Неверный шаг или число одновременных захватов донора.");
            multiple[step] = (byte)count;
            previous = step;
        }
        var windows = row.GetProperty("windows");
        if (windows.GetArrayLength() != Horizon / 500) throw new InvalidDataException("Неполный набор окон донора.");
        int patience = Int(row, "patience"), lastCapture = 0, pause = 0, recovery = 0;
        int switches = 0, hotSteps = 0, hotCaptures = 0, score = 0, first = 0, tail = 0, windowScore = 0;
        int stationary = 0, longest = 0, maxPossible = 0, suffix = 0;
        bool wasHot = false;
        for (int step = 1; step <= Horizon; step++)
        {
            // Решение о температуре предшествует захвату на текущем ходу.
            bool isHot = step - 1 - lastCapture >= patience;
            if (Bit(hotMask, step) != isHot)
                throw new InvalidDataException("Температура донора расходится с предыдущими захватами.");
            int count = multiple[step] > 0 ? multiple[step] : Bit(captureMask, step) ? 1 : 0;
            if (isHot)
            {
                if (!wasHot) switches++;
                hotSteps++;
                hotCaptures += count;
            }
            wasHot = isHot;
            if (count > 0)
            {
                lastCapture = step;
                if (pause != 0 && recovery == 0) recovery = step;
            }
            else if (pause == 0 && step - lastCapture >= patience) pause = step;
            score += count;
            if (step <= 128) first += count;
            if (step > Horizon - 5000) tail += count;
            if (step % 500 != 0) continue;

            var window = windows[step / 500 - 1];
            int idle = Int(window, "stationarySteps"), run = Int(window, "maxStationaryRun");
            if (Int(window, "fromStep") != step - 499 || Int(window, "toStep") != step ||
                Int(window, "score") != score || Int(window, "captures") != score - windowScore ||
                run < 0 || run > idle || idle > 500 || idle > (501 - idle) * run)
                throw new InvalidDataException("Окно донора расходится с маской захватов или счётчиками остановок.");
            windowScore = score;
            stationary += idle;
            longest = Math.Max(longest, run);
            maxPossible = Math.Max(maxPossible, suffix + run);
            suffix = idle == 500 ? suffix + 500 : run;
        }
        int maxRun = Int(row, "maxStationaryRun"), stationaryTail = Int(row, "stationaryTail");
        if (Int(row, "stationarySteps") != stationary || maxRun < longest || maxRun > maxPossible ||
            stationaryTail < 0 || stationaryTail > maxRun || stationaryTail > suffix ||
            Int(row, "captures") != score || Int(row, "first128") != first || Int(row, "after128") != score - first ||
            Int(row, "tailWindow") != 5000 || Int(row, "tailCaptures") != tail ||
            Int(row, "hotSteps") != hotSteps || Int(row, "hotSwitches") != switches || Int(row, "hotCaptures") != hotCaptures ||
            Int(row, "pauseStep") != pause || Int(row, "recoveryStep") != recovery ||
            (Hash(row, "prefixSha256") == trace) != (pause == 0 || pause == Horizon))
            throw new InvalidDataException("Сводка донора расходится с масками или окнами.");
    }
}
