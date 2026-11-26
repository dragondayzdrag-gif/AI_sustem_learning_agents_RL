using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Reflection;
using System.Threading;
using System.Threading.Tasks;
using TanksAI.Core;
using UnityEngine;

namespace TanksAI.Runtime
{
    public sealed partial class ExperimentApp
    {
        private const int BlamePage = 6;
        private string blameExperiment, blameSession, blameIdea, blameTaskExperiment, blameStatus = "";
        private BlameBudget blameBudget;
        private readonly Dictionary<string, string> blameInputs = new Dictionary<string, string>();
        private List<Dictionary<string, object>> blameSessions = new List<Dictionary<string, object>>();
        private List<Dictionary<string, object>> blamePapers = new List<Dictionary<string, object>>();
        private List<Dictionary<string, object>> blameIdeas = new List<Dictionary<string, object>>();
        private List<Dictionary<string, object>> blameTrials = new List<Dictionary<string, object>>();
        private Vector2 blameControlsScroll, blameHistoryScroll;
        private bool blameShowPapers;
        private Action blameUiAction;
        private Task<string> blameTask;
        private CancellationTokenSource blameCancellation;
        private readonly ConcurrentQueue<string> blameProgress = new ConcurrentQueue<string>();
        private bool BlameBusy => blameTask != null;

        private void ResetBlame()
        {
            blameExperiment = blameSession = blameIdea = null;
            blameBudget = null; blameInputs.Clear(); blameSessions.Clear(); blamePapers.Clear(); blameIdeas.Clear(); blameTrials.Clear();
            blameUiAction = null; blameShowPapers = false; blameStatus = ""; blameControlsScroll = blameHistoryScroll = Vector2.zero;
        }

        private void SelectBlameExperiment(string id)
        {
            blameExperiment = id; blameSession = blameIdea = null; blameShowPapers = false;
            blameBudget = repository.LoadBlameBudget(id); blameInputs.Clear();
            foreach (var field in BlameFields())
                blameInputs[field.Name] = Convert.ToString(field.GetValue(blameBudget), CultureInfo.InvariantCulture);
            RefreshBlameHistory();
        }

        private static IEnumerable<FieldInfo> BlameFields()
        {
            return typeof(BlameBudget).GetFields().Where(field => field.GetCustomAttribute<SettingAttribute>() != null);
        }

        private BlameBudget ReadBlameBudget()
        {
            var result = new BlameBudget();
            foreach (var field in BlameFields())
            {
                var setting = field.GetCustomAttribute<SettingAttribute>();
                if (!int.TryParse(blameInputs[field.Name], NumberStyles.Integer, CultureInfo.InvariantCulture, out int value))
                    throw new ArgumentException("Укажите целое число: " + setting.Label + ".");
                field.SetValue(result, value);
            }
            var errors = result.Validate();
            if (errors.Count != 0) throw new ArgumentException(string.Join("\n", errors));
            return result;
        }

        private void SaveBlameBudget()
        {
            if (blameExperiment == null) throw new InvalidOperationException("Выберите эксперимент.");
            blameBudget = ReadBlameBudget(); repository.SaveBlameBudget(blameExperiment, blameBudget);
            blameStatus = "Настройки исследования сохранены в базе.";
        }

        private void StartBlame()
        {
            if (OperationBusy) throw new InvalidOperationException("Дождитесь завершения текущего запуска.");
            SaveBlameBudget();
            string path = repository.Path, id = blameExperiment, version = BlameRunner.BuildVersion(Application.version);
            blameTaskExperiment = id;
            BlameBudget budget = blameBudget;
            blameCancellation = new CancellationTokenSource();
            CancellationToken token = blameCancellation.Token;
            while (blameProgress.TryDequeue(out _)) { }
            blameStatus = "Подготовка исследования…";
            blameTask = Task.Run(() => BlameRunner.Run(path, id, budget, version, token, text => blameProgress.Enqueue(text)));
        }

