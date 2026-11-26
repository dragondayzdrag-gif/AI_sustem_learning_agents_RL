using System;
using System.Collections.Generic;
using System.Linq;

namespace TanksAI.Core
{
    public sealed partial class ExperimentRepository
    {
        private static readonly string[] BlameTables = {
            "blame_budgets", "blame_sessions", "blame_papers", "blame_ideas", "blame_models", "blame_maps"
        };

        private void CreateBlameSchema()
        {
            Database.Execute("CREATE TABLE IF NOT EXISTS blame_budgets(experiment_id TEXT PRIMARY KEY REFERENCES experiments(id), budget_json TEXT NOT NULL)");
            Database.Execute(@"CREATE TABLE IF NOT EXISTS blame_sessions(id TEXT PRIMARY KEY, experiment_id TEXT NOT NULL REFERENCES experiments(id),
                started_utc TEXT NOT NULL, ended_utc TEXT, status TEXT NOT NULL, reason TEXT NOT NULL DEFAULT '', code_version TEXT NOT NULL,
                protocol TEXT NOT NULL, budget_json TEXT NOT NULL, agent_calls INTEGER NOT NULL DEFAULT 0, elapsed_ms INTEGER NOT NULL DEFAULT 0,
                paper_queries INTEGER NOT NULL DEFAULT 0, papers_found INTEGER NOT NULL DEFAULT 0, paper_note TEXT NOT NULL DEFAULT '')");
            Database.Execute(@"CREATE TABLE IF NOT EXISTS blame_papers(session_id TEXT NOT NULL REFERENCES blame_sessions(id), paper_id TEXT NOT NULL,
                title TEXT NOT NULL, authors TEXT, year INTEGER, venue TEXT, url TEXT, abstract_text TEXT, origin TEXT NOT NULL, PRIMARY KEY(session_id,paper_id))");
            Database.Execute(@"CREATE TABLE IF NOT EXISTS blame_ideas(id TEXT PRIMARY KEY, session_id TEXT NOT NULL REFERENCES blame_sessions(id), ordinal INTEGER NOT NULL,
                source TEXT, article TEXT, url TEXT, hypothesis TEXT, program TEXT, prompt_version TEXT NOT NULL, status TEXT NOT NULL,
                reason TEXT NOT NULL DEFAULT '', quality_diff REAL, paired_json TEXT, time_ratio REAL, update_ratio REAL, UNIQUE(session_id,ordinal))");
            Database.Execute(@"CREATE TABLE IF NOT EXISTS blame_models(run_id TEXT PRIMARY KEY REFERENCES runs(id), idea_id TEXT NOT NULL REFERENCES blame_ideas(id),
                seed INTEGER NOT NULL, arm TEXT NOT NULL, train_map TEXT NOT NULL, train_seed INTEGER NOT NULL, predicted_bytes INTEGER NOT NULL,
                elapsed_ms INTEGER NOT NULL DEFAULT 0, train_ms INTEGER, steps INTEGER NOT NULL DEFAULT 0, updates INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL, reason TEXT NOT NULL DEFAULT '', UNIQUE(idea_id,seed,arm))");
            Database.Execute(@"CREATE TABLE IF NOT EXISTS blame_maps(run_id TEXT NOT NULL REFERENCES blame_models(run_id), map_seed INTEGER NOT NULL, map_name TEXT NOT NULL,
                wall_count INTEGER NOT NULL, map_json TEXT NOT NULL, eval_count INTEGER NOT NULL, mean_score REAL NOT NULL, mean_return REAL NOT NULL,
                success_rate REAL NOT NULL, eval_steps INTEGER NOT NULL, elapsed_ms INTEGER NOT NULL, episodes_json TEXT NOT NULL, PRIMARY KEY(run_id,map_seed))");
            Database.Execute("CREATE INDEX IF NOT EXISTS blame_session_history ON blame_sessions(experiment_id,started_utc)");
        }

        public BlameBudget LoadBlameBudget(string experimentId)
        {
            string json = Database.Scalar("SELECT budget_json FROM blame_budgets WHERE experiment_id=?", experimentId) as string;
            return json == null ? new BlameBudget() : BlameBudget.FromJson(json);
        }

        public void SaveBlameBudget(string experimentId, BlameBudget budget)
        {
            budget.RequireValid();
            Database.Execute("INSERT OR REPLACE INTO blame_budgets VALUES(?,?)", experimentId, budget.ToJson());
        }

