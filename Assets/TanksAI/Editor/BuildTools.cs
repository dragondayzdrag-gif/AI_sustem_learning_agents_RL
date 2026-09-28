using System;
using System.IO;
using TanksAI.Core;
using UnityEditor;
using UnityEditor.Build.Reporting;
using UnityEditor.SceneManagement;
using UnityEngine;

namespace TanksAI.Editor
{
    public static class BuildTools
    {
        public const string ScenePath = "Assets/TanksAI/Scenes/Laboratory.unity";
        [MenuItem("TanksAI/Открыть лабораторию")]
        public static void OpenLaboratory()
        {
            if (!EditorSceneManager.SaveCurrentModifiedScenesIfUserWantsTo()) return;
            EnsureScene(); EditorSceneManager.OpenScene(ScenePath);
        }
        private static void EnsureScene()
        {
            if (!File.Exists(ScenePath))
            {
                var scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
                var camera = new GameObject("Camera").AddComponent<Camera>(); camera.clearFlags = CameraClearFlags.SolidColor; camera.backgroundColor = Color.black; camera.orthographic = true;
                EditorSceneManager.SaveScene(scene, ScenePath);
            }
            EditorBuildSettings.scenes = new[] { new EditorBuildSettingsScene(ScenePath, true) };
            PlayerSettings.companyName = "TanksAI"; PlayerSettings.productName = "TanksAI Laboratory"; PlayerSettings.bundleVersion = "2.0.0";
            PlayerSettings.defaultScreenWidth = 1440; PlayerSettings.defaultScreenHeight = 900; PlayerSettings.fullScreenMode = FullScreenMode.Windowed; PlayerSettings.resizableWindow = true;
            PlayerSettings.runInBackground = true;
        }
        [MenuItem("TanksAI/Проверить проект")]
        public static void Verify()
        {
            EnsureScene();
            var s = new ExperimentSettings { HiddenLayers = new[] { 8, 8 }, ReplayCapacity = 128, BatchSize = 8, WarmupSteps = 16, EpisodeSteps = 20, EvaluationEpisodes = 1, EvaluationInterval = 0 };
            var engine = new TrainingEngine(s); for (int i = 0; i < 100; i++) engine.Step();
            var restored = TrainingEngine.Restore(engine.Checkpoint()); engine.Step(); restored.Step();
            if (engine.LastLoss != restored.LastLoss) throw new Exception("Unity checkpoint determinism failed.");
            string path = Path.GetFullPath("artifacts/unity-check-" + Guid.NewGuid().ToString("N") + ".db");
            using (var repo = new ExperimentRepository(path))
            {
                string id = repo.CreateExperiment(s); if (repo.LoadExperiment(id).ObservationSize != s.ObservationSize) throw new Exception("Unity SQLite roundtrip failed.");
            }
            Debug.Log("TANKSAI_UNITY_VERIFY_PASS: simulation, learner, checkpoint and native SQLite.");
        }
        [MenuItem("TanksAI/Собрать Windows")]
        public static void Windows() { Build(BuildTarget.StandaloneWindows64, "Builds/Windows/TanksAI.exe", false); }
        public static void SmokeWindows() { Build(BuildTarget.StandaloneWindows64, "Builds/Smoke/TanksAI.exe", false, true); }
        [MenuItem("TanksAI/Собрать Linux Server")]
        public static void LinuxServer() { Build(BuildTarget.StandaloneLinux64, "Builds/LinuxServer/TanksAI.x86_64", true); }
        private static void Build(BuildTarget target, string output, bool server, bool development = false)
        {
            EnsureScene();
            if (!BuildPipeline.IsBuildTargetSupported(BuildTargetGroup.Standalone, target)) throw new InvalidOperationException("Установите соответствующий модуль платформы через Unity Hub.");
            Directory.CreateDirectory(Path.GetDirectoryName(output));
            var options = new BuildPlayerOptions { scenes = new[] { ScenePath }, locationPathName = output, target = target, subtarget = (int)(server ? StandaloneBuildSubtarget.Server : StandaloneBuildSubtarget.Player), options = development ? BuildOptions.Development : BuildOptions.None };
            var report = BuildPipeline.BuildPlayer(options);
            if (report.summary.result != BuildResult.Succeeded) throw new Exception("Build failed: " + report.summary.result);
            Debug.Log("TANKSAI_BUILD_PASS: " + output);
        }
    }
}