        private void UpdateBlame()
        {
            Action action = blameUiAction; blameUiAction = null;
            if (action != null) Safe(action);
            while (blameProgress.TryDequeue(out string progress)) blameStatus = progress;
            if (blameTask == null || !blameTask.IsCompleted) return;
            try
            {
                string id = blameTask.GetAwaiter().GetResult();
                var result = repository.BlameSessions(blameTaskExperiment).FirstOrDefault(row => Value(row, "id") == id);
                if (result == null) blameStatus = "Исследование завершилось, но запись результата не найдена.";
                else
                {
                    string status = Value(result, "status"), reason = Value(result, "reason");
                    blameStatus = "Исследование: " + status + ". Причина: " + reason + ".";
                }
                if (blameExperiment == blameTaskExperiment) { blameSessions = repository.BlameSessions(blameExperiment); blameSession = id; RefreshBlameDetail(); }
            }
            catch (OperationCanceledException) { blameStatus = "Исследование остановлено."; Safe(RefreshBlameHistory); }
            catch (Exception error) { blameStatus = "Исследование завершилось с ошибкой: " + error.Message; Safe(RefreshBlameHistory); }
            blameTask = null; blameTaskExperiment = null; blameCancellation?.Dispose(); blameCancellation = null;
            Safe(Refresh);
        }

        private void StopBlameAndWait()
        {
            if (blameTask == null) return;
            blameCancellation?.Cancel();
            try { blameTask.GetAwaiter().GetResult(); }
            catch (OperationCanceledException) { }
            catch (Exception error) { Debug.LogWarning("Исследование завершилось с ошибкой: " + error.Message); }
            blameTask = null; blameCancellation?.Dispose(); blameCancellation = null;
        }

        private void RefreshBlameHistory()
        {
            if (repository == null || blameExperiment == null) return;
            blameSessions = repository.BlameSessions(blameExperiment);
            if (!blameSessions.Any(row => Value(row, "id") == blameSession)) blameSession = blameSessions.Count == 0 ? null : Value(blameSessions[0], "id");
            RefreshBlameDetail();
        }

        private void RefreshBlameDetail()
        {
            blamePapers = blameSession == null ? new List<Dictionary<string, object>>() : repository.BlamePapers(blameSession);
            blameIdeas = blameSession == null ? new List<Dictionary<string, object>>() : repository.BlameIdeas(blameSession);
            if (!blameIdeas.Any(row => Value(row, "id") == blameIdea)) blameIdea = blameIdeas.Count == 0 ? null : Value(blameIdeas[0], "id");
            blameTrials = blameIdea == null ? new List<Dictionary<string, object>>() : repository.BlameTrials(blameIdea);
        }