        public List<Dictionary<string, object>> BlameSessions(string experimentId) =>
            Database.Query("SELECT * FROM blame_sessions WHERE experiment_id=? ORDER BY started_utc DESC,id", experimentId);
        public List<Dictionary<string, object>> BlameIdeas(string sessionId) =>
            Database.Query("SELECT * FROM blame_ideas WHERE session_id=? ORDER BY ordinal", sessionId);
        public List<Dictionary<string, object>> BlamePapers(string sessionId) =>
            Database.Query("SELECT * FROM blame_papers WHERE session_id=? ORDER BY origin,title", sessionId);
        public List<Dictionary<string, object>> BlameTrials(string ideaId) =>
            Database.Query(@"SELECT m.*,a.map_seed,a.map_name,a.wall_count,a.map_json,a.eval_count,a.mean_score,a.mean_return,a.success_rate,
                a.eval_steps,a.elapsed_ms AS eval_ms,a.episodes_json,(SELECT id FROM checkpoints WHERE run_id=m.run_id ORDER BY step DESC LIMIT 1) AS checkpoint_id
                FROM blame_models m LEFT JOIN blame_maps a ON a.run_id=m.run_id
                WHERE m.idea_id=? ORDER BY m.seed,a.wall_count,m.arm", ideaId);

        internal List<BlameResearchObservation> BlameHistory(string experimentId, string version, string protocol)
        {
            return Database.Query(@"SELECT program,quality_diff,paired_json,time_ratio,update_ratio FROM blame_ideas i JOIN blame_sessions s ON s.id=i.session_id
                WHERE s.experiment_id=? AND s.code_version=? AND s.protocol=? AND quality_diff IS NOT NULL
                ORDER BY s.started_utc DESC,i.ordinal DESC LIMIT 32", experimentId, version, protocol)
                .Select(r => new BlameResearchObservation { Program = (string)r["program"], Difference = Convert.ToDouble(r["quality_diff"]),
                    PairedDifferences = BlameJson.Read<double[]>((string)r["paired_json"]),
                    TimeRatio = r["time_ratio"] as double?, UpdateRatio = r["update_ratio"] as double? }).Reverse().ToList();
        }

        internal void RecordBlamePapers(string session, IEnumerable<BlamePaper> papers, string origin)
        {
            Database.Transaction(() => {
                foreach (var paper in papers)
                    Database.Execute("INSERT OR IGNORE INTO blame_papers VALUES(?,?,?,?,?,?,?,?,?)", session, paper.Id, paper.Title,
                        paper.Authors, paper.Year, paper.Venue, paper.Url, paper.Abstract, origin);
            });
        }

        internal void RecoverBlameSessions()
        {
            // Вызывается только владельцем блокировки базы. Предыдущий процесс уже не выполняет эти запуски.
            const string reason = "Процесс завершился до записи итога";
            Database.Transaction(() => {
                Database.Execute("UPDATE runs SET status='interrupted', ended_utc=?,error=? WHERE status='running' AND id IN (SELECT run_id FROM blame_models WHERE status='В работе')", Utc, reason);
                Database.Execute("UPDATE blame_models SET status='Прервано',reason=? WHERE status='В работе'", reason);
                Database.Execute("UPDATE blame_ideas SET status='Прервано',reason=? WHERE status='В работе'", reason);
                Database.Execute("UPDATE blame_sessions SET status='Прервано',reason=?,ended_utc=? WHERE status='В работе'", reason, Utc);
            });
        }

        private void MergeBlame()
        {
            if (Database.Scalar("SELECT name FROM incoming.sqlite_master WHERE type='table' AND name='blame_sessions'") == null) return;
            if (Convert.ToInt64(Database.Scalar("SELECT COUNT(*) FROM incoming.blame_sessions i JOIN main.blame_sessions s ON s.id=i.id WHERE i.status<>s.status OR i.elapsed_ms<>s.elapsed_ms")) != 0)
                throw new InvalidOperationException("Импортируемая серия «Эры Блейма» отличается от существующей.");
            if (Database.Scalar("SELECT 1 FROM incoming.blame_sessions WHERE status='В работе' LIMIT 1") != null)
                throw new InvalidOperationException("Завершите серию «Эры Блейма» перед импортом её базы.");
            foreach (string table in BlameTables)
                Database.Execute("INSERT OR IGNORE INTO main." + table + " SELECT * FROM incoming." + table);
        }
    }
}
