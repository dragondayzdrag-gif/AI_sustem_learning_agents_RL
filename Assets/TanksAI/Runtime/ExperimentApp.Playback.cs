using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Threading;
using System.Threading.Tasks;
using TanksAI.Core;
using UnityEngine;

namespace TanksAI.Runtime
{
    public sealed partial class ExperimentApp
    {
        private const int CheckpointsPerPage = 8;
        private static readonly int[] PlaybackRates = { 4, 12, 30, 60 };
        private static readonly string[] PlaybackActions = { "Влево", "Вправо", "Вверх", "Вниз", "Выстрел" };

        private int checkpointPage, playbackRate = 12;
        private bool playbackOpen, playbackPaused, playbackSensors, playbackDemonstration;
        private float playbackCredit;
        private Vector2 playbackScroll;
        private int playbackNextLayout;
        private bool playbackWallsChanged;
        private string playbackWallsNote;
        private string playbackName, playbackRunId, playbackTrainingSeed, playbackError;
        private CancellationTokenSource playbackCancellation;
        private Task<CheckpointPlayback> playbackLoad;
        private CheckpointPlayback playback;
        private WorldSnapshot playbackWorld;

        private void DrawRunCheckpoints(Dictionary<string, object> run)
        {
            if (checkpoints.Count > 0)
            {
                int pageCount = (checkpoints.Count - 1) / CheckpointsPerPage + 1;
                checkpointPage = Mathf.Clamp(checkpointPage, 0, pageCount - 1);
                GUILayout.Space(8);
                GUILayout.Label($"Сохранения · {checkpoints.Count:N0}", headingStyle);
                if (pageCount > 1)
                {
                    GUILayout.BeginHorizontal();
                    GUI.enabled = checkpointPage > 0;
                    if (Button("Новее")) checkpointPage--;
                    GUI.enabled = true;
                    GUILayout.Label($"{checkpointPage + 1} / {pageCount}", textStyle);
                    GUI.enabled = checkpointPage < pageCount - 1;
                    if (Button("Старее")) checkpointPage++;
                    GUI.enabled = true; GUILayout.EndHorizontal();
                }
                int first = checkpointPage * CheckpointsPerPage;
                for (int i = first; i < Math.Min(first + CheckpointsPerPage, checkpoints.Count); i++)
                {
                    var checkpoint = checkpoints[i];
                    string id = Value(checkpoint, "id");
                    long step = Convert.ToInt64(checkpoint["step"], CultureInfo.InvariantCulture);
                    double mib = Convert.ToInt64(checkpoint["bytes"], CultureInfo.InvariantCulture) / 1048576.0;
                    GUILayout.BeginHorizontal();
                    GUI.backgroundColor = id == selectedCheckpoint ? accent : Color.white;
                    string label = $"{(id == selectedCheckpoint ? "✓ " : "")}Шаг {step:N0} · {mib:N1} МиБ";
                    string utc = Value(checkpoint, "created_utc");
                    bool sameStep = (i > 0 && Equals(checkpoints[i - 1]["step"], step)) ||
                                    (i + 1 < checkpoints.Count && Equals(checkpoints[i + 1]["step"], step));
                    if (sameStep && DateTimeOffset.TryParse(utc, CultureInfo.InvariantCulture, DateTimeStyles.AssumeUniversal, out var saved))
                        label += "\n" + saved.ToLocalTime().ToString("dd.MM.yyyy HH:mm:ss.fff");
                    if (GUILayout.Button(new GUIContent(label, utc + " · " + id), buttonStyle)) selectedCheckpoint = id;
                    GUI.backgroundColor = Color.white;
                    if (Button("Смотреть", GUILayout.Width(96), GUILayout.ExpandHeight(true))) { selectedCheckpoint = id; OpenPlayback(run, id); }
                    GUILayout.EndHorizontal();
                }
                GUI.enabled = !OperationBusy && selectedCheckpoint != null;
                string continueLabel = Value(run, "code_version") == "lidar-rl-import-v1"
                    ? "Начать DQN с выбранных обученных весов"
                    : "Продолжить обучение из выбранного сохранения";
                if (Button(continueLabel)) Safe(() => { seedQueue.Clear(); Launch(null, selectedCheckpoint); });
                GUI.enabled = true;
            }
            if (Button("Отметить зависший запуск прерванным")) Safe(() =>
            {
                repository.MarkInterrupted(selectedRun); message = "Отметка применяется только без heartbeat более 5 минут."; Refresh();
            });
        }

