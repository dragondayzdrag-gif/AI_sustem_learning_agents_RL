using System;
using System.IO;
using System.Threading.Tasks;
using System.Runtime.InteropServices;
using TanksAI.Core;

internal static class Program
{
    public static async Task<int> Main(string[] args)
    {
        if (args.Length == 0 || Array.IndexOf(args, "--help") >= 0)
        {
            Console.WriteLine("TanksAI CPU worker\n--train --db FILE --experiment ID [--seed N] [--checkpoint ID] [--steps N]\nSettings are created in Unity UI and stored in SQLite. Steps overrides the additional transition budget.\nCtrl+C or SIGTERM saves a checkpoint and exits. Resume creates a new run linked to its parent."); return 0;
        }
        try
        {
            var options = WorkerArguments.Parse(args, Path.GetFullPath("data/tanksai.db"));
            if (!options.Headless) throw new ArgumentException("Specify --train (create experiments in Unity UI).");
            var session = new TrainingSession();
            Console.CancelKeyPress += (_, e) => { e.Cancel = true; session.Stop(); };
            using (var termination = OperatingSystem.IsWindows() ? null : PosixSignalRegistration.Create(PosixSignal.SIGTERM, context => { context.Cancel = true; session.Stop(); }))
            {
                session.Start(options.Database, options.Experiment, options.Checkpoint, options.Seed, options.Steps, "2.0.0");
                while (session.IsRunning)
                {
                    await Task.WhenAny(session.Completion, Task.Delay(5000)); var s = session.Snapshot;
                    Console.WriteLine($"{DateTime.UtcNow:O} run={s.RunId} status={s.Status} steps={s.Steps}/{s.BudgetEnd} loss={s.Loss:F6} steps_per_second={s.StepsPerSecond:F1}");
                }
                var final = session.Snapshot;
                if (final.Error != null) Console.Error.WriteLine(final.Error);
                return final.Status == "failed" ? 1 : 0;
            }
        }
        catch (Exception error) { Console.Error.WriteLine(error.Message); return 1; }
    }
}
