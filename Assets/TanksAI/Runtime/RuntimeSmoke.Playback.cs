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
                    ui.SmokeClosePlayback();
                }
                yield return Capture("04-model-library");
            }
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
