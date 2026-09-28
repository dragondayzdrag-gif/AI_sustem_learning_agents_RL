#if DEVELOPMENT_BUILD || UNITY_EDITOR
using System;
using System.Collections;
using System.IO;
using TanksAI.Core;
using UnityEngine;

namespace TanksAI.Runtime
{
    // Development player acceptance scenario, invoked only with an explicit output directory.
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
            // Let IMGUI complete a Layout and a Repaint pass after a page switch before capture.
            yield return null; yield return null; yield return new WaitForEndOfFrame();
            ScreenCapture.CaptureScreenshot(Path.Combine(output, name + ".png"));
            yield return new WaitForSecondsRealtime(0.2f);
        }
    }
}
#endif
