using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using TanksAI.Core;

internal readonly record struct EvaluationMap(int Family, int Seed);

internal sealed record EvaluationOptions(
    string CheckpointPath, EvaluationMap[] Maps, int[] Starts, string Policy,
    int BasePolicySeed, double? Epsilon, double? Temperature, int Steps, string OutputPath,
    double? HotTemperature, int? Patience, int? TargetCount = null, int? RecoveryPause = null,
    bool RecordMasks = false, string YokedFrom = null);

internal static class Program
{
    private const string Usage = """
        BlameTransfer train --settings <профиль.json> --steps <абсолютный шаг> --out <новый каталог>
          [--checkpoint <вход.gz> | --sampling-seed <Int32>] [--replay-draws-per-step <N>]
          --sampling-seed задаёт зерно после инициализации сетей только при обучении с нуля.
          Исследование и выборка из replay используют общий генератор. По умолчанию разница в расходе
          случайных чисел при изменении размера пакета не компенсируется.
          --replay-draws-per-step резервирует для replay ровно N чисел на каждый переход, включая прогрев.
          Требуются CPU, Noisy=false, EpsilonGreedy, LinearRandom или FixedRandom и BatchSize × GradientSteps ≤ N ≤ 1024.
          При продолжении восстанавливается сохранённый генератор. Для продолжения с резервом повторите то же N
          и сохраните рядом с checkpoint его summary.json. Без сводки доступно только обычное продолжение без резерва.
        BlameTransfer eval --checkpoint <вход.gz> (--family <номер> --seed <карта> | --maps "1:101,2:102,1:103")
          (--start <старт> | --starts <1,2,3>)
          --policy <greedy|uniform|epsilon|softmax|normalized|adaptive|yoked> --policy-seed <целое> --steps <длина> --out <новый файл.json>
          --maps принимает до 72 разных пар семейство:зерно (семейства 0…2, зерно Int32).
          Результаты идут в порядке карт, для каждой карты — в порядке стартов.
          [--target-count <1…32>] меняет число целей только для этой оценки. Доступно для современных профилей без стрельбы.
          Для epsilon укажите --epsilon <0…1>, для softmax, normalized и adaptive укажите --temperature <число больше нуля>.
          Для adaptive также укажите --hot-temperature <выше базовой> и --patience <целое число ходов без захвата от 1>.
          После этого числа ходов температура повышается со следующего хода и возвращается к базовой после захвата.
          [--recovery-pause <1…2000000>] отмечает первую паузу из N ходов без захвата и первый захват после неё.
          Доступно для normalized, uniform, adaptive и yoked. Для adaptive и yoked укажите N, равное --patience.
          --policy adaptive --record-masks 1 сохраняет маски температуры и захватов для трёх стартов на одной карте.
          --policy yoked --yoked-from <adaptive.json> берёт расписание температуры следующего старта по кругу.
          В обоих случаях нужны --steps 20000 --temperature 1.8 --hot-temperature 6 --patience 1000 --recovery-pause 1000,
          одна или три цели, отключённая стрельба и повтор действия 1.
          --family -1 оставляет исходную карту. Длина оценки от 1 до 2 000 000 ходов.
          Зерно политики равно сумме --policy-seed и старта по модулю 2^32.
          При оценке из состояния обучения загружаются только настройки и веса. Сверьте checkpointSha256 с источником.
        """;

    private sealed class UsageException(string message) : Exception(message) { }

