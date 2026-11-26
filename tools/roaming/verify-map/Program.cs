using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Threading.Tasks;
using TanksAI.Core;

// Проверка фиксированной карты, когда действия сохранённой сети зависят только от положения.
internal static class VerifyMap
{
    static int Main(string[] args)
    {
        CultureInfo.CurrentCulture = CultureInfo.InvariantCulture;
        if (args.Length != 2) { Console.Error.WriteLine("Укажите файл SQLite и ID контрольной точки."); return 2; }
        try
        {
            using (var db = new ExperimentRepository(args[0], readOnly: true))
            {
                var engine = db.LoadCheckpoint(args[1]);
                var s = engine.Settings;
                if (s.Sensor != SensorKind.Lidar || !s.LidarPosition || s.Shooting || s.EndOnCapture || s.Noisy)
                    throw new InvalidDataException("Требуется непрерывная модель с положением танка и четырьмя действиями.");
                var first = engine.Online.ParameterBlocks[0].Value;
                for (int neuron = 0; neuron < s.HiddenLayers[0]; neuron++)
                    for (int input = 0; input < s.ObservationSize - 2; input++)
                        if (first[neuron * s.ObservationSize + input] != 0)
                            throw new InvalidDataException("Действие сети зависит от других входов. Перебора координат недостаточно.");
                if (new[] { s.Width, s.Height, s.TankSize, s.MoveSpeed }.Any(v => v != Math.Floor(v)))
                    throw new InvalidDataException("Для этой проверки нужны целочисленные стартовые позиции, размеры и шаг.");
                return Check(engine);
            }
        }
        catch (Exception error) { Console.Error.WriteLine(error.Message); return 1; }
    }

    static int Check(TrainingEngine engine)
    {
        var s = engine.Settings;
        int width = (int)(s.Width - s.TankSize) + 1, height = (int)(s.Height - s.TankSize) + 1, stride = (int)s.MoveSpeed;
        int area = checked(width * height);
        var walls = s.EffectiveWalls().Select(w => new Box(w.X, w.Y, w.Width, w.Height)).ToArray();
        var free = new bool[area];
        var cells = new HashSet<int>();
        int columns = (int)Math.Ceiling(s.Width / 100.0);
        Func<int, int> cell = i => (int)((i % width + s.TankSize / 2) / 100) + columns * (int)((i / width + s.TankSize / 2) / 100);
        for (int i = 0; i < area; i++)
        {
            var body = new Box(i % width, i / width, s.TankSize, s.TankSize);
            bool valid = true;
            foreach (var wall in walls) if (body.Intersects(wall)) { valid = false; break; }
            if (valid) { free[i] = true; cells.Add(cell(i)); }
        }
        var next = new int[area];
        int threads = Math.Min(8, Environment.ProcessorCount);
        Parallel.For(0, threads, worker =>
        {
            var network = new QNetwork(s, new RandomSource(worker + 1));
            network.CopyWeightsFrom(engine.Online);
            int n = s.ObservationSize;
            var input = new float[n];
            for (int y = worker; y < height; y += threads)
            {
                input[n - 1] = (y + s.TankSize / 2) / s.Height;
                for (int x = 0; x < width; x++)
                {
                    int i = y * width + x;
                    if (!free[i]) continue;
                    input[n - 2] = (x + s.TankSize / 2) / s.Width;
                    int action = QNetwork.ArgMax(network.Forward(input));
                    TankEnvironment.DirectionVector(action, out float dx, out float dy);
                    int tx = x + (int)dx * stride, ty = y + (int)dy * stride;
                    next[i] = tx >= 0 && tx < width && ty >= 0 && ty < height && free[ty * width + tx] ? ty * width + tx : i;
                }
            }
        });
        var incoming = new int[area];
        int starts = 0, blocked = 0;
        for (int i = 0; i < area; i++) if (free[i]) { starts++; incoming[next[i]]++; if (next[i] == i) blocked++; }
        // Удаляем префиксы маршрутов. Все оставшиеся координаты принадлежат периодическим маршрутам.
        var order = new List<int>(starts);
        for (int i = 0; i < area; i++) if (free[i] && incoming[i] == 0) order.Add(i);
        for (int p = 0; p < order.Count; p++) if (--incoming[next[order[p]]] == 0) order.Add(next[order[p]]);
        var periods = new List<int>();
        var covered = new List<int>();
        for (int i = 0; i < area; i++)
        {
            if (incoming[i] == 0) continue;
            int j = i, length = 0;
            var visited = new HashSet<int>();
            do { incoming[j] = 0; length++; visited.Add(cell(j)); j = next[j]; } while (j != i);
            periods.Add(length); covered.Add(visited.Count);
        }
        var depth = new int[area];
        for (int p = order.Count - 1; p >= 0; p--) depth[order[p]] = 1 + depth[next[order[p]]];
        Console.WriteLine($"starts={starts} blocked={blocked} cycles={periods.Count} min_period={periods.Min()} max_period={periods.Max()} max_entry={depth.Max()} min_cells={covered.Min()} max_cells={covered.Max()} accessible_cells={cells.Count}");
        return blocked == 0 && covered.Min() * 2 >= cells.Count ? 0 : 1;
    }
}