        private void DrawBlame()
        {
            if (blameExperiment == null && selectedExperiment != null && experiments.Any(row => Value(row, "id") == selectedExperiment))
                Safe(() => SelectBlameExperiment(selectedExperiment));
            GUILayout.BeginHorizontal(GUILayout.ExpandHeight(true));
            GUILayout.BeginVertical(GUILayout.Width(Mathf.Clamp((uiWidth - 300) * 0.38f, 300, 390)), GUILayout.ExpandHeight(true));
            if (blameExperiment != null && blameBudget != null)
            {
                GUILayout.Space(8);
                GUI.enabled = !OperationBusy;
                if (Button("Сохранить настройки")) blameUiAction = SaveBlameBudget;
                if (Button("Запустить исследование")) blameUiAction = StartBlame;
                GUI.enabled = true;
                if (BlameBusy && Button("Остановить исследование")) blameUiAction = () => { blameCancellation?.Cancel(); blameStatus = "Остановка запрошена. Ожидаем завершения…"; };
                if (Busy) GUILayout.Label("Сначала остановите обучение.", mutedStyle);
            }
            blameControlsScroll = GUILayout.BeginScrollView(blameControlsScroll);
            GUILayout.Label("Эксперимент", headingStyle);
            if (experiments.Count == 0) GUILayout.Label("Сначала создайте эксперимент во вкладке «Новый эксперимент».", textStyle);
            foreach (var row in experiments)
            {
                string id = Value(row, "id");
                GUI.backgroundColor = blameExperiment == id ? accent : Color.white;
                string fullName = Value(row, "name") + " · " + Short(id), label = fullName;
                float width = Mathf.Clamp((uiWidth - 300) * 0.38f, 300, 390) - 24;
                while (label.Length > 1 && buttonStyle.CalcSize(new GUIContent(label)).x > width)
                    label = label.Substring(0, label.Length - 1);
                if (label != fullName) label = label.Substring(0, Math.Max(0, label.Length - 1)) + "…";
                if (GUILayout.Button(new GUIContent(label, fullName), buttonStyle, GUILayout.Width(width)))
                    blameUiAction = () => SelectBlameExperiment(id);
            }
            GUI.backgroundColor = Color.white;
            if (blameExperiment != null && blameBudget != null)
            {
                GUILayout.Space(10); GUILayout.Label("Бюджет исследования", headingStyle);
                GUILayout.Label("Настройки относятся к выбранному эксперименту и сохраняются в SQLite.", mutedStyle);
                foreach (var field in BlameFields())
                {
                    var setting = field.GetCustomAttribute<SettingAttribute>();
                    GUILayout.Label(new GUIContent(setting.Label, setting.Help), textStyle);
                    blameInputs[field.Name] = GUILayout.TextField(blameInputs[field.Name], fieldStyle);
                    if (!string.IsNullOrEmpty(setting.Help)) GUILayout.Label(setting.Help, mutedStyle);
                }
            }
            GUILayout.EndScrollView(); GUILayout.EndVertical(); GUILayout.Space(14);
            GUILayout.BeginVertical(GUILayout.ExpandWidth(true), GUILayout.ExpandHeight(true));
            GUILayout.BeginHorizontal(); GUILayout.Label("История исследований", headingStyle); GUILayout.FlexibleSpace();
            if (Button("Обновить", GUILayout.Width(120))) blameUiAction = RefreshBlameHistory;
            GUILayout.EndHorizontal();
            if (!string.IsNullOrEmpty(blameStatus)) GUILayout.Label(blameStatus, textStyle);
            blameHistoryScroll = GUILayout.BeginScrollView(blameHistoryScroll);
            DrawBlameHistory();
            GUILayout.EndScrollView(); GUILayout.EndVertical(); GUILayout.EndHorizontal();
        }