    public static int Main(string[] args)
    {
        if (args is ["--help"] or ["-h"])
        {
            Console.WriteLine(Usage);
            return 0;
        }
        try
        {
            if (args.Length == 0 || args[0] is not ("train" or "eval"))
                throw new UsageException("Выберите команду train или eval.");
            var options = new Dictionary<string, string>(StringComparer.Ordinal);
            for (int i = 1; i < args.Length; i += 2)
            {
                if (!args[i].StartsWith("--", StringComparison.Ordinal) || i + 1 == args.Length ||
                    string.IsNullOrWhiteSpace(args[i + 1]) || args[i + 1].StartsWith("--", StringComparison.Ordinal))
                    throw new UsageException("Каждый ключ должен иметь одно значение.");
                if (!options.TryAdd(args[i], args[i + 1]))
                    throw new UsageException("Нельзя повторять ключи.");
            }

            string output = CheckedPath(Take(options, "--out"));
            if (File.Exists(output) || Directory.Exists(output))
                throw new UsageException("Путь --out уже занят. Выберите новый путь.");
            if (args[0] == "train")
            {
                string settings = CheckedPath(Take(options, "--settings"));
                string checkpoint = options.Remove("--checkpoint", out var path) ? CheckedPath(path) : null;
                int? samplingSeed = options.Remove("--sampling-seed", out var seed) ? Integer(seed, "--sampling-seed") : null;
                if (checkpoint != null && samplingSeed.HasValue)
                    throw new UsageException("Нельзя сочетать --sampling-seed с --checkpoint. При продолжении используется сохранённый генератор.");
                int? replayDrawsPerStep = options.Remove("--replay-draws-per-step", out var draws)
                    ? Integer(draws, "--replay-draws-per-step") : null;
                if (replayDrawsPerStep is < 1 or > 1024)
                    throw new UsageException("--replay-draws-per-step должен быть от 1 до 1024.");
                if (!long.TryParse(Take(options, "--steps"), NumberStyles.None, CultureInfo.InvariantCulture,
                                   out long steps) || steps <= 0)
                    throw new UsageException("Абсолютный шаг должен быть положительным целым числом.");
                RequireNoExtraOptions(options);
                Training.Run(settings, steps, checkpoint, output, samplingSeed, replayDrawsPerStep);
            }
            else
            {
                var evaluation = ParseEvaluation(options, output);
                RequireNoExtraOptions(options);
                Evaluation.Run(evaluation);
            }
            return 0;
        }
        catch (UsageException error)
        {
            Console.Error.WriteLine(error.Message);
            Console.Error.WriteLine(Usage);
            return 2;
        }
        catch (InvalidDataException error)
        {
            Console.Error.WriteLine(error.Message);
        }
        catch (Exception error)
        {
            // Системные ошибки могут содержать локальные пути или фрагменты входных данных.
            Console.Error.WriteLine($"Команда не выполнена ({error.GetType().Name}). Проверьте входные файлы, настройки и доступ к каталогу результата.");
        }
        return 1;
    }

    private static EvaluationMap[] ParseMaps(Dictionary<string, string> options)
    {
        if (!options.Remove("--maps", out var maps))
        {
            int family = Integer(Take(options, "--family"), "--family");
            if (family < -1 || family >= BlameArena.FamilyCount)
                throw new UsageException($"Укажите --family от -1 до {BlameArena.FamilyCount - 1}.");
            return [new EvaluationMap(family, Integer(Take(options, "--seed"), "--seed"))];
        }
        if (options.ContainsKey("--family") || options.ContainsKey("--seed"))
            throw new UsageException("Нельзя сочетать --maps с --family или --seed.");

        const int maxMaps = 72;
        var entries = maps.Split(',', maxMaps + 1, StringSplitOptions.None);
        if (entries.Length > maxMaps) throw new UsageException($"В --maps допустимо не более {maxMaps} карт.");
        var result = new EvaluationMap[entries.Length];
        var seen = new HashSet<EvaluationMap>();
        for (int i = 0; i < entries.Length; i++)
        {
            var pair = entries[i].Split(':', 3, StringSplitOptions.None);
            if (pair.Length != 2 || !int.TryParse(pair[0], NumberStyles.None, CultureInfo.InvariantCulture, out int family)
                || family >= BlameArena.FamilyCount)
                throw new UsageException("Для --maps задайте пары семейство:зерно через запятую. Семейства от 0 до 2.");
            result[i] = new EvaluationMap(family, Integer(pair[1], "--maps"));
            if (!seen.Add(result[i])) throw new UsageException("Пары в --maps не должны повторяться.");
        }
        return result;
    }

