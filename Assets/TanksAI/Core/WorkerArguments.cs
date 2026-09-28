using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;

namespace TanksAI.Core
{
    public sealed class WorkerArguments
    {
        public string Database, Experiment, Checkpoint;
        public int? Seed;
        public long Steps;
        public bool Headless;
        public static WorkerArguments Parse(string[] args, string defaultDatabase)
        {
            var values = new Dictionary<string, string>(); bool headless = false;
            for (int i = 0; i < args.Length; i++)
            {
                if (args[i] == "--train") headless = true;
                else if (args[i] == "--db" || args[i] == "--experiment" || args[i] == "--checkpoint" || args[i] == "--seed" || args[i] == "--steps")
                {
                    if (i + 1 == args.Length || args[i + 1].StartsWith("--")) throw new ArgumentException("Отсутствует значение " + args[i]);
                    if (values.ContainsKey(args[i])) throw new ArgumentException("Параметр повторяется: " + args[i]);
                    values[args[i]] = args[++i];
                }
            }
            var result = new WorkerArguments { Headless = headless, Database = values.ContainsKey("--db") ? values["--db"] : defaultDatabase };
            if (values.ContainsKey("--experiment")) result.Experiment = values["--experiment"];
            if (values.ContainsKey("--checkpoint")) result.Checkpoint = values["--checkpoint"];
            if (values.ContainsKey("--seed")) { result.Seed = int.Parse(values["--seed"], CultureInfo.InvariantCulture); if (result.Seed < 1) throw new ArgumentException("Seed должен быть положительным."); }
            if (values.ContainsKey("--steps")) { result.Steps = long.Parse(values["--steps"], CultureInfo.InvariantCulture); if (result.Steps < 1 || result.Steps > 1000000000) throw new ArgumentException("Steps: 1 … 1000000000."); }
            if (headless && (string.IsNullOrEmpty(result.Experiment) || !File.Exists(result.Database))) throw new ArgumentException("Для --train укажите существующую --db и --experiment из UI.");
            return result;
        }
    }
}
