using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading;
using System.Xml;
using TanksAI.Core;

internal static class BlameResearchAgentTests
{
    static void Check(bool ok, string failure) { if (!ok) throw new Exception(failure); }
    static void Reject(Action action)
    {
        try { action(); }
        catch (InvalidDataException) { return; }
        catch (XmlException) { return; }
        throw new Exception("Приняты недопустимые данные исследователя.");
    }

    public static void Run()
    {
        var baseline = new ExperimentSettings
        {
            TotalSteps = 80, BatchSize = 4, WarmupSteps = 8, ReplayCapacity = 64, HiddenLayers = new[] { 8 },
            EnvironmentCount = 1, EpisodeSteps = 12, Sensor = SensorKind.Coordinates
        };
        var local = BlameResearchAgent.ProposeAsync(baseline, 1, null, false, CancellationToken.None).GetAwaiter().GetResult();
        Check(local.Origin == "Локальная гипотеза" && local.Apply(baseline).NStep != baseline.NStep, "Происхождение или параметры первой гипотезы.");
        var previous = new[] { new BlameResearchObservation { Program = local.Program, Difference = 1, PairedDifferences = new[] { 1d, 1d } } };
        var follow = BlameResearchAgent.ProposeAsync(baseline, 2, previous, false, CancellationToken.None).GetAwaiter().GetResult();
        previous[0].Difference = -1;
        var other = BlameResearchAgent.ProposeAsync(baseline, 2, previous, false, CancellationToken.None).GetAwaiter().GetResult();
        Check(follow.Program != local.Program && follow.SourceId == local.SourceId && other.SourceId != local.SourceId,
            "Следующая гипотеза должна учитывать знак измеренной разности.");
        var tie = new[] {
            new BlameResearchObservation { Program = local.Program, Difference = 1, TimeRatio = 1.3 },
            new BlameResearchObservation { Program = other.Program, Difference = 1, TimeRatio = 0.8 } };
        var cheaper = BlameResearchAgent.ProposeAsync(baseline, 4, tie, false, CancellationToken.None).GetAwaiter().GetResult();
        Check(cheaper.SourceId == other.SourceId, "При равной оценке должен учитываться расход времени.");

        const string json = "{\"program\":\"blame/1\\n0 replay 0\\n50 replay 70\",\"source\":\"per\",\"hypothesis\":\"Проверим переключение выборки в середине обучения.\"}";
        var tried = new HashSet<string>();
        Func<string, BlameResearchProposal> parse = value => BlameResearchAgent.FromReply(Encoding.UTF8.GetBytes(value), baseline, tried, BlameResearchAgent.Catalog);
        var scheduled = parse(json);
        Check(scheduled.Origin == "Codex CLI" && scheduled.ArticleUrl == BlameResearchAgent.Catalog[1].Url, "Потерян источник программы.");
        Reject(() => parse(json.Replace("0 replay 0", "0 reward 10")));
        Reject(() => parse(json.Replace("50 replay 70", "50 replay 101")));
        Reject(() => parse(json.Replace("50 replay 70", "1 nstep 4")));
        Reject(() => parse(json.Replace("\"per\"", "\"rainbow\"")));
        Reject(() => parse(json.Replace("\"per\"", "\"arxiv:0000.99999\"")));
        Reject(() => parse(json.Replace("0 replay 0\\n50 replay 70", "0 replay 60")));
        Reject(() => parse(json.Replace("\"source\":", "\"extra\":1,\"source\":")));
        var beforeWarmup = BlameResearchAgent.RestoreProgram("blame/1\n0 double 0\n5 double 1");
        Check(!beforeWarmup.Changes(baseline), "Изменение только до прогрева повторяет контроль.");
        var betweenUpdates = BlameResearchAgent.RestoreProgram("blame/1\n0 double 1\n10 double 0\n12 double 1");
        Check(!betweenUpdates.Changes(baseline), "Изменение между двумя обновлениями повторяет контроль.");
        var firstUpdate = BlameResearchAgent.RestoreProgram("blame/1\n0 double 0\n10 double 1");
        Check(firstUpdate.Changes(baseline), "Обновление на последнем шаге фазы надо учесть.");
        var zeroAlpha = baseline.Copy();
        zeroAlpha.PriorityAlpha = 0;
        var independentReplay = BlameResearchAgent.RestoreProgram("blame/1\n0 replay 0");
        Check(independentReplay.Changes(zeroAlpha), "Выборка со стратификацией при alpha=0 отличается от независимой.");
        zeroAlpha.PrioritizedReplay = false;
        Check(!independentReplay.Changes(zeroAlpha), "Повтор независимой выборки совпадает с контролем.");
        tried.Add(scheduled.Program);
        Reject(() => parse(json));
        Check(scheduled.Apply(baseline).PrioritizedReplay == false && baseline.PrioritizedReplay, "Изменена общая контрольная конфигурация.");

        var schedule = BlameResearchAgent.RestoreProgram(scheduled.Program);
        var engine = new TrainingEngine(schedule.Apply(baseline));
        TrainingEngine resumed = null;
        for (int step = 0; step < baseline.TotalSteps; step++)
        {
            if (step == 39) resumed = TrainingEngine.Restore(engine.Checkpoint());
            schedule.Advance(engine.Settings, engine.Steps, baseline.TotalSteps);
            Check(engine.Settings.PrioritizedReplay == (step >= 40), "Неверная граница переключения PER.");
            engine.Step();
            if (resumed == null) continue;
            schedule.Advance(resumed.Settings, resumed.Steps, baseline.TotalSteps);
            resumed.Step();
        }
        Check(engine.Online.Updates > 0 && engine.Episodes > 0 && engine.Checkpoint().SequenceEqual(resumed.Checkpoint()), "Восстановленная программа расходится после переключения PER.");

        const string entry = "<entry><id>http://arxiv.org/abs/2502.12345v2</id><published>2025-02-03T10:00:00Z</published><title>Replay study</title><author><name>A. Test</name></author><summary>  Two  sentences. </summary></entry>";
        const string feed = "<feed xmlns='http://www.w3.org/2005/Atom'>" + entry + entry + "</feed>";
        Func<string, IReadOnlyList<BlamePaper>> read = xml =>
        {
            using (var input = new MemoryStream(Encoding.UTF8.GetBytes(xml))) return BlameResearchAgent.ReadFeed(input);
        };
        var discovered = read(feed);
        Check(discovered.Count == 1 && discovered[0].Url == "https://arxiv.org/abs/2502.12345v2" && discovered[0].Authors == "A. Test" && discovered[0].Year == 2025, "Метаданные или дедупликация arXiv.");
        Check(read(feed.Replace("arxiv.org/abs/", "example.com/abs/")).Count == 0, "Подмена адреса arXiv.");
        Reject(() => read("<!DOCTYPE feed [<!ENTITY x 'test'>]>" + feed));
        Reject(() => read("<unexpected/>"));
        foreach (var invoke in new Action[] {
            () => BlameResearchAgent.DiscoverAsync(new CancellationToken(true)).GetAwaiter().GetResult(),
            () => BlameResearchAgent.ProposeAsync(baseline, 1, null, true, new CancellationToken(true)).GetAwaiter().GetResult() })
        {
            try { invoke(); }
            catch (OperationCanceledException) { continue; }
            throw new Exception("Отменённый запрос исследователя был запущен.");
        }
    }
}
