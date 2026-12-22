using System;
using System.Collections.Generic;
using System.IO;

namespace TanksAI.Core
{
    public struct Box
    {
        public float X, Y, W, H;
        public Box(float x, float y, float w, float h) { X = x; Y = y; W = w; H = h; }
        public float CenterX { get { return X + W / 2; } }
        public float CenterY { get { return Y + H / 2; } }
        public bool Intersects(Box b) { return X < b.X + b.W && X + W > b.X && Y < b.Y + b.H && Y + H > b.Y; }
        public void Write(BinaryWriter w) { w.Write(X); w.Write(Y); w.Write(W); w.Write(H); }
        public static Box Read(BinaryReader r) { return new Box(r.ReadSingle(), r.ReadSingle(), r.ReadSingle(), r.ReadSingle()); }
    }
    public struct Projectile
    {
        public Box Body;
        public float Dx, Dy;
    }
    public struct StepResult
    {
        public float Reward;
        public bool Terminated, Truncated;
        public int Captures;
        public bool Done { get { return Terminated || Truncated; } }
    }
    public struct LidarRay
    {
        public float StartX, StartY, EndX, EndY, HitKind;
        public LidarRay(float startX, float startY, float endX, float endY, float hitKind)
        { StartX = startX; StartY = startY; EndX = endX; EndY = endY; HitKind = hitKind; }
    }
    public sealed class WorldSnapshot
    {
        public Box Tank;
        public Box[] Targets, Walls;
        public Projectile[] Bullets;
        public LidarRay[] LidarRays;
        public int Direction, EpisodeSteps, Score, TankSprite, NearestTargetIndex;
        public int? WallLayoutSeed;
        public float Width, Height;
    }
    public sealed class TankEnvironment
    {
        // Индексы действий входят в формат эксперимента и совпадают с Tank(keys=(0,1,2,3,4)) в Python.
        public const int LeftAction = 0, RightAction = 1, UpAction = 2, DownAction = 3, ShotAction = 4;
        private readonly ExperimentSettings settings;
        private readonly CheckpointArenaRules arenaRules;
        private readonly RandomSource rng;
        private readonly float[] lidarAngles;
        private readonly int environmentSeed;
        private readonly int observationSize;
        private readonly Box[] targets;
        private Box[] walls;
        private int wallLayoutIndex = -1;
        private readonly List<Projectile> bullets = new List<Projectile>();
        private Box tank;
        private int direction, cooldown, steps, score;
        private bool ended;
        public Box Tank { get { return tank; } }
        public IReadOnlyList<Box> Targets { get { return targets; } }
        public int Steps { get { return steps; } }
        public int Score { get { return score; } }
        public int? WallLayoutSeed { get; private set; }
        public TankEnvironment(ExperimentSettings settings, int seed) : this(settings, seed, null) { }
        internal TankEnvironment(ExperimentSettings settings, int seed, CheckpointArenaRules arenaRules)
        {
            this.settings = settings; this.arenaRules = arenaRules;
            environmentSeed = seed;
            rng = new RandomSource(seed); lidarAngles = settings.LidarAngles(); observationSize = arenaRules?.ObservationSize ?? settings.ObservationSize;
            if (!settings.RandomizeWalls)
                SetWalls(arenaRules?.OriginalRandomStart == true ? settings.Walls : settings.EffectiveWalls());
            targets = new Box[settings.TargetCount]; Reset(true);
        }
        private void SetWalls(IReadOnlyList<WallSpec> configuredWalls)
        {
            if (walls == null || walls.Length != configuredWalls.Count) walls = new Box[configuredWalls.Count];
            for (int i = 0; i < walls.Length; i++)
            {
                var wall = configuredWalls[i];
                walls[i] = new Box(wall.X, wall.Y, wall.Width, wall.Height);
            }
        }
        private void SetWallLayout(int episodeIndex)
        {
            int layoutSeed = settings.GetWallLayoutSeed(environmentSeed, episodeIndex);
            SetWalls(settings.GenerateWallLayout(layoutSeed));
            wallLayoutIndex = episodeIndex;
            WallLayoutSeed = layoutSeed;
        }
        public void Reset() { Reset(true); }
        public void Reset(bool respawnTargets)
        {
            if (settings.RandomizeWalls && respawnTargets) SetWallLayout(unchecked(wallLayoutIndex + 1));
            if (respawnTargets) Array.Clear(targets, 0, targets.Length);
            bullets.Clear(); steps = score = cooldown = 0; ended = false; direction = UpAction;
            tank = new Box();
            if (arenaRules?.OriginalRandomStart == true)
            {
                direction = arenaRules.MapAction(rng.Next(4));
                tank = Spawn(settings.TankSize, -1);
            }
            else
            {
                var pythonStart = new Box(Math.Min(settings.Width - settings.TankSize, settings.Width * 0.5f), Math.Min(settings.Height - settings.TankSize, settings.Height * 0.5f), settings.TankSize, settings.TankSize);
                tank = settings.RandomTankSpawn || !Free(pythonStart, -1) ? Spawn(settings.TankSize, -1) : pythonStart;
            }
            if (respawnTargets) for (int i = 0; i < targets.Length; i++) targets[i] = Spawn(settings.TargetSize, i);
        }
        private bool Free(Box box, int ignoreTarget)
        {
            if (box.Intersects(tank)) return false;
            for (int i = 0; i < walls.Length; i++) if (box.Intersects(walls[i])) return false;
            for (int i = 0; i < targets.Length; i++) if (i != ignoreTarget && targets[i].W > 0 && box.Intersects(targets[i])) return false;
            return true;
        }
        private Box Spawn(float size, int ignoreTarget)
        {
            for (int i = 0; i < 4096; i++)
            {
                var b = settings.LidarOnly || arenaRules?.FractionalSpawns != true
                    ? SpawnIntegerCandidate(size)
                    : new Box(rng.Uniform(0, settings.Width - size), rng.Uniform(0, settings.Height - size), size, size);
                if (Free(b, ignoreTarget)) return b;
            }
            // Bounded fallback; a crowded arena must report an error, never recurse forever.
            float stride = Math.Max(1, size / 4);
            for (float y = 0; y <= settings.Height - size; y += stride)
                for (float x = 0; x <= settings.Width - size; x += stride)
                { var b = new Box(x, y, size, size); if (Free(b, ignoreTarget)) return b; }
            throw new InvalidOperationException("Нет места для танка или цели. Уменьшите число/размер объектов или уберите стены.");
        }
        private Box SpawnIntegerCandidate(float size)
        {
            // pygame.randint включал обе целые границы; целые позиции также сохраняют пиксельную геометрию исходной среды.
            int maxX = Math.Max(0, (int)Math.Floor(settings.Width - size));
            int maxY = Math.Max(0, (int)Math.Floor(settings.Height - size));
            return new Box(rng.Next(maxX + 1), rng.Next(maxY + 1), size, size);
        }
        private int NearestTarget()
        {
            int best = 0; double dist = double.MaxValue;
            for (int i = 0; i < targets.Length; i++) { double d = Distance(tank, targets[i]); if (d < dist) { dist = d; best = i; } }
            return best;
        }
        private static float Distance(Box a, Box b)
        { float x = a.CenterX - b.CenterX, y = a.CenterY - b.CenterY; return (float)Math.Sqrt(x * x + y * y); }
        public static void DirectionVector(int d, out float dx, out float dy)
        {
            dx = d == LeftAction ? -1 : d == RightAction ? 1 : 0;
            dy = d == UpAction ? -1 : d == DownAction ? 1 : 0;
        }
        public StepResult Step(int action) { return Step(action, limitEpisode: true); }
        internal StepResult StepDemonstration(int action) { return Step(action, limitEpisode: false); }

