using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using TanksAI.Core;
using UnityEngine;

namespace TanksAI.Runtime
{
    public sealed partial class ExperimentApp
    {
        private const int ChatPage = 5;
        private const int ChatInputLimit = 4000;
        private const int ChatMessageLimit = 7200;
        private const int ChatMessageCount = 80;
        private const int CodexHistoryCount = 3;
        private const int CodexHistoryLineLimit = 600;
        private const int ChatContextLimit = 10000;
        private const string ChatInputControl = "LabChatInput";
        private const string LabRole = "Лаборатория";
        private const string CodexRole = "Codex";
        private const string UserRole = "Вы";
        private const string UserCodexRole = "Вы → Codex";
        private static readonly string[] LocalChatExamples =
        {
            "Список", "Статус", "Запусти seed 42 шаги 1000", "Покажи модель", "Останови"
        };
        private static readonly string[] CodexChatExamples =
        {
            "Как идёт обучение?", "Что означает результат оценки?"
        };

        private readonly List<(string Role, string Text)> chatMessages = new List<(string, string)>();
        private readonly List<(string Prompt, string Reply)> codexHistory = new List<(string, string)>();
        private string chatDraft = "", chatSearch = "", chatConfirmation;
        private bool chatCodexMode, chatPicker, chatFocusDraft, chatScrollToEnd;
        private Vector2 chatHistoryScroll, chatPickerScroll;
        private Action chatUiAction;
        private Task<LabChatIntent> chatRequest;
        private CancellationTokenSource chatCancellation;
        private (ExperimentRepository Database, string Experiment, string Run) chatScope;
        private string chatRequestPrompt;
        private LabChatIntent chatProposal;
        private GUIStyle chatCardStyle, chatTurnStyle, chatUserTurnStyle, chatRoleStyle, chatModeHintStyle, chatActiveButtonStyle, chatPickerButtonStyle;

        private bool ChatHasPending => chatRequest != null || chatProposal != null;
        private bool ChatScopeIsCurrent => page == ChatPage && !playbackOpen &&
            ReferenceEquals(chatScope.Database, repository) && chatScope.Experiment == selectedExperiment &&
            chatScope.Run == selectedRun;

        private void NavigateFromSidebar(int target)
        {
            if (page == ChatPage && target != ChatPage)
            {
                chatUiAction = null;
                CancelCodexChat("Запрос или предложенное действие отменено при выходе из чата.");
            }
            if (page != ChatPage && target == ChatPage) chatFocusDraft = true;
            Navigate(target);
        }

        private void DrawChat()
        {
            PrepareChatStyles();
            GUILayout.BeginVertical(GUILayout.ExpandHeight(true));
            DrawChatMode();
            GUILayout.Space(10);
            GUILayout.BeginHorizontal(GUILayout.ExpandHeight(true));
            GUILayout.BeginVertical(chatCardStyle, GUILayout.ExpandWidth(true), GUILayout.ExpandHeight(true));
            DrawChatHistory();
            DrawChatComposer();
            GUILayout.EndVertical();
            GUILayout.Space(12);
            DrawChatSidebar();
            GUILayout.EndHorizontal();
            GUILayout.EndVertical();
        }

        private void PrepareChatStyles()
        {
            if (chatCardStyle != null) return;
            chatCardStyle = new GUIStyle(cardStyle)
            {
                padding = new RectOffset(14, 14, 12, 12), margin = new RectOffset()
            };
            chatTurnStyle = new GUIStyle(chatCardStyle)
            {
                padding = new RectOffset(12, 12, 8, 8), normal = { background = fieldStyle.normal.background }
            };
            chatUserTurnStyle = new GUIStyle(chatTurnStyle) { normal = { background = buttonStyle.normal.background } };
            chatRoleStyle = new GUIStyle(mutedStyle) { fontStyle = FontStyle.Bold, normal = { textColor = accent } };
            chatModeHintStyle = new GUIStyle(mutedStyle) { alignment = TextAnchor.MiddleLeft };
            chatActiveButtonStyle = new GUIStyle(buttonStyle)
            {
                fontStyle = FontStyle.Bold,
                normal = { background = buttonStyle.active.background },
                hover = { background = buttonStyle.active.background }
            };
            chatPickerButtonStyle = new GUIStyle(buttonStyle)
            {
                alignment = TextAnchor.MiddleLeft, wordWrap = true
            };
        }

