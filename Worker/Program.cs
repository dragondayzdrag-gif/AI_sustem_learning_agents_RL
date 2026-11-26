using System;
using System.IO;
using System.Runtime.InteropServices;
using System.Threading;
using System.Threading.Tasks;
using TanksAI.Core;

internal static class Program
{
    public static async Task<int> Main(string[] args)
    {
        try
        {
            string defaultDatabase = Path.GetFullPath("data/tanksai.db");
            if (args.Length > 0 && args[0] == "bridge")
                return await BridgeCommands.Run(args, defaultDatabase);
            if (args.Length == 0 || Array.IndexOf(args, "--help") >= 0)
            {
                Console.WriteLine("TanksAI worker\nbridge list|create|runs|status|compare|train|stop [параметры]\nbridge compare (--runs ID,ID | --experiments ID,ID) [--phase eval|train] [--metric MeanScore] [--step N]\n--train --db FILE --experiment ID [--seed N] [--checkpoint ID] [--steps N]\nCtrl+C или SIGTERM сохраняет checkpoint и завершает запуск.");
                return 0;
            }
            var options = WorkerArguments.Parse(args, defaultDatabase);
            if (!options.Headless) throw new ArgumentException("Укажите команду bridge или --train.");
            return await Train(options);
        }
        catch (Exception error) { Console.Error.WriteLine(error.Message); return 1; }
    }

    internal static async Task<int> Train(WorkerArguments options, SqliteDatabase bridgeControl = null)
    {
        var session = new TrainingSession();
        using var stop = new CancellationTokenSource();
        ConsoleCancelEventHandler cancel = (_, e) => { e.Cancel = true; stop.Cancel(); };
        Console.CancelKeyPress += cancel;
        try
        {
            using var termination = OperatingSystem.IsWindows() ? null : PosixSignalRegistration.Create(
                PosixSignal.SIGTERM, context => { context.Cancel = true; stop.Cancel(); });
            session.Start(options.Database, options.Experiment, options.Checkpoint, options.Seed, options.Steps, "2.0.0");
            using var registration = stop.Token.Register(session.Stop);
            if (bridgeControl != null)
            {
                try { await BridgeCommands.MonitorTraining(session, options, bridgeControl); }
                finally { session.Stop(); await session.Completion; }
            }
            else while (session.IsRunning)
            {
                await Task.WhenAny(session.Completion, Task.Delay(5000));
                var snapshot = session.Snapshot;
                Console.WriteLine($"{DateTime.UtcNow:O} run={snapshot.RunId} status={snapshot.Status} steps={snapshot.Steps}/{snapshot.BudgetEnd} loss={snapshot.Loss:F6} steps_per_second={snapshot.StepsPerSecond:F1}");
            }
            var final = session.Snapshot;
            if (final.Error != null) Console.Error.WriteLine(final.Error);
            return final.Status == "failed" ? 1 : 0;
        }
        finally { Console.CancelKeyPress -= cancel; }
    }
}
