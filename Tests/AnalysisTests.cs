using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Microsoft.VisualBasic.FileIO;
using TanksAI.Core;

internal static class AnalysisTests
{
    public static void Run(string directory)
    {
        string path = Path.Combine(directory, "analysis.db");
        string first, second, empty, unselected, firstExperiment, secondExperiment;
        using (var repository = new ExperimentRepository(path))
        {
            firstExperiment = repository.CreateExperiment(new ExperimentSettings { Name = "Профиль, \"А\"", EvaluationSeed = 123, EpisodeSteps = 100, EvaluationEpisodes = 2 });
            secondExperiment = repository.CreateExperiment(new ExperimentSettings { Name = "  =Профиль Б", EvaluationSeed = 124, EpisodeSteps = 250, EvaluationEpisodes = 3 });
            first = repository.StartRun(firstExperiment, 42, "test");
            second = repository.StartRun(secondExperiment, 43, "test");
            empty = repository.StartRun(firstExperiment, 44, "test");
            unselected = repository.StartRun(secondExperiment, 42, "test");
            repository.Database.Execute("DELETE FROM parameters WHERE experiment_id=? AND name=?", secondExperiment, "EvaluationSeed");
            repository.Database.Transaction(() =>
            {
                repository.RecordEpisodes(first, new List<EpisodeRecord>
                {
                    Episode(1, 25, "eval", 10, 2, 4, true),
                    Episode(2, 91, "train", 80, 0, -4, false),
                    Episode(3, 130, "train", 11, 2, 3, true),
                    Episode(4, 130, "eval", 6, 0, -2, false),
                    Episode(5, 130, "eval", 14, 3, 4, true)
                });
                repository.RecordEpisodes(second, new List<EpisodeRecord> { Episode(1, 105, "eval", 9, 2, 5, true) });
                repository.RecordEpisodes(unselected, new List<EpisodeRecord> { Episode(1, 130, "eval", 1, 9, 100, true) });
                Metric(repository, first, 35, 0, 0, 0, 0, 0, 0);
                Metric(repository, first, 130, 0, 0.5, 0.25, 32, 2, 64);
                for (int i = 0; i <= 141; i++)
                {
                    double loss = i == 10 ? 1000 : i == 12 ? -250 : 1;
                    Metric(repository, second, 5000000000L + i * 13L, loss, 1, 0.5, 64, i + 1, 100);
                }
            });
            repository.Finish(first, "completed", 156);
        }

        using (var repository = new ExperimentRepository(path, readOnly: true))
        {
            var catalog = repository.AnalysisRuns().ToDictionary(run => run.RunId);
            Check(catalog.Count == 4 && catalog[first].ExperimentId == firstExperiment && catalog[second].ExperimentId == secondExperiment,
                "Каталог не различает запуски из разных экспериментов.");
            var a = catalog[first];
            Check(a.ExperimentName == "Профиль, \"А\"" && a.Seed == 42 && a.Status == "completed" && a.Steps == 156,
                "В каталоге неверно записано состояние завершённого запуска.");
            Check(a.EvaluationStep == 130 && a.EvaluationEpisodes == 2 && a.EvaluationMeanScore == 1.5 && a.EvaluationMeanReturn == 1 && a.EvaluationSuccessRate == 0.5,
                "Сводка не совпадает с эпизодами последней оценки.");
            Check(a.EvaluationSeed == 123 && a.EpisodeSteps == 100 && a.ConfiguredEvaluationEpisodes == 2 && !catalog[second].EvaluationSeed.HasValue,
                "Условия оценки отсутствуют либо заполнены за старую БД.");
            var pending = catalog[empty];
            Check(pending.Status == "running" && !pending.EvaluationStep.HasValue && !pending.EvaluationEpisodes.HasValue && !pending.EvaluationMeanScore.HasValue,
                "У активного запуска без оценок появились фиктивные результаты.");
            var selected = new[] { second, first, first, empty, "' OR 1=1 --" };
            var evaluation = repository.AnalysisCurves(selected, "eval", AnalysisMetric.MeanScore);
            Check(evaluation.Select(series => series.RunId).SequenceEqual(new[] { second, first, empty }), "Выбраны непредусмотренные, повторные или неверно упорядоченные запуски.");
            Check(evaluation[0].Points.Single().Step == 105 && evaluation[1].Points.Select(p => p.Step).SequenceEqual(new long[] { 25, 130 }) && evaluation[2].Points.Count == 0,
                "Оценки не сопоставлены по собственным реальным шагам.");
            Check(evaluation[1].Points.Last().Episodes == 2 && evaluation[1].Points.Last().Value == 1.5,
                "Средний счёт и число эпизодов на шаге расходятся со сводкой.");
            Check(repository.AnalysisCurves(new[] { first }, "eval", AnalysisMetric.MeanLength).Single().Points.Last().Value == 10 &&
                repository.AnalysisCurves(new[] { first }, "eval", AnalysisMetric.EpisodeCount).Single().Points.Last().Value == 2,
                "Длина и число эпизодов посчитаны неверно.");
            Check(repository.AnalysisCurves(new[] { first }, "train", AnalysisMetric.MeanReturn).Single().Points.Select(p => p.Value).SequenceEqual(new double[] { -4, 3 }),
                "Эпизоды обучения смешались с оценкой.");
            var loss = repository.AnalysisCurves(new[] { first }, "train", AnalysisMetric.Loss).Single().Points.Single();
            Check(loss.Step == 130 && loss.Value == 0 && !loss.Episodes.HasValue, "Loss до первых обновлений или измеренный ноль отображается неверно.");
            Check(repository.AnalysisCurves(new[] { first }, "train", AnalysisMetric.StepsPerSecond).Single().Points.Single().Step == 130 &&
                repository.AnalysisCurves(new[] { first }, "eval", AnalysisMetric.Loss).Count == 0, "Диагностика получила недоступный замер или попала в оценку.");
            var reduced = repository.AnalysisCurves(new[] { second }, "train", AnalysisMetric.Loss, maxPointsPerRun: 8).Single().Points;
            Check(reduced.Count <= 8 && reduced.First().Step == 5000000000L && reduced.Last().Step == 5000001833L &&
                reduced.Zip(reduced.Skip(1), (aPoint, bPoint) => aPoint.Step < bPoint.Step).All(ordered => ordered) &&
                reduced.Any(p => p.Step == 5000000130L && p.Value == 1000) && reduced.Any(p => p.Step == 5000000156L && p.Value == -250),
                "В сокращённой кривой потерялись крайние точки, выбросы или порядок шагов.");
            Check(repository.AnalysisAtStep(selected, "eval", AnalysisMetric.MeanScore, 24).Count == 0,
                "До первой оценки срез содержит выдуманное значение.");
            var snapshot = repository.AnalysisAtStep(selected, "eval", AnalysisMetric.MeanScore, 110);
            Check(snapshot.Count == 2 && snapshot[first].Step == 25 && snapshot[first].Value == 2 && snapshot[first].Episodes == 1 &&
                snapshot[second].Step == 105 && snapshot[second].Value == 2,
                "Срез на общем шаге усреднил собственные шаги запусков или взял точку из будущего.");
            var capped = repository.AnalysisAtStep(selected, "eval", AnalysisMetric.MeanScore, long.MaxValue);
            Check(capped[first].Step == 130 && capped[first].Value == 1.5 && capped[first].Episodes == 2 && capped[second].Step == 105,
                "После последнего замера срез расходится с последней записанной оценкой.");
            Check(repository.AnalysisAtStep(new[] { first }, "train", AnalysisMetric.Loss, 35).Count == 0 &&
                repository.AnalysisAtStep(new[] { first }, "train", AnalysisMetric.Epsilon, 35)[first].Value == 0,
                "Срез пропустил наблюдаемый ноль или вернул неизмеренный loss.");
            var rawPoint = repository.AnalysisAtStep(new[] { second }, "train", AnalysisMetric.Loss, 5000000018L)[second];
            Check(rawPoint.Step == 5000000013L && rawPoint.Value == 1 && reduced.All(point => point.Step != rawPoint.Step),
                "Срез использовал точки сокращённой кривой вместо полной истории.");

            string trainCsv = Path.Combine(directory, "analysis-train.csv");
            repository.ExportAnalysis(selected, "train", trainCsv);
            var trainRows = CsvRows(trainCsv);
            Check(trainRows.Count == 142 + 3 + 1 && !trainRows.Any(row => row["run_id"] == unselected), "CSV содержит неполную историю или незапрошенный запуск.");
            var sameStep = trainRows.Single(row => row["run_id"] == first && row["step"] == "130");
            Check(sameStep["experiment_id"] == firstExperiment && sameStep["experiment_name"] == "Профиль, \"А\"" &&
                sameStep["seed"] == "42" && sameStep["mean_score"] == "2" && sameStep["mean_return"] == "3" && sameStep["loss"] == "0",
                "CSV неверно объединяет наблюдения на одном шаге или искажает имя эксперимента.");
            var metricOnly = trainRows.Single(row => row["run_id"] == first && row["step"] == "35");
            Check(metricOnly["loss"] == "" && metricOnly["steps_per_second"] == "" && metricOnly["mean_score"] == "" && metricOnly["epsilon"] == "0",
                "CSV подставил диспетчерский ноль вместо отсутствующего наблюдения.");
            Check(trainRows.Single(row => row["run_id"] == empty)["step"] == "" &&
                trainRows.First(row => row["run_id"] == second)["experiment_name"] == "'  =Профиль Б",
                "CSV потерял запуск без точек или допустил интерпретацию имени как формулы.");

            string evalCsv = Path.Combine(directory, "analysis-eval.csv");
            repository.ExportAnalysis(new[] { first, second, empty }, "eval", evalCsv);
            var evalRows = CsvRows(evalCsv);
            var lastEvaluation = evalRows.Single(row => row["run_id"] == first && row["step"] == "130");
            Check(evalRows.Count == 4 && evalRows.All(row => row["phase"] == "eval" && row["loss"] == "") &&
                lastEvaluation["mean_score"] == "1.5" && lastEvaluation["success_rate"] == "0.5" && lastEvaluation["episode_count"] == "2",
                "Сгруппированные оценки в CSV расходятся с каталогом и графиком.");
            bool duplicateRejected = false;
            try { repository.ExportAnalysis(new[] { second }, "eval", evalCsv); }
            catch (IOException) { duplicateRejected = true; }
            Check(duplicateRejected && CsvRows(evalCsv).Count == 4, "Экспорт перезаписал существующий CSV.");

            var cancelledRead = new InvalidOperationException("Прерывание чтения после первой строки.");
            try
            {
                foreach (var row in repository.Database.ReadRows("SELECT id FROM runs ORDER BY id")) throw cancelledRead;
            }
            catch (InvalidOperationException error) when (ReferenceEquals(error, cancelledRead)) { }
            using (var writer = new ExperimentRepository(path))
                writer.RecordEpisodes(empty, new List<EpisodeRecord> { Episode(1, 85, "eval", 4, 0, 0, false) });
            Check(repository.AnalysisRuns().Single(run => run.RunId == empty).EvaluationStep == 85,
                "Следующее чтение активного запуска осталось на снимке прерванного запроса.");
        }
    }