        private void DrawChatMode()
        {
            GUILayout.BeginHorizontal(chatCardStyle);
            GUI.enabled = !ChatHasPending;
            if (GUILayout.Button(chatCodexMode ? "Команды" : "✓ Команды",
                chatCodexMode ? buttonStyle : chatActiveButtonStyle, GUILayout.Width(120), GUILayout.Height(36)))
                QueueChatAction(() => chatCodexMode = false);
            if (GUILayout.Button(chatCodexMode ? "✓ Codex" : "Codex",
                chatCodexMode ? chatActiveButtonStyle : buttonStyle, GUILayout.Width(104), GUILayout.Height(36)))
                QueueChatAction(() => chatCodexMode = true);
            GUI.enabled = true;
            GUILayout.Space(8);
            GUILayout.Label(chatCodexMode
                ? "В Codex отправляются сообщение, недавние реплики этого режима и сводка выбранного эксперимента."
                : "Команды выполняются локально в Unity и работают без сети.", chatModeHintStyle,
                GUILayout.ExpandWidth(true), GUILayout.Height(36));
            GUILayout.EndHorizontal();
        }

        private void DrawChatHistory()
        {
            GUILayout.BeginHorizontal();
            GUILayout.Label("Диалог", headingStyle, GUILayout.ExpandWidth(true));
            GUI.enabled = chatMessages.Count > 0;
            if (Button("К последнему", GUILayout.Width(128))) chatScrollToEnd = true;
            GUI.enabled = true;
            GUILayout.EndHorizontal();
            GUILayout.Space(6);
            bool scrollToEnd = chatScrollToEnd && Event.current.type == EventType.Repaint;
            if (scrollToEnd) chatHistoryScroll.y = float.MaxValue;
            chatHistoryScroll = GUILayout.BeginScrollView(chatHistoryScroll, GUILayout.ExpandHeight(true));
            if (chatMessages.Count == 0)
                GUILayout.Label(chatCodexMode ? "Задайте вопрос о ваших экспериментах или попросите помочь с запуском."
                    : "Введите команду или выберите пример справа.", textStyle);
            foreach (var entry in chatMessages)
            {
                bool own = entry.Role == UserRole || entry.Role == UserCodexRole;
                GUILayout.BeginHorizontal();
                if (own) GUILayout.Space(40);
                GUILayout.BeginVertical(own ? chatUserTurnStyle : chatTurnStyle, GUILayout.ExpandWidth(true));
                GUILayout.Label(entry.Role, chatRoleStyle);
                GUILayout.Label(entry.Text, textStyle);
                GUILayout.EndVertical();
                if (!own) GUILayout.Space(40);
                GUILayout.EndHorizontal();
                GUILayout.Space(5);
            }
            GUILayout.EndScrollView();
            if (scrollToEnd) chatScrollToEnd = false;
        }

