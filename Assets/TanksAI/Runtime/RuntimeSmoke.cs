#if DEVELOPMENT_BUILD || UNITY_EDITOR
using System;
using System.Collections;
using System.IO;
using System.Linq;
using TanksAI.Core;
using UnityEngine;

namespace TanksAI.Runtime
{
    // Проверка development-сборки запускается только с явной папкой для снимков.
    public sealed partial class RuntimeSmoke : MonoBehaviour
    {
        private string output;
        private bool failed;
        private void OnEnable() { Application.logMessageReceived += OnLog; }
        private void OnDisable() { Application.logMessageReceived -= OnLog; }
        private void OnLog(string text, string stack, LogType type) { if (type == LogType.Exception || type == LogType.Error || type == LogType.Assert) failed = true; }
        private IEnumerator Start()
        {
            string[] args = Environment.GetCommandLineArgs(); int index = Array.IndexOf(args, "--smoke-output");
            if (index < 0 || index + 1 >= args.Length || Array.IndexOf(args, "--db") < 0) { Debug.LogError("Smoke requires --db and --smoke-output."); Application.Quit(1); yield break; }
            output = SqliteDatabase.WritablePath(args[index + 1]); Directory.CreateDirectory(output);
            var ui = GetComponent<ExperimentApp>();
            yield return new WaitForSecondsRealtime(0.5f);
            if (Array.IndexOf(args, "--smoke-blame") >= 0)
            {
                yield return CheckBlame(ui, args[Array.IndexOf(args, "--db") + 1]);
                yield return Finish("Эра Блейма: настройки, фоновый запуск и сохранённая история");
                yield break;
            }
            if (Array.IndexOf(args, "--smoke-chat") >= 0)
            {
                yield return CheckChat(ui, args[Array.IndexOf(args, "--db") + 1], Array.IndexOf(args, "--smoke-chat-codex") >= 0);
                yield return Finish("Чат экспериментов, команды и фактические результаты в базе");
                yield break;
            }
            int playback = Array.IndexOf(args, "--smoke-playback-run");
            if (playback >= 0)
            {
                if (playback + 1 >= args.Length) Debug.LogError("Укажите запуск для проверки просмотра.");
                else yield return CheckSavedModel(ui, args[Array.IndexOf(args, "--db") + 1], args[playback + 1], Array.IndexOf(args, "--smoke-playback-frames") >= 0);
                yield return Finish("Загрузка контрольной точки, арена и воспроизведение записанной оценки");
                yield break;
            }
            int comparison = Array.IndexOf(args, "--smoke-analysis-runs");
            if (comparison >= 0)
            {
                string[] ids = comparison + 1 < args.Length ? args[comparison + 1].Split(',') : Array.Empty<string>();
                yield return CheckComparison(ui, ids);
                yield return Finish("Сравнение запусков, каталог, диагностика и пустой выбор");
                yield break;
            }
            ui.SmokeConfigure(new ExperimentSettings { Name = "Unity smoke / интеграция", Sensor = SensorKind.Lidar, Shooting = true, HiddenLayers = new[] { 16, 16 }, ReplayCapacity = 512, BatchSize = 16, WarmupSteps = 32, EnvironmentCount = 2, EpisodeSteps = 40, TotalSteps = 800, EvaluationEpisodes = 2, EvaluationInterval = 400, CheckpointInterval = 400 });
            yield return Capture("01-network");
            ui.SmokeSelectGroup("Среда", false); yield return Capture("02-environment");
            ui.SmokeSelectGroup("Сенсоры", false); yield return Capture("02b-sensors");
            ui.SmokeSelectGroup("Обучение", false); yield return Capture("02c-training");
            ui.SmokeSelectGroup("Стратегия", false); yield return Capture("02d-strategy");
            ui.SmokeSelectGroup("Награды", false); yield return Capture("02e-rewards");
            ui.SmokeSelectGroup("Оценка", false); yield return Capture("02f-evaluation");
            ui.SmokeSelectGroup("Стены", true); ui.SmokeMovePreview(); yield return Capture("03-python-l1-layout");
            ui.SmokeCreateAndStart();
            ui.SmokeSession.Pause(true);
            yield return new WaitForSecondsRealtime(0.5f);
            ui.SmokeShowSensors(); yield return Capture("04-training-with-lidar");
            ui.SmokeFocus(false); yield return Capture("04b-training-panel"); ui.SmokeFocus(true);
            ui.SmokeSession.Watch(true); yield return new WaitForSecondsRealtime(0.5f);
            ui.SmokeSession.Pause(false);
            float deadline = Time.realtimeSinceStartup + 90;
            while (ui.SmokeSession.IsRunning && Time.realtimeSinceStartup < deadline) yield return null;
            if (ui.SmokeSession.IsRunning) { ui.SmokeSession.Stop(); Debug.LogError("Smoke timed out."); }
            if (ui.SmokeSession.Snapshot.Status != "completed") { Debug.LogError(ui.SmokeSession.Snapshot.Error ?? "Smoke run incomplete."); }
            yield return new WaitForSecondsRealtime(0.2f); ui.SmokePage(3); yield return Capture("05-analysis");
            ui.SmokePage(0); yield return Capture("06-experiments");
            ui.SmokePage(4); yield return Capture("07-storage");
            yield return Finish("Интерфейс, обучение, оценка и контрольная точка");
        }
        private IEnumerator CheckComparison(ExperimentApp ui, string[] ids)
        {
            if (ids.Distinct().Count() < 5) { Debug.LogError("Для проверки сравнения нужны пять разных запусков с оценками."); yield break; }
            ui.SmokeAnalysis(ids);
            yield return new WaitForSecondsRealtime(3.25f);
            if (ui.SmokeAnalysisSelectionCount != ids.Length) Debug.LogError("Выбор запусков потерян при обновлении.");
            yield return Capture("01-comparison", ui, ids);
            ui.SmokeAnalysisAtStep(100000);
            yield return Capture("01b-common-step");
            ui.SmokeAnalysisAtStep(null);
            ui.SmokeAnalysisPicker(true);
            yield return Capture("02-picker");
            ui.SmokeAnalysisPicker(false);
            ui.SmokeAnalysis(ids, "train", AnalysisMetric.Loss);
            yield return Capture("03-diagnostics");
            ui.SmokeAnalysis(Array.Empty<string>());
            if (ui.SmokeAnalysisSelectionCount != 0) Debug.LogError("Очистка выбора оставила запуски.");
            yield return Capture("04-empty");
        }
        private IEnumerator Finish(string description)
        {
            File.WriteAllText(Path.Combine(output, "result.txt"), failed ? "FAIL" : "PASS: " + description);
            Debug.Log(failed ? "TANKSAI_PLAYER_SMOKE_FAIL" : "TANKSAI_PLAYER_SMOKE_PASS");
            yield return new WaitForSecondsRealtime(0.5f); Application.Quit(failed ? 1 : 0);
        }
        private IEnumerator Capture(string name, ExperimentApp comparison = null, string[] comparedRuns = null)
        {
            // Дожидаемся Layout и Repaint IMGUI после смены страницы перед снимком.
            yield return null; yield return null; yield return new WaitForEndOfFrame();
            Texture2D frame = ScreenCapture.CaptureScreenshotAsTexture();
            if (frame == null) Debug.LogError("Не удалось получить кадр UI: " + name);
            else
            {
                Color32[] pixels = frame.GetPixels32();
                bool visible = false;
                for (int i = 0; i < pixels.Length; i += 4096)
                    if (pixels[i].r + pixels[i].g + pixels[i].b > 25) { visible = true; break; }
                if (!visible) Debug.LogError("Пустой кадр UI: " + name);
                if (comparison != null)
                {
                    Rect plot = comparison.SmokeAnalysisPlot;
                    foreach (string run in comparedRuns)
                    {
                        Color32 color = comparison.SmokeAnalysisColor(run);
                        bool found = false;
                        for (int top = Mathf.Max(0, Mathf.CeilToInt(plot.yMin)); !found && top < Mathf.Min(frame.height, plot.yMax); top++)
                        {
                            int offset = (frame.height - 1 - top) * frame.width;
                            for (int x = Mathf.Max(0, Mathf.CeilToInt(plot.xMin)); x < Mathf.Min(frame.width, plot.xMax); x++)
                            {
                                Color32 p = pixels[offset + x];
                                if (Math.Abs(p.r - color.r) + Math.Abs(p.g - color.g) + Math.Abs(p.b - color.b) <= 20) { found = true; break; }
                            }
                        }
                        if (!found) Debug.LogError("На графике отсутствует цвет выбранного запуска " + run);
                    }
                }
                if (name == "03-python-l1-layout" || name == "04-training-with-lidar" || name == "04b-training-panel")
                {
                    bool lidarVisible = false, rayOutsidePanel = false, rayOutsideArena = false;
                    int uiScale = Mathf.Clamp(Mathf.FloorToInt(Mathf.Min(frame.width / 1120f, frame.height / 700f)), 1, 3);
                    int minArenaX = frame.width, minArenaY = frame.height, maxArenaX = -1, maxArenaY = -1;
                    for (int i = 0; i < pixels.Length; i++)
                    {
                        Color32 pixel = pixels[i];
                        if (pixel.r < 235 || pixel.g < 145 || pixel.g > 215 || pixel.b > 115) continue;
                        int x = i % frame.width, y = i / frame.width;
                        minArenaX = Math.Min(minArenaX, x); maxArenaX = Math.Max(maxArenaX, x);
                        minArenaY = Math.Min(minArenaY, y); maxArenaY = Math.Max(maxArenaY, y);
                    }
                    for (int i = 0; i < pixels.Length; i++)
                    {
                        Color32 pixel = pixels[i];
                        if (pixel.g < 180 || pixel.r > 110 || pixel.b > 140) continue;
                        lidarVisible = true;
                        int x = i % frame.width, y = i / frame.width, top = frame.height - 1 - y;
                        if (name != "04-training-with-lidar" && (x < 224 * uiScale || top < 72 * uiScale)) rayOutsidePanel = true;
                        if (maxArenaX >= 0 && (x < minArenaX - 3 || x > maxArenaX + 3 || y < minArenaY - 3 || y > maxArenaY + 3)) rayOutsideArena = true;
                    }
                    if (!lidarVisible) Debug.LogError("Лидары отсутствуют на кадре UI: " + name);
                    if (rayOutsidePanel) Debug.LogError("Луч лидара вышел за область UI: " + name);
                    if (maxArenaX < 0) Debug.LogError("Арена отсутствует на кадре UI: " + name);
                    if (rayOutsideArena) Debug.LogError("Луч лидара вышел за границы арены: " + name);
                }
                File.WriteAllBytes(Path.Combine(output, name + ".png"), frame.EncodeToPNG());
                Destroy(frame);
            }
            yield return new WaitForSecondsRealtime(0.2f);
        }
    }
}
#endif
