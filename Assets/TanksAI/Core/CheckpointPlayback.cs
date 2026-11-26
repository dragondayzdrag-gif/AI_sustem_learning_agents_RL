using System;
using System.Globalization;
using System.IO;

namespace TanksAI.Core
{
    internal sealed class CheckpointArenaRules
    {
        private static readonly int[] LegacyActions = { TankEnvironment.UpAction, TankEnvironment.DownAction, TankEnvironment.LeftAction, TankEnvironment.RightAction, TankEnvironment.ShotAction };
        public readonly bool LegacyObservations, OriginalRandomStart, FractionalSpawns, RoundLidar;
        public readonly int GridColumns, GridRows, ObservationSize;

        public CheckpointArenaRules(ExperimentSettings settings, string json, int observationSize, bool roundLidar = false)
        {
            var fields = ExperimentSettings.JsonObjectMembers(json);
            bool explicitGrid = fields.TryGetValue("GridWidth", out string width);
            if (explicitGrid != fields.TryGetValue("GridHeight", out string height))
                throw new InvalidDataException("В checkpoint указан неполный размер сеточного сенсора.");
            GridColumns = explicitGrid ? GridCells(width, settings.GridCellSize) : (int)Math.Ceiling(settings.Width / settings.GridCellSize);
            GridRows = explicitGrid ? GridCells(height, settings.GridCellSize) : (int)Math.Ceiling(settings.Height / settings.GridCellSize);
            int baseSize = settings.Sensor == SensorKind.Coordinates ? 4 : settings.Sensor == SensorKind.AngleDistance ? 2 :
                settings.Sensor == SensorKind.Lidar ? settings.LidarAngles().Length * 2 : GridColumns * GridRows;
            int legacySize = baseSize + (settings.Sensor == SensorKind.AngleDistance ? 1 : 0)
                + (settings.Shooting || (settings.Sensor == SensorKind.Lidar && settings.LidarRotate) ? 4 : 0) + (settings.Shooting ? 1 : 0);
            // Ранний Unity и среда Python L1 записывали разные наблюдения под одной версией checkpoint.
            LegacyObservations = !explicitGrid && !settings.IncludesLidarPosition && observationSize == legacySize;
            if (!LegacyObservations && observationSize != baseSize + 6 + (settings.IncludesLidarPosition ? 2 : 0))
                throw new InvalidDataException("Размер входа сохранённой сети не соответствует известным форматам сенсоров.");
            OriginalRandomStart = LegacyObservations && !fields.ContainsKey(nameof(ExperimentSettings.UsePythonL1Layout)) && !fields.ContainsKey(nameof(ExperimentSettings.RandomTankSpawn));
            FractionalSpawns = !explicitGrid;
            ObservationSize = observationSize;
            RoundLidar = roundLidar;
        }

        public int MapAction(int action) { return LegacyObservations ? LegacyActions[action] : action; }

        private static int GridCells(string size, int cell)
        {
            if (!int.TryParse(size, NumberStyles.None, CultureInfo.InvariantCulture, out int dimension) || dimension < cell || dimension > 8192)
                throw new InvalidDataException("Некорректный размер сеточного сенсора в checkpoint.");
            return dimension / cell;
        }
    }

    public sealed class CheckpointPlayback
    {
        private readonly ExperimentSettings settings;
        private readonly QNetwork network;
        private readonly CheckpointArenaRules arenaRules;
        private readonly float[] observation;
        private TankEnvironment environment;

        public long CheckpointStep { get; }
        public int Seed { get; private set; }
        public int Steps { get { return environment.Steps; } }
        public int StepLimit { get { return settings.EpisodeSteps; } }
        public int Score { get { return environment.Score; } }
        public float Return { get; private set; }
        public int? LastAction { get; private set; }
        public bool Done { get; private set; }
        public bool Terminated { get; private set; }

        internal CheckpointPlayback(ExperimentSettings settings, QNetwork network, long checkpointStep, CheckpointArenaRules arenaRules)
        {
            this.settings = settings;
            this.network = network;
            this.arenaRules = arenaRules;
            CheckpointStep = checkpointStep;
            observation = new float[arenaRules.ObservationSize];
            Start(settings.EvaluationSeed);
        }

        public bool Step()
        {
            if (Done) return false;
            Advance(demonstration: false);
            return true;
        }

        public void AdvanceDemonstration()
        {
            // Итог завершённой сцены остаётся виден до следующего хода.
            if (Done) NextSeed();
            Advance(demonstration: true);
        }

        private void Advance(bool demonstration)
        {
            environment.Observe(observation);
            int action = arenaRules.MapAction(QNetwork.ArgMax(network.Forward(observation)));
            var outcome = demonstration ? environment.StepDemonstration(action) : environment.Step(action);
            LastAction = action;
            Return += outcome.Reward;
            Done = outcome.Done;
            Terminated = outcome.Terminated;
        }

        public void Repeat() { Start(Seed); }
        public void NextSeed() { Start(unchecked(Seed + 1)); }
        public WorldSnapshot Snapshot() { return environment.Snapshot(); }

        private void Start(int seed)
        {
            environment = new TankEnvironment(settings, seed, arenaRules);
            Seed = seed;
            LastAction = null;
            Return = 0;
            Done = false;
            Terminated = false;
        }
    }
}
