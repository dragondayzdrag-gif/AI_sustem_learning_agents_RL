using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text;

namespace TanksAI.Core
{
    public enum AnalysisMetric
    {
        MeanScore, MeanReturn, SuccessRate, EpisodeCount, MeanLength,
        Loss, TdError, Epsilon, ReplayCount, Updates, StepsPerSecond
    }

    public sealed class AnalysisRun
    {
        public string ExperimentId { get; }
        public string ExperimentName { get; }
        public string RunId { get; }
        public string Status { get; }
        public string StartedUtc { get; }
        public int Seed { get; }
        public long Steps { get; }
        public long? EvaluationStep { get; }
        public long? EvaluationEpisodes { get; }
        public double? EvaluationMeanScore { get; }
        public double? EvaluationMeanReturn { get; }
        public double? EvaluationSuccessRate { get; }
        public int? EpisodeSteps { get; }
        public int? EvaluationSeed { get; }
        public int? ConfiguredEvaluationEpisodes { get; }

        internal AnalysisRun(Dictionary<string, object> row)
        {
            ExperimentId = (string)row["experiment_id"];
            ExperimentName = (string)row["experiment_name"];
            RunId = (string)row["run_id"];
            Status = (string)row["status"];
            StartedUtc = (string)row["started_utc"];
            Seed = Convert.ToInt32(row["seed"]);
            Steps = (long)row["steps"];
            EvaluationStep = row["eval_step"] as long?;
            EvaluationEpisodes = EvaluationStep.HasValue ? (long)row["eval_episodes"] : (long?)null;
            EvaluationMeanScore = ExperimentRepository.ObservedNumber(row["eval_score"]);
            EvaluationMeanReturn = ExperimentRepository.ObservedNumber(row["eval_return"]);
            EvaluationSuccessRate = ExperimentRepository.ObservedNumber(row["eval_success"]);
            EpisodeSteps = IntParameter(row["episode_steps"]);
            EvaluationSeed = IntParameter(row["evaluation_seed"]);
            ConfiguredEvaluationEpisodes = IntParameter(row["configured_evaluation_episodes"]);
        }

        private static int? IntParameter(object value)
        {
            return int.TryParse(value as string, NumberStyles.Integer, CultureInfo.InvariantCulture, out int number) ? number : (int?)null;
        }
    }

    public readonly struct AnalysisPoint
    {
        public long Step { get; }
        public double Value { get; }
        public long? Episodes { get; }

        internal AnalysisPoint(long step, double value, long? episodes)
        {
            Step = step;
            Value = value;
            Episodes = episodes;
        }
    }

    public sealed class AnalysisSeries
    {
        public string RunId { get; }
        public IReadOnlyList<AnalysisPoint> Points { get; }

        internal AnalysisSeries(string runId, IReadOnlyList<AnalysisPoint> points)
        {
            RunId = runId;
            Points = points;
        }
    }

    public sealed partial class ExperimentRepository
    {
        private const string AnalysisRunSelect = @"
            SELECT e.id AS experiment_id,e.name AS experiment_name,r.id AS run_id,r.seed,r.status,r.steps,r.started_utc,
                   MAX(p.step) AS eval_step,COUNT(p.run_id) AS eval_episodes,
                   AVG(p.score) AS eval_score,AVG(p.return_value) AS eval_return,AVG(p.success) AS eval_success,
                   ep.value AS episode_steps,es.value AS evaluation_seed,ec.value AS configured_evaluation_episodes
              FROM runs r JOIN experiments e ON e.id=r.experiment_id
              LEFT JOIN episodes p ON p.run_id=r.id AND p.phase='eval' AND p.step=(
                  SELECT MAX(step) FROM episodes WHERE run_id=r.id AND phase='eval')
              LEFT JOIN parameters ep ON ep.experiment_id=e.id AND ep.name='EpisodeSteps'
              LEFT JOIN parameters es ON es.experiment_id=e.id AND es.name='EvaluationSeed'
              LEFT JOIN parameters ec ON ec.experiment_id=e.id AND ec.name='EvaluationEpisodes'";