        private void DrawChatComposer()
        {
            GUILayout.Space(6);
            if (chatRequest != null)
            {
                GUILayout.BeginHorizontal(chatTurnStyle);
                GUILayout.Label("Codex отвечает…", textStyle, GUILayout.ExpandWidth(true));
                if (Button("Отменить запрос")) QueueChatAction(() => CancelCodexChat("Запрос к Codex отменён."));
                GUILayout.EndHorizontal();
                GUILayout.Space(6);
            }
            if (chatProposal != null)
            {
                GUILayout.BeginVertical(chatTurnStyle);
                GUILayout.Label("Подтвердите действие Codex", headingStyle);
                GUILayout.Label(chatConfirmation, textStyle);
                GUILayout.BeginHorizontal();
                if (GUILayout.Button("Выполнить", chatActiveButtonStyle)) QueueChatAction(ConfirmChatProposal);
                if (Button("Отменить")) QueueChatAction(() => CancelCodexChat("Предложенное действие отменено."));
                GUILayout.FlexibleSpace();
                GUILayout.EndHorizontal();
                GUILayout.EndVertical();
                GUILayout.Space(6);
            }
            var keyboardEvent = Event.current;
            bool enter = keyboardEvent.type == EventType.KeyDown && GUI.GetNameOfFocusedControl() == ChatInputControl &&
                (keyboardEvent.keyCode == KeyCode.Return || keyboardEvent.keyCode == KeyCode.KeypadEnter);
            if (enter) keyboardEvent.Use();
            GUILayout.BeginHorizontal();
            GUI.enabled = !ChatHasPending;
            GUI.SetNextControlName(ChatInputControl);
            chatDraft = GUILayout.TextField(chatDraft, ChatInputLimit, fieldStyle, GUILayout.ExpandWidth(true), GUILayout.Height(36));
            if (chatDraft.Length == 0 && Event.current.type == EventType.Repaint && GUI.GetNameOfFocusedControl() != ChatInputControl)
            {
                Rect field = GUILayoutUtility.GetLastRect();
                GUI.Label(new Rect(field.x + 9, field.y + 9, field.width - 18, 20),
                    chatCodexMode ? "Напишите сообщение Codex" : "Напишите команду", mutedStyle);
            }
            if (chatFocusDraft && !ChatHasPending && Event.current.type == EventType.Repaint)
            {
                GUI.FocusControl(ChatInputControl);
                chatFocusDraft = false;
            }
            bool canSend = !ChatHasPending && !string.IsNullOrWhiteSpace(chatDraft);
            GUI.enabled = canSend;
            bool clicked = GUILayout.Button("Отправить", chatActiveButtonStyle, GUILayout.Width(112), GUILayout.Height(36));
            GUI.enabled = true;
            GUILayout.EndHorizontal();
            if (canSend && (enter || clicked)) QueueChatAction(SubmitChatDraft);
        }

        private void DrawChatSidebar()
        {
            GUILayout.BeginVertical(chatCardStyle, GUILayout.Width(234), GUILayout.ExpandHeight(true));
            GUILayout.Label("Эксперимент", headingStyle);
            GUILayout.Space(4);
            if (chatPicker) DrawChatExperimentPicker();
            else
            {
                var experiment = experiments.FirstOrDefault(row => Value(row, "id") == selectedExperiment);
                if (experiment == null) GUILayout.Label("Эксперимент не выбран.", mutedStyle);
                else
                {
                    GUILayout.Label(ClipChatText(Value(experiment, "name"), 104), textStyle);
                    GUILayout.Label(Short(selectedExperiment), mutedStyle);
                }
                GUILayout.Space(4);
                if (experiments.Count == 0)
                {
                    if (Button("Создать эксперимент")) QueueChatAction(() => NavigateFromSidebar(1));
                }
                else if (Button(experiment == null ? "Выбрать" : "Сменить"))
                    QueueChatAction(() => { chatPicker = true; chatSearch = ""; chatPickerScroll = Vector2.zero; });
                GUILayout.Space(18);
                GUILayout.Label(chatCodexMode ? "Примеры вопросов" : "Команды", headingStyle);
                GUILayout.Space(3);
                foreach (string example in chatCodexMode ? CodexChatExamples : LocalChatExamples)
                {
                    GUI.enabled = !ChatHasPending;
                    if (GUILayout.Button(example, chatPickerButtonStyle, GUILayout.ExpandWidth(true)))
                        QueueChatAction(() => { chatDraft = example; chatFocusDraft = true; });
                    GUI.enabled = true;
                }
                GUILayout.FlexibleSpace();
                GUILayout.Label("Enter — отправить", mutedStyle);
            }
            GUILayout.EndVertical();
        }

        private void DrawChatExperimentPicker()
        {
            GUILayout.Label("Поиск по названию или ID", mutedStyle);
            chatSearch = GUILayout.TextField(chatSearch, 100, fieldStyle);
            string term = chatSearch.Trim();
            chatPickerScroll = GUILayout.BeginScrollView(chatPickerScroll, GUILayout.ExpandHeight(true));
            bool found = false;
            foreach (var row in experiments)
            {
                string name = Value(row, "name"), id = Value(row, "id");
                if (!ContainsText(name, term) && !ContainsText(id, term)) continue;
                found = true;
                string label = (id == selectedExperiment ? "✓ " : "") + ClipChatText(name, 72) + "\n" + Short(id);
                if (GUILayout.Button(new GUIContent(label, name + " · " + id), chatPickerButtonStyle, GUILayout.ExpandWidth(true)))
                    QueueChatAction(() => SelectChatExperiment(id));
            }
            if (!found) GUILayout.Label("Совпадений нет.", mutedStyle);
            GUILayout.EndScrollView();
            if (Button("Закрыть список")) QueueChatAction(() => chatPicker = false);
        }