        private StepResult Step(int action, bool limitEpisode)
        {
            if (ended) throw new InvalidOperationException("Reset is required after episode end.");
            if (action < 0 || action >= settings.ActionCount) throw new ArgumentOutOfRangeException(nameof(action));
            var result = new StepResult { Reward = settings.StepReward };
            Box old = tank, previousTarget = targets[NearestTarget()];
            float distanceBefore = Distance(tank, previousTarget);
            if (cooldown > 0) cooldown--;
            if (action < 4)
            {
                direction = action; DirectionVector(direction, out float dx, out float dy);
                tank.X += dx * settings.MoveSpeed; tank.Y += dy * settings.MoveSpeed;
                bool blocked = tank.X < 0 || tank.Y < 0 || tank.X + tank.W > settings.Width || tank.Y + tank.H > settings.Height;
                var wallTest = arenaRules?.LegacyObservations == true
                    ? new Box(Math.Min(old.X, tank.X), Math.Min(old.Y, tank.Y), old.W + Math.Abs(tank.X - old.X), old.H + Math.Abs(tank.Y - old.Y))
                    : tank;
                for (int i = 0; i < walls.Length; i++) blocked |= wallTest.Intersects(walls[i]);
                if (blocked) { tank = old; result.Reward += settings.CollisionReward; }
            }
            else if (cooldown == 0)
            {
                DirectionVector(direction, out float dx, out float dy);
                float size = settings.BulletSize;
                float x, y;
                if (arenaRules?.LegacyObservations == true)
                {
                    x = tank.CenterX - size / 2 + dx * tank.W / 2;
                    y = tank.CenterY - size / 2 + dy * tank.H / 2;
                }
                else
                {
                    x = direction == RightAction ? tank.X + tank.W + 5 : direction == LeftAction ? tank.X - 5 : tank.X + tank.W / 2;
                    y = direction == DownAction ? tank.Y + tank.H + 5 : direction == UpAction ? tank.Y - 5 : tank.Y + tank.H / 2;
                }
                bullets.Add(new Projectile { Body = new Box(x, y, size, size), Dx = dx, Dy = dy });
                cooldown = settings.FireCooldown; result.Reward += settings.ShotReward;
            }
            if (settings.ApproachReward) result.Reward += Math.Max(settings.ApproachMinimum, distanceBefore - Distance(tank, previousTarget)) * settings.ApproachScale;
            for (int i = 0; i < targets.Length; i++)
                if (tank.Intersects(targets[i])) { result.Reward += settings.CaptureReward; result.Captures++; targets[i] = Spawn(settings.TargetSize, i); }
            for (int i = bullets.Count - 1; i >= 0; i--)
            {
                var b = bullets[i]; float nearest = settings.BulletSpeed; int targetHit = -1; bool hit = false;
                for (int j = 0; j < walls.Length; j++)
                    if (RayBox(b.Body.CenterX, b.Body.CenterY, b.Dx, b.Dy, Expand(walls[j], b.Body.W / 2), out float d) && d <= nearest) { nearest = d; targetHit = -1; hit = true; }
                for (int j = 0; j < targets.Length; j++)
                    if (RayBox(b.Body.CenterX, b.Body.CenterY, b.Dx, b.Dy, Expand(targets[j], b.Body.W / 2), out float d) && (d < nearest || (!hit && d <= nearest))) { nearest = d; targetHit = j; hit = true; }
                if (hit)
                {
                    if (targetHit >= 0) { result.Reward += settings.HitReward; result.Captures++; targets[targetHit] = Spawn(settings.TargetSize, targetHit); }
                    bullets.RemoveAt(i); continue;
                }
                b.Body.X += b.Dx * settings.BulletSpeed; b.Body.Y += b.Dy * settings.BulletSpeed;
                if (b.Body.X + b.Body.W < 0 || b.Body.Y + b.Body.H < 0 || b.Body.X > settings.Width || b.Body.Y > settings.Height) bullets.RemoveAt(i);
                else bullets[i] = b;
            }
            if (steps < int.MaxValue) steps++;
            score = (int)Math.Min((long)score + result.Captures, int.MaxValue);
            result.Terminated = settings.EndOnCapture && result.Captures > 0;
            result.Truncated = limitEpisode && !result.Terminated && steps >= settings.EpisodeSteps;
            if (result.Truncated) result.Reward += settings.TimeoutReward;
            ended = result.Done; return result;
        }
        private static Box Expand(Box b, float margin) { return new Box(b.X - margin, b.Y - margin, b.W + margin * 2, b.H + margin * 2); }
        public static bool RayBox(float x, float y, float dx, float dy, Box box, out float distance)
        {
            float near = 0, far = float.PositiveInfinity;
            bool valid = Slab(x, dx, box.X, box.X + box.W, ref near, ref far) && Slab(y, dy, box.Y, box.Y + box.H, ref near, ref far);
            distance = near; return valid && far >= near;
        }
        private static bool Slab(float origin, float direction, float min, float max, ref float near, ref float far)
        {
            if (Math.Abs(direction) < 1e-8f) return origin >= min && origin <= max;
            float a = (min - origin) / direction, b = (max - origin) / direction;
            near = Math.Max(near, Math.Min(a, b)); far = Math.Min(far, Math.Max(a, b)); return far >= near;
        }
        public void Observe(float[] output)
        {
            if (output.Length != observationSize) throw new ArgumentException("Observation dimension mismatch.");
            if (settings.LidarOnly)
            {
                float baseAngle = LidarBaseAngle();
                for (int i = 0; i < lidarAngles.Length; i++)
                {
                    LidarDirection(baseAngle, lidarAngles[i], out float dx, out float dy);
                    TraceLidar(dx, dy, out float distance, out float kind);
                    output[2 * i] = distance / settings.LidarDistance;
                    output[2 * i + 1] = kind;
                }
                return;
            }
            Box target = targets[NearestTarget()]; int p = 0;
            switch (settings.Sensor)
            {
                case SensorKind.Coordinates:
                    output[p++] = tank.CenterX / settings.Width; output[p++] = tank.CenterY / settings.Height;
                    output[p++] = target.CenterX / settings.Width; output[p++] = target.CenterY / settings.Height; break;
                case SensorKind.AngleDistance:
                    float dx = target.CenterX - tank.CenterX, dy = target.CenterY - tank.CenterY;
                    float d = (float)Math.Sqrt(dx * dx + dy * dy);
                    if (arenaRules?.LegacyObservations == true)
                    {
                        output[p++] = d > 0 ? dx / d : 0;
                        output[p++] = d > 0 ? dy / d : 0;
                        output[p++] = d / (float)Math.Sqrt(settings.Width * settings.Width + settings.Height * settings.Height);
                    }
                    else
                    {
                        output[p++] = (float)Math.Atan2(dy, dx) / (float)Math.PI;
                        output[p++] = Math.Min(1200f, d) / 1200f;
                    }
                    break;
                case SensorKind.Lidar:
                    foreach (var ray in BuildLidarRays())
                    {
                        float rayDx = ray.EndX - ray.StartX, rayDy = ray.EndY - ray.StartY;
                        output[p++] = Math.Min(1f, (float)Math.Sqrt(rayDx * rayDx + rayDy * rayDy) / settings.LidarDistance);
                        output[p++] = ray.HitKind;
                    }
                    break;
                case SensorKind.Grid:
                    int cols = arenaRules?.GridColumns ?? settings.GridWidth / settings.GridCellSize;
                    int rows = arenaRules?.GridRows ?? settings.GridHeight / settings.GridCellSize;
                    for (int x = 0; x < cols; x++) for (int y = 0; y < rows; y++)
                    {
                        var cell = new Box(x * settings.GridCellSize, y * settings.GridCellSize, settings.GridCellSize, settings.GridCellSize); float value = 0;
                        foreach (var t in targets) if (cell.Intersects(t)) value = Math.Max(value, 0.3f);
                        foreach (var w in walls) if (cell.Intersects(w)) value = Math.Max(value, 0.6f);
                        if (cell.Intersects(tank)) value = 1; output[p++] = value;
                    }
                    break;
            }
            bool legacy = arenaRules?.LegacyObservations == true;
            if (!legacy || settings.Shooting || (settings.Sensor == SensorKind.Lidar && settings.LidarRotate))
            {
                output[p++] = direction == UpAction ? 1 : 0;
                output[p++] = direction == DownAction ? 1 : 0;
                output[p++] = direction == LeftAction ? 1 : 0;
                output[p++] = direction == RightAction ? 1 : 0;
            }
            if (legacy)
            {
                if (settings.Shooting) output[p++] = (float)cooldown / settings.FireCooldown;
            }
            else
            {
                float targetDx = target.CenterX - tank.CenterX, targetDy = target.CenterY - tank.CenterY;
                float targetDistance = (float)Math.Sqrt(targetDx * targetDx + targetDy * targetDy);
                output[p++] = (float)Math.Atan2(targetDy, targetDx) / (float)Math.PI;
                output[p++] = Math.Min(1200f, targetDistance) / 1200f;
#if BLAME_TRANSFER
                TransferInputEncoding.Apply(settings, output, targetDx, targetDy, targetDistance);
#endif
                if (settings.IncludesLidarPosition)
                {
                    output[p++] = tank.CenterX / settings.Width;
                    output[p++] = tank.CenterY / settings.Height;
                }
            }
            if (p != output.Length) throw new InvalidOperationException("Observation was written with an unexpected length.");
        }
        private LidarRay[] BuildLidarRays()
        {
            if (settings.Sensor != SensorKind.Lidar) return Array.Empty<LidarRay>();
            float baseAngle = LidarBaseAngle();
            var result = new LidarRay[lidarAngles.Length];
            for (int i = 0; i < lidarAngles.Length; i++)
            {
                LidarDirection(baseAngle, lidarAngles[i], out float rx, out float ry);
                TraceLidar(rx, ry, out float distance, out float kind);
                result[i] = new LidarRay(tank.CenterX, tank.CenterY, tank.CenterX + rx * distance, tank.CenterY + ry * distance, kind);
            }
            return result;
        }
        private float LidarBaseAngle()
        {
            DirectionVector(direction, out float fx, out float fy);
            return settings.LidarRotate ? (float)Math.Atan2(fy, fx) : -(float)Math.PI / 2;
        }
        private void LidarDirection(float baseAngle, float angle, out float dx, out float dy)
        {
            // При просмотре checkpoint из .NET сохраняем его округление угла и направления на Unity Mono.
            bool roundLidar = arenaRules?.RoundLidar == true;
            float radians = roundLidar
                ? RoundToSingle(baseAngle + RoundToSingle(RoundToSingle(angle * (float)Math.PI) / 180f))
                : baseAngle + angle * (float)Math.PI / 180f;
            dx = (float)Math.Cos(radians);
            dy = (float)Math.Sin(radians);
            if (!roundLidar) return;
            dx = RoundToSingle(dx);
            dy = RoundToSingle(dy);
        }
        private static float RoundToSingle(float value) { return BitConverter.Int32BitsToSingle(BitConverter.SingleToInt32Bits(value)); }
        private void TraceLidar(float dx, float dy, out float nearest, out float kind)
        {
            nearest = settings.LidarDistance; kind = 0;
            float edgeX = dx > 1e-7 ? (settings.Width - tank.CenterX) / dx : dx < -1e-7 ? -tank.CenterX / dx : float.PositiveInfinity;
            float edgeY = dy > 1e-7 ? (settings.Height - tank.CenterY) / dy : dy < -1e-7 ? -tank.CenterY / dy : float.PositiveInfinity;
            float edge = Math.Min(edgeX, edgeY);
            if (edge <= nearest) { nearest = edge; kind = 0.3f; }
            foreach (var wall in walls)
                if (RayBox(tank.CenterX, tank.CenterY, dx, dy, wall, out float hit) && hit <= nearest) { nearest = hit; kind = 0.6f; }
            foreach (var target in targets)
                if (RayBox(tank.CenterX, tank.CenterY, dx, dy, target, out float hit) && hit < nearest) { nearest = hit; kind = 1; }
            foreach (var projectile in bullets)
                if (RayBox(tank.CenterX, tank.CenterY, dx, dy, projectile.Body, out float hit) && hit < nearest) { nearest = hit; kind = 0; }
        }
        public WorldSnapshot Snapshot()
        { return new WorldSnapshot { Tank = tank, Targets = (Box[])targets.Clone(), Walls = (Box[])walls.Clone(), Bullets = bullets.ToArray(), LidarRays = BuildLidarRays(), Direction = direction, EpisodeSteps = steps, Score = score, TankSprite = settings.TankSprite, NearestTargetIndex = NearestTarget(), WallLayoutSeed = WallLayoutSeed, Width = settings.Width, Height = settings.Height }; }
        public void Write(BinaryWriter w)
        {
            rng.Write(w); tank.Write(w); w.Write(direction); w.Write(cooldown); w.Write(steps); w.Write(score); w.Write(ended);
            foreach (var t in targets) t.Write(w);
            w.Write(bullets.Count); foreach (var b in bullets) { b.Body.Write(w); w.Write(b.Dx); w.Write(b.Dy); }
            if (settings.RandomizeWalls) w.Write(wallLayoutIndex);
        }
        public void Read(BinaryReader r)
        {
            rng.Read(r); tank = Box.Read(r); direction = r.ReadInt32(); cooldown = r.ReadInt32(); steps = r.ReadInt32(); score = r.ReadInt32(); ended = r.ReadBoolean();
            for (int i = 0; i < targets.Length; i++) targets[i] = Box.Read(r);
            bullets.Clear(); int count = r.ReadInt32(); if (count < 0 || count > 100000) throw new InvalidDataException("Invalid projectile count.");
            for (int i = 0; i < count; i++) bullets.Add(new Projectile { Body = Box.Read(r), Dx = r.ReadSingle(), Dy = r.ReadSingle() });
            if (settings.RandomizeWalls) SetWallLayout(r.ReadInt32());
        }
    }
}
