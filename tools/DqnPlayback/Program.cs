using System.Globalization;
using System.IO.Compression;
using System.Text.Json;
using TanksAI.Core;

// Отдельная проверка замороженных сетей E130. Методы обучения здесь не вызываются.
// Аргументы: каталог локальных checkpoint, шаги через запятую, режимы, первый seed,
// число стартов, длина эпизода путь для необязательной записи JSON
// и необязательный номер первого хода в записи. Всегда воспроизводим с нулевого хода.
CultureInfo.DefaultThreadCurrentCulture = CultureInfo.InvariantCulture;
if (args.Length is not (6 or 7 or 8)) throw new ArgumentException("Укажите 6 аргументов и при необходимости путь записи и первый ход.");
var steps = args[1].Split(',').Select(long.Parse).ToArray();
var modes = args[2].Split(',');
int first = int.Parse(args[3]), count = int.Parse(args[4]), limit = int.Parse(args[5]);
if (limit < 500 || limit > 25000 || limit % 500 != 0 || count < 1 || (long)first + count > int.MaxValue) throw new ArgumentOutOfRangeException();
bool capture = args.Length >= 7;
int skip = args.Length == 8 ? int.Parse(args[7]) : 0;
if (skip < 0 || skip >= limit) throw new ArgumentOutOfRangeException(nameof(skip));
if (capture && (count != 1 || modes.Length != 1 || steps.Length != 1))
    throw new ArgumentException("Снимки сохраняются только для одного эпизода.");
var jobs = from step in steps from mode in modes select (step, mode);
var output = new System.Collections.Concurrent.ConcurrentBag<string>();
Parallel.ForEach(jobs, new ParallelOptions { MaxDegreeOfParallelism = 4 }, job =>
{
    var (step, mode) = job;
    var file = Path.Combine(args[0], step + ".gz");
    using var stream = File.OpenRead(file);
    using var reader = new BinaryReader(new GZipStream(stream, CompressionMode.Decompress));
    if (reader.ReadString() != "TANKSAI" || reader.ReadInt32() != 1) throw new InvalidDataException();
    string json = reader.ReadString();
    var cfg = ExperimentSettings.FromJson(json);
    if (reader.ReadInt64() != step || !cfg.Noisy || cfg.Shooting || cfg.ActionCount != 4 ||
        cfg.EvaluationActionRepeat != 1 || cfg.EndOnCapture || cfg.ObservationSize != 48 ||
        !cfg.HiddenLayers.SequenceEqual(new[] { 64, 32 })) throw new InvalidDataException("Нужен снимок E130.");
    reader.ReadInt64(); reader.ReadInt64(); reader.ReadInt64();
    reader.ReadInt32(); reader.ReadSingle(); reader.ReadSingle();
    new RandomSource(0).Read(reader);
    // В отличие от облегчённого чтения для штатного показа, здесь нужны и Mean, и Sigma.
    var net = new QNetwork(cfg, new RandomSource(0));
    net.Read(reader);
    long updates = net.Updates;
    var rules = new CheckpointArenaRules(cfg, json, cfg.ObservationSize, false);
    if (rules.LegacyObservations || rules.FractionalSpawns || net.ParameterCount != 10762)
        throw new InvalidDataException("Изменился формат модели.");
    bool noisy = mode == "N" || mode.StartsWith("B");
    if (mode.StartsWith("B") || mode.StartsWith("S"))
    {
        cfg.PlaybackTemperature = float.Parse(mode.Substring(1), CultureInfo.InvariantCulture);
        if (!float.IsFinite(cfg.PlaybackTemperature) || cfg.PlaybackTemperature <= 0)
            throw new InvalidDataException("Нужна положительная температура.");
    }
    else if (mode is "G" or "N" or "R" or "E") cfg.PlaybackTemperature = 0;
    else throw new ArgumentException(mode);
    float[] input = new float[cfg.ObservationSize];
    for (int seed = first; seed < first + count; seed++)
    {
        var world = new TankEnvironment(cfg, seed, rules);
        var actions = CheckpointPlayback.CreateActionRandom(seed);
        // Отдельный поток шума сохраняет одинаковые возмущения в N и B на общем шаге.
        var noise = new RandomSource(unchecked(seed ^ 0x692C7D15));
        var trace = capture ? new List<WorldSnapshot>() : null;
        if (skip == 0) trace?.Add(world.Snapshot());
        // Площадь посещения оценивается по координатам центра танка, без передачи этих данных агенту.
        var sectors = new HashSet<(int, int)>();
        var fine = new HashSet<(int, int)>();
        void Visit()
        {
            int x = (int)world.Tank.CenterX, y = (int)world.Tank.CenterY;
            sectors.Add((x / 100, y / 100));
            fine.Add((x / 50, y / 50));
        }
        Visit();
        int previous = 0, gap = 0, half = 0, first500 = 0, activeBlocks = 0, lastScore = 0, lastStep = 0;
        for (int k = 1; k <= limit; k++)
        {
            int action;
            if (mode == "R") action = actions.Next(cfg.ActionCount);
            else
            {
                world.Observe(input);
                net.ResetNoise(noise, noisy);
                action = mode == "E" && actions.Unit() < 0.05 ? actions.Next(cfg.ActionCount)
                    : TrainingEngine.SelectEvaluationAction(cfg, input, net, actions);
            }
            var result = world.Step(action);
            Visit();
            if (result.Done && k < limit) throw new InvalidDataException("Преждевременный конец эпизода.");
            if (world.Score > previous)
            {
                gap = Math.Max(gap, k - lastStep - 1);
                lastStep = k;
                previous = world.Score;
            }
            if (k == limit / 2) half = world.Score;
            if (k == 500) first500 = world.Score;
            if (k % 500 == 0) { if (world.Score > lastScore) activeBlocks++; lastScore = world.Score; }
            if (k >= skip) trace?.Add(world.Snapshot());
        }
        if (net.Updates != updates) throw new InvalidOperationException("Веса изменились.");
        gap = Math.Max(gap, limit - lastStep);
        output.Add($"{step},{mode},{seed},{limit},{world.Score},{half},{first500},{activeBlocks},{gap},{lastStep},{sectors.Count},{fine.Count}");
        if (capture)
        {
            using var fileOut = new FileStream(args[6], FileMode.CreateNew);
            JsonSerializer.Serialize(fileOut, trace, new JsonSerializerOptions { IncludeFields = true });
        }
    }
});
Console.WriteLine("step,mode,seed,length,score,half,first500,active500,maxGap,lastHit,visited100,visited50");
foreach (string row in output.OrderBy(x => x, StringComparer.Ordinal)) Console.WriteLine(row);