        private void SelectChatExperiment(string id)
        {
            if (selectedExperiment != id)
            {
                var settings = repository.LoadExperiment(id);
                CancelCodexChat("Запрос или предложенное действие отменено после смены эксперимента.");
                selectedExperiment = id;
                selectedRun = selectedCheckpoint = null;
                checkpointPage = 0;
                runScroll = Vector2.zero;
                seedText = settings.Seed.ToString(CultureInfo.InvariantCulture);
                Refresh();
            }
            chatPicker = false;
        }

        private void QueueChatAction(Action action)
        {
            if (chatUiAction == null) chatUiAction = action;
        }

        private void SubmitChatDraft()
        {
            if (ChatHasPending || string.IsNullOrWhiteSpace(chatDraft)) return;
            string entered = chatDraft;
            chatDraft = "";
            chatFocusDraft = true;
            SendChatMessage(entered, chatCodexMode);
        }

        private void SendChatMessage(string entered, bool useCodex)
        {
            if (repository == null || ChatHasPending || string.IsNullOrWhiteSpace(entered)) return;
            entered = entered.Trim();
            if (entered.Length > ChatInputLimit)
            {
                AddChatMessage(LabRole, $"Длина сообщения ограничена {ChatInputLimit:N0} символами.");
                return;
            }
            AddChatMessage(useCodex ? UserCodexRole : UserRole, entered);
            try
            {
                if (useCodex)
                {
                    StartCodexChat(entered);
                    return;
                }
                var intent = LabChatCommands.Parse(entered);
                if (intent == null)
                    AddChatMessage(LabRole, "Команда не распознана. Выберите пример или переключитесь на Codex и отправьте вопрос.");
                else
                    AddChatMessage(LabRole, ExecuteChatIntent(intent));
            }
            catch (Exception error) { AddChatMessage(LabRole, error.Message); }
        }

        private void StartCodexChat(string entered)
        {
            var context = new StringBuilder(ClipChatText(ChatContext(), ChatContextLimit));
            if (codexHistory.Count > 0)
            {
                context.AppendLine().AppendLine().AppendLine("Недавние реплики в режиме Codex");
                foreach (var turn in codexHistory)
                {
                    context.AppendLine("Вы: " + ClipChatText(turn.Prompt, CodexHistoryLineLimit));
                    if (turn.Reply.Length > 0) context.AppendLine("Codex: " + ClipChatText(turn.Reply, CodexHistoryLineLimit));
                }
            }
            var cancellation = new CancellationTokenSource();
            try { chatRequest = LabCodexClient.PlanAsync(entered, context.ToString(), cancellation.Token); }
            catch { cancellation.Dispose(); throw; }
            chatCancellation = cancellation;
            chatScope = (repository, selectedExperiment, selectedRun);
            chatRequestPrompt = entered;
        }

