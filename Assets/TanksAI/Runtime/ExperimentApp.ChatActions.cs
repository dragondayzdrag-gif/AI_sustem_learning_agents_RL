using System;
using System.Collections.Generic;
using System.Linq;
using System.Text;
using TanksAI.Core;

namespace TanksAI.Runtime
{
    public sealed partial class ExperimentApp
    {
        private TrainingSession chatObservedSession;
        private bool chatReportedStart;

        private string ChatContext()
        {
            if (selectedExperiment == null) return "Эксперимент не выбран.";
            var s = repository.LoadExperiment(selectedExperiment);
            var context = new StringBuilder();
            context.AppendLine($"Выбранный эксперимент «{s.Name}», ID {selectedExperiment}.");
            context.AppendLine($"Сенсор {s.Sensor}, входов {s.ObservationSize}, скрытые слои {string.Join(" × ", s.HiddenLayers)}, Dueling {s.Dueling}, Noisy {s.Noisy}, PER {s.PrioritizedReplay}.");
            context.AppendLine($"Seed {s.Seed}, бюджет {s.TotalSteps}, лимит эпизода {s.EpisodeSteps}, скорость обучения {s.LearningRate}, gamma {s.Gamma}, batch {s.BatchSize}. Оценка: {s.EvaluationEpisodes} эпизодов с seed {s.EvaluationSeed}.");
            if (Busy && activeExperiment == selectedExperiment)
            {
                var live = session.Snapshot;
                context.AppendLine($"Текущий запуск в плеере: {RunState(live.Status)}, {live.Steps}/{live.BudgetEnd} шагов.");
            }
            var history = runs.Take(3).ToList();
            var chosen = runs.FirstOrDefault(r => Equals(r["id"], selectedRun));
            if (chosen != null && !history.Contains(chosen)) history.Add(chosen);
            foreach (var row in history)
                context.AppendLine((Equals(row["id"], selectedRun) ? "Выбранный " : "") + ChatRunSummary(row));
            if (history.Count == 0) context.AppendLine("Сохранённых запусков пока нет.");
            return context.ToString();
        }

        private static string RunState(string state)
        {
            switch (state)
            {
                case "starting": return "подготовка";
                case "running": return "идёт обучение";
                case "paused": return "пауза";
                case "checkpoint": return "сохранение";
                case "evaluating": return "оценка";
                case "completed": return "завершён";
                case "stopped": return "остановлен";
                case "interrupted": return "прерван";
                case "failed": return "ошибка";
                default: return state;
            }
        }

        private static string ChatRunSummary(Dictionary<string, object> row)
        {
            string result = $"Запуск {Short((string)row["id"])} · seed {row["seed"]} · {RunState((string)row["status"])} · {row["steps"]:N0} шагов.";
            if (row["eval_return"] != null) result += $" Средняя награда последней оценки {Convert.ToDouble(row["eval_return"]):0.###}.";
            return result;
        }

        private string DescribeChatIntent(LabChatIntent intent)
        {
            if (intent == null) throw new ArgumentException("Команда отсутствует.");
            if (intent.Action != "start" && (intent.Seed.HasValue || intent.Steps.HasValue))
                throw new ArgumentException("Seed и бюджет задаются при запуске нового обучения.");
            switch (intent.Action)
            {
                case "answer": case "list": return "";
                case "status": case "watch": case "start":
                case "pause": case "resume": case "stop": case "save": case "evaluate": break;
                default: throw new ArgumentException("Эта команда лаборатории неизвестна.");
            }
            bool control = intent.Action != "start" && intent.Action != "status" && intent.Action != "watch";
            if (control && !Busy) throw new InvalidOperationException("В этом окне нет активного обучения.");
            if (intent.Action == "start" && Busy) throw new InvalidOperationException("Обучение уже идёт. Команда «статус» покажет прогресс.");
            string fallback = selectedExperiment ?? (Busy && (control || intent.Action == "status") ? activeExperiment : null);
            intent.Target = LabChatCommands.ResolveExperiment(experiments, intent.Target, fallback);
            string name = (string)experiments.First(row => Equals(row["id"], intent.Target))["name"];
            if (intent.Action == "start")
            {
                var profile = repository.LoadExperiment(intent.Target);
                intent.Seed = intent.Seed ?? profile.Seed;
                intent.Steps = intent.Steps ?? profile.TotalSteps;
                if (intent.Seed < 1 || intent.Steps < 1 || intent.Steps > 1000000000)
                    throw new ArgumentException("Нужны положительный seed и бюджет от 1 до 1 000 000 000 шагов.");
                return $"Запустить «{name}» ({Short(intent.Target)}) · seed {intent.Seed} · {intent.Steps:N0} шагов.";
            }
            if (!control) return name;
            if (intent.Target != activeExperiment) throw new InvalidOperationException("В этом окне обучается другой эксперимент. Выберите его, чтобы управлять запуском.");
            var snapshot = session.Snapshot;
            if (snapshot.RunId == null) throw new InvalidOperationException("Запуск готовится. Дождитесь появления его номера.");
            if (intent.RunId != null && intent.RunId != snapshot.RunId) throw new InvalidOperationException("Этот запуск уже сменился. Проверьте статус и повторите команду.");
            intent.RunId = snapshot.RunId;
            string action;
            switch (intent.Action)
            {
                case "pause": action = "Поставить на паузу"; break;
                case "resume": action = "Продолжить обучение"; break;
                case "save": action = "Сохранить модель"; break;
                case "evaluate": action = "Запустить оценку"; break;
                default: action = "Остановить обучение и сохранить модель"; break;
            }
            return $"{action} · «{name}» · запуск {Short(intent.RunId)}.";
        }

