using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Reflection;
using TanksAI.Core;
using UnityEngine;

namespace TanksAI.Runtime
{
    // Интерфейс создаётся из той же схемы, которую проверяет и хранит обучение.
    public sealed partial class ExperimentApp : MonoBehaviour
    {
        private const string DatabaseOpenedMessage = "База открыта. Создайте эксперимент или выберите сохранённый.";
        private ExperimentRepository repository;
        private ExperimentSettings draft = new ExperimentSettings();
        private TrainingSession session;
        private readonly Dictionary<string, string> inputs = new Dictionary<string, string>();
        private readonly HashSet<string> invalid = new HashSet<string>();
        private List<Dictionary<string, object>> experiments = new List<Dictionary<string, object>>(), runs = new List<Dictionary<string, object>>(), checkpoints = new List<Dictionary<string, object>>();
        private readonly Queue<int> seedQueue = new Queue<int>();
        private readonly Dictionary<string, TrainingDevice> devices = new Dictionary<string, TrainingDevice>();
        private string databasePath = "", transferPath = "", selectedExperiment, selectedRun, selectedCheckpoint, message = "", search = "", seedText = "42", stepsText = "0";
        private string[] groups;
        private int page, group;
        private Vector2 editorScroll, listScroll, runScroll, storageScroll;
        private bool stylesReady, renderWorld = true, showSensors = true, focusWorld;
        private bool wasRunning, resumingRun;
        private float nextRefresh;
        private GUIStyle titleStyle, headingStyle, mutedStyle, textStyle, buttonStyle, fieldStyle, cardStyle;
        private readonly Color background = new Color(0.045f, 0.06f, 0.08f), panel = new Color(0.075f, 0.095f, 0.12f), accent = new Color(0.3f, 0.87f, 0.68f);
        private WorldSnapshot editorWorld;
        private string activeExperiment;
        private float uiWidth, uiHeight;
        private readonly Texture2D[,] tankTextures = new Texture2D[5, 4];
        private Texture2D bulletTexture;