        private void DrawBlameHistory()
        {
            if (blameExperiment == null) { GUILayout.Label("Выберите эксперимент слева.", textStyle); return; }
            if (blameSessions.Count == 0) { GUILayout.Label("Здесь появятся сохранённые исследования.", mutedStyle); return; }
            foreach (var row in blameSessions)
            {
                string id = Value(row, "id");
                GUI.backgroundColor = id == blameSession ? accent : Color.white;
                if (Button(Value(row, "started_utc") + " · " + Value(row, "status") + " · " + Short(id)))
                    blameUiAction = () => { blameSession = id; blameIdea = null; blameShowPapers = false; RefreshBlameDetail(); };
            }
            GUI.backgroundColor = Color.white;
            var selected = blameSessions.FirstOrDefault(row => Value(row, "id") == blameSession);
            if (selected == null) return;
            GUILayout.Space(8); GUILayout.BeginVertical(cardStyle);
            GUILayout.Label("Исследование " + Short(blameSession), headingStyle);
            BlameDetail("Статус", Value(selected, "status")); BlameDetail("Причина остановки", Value(selected, "reason"));
            BlameDetail("Расход", "Вызовы агента: " + Value(selected, "agent_calls") + " · поисковые запросы: " + Value(selected, "paper_queries") + " · время, мс: " + Value(selected, "elapsed_ms"));
            BlameDetail("Поиск публикаций", "Найдено: " + Value(selected, "papers_found") + " · " + Value(selected, "paper_note"));
            BlameDetail("Версия кода", Value(selected, "code_version"));
            BlameDetail("Бюджет", FormatBlameBudget(Value(selected, "budget_json")));
            GUILayout.EndVertical();
            if (blamePapers.Count > 0)
            {
                if (Button(blameShowPapers ? "Скрыть публикации" : "Показать публикации (" + blamePapers.Count + ")"))
                    blameUiAction = () => blameShowPapers = !blameShowPapers;
                if (blameShowPapers) foreach (var paper in blamePapers)
                {
                    GUILayout.BeginVertical(cardStyle);
                    BlameDetail("Происхождение", Value(paper, "origin") == "Каталог" ? "Встроенный каталог" : "Найденная публикация");
                    BlameDetail("Статья", Value(paper, "title"));
                    BlameDetail("Издание и год", Value(paper, "venue") + " · " + Value(paper, "year"));
                    BlameDetail("Ссылка", Value(paper, "url"));
                    BlameDetail("Аннотация", Value(paper, "abstract_text"));
                    GUILayout.EndVertical();
                }
            }
            if (blameIdeas.Count == 0) { GUILayout.Label("Гипотез в этом исследовании пока нет.", mutedStyle); return; }
            GUILayout.Label("Гипотезы", headingStyle);
            foreach (var row in blameIdeas)
            {
                string id = Value(row, "id"); GUI.backgroundColor = id == blameIdea ? accent : Color.white;
                if (Button("Гипотеза " + Value(row, "ordinal") + " · " + Value(row, "status")))
                    blameUiAction = () => { blameIdea = id; RefreshBlameDetail(); };
            }
            GUI.backgroundColor = Color.white;
            var idea = blameIdeas.FirstOrDefault(row => Value(row, "id") == blameIdea);
            if (idea == null) return;
            GUILayout.Space(8); GUILayout.BeginVertical(cardStyle);
            BlameDetail("Источник", Value(idea, "source")); BlameDetail("Статья", Value(idea, "article"));
            BlameDetail("Ссылка", Value(idea, "url")); BlameDetail("Гипотеза", Value(idea, "hypothesis"));
            BlameDetail("Программа", Value(idea, "program")); BlameDetail("Версия промпта", Value(idea, "prompt_version"));
            BlameDetail("Статус", Value(idea, "status")); BlameDetail("Причина остановки", Value(idea, "reason"));
            BlameDetail("Итог сравнения", "Разница качества: " + Value(idea, "quality_diff") + " · отношение времени обучения: " + Value(idea, "time_ratio") + " · отношение обновлений: " + Value(idea, "update_ratio"));
            GUILayout.Label("Отношение времени меньше 1 означает, что кандидат обучался быстрее.", mutedStyle);
            GUILayout.EndVertical();
            GUILayout.Label("Сравнение стратегий по seed и арене", headingStyle);
            if (blameTrials.Count == 0) GUILayout.Label("Результатов сравнений пока нет.", mutedStyle);
            foreach (var group in blameTrials.GroupBy(row => Value(row, "seed") + " / " + Value(row, "map_seed") + " / " + Value(row, "map_name")))
            {
                var first = group.First(); GUILayout.BeginVertical(cardStyle);
                GUILayout.Label("Seed " + Value(first, "seed") + " · " + Value(first, "map_name") + " · стен: " + Value(first, "wall_count"), textStyle);
                GUILayout.Label("Seed арены: " + Value(first, "map_seed"), mutedStyle);
                GUILayout.Label("Арена обучения: " + Value(first, "train_map") + " · seed арены обучения: " + Value(first, "train_seed"), mutedStyle);
                foreach (var trial in group)
                {
                    string arm = Value(trial, "arm") == "baseline" ? "Базовая" : "Кандидат";
                    GUILayout.Label(arm + " · " + Value(trial, "status") + " · шаги " + Value(trial, "steps") + " · обновления " + Value(trial, "updates"), textStyle);
                    GUILayout.Label("Захваты: " + Value(trial, "mean_score") + " · награда: " + Value(trial, "mean_return") + " · доля успеха: " + Value(trial, "success_rate") + " · оценок: " + Value(trial, "eval_count"), mutedStyle);
                    GUILayout.Label("Время всего, мс: " + Value(trial, "elapsed_ms") + " · обучение, мс: " + Value(trial, "train_ms") + " · причина: " + Value(trial, "reason") + " · запуск: " + Short(Value(trial, "run_id")), mutedStyle);
                    GUILayout.Label("Расчётная память модели, байт: " + Value(trial, "predicted_bytes") + " · оценка карты, мс: " + Value(trial, "eval_ms"), mutedStyle);
                    if (Value(trial, "arm") == "candidate" && Value(trial, "run_id") != "—" && Value(trial, "checkpoint_id") != "—" && Button("Смотреть модель кандидата"))
                    {
                        string runId = Value(trial, "run_id"), checkpointId = Value(trial, "checkpoint_id");
                        blameUiAction = () => OpenBlameCandidate(runId, checkpointId);
                    }
                }
                GUILayout.EndVertical();
            }
        }

