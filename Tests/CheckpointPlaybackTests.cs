using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Threading;
using TanksAI.Core;

internal static class CheckpointPlaybackTests
{
    public static void Run(string directory)
    {
        LegacyArena();
        CoreClrLidarCorner();
        Demonstration();
        LidarPositionInputs();
        LidarOnlyInputs();
        RandomizedWallLayouts();
        StochasticPlayback();
        PretrainedInitialization();
        var settings = new ExperimentSettings
        {
            Name = "Просмотр после обучения", Sensor = SensorKind.Lidar, Shooting = true,
            HiddenLayers = new[] { 8, 12 }, Dueling = true, Noisy = true, EpisodeSteps = 30,
            BatchSize = 8, ReplayCapacity = 128, WarmupSteps = 16, EvaluationEpisodes = 2,
            EvaluationSeed = int.MaxValue, UsePythonL1Layout = false, RandomTankSpawn = true
        };
        var engine = new TrainingEngine(settings);
        for (int i = 0; i < 55; i++) engine.Step();
        Assert(engine.Online.Updates > 0, "Модель должна быть обучена до сохранения.");

        string path = Path.Combine(directory, "playback.db");
        string experiment, run, checkpoint, broken;
        using (var repository = new ExperimentRepository(path))
        {
            experiment = repository.CreateExperiment(settings);
            run = repository.StartRun(experiment, settings.Seed, "test");
            Assert(repository.Runs(experiment).Single()["latest_checkpoint_id"] == null, "У нового запуска нет сохранений.");
            broken = repository.SaveCheckpoint(run, engine);
            engine.Step();
            checkpoint = repository.SaveCheckpoint(run, engine);
            Assert((string)repository.Runs(experiment).Single()["latest_checkpoint_id"] == checkpoint, "Должно выбираться последнее сохранение.");
            Assert((string)repository.Checkpoints(run)[0]["id"] == checkpoint, "История должна начинаться с последнего сохранения.");
        }

        using (var repository = new ExperimentRepository(path, readOnly: true))
        {
            var reference = repository.LoadCheckpoint(checkpoint);
            var expected = reference.Evaluate();
            var playback = repository.LoadCheckpointPlayback(checkpoint);
            Assert(playback.Seed == settings.EvaluationSeed && playback.CheckpointStep == reference.Steps, "Используются шаг сохранения и seed оценки.");
            CompareEpisode(playback, settings, reference.Online, expected[0]);
            playback.Repeat();
            Assert(playback.Seed == settings.EvaluationSeed, "Повтор сохраняет seed.");
            CompareEpisode(playback, settings, reference.Online, expected[0]);
            playback.NextSeed();
            Assert(playback.Seed == int.MinValue, "Следующий seed совпадает с диапазоном штатной оценки.");
            CompareEpisode(playback, settings, reference.Online, expected[1]);
            Assert(repository.Runs(experiment).Count == 1 && repository.Checkpoints(run).Count == 2, "Просмотр работает через БД в режиме чтения.");
            using (var cancellation = new CancellationTokenSource())
            {
                cancellation.Cancel();
                Throws<OperationCanceledException>(() => repository.LoadCheckpointPlayback(checkpoint, cancellation.Token));
            }
            Throws<KeyNotFoundException>(() => repository.LoadCheckpointPlayback("нет такого checkpoint"));
        }

        using (var repository = new ExperimentRepository(path))
        {
            var invalid = new byte[] { 1, 2, 3 };
            repository.Database.Execute("UPDATE checkpoints SET payload=? WHERE id=?", invalid, broken);
            var checksumFailure = Throws<InvalidDataException>(() => repository.LoadCheckpointPlayback(broken));
            Assert(checksumFailure.Message.Contains("SHA-256"), "Повреждение обнаруживается до распаковки.");
            repository.Database.Execute("UPDATE checkpoints SET sha256=? WHERE id=?", ExperimentRepository.Hash(invalid), broken);
            Throws<InvalidDataException>(() => repository.LoadCheckpointPlayback(broken));
            repository.Database.Execute("UPDATE checkpoints SET payload=x'',sha256=? WHERE id=?", ExperimentRepository.Hash(Array.Empty<byte>()), broken);
            Throws<InvalidDataException>(() => repository.LoadCheckpointPlayback(broken));
        }
    }

