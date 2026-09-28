using System;
using System.IO;
using TanksAI.Core;
using UnityEngine;

namespace TanksAI.Runtime
{
    public sealed class RuntimeBootstrap : MonoBehaviour
    {
        private TrainingSession worker;
        private float nextReport;
        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.AfterSceneLoad)]
        private static void Boot()
        {
            if (FindFirstObjectByType<RuntimeBootstrap>() != null) return;
            var root = new GameObject("TanksAI"); DontDestroyOnLoad(root); root.AddComponent<RuntimeBootstrap>();
        }
        private void Start()
        {
            Application.runInBackground = true;
            try
            {
#if UNITY_EDITOR
                string defaultPath = Path.GetFullPath(Path.Combine(Application.dataPath, "../data/tanksai.db"));
#else
                string defaultPath = Path.Combine(Application.persistentDataPath, "tanksai.db");
#endif
                var options = WorkerArguments.Parse(Environment.GetCommandLineArgs(), defaultPath);
                if (options.Headless)
                {
                    Application.targetFrameRate = 15;
                    worker = new TrainingSession(); worker.Start(options.Database, options.Experiment, options.Checkpoint, options.Seed, options.Steps, Application.version);
                }
                else
                {
                    Application.targetFrameRate = 60; var ui = gameObject.AddComponent<ExperimentApp>(); ui.OpenDatabase(options.Database);
#if DEVELOPMENT_BUILD || UNITY_EDITOR
                    if (Array.IndexOf(Environment.GetCommandLineArgs(), "--smoke-output") >= 0) gameObject.AddComponent<RuntimeSmoke>();
#endif
                }
            }
            catch (Exception error) { Debug.LogException(error); Application.Quit(1); }
        }
        private void Update()
        {
            if (worker == null) return;
            if (Time.realtimeSinceStartup >= nextReport)
            { var state = worker.Snapshot; Debug.Log($"TanksAI {state.RunId} {state.Status} step={state.Steps} loss={state.Loss:F5} steps/s={state.StepsPerSecond:F1}"); nextReport = Time.realtimeSinceStartup + 5; }
            if (!worker.IsRunning) { var state = worker.Snapshot; if (state.Error != null) Debug.LogError(state.Error); worker = null; Application.Quit(state.Status == "failed" ? 1 : 0); }
        }
        private void OnApplicationQuit() { if (worker != null) { worker.Stop(); worker.Completion.GetAwaiter().GetResult(); } }
    }
}
