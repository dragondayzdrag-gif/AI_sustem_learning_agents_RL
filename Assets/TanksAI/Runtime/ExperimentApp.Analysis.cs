using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using TanksAI.Core;
using UnityEngine;

namespace TanksAI.Runtime
{
    public sealed partial class ExperimentApp
    {
        private const string InvalidAnalysisStep = "Введите целый номер шага от 0 и нажмите «Показать» или Enter.";
        private static readonly AnalysisMetric[] EpisodeMetrics = { AnalysisMetric.MeanScore, AnalysisMetric.MeanReturn, AnalysisMetric.SuccessRate, AnalysisMetric.MeanLength, AnalysisMetric.EpisodeCount };
        private static readonly AnalysisMetric[] DiagnosticMetrics = { AnalysisMetric.Loss, AnalysisMetric.TdError, AnalysisMetric.Epsilon, AnalysisMetric.ReplayCount, AnalysisMetric.Updates, AnalysisMetric.StepsPerSecond };
        private static readonly string[] EpisodeLabels = { "Захваты", "Награда", "Успех", "Длина эпизода", "Эпизоды" };
        private static readonly string[] DiagnosticLabels = { "Ошибка (loss)", "TD-ошибка", "Epsilon", "Replay", "Обновления", "Шаги/с" };
        private static readonly string[] PhaseLabels = { "Оценка", "Обучение", "Диагностика" };
        private static readonly Color[] SeriesColors = {
            new Color32(75, 219, 176, 255), new Color32(255, 177, 98, 255), new Color32(108, 175, 255, 255),
            new Color32(245, 132, 172, 255), new Color32(212, 207, 101, 255), new Color32(185, 150, 255, 255),
            new Color32(103, 215, 234, 255), new Color32(245, 145, 113, 255)
        };
        private static readonly Color AnalysisRule = new Color32(56, 76, 86, 255);
        private static readonly Color AnalysisActive = new Color32(33, 75, 68, 255);
        internal static readonly CultureInfo AnalysisCulture = CultureInfo.GetCultureInfo("ru-RU");

        private readonly AnalysisChart analysisChart = new AnalysisChart();
        private readonly HashSet<string> analysisSelection = new HashSet<string>();
        private readonly Dictionary<string, Color> analysisColors = new Dictionary<string, Color>();
        private readonly Dictionary<string, AnalysisSeries> analysisCurves = new Dictionary<string, AnalysisSeries>();
        private readonly Dictionary<string, AnalysisRun> analysisVersions = new Dictionary<string, AnalysisRun>();
        private readonly List<AnalysisRun> analysisSelected = new List<AnalysisRun>();
        private readonly List<AnalysisGroup> analysisGroups = new List<AnalysisGroup>();
        private IReadOnlyList<AnalysisRun> analysisRuns = Array.Empty<AnalysisRun>();
        private string analysisSearch = "", analysisConditions = "";
        private IReadOnlyDictionary<string, AnalysisPoint> analysisAtPoints;
        private long? analysisStep;
        private string analysisStepText = "";
        private int analysisPhase, analysisRevision;
        private AnalysisMetric analysisMetric = AnalysisMetric.MeanScore;
        private bool analysisPicker, analysisOpened;
        private Vector2 analysisListScroll, analysisTableScroll;
        private GUIStyle analysisText, analysisSmall, analysisStrong, analysisRight, analysisRightSmall, analysisButton, analysisTab, analysisStepField;

