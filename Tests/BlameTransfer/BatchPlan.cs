using System.Text.Json.Nodes;
using TanksAI.Core;

internal static partial class TransferTests
{
    private static void VerifyBatchPlan()
    {
        const int boundary = 41472, sampling = 742;
        const string prefix = "blame-batch-v1:";
        var p = Profile();
        p.ReplayCapacity = 1152;
        p.WarmupSteps = 1028;
        p.TrainEvery = 4;
        p.GradientSteps = 1;
        p.NStep = 3;
        p.EpsilonStart = p.EpsilonEnd = .375f;
        p.Noisy = false;
        p.Policy = ActionPolicy.EpsilonGreedy;
        p.PrioritizedReplay = true;
        p.BatchSize = 16;
        p.Notes = "Сравнение с " + prefix + "16-32";

        JsonObject Summary(string path) =>
            JsonNode.Parse(File.ReadAllBytes(Path.Combine(Path.GetDirectoryName(path), "summary.json"))).AsObject();
        var ordinary = Train(p, 32, sampling, draws: 32);
        var legacy = Summary(ordinary.Checkpoint);
        Check(!legacy.ContainsKey("batchPlan") && !legacy.ContainsKey("batchSwitchStep") &&
              !legacy.ContainsKey("batchExamples"), "Прежняя сводка получила поля смены пакета.");

        p.Notes = prefix + "16-32";
        foreach (Action<ExperimentSettings> change in new Action<ExperimentSettings>[]
        {
            s => s.Notes = prefix, s => s.Notes = prefix + "32-32", s => s.Notes += " ",
            s => s.BatchSize = 32, s => s.Noisy = true, s => s.Device = TrainingDevice.GPU,
            s => s.TrainEvery = 8, s => s.GradientSteps = 2, s => s.WarmupSteps = 1024, s => s.NStep = 1
        })
        {
            var bad = p.Copy();
            change(bad);
            RunCommand("train", 1, "--settings", WriteProfile(bad), "--steps", "1", DrawsFlag, "32");
        }
        RunCommand("train", 1, "--settings", WriteProfile(p), "--steps", "1");
        RunCommand("train", 1, "--settings", WriteProfile(p), "--steps", "1", DrawsFlag, "33");
        RunCommand("train", 1, "--settings", WriteProfile(p), "--steps", "33", DrawsFlag, "32",
                   "--checkpoint", ordinary.Checkpoint);

        foreach (var (first, last) in new[] { (16, 32), (32, 16) })
        {
            string plan = $"{first}-{last}";
            p.Notes = prefix + plan;
            p.BatchSize = first;
            // Сеть с одним слоем из четырёх нейронов. С нуля строим только один общий префикс.
            var start = Train(p, boundary - 1, sampling, draws: 32);
            void VerifySegment(string path, int from, int to, int updates, int examples)
            {
                var s = Summary(path);
                byte[] bytes = File.ReadAllBytes(path);
                using var restored = TrainingEngine.Restore(bytes);
                Check((string)s["batchPlan"] == plan && (int)s["batchSwitchStep"] == boundary &&
                      (long)s["batchExamples"] == examples && (long)s["updates"] == updates &&
                      (long)s["initialSteps"] == from && (long)s["steps"] == to &&
                      (long)s["extraReplayDraws"] == (to - from) * 32L - examples,
                      $"Неверный расход пакета {plan} за отрезок {from}…{to}.");
                Check((string)s["checkpointSha256"] == Hash(bytes) && restored.Settings.ToJson() == p.ToJson()
                      && restored.Steps == to && StateOf(Generator(restored)) == ReservedState(p, to, sampling, 32),
                      $"Нарушена совместимость профиля или состояние RNG для {plan} на шаге {to}.");
            }

            string Continue(string source, int from, int to, int updates, int examples)
            {
                string dir = RunCommand("train", 0, "--settings", start.Profile, "--steps", to.ToString(),
                                        "--checkpoint", source, DrawsFlag, "32");
                string path = Path.Combine(dir, "checkpoint.gz");
                VerifySegment(path, from, to, updates, examples);
                Check((string)Summary(path)["inputCheckpointSha256"] == Hash(File.ReadAllBytes(source)),
                      "Неверная связь снимков смены пакета.");
                return path;
            }

            VerifySegment(start.Checkpoint, 0, 41471, 10111, 10111 * first);
            string before = Continue(start.Checkpoint, 41471, 41472, 1, first);
            string gap = Continue(before, 41472, 41475, 0, 0);
            string after = Continue(gap, 41475, 41476, 1, last);
            string end = Continue(after, 41476, 41480, 1, last);
            string direct = Continue(start.Checkpoint, 41471, 41480, 3, first + 2 * last);
            byte[] final = File.ReadAllBytes(end);
            Check(final.SequenceEqual(File.ReadAllBytes(direct)), "Разбиение изменило итог смены пакета.");

            // Независимое продолжение в Core без промежуточного сохранения и без кода планировщика CLI.
            using var reference = TrainingEngine.Restore(File.ReadAllBytes(start.Checkpoint));
            reference.EpisodeCompleted += _ => { };
            for (int step = 41472; step <= 41480; step++)
            {
                int examples = step == 41472 ? first : step is 41476 or 41480 ? last : 0;
                if (examples != 0) reference.Settings.BatchSize = examples;
                reference.Step();
                for (int i = examples; i < 32; i++) Generator(reference).NextUInt();
            }
            reference.Settings.BatchSize = first;
            Check(final.SequenceEqual(reference.Checkpoint()), $"Не совпал независимый расчёт смены пакета {plan}.");
        }
    }
}
