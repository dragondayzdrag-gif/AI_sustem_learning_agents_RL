using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using TanksAI.Core;

internal static class Program
{
    private static int passed;
    private static string root;
    private static void Assert(bool condition, string message) { if (!condition) throw new Exception(message); }
    private static void Near(double a, double b, double tolerance, string message) { Assert(Math.Abs(a - b) <= tolerance, message + " : " + a + " vs " + b); }
    private static void Test(string name, Action action) { var sw = Stopwatch.StartNew(); action(); Console.WriteLine("PASS " + name + " (" + sw.ElapsedMilliseconds + " ms)"); passed++; }
    private static ExperimentSettings Small()
    {
        return new ExperimentSettings { Name = "Тест ' Unicode", Sensor = SensorKind.Coordinates, HiddenLayers = new[] { 8, 12 }, BatchSize = 8, ReplayCapacity = 128, WarmupSteps = 16, TotalSteps = 500, EnvironmentCount = 2, NStep = 3, EpisodeSteps = 30, EvaluationEpisodes = 2, EvaluationInterval = 0, CheckpointInterval = 100 };
    }
    public static int Main(string[] args)
    {
        root = Path.GetFullPath(Path.Combine("artifacts", "tests-" + DateTime.UtcNow.ToString("yyyyMMdd-HHmmss"))); Directory.CreateDirectory(root);
        try
        {
            Test("settings roundtrip, dimensions, validation", Settings);
            Test("environment seeds, sensors and episodes", EnvironmentTest);
            Test("action policies respect warmup and Python movement exploration", ActionPolicies);
            Test("terminal vs truncated N-step returns", NStep);
            Test("PER sampling and ring overwrite", Replay);
            Test("finite-difference MLP / dueling / noisy gradients", Gradients);
            Test("Adam learns supervised Q targets", Optimizer);
            Test("checkpoint exact continuation incl NoisyNet, replay, Adam", Checkpoint);
            Test("SQLite Unicode, snapshots, import, metrics and checkpoints", Database);
            Test("сравнение запусков, кривые и CSV", () => AnalysisTests.Run(root));
            Test("background run, resume, evaluation isolation", Session);
            Test("остановка, повторный запуск с исходным лимитом и сохранение истории", ResumeStopped);
            Test("прерванный запуск, старый формат лимита и ошибки продолжения", ResumeValidation);
            Test("непрерывный просмотр во время обучения и пауза", LiveDemonstration);
            Test("worker argument parsing", Arguments);
            Test("просмотр сохранённой модели, стратегия оценки и целостность", () => CheckpointPlaybackTests.Run(root));
            Test("команды чата, параметры запуска и выбор эксперимента", ChatCommands);
            Test("ответ Codex, ограничения команд и отмена", LabCodexClientTests.Run);
            Test("Эра Блейма, программы обучения и источники", BlameResearchAgentTests.Run);
            Test("Эра Блейма, парная серия, бюджеты и история", () => BlameCampaignTests.Run(root));
            if (args.Contains("--gpu"))
            {
                Test("OpenCL, сравнение TD и всех градиентов с CPU", GpuGradients);
                Test("OpenCL, смена Double DQN между фазами", GpuPhaseChange);
                Test("продолжение на GPU, устройство в истории и возврат на CPU", GpuContinuation);
                Test("Эра Блейма, обучение на GPU", () => BlameCampaignTests.Run(Path.Combine(root, "gpu"), TrainingDevice.GPU));
            }
            if (args.Contains("--benchmark")) Benchmark();
            if (args.Contains("--learning")) LearningBenchmark();
            Console.WriteLine("ALL " + passed + " TESTS PASSED. Artifacts: " + root); return 0;
        }
        catch (Exception e) { Console.Error.WriteLine(e); return 1; }
    }
    private static void ChatCommands()
    {
        var start = LabChatCommands.Parse("Запусти эксперимент «Лидар seed 7» seed 44 на 10 000 шагов!");
        Assert(start.Action == "start" && start.Target == "Лидар seed 7" && start.Seed == 44 && start.Steps == 10000, "Числа в сообщении и в названии.");
        Assert(LabChatCommands.Parse("запусти эксперимент").Seed == null && LabChatCommands.Parse("статус").Action == "status", "Параметры берутся из выбранного эксперимента.");
        Assert(LabChatCommands.Parse("не запускай эксперимент") == null && LabChatCommands.Parse("как остановить эксперимент?") == null, "Вопрос или отрицание не должны менять состояние.");
        Assert(LabChatCommands.Parse("покажи модель «Лидар»").Target == "Лидар" && LabChatCommands.Parse("запусти оценку").Action == "evaluate", "Просмотр и оценка отличаются от обучения.");
        var rows = new List<Dictionary<string, object>> {
            new Dictionary<string, object> { ["id"] = "1234abcd", ["name"] = "Лидар" },
            new Dictionary<string, object> { ["id"] = "1234dcba", ["name"] = "ЛИДАР" }
        };
        int rejected = 0;
        foreach (var invalid in new[] { "старт seed 0", "старт seed -3", "старт seed 3 seed 4", "старт на 1000000001 шагов", "старт «Лидар» что-то ещё" })
        {
            try { LabChatCommands.Parse(invalid); }
            catch (ArgumentException) { rejected++; }
        }
        foreach (var ambiguous in new[] { "1234", "Лидар", "Чужой", "" })
        {
            try { LabChatCommands.ResolveExperiment(rows, ambiguous, null); }
            catch (ArgumentException) { rejected++; }
        }
        Assert(rejected == 9 && LabChatCommands.ResolveExperiment(rows, "1234a", null) == "1234abcd" &&
            LabChatCommands.ResolveExperiment(rows, "", "1234dcba") == "1234dcba", "Ошибки, неоднозначность и точный выбор.");
    }
    private static void Settings()
    {
        var s = Small(); s.Notes = "Описание 🚀"; s.Shooting = true; s.Sensor = SensorKind.Lidar; s.HiddenLayers = new[] { 8, 16, 12 };
        var restored = ExperimentSettings.FromJson(s.ToJson()); Assert(restored.ToJson() == s.ToJson(), "JSON roundtrip"); Assert(s.ObservationSize == 38, "16 rays * 2 + Python context");
        Assert(s.LidarAngles().Length == 16, "Python mirrored lidar ray count"); Assert(s.EffectiveWalls().Count == 40, "Python L1 wall sequence");
        s.Sensor = SensorKind.Grid; s.GridWidth = 1250; Assert(s.ObservationSize == 12 * 8 + 6, "Python grid uses only full cells plus context");
        s.BatchSize = 1024; Assert(s.Validate().Count > 0, "Invalid batch accepted"); s = Small(); s.LearningRate = float.NaN; Assert(s.Validate().Count > 0, "NaN accepted");
        var legacy = ExperimentSettings.FromJson("{\"Name\":\"Старый эксперимент\",\"Notes\":\"\",\"Seed\":7,\"EpisodeSteps\":27}");
        Assert(legacy.Name == "Старый эксперимент" && legacy.Seed == 7 && legacy.EpisodeSteps == 27 && legacy.UsePythonL1Layout && legacy.TankSprite == 2 && legacy.GridWidth == 1200 && legacy.GridHeight == 800, "Legacy settings defaults");
        var defaults = new ExperimentSettings();
        Assert(legacy.Device == TrainingDevice.CPU && defaults.Device == TrainingDevice.CPU, "Прежние настройки должны выбирать CPU.");
        defaults.Device = TrainingDevice.GPU;
        Assert(defaults.Copy().Device == TrainingDevice.GPU, "Устройство не сохраняется в JSON.");
        defaults.Device = (TrainingDevice)42;
        Assert(defaults.Validate().Count > 0, "Принято неизвестное устройство.");
        Assert(defaults.EpisodeSteps == 25000 && defaults.HitReward == 0 && defaults.CollisionReward == 0, "Python reward/episode defaults");
    }
    private static void EnvironmentTest()
    {
        foreach (SensorKind kind in Enum.GetValues(typeof(SensorKind)))
        {
            var s = Small(); s.UsePythonL1Layout = false; s.Sensor = kind; s.Shooting = true; s.Walls.Add(new WallSpec(400, 200, 8, 200));
            var a = new TankEnvironment(s, 3); var b = new TankEnvironment(s, 3); var x = new float[s.ObservationSize]; var y = new float[x.Length];
            for (int i = 0; i < 400; i++)
            {
                a.Observe(x); b.Observe(y); Assert(x.SequenceEqual(y), "Seed drift"); Assert(x.All(v => ExperimentSettings.Finite(v) && Math.Abs(v) <= 1), "Invalid observation " + kind + ": " + string.Join(",", x.Select(v => v.ToString("F4"))));
                var one = a.Step(i % 5); var two = b.Step(i % 5); Near(one.Reward, two.Reward, 0, "Rewards");
                if (one.Done) { Assert(one.Truncated, "Expected time limit"); a.Reset(); b.Reset(); }
                Assert(a.Tank.X >= 0 && a.Tank.X + a.Tank.W <= s.Width, "Out of bounds");
            }
        }
        var python = new ExperimentSettings { Sensor = SensorKind.Lidar }; var pythonEnvironment = new TankEnvironment(python, 3); var world = pythonEnvironment.Snapshot();
        Assert(world.Walls.Length == 40 && world.Tank.X == 600 && world.Tank.Y == 400 && world.Direction == TankEnvironment.UpAction && world.LidarRays.Length == 16, "Python-compatible L1 reset");
        var expectedAngles = new[] { 0f, 22.5f, -22.5f, 45f, -45f, 67.5f, -67.5f, 90f, -90f, -180f, 202.5f, 157.5f, 225f, 135f, 247.5f, 112.5f };
        Assert(python.LidarAngles().SequenceEqual(expectedAngles), "Python lidar angle order");
        Assert(world.Targets.All(t => t.X == Math.Floor(t.X) && t.Y == Math.Floor(t.Y)), "Python target spawn must use integer coordinates");
        var pythonObservation = new float[python.ObservationSize]; pythonEnvironment.Observe(pythonObservation);
        Assert(pythonObservation.Length == 38 && pythonObservation[32] == 1 && pythonObservation[33] == 0 && pythonObservation[34] == 0 && pythonObservation[35] == 0, "Python Lidar context");
        Assert(world.LidarRays[7].EndX > world.LidarRays[7].StartX && Math.Abs(world.LidarRays[7].EndY - world.LidarRays[7].StartY) < 0.001f, "Positive Python Lidar angle points right");
        Assert(python.BulletSize == 20 && python.FireCooldown == 1, "Python bullet defaults");
        var direction = new ExperimentSettings { UsePythonL1Layout = false, Sensor = SensorKind.Lidar, EpisodeSteps = 10, TargetCount = 1 };
        var directionEnvironment = new TankEnvironment(direction, 9); var start = directionEnvironment.Tank;
        directionEnvironment.Step(TankEnvironment.LeftAction); Assert(directionEnvironment.Tank.X == start.X - direction.MoveSpeed, "Python action 0 must move left");
        directionEnvironment.Reset(); start = directionEnvironment.Tank; directionEnvironment.Step(TankEnvironment.UpAction); Assert(directionEnvironment.Tank.Y == start.Y - direction.MoveSpeed, "Python action 2 must move up");
        var rotating = new ExperimentSettings { UsePythonL1Layout = false, Sensor = SensorKind.Lidar, LidarRotate = true, EpisodeSteps = 10 };
        var rotatingEnvironment = new TankEnvironment(rotating, 11); rotatingEnvironment.Step(TankEnvironment.RightAction); var rotatedRay = rotatingEnvironment.Snapshot().LidarRays[0];
        Assert(rotatedRay.EndX > rotatedRay.StartX && Math.Abs(rotatedRay.EndY - rotatedRay.StartY) < 0.001f, "Rotating lidar must follow tank direction");
        var wallLidar = new ExperimentSettings { UsePythonL1Layout = false, Sensor = SensorKind.Lidar, EpisodeSteps = 10 };
        wallLidar.Walls.Add(new WallSpec(600, 300, 96, 64)); var wallRay = new TankEnvironment(wallLidar, 13).Snapshot().LidarRays[0];
        Near(wallRay.HitKind, 0.6, 0.0001, "Python lidar wall code");
        TankEnvironment.DirectionVector(TankEnvironment.RightAction, out float rightX, out float rightY); TankEnvironment.DirectionVector(TankEnvironment.DownAction, out float downX, out float downY);
        Assert(rightX == 1 && rightY == 0 && downX == 0 && downY == 1, "Python right/down directions");
        Assert(TankEnvironment.RayBox(0, 5, 1, 0, new Box(4, 0, 1, 10), out float distance) && distance == 4, "Swept collision");
        var impossible = Small(); impossible.UsePythonL1Layout = false; impossible.Walls.Add(new WallSpec(0, 0, impossible.Width, impossible.Height));
        bool rejected = false; try { new TankEnvironment(impossible, 1); } catch (InvalidOperationException) { rejected = true; } Assert(rejected, "Crowded layout must fail boundedly");
    }
    private static void ActionPolicies()
    {
        var greedy = Small(); greedy.UsePythonL1Layout = false; greedy.EnvironmentCount = 1; greedy.Sensor = SensorKind.Coordinates;
        greedy.Policy = ActionPolicy.Greedy; greedy.Dueling = false; greedy.HiddenLayers = new[] { 4 }; greedy.WarmupSteps = 100; greedy.NStep = 1; greedy.EpisodeSteps = 200;
        var engine = new TrainingEngine(greedy);
        foreach (var block in engine.Online.ParameterBlocks) Array.Clear(block.Value, 0, block.Value.Length);
        var output = engine.Online.ParameterBlocks[engine.Online.ParameterBlocks.Count - 1];
        output.Value[output.Value.Length - engine.Online.ActionCount + TankEnvironment.RightAction] = 10;
        for (int i = 0; i < 5; i++) { engine.Step(); Assert(engine.Snapshot().Direction == TankEnvironment.RightAction, "Warmup replaced Greedy policy"); }

        var linear = Small(); linear.UsePythonL1Layout = false; linear.EnvironmentCount = 1; linear.Shooting = true; linear.Policy = ActionPolicy.LinearRandom;
        linear.EpsilonStart = linear.EpsilonEnd = 1; linear.NStep = 1; linear.EpisodeSteps = 400; linear.WarmupSteps = 100;
        var movementOnly = new TrainingEngine(linear); for (int i = 0; i < 200; i++) movementOnly.Step();
        var state = new float[linear.ObservationSize]; var next = new float[state.Length]; var rng = new RandomSource(91);
        for (int i = 0; i < 1000; i++) Assert(movementOnly.Replay.Sample(rng, false, 0, 0, 1, state, next).Action < 4, "Python LinearRandom selected shooting");

        linear.Policy = ActionPolicy.EpsilonGreedy; var epsilon = new TrainingEngine(linear); for (int i = 0; i < 200; i++) epsilon.Step();
        bool selectedShot = false; rng = new RandomSource(92);
        for (int i = 0; i < 1000; i++) selectedShot |= epsilon.Replay.Sample(rng, false, 0, 0, 1, state, next).Action == TankEnvironment.ShotAction;
        Assert(selectedShot, "EpsilonGreedy cannot explore shooting action");
    }
    private static void NStep()
    {
        var replay = new ReplayBuffer(8, 1); var n = new NStepAccumulator(3, 1, 0.5f);
        n.Push(new[] { 0f }, 0, 1, new[] { 1f }, false, false, replay);
        n.Push(new[] { 1f }, 0, 2, new[] { 2f }, true, false, replay);
        Assert(replay.Count == 2, "Terminal flush"); var state = new float[1]; var next = new float[1]; var rng = new RandomSource(7);
        for (int i = 0; i < 20; i++) { var t = replay.Sample(rng, false, 0, 0, 1, state, next); Near(t.Reward, 2, 0, "Return"); Near(t.Discount, 0, 0, "Terminal bootstrap"); Near(next[0], 2, 0, "Terminal observation"); }
        replay = new ReplayBuffer(8, 1); n = new NStepAccumulator(3, 1, 0.5f); n.Push(new[] { 0f }, 0, 1, new[] { 7f }, false, true, replay);
        var sample = replay.Sample(rng, false, 0, 0, 1, state, next); Near(sample.Discount, 0.5, 0, "Truncation retains bootstrap"); Near(next[0], 7, 0, "No reset observation leak");
    }
    private static void Replay()
    {
        var r = new ReplayBuffer(4, 1); for (int i = 0; i < 8; i++) r.Add(new[] { (float)i }, i % 4, i, new[] { i + 1f }, 0.9f);
        Assert(r.Count == 4, "Ring count"); r.SetPriority(0, 100); int selected = 0; var rng = new RandomSource(10); var s = new float[1]; var next = new float[1];
        for (int i = 0; i < 1000; i++) { var v = r.Sample(rng, true, 0.6f, 0, 1, s, next); Assert(s[0] >= 4, "Overwritten transition sampled"); Assert(v.Weight > 0 && v.Weight <= 1, "IS weights"); if (v.Index == 0) selected++; }
        Assert(selected > 900, "Priorities do not affect sampling");
    }
    private static void Gradients()
    {
        foreach (bool dueling in new[] { false, true }) foreach (bool noisy in new[] { false, true }) foreach (ActivationKind activation in Enum.GetValues(typeof(ActivationKind)))
        {
            var s = Small(); s.HiddenLayers = new[] { 4, 5 }; s.Dueling = dueling; s.Noisy = noisy; s.Activation = activation;
            var q = new QNetwork(s, new RandomSource(11)); var input = new float[s.ObservationSize]; input[0] = 0.2f; input[1] = 0.4f; input[2] = 0.6f; input[3] = 0.8f; q.ResetNoise(new RandomSource(12), noisy); q.ZeroGradients(); q.Forward(input); q.BackwardAction(2, 1);
            foreach (var block in q.ParameterBlocks) for (int i = 0; i < block.Value.Length; i++)
            {
                float saved = block.Value[i], analytic = block.Gradient[i]; const float delta = 0.001f;
                block.Value[i] = saved + delta; q.ResetNoise(new RandomSource(12), noisy); float plus = q.Forward(input)[2];
                block.Value[i] = saved - delta; q.ResetNoise(new RandomSource(12), noisy); float minus = q.Forward(input)[2];
                block.Value[i] = saved;
                Near(analytic, (plus - minus) / (2 * delta), 0.004, "Gradient " + activation + "/" + dueling + "/" + noisy);
            }
        }
    }
    private static void Optimizer()
    {
        var s = Small(); var q = new QNetwork(s, new RandomSource(8)); var state = new float[s.ObservationSize]; state[0] = 0.1f; state[1] = 0.2f; state[2] = 0.3f; state[3] = 0.4f;
        double before = Math.Abs(q.Forward(state)[1] - 2);
        for (int i = 0; i < 300; i++) { q.ZeroGradients(); float error = q.Forward(state)[1] - 2; q.BackwardAction(1, error); q.Optimize(0.01f, 10); }
        Assert(Math.Abs(q.Forward(state)[1] - 2) < before * 0.01, "Adam failed to fit");
    }
    private static void GpuGradients()
    {
        float maxTd = 0, maxGradient = 0;
        int cases = 0;
        foreach (bool dueling in new[] { false, true })
        foreach (bool noisy in new[] { false, true })
        foreach (bool doubleDqn in new[] { false, true })
        foreach (ActivationKind activation in Enum.GetValues(typeof(ActivationKind)))
        {
            var s = Small();
            s.Device = TrainingDevice.GPU; s.BatchSize = 7; s.HiddenLayers = new[] { 11, 5 };
            s.Dueling = dueling; s.Noisy = noisy; s.DoubleDqn = doubleDqn; s.Activation = activation;
            s.HuberDelta = 0.6f;
            int n = s.BatchSize, d = s.ObservationSize;
            var rng = new RandomSource(193);
            var online = new QNetwork(s, rng); var target = new QNetwork(s, rng);
            online.ResetNoise(rng, noisy); target.ResetNoise(rng, noisy);
            var states = new float[n * d]; var nextStates = new float[n * d]; var actions = new int[n];
            var rewards = new float[n]; var discounts = new float[n]; var weights = new float[n];
            var reference = new float[n]; var errors = new float[n];
            var state = new float[d]; var next = new float[d];
            for (int i = 0; i < n; i++)
            {
                for (int j = 0; j < d; j++)
                {
                    states[i * d + j] = state[j] = rng.Normal();
                    nextStates[i * d + j] = next[j] = rng.Normal();
                }
                actions[i] = i % s.ActionCount; rewards[i] = (i - 3) * 0.5f;
                discounts[i] = i % 3 == 0 ? 0 : 0.92f; weights[i] = (i + 1f) / n;
                var nextQ = target.Forward(next);
                int best = QNetwork.ArgMax(doubleDqn ? online.Forward(next) : nextQ);
                reference[i] = online.Forward(state)[actions[i]] - (rewards[i] + discounts[i] * nextQ[best]);
                float clipped = Math.Max(-s.HuberDelta, Math.Min(s.HuberDelta, reference[i]));
                online.BackwardAction(actions[i], clipped * weights[i] / n);
            }
            var gradients = online.ParameterBlocks.Select(p => (float[])p.Gradient.Clone()).ToArray();
            foreach (var block in online.ParameterBlocks) Array.Fill(block.Gradient, float.NaN);
            using (var gpu = new OpenClBatch(s))
            {
                if (cases++ == 0) Console.WriteLine("OpenCL GPU: " + gpu.DeviceName);
                gpu.Train(online, target, states, nextStates, actions, rewards, discounts, weights, errors);
            }
            for (int i = 0; i < n; i++) maxTd = Math.Max(maxTd, Math.Abs(errors[i] - reference[i]));
            for (int b = 0; b < gradients.Length; b++)
                for (int i = 0; i < gradients[b].Length; i++)
                    maxGradient = Math.Max(maxGradient, Math.Abs(online.ParameterBlocks[b].Gradient[i] - gradients[b][i]));
            Assert(maxTd < 0.00005f && maxGradient < 0.00005f,
                $"Расхождение OpenCL при {activation}, dueling={dueling}, noisy={noisy}, double={doubleDqn}: TD={maxTd}, градиент={maxGradient}");
        }
        Console.WriteLine($"Вариантов: {cases}, максимальные абсолютные отклонения TD={maxTd:G6}, градиент={maxGradient:G6}.");
    }
    private static void GpuPhaseChange()
    {
        var s = Small();
        s.DoubleDqn = false; s.Dueling = false; s.TrainEvery = 1;
        using var cpu = new TrainingEngine(s);
        for (int i = 0; i < s.WarmupSteps - 1; i++) cpu.Step();
        // Расходим online и target до первого обновления, чтобы выбор действия влиял на результат.
        var head = cpu.Online.Layers.Last();
        head.Mean.Value[head.InputSize * head.OutputSize + 1] = 10;
        byte[] checkpoint = cpu.Checkpoint();
        using var unchanged = TrainingEngine.Restore(checkpoint);
        using var gpu = TrainingEngine.Restore(checkpoint);
        gpu.ActivateTrainingDevice(TrainingDevice.GPU);
        cpu.Settings.DoubleDqn = gpu.Settings.DoubleDqn = true;
        cpu.Step(); gpu.Step(); unchanged.Step();
        Assert(Math.Abs(cpu.LastLoss - unchanged.LastLoss) > 0.0001f, "Контрольная выборка не различает две фазы.");
        Near(gpu.LastLoss, cpu.LastLoss, 0.00005, "Переключение Double DQN не применилось на GPU.");
        Assert(gpu.Online.Updates == cpu.Online.Updates && gpu.Replay.Count == cpu.Replay.Count, "При смене фазы потерян прогресс.");
    }
    private static void GpuContinuation()
    {
        string path = Path.Combine(root, "gpu-resume.db");
        using (var repo = new ExperimentRepository(path))
        {
            var s = Small();
            string id = repo.CreateExperiment(s), parent = repo.StartRun(id, s.Seed, "fixture");
            var reference = new TrainingEngine(s);
            for (int i = 0; i < 16; i++) reference.Step();
            repo.SaveCheckpoint(parent, reference);
            repo.Event(parent, "budget", "End step: 20");
            repo.Finish(parent, "stopped", reference.Steps);
            var session = new TrainingSession();
            session.ResumeStopped(path, id, parent, device: TrainingDevice.GPU);
            session.Completion.GetAwaiter().GetResult();
            var gpu = session.Snapshot;
            Assert(gpu.Status == "completed" && gpu.Device == TrainingDevice.GPU && !string.IsNullOrEmpty(gpu.DeviceName) && gpu.DeviceName != "CPU",
                gpu.Error ?? "Запуск не подтвердил устройство GPU.");
            while (reference.Steps < 20) reference.Step();
            Assert(gpu.Steps == 20 && gpu.Updates == reference.Online.Updates && gpu.Updates >= 2, "GPU не выполнил обновление.");
            Near(gpu.Loss, reference.LastLoss, 0.00005, "Ошибка после обновления GPU");
            var runs = repo.Runs(id);
            Assert(runs.Single(r => (string)r["id"] == parent)["training_device"] == null, "У старого запуска появилось событие устройства.");
            var row = runs.Single(r => (string)r["id"] == gpu.RunId);
            Assert((string)row["training_device"] == "GPU", "Не записано устройство GPU.");
            string checkpoint = (string)row["latest_checkpoint_id"];
            using (var restored = repo.LoadCheckpoint(checkpoint))
                Assert(restored.Settings.Device == TrainingDevice.GPU && restored.DeviceName == null, "Открытие снимка инициализировало GPU или потеряло выбор.");
            repo.LoadCheckpointPlayback(checkpoint);
            session.Start(path, id, checkpoint, additionalSteps: 4, device: TrainingDevice.CPU);
            session.Completion.GetAwaiter().GetResult();
            var cpu = session.Snapshot;
            Assert(cpu.Status == "completed" && cpu.Steps == 24 && cpu.Updates > gpu.Updates && cpu.Device == TrainingDevice.CPU && cpu.DeviceName == "CPU",
                cpu.Error ?? "Не удалось продолжить на CPU.");
            row = repo.Runs(id).Single(r => (string)r["id"] == cpu.RunId);
            Assert((string)row["training_device"] == "CPU" && repo.LoadCheckpoint((string)row["latest_checkpoint_id"]).Settings.Device == TrainingDevice.CPU,
                "Смена устройства не сохранилась.");
        }
    }
    private static void Checkpoint()
    {
        var s = Small(); s.Noisy = true; var engine = new TrainingEngine(s); for (int i = 0; i < 91; i++) engine.Step();
        var resumed = TrainingEngine.Restore(engine.Checkpoint());
        for (int i = 0; i < 100; i++) { engine.Step(); resumed.Step(); Near(engine.LastLoss, resumed.LastLoss, 0, "Resume loss drift"); }
        Assert(engine.Checkpoint().SequenceEqual(resumed.Checkpoint()), "Full state diverged after resume");
        var isolated = TrainingEngine.Restore(engine.Checkpoint()); engine.Evaluate();
        for (int i = 0; i < 20; i++) { engine.Step(); isolated.Step(); Near(engine.LastLoss, isolated.LastLoss, 0, "Evaluation changed training RNG or state"); }
    }
    private static void Database()
    {
        string db = Path.Combine(root, "эксперименты.db"), backup = Path.Combine(root, "backup.db"), merge = Path.Combine(root, "merged.db");
        using (var repo = new ExperimentRepository(db))
        {
            var s = Small(); string id = repo.CreateExperiment(s); Assert(repo.LoadExperiment(id).Name == s.Name, "Unicode/quote corruption"); string run = repo.StartRun(id, s.Seed, "test");
            var engine = new TrainingEngine(s); var list = new List<EpisodeRecord>(); engine.EpisodeCompleted += e => list.Add(e); for (int i = 0; i < 80; i++) engine.Step(); engine.Evaluate();
            repo.Flush(run, engine, list, 123.4, "running"); Assert(list.Count == 0, "Flush did not clear records"); string cp = repo.SaveCheckpoint(run, engine); Assert(repo.LoadCheckpoint(cp).Steps == engine.Steps, "Stored checkpoint");
            repo.Finish(run, "completed", engine.Steps); Assert(repo.EpisodeCurve(run, "eval").Count > 0, "Evaluation metrics missing");
            repo.ExportEpisodes(run, Path.Combine(root, "episodes.csv")); repo.Database.Backup(backup);
            Assert((string)repo.Database.Scalar("PRAGMA integrity_check") == "ok", "Integrity");
        }
        using (var repo = new ExperimentRepository(merge)) { repo.Merge(backup); repo.Merge(backup); Assert(repo.Experiments().Count == 1, "Idempotent import"); Assert(repo.Comparison().Count == 1, "Comparison"); }
        bool blocked = false; try { SqliteDatabase.WritablePath(Path.Combine(root, "saves", "bad.db")); } catch (IOException) { blocked = true; } Assert(blocked, "saves write guard");
    }
    private static void Session()
    {
        string path = Path.Combine(root, "session.db"), id;
        using (var r = new ExperimentRepository(path)) id = r.CreateExperiment(Small());
        var session = new TrainingSession(); session.Start(path, id, additionalSteps: 120, codeVersion: "tests"); session.Completion.GetAwaiter().GetResult(); Assert(session.Snapshot.Status == "completed", session.Snapshot.Error ?? "Session did not complete");
        string cp; using (var r = new ExperimentRepository(path)) cp = (string)r.Checkpoints(session.Snapshot.RunId)[0]["id"];
        session.Start(path, id, cp, additionalSteps: 20); session.Completion.GetAwaiter().GetResult(); Assert(session.Snapshot.Steps == 140 && session.Snapshot.Status == "completed", session.Snapshot.Error ?? "Resume budget");
    }
    private static void ResumeStopped()
    {
        string path = Path.Combine(root, "resume.db"), experiment, original, latest;
        var settings = Small();
        using (var repo = new ExperimentRepository(path))
        {
            experiment = repo.CreateExperiment(settings);
            settings.Seed = 137;
            original = repo.StartRun(experiment, settings.Seed, "fixture");
            repo.Event(original, "budget", "End step: 173");
            var engine = new TrainingEngine(settings);
            repo.SaveCheckpoint(original, engine);
            for (int i = 0; i < 61; i++) engine.Step();
            latest = repo.SaveCheckpoint(original, engine);
            repo.Finish(original, "stopped", engine.Steps);
        }

        var first = new TrainingSession();
        using (var repo = new ExperimentRepository(path))
        {
            try
            {
                // Пока БД занята, ставим старт на паузу независимо от планировщика потоков.
                repo.Database.Transaction(() => { first.ResumeStopped(path, experiment, original); first.Pause(true); });
                Assert(System.Threading.SpinWait.SpinUntil(() => first.Snapshot.Status == "paused" || !first.IsRunning, 10000),
                    "Не дождались восстановления.");
                Assert(first.IsRunning && first.Snapshot.Steps == 61 && first.Snapshot.BudgetEnd == 173, first.Snapshot.Error ?? "Потерян шаг или лимит.");
                bool blocked = false;
                try { first.ResumeStopped(path, experiment, original); } catch (InvalidOperationException) { blocked = true; }
                Assert(blocked, "Повторный ввод в той же сессии запустил обучение.");
                ResumeRejected(path, experiment, original, "уже продолжается");
            }
            finally { first.Stop(); first.Completion.GetAwaiter().GetResult(); }
            Assert(first.Snapshot.Status == "stopped", first.Snapshot.Error ?? "Остановка не завершена.");
            var child = repo.Runs(experiment).Single(r => (string)r["id"] == first.Snapshot.RunId);
            Assert((string)child["parent_run_id"] == original && (string)child["parent_checkpoint_id"] == latest,
                "Не выбрано последнее сохранение исходного запуска.");
        }

        var next = new TrainingSession();
        next.ResumeStopped(path, experiment, first.Snapshot.RunId, "resume-test");
        next.Completion.GetAwaiter().GetResult();
        Assert(next.Snapshot.Status == "completed" && next.Snapshot.Steps == 173, next.Snapshot.Error ?? "Лимит должен быть абсолютным.");
        using (var repo = new ExperimentRepository(path))
        {
            var runs = repo.Runs(experiment);
            Assert(runs.Count == 3 && runs.Count(r => (string)r["status"] == "stopped") == 2, "История или число запусков изменились.");
            var child = runs.Single(r => (string)r["id"] == next.Snapshot.RunId);
            Assert((string)child["parent_run_id"] == first.Snapshot.RunId && Convert.ToInt32(child["seed"]) == 137 && (string)child["code_version"] == "resume-test",
                "Не сохранились связь, seed или версия.");
            var reference = repo.LoadCheckpoint(latest);
            // Сессия подписана на эпизоды, поэтому эталон тоже должен учитывать их номера.
            reference.EpisodeCompleted += _ => { };
            while (reference.Steps < 173) reference.Step();
            reference.Evaluate();
            var result = repo.LoadCheckpoint((string)child["latest_checkpoint_id"]);
            Assert(result.Checkpoint().SequenceEqual(reference.Checkpoint()), "Состояние после двух продолжений отличается от непрерывного обучения.");
            ResumeRejected(path, experiment, next.Snapshot.RunId, "остановленный");
        }
    }
    private static void ResumeRejected(string path, string experiment, string run, string expected)
    {
        var session = new TrainingSession();
        session.ResumeStopped(path, experiment, run);
        session.Completion.GetAwaiter().GetResult();
        var state = session.Snapshot;
        Assert(state.Status == "failed" && state.RunId == null && state.Error.Contains(expected) && !state.Error.Contains(path) && !state.Error.Contains("\n"),
            "Ожидался безопасный отказ при попытке продолжения: " + expected);
    }
    private static void ResumeValidation()
    {
        string path = Path.Combine(root, "legacy-resume.db");
        ResumeRejected(path, "missing", "unknown", "недоступна");
        Assert(!File.Exists(path), "Вместо отсутствующей базы создана пустая.");
        using (var repo = new ExperimentRepository(path))
        {
            var settings = Small();
            string experiment = repo.CreateExperiment(settings), other = repo.CreateExperiment(settings);
            string run = repo.StartRun(experiment, settings.Seed, "legacy");
            var engine = new TrainingEngine(settings);
            for (int i = 0; i < 42; i++) engine.Step();
            ResumeRejected(path, experiment, run, "остановленный");
            repo.Finish(run, "interrupted", 52);
            ResumeRejected(path, experiment, run, "нет сохранений");
            string checkpoint = repo.SaveCheckpoint(run, engine);
            ResumeRejected(path, other, run, "выбранном эксперименте");
            var session = new TrainingSession();
            session.ResumeStopped(path, experiment, run);
            session.Completion.GetAwaiter().GetResult();
            Assert(session.Snapshot.Status == "completed" && session.Snapshot.Steps == settings.TotalSteps,
                session.Snapshot.Error ?? "Без события budget нужен лимит из сохранения.");
            repo.Event(run, "budget", "End step: 42");
            ResumeRejected(path, experiment, run, "дополнительные шаги");
            repo.Database.Execute("UPDATE events SET message=? WHERE run_id=? AND kind='budget'", "неверный лимит", run);
            ResumeRejected(path, experiment, run, "лимит шагов");
            repo.Database.Execute("UPDATE events SET message=? WHERE run_id=? AND kind='budget'", "End step: 90", run);
            repo.Database.Execute("UPDATE checkpoints SET sha256=? WHERE id=?", "bad", checkpoint);
            ResumeRejected(path, experiment, run, "целостность");
            Assert(repo.Runs(experiment).Count == 2 && repo.Runs(other).Count == 0, "Ошибочный запрос создал запуск.");
        }
    }
    private static void LiveDemonstration()
    {
        string path = Path.Combine(root, "live-demo.db");
        var settings = Small();
        settings.EpisodeSteps = 2;
        settings.EndOnCapture = false;
        string id;
        using (var repo = new ExperimentRepository(path)) id = repo.CreateExperiment(settings);
        var session = new TrainingSession();
        session.Start(path, id, additionalSteps: 100000);
        try
        {
            session.Watch(true);
            Assert(System.Threading.SpinWait.SpinUntil(() => session.Snapshot.World?.EpisodeSteps > 6, 10000),
                "Демонстрация сбросилась на лимите обучения.");
            var trainingSteps = session.Snapshot.Steps;
            session.PausePreview(true);
            var previous = session.Snapshot;
            Assert(System.Threading.SpinWait.SpinUntil(() =>
            {
                var next = session.Snapshot;
                if (ReferenceEquals(next, previous)) return false;
                bool frozen = ReferenceEquals(next.World, previous.World);
                previous = next;
                return frozen;
            }, 5000), "На паузе кадр арены должен сохраняться между публикациями.");
            int pausedAt = previous.World.EpisodeSteps;
            session.PausePreview(false);
            Assert(System.Threading.SpinWait.SpinUntil(() => session.Snapshot.World?.EpisodeSteps > pausedAt, 5000),
                "После паузы модель должна продолжить прежнюю расстановку.");
            Assert(session.Snapshot.Steps == trainingSteps && session.Paused, "Демонстрация продвинула обучение.");
            session.Watch(false);
            Assert(!session.Watching && session.Paused, "Завершение демонстрации должно вернуть паузу обучения.");
        }
        finally { session.Stop(); session.Completion.GetAwaiter().GetResult(); }
    }
    private static void Arguments()
    {
        var a = WorkerArguments.Parse(new[] { "--db", "example.db", "--experiment", "abc", "--seed", "42", "--steps", "100" }, "fallback.db");
        Assert(a.Database == "example.db" && a.Experiment == "abc" && a.Seed == 42 && a.Steps == 100, "Worker values");
        bool failed = false; try { WorkerArguments.Parse(new[] { "--seed", "-1" }, "a.db"); } catch (ArgumentException) { failed = true; } Assert(failed, "Invalid seed accepted");
    }
    private static void Benchmark()
    {
        var s = new ExperimentSettings { TotalSteps = 4000, EvaluationInterval = 0, EvaluationEpisodes = 1 }; var engine = new TrainingEngine(s); var sw = Stopwatch.StartNew();
        for (int i = 0; i < s.TotalSteps; i++) engine.Step(); sw.Stop();
        string line = "CPU benchmark: " + s.TotalSteps + " steps, " + engine.Online.Updates + " updates, " + (s.TotalSteps / sw.Elapsed.TotalSeconds).ToString("F1") + " steps/s, " + engine.Online.ParameterCount + " parameters";
        Console.WriteLine(line); File.WriteAllText(Path.Combine(root, "benchmark.txt"), line);
    }
    private static void LearningBenchmark()
    {
        var lines = new List<string> { "variant,seed,steps,initial_return,final_return,success_rate,seconds" };
        foreach (bool optimized in new[] { false, true }) foreach (int seed in new[] { 11, 22, 33 })
        {
            var s = new ExperimentSettings
            {
                Name = "Learning regression", Seed = seed, Width = 256, Height = 192, TankSize = 16, TargetSize = 24, MoveSpeed = 16,
                EpisodeSteps = 100, EndOnCapture = true, HiddenLayers = new[] { 32, 32 }, EnvironmentCount = 4,
                BatchSize = 32, ReplayCapacity = 10000, WarmupSteps = 256, TotalSteps = 12000, EpsilonDecaySteps = 9000, LearningRate = 0.001f,
                EvaluationInterval = 0, EvaluationEpisodes = 50, EvaluationSeed = 90001,
                ApproachReward = true, ApproachScale = 0.01f, ApproachMinimum = -16,
                Dueling = optimized, DoubleDqn = optimized, NStep = optimized ? 3 : 1, PrioritizedReplay = optimized
            };
            var engine = new TrainingEngine(s); double before = engine.Evaluate().Average(e => e.Return); var sw = Stopwatch.StartNew();
            for (int i = 0; i < s.TotalSteps; i++) engine.Step(); sw.Stop();
            var results = engine.Evaluate(); double after = results.Average(e => e.Return), success = results.Average(e => e.Success ? 1 : 0);
            string line = string.Join(",", optimized ? "double-dueling-per-n3" : "dqn-uniform-n1", seed, s.TotalSteps, before.ToString("F6", System.Globalization.CultureInfo.InvariantCulture), after.ToString("F6", System.Globalization.CultureInfo.InvariantCulture), success.ToString("F4", System.Globalization.CultureInfo.InvariantCulture), sw.Elapsed.TotalSeconds.ToString("F2", System.Globalization.CultureInfo.InvariantCulture));
            lines.Add(line); Console.WriteLine(line);
            Assert(!double.IsNaN(after) && !float.IsNaN(engine.LastLoss), "Training became non-finite");
        }
        File.WriteAllLines(Path.Combine(root, "learning-benchmark.csv"), lines);
    }
}