        private sealed class AnalysisGroup
        {
            internal AnalysisRun[] All, Visible;
        }
        private string AnalysisPhaseKey => analysisPhase == 0 ? "eval" : "train";
        private void Navigate(int target)
        {
            if (target == 3) { OpenAnalysis(); return; }
            page = target;
            editorScroll = runScroll = storageScroll = Vector2.zero;
        }
        private void ResetAnalysis()
        {
            analysisOpened = analysisPicker = false;
            analysisPhase = 0; analysisMetric = AnalysisMetric.MeanScore; analysisSearch = "";
            analysisStep = null; analysisAtPoints = null; analysisStepText = "";
            analysisListScroll = analysisTableScroll = Vector2.zero;
            analysisSelection.Clear(); analysisColors.Clear(); analysisCurves.Clear(); analysisVersions.Clear();
            analysisGroups.Clear(); analysisSelected.Clear(); analysisRuns = Array.Empty<AnalysisRun>();
            analysisRevision++;
        }
        private void OpenAnalysis(string requested = null)
        {
            bool firstVisit = !analysisOpened;
            page = 3; analysisOpened = true;
            if (message == DatabaseOpenedMessage) message = "";
            ReadAnalysisCatalog();
            string initial = requested ?? (firstVisit ? selectedRun : null);
            if (initial != null && analysisRuns.Any(r => r.RunId == initial))
            {
                ChangeAnalysisSelection(new[] { initial }, true);
                analysisPicker = false;
            }
            else if (firstVisit) analysisPicker = analysisSelection.Count == 0;
            if (!analysisPicker) LoadAnalysisCurves();
        }
        private void RefreshAnalysis(bool force = false)
        {
            ReadAnalysisCatalog();
            if (force) analysisVersions.Clear();
            if (!analysisPicker) LoadAnalysisCurves();
        }
        private void ReadAnalysisCatalog()
        {
            analysisRuns = repository.AnalysisRuns();
            if (analysisSelection.Count > 0)
            {
                var available = new HashSet<string>(analysisRuns.Select(r => r.RunId));
                foreach (string id in analysisSelection.Where(id => !available.Contains(id)).ToArray())
                {
                    analysisSelection.Remove(id); analysisCurves.Remove(id); analysisVersions.Remove(id); analysisRevision++;
                }
            }
            BuildAnalysisGroups(); UpdateAnalysisRows();
        }
        private void BuildAnalysisGroups()
        {
            string term = analysisSearch.Trim();
            analysisGroups.Clear();
            foreach (var group in analysisRuns.GroupBy(r => r.ExperimentId))
            {
                var all = group.ToArray();
                var visible = all;
                if (term.Length > 0 && !ContainsText(all[0].ExperimentName, term) && !ContainsText(group.Key, term))
                    visible = all.Where(r => ContainsText(r.RunId, term) || ContainsText("seed " + r.Seed, term) || ContainsText(StatusName(r.Status), term)).ToArray();
                if (visible.Length > 0) analysisGroups.Add(new AnalysisGroup { All = all, Visible = visible });
            }
        }
        private static bool ContainsText(string source, string term) => source.IndexOf(term, StringComparison.OrdinalIgnoreCase) >= 0;
        private static string StatusName(string status)
        {
            switch (status)
            {
                case "starting": return "Подготовка";
                case "checkpoint": return "Сохранение";
                case "evaluating": return "Оценка";
                case "running": return "Идёт обучение";
                case "completed": return "Завершён";
                case "stopped": return "Остановлен";
                case "paused": return "На паузе";
                case "interrupted": return "Прерван";
                case "failed": return "С ошибкой";
                default: return status;
            }
        }
        private void UpdateAnalysisRows()
        {
            analysisSelected.Clear(); analysisSelected.AddRange(analysisRuns.Where(r => analysisSelection.Contains(r.RunId)));
            UpdateAnalysisConditions();
        }
        private void UpdateAnalysisConditions()
        {
            var conditions = new HashSet<(int?, int?, int?)>();
            var sampleSizes = new HashSet<long>();
            bool unknown = false;
            foreach (var r in analysisSelected)
            {
                conditions.Add((r.EpisodeSteps, r.EvaluationSeed, r.ConfiguredEvaluationEpisodes));
                long? episodes = r.EvaluationEpisodes;
                if (analysisStep.HasValue) episodes = analysisAtPoints != null && analysisAtPoints.TryGetValue(r.RunId, out var point) ? point.Episodes : null;
                if (episodes.HasValue) sampleSizes.Add(episodes.Value);
                unknown |= !r.EpisodeSteps.HasValue || !r.EvaluationSeed.HasValue || !r.ConfiguredEvaluationEpisodes.HasValue;
            }
            analysisConditions = conditions.Count > 1 ? "Условия оценки различаются. Лимит, seed и число эпизодов указаны в выборе запусков." :
                unknown ? "Часть условий оценки неизвестна. Подробности в выборе запусков." :
                sampleSizes.Count > 1 ? "Оценки в таблице охватывают разное число эпизодов. Размер каждой выборки указан в столбце «Эпизоды»." : "";
        }
        private void ChangeAnalysisSelection(IEnumerable<string> ids, bool add)
        {
            foreach (string id in ids)
            {
                if (add)
                {
                    if (analysisSelection.Add(id) && !analysisColors.ContainsKey(id))
                    {
                        int index = analysisColors.Count;
                        analysisColors[id] = index < SeriesColors.Length ? SeriesColors[index] : Color.HSVToRGB((index * 0.618034f) % 1f, 0.52f, 0.97f);
                    }
                }
                else { analysisSelection.Remove(id); analysisCurves.Remove(id); analysisVersions.Remove(id); }
            }
            UpdateAnalysisRows(); analysisRevision++;
        }
        private void SetAnalysisPicker(bool open)
        {
            analysisPicker = open;
            if (!open) LoadAnalysisCurves();
        }
        private void SetAnalysisMetric(int phase, AnalysisMetric metric)
        {
            if (phase == analysisPhase && metric == analysisMetric) return;
            analysisPhase = phase; analysisMetric = metric;
            analysisCurves.Clear(); analysisVersions.Clear(); analysisAtPoints = null; analysisRevision++;
            if (!analysisPicker) LoadAnalysisCurves();
        }
        private void LoadAnalysisCurves()
        {
            var changed = new List<string>();
            foreach (var r in analysisSelected)
            {
                if (!analysisVersions.TryGetValue(r.RunId, out var old) || old.Steps != r.Steps || old.Status != r.Status ||
                    old.EvaluationStep != r.EvaluationStep || old.EvaluationEpisodes != r.EvaluationEpisodes ||
                    r.Status == "running" || r.Status == "paused") changed.Add(r.RunId);
            }
            if (changed.Count == 0) return;
            var updated = repository.AnalysisCurves(changed, AnalysisPhaseKey, analysisMetric);
            if (analysisStep.HasValue) analysisAtPoints = ReadAnalysisAtStep(analysisStep.Value);
            foreach (var s in updated) analysisCurves[s.RunId] = s;
            var loaded = new HashSet<string>(changed);
            foreach (var r in analysisSelected) if (loaded.Contains(r.RunId)) analysisVersions[r.RunId] = r;
            if (analysisStep.HasValue) UpdateAnalysisConditions();
            analysisRevision++;
        }
        private IReadOnlyDictionary<string, AnalysisPoint> ReadAnalysisAtStep(long step)
        {
            return analysisSelection.Count == 0 ? null : repository.AnalysisAtStep(analysisSelection, AnalysisPhaseKey, analysisMetric, step);
        }
        private void SetAnalysisStep(long? step)
        {
            if (step < 0) throw new ArgumentOutOfRangeException(nameof(step));
            if (step != analysisStep)
            {
                analysisAtPoints = step.HasValue ? ReadAnalysisAtStep(step.Value) : null;
                analysisStep = step;
                UpdateAnalysisConditions(); analysisRevision++;
            }
            analysisStepText = step?.ToString(CultureInfo.InvariantCulture) ?? "";
            if (message == InvalidAnalysisStep) message = "";
        }
        private void ExportAnalysisCsv(string runId = null)
        {
            string name = runId == null ? "analysis-" + AnalysisPhaseKey : "episodes";
            if (Guid.TryParseExact(runId, "N", out var id)) name += "-" + Short(id.ToString("N"));
            string file = name + "-" + DateTime.Now.ToString("yyyyMMdd-HHmmss-fffffff", CultureInfo.InvariantCulture) + ".csv";
            string path = Path.Combine(Path.GetDirectoryName(repository.Path), file);
            if (runId == null) repository.ExportAnalysis(analysisSelected.Select(r => r.RunId), AnalysisPhaseKey, path);
            else repository.ExportEpisodes(runId, path);
            message = "Сохранено: " + path;
        }
        private void AnalysisStyles()
        {
            if (analysisText != null) return;
            analysisText = AnalysisLabel(textStyle, TextAnchor.MiddleLeft);
            analysisStrong = AnalysisLabel(headingStyle, TextAnchor.MiddleLeft);
            analysisSmall = AnalysisLabel(mutedStyle, TextAnchor.MiddleLeft);
            analysisSmall.normal.textColor = new Color32(161, 183, 195, 255);
            analysisRight = new GUIStyle(analysisText) { alignment = TextAnchor.MiddleRight };
            analysisRightSmall = new GUIStyle(analysisSmall) { alignment = TextAnchor.MiddleRight };
            analysisButton = new GUIStyle(buttonStyle) { padding = new RectOffset(6, 6, 2, 2), clipping = TextClipping.Clip };
            analysisTab = AnalysisLabel(analysisText, TextAnchor.MiddleCenter);
            analysisStepField = new GUIStyle(fieldStyle) { padding = new RectOffset(6, 6, 1, 1), alignment = TextAnchor.MiddleLeft };
        }
        private static GUIStyle AnalysisLabel(GUIStyle source, TextAnchor align) => new GUIStyle(source)
        { alignment = align, wordWrap = false, richText = false, clipping = TextClipping.Clip, padding = new RectOffset(0, 0, 0, 0) };
        private bool AnalysisButton(Rect r, string label, string hint = null) => GUI.Button(r, new GUIContent(label, hint), analysisButton);
        private string AnalysisInput(Rect box, string control, string value, GUIStyle style, int maxLength)
        {
            Paint(box, GUI.GetNameOfFocusedControl() == control ? accent : AnalysisRule);
            GUI.SetNextControlName(control);
            return GUI.TextField(new Rect(box.x + 1, box.y + 1, box.width - 2, box.height - 2), value, maxLength, style);
        }
        private bool AnalysisTab(Rect r, string label, bool current)
        {
            if (current) Paint(r, AnalysisActive);
            else if (r.Contains(Event.current.mousePosition)) Paint(r, panel);
            if (current) Paint(new Rect(r.x, r.yMax - 2, r.width, 2), accent);
            return GUI.Button(r, label, analysisTab);
        }
        private void Analysis()
        {
            AnalysisStyles();
            float width = uiWidth - 278, height = uiHeight - 142;
            if (analysisPicker) DrawAnalysisPicker(width, height);
            else DrawComparison(width, height);
        }
        private void DrawComparison(float width, float height)
        {
            for (int i = 0; i < PhaseLabels.Length; i++)
            {
                if (!AnalysisTab(new Rect(i * 99, 0, 98, 34), PhaseLabels[i], analysisPhase == i) || i == analysisPhase) continue;
                var nextMetric = i == 2 ? DiagnosticMetrics[0] : analysisPhase == 2 ? EpisodeMetrics[0] : analysisMetric;
                int phase = i;
                Safe(() => SetAnalysisMetric(phase, nextMetric));
            }
            if (AnalysisButton(new Rect(width - 326, 0, 164, 34), "Выбор запусков (" + analysisSelection.Count + ")"))
                SetAnalysisPicker(true);
            GUI.enabled = analysisSelection.Count > 0;
            if (AnalysisButton(new Rect(width - 156, 0, 156, 34), "CSV сравнения", "Все измерения выбранных запусков для текущей фазы")) Safe(() => ExportAnalysisCsv());
            GUI.enabled = true;
            var metrics = analysisPhase == 2 ? DiagnosticMetrics : EpisodeMetrics;
            var labels = analysisPhase == 2 ? DiagnosticLabels : EpisodeLabels;
            float tabWidth = Math.Min(144, width / metrics.Length);
            for (int i = 0; i < metrics.Length; i++)
            {
                AnalysisMetric metric = metrics[i];
                if (AnalysisTab(new Rect(i * tabWidth, 43, tabWidth - 3, 29), labels[i], metric == analysisMetric)) Safe(() => SetAnalysisMetric(analysisPhase, metric));
            }
            float chartHeight = Mathf.Clamp((height - 85) * 0.46f, 206, 410);
            var chart = new Rect(0, 84, width, chartHeight);
            if (analysisChart.TryPickStep(out long picked))
            {
                GUI.FocusControl(null);
                Safe(() => SetAnalysisStep(picked));
            }
            analysisChart.Draw(chart, analysisRevision, analysisMetric, analysisStep, analysisSelected, analysisCurves, analysisColors,
                ChartTitle(), analysisStrong, analysisSmall, analysisRightSmall);
            float tableTop = chart.yMax + 10;
            if (analysisPhase == 0 && analysisConditions.Length > 0)
            {
                GUI.Label(new Rect(0, tableTop, width, 21), analysisConditions, analysisSmall);
                tableTop += 24;
            }
            DrawAnalysisTable(new Rect(0, tableTop, width, height - tableTop));
        }
        private string ChartTitle()
        {
            switch (analysisMetric)
            {
                case AnalysisMetric.MeanScore: return "Среднее число захватов";
                case AnalysisMetric.MeanReturn: return "Средняя награда за эпизод";
                case AnalysisMetric.SuccessRate: return "Доля успешных эпизодов, %";
                case AnalysisMetric.EpisodeCount: return "Число эпизодов на шаге";
                case AnalysisMetric.MeanLength: return "Средняя длина эпизода, шаги";
                case AnalysisMetric.Loss: return "Ошибка обучения (loss)";
                case AnalysisMetric.TdError: return "Ошибка временной разности (TD)";
                case AnalysisMetric.Epsilon: return "Вероятность случайного действия";
                case AnalysisMetric.ReplayCount: return "Переходы в буфере replay";
                case AnalysisMetric.Updates: return "Обновления нейросети";
                default: return "Скорость обучения, шаги/с";
            }
        }
        private void DrawAnalysisTable(Rect area)
        {
            DrawStepSelector(area);
            const float header = 52, rowHeight = 34;
            float scrollHeight = Math.Max(40, area.height - header);
            float contentHeight = analysisSelected.Count * rowHeight;
            float w = area.width - (contentHeight > scrollHeight ? 18 : 0);
            DrawAnalysisCells(new Rect(0, area.y + 26, w, 24), null, null);
            string remove = null;
            analysisTableScroll = GUI.BeginScrollView(new Rect(0, area.y + header, area.width, scrollHeight), analysisTableScroll, new Rect(0, 0, w, contentHeight));
            int first = Math.Max(0, (int)(analysisTableScroll.y / rowHeight));
            for (int i = first; i < analysisSelected.Count && i * rowHeight < analysisTableScroll.y + scrollHeight; i++)
            {
                var run = analysisSelected[i];
                var row = new Rect(0, i * rowHeight, w, rowHeight - 1);
                if (i % 2 == 0) Paint(row, panel);
                analysisCurves.TryGetValue(run.RunId, out var series);
                DrawAnalysisCells(row, run, series);
                if (AnalysisButton(new Rect(w - 34, row.y + 3, 30, 26), "×", "Убрать запуск из сравнения")) remove = run.RunId;
            }
            GUI.EndScrollView();
            if (remove != null) ChangeAnalysisSelection(new[] { remove }, false);
        }
        private void DrawAnalysisCells(Rect row, AnalysisRun run, AnalysisSeries series)
        {
            float left = row.width - 435;
            float h = row.height;
            var name = new Rect(24, row.y, left - 31, h);
            var value = new Rect(left, row.y, 108, h);
            var step = new Rect(left + 113, row.y, 105, h);
            var n = new Rect(left + 225, row.y, 72, h);
            var progress = new Rect(left + 302, row.y, 87, h);
            if (run == null)
            {
                GUI.Label(name, "Эксперимент / запуск", analysisSmall); GUI.Label(value, "Значение", analysisRightSmall);
                GUI.Label(step, "Шаг точки", analysisRightSmall); GUI.Label(n, "Эпизоды", analysisRightSmall);
                GUI.Label(progress, "Шаг запуска", analysisRightSmall);
                return;
            }
            AnalysisPoint p = default;
            bool hasPoint;
            if (analysisStep.HasValue) hasPoint = analysisAtPoints != null && analysisAtPoints.TryGetValue(run.RunId, out p);
            else
            {
                hasPoint = series != null && series.Points.Count > 0;
                if (hasPoint) p = series.Points[series.Points.Count - 1];
            }
            Paint(new Rect(6, row.center.y - 3, 12, 6), analysisColors[run.RunId]);
            string label = RunLabel(run);
            GUI.Label(new Rect(name.x, row.y + 1, name.width, 17), new GUIContent(run.ExperimentName, label + " · " + run.RunId), analysisText);
            GUI.Label(new Rect(name.x, row.y + 17, name.width, 15), new GUIContent("seed " + run.Seed + "  ·  " + Short(run.RunId), run.RunId), analysisSmall);
            GUI.Label(value, hasPoint ? FormatValue(p.Value, analysisMetric) : "Нет данных", hasPoint ? analysisRight : analysisRightSmall);
            GUI.Label(step, hasPoint ? StepText(p.Step) : "—", analysisRight);
            GUI.Label(n, hasPoint && p.Episodes.HasValue ? StepText(p.Episodes.Value) : "—", analysisRight);
            GUI.Label(progress, StepText(run.Steps), analysisRight);
        }
        private void DrawStepSelector(Rect area)
        {
            string heading = analysisStep.HasValue ? "К шагу " + StepText(analysisStep.Value) : "Последние измерения";
            float left = area.width - 350;
            GUI.Label(new Rect(0, area.y, left - 8, 24), new GUIContent(heading, "В каждой строке показаны значение и фактический шаг измерения"), analysisStrong);
            GUI.Label(new Rect(left, area.y, 38, 24), "Шаг", analysisSmall);
            const string field = "analysis-step";
            var e = Event.current;
            bool enter = GUI.GetNameOfFocusedControl() == field && e.type == EventType.KeyDown && (e.keyCode == KeyCode.Return || e.keyCode == KeyCode.KeypadEnter);
            if (enter) e.Use();
            analysisStepText = AnalysisInput(new Rect(left + 36, area.y, 100, 25), field, analysisStepText, analysisStepField, 30);
            GUI.enabled = !string.IsNullOrWhiteSpace(analysisStepText);
            bool apply = AnalysisButton(new Rect(left + 143, area.y, 92, 25), "Показать", "Последнее измерение каждого запуска на указанном шаге или раньше");
            GUI.enabled = true;
            if (enter || apply)
            {
                string digits = analysisStepText.Trim().Replace(" ", "").Replace("\u00A0", "").Replace("\u202F", "");
                if (long.TryParse(digits, NumberStyles.None, CultureInfo.InvariantCulture, out long step)) Safe(() => SetAnalysisStep(step));
                else message = InvalidAnalysisStep;
            }
            GUI.enabled = analysisStep.HasValue;
            if (AnalysisButton(new Rect(left + 241, area.y, 109, 25), "К последним", "Показать последнее измерение каждого запуска")) SetAnalysisStep(null);
            GUI.enabled = true;
        }
        internal static string FormatValue(double value, AnalysisMetric metric)
        {
            if (metric == AnalysisMetric.SuccessRate) return (100 * value).ToString("0.##", AnalysisCulture) + " %";
            return ChartNumber(value);
        }
        internal static string ChartNumber(double value)
        {
            double abs = Math.Abs(value);
            if (abs > 0 && (abs < 0.001 || abs >= 100000000)) return value.ToString("0.##E+0", AnalysisCulture);
            if (abs > 0 && abs < 1) return value.ToString("0.#####", AnalysisCulture);
            return value.ToString("#,0.###", AnalysisCulture);
        }
        private static string StepText(long value) => value.ToString("N0", AnalysisCulture);
        private static string RunLabel(AnalysisRun r) => r.ExperimentName + "  ·  seed " + r.Seed + "  ·  " + Short(r.RunId);
        private void DrawAnalysisPicker(float width, float height)
        {
            GUI.Label(new Rect(0, 0, width - 345, 34), "Выбор запусков", analysisStrong);
            GUI.enabled = analysisSelection.Count > 0;
            if (AnalysisButton(new Rect(width - 307, 0, 116, 34), "Снять все")) ChangeAnalysisSelection(analysisSelection.ToArray(), false);
            GUI.enabled = true;
            if (AnalysisButton(new Rect(width - 185, 0, 185, 34), "К графику (" + analysisSelection.Count + ")")) Safe(() => SetAnalysisPicker(false));
            var searchRect = new Rect(0, 46, width - 130, 32);
            bool focusSearch = GUI.GetNameOfFocusedControl() == "analysis-search";
            string query = AnalysisInput(searchRect, "analysis-search", analysisSearch, fieldStyle, -1);
            if (query.Length == 0 && !focusSearch)
                GUI.Label(new Rect(9, 46, searchRect.width - 18, 32), "Поиск по эксперименту, seed, ID или статусу", analysisSmall);
            if (AnalysisButton(new Rect(width - 122, 46, 122, 32), "Обновить")) Safe(() => RefreshAnalysis(true));
            if (query != analysisSearch) { analysisSearch = query; analysisListScroll = Vector2.zero; BuildAnalysisGroups(); }
            const float top = 90, groupHeader = 57, runHeight = 37, gap = 12;
            float viewport = height - top;
            float total = 0;
            foreach (var group in analysisGroups) total += groupHeader + runHeight * group.Visible.Length + gap;
            if (analysisGroups.Count == 0)
            {
                GUI.Label(new Rect(0, top + 12, width, 26), analysisRuns.Count == 0 ? "В этой базе ещё нет запусков." : "По вашему запросу запуски не найдены.", analysisText);
                return;
            }
            float w = width - (total > viewport ? 18 : 0);
            analysisListScroll = GUI.BeginScrollView(new Rect(0, top, width, viewport), analysisListScroll, new Rect(0, 0, w, total));
            float y = 0, visibleEnd = analysisListScroll.y + viewport;
            foreach (var group in analysisGroups)
            {
                if (y > visibleEnd) break;
                float groupEnd = y + groupHeader + group.Visible.Length * runHeight;
                if (groupEnd >= analysisListScroll.y)
                {
                    if (y + groupHeader >= analysisListScroll.y) DrawGroupHeader(group, new Rect(0, y, w, groupHeader));
                    int first = Math.Max(0, (int)((analysisListScroll.y - y - groupHeader) / runHeight));
                    for (int i = first; i < group.Visible.Length; i++)
                    {
                        float rowY = y + groupHeader + i * runHeight;
                        if (rowY > visibleEnd) break;
                        DrawPickerRun(new Rect(0, rowY, w, runHeight - 1), group.Visible[i]);
                    }
                }
                y = groupEnd + gap;
            }
            GUI.EndScrollView();
        }
        private void DrawGroupHeader(AnalysisGroup group, Rect rect)
        {
            Paint(rect, panel);
            var r = group.All[0];
            int count = group.All.Count(run => analysisSelection.Contains(run.RunId));
            GUI.Label(new Rect(12, rect.y + 2, rect.width - 180, 27), new GUIContent(r.ExperimentName, r.ExperimentName + " · " + r.ExperimentId), analysisStrong);
            string info = $"Оценка · seed {r.EvaluationSeed?.ToString() ?? "—"} · эпизодов {r.ConfiguredEvaluationEpisodes?.ToString() ?? "—"} · лимит {r.EpisodeSteps?.ToString() ?? "—"} шагов";
            GUI.Label(new Rect(12, rect.y + 28, rect.width - 180, 23), info, analysisSmall);
            bool all = count == group.All.Length;
            if (AnalysisButton(new Rect(rect.width - 157, rect.y + 12, 146, 31), (all ? "Снять все (" : "Выбрать все (") + group.All.Length + ")", "Все запуски этого эксперимента"))
                ChangeAnalysisSelection(group.All.Select(run => run.RunId), !all);
        }
        private void DrawPickerRun(Rect row, AnalysisRun r)
        {
            bool selected = analysisSelection.Contains(r.RunId);
            var hit = new Rect(0, row.y, row.width - 131, row.height);
            if (selected || hit.Contains(Event.current.mousePosition)) Paint(hit, selected ? AnalysisActive : panel);
            bool clicked = GUI.Button(hit, GUIContent.none, GUIStyle.none);
            Rect check = new Rect(12, row.center.y - 7, 14, 14);
            Paint(check, selected ? analysisColors[r.RunId] : AnalysisRule);
            if (!selected) Paint(new Rect(check.x + 1, check.y + 1, 12, 12), background);
            GUI.Label(new Rect(37, row.y, 130, row.height), "Seed " + r.Seed, analysisText);
            GUI.Label(new Rect(170, row.y, 100, row.height), new GUIContent(Short(r.RunId), r.RunId), analysisSmall);
            GUI.Label(new Rect(284, row.y, 130, row.height), StatusName(r.Status), analysisSmall);
            GUI.Label(new Rect(422, row.y, hit.width - 436, row.height), StepText(r.Steps) + " шагов", analysisRightSmall);
            if (clicked) ChangeAnalysisSelection(new[] { r.RunId }, !selected);
            if (AnalysisButton(new Rect(row.width - 125, row.y + 3, 121, row.height - 6), "Эпизоды CSV", "Исходные эпизоды этого запуска")) Safe(() => ExportAnalysisCsv(r.RunId));
        }
#if DEVELOPMENT_BUILD || UNITY_EDITOR
        internal void SmokeAnalysis(IEnumerable<string> runIds, string phase = "eval", AnalysisMetric metric = AnalysisMetric.MeanScore)
        {
            OpenAnalysis(); SetAnalysisPicker(true);
            ChangeAnalysisSelection(analysisSelection.ToArray(), false);
            var available = new HashSet<string>(analysisRuns.Select(r => r.RunId));
            var ids = runIds.ToArray();
            if (ids.Any(id => !available.Contains(id))) throw new ArgumentException("Запуск для проверки графика отсутствует.");
            ChangeAnalysisSelection(ids, true);
            SetAnalysisMetric(DiagnosticMetrics.Contains(metric) ? 2 : phase == "train" ? 1 : 0, metric);
            SetAnalysisPicker(false);
        }
        internal int SmokeAnalysisSelectionCount => analysisSelection.Count;
        internal void SmokeAnalysisAtStep(long? step) => SetAnalysisStep(step);
        internal Color SmokeAnalysisColor(string runId) => analysisColors[runId];
        internal void SmokeAnalysisPicker(bool open) => SetAnalysisPicker(open);
        internal Rect SmokeAnalysisPlot
        {
            get
            {
                var r = analysisChart.LastPlot;
                float scale = Screen.width / uiWidth;
                return new Rect((250 + r.x) * scale, (82 + r.y) * scale, r.width * scale, r.height * scale);
            }
        }
#endif
    }
}
