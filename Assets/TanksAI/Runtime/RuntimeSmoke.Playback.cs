#if DEVELOPMENT_BUILD || UNITY_EDITOR
using System;
using System.Collections;
using System.Linq;
using TanksAI.Core;
using UnityEngine;

namespace TanksAI.Runtime
{
    public sealed partial class RuntimeSmoke
    {
        private IEnumerator CheckSavedModel(ExperimentApp ui, string database, string runId, bool recordFrames)
        {
            using (var source = new ExperimentRepository(database, true))
            {
                var checkpoints = source.Checkpoints(runId);
                if (checkpoints.Count == 0) { Debug.LogError("Для проверки просмотра нужен запуск с контрольными точками."); yield break; }
                long finalStep = (long)checkpoints[0]["step"];
                var episodes = source.Database.Query("SELECT environment,length,score,return_value FROM episodes WHERE run_id=? AND phase='eval' AND step=? ORDER BY sequence", runId, finalStep);
                if (episodes.Count == 0) { Debug.LogError("Для проверки результата нужна записанная оценка последней модели."); yield break; }
                ui.SmokeOpenPlayback(runId);
                yield return WaitForModel(ui);
                if (ui.SmokePlayback == null) yield break;
                if (!ui.SmokePlaybackIsDemonstration) Debug.LogError("Просмотр сохранения должен открываться в режиме демонстрации.");
                if (Array.IndexOf(Environment.GetCommandLineArgs(), "--smoke-continuous") >= 0)
                    yield return CheckContinuousPlayback(ui);
                if (Array.IndexOf(Environment.GetCommandLineArgs(), "--smoke-lidar-transfer") >= 0)
                    yield return CheckLidarTransfer(ui);
                ui.SmokePlaybackDemonstration(false);
                ui.SmokePausePlayback(true);
                ui.SmokeRepeatPlayback();
                ui.SmokePausePlayback(true);
                var model = ui.SmokePlayback;
                int firstSeed = model.Seed;
                if (model.CheckpointStep != finalStep || model.Steps != 0) Debug.LogError("Открыта другая модель либо другой старт эпизода.");
                yield return Capture("01-model-start");
                if (model.Steps != 0) Debug.LogError("Шаг изменился на паузе.");
                long captures = 0;
                int mismatches = 0;
                int frame = 0;
                foreach (var row in episodes)
                {
                    int scene = Convert.ToInt32(row["environment"]);
                    if (model.Seed != unchecked(firstSeed + scene)) { Debug.LogError("Просмотр перешёл на другую оценочную расстановку."); yield break; }
                    int length = Convert.ToInt32(row["length"]);
                    if (scene == 0 && recordFrames) yield return Capture("frame-" + (frame++).ToString("D4"));
                    for (int step = 1; step <= model.StepLimit && !model.Done; step++)
                    {
                        ui.SmokeStepPlayback();
                        if (scene == 0 && step == Math.Max(1, length / 2)) yield return Capture("02-model-playing");
                        if (scene == 0 && recordFrames && (step % 2 == 0 || step == length)) yield return Capture("frame-" + (frame++).ToString("D4"));
                        if (step % 500 == 0) yield return null;
                    }
                    if (!model.Done || model.Steps != length || model.Score != Convert.ToInt32(row["score"]) ||
                        Math.Abs(model.Return - Convert.ToDouble(row["return_value"])) > 0.0001)
                    {
                        mismatches++;
                        Debug.LogWarning($"Расстановка {model.Seed}. В базе: {length} шагов, {row["score"]} захватов, награда {row["return_value"]:R}. В просмотре: {model.Steps} шагов, {model.Score} захватов, награда {model.Return:R}.");
                    }
                    captures += model.Score;
                    if (scene == 0)
                    {
                        yield return Capture("03-model-finished");
                        ui.SmokeStepPlayback();
                        if (model.Steps != length) Debug.LogError("Завершённый эпизод продолжил движение.");
                    }
                    ui.SmokeNextPlayback();
                    ui.SmokePausePlayback(true);
                }
                Debug.Log($"TANKSAI_MODEL_PLAYBACK_MATCH: episodes={episodes.Count}, captures={captures}, checkpoint_step={finalStep}, mismatches={mismatches}");
                if (mismatches > 0) Debug.LogError("Число расстановок с отличиями от записанной оценки: " + mismatches);
                ui.SmokeClosePlayback();
                var older = checkpoints.FirstOrDefault(row => (long)row["step"] < finalStep);
                if (older != null)
                {
                    ui.SmokeOpenPlayback(runId, (string)older["id"]);
                    yield return WaitForModel(ui);
                    if (ui.SmokePlayback == null || ui.SmokePlayback.CheckpointStep != (long)older["step"]) Debug.LogError("Не удалось посмотреть выбранную раннюю модель.");
                    if (!ui.SmokePlaybackIsDemonstration) Debug.LogError("Новое сохранение должно открываться в непрерывном режиме.");
                    ui.SmokeClosePlayback();
                }
                yield return Capture("04-model-library");
            }
        }

