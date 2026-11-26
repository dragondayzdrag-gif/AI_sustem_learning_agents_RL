using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Text.Json;
using System.Threading.Tasks;
using TanksAI.Core;

internal static class BridgeCommands
{
    public static async Task<int> Run(string[] args, string defaultDatabase)
    {
        if (args.Length < 2) throw new ArgumentException("После bridge укажите list, create, runs, status, train или stop.");
        string command = args[1];
        string[] required = command switch
        {
            "list" => Array.Empty<string>(),
            "create" => new[] { "--profile" },
            "runs" => new[] { "--experiment" },
            "status" or "stop" => new[] { "--run" },
            "train" => new[] { "--experiment", "--seed", "--steps" },
            _ => throw new ArgumentException("Неизвестная команда bridge: " + command)
        };
        var values = new Dictionary<string, string>();
        for (int i = 2; i < args.Length; i++)
        {
            string key = args[i];
            if (key != "--db" && !required.Contains(key)) throw new ArgumentException("Неизвестный параметр: " + key);
            if (++i == args.Length || string.IsNullOrWhiteSpace(args[i]) || args[i].StartsWith("--", StringComparison.Ordinal))
                throw new ArgumentException("Отсутствует значение " + key);
            if (!values.TryAdd(key, args[i])) throw new ArgumentException("Повторяется параметр: " + key);
        }
        foreach (string key in required)
            if (!values.ContainsKey(key)) throw new ArgumentException("Отсутствует параметр " + key);
        string path = values.GetValueOrDefault("--db", defaultDatabase);
        if (command == "create")
        {
            var settings = ReadProfile(values["--profile"]);
            using var writer = new ExperimentRepository(path);
            string id = writer.GetOrCreateExperiment(settings, out bool created);
            var hash = writer.Database.Scalar("SELECT settings_hash FROM experiments WHERE id=?", id);
            Print(new { experiment_id = id, created, settings_hash = hash });
            return 0;
        }

        if (!File.Exists(path)) throw new FileNotFoundException("База данных не найдена: " + path);
        using (var reader = new ExperimentRepository(path, readOnly: true))
        {
            switch (command)
            {
                case "list":
                    Print(new { experiments = reader.Experiments().Select(row => RenameId(row, "experiment_id")) });
                    return 0;
                case "status":
                    Print(Status(reader.Database, values["--run"]));
                    return 0;
                case "runs":
                case "train":
                    string experiment = values["--experiment"];
                    if (reader.Database.Scalar("SELECT id FROM experiments WHERE id=?", experiment) == null)
                        throw new ArgumentException("Эксперимент не найден: " + experiment);
                    if (command == "runs")
                    {
                        Print(new { experiment_id = experiment, runs = reader.Runs(experiment).Select(row => RenameId(row, "run_id")) });
                        return 0;
                    }
                    break;
            }
        }
        using var control = new SqliteDatabase(path);
        if (command == "stop")
        {
            Print(RequestStop(control, values["--run"]));
            return 0;
        }
        var options = WorkerArguments.Parse(args.Skip(2).Prepend("--train").ToArray(), defaultDatabase);
        return await Program.Train(options, control);
    }

    private static ExperimentSettings ReadProfile(string path)
    {
        using var profile = JsonDocument.Parse(File.ReadAllText(path));
        var fields = ProfileFields(profile.RootElement, typeof(ExperimentSettings));
        if (fields.TryGetValue("Walls", out var walls) && walls.ValueKind == JsonValueKind.Array)
            foreach (var wall in walls.EnumerateArray()) ProfileFields(wall, typeof(WallSpec));
        return ExperimentSettings.FromJson(JsonSerializer.Serialize(fields));
    }

    private static Dictionary<string, JsonElement> ProfileFields(JsonElement element, Type type)
    {
        if (element.ValueKind != JsonValueKind.Object) throw new InvalidDataException("Ожидается JSON-объект: " + type.Name);
        var result = new Dictionary<string, JsonElement>();
        foreach (var field in element.EnumerateObject())
        {
            if (type.GetField(field.Name, BindingFlags.Public | BindingFlags.Instance) == null)
                throw new InvalidDataException("Неизвестное поле профиля: " + field.Name);
            if (!result.TryAdd(field.Name, field.Value)) throw new InvalidDataException("Повторяется поле профиля: " + field.Name);
        }
        return result;
    }

    private static Dictionary<string, object> RenameId(Dictionary<string, object> row, string name)
    {
        row[name] = row["id"];
        row.Remove("id");
        return row;
    }

