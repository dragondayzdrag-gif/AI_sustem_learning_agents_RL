using System.Reflection;
using System.Text.Json.Nodes;
using TanksAI.Core;

internal static partial class TransferTests
{
    private const string InputPrefix = "blame-input-v1:";

    private static ExperimentSettings LidarProfile(string notes)
    {
        var p = Profile();
        p.Notes = notes;
        p.Width = 480;
        p.Height = 320;
        p.Sensor = SensorKind.Lidar;
        p.TargetCount = 1;
        p.Seed = 2; // При этом зерне отключение каждой кодировки меняет хотя бы одно решение.
        p.EpsilonStart = p.EpsilonEnd = 1; // Одинаковые действия при обучении всех вариантов.
        Check(p.ObservationSize == 38, "У контрольного лидара должно быть 38 входов.");
        return p;
    }

    private static void CheckPositions()
    {
        // Координаты центров. Ширина танка и цели разная, так что ошибка на полуширину заметна.
        foreach (var (x, y, tx, ty) in new (int, int, int, int)[]
        {
            (240,160,120,80), (240,160,120,240), (240,160,360,80), (240,160,360,240),
            (240,160,40,159), (240,160,40,161), (20,20,450,290), (450,290,20,20)
        })
        {
            float[] Read(string notes)
            {
                var p = LidarProfile(notes);
                var env = new TankEnvironment(p, 17);
                const BindingFlags flags = BindingFlags.Instance | BindingFlags.NonPublic;
                typeof(TankEnvironment).GetField("tank", flags).SetValue(env, new Box(x - 12, y - 12, 24, 24));
                ((Box[])env.Targets)[0] = new Box(tx - 10, ty - 10, 20, 20);
                var input = new float[p.ObservationSize];
                env.Observe(input);
                Check(input.All(float.IsFinite), $"Неконечный вход для {notes}.");
                return input;
            }

            var original = Read("");
            float dx = tx - x, dy = ty - y;
            double distance = Math.Sqrt(dx * dx + dy * dy);
            Check(Math.Abs(original[36] - Math.Atan2(dy, dx) / Math.PI) < 1e-6 &&
                Math.Abs(original[37] - distance / 1200) < 1e-6, "Неверные штатные полярные координаты.");
            foreach (string name in new[] { "xy1200", "polar300", "xy300" })
            {
                var input = Read(InputPrefix + name);
                Check(input.AsSpan(0, 36).SequenceEqual(original.AsSpan(0, 36)), $"Изменено начало вектора {name}.");
                int scale = name == "xy1200" ? 1200 : 300;
                Check(name == "polar300"
                    ? input[36] == original[36] && Math.Abs(input[37] - distance / 300) < 1e-6
                    : input[36] == dx / scale && input[37] == dy / scale,
                    $"Неверные признаки {name} при смещении цели ({dx}, {dy}).");
            }
        }
    }

    // Воспроизводим заезд на штатных наблюдениях. Два последних числа вычисляем вручную
    // из геометрии ближайшей цели, затем подаём их сети из проверяемой контрольной точки.
    private static string LidarTrace(QNetwork network, int start, int count, string name, int horizon)
    {
        var p = LidarProfile("");
        p.TargetCount = count;
        p.EpisodeSteps = horizon + 1;
        var env = new TankEnvironment(p, start);
        var vector = new float[38];
        using var trace = new MemoryStream();
        using var writer = new BinaryWriter(trace);
        int action = 0;
        for (int step = 1; step <= horizon; step++)
        {
            if ((step - 1) % p.EvaluationActionRepeat == 0)
            {
                env.Observe(vector);
                var tank = env.Tank;
                var target = env.Targets.MinBy(t => Math.Pow(t.CenterX - tank.CenterX, 2) + Math.Pow(t.CenterY - tank.CenterY, 2));
                float dx = target.CenterX - tank.CenterX, dy = target.CenterY - tank.CenterY;
                if (name == "polar300") vector[37] = MathF.Sqrt(dx * dx + dy * dy) / 300;
                if (name is "xy300" or "xy1200")
                {
                    int scale = name == "xy300" ? 300 : 1200;
                    vector[36] = dx / scale;
                    vector[37] = dy / scale;
                }
                float[] q = network.Forward(vector);
                action = Array.IndexOf(q, q.Max());
            }
            env.Step(action);
            writer.Write(step);
            writer.Write(env.Tank.X);
            writer.Write(env.Tank.Y);
            writer.Write(env.Snapshot().Direction);
            writer.Write(action);
            writer.Write(env.Score);
        }
        return Hash(trace.ToArray());
    }