    private static void CoreClrLidarCorner()
    {
        var settings = new ExperimentSettings { Sensor = SensorKind.Lidar, UsePythonL1Layout = false, TargetSize = 4 };
        settings.Walls.Add(new WallSpec(548, 340, 8, 8));
        var checkpoint = new TrainingEngine(settings).Checkpoint();
        var playback = TrainingEngine.RestorePlayback(checkpoint, roundLidar: true, cancellationToken: default);
        var ray = playback.Snapshot().LidarRays[4];
        Assert(ray.HitKind == 0.6f && Math.Abs(ray.EndX - 548) < 0.0001f && Math.Abs(ray.EndY - 348) < 0.0001f,
            "При просмотре .NET-точки луч под 45° должен касаться угла стены.");
    }

    private static void LidarPositionInputs()
    {
        var settings = new ExperimentSettings { Sensor = SensorKind.Lidar, RandomTankSpawn = true };
        int original = settings.ObservationSize;
        var lidar = new float[original];
        new TankEnvironment(settings, 332).Observe(lidar);
        string oldJson = settings.ToJson().Replace("\"LidarPosition\":false,", "");
        Assert(!ExperimentSettings.FromJson(oldJson).LidarPosition, "Старые профили сохраняют исходный формат лидара.");

        settings.LidarPosition = true;
        var restored = ExperimentSettings.FromJson(settings.ToJson());
        Assert(restored.LidarPosition && restored.ObservationSize == original + 2, "Размер сети с положением танка.");
        var arena = new TankEnvironment(restored, 332);
        var observation = new float[restored.ObservationSize];
        arena.Observe(observation);
        Assert(lidar.SequenceEqual(observation.Take(original)) &&
            observation[original] == arena.Tank.CenterX / settings.Width && observation[original + 1] == arena.Tank.CenterY / settings.Height,
            "Координаты добавляются после исходного наблюдения.");
        restored.ReplayCapacity = restored.WarmupSteps = restored.BatchSize;
        var engine = new TrainingEngine(restored);
        var playback = TrainingEngine.RestorePlayback(engine.Checkpoint(), false, default);
        playback.AdvanceDemonstration();
        Assert(playback.Steps == 1, "Проигрывание контрольной точки с расширенным лидаром.");
        restored.Sensor = SensorKind.Coordinates;
        Assert(restored.ObservationSize == 10, "Флаг лидара не меняет размер другого сенсора.");
    }

    private static void PretrainedInitialization()
    {
        var settings = new ExperimentSettings {
            HiddenLayers = new[] { 4 }, Noisy = false, NStep = 1, TrainEvery = 1, GradientSteps = 1,
            BatchSize = 4, WarmupSteps = 4, ReplayCapacity = 64, TargetUpdateInterval = 1000,
            StepReward = 0, CollisionReward = 0, CaptureReward = 0, TimeoutReward = 0, ApproachReward = false
        };
        var engine = new TrainingEngine(settings, network => {
            foreach (var block in network.ParameterBlocks) Array.Clear(block.Value, 0, block.Value.Length);
        });
        for (int i = 0; i < 12; i++) engine.Step();
        Assert(engine.Online.Updates > 0 && engine.LastLoss == 0 &&
            engine.Online.ParameterBlocks.All(block => block.Value.All(v => v == 0)),
            "Целевая сеть должна начинать с тех же загруженных весов, что и основная.");
    }

