#if DEVELOPMENT_BUILD || UNITY_EDITOR
using System;
using System.Collections;
using TanksAI.Core;
using UnityEngine;

namespace TanksAI.Runtime
{
    public sealed partial class RuntimeSmoke
    {
        private IEnumerator CheckChat(ExperimentApp ui, string database, bool useCodex)
        {
            using (var repo = new ExperimentRepository(database))
            {
                if (repo.Experiments().Count != 0) { Debug.LogError("Для проверки чата нужна новая пустая база."); yield break; }
                string profile = repo.CreateExperiment(new ExperimentSettings
                {
                    Name = "Учебная арена", Sensor = SensorKind.Lidar, HiddenLayers = new[] { 8, 8 },
                    ReplayCapacity = 128, WarmupSteps = 16, BatchSize = 8, TotalSteps = 400,
                    EnvironmentCount = 1, EpisodeSteps = 25, EvaluationInterval = 0, EvaluationEpisodes = 2
                });
                ui.SmokePage(5);
                ui.SmokeChatOpen();
                yield return Capture("01-chat");
                ui.SmokeChatSend("статус");
                if (repo.Runs(profile).Count != 0) Debug.LogError("Проверка статуса изменила историю.");
                ui.SmokeChatSelectExperiment(profile);
                const string command = "Запусти эксперимент на 128 шагов с seed 44";
                if (useCodex)
                {
                    ui.SmokeChatCodexSend(command);
                    float deadline = Time.realtimeSinceStartup + 135;
                    while (ui.SmokeChatWaiting && !ui.SmokeChatHasProposal && Time.realtimeSinceStartup < deadline) yield return null;
                    if (!ui.SmokeChatHasProposal)
                    {
                        Debug.LogError("Codex не предложил запуск. " + ui.SmokeChatTranscript); yield break;
                    }
                    if (repo.Runs(profile).Count != 0) Debug.LogError("Предложение запустило обучение до подтверждения.");
                    yield return Capture("02-codex-proposal");
                    ui.SmokeChatConfirm();
                }
                else
                {
                    ui.SmokeChatSend("запусти эксперимент seed 44 на 128 шагов");
                    ui.SmokeChatSend("запусти эксперимент seed 45 на 128 шагов");
                }
                if (ui.SmokeSession == null) { Debug.LogError("Обучение не запустилось. " + ui.SmokeChatTranscript); yield break; }
                float end = Time.realtimeSinceStartup + 30;
                while (ui.SmokeSession.IsRunning && Time.realtimeSinceStartup < end) yield return null;
                if (ui.SmokeSession.IsRunning) { ui.SmokeSession.Stop(); Debug.LogError("Превышено время обучения."); yield break; }
                yield return null;
                var runs = repo.Runs(profile);
                if (runs.Count != 1) { Debug.LogError("Ожидался один запуск после отправки команд."); yield break; }
                var row = runs[0];
                if ((long)row["seed"] != 44 || (long)row["steps"] != 128 || (string)row["status"] != "completed" || row["latest_checkpoint_id"] == null)
                    Debug.LogError("Итог в базе отличается от параметров команды.");
                if (!ui.SmokeChatTranscript.Contains((string)row["id"])) Debug.LogError("В чате отсутствует фактический номер запуска.");
                ui.SmokeChatSend("статус");
                yield return Capture("03-chat-result");
                ui.SmokeChatSend("покажи модель");
                end = Time.realtimeSinceStartup + 15;
                while (ui.SmokePlayback == null && string.IsNullOrEmpty(ui.SmokePlaybackError) && Time.realtimeSinceStartup < end) yield return null;
                if (ui.SmokePlayback == null || ui.SmokePlayback.CheckpointStep != 128) Debug.LogError("Команда просмотра не открыла полученную модель.");
                yield return Capture("04-chat-model");
                ui.SmokeClosePlayback();
                Debug.Log($"TANKSAI_CHAT_RUN: codex={useCodex}, runs={runs.Count}, seed={row["seed"]}, steps={row["steps"]}, status={row["status"]}");
                if (!useCodex) yield return CheckChatRunControls(ui, repo, profile);
            }
        }

        private IEnumerator CheckChatRunControls(ExperimentApp ui, ExperimentRepository repo, string profile)
        {
            ui.SmokeChatSend("запусти эксперимент seed 45 на 1000000 шагов");
            var training = ui.SmokeSession;
            float deadline = Time.realtimeSinceStartup + 30;
            while (training.IsRunning && training.Snapshot.RunId == null && Time.realtimeSinceStartup < deadline) yield return null;
            string runId = training.Snapshot.RunId;
            if (runId == null) { training.Stop(); Debug.LogError("Не создан запуск для проверки управления."); yield break; }
            ui.SmokeChatSend("пауза");
            while (training.IsRunning && training.Snapshot.Status != "paused" && Time.realtimeSinceStartup < deadline) yield return null;
            if (!training.Paused || training.Snapshot.Status != "paused") Debug.LogError("Команда паузы не применилась к текущему запуску.");
            int before = repo.Checkpoints(runId).Count;
            ui.SmokeChatSend("сохрани модель");
            ui.SmokeChatSend("оцени модель");
            while (training.IsRunning && repo.Checkpoints(runId).Count == before && Time.realtimeSinceStartup < deadline)
                yield return new WaitForSecondsRealtime(0.1f);
            if (repo.Checkpoints(runId).Count <= before || repo.EpisodeCurve(runId, "eval").Count == 0)
                Debug.LogError("Сохранение или оценка на паузе не появились в базе.");
            ui.SmokeChatSend("продолжи");
            if (training.Paused) Debug.LogError("Обучение осталось на паузе.");
            ui.SmokeChatSend("стоп");
            while (training.IsRunning && Time.realtimeSinceStartup < deadline) yield return null;
            if (training.IsRunning) training.Stop();
            if (repo.Runs(profile).Count != 2 || training.Snapshot.Status != "stopped") Debug.LogError("Команда остановки не завершила второй запуск.");
        }
    }
}
#endif