    private static EvaluationOptions ParseEvaluation(Dictionary<string, string> options, string output)
    {
        string checkpoint = CheckedPath(Take(options, "--checkpoint"));
        var maps = ParseMaps(options);
        int baseSeed = Integer(Take(options, "--policy-seed"), "--policy-seed");
        int? targetCount = options.Remove("--target-count", out var count) ? Integer(count, "--target-count") : null;
        if (targetCount is < 1 or > 32) throw new UsageException("Укажите --target-count от 1 до 32.");
        int steps = Integer(Take(options, "--steps"), "--steps");
        if (steps is < 1 or > 2_000_000) throw new UsageException("Длина оценки должна быть от 1 до 2 000 000 ходов.");
        if (options.ContainsKey("--start") == options.ContainsKey("--starts"))
            throw new UsageException("Укажите ровно один из ключей --start или --starts.");
        int[] starts = options.Remove("--start", out var start)
            ? [Integer(start, "--start")]
            : Take(options, "--starts").Split(',').Select(s => Integer(s, "--starts")).ToArray();
        if (starts.Distinct().Count() != starts.Length)
            throw new UsageException("Значения в --starts должны быть разными.");

        string policy = Take(options, "--policy");
        double? epsilon = null, temperature = null, hotTemperature = null;
        int? patience = null;
        switch (policy)
        {
            case "greedy":
            case "uniform":
                break;
            case "epsilon":
                epsilon = Number(options, "--epsilon");
                if (epsilon < 0 || epsilon > 1) throw new UsageException("Требуется 0 ≤ ε ≤ 1.");
                break;
            case "softmax":
            case "normalized":
            case "adaptive":
            case "yoked":
                temperature = Number(options, "--temperature");
                if (temperature <= 0) throw new UsageException("Температура должна быть больше нуля.");
                if (policy is "adaptive" or "yoked")
                {
                    hotTemperature = Number(options, "--hot-temperature");
                    if (hotTemperature <= temperature)
                        throw new UsageException("--hot-temperature должна быть выше --temperature.");
                    patience = Integer(Take(options, "--patience"), "--patience");
                    if (patience <= 0) throw new UsageException("--patience должно быть больше нуля.");
                }
                break;
            default:
                throw new UsageException("Неизвестная политика выбора действия.");
        }
        int? recoveryPause = options.Remove("--recovery-pause", out var pause) ? Integer(pause, "--recovery-pause") : null;
        if (recoveryPause.HasValue)
        {
            if (recoveryPause is < 1 or > 2_000_000)
                throw new UsageException("Укажите --recovery-pause от 1 до 2 000 000.");
            if (policy is not ("normalized" or "adaptive" or "uniform" or "yoked"))
                throw new UsageException("--recovery-pause доступен только для normalized, adaptive, uniform и yoked.");
            if ((policy is "adaptive" or "yoked") && recoveryPause != patience)
                throw new UsageException("Для adaptive и yoked значение --recovery-pause должно совпадать с --patience.");
        }
        bool recordMasks = options.Remove("--record-masks", out var flag);
        if (recordMasks && (flag != "1" || policy != "adaptive"))
            throw new UsageException("Ключ --record-masks 1 доступен только для adaptive.");
        string yokedFrom = policy == "yoked" ? CheckedPath(Take(options, "--yoked-from")) : null;
        if (recordMasks || yokedFrom != null)
        {
            if (maps.Length != 1 || starts.Length != 3 || (targetCount.HasValue && targetCount is not (1 or 3)))
                throw new UsageException("Для масок нужны одна карта, три разных старта и одна или три цели.");
            if (steps != EvaluationMasks.Horizon || temperature != 1.8 || hotTemperature != 6 ||
                patience != 1000 || recoveryPause != 1000)
                throw new UsageException("Для масок нужны --steps 20000 --temperature 1.8 --hot-temperature 6 --patience 1000 --recovery-pause 1000.");
        }
        return new EvaluationOptions(checkpoint, maps, starts, policy, baseSeed, epsilon, temperature,
                                     steps, output, hotTemperature, patience, targetCount, recoveryPause,
                                     recordMasks || yokedFrom != null, yokedFrom);
    }

    private static string CheckedPath(string value)
    {
        string path = Path.GetFullPath(value);
        if (OperatingSystem.IsWindows() && (path.StartsWith(@"\\", StringComparison.Ordinal) || path.AsSpan(2).Contains(':')))
            throw new UsageException("Укажите обычный путь на локальном томе.");

        // Сначала проверяем родительские каталоги, чтобы не проходить через ссылку или junction.
        var parts = new Stack<DirectoryInfo>();
        for (var part = new DirectoryInfo(path); part != null; part = part.Parent)
            parts.Push(part);
        foreach (var part in parts)
        {
            if (part.Name.TrimEnd(' ', '.').Equals("saves", StringComparison.OrdinalIgnoreCase))
                throw new UsageException("Архив saves недоступен для этой команды.");
            FileAttributes attributes = part.Attributes;
            if (attributes != (FileAttributes)(-1) && (attributes & FileAttributes.ReparsePoint) != 0)
                throw new UsageException("В пути обнаружена ссылка или перенаправление.");
        }
        return path;
    }

    private static void RequireNoExtraOptions(Dictionary<string, string> options)
    {
        if (options.Count != 0) throw new UsageException("Передан лишний или несовместимый ключ.");
    }

    private static string Take(Dictionary<string, string> options, string key) =>
        options.Remove(key, out string value) ? value : throw new UsageException($"Укажите {key}.");

    private static int Integer(string text, string key) =>
        int.TryParse(text, NumberStyles.AllowLeadingSign, CultureInfo.InvariantCulture, out int value)
            ? value : throw new UsageException($"Для {key} требуется 32-битное целое число.");

    private static double Number(Dictionary<string, string> options, string key) =>
        double.TryParse(Take(options, key), NumberStyles.Float, CultureInfo.InvariantCulture, out double value) && double.IsFinite(value)
            ? value : throw new UsageException($"Для {key} требуется конечное число. Десятичный разделитель — точка.");
}