        private const string EpisodeAnalysisSource = " FROM episodes WHERE run_id=? AND phase=?";
        private const string MetricAnalysisSource = " FROM metrics WHERE run_id=?";
        private const string EpisodeAnalysisOrder = " GROUP BY step ORDER BY step";
        private const string MetricAnalysisOrder = " ORDER BY step";
        private const string EpisodeCountSql = "COUNT(*)";
        private static readonly (string Name, string Expression)[] EpisodeAnalysisColumns =
        {
            ("mean_score", "AVG(score)"), ("mean_return", "AVG(return_value)"), ("success_rate", "AVG(success)"),
            ("episode_count", EpisodeCountSql), ("mean_length", "AVG(length)")
        };
        private static readonly (string Name, string Expression)[] DiagnosticAnalysisColumns =
        {
            ("loss", "CASE WHEN updates>0 THEN loss END"), ("td_error", "CASE WHEN updates>0 THEN td_error END"),
            ("epsilon", "epsilon"), ("replay_count", "replay_count"), ("updates", "updates"),
            ("steps_per_second", "CASE WHEN steps_per_second>0 THEN steps_per_second END")
        };
        private static readonly string EpisodeAnalysisSelect = "SELECT step," +
            string.Join(",", EpisodeAnalysisColumns.Select(column => column.Expression + " AS " + column.Name)) + EpisodeAnalysisSource + EpisodeAnalysisOrder;
        private static readonly string MetricAnalysisSelect = "SELECT step," +
            string.Join(",", DiagnosticAnalysisColumns.Select(column => column.Expression + " AS " + column.Name)) + MetricAnalysisSource + MetricAnalysisOrder;

        private static string[] SelectedRunIds(IEnumerable<string> runIds)
        {
            if (runIds == null) throw new ArgumentNullException(nameof(runIds));
            return runIds.Where(id => !string.IsNullOrEmpty(id)).Distinct(StringComparer.Ordinal).ToArray();
        }

        private static void ValidateAnalysisPhase(string phase)
        {
            if (phase != "eval" && phase != "train") throw new ArgumentException("Неизвестная фаза анализа.", nameof(phase));
        }

        internal static double? ObservedNumber(object value)
        {
            if (value == null) return null;
            double number = Convert.ToDouble(value, CultureInfo.InvariantCulture);
            return double.IsNaN(number) || double.IsInfinity(number) ? (double?)null : number;
        }

        public IReadOnlyList<AnalysisRun> AnalysisRuns()
        {
            return Database.ReadRows(AnalysisRunSelect + " GROUP BY r.id ORDER BY r.started_utc DESC,r.id")
                .Select(row => new AnalysisRun(row)).ToList();
        }

        private static string AnalysisExpression(AnalysisMetric metric, out bool diagnostics)
        {
            int metricIndex = (int)metric;
            if (metricIndex < 0 || metricIndex >= EpisodeAnalysisColumns.Length + DiagnosticAnalysisColumns.Length)
                throw new ArgumentOutOfRangeException(nameof(metric));
            diagnostics = metricIndex >= EpisodeAnalysisColumns.Length;
            var column = diagnostics ? DiagnosticAnalysisColumns[metricIndex - EpisodeAnalysisColumns.Length] : EpisodeAnalysisColumns[metricIndex];
            return column.Expression;
        }