        private void OpenPlayback(Dictionary<string, object> run, string checkpointId)
        {
            ClosePlayback();
            string experimentId = Value(run, "experiment_id");
            var experiment = experiments.First(e => Value(e, "id") == experimentId);
            playbackName = Value(experiment, "name");
            playbackRunId = Value(run, "id");
            playbackTrainingSeed = Value(run, "seed");
            playbackOpen = true;
            playbackPaused = false;
            playbackSensors = true;
            playbackDemonstration = true;
            playbackNextLayout = 1;
            playbackWallsChanged = false;
            playbackWallsNote = null;
            playbackScroll = Vector2.zero;
            playbackCredit = 0;
            if (checkpointId == null)
            {
                playbackError = "У этого запуска пока нет сохранений.";
                return;
            }
            string path = repository.Path;
            playbackCancellation = new CancellationTokenSource();
            var token = playbackCancellation.Token;
            playbackLoad = Task.Run(() =>
            {
                token.ThrowIfCancellationRequested();
                using (var reader = new ExperimentRepository(path, true))
                    return reader.LoadCheckpointPlayback(checkpointId, token);
            }, token);
        }

        private void ClosePlayback()
        {
            if (playbackLoad != null)
            {
                var cancellation = playbackCancellation;
                cancellation.Cancel();
                // Поздний результат старого запроса не попадает на экран. Ресурсы освобождаются после выхода чтения.
                playbackLoad.ContinueWith(finished =>
                {
                    if (finished.IsFaulted) _ = finished.Exception;
                    cancellation.Dispose();
                }, CancellationToken.None, TaskContinuationOptions.ExecuteSynchronously, TaskScheduler.Default);
                playbackLoad = null;
                playbackCancellation = null;
            }
            playbackOpen = false;
            playback = null;
            playbackWorld = null;
            playbackError = null;
        }

        private void UpdatePlayback()
        {
            try
            {
                if (playbackLoad != null)
                {
                    if (!playbackLoad.IsCompleted) return;
                    try { playback = playbackLoad.GetAwaiter().GetResult(); }
                    finally
                    {
                        playbackLoad = null;
                        playbackCancellation.Dispose();
                        playbackCancellation = null;
                    }
                    playbackWorld = playback.Snapshot();
                    return;
                }
                if (playback == null || playbackPaused || (!playbackDemonstration && playback.Done)) return;
                // После задержки кадра проигрываем лишь короткую пачку, чтобы управление оставалось отзывчивым.
                playbackCredit = Math.Min(4f, playbackCredit + Time.unscaledDeltaTime * playbackRate);
                int steps = (int)playbackCredit;
                if (steps == 0) return;
                playbackCredit -= steps;
                for (int i = 0; i < steps && (playbackDemonstration || !playback.Done); i++)
                {
                    if (playbackDemonstration) playback.AdvanceDemonstration(); else playback.Step();
                }
                playbackWorld = playback.Snapshot();
            }
            catch (Exception error) { FailPlayback(error); }
        }

        private void FailPlayback(Exception error)
        {
            playback = null;
            playbackWorld = null;
            playbackError = error.Message;
        }

        private void PausePlayback(bool paused)
        {
            playbackPaused = paused;
            playbackCredit = 0;
        }

        private void StepPlayback()
        {
            if (playback == null || (!playbackDemonstration && playback.Done)) return;
            PausePlayback(true);
            try
            {
                if (playbackDemonstration) playback.AdvanceDemonstration(); else playback.Step();
                playbackWorld = playback.Snapshot();
            }
            catch (Exception error) { FailPlayback(error); }
        }

        private void SetPlaybackDemonstration(bool enabled)
        {
            if (playbackDemonstration == enabled) return;
            playbackDemonstration = enabled;
            if (!enabled && playbackWallsChanged)
            {
                ChangePlaybackWalls(playback.RestartOnSavedWalls, null, false);
                return;
            }
            RestartPlayback(false);
        }