        private IEnumerator CheckLidarTransfer(ExperimentApp ui)
        {
            var model = ui.SmokePlayback;
            if (!model.LidarOnly) { Debug.LogError("Для проверки переноса нужна модель с чистым лидарным входом."); yield break; }
            ui.SmokePausePlayback(true);
            ui.SmokeRepeatPlayback();
            var original = model.Snapshot().Walls;
            foreach (int layout in new[] { 0, 53, 431 })
            {
                if (layout != 0) ui.SmokeChangeWalls(layout);
                var start = model.Snapshot();
                if (layout != 0 && (start.WallLayoutSeed != layout || start.Walls.SequenceEqual(original)))
                    Debug.LogError("Кнопка перестановки стен не применила выбранную карту.");
                var last = start.Tank;
                int blocked = 0, worst = 0, still = 0;
                for (int i = 1; i <= 3000; i++)
                {
                    ui.SmokeStepPlayback();
                    var tank = model.Snapshot().Tank;
                    if (tank.X == last.X && tank.Y == last.Y) { blocked++; still++; } else still = 0;
                    last = tank; worst = Math.Max(worst, still);
                    if (i % 128 == 0) yield return null;
                }
                if (model.Steps != 3000) Debug.LogError("Прервался непрерывный просмотр.");
                Debug.Log($"TANKSAI_LIDAR_TRANSFER: layout={layout}, steps={model.Steps}, captures={model.Score}, blocked={blocked}, longest={worst}");
                yield return Capture($"lidar-map-{layout}");
            }
            ui.SmokePlaybackDemonstration(false);
            if (!model.Snapshot().Walls.SequenceEqual(original) || model.Steps != 0)
                Debug.LogError("При переходе к оценке не восстановлены исходные стены.");
        }

        private IEnumerator CheckContinuousPlayback(ExperimentApp ui)
        {
            var model = ui.SmokePlayback;
            if (model.StepLimit > 500) { Debug.LogError("Для проверки автопоказа нужна расстановка с лимитом до 500 шагов и без завершения при захвате."); yield break; }
            int seed = model.Seed, threshold = model.StepLimit * 3 + 1;
            ui.SmokePlaybackRate(60);
            float deadline = Time.realtimeSinceStartup + 45;
            while (model.Steps < threshold && model.Seed == seed && !model.Done && Time.realtimeSinceStartup < deadline)
                yield return null;
            if (model.Steps < threshold || model.Seed != seed || model.Done) { Debug.LogError("Демонстрация остановилась или сбросила расстановку на учебном лимите."); yield break; }
            ui.SmokePausePlayback(true);
            int pausedAt = model.Steps;
            var frozen = model.Snapshot();
            float reward = model.Return;
            yield return Capture("05-continuous-paused");
            yield return new WaitForSecondsRealtime(0.35f);
            if (model.Steps != pausedAt || model.Return != reward || !model.Snapshot().Tank.Equals(frozen.Tank))
                Debug.LogError("После паузы арена продолжила движение.");
            ui.SmokeStepPlayback();
            if (model.Steps != pausedAt + 1) Debug.LogError("Одиночный ход в демонстрации не продвинул ровно один шаг.");
            ui.SmokePausePlayback(false);
            deadline = Time.realtimeSinceStartup + 5;
            while (model.Steps < pausedAt + 5 && Time.realtimeSinceStartup < deadline) yield return null;
            if (model.Steps < pausedAt + 5 || model.Seed != seed) Debug.LogError("Демонстрация не продолжилась с прежней расстановки.");
            yield return Capture("06-continuous-playing");
            ui.SmokePausePlayback(true);
            ui.SmokePlaybackDemonstration(false);
            yield return new WaitForSecondsRealtime(0.25f);
            if (model.Steps != 0 || model.Seed != seed) Debug.LogError("При смене режима потеряна пауза или стартовая расстановка.");
            Debug.Log($"TANKSAI_CONTINUOUS_PLAYBACK: seed={seed}, episode_limit={model.StepLimit}, paused_at={pausedAt}, resumed=true");
        }

        private IEnumerator WaitForModel(ExperimentApp ui)
        {
            float deadline = Time.realtimeSinceStartup + 45;
            while (ui.SmokePlayback == null && string.IsNullOrEmpty(ui.SmokePlaybackError) && Time.realtimeSinceStartup < deadline) yield return null;
            if (ui.SmokePlayback == null) Debug.LogError(ui.SmokePlaybackError ?? "Истекло время загрузки модели.");
        }
    }
}
#endif