        public void OpenDatabase(string path)
        {
            if (OperationBusy) throw new InvalidOperationException("Сначала остановите обучение или исследование и дождитесь завершения.");
            var next = new ExperimentRepository(path);
            ClosePlayback(); ResetChat(); ResetChatRun(); ResetBlame();
            session = null; activeExperiment = null; wasRunning = resumingRun = false; seedQueue.Clear(); devices.Clear();
            repository?.Dispose(); repository = next; databasePath = repository.Path;
            transferPath = Path.Combine(Path.GetDirectoryName(databasePath), "tanksai-transfer-" + DateTime.Now.ToString("yyyyMMdd-HHmmss") + ".db");
            selectedExperiment = selectedRun = selectedCheckpoint = null; ResetAnalysis(); Refresh();
            groups = ExperimentSettings.Fields.Select(f => f.GetCustomAttribute<SettingAttribute>().Group).Distinct().Concat(new[] { "Стены" }).ToArray();
            message = page == 3 ? "" : DatabaseOpenedMessage;
        }
        private void Safe(Action action) { try { action(); } catch (Exception error) { message = error.Message; Debug.LogException(error); } }
        private void Refresh()
        {
            if (repository == null) return;
            experiments = repository.Experiments();
            if (selectedExperiment != null && !Busy) cachedViewSettings = repository.LoadExperiment(selectedExperiment);
            runs = selectedExperiment == null ? new List<Dictionary<string, object>>() : repository.Runs(selectedExperiment);
            if (selectedExperiment != null && !devices.ContainsKey(selectedExperiment))
            {
                var previous = runs.FirstOrDefault(row => row["training_device"] is string);
                devices[selectedExperiment] = previous == null ? repository.LoadExperiment(selectedExperiment).Device :
                    (string)previous["training_device"] == "GPU" ? TrainingDevice.GPU : TrainingDevice.CPU;
            }
            checkpoints = selectedRun == null ? new List<Dictionary<string, object>>() : repository.Checkpoints(selectedRun);
            if (page == 3) RefreshAnalysis();
        }
        private void Update()
        {
            UpdateBlame();
            UpdateChatRun();
            bool running = session != null && session.IsRunning;
            if (wasRunning && !running)
            {
                wasRunning = false;
                if (!playbackOpen && (page != ChatPage || selectedExperiment == null || selectedExperiment == activeExperiment))
                {
                    if (selectedExperiment != activeExperiment || selectedRun != session.Snapshot.RunId)
                    {
                        selectedCheckpoint = null;
                        checkpointPage = 0;
                    }
                    selectedExperiment = activeExperiment;
                    if (session.Snapshot.RunId != null) selectedRun = session.Snapshot.RunId;
                }
                var result = session.Snapshot;
                message = result.Error ?? $"Запуск {RunState(result.Status)}. Сохранено шагов: {result.Steps:N0}.";
                if (result.Error != null && page == 2 && (resumingRun || result.Device == TrainingDevice.GPU))
                {
                    focusWorld = false;
                    page = 0;
                    message = (resumingRun ? "Не удалось возобновить обучение. " : "") + result.Error.Split('\n')[0].Trim();
                }
                resumingRun = false;
                if (session.Snapshot.Status == "completed" && seedQueue.Count > 0)
                    Safe(() => Launch(seedQueue.Dequeue(), null, activeExperiment, openArena: page != ChatPage));
                else seedQueue.Clear();
                Safe(Refresh);
            }
            wasRunning = session != null && session.IsRunning;
            if (playbackOpen) UpdatePlayback();
            else if (Time.realtimeSinceStartup >= nextRefresh) { Safe(Refresh); nextRefresh = Time.realtimeSinceStartup + 3; }
            UpdateCodexChat();
        }
        private void OnApplicationQuit() { StopBlameAndWait(); ResetChat(); ClosePlayback(); seedQueue.Clear(); if (session != null) { session.Stop(); session.Completion.GetAwaiter().GetResult(); } repository?.Dispose(); repository = null; }
        private void OnDestroy()
        {
            OnApplicationQuit();
            analysisChart.Dispose();
            for (int number = 1; number <= 4; number++) for (int direction = 1; direction < 4; direction++)
                if (tankTextures[number, direction] != null) Destroy(tankTextures[number, direction]);
            if (bulletTexture != null) Destroy(bulletTexture);
        }
        private static Texture2D Texture(Color c)
        { var t = new Texture2D(1, 1); t.SetPixel(0, 0, c); t.Apply(); return t; }
        private void Styles()
        {
            if (stylesReady) return; stylesReady = true;
            titleStyle = new GUIStyle(GUI.skin.label) { fontSize = 27, fontStyle = FontStyle.Bold, normal = { textColor = Color.white } };
            headingStyle = new GUIStyle(GUI.skin.label) { fontSize = 17, fontStyle = FontStyle.Bold, normal = { textColor = Color.white } };
            textStyle = new GUIStyle(GUI.skin.label) { fontSize = 14, wordWrap = true, normal = { textColor = new Color(0.86f, 0.9f, 0.93f) } };
            mutedStyle = new GUIStyle(textStyle) { fontSize = 12, normal = { textColor = new Color(0.54f, 0.63f, 0.69f) } };
            buttonStyle = new GUIStyle(GUI.skin.button) { fontSize = 13, padding = new RectOffset(12, 12, 8, 8), normal = { background = Texture(new Color(0.13f, 0.19f, 0.23f)), textColor = Color.white }, hover = { background = Texture(new Color(0.19f, 0.29f, 0.33f)), textColor = Color.white }, active = { background = Texture(new Color(0.14f, 0.4f, 0.32f)), textColor = Color.white } };
            fieldStyle = new GUIStyle(GUI.skin.textField) { fontSize = 14, padding = new RectOffset(8, 8, 7, 7), normal = { background = Texture(new Color(0.04f, 0.065f, 0.085f)), textColor = Color.white }, focused = { textColor = Color.white } };
            cardStyle = new GUIStyle(GUI.skin.box) { padding = new RectOffset(16, 16, 14, 14), margin = new RectOffset(0, 0, 0, 10), normal = { background = Texture(panel) } };
        }
        private bool Button(string label, params GUILayoutOption[] options) { return GUILayout.Button(label, buttonStyle, options); }
        private static string Short(string id) { return string.IsNullOrEmpty(id) ? "—" : id.Substring(0, Math.Min(8, id.Length)); }
        private static string Value(Dictionary<string, object> row, string key) { return row.ContainsKey(key) && row[key] != null ? Convert.ToString(row[key], CultureInfo.InvariantCulture) : "—"; }
        private bool Busy { get { return session != null && session.IsRunning; } }
        private bool OperationBusy { get { return Busy || wasRunning || BlameBusy; } }
        private void OnGUI()
        {
            GUI.matrix = Matrix4x4.identity; Styles();
            if (Screen.width < 1120 || Screen.height < 700)
            {
                GUI.matrix = Matrix4x4.identity; Paint(new Rect(0, 0, Screen.width, Screen.height), background);
                GUI.Label(new Rect(32, 32, Screen.width - 64, 32), "Увеличьте окно до 1120 × 700", titleStyle);
                GUI.Label(new Rect(32, 78, Screen.width - 64, 60), "Так параметры, результаты и графики останутся читаемыми.", textStyle);
                return;
            }
            // Целый масштаб оставляет пиксельные спрайты и текст резкими на разных разрешениях.
            int scale = Mathf.Clamp(Mathf.FloorToInt(Math.Min(Screen.width / 1120f, Screen.height / 700f)), 1, 3);
            GUI.matrix = Matrix4x4.Scale(new Vector3(scale, scale, 1)); uiWidth = Screen.width / (float)scale; uiHeight = Screen.height / (float)scale;
            Paint(new Rect(0, 0, uiWidth, uiHeight), background);
            if (playbackOpen)
            {
                DrawPlayback(); GUI.matrix = Matrix4x4.identity; return;
            }
            if (page == 2 && focusWorld && session != null)
            {
                TrainingFocus(); GUI.matrix = Matrix4x4.identity; return;
            }
            Paint(new Rect(0, 0, 224, uiHeight), panel);
            GUILayout.BeginArea(new Rect(20, 136, 184, uiHeight - 156));
            string[] pages = { "Эксперименты", "Новый эксперимент", "Обучение", "Анализ", "База и сервер", "Чат", "Эра Блейма" };
            for (int i = 0; i < pages.Length; i++)
            {
                GUI.backgroundColor = page == i ? accent : Color.white;
                if (Button(pages[i], GUILayout.Height(44))) Safe(() => NavigateFromSidebar(i));
            }
            GUI.backgroundColor = Color.white; GUILayout.FlexibleSpace();
            if (Busy) { var state = session.Snapshot; GUILayout.Label(StatusName(state.Status), headingStyle); GUILayout.Label($"{state.Device} · {state.Steps:N0} шагов\n{state.StepsPerSecond:N0} шагов/с", textStyle); }
            GUILayout.Space(15); GUILayout.Label("Unity / C# · SQLite\nАрхив saves сохранён", mutedStyle); GUILayout.EndArea();
            GUILayout.BeginArea(new Rect(250, 82, uiWidth - 278, uiHeight - 142));
            if (repository == null) GUILayout.Label("Не удалось открыть БД: " + message, textStyle);
            else switch (page) { case 0: Library(); break; case 1: Editor(); break; case 2: Training(); break; case 3: Analysis(); break; case 4: Storage(); break; case ChatPage: DrawChat(); break; case BlamePage: DrawBlame(); break; }
            GUILayout.EndArea();
            GUI.Label(new Rect(20, 20, 184, 40), "TANKS / AI", titleStyle);
            GUI.Label(new Rect(20, 68, 184, 24), "ЛАБОРАТОРИЯ ОБУЧЕНИЯ", mutedStyle);
            GUI.Label(new Rect(250, 20, uiWidth - 278, 40), pages[page], titleStyle);
            string footer = page == ChatPage && message == DatabaseOpenedMessage ? "" : message;
            GUI.Label(new Rect(250, uiHeight - 51, uiWidth - 282, 40), string.IsNullOrEmpty(GUI.tooltip) ? footer : GUI.tooltip, mutedStyle);
            GUI.matrix = Matrix4x4.identity;
        }
        private void Library()
        {
            GUILayout.BeginHorizontal(); search = GUILayout.TextField(search, fieldStyle, GUILayout.Width(320)); GUILayout.Label("Поиск по названию", mutedStyle);
            if (Button("Обновить")) Safe(Refresh); GUILayout.EndHorizontal(); GUILayout.Space(10);
            GUILayout.BeginHorizontal();
            GUILayout.BeginVertical(GUILayout.Width(Math.Min(380, (uiWidth - 300) * 0.4f)));
            listScroll = GUILayout.BeginScrollView(listScroll);
            foreach (var e in experiments.Where(e => Value(e, "name").IndexOf(search, StringComparison.OrdinalIgnoreCase) >= 0))
            {
                GUILayout.BeginVertical(cardStyle); GUILayout.Label(Value(e, "name"), headingStyle); GUILayout.Label($"{Short(Value(e, "id"))} · запусков: {Value(e, "runs")}", mutedStyle);
                if (Button(selectedExperiment == Value(e, "id") ? "Выбран" : "Открыть")) Safe(() => { selectedExperiment = Value(e, "id"); selectedRun = selectedCheckpoint = null; runScroll = Vector2.zero; seedText = repository.LoadExperiment(selectedExperiment).Seed.ToString(); Refresh(); });
                GUILayout.EndVertical();
            }
            if (experiments.Count == 0) GUILayout.Label("Здесь появятся эксперименты, созданные через UI.", textStyle);
            GUILayout.EndScrollView(); GUILayout.EndVertical(); GUILayout.Space(18);
            GUILayout.BeginVertical();
            if (selectedExperiment != null)
            {
                GUILayout.Label("ID эксперимента", mutedStyle); GUILayout.TextField(selectedExperiment, fieldStyle);
                if (Button("Копировать настройки в новый")) Safe(() => { draft = repository.LoadExperiment(selectedExperiment); draft.Name += " — копия"; inputs.Clear(); invalid.Clear(); page = 1; });
                GUILayout.BeginHorizontal();
                GUILayout.BeginVertical();
                GUILayout.Label("Seed или серия через запятую", mutedStyle);
                seedText = GUILayout.TextField(seedText, fieldStyle);
                GUILayout.EndVertical();
                GUILayout.Space(8);
                GUILayout.BeginVertical();
                GUILayout.Label(new GUIContent("Шаги (0 — до лимита)", "Для нового запуска или ручного выбора сохранения. Возобновление сохраняет исходный лимит."), mutedStyle);
                stepsText = GUILayout.TextField(stepsText, fieldStyle);
                GUILayout.EndVertical();
                GUILayout.EndHorizontal();
                GUI.enabled = !OperationBusy;
                devices[selectedExperiment] = DrawDeviceChoice(devices[selectedExperiment]);
                if (Button("Запустить обучение")) Safe(StartSeries);
                GUI.enabled = true;
                GUILayout.Space(10); GUILayout.Label("Запуски", headingStyle);
                runScroll = GUILayout.BeginScrollView(runScroll);
                if (runs.Count == 0) GUILayout.Label("У этого эксперимента пока нет запусков.", mutedStyle);
                foreach (var run in runs)
                {
                    string runId = Value(run, "id");
                    GUILayout.BeginVertical(cardStyle);
                    string status = Value(run, "status");
                    string device = run["training_device"] as string == "GPU" ? "GPU" : "CPU";
                    GUILayout.Label($"{Short(runId)} · seed {Value(run, "seed")} · {device} · {StatusName(status)}", textStyle);
                    string evaluation = run["eval_return"] == null ? "—" : Convert.ToDouble(run["eval_return"]).ToString("0.###");
                    GUILayout.Label($"Шаги: {Value(run, "steps")}  |  Оценка: {evaluation}", mutedStyle);
                    string latest = run["latest_checkpoint_id"] as string;
                    if (status == "stopped" || status == "interrupted")
                    {
                        if (latest != null)
                        {
                            GUI.enabled = !OperationBusy;
                            GUI.backgroundColor = accent;
                            if (Button("Возобновить с последнего сохранения")) Safe(() => ResumeRun(selectedExperiment, runId));
                            GUI.backgroundColor = Color.white;
                        }
                        else GUILayout.Label("Нет сохранения для продолжения. Можно запустить обучение заново.", mutedStyle);
                    }
                    if (run["parent_run_id"] is string parent) GUILayout.Label("Продолжение запуска " + Short(parent), mutedStyle);
                    GUILayout.BeginHorizontal();
                    GUI.enabled = latest != null;
                    if (Button("Смотреть модель")) OpenPlayback(run, latest);
                    GUI.enabled = true;
                    if (Button(selectedRun == runId ? "Свернуть" : "Сохранения")) Safe(() =>
                    {
                        selectedRun = selectedRun == runId ? null : runId; selectedCheckpoint = null; checkpointPage = 0; Refresh();
                    });
                    if (Button("График")) Safe(() =>
                    {
                        selectedRun = runId; selectedCheckpoint = null;
                        checkpoints = repository.Checkpoints(selectedRun); OpenAnalysis(selectedRun);
                    });
                    GUILayout.EndHorizontal();
                    if (latest == null && (status == "running" || status == "paused")) GUILayout.Label("Модель появится после первого сохранения.", mutedStyle);
                    if (selectedRun == runId) DrawRunCheckpoints(run);
                    GUILayout.EndVertical();
                }
                GUILayout.EndScrollView();
            }
            else GUILayout.Label("Выберите эксперимент слева или создайте новый.", textStyle);
            GUILayout.EndVertical(); GUILayout.EndHorizontal();
        }
        private TrainingDevice DrawDeviceChoice(TrainingDevice current)
        {
            GUILayout.BeginHorizontal();
            GUILayout.Label(new GUIContent("Обучать на", "GPU выполняет прямой и обратный проходы минибатча DQN через OpenCL. Для маленьких сетей CPU может быть быстрее."), textStyle, GUILayout.Width(100), GUILayout.Height(30));
            GUI.backgroundColor = current == TrainingDevice.CPU ? accent : Color.white;
            if (Button(current == TrainingDevice.CPU ? "✓ CPU" : "CPU")) current = TrainingDevice.CPU;
            GUI.backgroundColor = current == TrainingDevice.GPU ? accent : Color.white;
            if (Button(current == TrainingDevice.GPU ? "✓ GPU · OpenCL" : "GPU · OpenCL")) current = TrainingDevice.GPU;
            GUI.backgroundColor = Color.white;
            GUILayout.EndHorizontal();
            return current;
        }
        private void StartSeries()
        {
            if (OperationBusy) throw new InvalidOperationException("Уже есть активный запуск или исследование.");
            var seeds = seedText.Split(',').Select(s => int.Parse(s.Trim(), CultureInfo.InvariantCulture)).ToArray();
            if (seeds.Length == 0 || seeds.Length > 100 || seeds.Any(s => s <= 0)) throw new ArgumentException("Укажите 1–100 положительных seed.");
            seedQueue.Clear(); foreach (int seed in seeds.Skip(1)) seedQueue.Enqueue(seed); Launch(seeds[0], null);
        }
        private void Launch(int? seed, string checkpoint, string experiment = null, long? stepBudget = null, bool openArena = true)
        {
            if (OperationBusy) throw new InvalidOperationException("Уже есть активный запуск или исследование.");
            long steps = stepBudget ?? long.Parse(stepsText, CultureInfo.InvariantCulture);
            string id = experiment ?? selectedExperiment;
            BeginTraining(id, openArena, (next, device) =>
                next.Start(repository.Path, id, checkpoint, seed, steps, Application.version, device));
        }
        private void ResumeRun(string experiment, string runId)
        {
            if (OperationBusy) throw new InvalidOperationException("Дождитесь завершения активного запуска или исследования.");
            seedQueue.Clear();
            BeginTraining(experiment, true, (next, device) => next.ResumeStopped(repository.Path, experiment, runId, Application.version, device), true);
        }
        private void BeginTraining(string experiment, bool openArena, Action<TrainingSession, TrainingDevice> start, bool resume = false)
        {
            var settings = repository.LoadExperiment(experiment);
            var next = new TrainingSession();
            start(next, devices.TryGetValue(experiment, out var selected) ? selected : settings.Device);
            activeExperiment = experiment; cachedViewSettings = settings; session = next;
            resumingRun = resume;
            wasRunning = true; if (openArena && !playbackOpen) { page = 2; focusWorld = true; }
            message = resumingRun ? "Восстанавливаем обучение до исходного лимита шагов…" : "Запуск готовится. Настройки эксперимента сохранены в БД.";
        }
        private void Editor()
        {
            GUILayout.BeginHorizontal();
            GUILayout.BeginVertical(GUILayout.Width(175));
            for (int i = 0; i < groups.Length; i++) if (Button(groups[i])) { group = i; editorScroll = Vector2.zero; }
            GUILayout.Space(15); GUI.backgroundColor = accent;
            if (Button("Сохранить в БД")) Safe(() =>
            {
                if (invalid.Count != 0) throw new ArgumentException("Исправьте поля: " + string.Join(", ", invalid));
                selectedExperiment = repository.CreateExperiment(draft); selectedRun = selectedCheckpoint = null; seedText = draft.Seed.ToString(); Refresh(); page = 0; message = "Эксперимент создан. Его настройки неизменяемы; для изменений создайте копию.";
            });
            GUI.backgroundColor = Color.white;
            if (Button("Сбросить форму")) { draft = new ExperimentSettings(); inputs.Clear(); invalid.Clear(); editorWorld = null; }
            GUILayout.EndVertical(); GUILayout.Space(20); GUILayout.BeginVertical();
            GUILayout.Label(groups[group], headingStyle);
            GUILayout.Label("Наведите курсор на название параметра для пояснения.", mutedStyle);
            editorScroll = GUILayout.BeginScrollView(editorScroll);
            if (groups[group] == "Стены") WallsEditor();
            else foreach (var field in ExperimentSettings.Fields.Where(f => f.GetCustomAttribute<SettingAttribute>().Group == groups[group])) Field(field);
            if (groups[group] == "Нейросеть")
            {
                if (draft.Validate().Count == 0)
                {
                    GUILayout.Space(15); GUILayout.Label("Архитектура", headingStyle);
                    GUILayout.Label(draft.ObservationSize + " входов  →  " + string.Join("  →  ", draft.HiddenLayers) + "  →  " + draft.ActionCount + " действий", textStyle);
                    GUILayout.Label($"Replay: примерно {draft.ObservationSize * (double)draft.ReplayCapacity * 8 / 1048576:F1} MiB для наблюдений.", mutedStyle);
                }
            }
            GUILayout.Space(16);
            foreach (string error in draft.Validate().Take(8)) { GUI.contentColor = new Color(1, 0.6f, 0.42f); GUILayout.Label(error, textStyle); }
            GUI.contentColor = Color.white; GUILayout.EndScrollView(); GUILayout.EndVertical(); GUILayout.EndHorizontal();
        }
        private void Field(FieldInfo f)
        {
            var attr = f.GetCustomAttribute<SettingAttribute>(); object value = f.GetValue(draft);
            GUILayout.BeginVertical(cardStyle); GUILayout.Label(new GUIContent(attr.Label, attr.Help), textStyle);
            if (f.FieldType == typeof(bool))
            {
                bool enabled = (bool)value; GUI.backgroundColor = enabled ? accent : Color.white;
                if (Button(enabled ? "✓ Включено" : "Выключено")) f.SetValue(draft, !enabled);
                GUI.backgroundColor = Color.white;
            }
            else if (f.FieldType == typeof(TrainingDevice)) draft.Device = DrawDeviceChoice(draft.Device);
            else if (f.FieldType.IsEnum)
            {
                string[] names = Enum.GetNames(f.FieldType); int selected = Array.IndexOf(names, value.ToString());
                string[] labels = names.Select(name => EnumLabel((Enum)Enum.Parse(f.FieldType, name))).ToArray();
                int next = GUILayout.SelectionGrid(selected, labels, Math.Min(3, names.Length), buttonStyle); f.SetValue(draft, Enum.Parse(f.FieldType, names[next]));
            }
            else
            {
                if (!inputs.ContainsKey(f.Name)) inputs[f.Name] = value is int[] layers ? string.Join(", ", layers) : Convert.ToString(value, CultureInfo.InvariantCulture);
                string next = GUILayout.TextField(inputs[f.Name] ?? "", fieldStyle); inputs[f.Name] = next;
                try
                {
                    if (f.FieldType == typeof(string)) f.SetValue(draft, next);
                    else if (f.FieldType == typeof(int)) f.SetValue(draft, int.Parse(next, CultureInfo.InvariantCulture));
                    else if (f.FieldType == typeof(float)) f.SetValue(draft, float.Parse(next.Replace(',', '.'), CultureInfo.InvariantCulture));
                    else if (f.FieldType == typeof(int[])) f.SetValue(draft, next.Split(',').Select(n => int.Parse(n.Trim(), CultureInfo.InvariantCulture)).ToArray());
                    invalid.Remove(f.Name);
                }
                catch (FormatException) { invalid.Add(f.Name); }
                catch (OverflowException) { invalid.Add(f.Name); }
                if (invalid.Contains(f.Name)) GUILayout.Label("Введите корректное значение.", mutedStyle);
            }
            GUILayout.EndVertical();
        }
        private static string EnumLabel(Enum value)
        {
            if (value is SensorKind) return value.ToString() == "Coordinates" ? "Координаты" : value.ToString() == "AngleDistance" ? "Угол и расстояние" : value.ToString();
            if (value is ActionPolicy)
            {
                switch ((ActionPolicy)(object)value)
                {
                    case ActionPolicy.Greedy: return "Жадная";
                    case ActionPolicy.FixedRandom: return "Фикс. случайность";
                    case ActionPolicy.LinearRandom: return "Линейная случайность";
                    case ActionPolicy.Softmax: return "Softmax";
                    default: return "Epsilon-greedy";
                }
            }
            return value.ToString() == "Relu" ? "ReLU" : value.ToString() == "LeakyRelu" ? "Leaky ReLU" : value.ToString();
        }
        private float WallNumber(int index, string part, float value)
        {
            string key = "wall" + index + part; if (!inputs.ContainsKey(key)) inputs[key] = value.ToString(CultureInfo.InvariantCulture);
            GUILayout.Label(part, mutedStyle, GUILayout.Width(20)); inputs[key] = GUILayout.TextField(inputs[key], fieldStyle, GUILayout.Width(74));
            if (float.TryParse(inputs[key].Replace(',', '.'), NumberStyles.Float, CultureInfo.InvariantCulture, out float result) && ExperimentSettings.Finite(result)) { invalid.Remove(key); return result; }
            invalid.Add(key); return value;
        }
        private void WallsEditor()
        {
            GUILayout.Label("Координаты от верхнего левого угла арены. W/H — ширина и высота.", mutedStyle);
            if (draft.UsePythonL1Layout)
            {
                GUILayout.BeginVertical(cardStyle);
                GUILayout.Label("Планировка Python L1", headingStyle);
                GUILayout.Label("Используется точная последовательность 40 блоков 64×64 из create_L_1. Она масштабируется вместе с ареной и не редактируется по одному блоку.", textStyle);
                GUILayout.BeginHorizontal();
                if (Button("Перейти к ручной планировке")) { draft.UsePythonL1Layout = false; draft.Walls = ExperimentSettings.PythonL1Walls(draft.Width, draft.Height); inputs.Clear(); invalid.Clear(); editorWorld = null; }
                if (Button("Показать арену")) Safe(() => { draft.RequireValid(); editorWorld = new TankEnvironment(draft, draft.Seed).Snapshot(); });
                GUILayout.EndHorizontal(); GUILayout.EndVertical();
                if (editorWorld != null) DrawWorld(GUILayoutUtility.GetRect(400, 300, GUILayout.ExpandWidth(true)), editorWorld);
                return;
            }
            GUILayout.BeginHorizontal();
            if (Button("Восстановить Python L1")) { draft.UsePythonL1Layout = true; inputs.Clear(); invalid.Clear(); editorWorld = null; }
            if (Button("Показать арену")) Safe(() => { if (invalid.Count > 0) throw new ArgumentException("Исправьте некорректные поля."); draft.RequireValid(); editorWorld = new TankEnvironment(draft, draft.Seed).Snapshot(); });
            GUILayout.EndHorizontal();
            for (int i = 0; i < draft.Walls.Count; i++)
            {
                var wall = draft.Walls[i]; GUILayout.BeginHorizontal();
                wall.X = WallNumber(i, "X", wall.X); wall.Y = WallNumber(i, "Y", wall.Y); wall.Width = WallNumber(i, "W", wall.Width); wall.Height = WallNumber(i, "H", wall.Height);
                if (Button("×", GUILayout.Width(35))) { draft.Walls.RemoveAt(i); foreach (var k in inputs.Keys.Where(k => k.StartsWith("wall")).ToArray()) inputs.Remove(k); invalid.RemoveWhere(k => k.StartsWith("wall")); }
                GUILayout.EndHorizontal();
            }
            if (Button("+ Добавить стену")) draft.Walls.Add(new WallSpec(draft.Width * 0.45f, draft.Height * 0.3f, 32, 128));
            if (editorWorld != null) DrawWorld(GUILayoutUtility.GetRect(400, 300, GUILayout.ExpandWidth(true)), editorWorld);
        }
        private void Training()
        {
            if (session == null) { GUILayout.Label("Запустите эксперимент на вкладке «Эксперименты».", textStyle); return; }
            var state = session.Snapshot;
            GUILayout.BeginHorizontal(); GUILayout.Label($"{StatusName(state.Status)}  ·  запуск {Short(state.RunId)}  ·  {DeviceLabel(state)}", headingStyle); GUILayout.FlexibleSpace(); GUILayout.Label("В очереди: " + seedQueue.Count, mutedStyle); GUILayout.EndHorizontal();
            GUILayout.BeginHorizontal();
            GUILayout.Label($"ШАГИ\n{state.Steps:N0} / {state.BudgetEnd:N0}", textStyle);
            GUILayout.Label($"СКОРОСТЬ\n{state.StepsPerSecond:N0} шагов/с", textStyle);
            GUILayout.Label($"LOSS\n{state.Loss:F5}", textStyle); GUILayout.Label($"EPSILON\n{state.Epsilon:F3}", textStyle);
            GUILayout.Label($"ОЦЕНКА\n{state.EvaluationReturn:F3}", textStyle); GUILayout.EndHorizontal(); GUILayout.Space(12);
            GUILayout.BeginHorizontal(); GUI.enabled = Busy;
            DrawSessionPause();
            if (Button(session.Watching ? "Завершить просмотр" : "Эксплуатация")) session.Watch(!session.Watching);
            if (Button("Оценить")) session.Evaluate(); if (Button("Checkpoint")) session.Save();
            DrawStopOrResume(state, "Остановить и сохранить");
            GUI.enabled = true; GUILayout.EndHorizontal();
            GUILayout.BeginHorizontal();
            if (Button(renderWorld ? "✓ Среда показана" : "Показать среду", GUILayout.Width(180))) renderWorld = !renderWorld;
            if (state.World != null && state.World.LidarRays.Length > 0)
            {
                if (Button(showSensors ? "✓ Лидары показаны" : "Показать лидары", GUILayout.Width(190))) showSensors = !showSensors;
            }
            else GUILayout.Label("Лидары доступны при типе входа Lidar.", mutedStyle);
            if (Button("Развернуть арену", GUILayout.Width(190))) focusWorld = true;
            GUILayout.EndHorizontal();
            if (renderWorld && state.World != null) DrawWorld(GUILayoutUtility.GetRect(500, Math.Max(260, uiHeight - 385), GUILayout.ExpandWidth(true)), state.World);
            GUILayout.Label($"Эпизоды: {state.Episodes:N0}  ·  Обновления: {state.Updates:N0}  ·  Replay: {state.ReplayCount:N0}", mutedStyle);
            if (session.Watching && Busy) GUILayout.Label(PreviewStatus(state), textStyle);
            if (state.Error != null) GUILayout.TextArea(state.Error, fieldStyle);
            if (state.RunId != null && Button("Открыть результаты")) Safe(() => { selectedRun = state.RunId; selectedExperiment = repository.RunExperiment(selectedRun); Refresh(); page = 3; });
        }
        private static string DeviceLabel(SessionSnapshot state) =>
            state.Device == TrainingDevice.GPU && !string.IsNullOrEmpty(state.DeviceName) ? "GPU · " + state.DeviceName : state.Device.ToString();