        private void ChangePlaybackWalls(Action restart, string note, bool changed)
        {
            try
            {
                restart();
                playbackWorld = playback.Snapshot();
                playbackCredit = 0;
                playbackWallsChanged = changed;
                playbackWallsNote = note;
            }
            catch (Exception error) { playbackWallsNote = error.Message; }
        }

        private void DrawPlaybackWalls()
        {
            GUILayout.Space(8);
            GUILayout.Label("Стены для демонстрации", mutedStyle);
            if (Button("Переставить стены"))
            {
                int layout = playbackNextLayout++;
                ChangePlaybackWalls(() => playback.RestartOnWallLayout(layout), $"Карта {layout}", true);
            }
            if (Button("Стены из настроек"))
            {
                if (draft.Width != playbackWorld.Width || draft.Height != playbackWorld.Height)
                    playbackWallsNote = $"Нужна арена размером {playbackWorld.Width} × {playbackWorld.Height}.";
                else ChangePlaybackWalls(() => playback.RestartOnWalls(draft.EffectiveWalls()), "Стены из редактора настроек", true);
            }
            if (playbackWallsChanged && Button("Вернуть исходные стены"))
                ChangePlaybackWalls(playback.RestartOnSavedWalls, null, false);
            if (playbackWallsNote != null) GUILayout.Label(playbackWallsNote, textStyle);
        }

        private void SetPlaybackRate(int rate)
        {
            if (!PlaybackRates.Contains(rate)) return;
            playbackRate = rate;
            playbackCredit = 0;
        }

        private void RestartPlayback(bool nextSeed)
        {
            if (playback == null) return;
            try
            {
                if (nextSeed) playback.NextSeed(); else playback.Repeat();
                playbackWorld = playback.Snapshot();
                playbackCredit = 0;
            }
            catch (Exception error) { FailPlayback(error); }
        }

