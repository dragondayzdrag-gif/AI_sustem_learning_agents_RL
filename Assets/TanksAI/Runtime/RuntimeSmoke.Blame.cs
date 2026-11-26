#if DEVELOPMENT_BUILD || UNITY_EDITOR
using System.Collections;
using System.Linq;
using TanksAI.Core;
using UnityEngine;

namespace TanksAI.Runtime
{
    public sealed partial class RuntimeSmoke
    {
        private IEnumerator CheckBlame(ExperimentApp ui, string database)
        {
            using (var repo = new ExperimentRepository(database))
            {
                if (repo.Experiments().Count != 0) { Debug.LogError("Для проверки исследования нужна новая пустая база."); yield break; }
                string experiment = repo.CreateExperiment(new ExperimentSettings
                {
                    Name = "Проверка исследования", Sensor = SensorKind.Lidar, HiddenLayers = new[] { 8, 8 },
                    ReplayCapacity = 128, WarmupSteps = 16, BatchSize = 8, EnvironmentCount = 1,
                    EpisodeSteps = 25, TotalSteps = 100, EvaluationEpisodes = 1
                });
                ui.SmokeBlameOpen(experiment);
                yield return Capture("01-blame-settings");
                ui.SmokeBlameScroll(1000, 0);
                yield return Capture("01b-blame-limits");
                ui.SmokeBlameSetInput("SeedCount", "0");
                bool invalidBlocked = false;
                try { ui.SmokeBlameSave(); } catch (System.ArgumentException) { invalidBlocked = true; }
                if (!invalidBlocked || repo.LoadBlameBudget(experiment).SeedCount == 0)
                    Debug.LogError("Недопустимый бюджет исследования не отклонён.");
                ui.SmokeBlameScroll(0, 0);
                ui.SmokeBlameStart();
                var saved = repo.LoadBlameBudget(experiment);
                if (saved.MaxAgentCalls != 0 || saved.MaxPaperQueries != 0 || saved.StepsPerArm != 32)
                    Debug.LogError("Настройки исследования не сохранены.");
                bool blocked = false;
                try { ui.OpenDatabase(database); } catch (System.InvalidOperationException) { blocked = true; }
                if (!blocked) Debug.LogError("Смена базы не заблокирована во время исследования.");
                yield return Capture("02-blame-running");
                float end = Time.realtimeSinceStartup + 90;
                while (ui.SmokeBlameBusy && Time.realtimeSinceStartup < end) yield return null;
                if (ui.SmokeBlameBusy) { ui.SmokeBlameCancel(); Debug.LogError("Исследование не завершилось вовремя."); yield break; }
                if (ui.SmokeBlameHistoryCount == 0) { Debug.LogError("История исследования не отображается: " + ui.SmokeBlameStatus); yield break; }
                var study = repo.BlameSessions(experiment).First();
                if ((string)study["status"] != "Завершено") { Debug.LogError("Исследование не завершено: " + study["reason"]); yield break; }
                var ideas = repo.BlameIdeas((string)study["id"]);
                if (ideas.Count != 1 || (string)ideas[0]["status"] != "Завершено") { Debug.LogError("Гипотеза не завершена."); yield break; }
                var trials = repo.BlameTrials((string)ideas[0]["id"]);
                if (trials.Count != 6 || trials.Select(row => row["map_seed"]).Distinct().Count() != 3 ||
                    trials.GroupBy(row => row["map_seed"]).Any(group => group.Count() != 2))
                { Debug.LogError("Не получены обе стратегии на трёх общих картах."); yield break; }
                var candidate = trials.FirstOrDefault(row => (string)row["arm"] == "candidate" && row["checkpoint_id"] != null);
                if (candidate == null) { Debug.LogError("Checkpoint кандидата не сохранён."); yield break; }
                yield return Capture("03-blame-history");
                ui.SmokeBlameScroll(0, 550);
                yield return Capture("03b-blame-hypothesis");
                ui.SmokeBlameScroll(0, 1100);
                yield return Capture("03c-blame-results");
                ui.SmokeBlameScroll(0, 100000);
                yield return Capture("03d-blame-results-end");
                ui.SmokeBlameOpenCandidate((string)candidate["run_id"], (string)candidate["checkpoint_id"]);
                end = Time.realtimeSinceStartup + 15;
                while (ui.SmokePlayback == null && string.IsNullOrEmpty(ui.SmokePlaybackError) && Time.realtimeSinceStartup < end) yield return null;
                if (ui.SmokePlayback == null || ui.SmokePlayback.CheckpointStep != 32)
                    Debug.LogError("Не открыт checkpoint кандидата: " + ui.SmokePlaybackError);
                yield return Capture("04-blame-playback");
                ui.SmokeBlameOpen(experiment);
                ui.SmokeBlameStart();
                ui.SmokeBlameCancel();
                end = Time.realtimeSinceStartup + 90;
                while (ui.SmokeBlameBusy && Time.realtimeSinceStartup < end) yield return null;
                if (ui.SmokeBlameBusy) { Debug.LogError("Остановка исследования не завершилась вовремя."); yield break; }
                var stopped = repo.BlameSessions(experiment).First();
                if ((string)stopped["status"] != "Остановлено" || !ui.SmokeBlameStatus.Contains("Остановлено"))
                    Debug.LogError("Статус остановки не совпадает с базой: " + ui.SmokeBlameStatus);
                yield return Capture("05-blame-stopped");
            }
        }
    }
}
#endif