    private static void LidarOnlyInputs()
    {
        var settings = new ExperimentSettings
        {
            Width = 640, Height = 400, TankSize = 32, TargetSize = 16, UsePythonL1Layout = false,
            LidarOnly = true, LidarLevel = 1, LidarAngle = 10, LidarMirrored = false, LidarDistance = 30
        };
        string oldJson = settings.ToJson().Replace("\"LidarOnly\":true,", "")
            .Replace("\"PlaybackTemperature\":0,", "").Replace("\"RandomizeWalls\":false,", "")
            .Replace("\"WallLayoutSeed\":1,", "").Replace("\"EvaluationActionRepeat\":1,", "");
        var old = ExperimentSettings.FromJson(oldJson);
        Assert(!old.LidarOnly && !old.RandomizeWalls && old.WallLayoutSeed == 1 && old.PlaybackTemperature == 0 &&
            old.EvaluationActionRepeat == 1 && old.ObservationSize == settings.ObservationSize + 6,
            "Старые настройки сохраняют формат входа, стен и оценки.");
        var first = new TankEnvironment(settings, 332);
        var second = new TankEnvironment(settings, 333);
        var firstObservation = new float[settings.ObservationSize];
        var secondObservation = new float[settings.ObservationSize];
        first.Observe(firstObservation);
        second.Observe(secondObservation);
        Assert(settings.ObservationSize == 2 * settings.LidarAngles().Length && !first.Targets.SequenceEqual(second.Targets) &&
            firstObservation.SequenceEqual(secondObservation) && firstObservation.SequenceEqual(new[] { 1f, 0, 1, 0, 1, 0 }),
            "Разные цели вне поля зрения дают одинаковый вход без признаков направления и координат.");

        settings.LidarDistance = 140;
        settings.Walls.Add(new WallSpec(300, 100, 130, 15));
        first = new TankEnvironment(settings, 332);
        first.Observe(firstObservation);
        Assert(firstObservation[1] == 0.6f && Math.Abs(firstObservation[0] - 101f / 140) < 0.000001f,
            "Первый луч кодирует расстояние до видимой стены и тип попадания.");
        Assert(ExperimentSettings.FromJson(settings.ToJson()).LidarOnly &&
            !new CheckpointArenaRules(settings, "{}", settings.ObservationSize).LegacyObservations,
            "Явный режим лидара не использует ранний формат наблюдений такого же размера.");
        settings.LidarPosition = true;
        Throws<ArgumentException>(settings.RequireValid);
        settings.LidarPosition = false;
        settings.Sensor = SensorKind.Coordinates;
        Throws<ArgumentException>(settings.RequireValid);
    }

    private static ExperimentSettings WallLayoutSettings()
    {
        return new ExperimentSettings
        {
            UsePythonL1Layout = false, RandomizeWalls = true, WallLayoutSeed = 1, RandomTankSpawn = true,
            LidarOnly = true, TargetCount = 10, EpisodeSteps = 17, EnvironmentCount = 2, LidarDistance = 3000,
            HiddenLayers = new[] { 8 }, Dueling = false, BatchSize = 8, WarmupSteps = 16, ReplayCapacity = 128,
            Walls = new List<WallSpec>
            {
                new WallSpec(977, 240, 32, 128), new WallSpec(540, 240, 54, 128), new WallSpec(540, 24, 32, 128),
                new WallSpec(54, 240, 32, 128), new WallSpec(200, 120, 32, 300), new WallSpec(540, 500, 320, 128),
                new WallSpec(600, 300, 128, 128)
            }
        };
    }