        private void DrawPlayback()
        {
            Paint(new Rect(0, 0, uiWidth, 80), panel);
            if (GUI.Button(new Rect(18, 19, 166, 42), page == ChatPage ? "К чату" : "К экспериментам", buttonStyle))
            {
                ClosePlayback();
                return;
            }
            GUI.Label(new Rect(206, 8, uiWidth - 228, 38), playbackName, titleStyle);
            string weights = playback == null ? "" : $"   ·   Шаг весов {playback.CheckpointStep:N0}";
            GUI.Label(new Rect(207, 48, uiWidth - 230, 25),
                $"Сохранённая модель   ·   Запуск {Short(playbackRunId)}   ·   Seed обучения {playbackTrainingSeed}{weights}", textStyle);
            if (playback == null)
            {
                GUI.Label(new Rect(26, 112, uiWidth - 52, 36), playbackError == null ? "Загрузка модели…" : "Просмотр недоступен", headingStyle);
                if (playbackError != null)
                    GUI.Label(new Rect(26, 154, uiWidth - 52, uiHeight - 182),
                        playbackError + "\n\nВернитесь к экспериментам и выберите другой шаг в списке сохранений.", textStyle);
                return;
            }
            const float sidebar = 284;
            var area = new Rect(16, 96, uiWidth - sidebar - 48, uiHeight - 112);
            if (Event.current.type == EventType.Repaint) DrawWorld(area, playbackWorld, playbackSensors);
            float sidebarX = uiWidth - sidebar - 16;
            Paint(new Rect(sidebarX, area.y, sidebar, area.height), panel);
            GUILayout.BeginArea(new Rect(sidebarX + 16, area.y + 14, sidebar - 32, area.height - 24));
            playbackScroll = GUILayout.BeginScrollView(playbackScroll);
            var episode = playback;
            GUILayout.Label(episode.Done && !playbackDemonstration ? "Эпизод завершён" : playbackPaused ? "Пауза" : "Модель играет", headingStyle);
            GUILayout.Label(episode.PlaybackTemperature > 0 ? $"Выбор по вероятностям · T = {episode.PlaybackTemperature:0.###}" : "Жадная политика", mutedStyle);
            GUILayout.Space(8);
            GUILayout.Label("Режим просмотра", mutedStyle);
            GUILayout.BeginHorizontal();
            GUI.backgroundColor = playbackDemonstration ? accent : Color.white;
            if (Button("Демонстрация")) SetPlaybackDemonstration(true);
            GUI.backgroundColor = !playbackDemonstration ? accent : Color.white;
            if (Button("Оценка")) SetPlaybackDemonstration(false);
            GUI.backgroundColor = Color.white;
            GUILayout.EndHorizontal();
            GUILayout.Label(playbackDemonstration ? "Непрерывный просмотр" : "Оценочный эпизод", mutedStyle);
            GUILayout.Space(12);
            PlaybackValue("Seed расстановки", episode.Seed.ToString());
            PlaybackValue("Шаг эпизода", playbackDemonstration ? $"{episode.Steps:N0}" : $"{episode.Steps:N0} / {episode.StepLimit:N0}");
            PlaybackValue("Счёт · захваты", episode.Score.ToString("N0"));
            PlaybackValue("Сумма наград", episode.Return.ToString("0.###"));
            PlaybackValue("Действие", episode.LastAction.HasValue ? PlaybackActions[episode.LastAction.Value] : "—");
            if (episode.Done) GUILayout.Label(episode.Terminated ? "Цель захвачена" : "Достигнут лимит шагов", textStyle);
            GUILayout.Space(16);
            GUILayout.BeginHorizontal();
            GUI.enabled = playbackDemonstration || !episode.Done;
            if (Button(playbackPaused ? "Продолжить" : "Пауза", GUILayout.Height(38))) PausePlayback(!playbackPaused);
            if (Button("Один шаг", GUILayout.Height(38))) StepPlayback();
            GUI.enabled = true; GUILayout.EndHorizontal();
            GUILayout.Space(8); GUILayout.Label($"Скорость · {playbackRate} шагов/с", mutedStyle);
            GUILayout.BeginHorizontal();
            foreach (int rate in PlaybackRates)
            {
                GUI.backgroundColor = playbackRate == rate ? accent : Color.white;
                if (Button(rate.ToString())) SetPlaybackRate(rate);
            }
            GUI.backgroundColor = Color.white; GUILayout.EndHorizontal();
            GUILayout.Space(16);
            if (Button("Повторить расстановку")) RestartPlayback(false);
            if (Button("Следующая расстановка")) RestartPlayback(true);
            if (episode.LidarOnly && playbackDemonstration) DrawPlaybackWalls();
            if (playbackWorld != null && playbackWorld.LidarRays.Length > 0)
            {
                GUILayout.Space(8);
                if (Button(playbackSensors ? "Скрыть лидары" : "Показать лидары")) playbackSensors = !playbackSensors;
            }
            GUILayout.EndScrollView();
            GUILayout.EndArea();
        }

        private void PlaybackValue(string label, string value)
        {
            GUILayout.BeginHorizontal();
            GUILayout.Label(label, textStyle);
            GUILayout.FlexibleSpace();
            GUILayout.Label(value, textStyle);
            GUILayout.EndHorizontal();
        }

#if DEVELOPMENT_BUILD || UNITY_EDITOR
        internal void SmokeOpenPlayback(string runId, string checkpointId = null)
        {
            page = 0;
            selectedExperiment = repository.RunExperiment(runId);
            selectedRun = runId;
            Refresh();
            var run = runs.First(r => Value(r, "id") == runId);
            OpenPlayback(run, checkpointId ?? run["latest_checkpoint_id"] as string);
        }
        internal CheckpointPlayback SmokePlayback => playback;
        internal string SmokePlaybackError => playbackError;
        internal void SmokePlaybackDemonstration(bool enabled) { SetPlaybackDemonstration(enabled); }
        internal bool SmokePlaybackIsDemonstration => playbackDemonstration;
        internal void SmokePlaybackRate(int rate) { SetPlaybackRate(rate); }
        internal void SmokePausePlayback(bool paused) { PausePlayback(paused); }
        internal void SmokeStepPlayback() { StepPlayback(); }
        internal void SmokeRepeatPlayback() { RestartPlayback(false); }
        internal void SmokeNextPlayback() { RestartPlayback(true); }
        internal void SmokeChangeWalls(int seed) { ChangePlaybackWalls(() => playback.RestartOnWallLayout(seed), $"Карта {seed}", true); }
        internal void SmokeClosePlayback() { ClosePlayback(); }
#endif
    }
}