        private void OpenBlameCandidate(string runId, string checkpointId)
        {
            string experimentId = repository.RunExperiment(runId);
            var run = repository.Runs(experimentId).FirstOrDefault(row => Value(row, "id") == runId);
            if (run == null) throw new InvalidOperationException("Запуск модели не найден в базе.");
            Refresh();
            OpenPlayback(run, checkpointId);
        }

#if DEVELOPMENT_BUILD || UNITY_EDITOR
        internal void SmokeBlameOpen(string experiment)
        {
            ClosePlayback(); Refresh(); page = BlamePage; SelectBlameExperiment(experiment);
        }
        internal void SmokeBlameStart()
        {
            blameInputs["SeedCount"] = "1"; blameInputs["StepsPerArm"] = "32";
            blameInputs["EvalEpisodes"] = "1"; blameInputs["EvalHorizon"] = "8";
            blameInputs["MaxAgentCalls"] = "0"; blameInputs["MaxPaperQueries"] = "0";
            StartBlame();
        }
        internal bool SmokeBlameBusy => BlameBusy;
        internal int SmokeBlameHistoryCount => blameSessions.Count;
        internal string SmokeBlameStatus => blameStatus;
        internal void SmokeBlameCancel() { blameCancellation?.Cancel(); }
        internal void SmokeBlameSetInput(string name, string value) { blameInputs[name] = value; }
        internal void SmokeBlameSave() { SaveBlameBudget(); }
        internal void SmokeBlameScroll(float controls, float history)
        { blameControlsScroll.y = controls; blameHistoryScroll.y = history; }
        internal string SmokeBlameSession => blameSession;
        internal string SmokeBlameIdea => blameIdea;
        internal void SmokeBlameOpenCandidate(string runId, string checkpointId) => OpenBlameCandidate(runId, checkpointId);
#endif

        private void BlameDetail(string label, string value)
        {
            GUILayout.Label(label, mutedStyle); GUILayout.Label(value, textStyle);
        }

        private static string FormatBlameBudget(string json)
        {
            try
            {
                var budget = BlameBudget.FromJson(json);
                return string.Join(" · ", BlameFields().Select(field =>
                    field.GetCustomAttribute<SettingAttribute>().Label + ": " +
                    Convert.ToString(field.GetValue(budget), CultureInfo.InvariantCulture)));
            }
            catch (Exception) { return "Не удалось прочитать сохранённый бюджет."; }
        }
    }
}
