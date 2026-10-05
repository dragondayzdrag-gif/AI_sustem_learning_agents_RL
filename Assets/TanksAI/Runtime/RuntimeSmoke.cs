#if DEVELOPMENT_BUILD || UNITY_EDITOR
using System;
using System.Collections;
using System.IO;
using TanksAI.Core;
using UnityEngine;

namespace TanksAI.Runtime
{
    // Проверка development-сборки запускается только с явной папкой для снимков.
    public sealed class RuntimeSmoke : MonoBehaviour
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
            ui.SmokeConfigure(new ExperimentSettings { Name = "Unity smoke / интеграция", Sensor = SensorKind.Lidar, Shooting = true, HiddenLayers = new[] { 16, 16 }, ReplayCapacity = 512, BatchSize = 16, WarmupSteps = 32, EnvironmentCount = 2, EpisodeSteps = 40, TotalSteps = 800, EvaluationEpisodes = 2, EvaluationInterval = 400, CheckpointInterval = 400 });
            yield return Capture("01-network");
            ui.SmokeSelectGroup("Среда", false); yield return Capture("02-environment");
            ui.SmokeSelectGroup("Стены", true); yield return Capture("03-python-l1-layout");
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
            File.WriteAllText(Path.Combine(output, "result.txt"), failed ? "FAIL" : "PASS: runtime UI, training, policy preview, SQLite, evaluation, checkpoint");
            Debug.Log(failed ? "TANKSAI_PLAYER_SMOKE_FAIL" : "TANKSAI_PLAYER_SMOKE_PASS");
            yield return new WaitForSecondsRealtime(0.5f); Application.Quit(failed ? 1 : 0);
        }
        private IEnumerator Capture(string name)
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
                if (name == "03-python-l1-layout" || name == "04-training-with-lidar" || name == "04b-training-panel")
                {
                    bool lidarVisible = false, rayOutsidePanel = false;
                    int uiScale = Mathf.Clamp(Mathf.FloorToInt(Mathf.Min(frame.width / 1120f, frame.height / 700f)), 1, 3);
                    for (int i = 0; i < pixels.Length; i++)
                    {
                        Color32 pixel = pixels[i];
                        if (pixel.g < 180 || pixel.r > 110 || pixel.b > 140) continue;
                        lidarVisible = true;
                        int x = i % frame.width, top = frame.height - 1 - i / frame.width;
                        if (name != "04-training-with-lidar" && (x < 224 * uiScale || top < 72 * uiScale)) rayOutsidePanel = true;
                    }
                    if (!lidarVisible) Debug.LogError("Лидары отсутствуют на кадре UI: " + name);
                    if (rayOutsidePanel) Debug.LogError("Луч лидара вышел за область UI: " + name);
                }
                File.WriteAllBytes(Path.Combine(output, name + ".png"), frame.EncodeToPNG());
                Destroy(frame);
            }
            yield return new WaitForSecondsRealtime(0.2f);
        }
    }
}
#endif
