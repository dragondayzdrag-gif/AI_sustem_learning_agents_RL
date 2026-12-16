using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text;
using System.Threading;

namespace TanksAI.Core
{
    // Только фиксированные сообщения, которые можно показать в библиотеке экспериментов.
    internal sealed class ResumeException : InvalidOperationException
    {
        internal ResumeException(string message) : base(message) { }
    }

    public sealed partial class ExperimentRepository : IDisposable
    {
        public const int SchemaVersion = 1;
        public readonly SqliteDatabase Database;
        public string Path { get { return Database.Path; } }
        public static string Utc { get { return DateTime.UtcNow.ToString("O", CultureInfo.InvariantCulture); } }
        public ExperimentRepository(string path) : this(path, false) { }
        public ExperimentRepository(string path, bool readOnly)
        {
            Database = new SqliteDatabase(path, readOnly);
            try
            {
                if (readOnly)
                {
                    RequireSchema(Convert.ToInt32(Database.Scalar("PRAGMA user_version")));
                    return;
                }
                Database.Execute("PRAGMA foreign_keys=ON"); Database.Execute("PRAGMA synchronous=FULL");
                Database.Transaction(() =>
                {
                    int version = Convert.ToInt32(Database.Scalar("PRAGMA user_version"));
                    if (version != 0) RequireSchema(version);
                    if (version == 0 && Convert.ToInt64(Database.Scalar("SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")) > 0) throw new InvalidDataException("Этот файл не является базой tanksAI.");
                    Database.Execute("CREATE TABLE IF NOT EXISTS experiments(id TEXT PRIMARY KEY, name TEXT NOT NULL, notes TEXT NOT NULL, created_utc TEXT NOT NULL, settings_json TEXT NOT NULL, settings_hash TEXT NOT NULL)");
                    Database.Execute("CREATE TABLE IF NOT EXISTS parameters(experiment_id TEXT NOT NULL REFERENCES experiments(id), name TEXT NOT NULL, value TEXT NOT NULL, PRIMARY KEY(experiment_id,name))");
                    Database.Execute("CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY, experiment_id TEXT NOT NULL REFERENCES experiments(id), seed INTEGER NOT NULL, status TEXT NOT NULL, started_utc TEXT NOT NULL, ended_utc TEXT, heartbeat_utc TEXT NOT NULL, host TEXT NOT NULL, runtime TEXT NOT NULL, code_version TEXT NOT NULL, parent_run_id TEXT REFERENCES runs(id), parent_checkpoint_id TEXT, steps INTEGER NOT NULL DEFAULT 0, error TEXT)");
                    Database.Execute("CREATE TABLE IF NOT EXISTS episodes(run_id TEXT NOT NULL REFERENCES runs(id), sequence INTEGER NOT NULL, step INTEGER NOT NULL, phase TEXT NOT NULL, environment INTEGER NOT NULL, length INTEGER NOT NULL, score INTEGER NOT NULL, return_value REAL NOT NULL, success INTEGER NOT NULL, PRIMARY KEY(run_id,sequence))");
                    Database.Execute("CREATE TABLE IF NOT EXISTS metrics(run_id TEXT NOT NULL REFERENCES runs(id), step INTEGER NOT NULL, loss REAL NOT NULL, td_error REAL NOT NULL, epsilon REAL NOT NULL, replay_count INTEGER NOT NULL, updates INTEGER NOT NULL, steps_per_second REAL NOT NULL, utc TEXT NOT NULL, PRIMARY KEY(run_id,step))");
                    Database.Execute("CREATE TABLE IF NOT EXISTS checkpoints(id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES runs(id), step INTEGER NOT NULL, created_utc TEXT NOT NULL, sha256 TEXT NOT NULL, payload BLOB NOT NULL)");
                    Database.Execute("CREATE TABLE IF NOT EXISTS events(id TEXT PRIMARY KEY, run_id TEXT REFERENCES runs(id), utc TEXT NOT NULL, kind TEXT NOT NULL, message TEXT NOT NULL)");
                    Database.Execute("CREATE INDEX IF NOT EXISTS episodes_analysis ON episodes(run_id,phase,step)");
                    Database.Execute("CREATE INDEX IF NOT EXISTS checkpoints_latest ON checkpoints(run_id,step DESC)");
                    Database.Execute("CREATE INDEX IF NOT EXISTS runs_experiment ON runs(experiment_id,started_utc)");
                    CreateBlameSchema();
                    Database.Execute("PRAGMA user_version=1");
                });
                Database.Execute("PRAGMA journal_mode=WAL");
            }
            catch { Database.Dispose(); throw; }
        }
        private static void RequireSchema(int version)
        {
            if (version != SchemaVersion) throw new InvalidDataException("Неподдерживаемая версия БД: " + version);
        }
        public static string Hash(byte[] bytes) { using (var sha = SHA256.Create()) return BitConverter.ToString(sha.ComputeHash(bytes)).Replace("-", "").ToLowerInvariant(); }
        public string CreateExperiment(ExperimentSettings settings)
        {
            return SaveExperiment(settings, false, out _);
        }
        public string GetOrCreateExperiment(ExperimentSettings settings, out bool created)
        {
            return SaveExperiment(settings, true, out created);
        }
        private string SaveExperiment(ExperimentSettings settings, bool reuseIdentical, out bool created)
        {
            settings.RequireValid();
            new TankEnvironment(settings, settings.Seed);
            string json = settings.ToJson(), hash = Hash(Encoding.UTF8.GetBytes(json));
            string id = null;
            bool inserted = false;
            Database.Transaction(() =>
            {
                if (reuseIdentical)
                {
                    // Полные снимки совпадают побайтно. В снимке из старой БД могут отсутствовать новые поля.
                    id = Database.Scalar("SELECT id FROM experiments WHERE settings_hash=? AND settings_json=? ORDER BY created_utc,id LIMIT 1", hash, json) as string;
                    if (id != null) return;
                    var candidates = Database.Query("SELECT id FROM experiments WHERE name=? ORDER BY created_utc,id", settings.Name);
                    foreach (var candidate in candidates)
                    {
                        string candidateId = (string)candidate["id"];
                        if (LoadExperiment(candidateId).ToJson() != json) continue;
                        id = candidateId;
                        return;
                    }
                }
                id = Guid.NewGuid().ToString("N");
                Database.Execute("INSERT INTO experiments VALUES(?,?,?,?,?,?)", id, settings.Name, settings.Notes ?? "", Utc, json, hash);
                foreach (var f in ExperimentSettings.Fields)
                {
                    object value = f.GetValue(settings); string text = value is int[] array ? string.Join(",", array) : Convert.ToString(value, CultureInfo.InvariantCulture);
                    Database.Execute("INSERT INTO parameters VALUES(?,?,?)", id, f.Name, text ?? "");
                }
                inserted = true;
            });
            created = inserted;
            return id;
        }
        public ExperimentSettings LoadExperiment(string id)
        {
            var rows = Database.Query("SELECT settings_json,settings_hash FROM experiments WHERE id=?", id);
            if (rows.Count == 0) throw new KeyNotFoundException("Эксперимент не найден: " + id);
            string json = (string)rows[0]["settings_json"];
            if (Hash(Encoding.UTF8.GetBytes(json)) != (string)rows[0]["settings_hash"]) throw new InvalidDataException("Повреждены настройки эксперимента.");
            return ExperimentSettings.FromJson(json);
        }
        public List<Dictionary<string, object>> Experiments()
        { return Database.Query("SELECT e.id,e.name,e.created_utc,COUNT(r.id) AS runs FROM experiments e LEFT JOIN runs r ON r.experiment_id=e.id GROUP BY e.id ORDER BY e.created_utc DESC"); }
        public List<Dictionary<string, object>> Runs(string experimentId)
        {
            return Database.Query("SELECT r.*, d.training_device, (SELECT AVG(return_value) FROM episodes p WHERE p.run_id=r.id AND phase='eval' AND step=(SELECT MAX(step) FROM episodes WHERE run_id=r.id AND phase='eval')) AS eval_return, " +
                "(SELECT id FROM checkpoints WHERE run_id=r.id ORDER BY step DESC,created_utc DESC,id DESC LIMIT 1) AS latest_checkpoint_id " +
                "FROM runs r LEFT JOIN (SELECT run_id,MAX(message) AS training_device FROM events WHERE kind='training_device' GROUP BY run_id) d ON d.run_id=r.id " +
                "WHERE r.experiment_id=? ORDER BY r.started_utc DESC", experimentId);
        }
        public string StartRun(string experiment, int seed, string codeVersion, string parentRun = null, string parentCheckpoint = null)
        {
            string id = Guid.NewGuid().ToString("N"), now = Utc;
            Database.Execute("INSERT INTO runs(id,experiment_id,seed,status,started_utc,heartbeat_utc,host,runtime,code_version,parent_run_id,parent_checkpoint_id) VALUES(?,?,?,'running',?,?,?,?,?,?,?)", id, experiment, seed, now, now, Environment.MachineName, Environment.Version.ToString(), codeVersion, parentRun, parentCheckpoint);
            Event(id, "started", parentRun == null ? "Новый запуск" : "Восстановление из checkpoint " + parentCheckpoint); return id;
        }
        private const string BudgetPrefix = "End step: ";
        internal TrainingEngine RestoreStopped(string experiment, string run, out string checkpoint, out long budgetEnd)
        {
            var row = Database.Query(@"SELECT r.status,r.seed,r.steps,c.id,c.step FROM runs r
                LEFT JOIN checkpoints c ON c.run_id=r.id WHERE r.id=? AND r.experiment_id=?
                ORDER BY c.step DESC,c.created_utc DESC,c.id DESC LIMIT 1", run, experiment).FirstOrDefault();
            if (row == null) throw new ResumeException("Запуск не найден в выбранном эксперименте.");
            string status = row["status"] as string;
            if (status != "stopped" && status != "interrupted")
                throw new ResumeException("Продолжить можно только остановленный или прерванный запуск.");
            checkpoint = row["id"] as string;
            if (checkpoint == null) throw new ResumeException("У этого запуска нет сохранений для продолжения.");
            long step = Convert.ToInt64(row["step"]);
            if (step < 0 || (status == "stopped" && step != Convert.ToInt64(row["steps"])))
                throw new ResumeException("Шаг остановки не совпадает с сохранением. Проверьте раздел «Сохранения».");

            var message = Database.Scalar("SELECT message FROM events WHERE run_id=? AND kind='budget' ORDER BY utc DESC,id DESC LIMIT 1", run);
            budgetEnd = 0;
            if (message != null && (!(message is string text) || !text.StartsWith(BudgetPrefix, StringComparison.Ordinal) ||
                !long.TryParse(text.Substring(BudgetPrefix.Length), NumberStyles.None, CultureInfo.InvariantCulture, out budgetEnd) ||
                budgetEnd <= 0 || budgetEnd - step > 1000000000))
                throw new ResumeException("Не удалось определить сохранённый лимит шагов. Проверьте раздел «Сохранения».");

            var engine = LoadCheckpoint(checkpoint);
            if (engine.Steps != step || engine.Settings.Seed != Convert.ToInt32(row["seed"]))
                throw new ResumeException("Шаг или seed сохранения не соответствует запуску.");
            // У старых запусков могло не быть события с индивидуальным лимитом.
            if (message == null) budgetEnd = engine.Settings.TotalSteps;
            if (budgetEnd <= step) throw new ResumeException("Лимит шагов исчерпан. Откройте «Сохранения» и задайте дополнительные шаги.");
            return engine;
        }
        internal string StartTrainingRun(string experiment, int seed, string version, string parent, string checkpoint, long budgetEnd, bool resume, TrainingDevice device)
        {
            string id = null;
            // Проверку и регистрацию выполняем под одной блокировкой записи, распаковку — до неё.
            Database.Transaction(() =>
            {
                if (resume && Database.Scalar("SELECT 1 FROM runs WHERE parent_run_id=? AND status IN ('running','paused') LIMIT 1", parent) != null)
                    throw new ResumeException("Этот запуск уже продолжается.");
                id = StartRun(experiment, seed, version, parent, checkpoint);
                Event(id, "budget", BudgetPrefix + budgetEnd.ToString(CultureInfo.InvariantCulture));
                Event(id, "training_device", device.ToString());
            });
            return id;
        }
        public void Event(string runId, string kind, string message)
        { Database.Execute("INSERT INTO events VALUES(?,?,?,?,?)", Guid.NewGuid().ToString("N"), runId, Utc, kind, message); }
        public void RecordEpisodes(string runId, List<EpisodeRecord> records)
        {
            foreach (var e in records) Database.Execute("INSERT INTO episodes VALUES(?,?,?,?,?,?,?,?,?)", runId, e.Sequence, e.Step, e.Phase, e.Environment, e.Length, e.Score, e.Return, e.Success);
        }
        public void Flush(string runId, TrainingEngine engine, List<EpisodeRecord> records, double throughput, string status)
        {
            Database.Transaction(() =>
            {
                RecordEpisodes(runId, records);
                Database.Execute("INSERT OR REPLACE INTO metrics VALUES(?,?,?,?,?,?,?,?,?)", runId, engine.Steps, engine.LastLoss, engine.LastTdError, engine.Epsilon, engine.Replay.Count, engine.Online.Updates, throughput, Utc);
                Database.Execute("UPDATE runs SET steps=?,heartbeat_utc=?,status=? WHERE id=?", engine.Steps, Utc, status, runId);
            });
            records.Clear();
        }
        public string SaveCheckpoint(string runId, TrainingEngine engine)
        {
            return StoreCheckpoint(runId, engine.Steps, engine.Checkpoint());
        }
        internal string StoreCheckpoint(string runId, long step, byte[] payload)
        {
            string id = Guid.NewGuid().ToString("N");
            Database.Execute("INSERT INTO checkpoints VALUES(?,?,?,?,?,?)", id, runId, step, Utc, Hash(payload), payload);
            return id;
        }
        public List<Dictionary<string, object>> Checkpoints(string runId)
        { return Database.Query("SELECT id,step,created_utc,length(payload) AS bytes FROM checkpoints WHERE run_id=? ORDER BY step DESC,created_utc DESC,id DESC", runId); }
        public TrainingEngine LoadCheckpoint(string id) { return TrainingEngine.Restore(ReadCheckpointPayload(id, out _)); }
        public CheckpointPlayback LoadCheckpointPlayback(string id, CancellationToken cancellationToken = default)
        {
            var payload = ReadCheckpointPayload(id, out string sourceRuntime, cancellationToken);
            bool roundLidar = Version.TryParse(sourceRuntime, out var version) && version.Major >= 5;
            return TrainingEngine.RestorePlayback(payload, roundLidar, cancellationToken);
        }
        private byte[] ReadCheckpointPayload(string id, out string sourceRuntime, CancellationToken cancellationToken = default)
        {
            cancellationToken.ThrowIfCancellationRequested();
            var row = Database.Query("SELECT c.sha256,c.payload,r.runtime FROM checkpoints c LEFT JOIN runs r ON r.id=c.run_id WHERE c.id=?", id).FirstOrDefault();
            cancellationToken.ThrowIfCancellationRequested();
            if (row == null) throw new KeyNotFoundException("Checkpoint не найден.");
            if (!(row["payload"] is byte[] payload) || payload.Length == 0) throw new InvalidDataException("Checkpoint пуст.");
            string digest = Hash(payload);
            cancellationToken.ThrowIfCancellationRequested();
            if (digest != (row["sha256"] as string)) throw new InvalidDataException("Checkpoint повреждён. Контрольная сумма SHA-256 не совпала.");
            sourceRuntime = row["runtime"] as string;
            return payload;
        }
        public string CheckpointRun(string checkpointId)
        { return Database.Scalar("SELECT run_id FROM checkpoints WHERE id=?", checkpointId) as string ?? throw new KeyNotFoundException("Checkpoint не найден."); }
        public string RunExperiment(string runId)
        { return Database.Scalar("SELECT experiment_id FROM runs WHERE id=?", runId) as string ?? throw new KeyNotFoundException("Запуск не найден."); }
        public void Finish(string run, string status, long steps, string error = null)
        { Database.Execute("UPDATE runs SET status=?,steps=?,ended_utc=?,heartbeat_utc=?,error=? WHERE id=?", status, steps, Utc, Utc, error, run); Event(run, status, error ?? status); }
        public void MarkInterrupted(string run)
        {
            Database.Execute("UPDATE runs SET status='interrupted',ended_utc=? WHERE id=? AND status IN ('running','paused') AND heartbeat_utc < ?", Utc, run, DateTime.UtcNow.AddMinutes(-5).ToString("O"));
        }
        public List<Dictionary<string, object>> EpisodeCurve(string run, string phase)
        { return Database.Query("SELECT step,AVG(return_value) AS mean_return,AVG(score) AS mean_score,AVG(success) AS success_rate,COUNT(*) AS episodes FROM episodes WHERE run_id=? AND phase=? GROUP BY step ORDER BY step", run, phase); }
        public List<Dictionary<string, object>> Comparison()
        {
            return Database.Query("SELECT e.id,e.name,r.seed,r.id AS run_id,r.steps,r.status,AVG(p.return_value) AS eval_return,AVG(p.success) AS success_rate FROM experiments e JOIN runs r ON r.experiment_id=e.id LEFT JOIN episodes p ON p.run_id=r.id AND p.phase='eval' AND p.step=(SELECT MAX(step) FROM episodes WHERE run_id=r.id AND phase='eval') GROUP BY r.id ORDER BY e.name,r.seed");
        }
        private static string Csv(object value)
        {
            string s = value is double number ? number.ToString("R", CultureInfo.InvariantCulture) : Convert.ToString(value, CultureInfo.InvariantCulture) ?? "";
            if (value is string && s.Length > 0)
            {
                string trimmed = s.TrimStart();
                if ("\t\r\n".IndexOf(s[0]) >= 0 || (trimmed.Length > 0 && "=+-@".IndexOf(trimmed[0]) >= 0)) s = "'" + s;
            }
            return "\"" + s.Replace("\"", "\"\"") + "\"";
        }
        public void ExportEpisodes(string run, string destination)
        {
            var path = SqliteDatabase.WritablePath(destination);
            var rows = Database.Query("SELECT * FROM episodes WHERE run_id=? ORDER BY sequence", run);
            using (var writer = new StreamWriter(new FileStream(path, FileMode.CreateNew), new UTF8Encoding(true)))
            {
                writer.WriteLine("run_id,sequence,step,phase,environment,length,score,return_value,success");
                foreach (var row in rows) writer.WriteLine(string.Join(",", new[] { "run_id", "sequence", "step", "phase", "environment", "length", "score", "return_value", "success" }.Select(k => Csv(row[k]))));
            }
        }
        public void Merge(string source)
        {
            string path = System.IO.Path.GetFullPath(source);
            if (!File.Exists(path) || string.Equals(path, Path, StringComparison.OrdinalIgnoreCase)) throw new IOException("Выберите другой существующий файл БД.");
            // The source is attached read-only; copied result packages should have completed/stopped runs.
            Database.Execute("ATTACH DATABASE ? AS incoming", new Uri(path).AbsoluteUri + "?mode=ro");
            try
            {
                if (Convert.ToInt32(Database.Scalar("PRAGMA incoming.user_version")) != SchemaVersion) throw new InvalidDataException("Версия импортируемой БД не поддерживается.");
                Database.Transaction(() =>
                {
                    if (Convert.ToInt64(Database.Scalar("SELECT COUNT(*) FROM incoming.experiments i JOIN main.experiments e ON e.id=i.id WHERE e.settings_hash<>i.settings_hash")) > 0) throw new InvalidDataException("Конфликт настроек эксперимента.");
                    // Refuse changed duplicate runs: repeated import is idempotent, never silently overwrite data.
                    if (Convert.ToInt64(Database.Scalar("SELECT COUNT(*) FROM incoming.runs i JOIN main.runs r ON r.id=i.id WHERE r.steps<>i.steps OR r.status<>i.status")) > 0) throw new InvalidDataException("Обновлённый запуск с таким ID уже существует. Импортируйте в отдельную БД для сравнения.");
                    foreach (string table in new[] { "experiments", "parameters", "runs", "episodes", "metrics", "checkpoints", "events" })
                        Database.Execute("INSERT OR IGNORE INTO main." + table + " SELECT * FROM incoming." + table);
                    MergeBlame();
                }, false);
            }
            finally { Database.Execute("DETACH DATABASE incoming"); }
        }
        public void Dispose() { Database.Dispose(); }
    }
}