        public IReadOnlyList<AnalysisSeries> AnalysisCurves(IEnumerable<string> runIds, string phase, AnalysisMetric metric, int maxPointsPerRun = 400)
        {
            ValidateAnalysisPhase(phase);
            if (maxPointsPerRun < 4) throw new ArgumentOutOfRangeException(nameof(maxPointsPerRun), "Для графика требуется не менее четырёх точек.");
            string expression = AnalysisExpression(metric, out bool diagnostics);
            string sql = "SELECT step," + expression + " AS value" +
                (diagnostics ? MetricAnalysisSource + MetricAnalysisOrder : "," + EpisodeCountSql + " AS episode_count" + EpisodeAnalysisSource + EpisodeAnalysisOrder);
            var selected = SelectedRunIds(runIds);
            if (diagnostics && phase != "train") return Array.Empty<AnalysisSeries>();

            var series = new List<AnalysisSeries>(selected.Length);
            if (selected.Length == 0) return series;
            Database.Transaction(() =>
            {
                foreach (string runId in selected)
                {
                    // Границы читаются с концов индекса. Снимок чтения общий для всех выбранных запусков.
                    var bounds = diagnostics
                        ? Database.ReadRows(@"SELECT (SELECT MIN(step) FROM metrics WHERE run_id=r.id) AS first_step,
                                                   (SELECT MAX(step) FROM metrics WHERE run_id=r.id) AS last_step FROM runs r WHERE r.id=?", runId).FirstOrDefault()
                        : Database.ReadRows(@"SELECT (SELECT MIN(step) FROM episodes WHERE run_id=r.id AND phase=?) AS first_step,
                                                   (SELECT MAX(step) FROM episodes WHERE run_id=r.id AND phase=?) AS last_step FROM runs r WHERE r.id=?", phase, phase, runId).FirstOrDefault();
                    if (bounds == null) continue;
                    if (bounds["first_step"] == null)
                    {
                        series.Add(new AnalysisSeries(runId, Array.Empty<AnalysisPoint>()));
                        continue;
                    }
                    var rows = diagnostics ? Database.ReadRows(sql, runId) : Database.ReadRows(sql, runId, phase);
                    var points = AnalysisPoints(rows, diagnostics);
                    series.Add(new AnalysisSeries(runId, SampleAnalysisPoints(points, (long)bounds["first_step"], (long)bounds["last_step"], maxPointsPerRun)));
                }
            }, false);
            return series;
        }

        public IReadOnlyDictionary<string, AnalysisPoint> AnalysisAtStep(IEnumerable<string> runIds, string phase, AnalysisMetric metric, long step)
        {
            ValidateAnalysisPhase(phase);
            string expression = AnalysisExpression(metric, out bool diagnostics);
            var selected = SelectedRunIds(runIds);
            var points = new Dictionary<string, AnalysisPoint>(selected.Length, StringComparer.Ordinal);
            if (selected.Length == 0 || (diagnostics && phase != "train")) return points;

            // Обратный обход индекса начинает с указанного шага и останавливается на первом конечном значении.
            string finite = "(" + expression + ") BETWEEN ? AND ?";
            string sql = "SELECT step," + expression + " AS value" +
                (diagnostics ? MetricAnalysisSource + " AND step<=? AND " + finite :
                    "," + EpisodeCountSql + " AS episode_count" + EpisodeAnalysisSource + " AND step<=? GROUP BY step HAVING " + finite) +
                " ORDER BY step DESC LIMIT 1";
            Database.Transaction(() =>
            {
                foreach (string runId in selected)
                {
                    var rows = diagnostics
                        ? Database.ReadRows(sql, runId, step, double.MinValue, double.MaxValue)
                        : Database.ReadRows(sql, runId, phase, step, double.MinValue, double.MaxValue);
                    foreach (var point in AnalysisPoints(rows, diagnostics)) points.Add(runId, point);
                }
            }, false);
            return points;
        }

        private static IEnumerable<AnalysisPoint> AnalysisPoints(IEnumerable<Dictionary<string, object>> rows, bool diagnostics)
        {
            foreach (var row in rows)
            {
                double? value = ObservedNumber(row["value"]);
                if (value.HasValue) yield return new AnalysisPoint((long)row["step"], value.Value, diagnostics ? (long?)null : (long)row["episode_count"]);
            }
        }

        private static IReadOnlyList<AnalysisPoint> SampleAnalysisPoints(IEnumerable<AnalysisPoint> points, long firstStep, long lastStep, int limit)
        {
            var exact = new List<AnalysisPoint>();
            List<AnalysisPoint> sampled = null;
            int bucketCount = (limit - 2) / 2;
            int previousBucket = -1;
            AnalysisPoint min = default, max = default, last = default;

            void AddIfNew(AnalysisPoint point)
            {
                if (sampled[sampled.Count - 1].Step != point.Step) sampled.Add(point);
            }

            void CloseBucket()
            {
                if (min.Step <= max.Step) { AddIfNew(min); AddIfNew(max); }
                else { AddIfNew(max); AddIfNew(min); }
            }

            void Sample(AnalysisPoint point)
            {
                int bucket = Math.Min(bucketCount - 1, (int)(((decimal)point.Step - firstStep) * bucketCount / ((decimal)lastStep - firstStep)));
                if (bucket != previousBucket)
                {
                    if (previousBucket >= 0) CloseBucket();
                    previousBucket = bucket;
                    min = max = point;
                }
                if (point.Value < min.Value) min = point;
                if (point.Value >= max.Value) max = point;
                last = point;
            }

            foreach (var point in points)
            {
                if (sampled == null && exact.Count < limit)
                {
                    exact.Add(point);
                    continue;
                }
                if (sampled == null)
                {
                    sampled = new List<AnalysisPoint> { exact[0] };
                    foreach (var buffered in exact) Sample(buffered);
                }
                Sample(point);
            }
            if (sampled == null) return exact;
            CloseBucket();
            AddIfNew(last);
            return sampled;
        }

        public void ExportAnalysis(IEnumerable<string> runIds, string phase, string destination)
        {
            ValidateAnalysisPhase(phase);
            var selected = SelectedRunIds(runIds);
            string path = SqliteDatabase.WritablePath(destination);
            if (File.Exists(path)) throw new IOException("Файл назначения уже существует. Выберите новое имя.");
            string temporaryPath = System.IO.Path.Combine(System.IO.Path.GetDirectoryName(path), "analysis-" + Guid.NewGuid().ToString("N") + ".tmp");
            var output = new FileStream(temporaryPath, FileMode.CreateNew);
            try
            {
                using (output)
                using (var writer = new StreamWriter(output, new UTF8Encoding(true)))
                {
                    writer.WriteLine("experiment_id,experiment_name,run_id,seed,status,run_steps,episode_steps,evaluation_seed,configured_evaluation_episodes,phase,step," +
                        string.Join(",", EpisodeAnalysisColumns.Concat(DiagnosticAnalysisColumns).Select(column => column.Name)));
                    Database.Transaction(() =>
                    {
                        foreach (string runId in selected)
                        {
                            var row = Database.ReadRows(AnalysisRunSelect + " WHERE r.id=? GROUP BY r.id", runId).FirstOrDefault();
                            if (row != null) WriteAnalysisRows(writer, new AnalysisRun(row), phase);
                        }
                    }, false);
                }
                File.Move(temporaryPath, path);
            }
            finally { File.Delete(temporaryPath); }
        }

        private void WriteAnalysisRows(TextWriter writer, AnalysisRun run, string phase)
        {
            string identity = string.Join(",", new object[] { run.ExperimentId, run.ExperimentName, run.RunId, run.Seed, run.Status, run.Steps,
                run.EpisodeSteps, run.EvaluationSeed, run.ConfiguredEvaluationEpisodes, phase }.Select(Csv));
            var metricRows = phase == "train" ? Database.ReadRows(MetricAnalysisSelect, run.RunId) : Enumerable.Empty<Dictionary<string, object>>();
            using (var episodes = Database.ReadRows(EpisodeAnalysisSelect, run.RunId, phase).GetEnumerator())
            using (var diagnostics = metricRows.GetEnumerator())
            {
                bool moreEpisodes = episodes.MoveNext(), moreDiagnostics = diagnostics.MoveNext();
                void WriteRow(long? step, Dictionary<string, object> episode, Dictionary<string, object> diagnostic)
                {
                    object Read(Dictionary<string, object> values, string column)
                    {
                        object value = values?[column];
                        return value is double ? ObservedNumber(value) : value;
                    }
                    writer.WriteLine(identity + "," + Csv(step) + "," + string.Join(",", EpisodeAnalysisColumns.Select(column => Csv(Read(episode, column.Name)))) + "," +
                        string.Join(",", DiagnosticAnalysisColumns.Select(column => Csv(Read(diagnostic, column.Name)))));
                }
                if (!moreEpisodes && !moreDiagnostics) WriteRow(null, null, null);
                while (moreEpisodes || moreDiagnostics)
                {
                    long? episodeStep = moreEpisodes ? (long)episodes.Current["step"] : (long?)null;
                    long? diagnosticStep = moreDiagnostics ? (long)diagnostics.Current["step"] : (long?)null;
                    long step = episodeStep.HasValue && diagnosticStep.HasValue ? Math.Min(episodeStep.Value, diagnosticStep.Value) : (episodeStep ?? diagnosticStep).Value;
                    WriteRow(step, episodeStep == step ? episodes.Current : null, diagnosticStep == step ? diagnostics.Current : null);
                    if (episodeStep == step) moreEpisodes = episodes.MoveNext();
                    if (diagnosticStep == step) moreDiagnostics = diagnostics.MoveNext();
                }
            }
        }
    }
}