    private static EpisodeRecord Episode(long sequence, long step, string phase, int length, int score, float reward, bool success)
    {
        return new EpisodeRecord { Sequence = sequence, Step = step, Phase = phase, Length = length, Score = score, Return = reward, Success = success };
    }

    private static void Metric(ExperimentRepository repository, string run, long step, double loss, double error, double epsilon, int replay, int updates, double rate)
    {
        repository.Database.Execute("INSERT INTO metrics VALUES(?,?,?,?,?,?,?,?,?)", run, step, loss, error, epsilon, replay, updates, rate, ExperimentRepository.Utc);
    }

    private static List<Dictionary<string, string>> CsvRows(string path)
    {
        var rows = new List<Dictionary<string, string>>();
        using (var parser = new TextFieldParser(path) { TrimWhiteSpace = false })
        {
            parser.SetDelimiters(",");
            var columns = parser.ReadFields();
            while (!parser.EndOfData)
            {
                var fields = parser.ReadFields();
                Check(columns.Length == fields.Length, "Нарушено число колонок CSV.");
                rows.Add(columns.Zip(fields, (key, value) => new { key, value }).ToDictionary(item => item.key, item => item.value));
            }
        }
        return rows;
    }

    private static void Check(bool condition, string message)
    {
        if (!condition) throw new InvalidDataException(message);
    }
}