        private string ExecuteChatIntent(LabChatIntent intent)
        {
            string description = DescribeChatIntent(intent);
            switch (intent.Action)
            {
                case "answer": return intent.Reply;
                case "list":
                    if (experiments.Count == 0) return "Библиотека пуста. Сначала сохраните профиль во вкладке «Новый эксперимент».";
                    return string.Join("\n", experiments.Take(30).Select(r => $"{Short((string)r["id"])}   {r["name"]}")) +
                        (experiments.Count > 30 ? $"\nПоказаны 30 из {experiments.Count}. Полный список доступен в выборе эксперимента." : "");
                case "start":
                    seedQueue.Clear();
                    Launch(intent.Seed, null, intent.Target, intent.Steps, false);
                    chatObservedSession = session;
                    chatReportedStart = false;
                    return description + " Готовлю запуск. Номер появится после записи в базу.";
                case "status":
                    if (Busy && activeExperiment == intent.Target)
                    {
                        var live = session.Snapshot;
                        return $"«{description}» · запуск {Short(live.RunId)} · {RunState(live.Status)}. Шаги {live.Steps:N0} / {live.BudgetEnd:N0}, эпизоды {live.Episodes:N0}.";
                    }
                    var recent = repository.Runs(intent.Target).FirstOrDefault();
                    return recent == null ? $"У «{description}» пока нет запусков." : $"«{description}» · {ChatRunSummary(recent)}";
                case "watch":
                    var saved = repository.Runs(intent.Target).FirstOrDefault(r => r["latest_checkpoint_id"] is string);
                    if (saved == null) return $"У «{description}» пока нет сохранённых моделей.";
                    OpenPlayback(saved, (string)saved["latest_checkpoint_id"]);
                    return $"Открываю модель «{description}» из запуска {Short((string)saved["id"])}.";
                case "pause": session.Pause(true); return "Запрошена пауза.";
                case "resume": session.Pause(false); return "Запрошено продолжение обучения.";
                case "save": session.Save(); return "Запрошено сохранение модели текущего запуска.";
                case "evaluate": session.Evaluate(); return "Запрошена оценка модели на расстановках из настроек эксперимента.";
                case "stop": seedQueue.Clear(); session.Stop(); return "Запрошена остановка с сохранением модели.";
                default: throw new ArgumentException("Эта команда лаборатории неизвестна.");
            }
        }

        private void ResetChatRun() { chatObservedSession = null; chatReportedStart = false; }

        private void UpdateChatRun()
        {
            var observed = chatObservedSession;
            if (observed == null) return;
            bool running = observed.IsRunning;
            var state = observed.Snapshot;
            if (!chatReportedStart && state.RunId != null)
            {
                AddChatMessage("Лаборатория", $"Создан запуск {state.RunId}. Бюджет {state.BudgetEnd:N0} шагов.");
                chatReportedStart = true;
            }
            if (running) return;
            string summary = $"Запуск {Short(state.RunId)} · {RunState(state.Status)} · {state.Steps:N0} шагов.";
            if (state.Status == "failed" && state.Error != null) summary += " " + state.Error.Split('\n')[0].Trim();
            AddChatMessage("Лаборатория", summary);
            ResetChatRun();
        }
    }
}