        private void UpdateCodexChat()
        {
            if (ChatHasPending && !ChatScopeIsCurrent)
                CancelCodexChat("Запрос или предложенное действие отменено после смены контекста.");
            var action = chatUiAction;
            chatUiAction = null;
            if (page != ChatPage || playbackOpen) return;
            try { action?.Invoke(); }
            catch (Exception error) { AddChatMessage(LabRole, error.Message); }
            if (chatRequest == null || !chatRequest.IsCompleted) return;

            var finished = chatRequest;
            chatRequest = null;
            chatCancellation.Dispose();
            chatCancellation = null;
            string prompt = chatRequestPrompt;
            chatRequestPrompt = null;
            try
            {
                var intent = finished.GetAwaiter().GetResult();
                string reply = intent?.Reply?.Trim();
                if (intent == null) throw new InvalidOperationException("Codex вернул пустой ответ.");
                if (!string.IsNullOrEmpty(reply)) AddChatMessage(CodexRole, reply);
                codexHistory.Add((prompt, reply ?? ""));
                if (codexHistory.Count > CodexHistoryCount) codexHistory.RemoveAt(0);
                switch (intent.Action)
                {
                    case "answer": break;
                    case "list":
                    case "status":
                    case "watch":
                        AddChatMessage(LabRole, ExecuteChatIntent(intent));
                        break;
                    case "start":
                    case "pause":
                    case "resume":
                    case "stop":
                    case "save":
                    case "evaluate":
                        chatConfirmation = DescribeChatIntent(intent);
                        chatProposal = intent;
                        chatScrollToEnd = true;
                        break;
                    default: throw new InvalidOperationException("Codex предложил неизвестную команду.");
                }
                chatFocusDraft = chatProposal == null && !playbackOpen;
            }
            catch (OperationCanceledException) { AddChatMessage(LabRole, "Запрос к Codex отменён."); }
            catch (Exception error) { AddChatMessage(LabRole, error.Message); }
            if (chatProposal == null) chatScope = default;
        }

        private void ConfirmChatProposal()
        {
            if (chatProposal == null) return;
            if (!ChatScopeIsCurrent)
            {
                CancelCodexChat("Предложенное действие отменено после смены контекста.");
                return;
            }
            var confirmed = chatProposal;
            chatProposal = null;
            chatConfirmation = null;
            chatScope = default;
            chatFocusDraft = true;
            AddChatMessage(LabRole, ExecuteChatIntent(confirmed));
        }

        private void CancelCodexChat(string notice = null)
        {
            if (!ChatHasPending) return;
            var previous = chatRequest;
            var cancellation = chatCancellation;
            chatRequest = null;
            chatCancellation = null;
            chatRequestPrompt = null;
            chatProposal = null;
            chatConfirmation = null;
            chatScope = default;
            if (previous != null)
            {
                cancellation.Cancel();
                previous.ContinueWith(finished =>
                {
                    if (finished.IsFaulted) _ = finished.Exception;
                    cancellation.Dispose();
                }, CancellationToken.None, TaskContinuationOptions.ExecuteSynchronously, TaskScheduler.Default);
            }
            if (notice != null) AddChatMessage(LabRole, notice);
        }

        private void ResetChat()
        {
            CancelCodexChat();
            chatScope = default;
            chatMessages.Clear();
            codexHistory.Clear();
            chatDraft = chatSearch = "";
            chatHistoryScroll = chatPickerScroll = Vector2.zero;
            chatCodexMode = chatPicker = chatFocusDraft = chatScrollToEnd = false;
            chatUiAction = null;
        }

        private void OnDisable()
        {
            chatUiAction = null;
            CancelCodexChat();
        }

        private void AddChatMessage(string role, string text)
        {
            if (string.IsNullOrWhiteSpace(text)) return;
            chatMessages.Add((role, ClipChatText(text.Trim(), ChatMessageLimit)));
            if (chatMessages.Count > ChatMessageCount) chatMessages.RemoveAt(0);
            chatScrollToEnd = true;
        }

        private static string ClipChatText(string text, int limit)
        {
            if (string.IsNullOrEmpty(text)) return "";
            if (text.Length <= limit) return text;
            int cut = limit - 1;
            if (char.IsHighSurrogate(text[cut - 1])) cut--;
            return text.Substring(0, cut) + "…";
        }

#if DEVELOPMENT_BUILD || UNITY_EDITOR
        internal void SmokeChatOpen()
        {
            ClosePlayback();
            NavigateFromSidebar(ChatPage);
            chatCodexMode = false;
        }

        internal void SmokeChatSelectExperiment(string id) => SelectChatExperiment(id);
        internal void SmokeChatSend(string entered) => SendChatMessage(entered, false);
        internal void SmokeChatCodexSend(string entered)
        {
            chatCodexMode = true;
            SendChatMessage(entered, true);
        }
        internal bool SmokeChatWaiting => chatRequest != null;
        internal bool SmokeChatHasProposal => chatProposal != null;
        internal void SmokeChatConfirm() => ConfirmChatProposal();
        internal string SmokeChatTranscript => string.Join("\n", chatMessages.Select(entry => entry.Text));
#endif
    }
}
