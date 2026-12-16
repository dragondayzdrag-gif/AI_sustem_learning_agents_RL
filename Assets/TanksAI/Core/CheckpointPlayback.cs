using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;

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
            LegacyObservations = !settings.LidarOnly && !explicitGrid && !settings.IncludesLidarPosition && observationSize == legacySize;
            int currentSize = settings.LidarOnly ? baseSize : baseSize + 6 + (settings.IncludesLidarPosition ? 2 : 0);
            if (!LegacyObservations && observationSize != currentSize)
                throw new InvalidDataException("Размер входа сохранённой сети не соответствует известным форматам сенсоров.");
            OriginalRandomStart = LegacyObservations && !fields.ContainsKey(nameof(ExperimentSettings.UsePythonL1Layout)) && !fields.ContainsKey(nameof(ExperimentSettings.RandomTankSpawn));
            FractionalSpawns = !settings.LidarOnly && !explicitGrid;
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
        private RandomSource actionRandom;
        private ExperimentSettings layoutOverride;
        private int? overrideLayoutSeed;
        private int actionIndex;

        public long CheckpointStep { get; }
        public int Seed { get; private set; }
        public int Steps { get { return environment.Steps; } }
        public int StepLimit { get { return settings.EpisodeSteps; } }
        public int Score { get { return environment.Score; } }
        public float Return { get; private set; }
        public int? LastAction { get; private set; }
        public bool Done { get; private set; }
        public bool Terminated { get; private set; }
        public float PlaybackTemperature => settings.PlaybackTemperature;
        public int EvaluationActionRepeat => settings.EvaluationActionRepeat;
        public bool LidarOnly => settings.LidarOnly;

        internal CheckpointPlayback(ExperimentSettings settings, QNetwork network, long checkpointStep, CheckpointArenaRules arenaRules)
        {
            this.settings = settings;
            this.network = network;
            this.arenaRules = arenaRules;
            CheckpointStep = checkpointStep;
            observation = new float[arenaRules.ObservationSize];
            SetSeed(settings.EvaluationSeed);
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
            actionIndex = TrainingEngine.EvaluationStepAction(settings, environment, observation, network, actionRandom, actionIndex);
            int action = arenaRules.MapAction(actionIndex);
            var outcome = demonstration ? environment.StepDemonstration(action) : environment.Step(action);
            LastAction = action;
            Return += outcome.Reward;
            Done = outcome.Done;
            Terminated = outcome.Terminated;
        }

        public void Repeat() { SetSeed(Seed); }
        public void NextSeed() { SetSeed(unchecked(Seed + 1)); }
        public void SetSeed(int seed) { Start(seed, layoutOverride, overrideLayoutSeed); }
        public static RandomSource CreateActionRandom(int seed) { return new RandomSource(unchecked(seed ^ (int)0xA511E9B3u)); }
        public WorldSnapshot Snapshot()
        {
            var snapshot = environment.Snapshot();
            if (overrideLayoutSeed.HasValue) snapshot.WallLayoutSeed = overrideLayoutSeed;
            return snapshot;
        }
        public void RestartOnWalls(IEnumerable<WallSpec> walls)
        {
            if (walls == null) throw new ArgumentNullException(nameof(walls));
            RestartOnWalls(walls, null);
        }
        public void RestartOnWallLayout(int mapSeed)
        {
            RestartOnWalls(settings.GenerateWallLayout(mapSeed), mapSeed);
        }
        public void RestartOnSavedWalls() { Start(Seed, null, null); }
        private void RestartOnWalls(IEnumerable<WallSpec> walls, int? mapSeed)
        {
            var copy = settings.Copy();
            copy.RandomizeWalls = false;
            copy.UsePythonL1Layout = false;
            copy.Walls = walls.Take(129).Select(ExperimentSettings.CopyWall).ToList();
            copy.RequireValid();
            Start(Seed, copy, mapSeed);
        }

        private void Start(int seed, ExperimentSettings layout, int? mapSeed)
        {
            environment = new TankEnvironment(layout ?? settings, seed, arenaRules);
            layoutOverride = layout;
            overrideLayoutSeed = mapSeed;
            actionRandom = CreateActionRandom(seed);
            actionIndex = 0;
            Seed = seed;
            LastAction = null;
            Return = 0;
            Done = false;
            Terminated = false;
        }
    }
}