    private static void RandomizedWallLayouts()
    {
        var settings = WallLayoutSettings();
        var serialized = ExperimentSettings.FromJson(settings.ToJson());
        Assert(serialized.RandomizeWalls && serialized.WallLayoutSeed == settings.WallLayoutSeed,
            "Настройки перестановки стен сохраняются.");
        var layouts = new HashSet<string>();
        var first = new TankEnvironment(settings, 42);
        var second = new TankEnvironment(settings, 42);
        float clearance = settings.TankSize + settings.MoveSpeed;
        for (int episode = 0; episode < 32; episode++)
        {
            var snapshot = first.Snapshot();
            CompareSnapshots(snapshot, second.Snapshot());
            Assert(snapshot.WallLayoutSeed == settings.GetWallLayoutSeed(42, episode), "Очередная карта воспроизводится по индексу эпизода.");
            var regenerated = settings.GenerateWallLayout(snapshot.WallLayoutSeed.Value);
            Assert(regenerated.Select(wall => new Box(wall.X, wall.Y, wall.Width, wall.Height)).SequenceEqual(snapshot.Walls),
                "Показанный seed воспроизводит карту.");
            layouts.Add(string.Join(";", snapshot.Walls.Select(wall => wall.X + "," + wall.Y)));
            for (int i = 0; i < snapshot.Walls.Length; i++)
            {
                var wall = snapshot.Walls[i];
                var shape = settings.Walls[i];
                var buffer = new Box(wall.X - clearance, wall.Y - clearance, wall.W + 2 * clearance, wall.H + 2 * clearance);
                Assert(wall.W == shape.Width && wall.H == shape.Height && buffer.X >= 0 && buffer.Y >= 0 &&
                    buffer.X + buffer.W <= settings.Width && buffer.Y + buffer.H <= settings.Height &&
                    !snapshot.Walls.Take(i).Any(other => buffer.Intersects(other)), "Формы сохраняются, проходы между стенами и границами остаются свободными.");
            }
            first.Reset();
            second.Reset();
        }
        Assert(layouts.Count >= 28, "На учебном профиле разные seed дают разные карты.");

        var engine = new TrainingEngine(settings);
        var originalEpisodeSeeds = new List<int?>();
        engine.EpisodeCompleted += episode => originalEpisodeSeeds.Add(episode.WallLayoutSeed);
        for (int i = 0; i < 73; i++) engine.Step();
        Assert(originalEpisodeSeeds.Count == 4 && originalEpisodeSeeds.All(seed => seed.HasValue) &&
            originalEpisodeSeeds.Distinct().Count() == 4, "Учебные эпизоды передают использованные seed в журнал.");
        originalEpisodeSeeds.Clear();
        var restored = TrainingEngine.Restore(engine.Checkpoint());
        var restoredEpisodeSeeds = new List<int?>();
        restored.EpisodeCompleted += episode => restoredEpisodeSeeds.Add(episode.WallLayoutSeed);
        CompareSnapshots(engine.Snapshot(), restored.Snapshot());
        for (int i = 0; i < 100; i++)
        {
            engine.Step();
            restored.Step();
        }
        Assert(originalEpisodeSeeds.SequenceEqual(restoredEpisodeSeeds) && engine.Checkpoint().SequenceEqual(restored.Checkpoint()),
            "Восстановление сохраняет текущую карту, историю RNG и последующее обучение через смену карт.");
    }