    private static void VerifyInputEncoding(string[] common)
    {
        CheckPositions();
        var weights = new HashSet<string>();
        string plain = null;
        foreach (string notes in new[] { "", "заметка " + InputPrefix + "xy300", InputPrefix + "xy1200",
            InputPrefix + "polar300", InputPrefix + "xy300" })
        {
            string name = notes.StartsWith(InputPrefix, StringComparison.Ordinal) ? notes[InputPrefix.Length..] : null;
            var p = LidarProfile(notes);
            void Metadata(JsonObject obj)
            {
                Check(obj.ContainsKey("inputEncoding") == (name != null) && (string)obj["inputEncoding"] == name,
                    $"Неверное поле inputEncoding для «{notes}».");
            }
            JsonObject Summary(TrainingResult result)
            {
                string path = Path.Combine(Path.GetDirectoryName(result.Checkpoint), "summary.json");
                var summary = JsonNode.Parse(File.ReadAllBytes(path)).AsObject();
                Metadata(summary);
                return summary;
            }

            var full = Train(p, 48);
            var summary = Summary(full);
            string sha = (string)summary["checkpointSha256"];
            string weight = (string)summary["weightsSha256"];
            Check(weight?.Length == 64, "Отсутствует хеш весов.");
            if (notes == "") plain = full.Checkpoint;
            if (notes == "" || name != null)
                Check(weights.Add(weight), $"При смене кодировки на {name} совпали веса двух сетей.");
            else Check(weights.Contains(weight), "Обычная заметка изменила обучение.");
            if (name != null)
            {
                var prefix = Train(p, 23);
                var resumed = Train(p, 48, parent: prefix.Checkpoint);
                var continued = Summary(resumed);
                Check((string)continued["inputCheckpointSha256"] == (string)Summary(prefix)["checkpointSha256"] &&
                    (int)continued["initialSteps"] == 23 && (string)continued["checkpointSha256"] == sha &&
                    File.ReadAllBytes(resumed.Checkpoint).SequenceEqual(File.ReadAllBytes(full.Checkpoint)),
                    $"Продолжение с шага 23 изменило результат {name}.");
                RunCommand("train", 1, "--settings", WriteProfile(LidarProfile("")), "--steps", "48",
                    "--checkpoint", prefix.Checkpoint);
            }

            using var restored = TrainingEngine.Restore(File.ReadAllBytes(full.Checkpoint));
            const int horizon = 64;
            int[] starts = [5, 100, -3];
            bool differsFromPlain = false;
            foreach (int count in new[] { 1, 3 })
            {
                string[] extra = count == 1 ? [] : ["--target-count", count.ToString()];
                var rows = Run(0, [.. common, "--checkpoint", full.Checkpoint, "--steps", horizon.ToString(),
                    "--starts", string.Join(',', starts), "--policy", "greedy", .. extra]);
                Check(rows.Count == starts.Length, "Пропущен старт лидара.");
                for (int i = 0; i < starts.Length; i++)
                {
                    var row = rows[i].AsObject();
                    Metadata(row);
                    string trace = (string)row["traceSha256"];
                    Check((int)row["start"] == starts[i] && (string)row["checkpointSha256"] == sha &&
                        (count == 1 ? !row.ContainsKey("targetCount") : (int)row["targetCount"] == count) &&
                        trace == LidarTrace(restored.Online, starts[i], count, name, horizon),
                        $"Разошлась траектория «{notes}», старт {starts[i]}, целей {count}.");
                    if (name != null && !differsFromPlain)
                        differsFromPlain = trace != LidarTrace(restored.Online, starts[i], count, null, horizon);
                }
            }
            Check(name == null || differsFromPlain, $"Контрольные заезды нечувствительны к отключению {name}.");
        }
        RejectInvalidEncoding(common, plain);
    }

    private static void RejectInvalidEncoding(string[] common, string plain)
    {
        void RejectProfile(ExperimentSettings p) =>
            CheckCommand("train", 1, "blame-input-v1", "--settings", WriteProfile(p), "--steps", "1");
        void RejectPlayback(string source, string notes)
        {
            string input = RewritePlayback(source, $"tag-{runs + 1}.gz", json => json["Notes"] = notes);
            CheckCommand("eval", 1, "blame-input-v1", [.. common, "--checkpoint", input, "--steps", "1",
                "--start", "5", "--policy", "greedy"]);
        }
        foreach (string invalid in new[] { "", "XY300", "xy300 ", "polar1200", "xy300\nтекст" })
        {
            RejectProfile(LidarProfile(InputPrefix + invalid));
            RejectPlayback(plain, InputPrefix + invalid);
        }
        foreach (Action<ExperimentSettings> change in new Action<ExperimentSettings>[]
        {
            p => p.Sensor = SensorKind.Coordinates, p => p.LidarOnly = true, p => p.LidarPosition = true,
            p => p.LidarRotate = true, p => p.Shooting = true, p => p.Device = TrainingDevice.GPU,
            p => p.Width = 481, p => p.Height = 321, p => p.LidarLevel = 3
        })
        {
            var p = LidarProfile(InputPrefix + "xy300");
            change(p);
            RejectProfile(p);
        }
        // Ровно 38 входов исключают отказ лишь из-за размера старого наблюдения.
        string legacy = LegacyPlaybackFixture(plain, level: 9);
        Run(0, [.. common, "--checkpoint", legacy, "--steps", "1", "--start", "5", "--policy", "greedy"]);
        RejectPlayback(legacy, InputPrefix + "xy300");
    }
}