    private static Dictionary<string, object> Status(SqliteDatabase db, string run)
    {
        Dictionary<string, object> result = null;
        db.Transaction(() =>
        {
            var row = db.Query("SELECT * FROM runs WHERE id=?", run).FirstOrDefault();
            if (row == null) throw new ArgumentException("Запуск не найден: " + run);
            result = RenameId(row, "run_id");
            result["metrics"] = db.Query("SELECT step,loss,td_error,epsilon,replay_count,updates,steps_per_second,utc FROM metrics WHERE run_id=? ORDER BY step DESC LIMIT 1", run).FirstOrDefault();
            result["training"] = db.Query("SELECT COUNT(*) AS episodes,AVG(score) AS mean_score,AVG(return_value) AS mean_return FROM episodes WHERE run_id=? AND phase='train'", run)[0];
            result["evaluation"] = db.Query(
                "SELECT step,COUNT(*) AS episodes,AVG(score) AS mean_score,AVG(return_value) AS mean_return,AVG(success) AS success_rate " +
                "FROM episodes WHERE run_id=? AND phase='eval' AND step=(SELECT MAX(step) FROM episodes WHERE run_id=? AND phase='eval') GROUP BY step", run, run).FirstOrDefault();
            result["checkpoint"] = db.Query(
                "SELECT id AS checkpoint_id,step,created_utc,length(payload) AS bytes,sha256 FROM checkpoints WHERE run_id=? ORDER BY step DESC,created_utc DESC LIMIT 1", run).FirstOrDefault();
        }, immediate: false);
        return result;
    }

    private const string OwnerEvent = "bridge_owner";
    private const string StopEvent = "bridge_stop_requested";

    // Детерминированный ID позволяет проверять запрос по первичному ключу таблицы событий.
    private static bool HasEvent(SqliteDatabase db, string run, string kind)
    {
        return db.Scalar("SELECT 1 FROM events WHERE id=? AND run_id=? AND kind=?", kind + ":" + run, run, kind) != null;
    }

    private static void AddEvent(SqliteDatabase db, string run, string kind, string message)
    {
        db.Execute("INSERT INTO events(id,run_id,utc,kind,message) VALUES(?,?,?,?,?)",
            kind + ":" + run, run, ExperimentRepository.Utc, kind, message);
    }

    private static object RequestStop(SqliteDatabase db, string run)
    {
        string status = null;
        bool requested = false;
        db.Transaction(() =>
        {
            status = db.Scalar("SELECT status FROM runs WHERE id=?", run) as string;
            if (status == null) throw new ArgumentException("Запуск не найден: " + run);
            requested = HasEvent(db, run, StopEvent);
            if (status != "running" && status != "paused") return;
            if (!HasEvent(db, run, OwnerEvent))
                throw new InvalidOperationException("Этот запуск не зарегистрирован командой bridge train.");
            if (requested) return;
            AddEvent(db, run, StopEvent, "Запрошена штатная остановка обучения.");
            requested = true;
        });
        return new { run_id = run, status, stop_requested = requested };
    }

    public static async Task MonitorTraining(TrainingSession session, WorkerArguments options, SqliteDatabase control)
    {
        string ownedRun = null;
        bool first = true, stopping = false;
        var progress = Stopwatch.StartNew();
        var completion = session.Completion;
        while (true)
        {
            bool finished = completion.IsCompleted;
            var snapshot = session.Snapshot;
            bool newRun = snapshot.RunId != null && ownedRun == null;
            if (newRun)
            {
                AddEvent(control, snapshot.RunId, OwnerEvent, "Запуском управляет bridge train.");
                ownedRun = snapshot.RunId;
            }
            if (finished)
            {
                PrintSnapshot("final", snapshot, options);
                return;
            }
            if (ownedRun != null && !stopping && HasEvent(control, ownedRun, StopEvent))
            {
                session.Stop();
                stopping = true;
            }
            if (first || newRun || progress.ElapsedMilliseconds >= 5000)
            {
                PrintSnapshot("progress", snapshot, options);
                first = false;
                progress.Restart();
            }
            await Task.WhenAny(completion, Task.Delay(500));
        }
    }

    private static void PrintSnapshot(string kind, SessionSnapshot snapshot, WorkerArguments options)
    {
        Print(new
        {
            @event = kind,
            run_id = snapshot.RunId,
            experiment_id = options.Experiment,
            seed = options.Seed,
            status = snapshot.Status,
            steps = snapshot.Steps,
            budget_end = snapshot.BudgetEnd == 0 ? options.Steps : snapshot.BudgetEnd,
            episodes = snapshot.Episodes,
            updates = snapshot.Updates,
            loss = snapshot.Loss,
            epsilon = snapshot.Epsilon,
            replay_count = snapshot.ReplayCount,
            steps_per_second = snapshot.StepsPerSecond
        });
    }

    private static void Print(object value) => Console.WriteLine(JsonSerializer.Serialize(value));
}