    private static void StochasticPlayback()
    {
        var settings = WallLayoutSettings();
        settings.EpisodeSteps = 40;
        settings.EvaluationEpisodes = 3;
        settings.PlaybackTemperature = 0.5f;
        Assert(ExperimentSettings.FromJson(settings.ToJson()).PlaybackTemperature == settings.PlaybackTemperature,
            "Положительная температура оценки сохраняется.");
        var engine = RightMovingEngine(settings);
        var playback = TrainingEngine.RestorePlayback(engine.Checkpoint(), false, default);
        var episodes = engine.Evaluate();
        Assert(playback.PlaybackTemperature == settings.PlaybackTemperature && playback.LidarOnly,
            "Показ сообщает действующие настройки сохранённой модели.");
        var actions = new int[settings.ActionCount];
        foreach (var expected in episodes)
        {
            Assert(playback.Snapshot().WallLayoutSeed == expected.WallLayoutSeed, "Оценка и показ начинают на одной карте.");
            CompareEpisode(playback, settings, engine.Online, expected, actions);
            playback.NextSeed();
        }
        Assert(actions[TankEnvironment.RightAction] > actions.Sum() / 2 &&
            actions[TankEnvironment.RightAction] < actions.Sum(), "Softmax чаще выбирает высокий Q и выполняет другие действия.");

        settings.EvaluationActionRepeat = 4;
        Assert(ExperimentSettings.FromJson(settings.ToJson()).EvaluationActionRepeat == 4, "Повтор решения сохраняется.");
        engine = RightMovingEngine(settings);
        episodes = engine.Evaluate();
        playback = TrainingEngine.RestorePlayback(engine.Checkpoint(), false, default);
        Assert(playback.EvaluationActionRepeat == 4, "Показ сообщает число физических шагов на решение.");
        foreach (var expected in episodes)
        {
            CompareEpisode(playback, settings, engine.Online, expected);
            playback.NextSeed();
        }

        playback.SetSeed(settings.EvaluationSeed);
        var original = playback.Snapshot();
        const int alternateMap = -127;
        playback.RestartOnWallLayout(alternateMap);
        var alternate = playback.Snapshot();
        Assert(playback.Seed == settings.EvaluationSeed && alternate.WallLayoutSeed == alternateMap &&
            !alternate.Walls.SequenceEqual(original.Walls) && playback.Steps == 0, "Перестановка стен сохраняет модель и seed расстановки объектов.");
        var alternateActions = new List<int?>();
        for (int i = 0; i < 60; i++)
        {
            playback.AdvanceDemonstration();
            alternateActions.Add(playback.LastAction);
        }
        Assert(playback.Steps == 60 && !playback.Done, "Softmax в демонстрации продолжает выбирать действия после лимита оценки.");
        Assert(!Enumerable.Range(1, alternateActions.Count - 1).Any(index => index % 4 != 0 && alternateActions[index] != alternateActions[index - 1]),
            "Демонстрация удерживает решение на протяжении заданного числа физических шагов.");
        playback.Repeat();
        CompareSnapshots(playback.Snapshot(), alternate);
        foreach (int? action in alternateActions)
        {
            playback.AdvanceDemonstration();
            Assert(playback.LastAction == action, "Повтор воспроизводит выбор действий и альтернативную карту.");
        }

        Throws<ArgumentException>(() => playback.RestartOnWalls(new[] { new WallSpec(-1, 0, 8, 8) }));
        Assert(playback.Steps == 60 && playback.Snapshot().WallLayoutSeed == alternateMap, "Некорректная карта не меняет действующий показ.");
        var wall = new WallSpec(150, 200, 32, 128);
        playback.RestartOnWalls(new[] { wall });
        wall.X = 400;
        playback.Repeat();
        Assert(playback.Snapshot().Walls.Single().X == 150, "Показ хранит собственную копию ручной карты.");
        playback.RestartOnSavedWalls();
        CompareSnapshots(playback.Snapshot(), original);
        CompareEpisode(playback, settings, engine.Online, episodes[0]);

        var imported = new TrainingEngine(settings, null, initialSteps: 1234);
        Assert(TrainingEngine.Restore(imported.Checkpoint()).Steps == 1234 &&
            TrainingEngine.RestorePlayback(imported.Checkpoint(), false, default).CheckpointStep == 1234,
            "Шаг начальных весов сохраняется в контрольной точке.");
        Throws<ArgumentOutOfRangeException>(() => new TrainingEngine(settings, null, initialSteps: -1));
    }

