using System;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Threading;
using TanksAI.Core;

internal static class BlameCampaignTests
{
    static void Check(bool success, string message)
    {
        if (!success) throw new Exception(message);
    }

    public static void Run(string root, TrainingDevice device = TrainingDevice.CPU)
    {
        string path = Path.Combine(root, "blame-series.db");
        string experiment;
        var settings = new ExperimentSettings {
            TotalSteps = 80, WarmupSteps = 8, BatchSize = 4, ReplayCapacity = 64,
            HiddenLayers = new[] { 8 }, EnvironmentCount = 1, EpisodeSteps = 12,
            Shooting = false, Sensor = SensorKind.Coordinates, Device = device
        };
        var budget = new BlameBudget {
            StepsPerArm = 80, SeedCount = 2, EvalEpisodes = 2, EvalHorizon = 10,
            MaxCheckpointMiB = 0, MaxSeconds = 30
        };
        using (var repo = new ExperimentRepository(path)) experiment = repo.CreateExperiment(settings);
        string completed = BlameRunner.Run(path, experiment, budget, "test", CancellationToken.None);
        string stopped = BlameRunner.Run(path, experiment, budget, "test", new CancellationToken(true));
        budget.StepsPerArm = 1;
        string rejected = BlameRunner.Run(path, experiment, budget, "test", CancellationToken.None);
        using (var repo = new ExperimentRepository(path))
        {
            var sessions = repo.BlameSessions(experiment);
            Check(Convert.ToInt32(repo.Database.Scalar("SELECT COUNT(*) FROM events WHERE kind='training_device' AND message=?", device.ToString())) == 4,
                "Выбранное устройство не применено ко всем четырём запускам серии.");
            Check(sessions.Count == 3, "После открытия базы потеряна история серий.");
            var result = sessions.Single(s => (string)s["id"] == completed);
            Check((string)result["status"] == "Завершено" && Convert.ToInt32(result["agent_calls"]) == 0
                && Convert.ToInt32(result["paper_queries"]) == 0, "Локальный режим или итог серии записан неверно.");
            Check(repo.BlamePapers(completed).Count > 0, "Не сохранены источники локальной гипотезы.");
            Check((string)sessions.Single(s => (string)s["id"] == stopped)["status"] == "Остановлено",
                "Отменённая серия отмечена неверно.");
            Check((string)sessions.Single(s => (string)s["id"] == rejected)["status"] == "Ошибка"
                && repo.BlameIdeas(rejected).Count == 0, "Недопустимый бюджет использован для обучения.");
            var idea = repo.BlameIdeas(completed).Single();
            var rows = repo.BlameTrials((string)idea["id"]);
            Check((string)idea["status"] == "Завершено" && rows.Count == 12, "Парное сравнение записано не полностью.");
            foreach (var pair in rows.GroupBy(r => (r["seed"], r["map_seed"])))
            {
                var arms = pair.OrderBy(r => (string)r["arm"]).ToArray();
                Check(arms.Length == 2 && (string)arms[0]["arm"] == "baseline" && (string)arms[1]["arm"] == "candidate"
                    && (string)arms[0]["map_json"] == (string)arms[1]["map_json"], "Ветви сравнивали на разных картах.");
            }
            Check(rows.All(r => Convert.ToInt32(r["steps"], CultureInfo.InvariantCulture) == 80
                && Convert.ToInt32(r["eval_count"]) == 2 && r["checkpoint_id"] == null), "Нарушен лимит шагов, эпизодов или checkpoint.");
        }
        using (var imported = new ExperimentRepository(Path.Combine(root, "blame-copy.db")))
        {
            imported.Merge(path);
            imported.Merge(path);
            Check(imported.BlameSessions(experiment).Count == 3 && imported.BlameIdeas(completed).Count == 1,
                "Повторный импорт изменил историю серий.");
        }
    }
}