        private void DrawStopOrResume(SessionSnapshot state, string stopLabel, params GUILayoutOption[] options)
        {
            if (state.Status == "stopped" && state.RunId != null)
            {
                GUI.enabled = !OperationBusy;
                GUI.backgroundColor = accent;
                if (Button("Возобновить", options)) Safe(() => ResumeRun(activeExperiment, state.RunId));
                GUI.backgroundColor = Color.white;
            }
            else if (Button(stopLabel, options)) { seedQueue.Clear(); session.Stop(); }
        }
        private void DrawSessionPause(params GUILayoutOption[] options)
        {
            bool watching = session.Watching;
            bool paused = watching ? session.PreviewPaused : session.Paused;
            if (!Button(paused ? "Продолжить" : "Пауза", options)) return;
            if (watching) session.PausePreview(!paused);
            else session.Pause(!paused);
        }

        private string PreviewStatus(SessionSnapshot state)
        {
            string mode = session.PreviewPaused ? "Демонстрация на паузе" : "Демонстрация";
            return $"{mode} · шаг {state.World?.EpisodeSteps ?? 0:N0} · захваты {state.World?.Score ?? 0:N0} · обучение на паузе";
        }

        private void TrainingFocus()
        {
            var state = session.Snapshot;
            Paint(new Rect(0, 0, uiWidth, 68), panel);
            GUILayout.BeginArea(new Rect(16, 11, uiWidth - 32, 46)); GUILayout.BeginHorizontal();
            if (Button("К панели", GUILayout.Width(108), GUILayout.Height(42))) focusWorld = false;
            GUI.enabled = Busy;
            DrawSessionPause(GUILayout.Width(124), GUILayout.Height(42));
            if (Button(session.Watching ? "Стоп просмотр" : "Эксплуатация", GUILayout.Width(140), GUILayout.Height(42))) session.Watch(!session.Watching);
            if (Button("Оценить", GUILayout.Width(95), GUILayout.Height(42))) session.Evaluate();
            if (Button("Checkpoint", GUILayout.Width(120), GUILayout.Height(42))) session.Save();
            DrawStopOrResume(state, "Стоп и сохранить", GUILayout.Width(156), GUILayout.Height(42));
            GUI.enabled = state.World != null && state.World.LidarRays.Length > 0;
            if (Button(showSensors ? "✓ Лидары" : "Показать лидары", GUILayout.Width(150), GUILayout.Height(42))) showSensors = !showSensors;
            GUI.enabled = true;
            GUILayout.EndHorizontal(); GUILayout.EndArea();
            if (state.World != null) DrawWorld(new Rect(12, 72, uiWidth - 24, uiHeight - 128), state.World);
            else GUI.Label(new Rect(24, 96, uiWidth - 48, 30), "Среда готовится…", headingStyle);
            Paint(new Rect(0, uiHeight - 48, uiWidth, 48), panel);
            GUI.Label(new Rect(18, uiHeight - 44, uiWidth - 36, 22), session.Watching && Busy ? PreviewStatus(state) : $"{StatusName(state.Status)} · {DeviceLabel(state)} · запуск {Short(state.RunId)} · шаги {state.Steps:N0}/{state.BudgetEnd:N0} · {state.StepsPerSecond:N0} шагов/с", textStyle);
            GUI.Label(new Rect(18, uiHeight - 23, uiWidth - 36, 20), $"Эпизоды {state.Episodes:N0} · loss {state.Loss:F5} · epsilon {state.Epsilon:F3} · оценка {state.EvaluationReturn:F3}", mutedStyle);
        }
        private void Storage()
        {
            storageScroll = GUILayout.BeginScrollView(storageScroll);
            GUILayout.Label("Рабочая база", headingStyle); databasePath = GUILayout.TextField(databasePath, fieldStyle);
            GUI.enabled = !OperationBusy; if (Button("Открыть / создать БД")) Safe(() => OpenDatabase(databasePath)); GUI.enabled = true;
            GUILayout.Space(15); GUILayout.Label("Резервная копия и обмен с сервером", headingStyle);
            transferPath = GUILayout.TextField(transferPath, fieldStyle);
            GUILayout.BeginHorizontal();
            if (Button("Сохранить снимок БД")) Safe(() => { repository.Database.Backup(transferPath); message = "Согласованный снимок БД сохранён: " + transferPath; });
            GUI.enabled = !OperationBusy;
            if (Button("Импортировать результаты")) Safe(() => { repository.Merge(transferPath); Refresh(); message = "Результаты импортированы. Существующие записи сохранены."; });
            GUI.enabled = true; GUILayout.EndHorizontal();
            GUILayout.Label("Снимок включает настройки, все запуски, метрики и checkpoints. Укажите новое имя файла для копии. Импорт повторного одинакового снимка не создаёт дубликатов.", mutedStyle);
            GUILayout.Space(20); GUILayout.Label("Запуск на сервере", headingStyle);
            GUILayout.Label("1. Создайте эксперимент здесь и сохраните снимок БД.\n2. Передайте снимок на локальный диск сервера.\n3. Запустите C# worker или Unity Linux Server с ID эксперимента.\n4. После завершения скачайте БД результата и импортируйте её.", textStyle);
            GUILayout.Label("Команда для выбранного эксперимента", mutedStyle);
            string command = "dotnet TanksAI.Worker.dll --train --db /data/experiments.db --experiment " + (selectedExperiment ?? "<выберите эксперимент>");
            GUILayout.TextField(command, fieldStyle); if (Button("Скопировать команду")) GUIUtility.systemCopyBuffer = command;
            GUILayout.Label("Для серии в Google Cloud Batch: отдельная копия БД на задачу и отдельный seed. SQLite должна находиться на локальном диске, а завершённые снимки — в Cloud Storage. Инструкция и Dockerfile находятся в deploy/ и docs/CLOUD.md.", textStyle);
            GUILayout.Space(20); GUILayout.Label("Архив Python", headingStyle);
            GUILayout.Label("Старые эксперименты в saves не изменяются. Их .pth-модели имеют другой формат и автоматически не загружаются в C# learner.", mutedStyle);
            GUILayout.EndScrollView();
        }
        private static void Paint(Rect rect, Color color) { Color old = GUI.color; GUI.color = color; GUI.DrawTexture(rect, Texture2D.whiteTexture); GUI.color = old; }
        private static Rect PixelRect(float left, float top, float right, float bottom)
        {
            float x = Mathf.Floor(left), y = Mathf.Floor(top);
            return new Rect(x, y, Math.Max(2, Mathf.Ceil(right) - x), Math.Max(2, Mathf.Ceil(bottom) - y));
        }
        private static void Line(Vector2 from, Vector2 to, Color color, float width = 1)
        {
            Vector2 delta = to - from;
            float major = Math.Max(Math.Abs(delta.x), Math.Abs(delta.y));
            if (major < 0.0001f) return;
            // Поворот GUI.matrix не учитывает clip/offset вложенного GUILayout.BeginArea и сдвигал
            // отдельные лучи при движении танка. Полупиксельная растеризация остаётся в локальных
            // координатах панели и повторяет поведение pygame.draw.line.
            int samples = Math.Max(1, Mathf.CeilToInt(major * 2));
            float size = Math.Max(1, width) + 0.75f;
            for (int i = 0; i <= samples; i++)
            {
                Vector2 point = from + delta * (i / (float)samples);
                Paint(new Rect(point.x - size / 2, point.y - size / 2, size, size), color);
            }
        }
        private Texture2D TankTexture(int number, int direction)
        {
            number = Mathf.Clamp(number, 1, 4);
            int turns = direction == TankEnvironment.RightAction ? 1 : direction == TankEnvironment.DownAction ? 2 : direction == TankEnvironment.LeftAction ? 3 : 0;
            if (tankTextures[number, turns] != null) return tankTextures[number, turns];
            Texture2D original = tankTextures[number, 0];
            if (original == null)
            {
                original = Resources.Load<Texture2D>("Tanks/tank_" + number);
                if (original == null) return null;
                original.filterMode = FilterMode.Point;
                tankTextures[number, 0] = original;
            }
            if (turns == 0) return original;
            Color32[] pixels = original.GetPixels32();
            int width = original.width, height = original.height;
            for (int turn = 0; turn < turns; turn++)
            {
                var rotated = new Color32[pixels.Length];
                for (int y = 0; y < height; y++) for (int x = 0; x < width; x++)
                    rotated[(width - 1 - x) * height + y] = pixels[y * width + x];
                pixels = rotated; int oldWidth = width; width = height; height = oldWidth;
            }
            var texture = new Texture2D(width, height, TextureFormat.RGBA32, false) { filterMode = FilterMode.Point, wrapMode = TextureWrapMode.Clamp };
            texture.SetPixels32(pixels); texture.Apply(false, true);
            tankTextures[number, turns] = texture;
            return texture;
        }
        private Texture2D BulletTexture()
        {
            if (bulletTexture != null) return bulletTexture;
            const int size = 32; bulletTexture = new Texture2D(size, size, TextureFormat.RGBA32, false) { filterMode = FilterMode.Point, wrapMode = TextureWrapMode.Clamp };
            float radius = (size - 1) / 2f;
            for (int y = 0; y < size; y++) for (int x = 0; x < size; x++)
            {
                float dx = x - radius, dy = y - radius;
                bulletTexture.SetPixel(x, y, new Color(1, 1, 1, dx * dx + dy * dy <= radius * radius ? 1 : 0));
            }
            bulletTexture.Apply(false, true); return bulletTexture;
        }
        private void DrawWorld(Rect rect, WorldSnapshot world, bool? sensors = null)
        {
            Paint(rect, new Color(0.025f, 0.04f, 0.05f)); float scale = Math.Min((rect.width - 24) / world.Width, (rect.height - 24) / world.Height);
            float ox = rect.x + (rect.width - world.Width * scale) / 2, oy = rect.y + (rect.height - world.Height * scale) / 2;
            var arena = PixelRect(ox, oy, ox + world.Width * scale, oy + world.Height * scale); Paint(arena, new Color(1f, 184f / 255f, 74f / 255f));
            // Соседние блоки должны иметь общую пиксельную границу без просвечивающих швов.
            Action<Box, Color> draw = (b, c) => Paint(PixelRect(ox + b.X * scale, oy + b.Y * scale, ox + (b.X + b.W) * scale, oy + (b.Y + b.H) * scale), c);
            if ((sensors ?? showSensors) && world.LidarRays != null)
            {
                foreach (var ray in world.LidarRays)
                {
                    Vector2 start = new Vector2(ox + ray.StartX * scale, oy + ray.StartY * scale);
                    Vector2 end = new Vector2(ox + ray.EndX * scale, oy + ray.EndY * scale);
                    Line(start, end, new Color(63f / 255f, 1f, 82f / 255f), 2);
                }
            }
            foreach (var w in world.Walls) draw(w, new Color(1f, 10f / 255f, 0));
            for (int i = 0; i < world.Targets.Length; i++)
                draw(world.Targets[i], i == world.NearestTargetIndex ? new Color(0, 220f / 255f, 0) : new Color(0, 146f / 255f, 0));
            foreach (var b in world.Bullets)
            {
                // pygame рисует пулю белым кругом с центром в rect.x / rect.y.
                float diameter = Math.Max(2, b.Body.W * scale);
                float cx = ox + b.Body.X * scale, cy = oy + b.Body.Y * scale;
                GUI.DrawTexture(PixelRect(cx - diameter / 2, cy - diameter / 2, cx + diameter / 2, cy + diameter / 2), BulletTexture());
            }
            var tankRect = PixelRect(ox + world.Tank.X * scale, oy + world.Tank.Y * scale, ox + (world.Tank.X + world.Tank.W) * scale, oy + (world.Tank.Y + world.Tank.H) * scale);
            var tankTexture = TankTexture(world.TankSprite, world.Direction);
            if (tankTexture == null) draw(world.Tank, new Color(0.43f, 0.66f, 0.96f));
            else GUI.DrawTexture(tankRect, tankTexture, ScaleMode.StretchToFill, true);
        }
        private ExperimentSettings cachedViewSettings;
#if DEVELOPMENT_BUILD || UNITY_EDITOR
        internal void SmokeConfigure(ExperimentSettings settings)
        { draft = settings; inputs.Clear(); invalid.Clear(); page = 1; group = Array.IndexOf(groups, "Нейросеть"); }
        internal void SmokeSelectGroup(string name, bool preview)
        {
            page = 1; group = Math.Max(0, Array.IndexOf(groups, name)); editorScroll = Vector2.zero;
            if (preview) editorWorld = new TankEnvironment(draft, draft.Seed).Snapshot();
        }
        internal void SmokeMovePreview()
        {
            var environment = new TankEnvironment(draft, draft.Seed);
            for (int i = 0; i < 20; i++) environment.Step(TankEnvironment.LeftAction);
            for (int i = 0; i < 10; i++) environment.Step(TankEnvironment.UpAction);
            editorWorld = environment.Snapshot();
        }
        internal void SmokeShowSensors() { renderWorld = true; showSensors = true; }
        internal void SmokeFocus(bool value) { focusWorld = value; }
        internal void SmokeCreateAndStart()
        { selectedExperiment = repository.CreateExperiment(draft); seedText = draft.Seed.ToString(); stepsText = "0"; Refresh(); Launch(draft.Seed, null); }
        internal void SmokeResumeRun(string runId) => ResumeRun(selectedExperiment, runId);
        internal TrainingDevice SmokeDevice { get => devices[selectedExperiment]; set => devices[selectedExperiment] = value; }
        internal void SmokePage(int target) { ClosePlayback(); Navigate(target); if (target != 3) Safe(Refresh); }
        internal TrainingSession SmokeSession { get { return session; } }
#endif
    }
}