    private static void Demonstration()
    {
        var settings = new ExperimentSettings
        {
            UsePythonL1Layout = false, Sensor = SensorKind.Coordinates, Width = 256, Height = 128,
            TankSize = 32, TargetSize = 16, MoveSpeed = 4, EpisodeSteps = 2,
            StepReward = -0.25f, CaptureReward = 5, TimeoutReward = 17,
            EvaluationSeed = 3, EvaluationEpisodes = 1, ReplayCapacity = 64, WarmupSteps = 64,
            HiddenLayers = new[] { 4 }, Dueling = false
        };
        var engine = RightMovingEngine(settings);
        var playback = TrainingEngine.RestorePlayback(engine.Checkpoint(), roundLidar: false, cancellationToken: default);
        var bounded = engine.Evaluate().Single();
        CompareEpisode(playback, settings, engine.Online, bounded);
        Assert(bounded.Length == 2 && bounded.Return == 16.5f && !playback.Terminated,
            "Оценка заканчивается на своём лимите и начисляет награду за тайм-аут.");

        playback.Repeat();
        var initial = playback.Snapshot();
        var referenceSettings = settings.Copy();
        referenceSettings.EpisodeSteps = 50;
        var reference = new TankEnvironment(referenceSettings, playback.Seed);
        float expectedReturn = 0;
        for (int i = 1; i <= 18; i++)
        {
            expectedReturn += reference.Step(TankEnvironment.RightAction).Reward;
            playback.AdvanceDemonstration();
            Assert(playback.Steps == i && playback.Seed == settings.EvaluationSeed && !playback.Done &&
                !playback.Terminated && playback.Return == expectedReturn && playback.LastAction == TankEnvironment.RightAction,
                "Демонстрация проходит учебные лимиты без смены seed и награды за тайм-аут.");
            CompareSnapshots(playback.Snapshot(), reference.Snapshot());
        }
        Assert(playback.Score > 0 && !playback.Snapshot().Targets.SequenceEqual(initial.Targets),
            "Цель захвачена после учебного лимита, набранный счёт сохранён.");
        playback.Repeat();
        CompareSnapshots(playback.Snapshot(), initial);
        Assert(playback.Return == 0 && !playback.LastAction.HasValue, "Повтор очищает итог и начинает ту же расстановку.");
        playback.NextSeed();
        CompareSnapshots(playback.Snapshot(), new TankEnvironment(settings, settings.EvaluationSeed + 1).Snapshot());

        settings.EndOnCapture = true;
        var terminal = TrainingEngine.RestorePlayback(RightMovingEngine(settings).Checkpoint(), roundLidar: false, cancellationToken: default);
        for (int i = 1; i <= 6; i++)
        {
            terminal.AdvanceDemonstration();
            Assert(terminal.Steps == i && terminal.Seed == settings.EvaluationSeed && terminal.Done == (i == 6),
                "Демонстрация заканчивает сцену на захвате цели.");
        }
        Assert(terminal.Terminated && terminal.Score == 1 && terminal.Return == 3.5f && !terminal.Step(),
            "После естественного завершения виден результат финального хода.");

        var next = new TankEnvironment(settings, settings.EvaluationSeed + 1);
        var firstMove = next.Step(TankEnvironment.RightAction);
        terminal.AdvanceDemonstration();
        Assert(terminal.Seed == settings.EvaluationSeed + 1 && terminal.Steps == 1 && terminal.Return == firstMove.Reward && !terminal.Done,
            "Следующий ход начинает новую расстановку и выполняет в ней один ход.");
        CompareSnapshots(terminal.Snapshot(), next.Snapshot());
    }

    private static TrainingEngine RightMovingEngine(ExperimentSettings settings)
    {
        var engine = new TrainingEngine(settings);
        foreach (var block in engine.Online.ParameterBlocks) Array.Clear(block.Value, 0, block.Value.Length);
        var output = engine.Online.ParameterBlocks.Last().Value;
        output[output.Length - settings.ActionCount + TankEnvironment.RightAction] = 1;
        return engine;
    }

    private static void LegacyArena()
    {
        const int seed = 2345;
        var settings = new ExperimentSettings { Sensor = SensorKind.Lidar, TankSize = 48, TargetSize = 48 };
        var earlyRules = new CheckpointArenaRules(settings, "{}", 32);
        var early = new TankEnvironment(settings, seed, earlyRules);
        int[] oldActions = { TankEnvironment.UpAction, TankEnvironment.DownAction, TankEnvironment.LeftAction, TankEnvironment.RightAction };
        var random = new RandomSource(seed);
        int expectedHeading = oldActions[random.Next(oldActions.Length)];
        var expectedTank = new Box(random.Uniform(0, settings.Width - settings.TankSize), random.Uniform(0, settings.Height - settings.TankSize), settings.TankSize, settings.TankSize);
        var snapshot = early.Snapshot();
        Assert(snapshot.Direction == expectedHeading && snapshot.Tank.Equals(expectedTank) && snapshot.Walls.Length == 0, "Первая схема Unity использует случайный поворот и пустой список стен из сохранения.");
        early.Observe(new float[32]);

        settings.Sensor = SensorKind.Coordinates;
        var oldRules = new CheckpointArenaRules(settings, "{\"UsePythonL1Layout\":true,\"RandomTankSpawn\":false}", 4);
        var old = new TankEnvironment(settings, seed, oldRules);
        var before = old.Snapshot();
        var observation = new float[4];
        old.Observe(observation);
        Assert(before.Walls.Length == 40 && Math.Abs(observation[0] - before.Tank.CenterX / settings.Width) < 0.000001f &&
            Math.Abs(observation[2] - before.Targets[0].CenterX / settings.Width) < 0.000001f,
            "Старая координатная модель получает четыре признака без суффикса.");
        for (int i = 0; i < oldActions.Length; i++)
            Assert(oldRules.MapAction(i) == oldActions[i], "Сохранённые индексы действий соответствуют старому порядку направлений.");
        Throws<InvalidDataException>(() => new CheckpointArenaRules(settings, "{\"GridWidth\":1200,\"GridHeight\":800}", 4));
    }

    private static void CompareEpisode(CheckpointPlayback playback, ExperimentSettings settings, QNetwork reference, EpisodeRecord expected, int[] actions = null)
    {
        var environment = new TankEnvironment(settings, playback.Seed);
        var actionRandom = CheckpointPlayback.CreateActionRandom(playback.Seed);
        var observation = new float[settings.ObservationSize];
        Assert(playback.Steps == 0 && playback.Score == 0 && playback.Return == 0 && !playback.LastAction.HasValue && !playback.Done && !playback.Terminated && playback.StepLimit == settings.EpisodeSteps,
            "Новый эпизод начинается с чистого состояния.");
        CompareSnapshots(playback.Snapshot(), environment.Snapshot());
        int expectedAction = 0;
        for (int i = 0; i < expected.Length; i++)
        {
            if (i % settings.EvaluationActionRepeat == 0)
            {
                environment.Observe(observation);
                expectedAction = TrainingEngine.SelectEvaluationAction(settings, observation, reference, actionRandom);
            }
            if (actions != null) actions[expectedAction]++;
            var outcome = environment.Step(expectedAction);
            Assert(playback.Step() && playback.LastAction == expectedAction && playback.Done == outcome.Done && playback.Terminated == outcome.Terminated,
                "При одинаковых весах и наблюдениях должны совпадать действие и состояние эпизода.");
            CompareSnapshots(playback.Snapshot(), environment.Snapshot());
        }
        Assert(playback.Steps == expected.Length && playback.Score == expected.Score && Math.Abs(playback.Return - expected.Return) < 0.000001f,
            "Итоги совпадают со штатной оценкой.");
        Assert(playback.Done && !playback.Step() && playback.Steps == expected.Length, "Последний кадр остаётся виден после завершения эпизода.");
    }

    private static void CompareSnapshots(WorldSnapshot actual, WorldSnapshot expected)
    {
        Assert(actual.EpisodeSteps == expected.EpisodeSteps && actual.Score == expected.Score && actual.Direction == expected.Direction &&
            actual.WallLayoutSeed == expected.WallLayoutSeed &&
            actual.Tank.Equals(expected.Tank) && actual.Targets.SequenceEqual(expected.Targets) && actual.Walls.SequenceEqual(expected.Walls) &&
            actual.Bullets.SequenceEqual(expected.Bullets) && actual.LidarRays.SequenceEqual(expected.LidarRays), "Расхождение снимка арены.");
    }

    private static T Throws<T>(Action action) where T : Exception
    {
        try { action(); }
        catch (T error) { return error; }
        throw new InvalidOperationException("Ожидалась ошибка " + typeof(T).Name);
    }

    private static void Assert(bool condition, string message)
    {
        if (!condition) throw new InvalidOperationException(message);
    }
}
