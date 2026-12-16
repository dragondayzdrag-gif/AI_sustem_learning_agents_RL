using System;
using System.Collections.Generic;
using System.Linq;
using TanksAI.Core;

internal sealed record Wall(float X, float Y, float Width, float Height)
{
    public WallSpec ToSpec() => new(X, Y, Width, Height);
    public Box ToBox() => new(X, Y, Width, Height);
}

internal sealed record StartCase(string Kind, int Seed, int X, int Y, int Direction);
internal sealed record MapCase(string Name, string Family, Wall[] Walls, StartCase[] Starts);
internal sealed record AuditSuite(int Seed, string Profile, MapCase[] Maps)
{
    public static AuditSuite Create(ExperimentSettings settings, int seed)
    {
        var original = settings.EffectiveWalls().Select(wall => new Wall(wall.X, wall.Y, wall.Width, wall.Height)).ToArray();
        if (original.Length != 7 || settings.Width != 1200 || settings.Height != 800 || settings.MoveSpeed != 10
            || settings.TankSize != 96 || settings.TargetSize != 64 || settings.TargetCount != 10)
            throw new ArgumentException("Набор рассчитан на оригинальный размер поля, объектов и семь форм стен.");

        var random = new RandomSource(seed);
        var maps = new List<MapCase> { CreateMap("original", "original", original, random, settings) };
        foreach (string family in new[] { "shifted", "reflected", "relocated", "wall-edge", "alcove" })
        {
            int index = 0;
            for (int attempt = 0; attempt < 256 && index < 4; attempt++)
            {
                Wall[] walls = family == "shifted" || family == "reflected"
                    ? Shift(original, settings, random, family == "reflected", index)
                    : Relocate(original, settings, random, family, index);
                if (walls == null || maps.Any(map => GeometryKey(map.Walls) == GeometryKey(walls)) || !ValidateLayout(settings, walls))
                    continue;
                maps.Add(CreateMap($"{family}-{++index}", family, walls, random, settings));
            }
            if (index != 4)
                throw new InvalidOperationException("Не удалось подготовить четыре карты семейства " + family);
        }
        if (!ValidateLayout(settings, original))
            throw new InvalidOperationException("Исходная карта не прошла проверку проходимости.");
        return new AuditSuite(seed, settings.ToJson(), maps.ToArray());
    }

    public static string GeometryKey(Wall[] walls) => string.Join("|", walls.Select(wall =>
        FormattableString.Invariant($"{wall.X:R},{wall.Y:R},{wall.Width:R},{wall.Height:R}")).Order(StringComparer.Ordinal));

    private static Wall[] Shift(Wall[] original, ExperimentSettings settings, RandomSource random, bool reflect, int index)
    {
        var result = new Wall[original.Length];
        for (int i = 0; i < original.Length; i++)
        {
            Wall wall = original[i];
            float right = settings.Width - wall.Width;
            float bottom = settings.Height - wall.Height;
            float x = reflect && index != 1 ? right - wall.X : wall.X;
            float y = reflect && index != 0 ? bottom - wall.Y : wall.Y;
            result[i] = wall with
            {
                X = Math.Clamp(x + random.Next(115) - 57, 0, right),
                Y = Math.Clamp(y + random.Next(115) - 57, 0, bottom)
            };
        }
        return result;
    }

    private static Wall[] Relocate(Wall[] original, ExperimentSettings settings, RandomSource random, string family, int index)
    {
        var walls = new List<Wall>();
        int edge = random.Next(4);
        var shapes = original.OrderByDescending(wall => wall.Width * wall.Height).ToList();
        if (family == "alcove")
        {
            // Три стороны тупика оставляют разворот и проход шире корпуса.
            int left = 380 + random.Next(171), bottom = 410 + random.Next(150);
            var floor = shapes.Single(wall => wall.Width == 320);
            var tall = shapes.Single(wall => wall.Height == 300);
            var block = shapes.Single(wall => wall.Width == 128);
            var shortWall = shapes.First(wall => wall.Width == 32 && wall.Height == 128);
            walls.Add(floor with { X = left, Y = bottom });
            walls.Add(tall with { X = left - 27, Y = bottom - 196 });
            walls.Add(shortWall with { X = left + 310, Y = bottom - 204 });
            walls.Add(block with { X = left + 239, Y = bottom - 80 });
            foreach (Wall wall in new[] { floor, tall, shortWall, block })
                shapes.Remove(wall);
        }
        foreach (Wall wall in shapes)
        {
            bool placed = false;
            for (int attempt = 0; attempt < 256; attempt++)
            {
                int x = random.Next((int)(settings.Width - wall.Width) + 1);
                int y = random.Next((int)(settings.Height - wall.Height) + 1);
                if (family == "wall-edge" && walls.Count == 0)
                {
                    int gap = random.Next(27);
                    if (edge == 0) x = gap;
                    if (edge == 1) x = (int)(settings.Width - wall.Width) - gap;
                    if (edge == 2) y = gap;
                    if (edge == 3) y = (int)(settings.Height - wall.Height) - gap;
                }
                var next = wall with { X = x, Y = y };
                if (walls.Any(existing => !Separated(next, existing, settings.TankSize + settings.MoveSpeed)))
                    continue;
                walls.Add(next);
                placed = true;
                break;
            }
            if (!placed)
                return null;
        }
        return family != "alcove" ? walls.ToArray() : walls.Select(wall => wall with
        {
            X = (index & 1) == 0 ? wall.X : settings.Width - wall.Width - wall.X,
            Y = (index & 2) == 0 ? wall.Y : settings.Height - wall.Height - wall.Y
        }).ToArray();
    }

    private static bool Separated(Wall first, Wall second, float gap) =>
        first.X + first.Width + gap <= second.X || second.X + second.Width + gap <= first.X ||
        first.Y + first.Height + gap <= second.Y || second.Y + second.Height + gap <= first.Y;

    private static bool ValidateLayout(ExperimentSettings settings, Wall[] walls)
    {
        // Проверяется каждая решётка, соответствующая остаткам целочисленной стартовой позиции.
        var boxes = walls.Select(wall => wall.ToBox()).ToArray();
        int move = (int)settings.MoveSpeed;
        for (int y = 0; y < move; y++)
            for (int x = 0; x < move; x++)
            {
                var reachability = new Reachability(settings, boxes, x, y);
                if (reachability.Reachable != reachability.FreePositions || reachability.Reachable < 3000)
                    return false;
            }
        return true;
    }

    private static MapCase CreateMap(string name, string family, Wall[] walls, RandomSource random, ExperimentSettings settings)
    {
        var starts = new List<StartCase>();
        var boxes = walls.Select(wall => wall.ToBox()).ToArray();
        int right = (int)(settings.Width - settings.TankSize);
        int bottom = (int)(settings.Height - settings.TankSize);
        for (int i = 0; i < 4; i++)
            starts.Add(new StartCase("natural", NextSeed(), 0, 0, 0));

        foreach (var corner in new[] { (X: 0, Y: 0, D: 0), (X: right, Y: 0, D: 2), (X: 0, Y: bottom, D: 3), (X: right, Y: bottom, D: 1) })
        {
            // На карте со стеной у границы смещение внутри углового квадрата сохраняет сложный старт.
            var nearest = Enumerable.Range(0, 129)
                .SelectMany(y => Enumerable.Range(0, 129).Select(x => (X: Math.Abs(corner.X - x), Y: Math.Abs(corner.Y - y))))
                .OrderBy(point => Math.Abs(point.X - corner.X) + Math.Abs(point.Y - corner.Y))
                .FirstOrDefault(point => Reachability.IsFree(settings, boxes, point.X, point.Y), (X: -1, Y: -1));
            if (nearest.Item1 >= 0)
                starts.Add(new StartCase("corner", NextSeed(), nearest.Item1, nearest.Item2, corner.D));
            else
                starts.Add(FindStart("edge", onEdge: true));
        }
        for (int i = 0; i < 4; i++)
            starts.Add(FindStart("near-wall", onEdge: false));
        for (int i = 0; i < 4; i++)
            starts.Add(FindStart("edge", onEdge: true));
        return new MapCase(name, family, walls, starts.ToArray());

        int NextSeed() => unchecked((int)random.NextUInt());

        StartCase FindStart(string kind, bool onEdge)
        {
            for (int attempt = 0; attempt < 8192; attempt++)
            {
                int x = random.Next(right + 1), y = random.Next(bottom + 1);
                bool edge = Math.Min(Math.Min(x, right - x), Math.Min(y, bottom - y)) < settings.MoveSpeed;
                if (edge != onEdge || !Reachability.IsFree(settings, boxes, x, y) ||
                    starts.Any(start => start.Kind != "natural" && start.X == x && start.Y == y))
                    continue;
                var blocked = Enumerable.Range(0, 4).Where(action =>
                {
                    TankEnvironment.DirectionVector(action, out float dx, out float dy);
                    return !Reachability.IsFree(settings, boxes, x + dx * settings.MoveSpeed, y + dy * settings.MoveSpeed);
                }).ToArray();
                if (blocked.Length != 0)
                    return new StartCase(kind, NextSeed(), x, y, blocked[random.Next(blocked.Length)]);
            }
            throw new InvalidOperationException("Не удалось подготовить старт " + kind);
        }
    }
}

internal sealed class Reachability
{
    private readonly int x0, y0, side, stride, width, height;
    private readonly bool[] visited;
    public int Reachable { get; private set; }
    public int FreePositions { get; private set; }

    public Reachability(ExperimentSettings settings, Box[] walls, int startX, int startY)
    {
        side = (int)settings.TankSize;
        stride = (int)settings.MoveSpeed;
        x0 = startX % stride;
        y0 = startY % stride;
        width = ((int)settings.Width - side - x0) / stride + 1;
        height = ((int)settings.Height - side - y0) / stride + 1;
        var free = new bool[width * height];
        visited = new bool[free.Length];
        for (int row = 0; row < height; row++)
            for (int column = 0; column < width; column++)
                if (IsFree(settings, walls, x0 + column * stride, y0 + row * stride))
                {
                    free[row * width + column] = true;
                    FreePositions++;
                }
        int first = (startY - y0) / stride * width + (startX - x0) / stride;
        if (!free[first])
            first = Array.IndexOf(free, true);
        if (first < 0)
            return;

        var queue = new int[FreePositions];
        int read = 0;
        Visit(first);
        while (read < Reachable)
        {
            int index = queue[read++];
            int x = index % width, y = index / width;
            if (x > 0) Visit(index - 1);
            if (x + 1 < width) Visit(index + 1);
            if (y > 0) Visit(index - width);
            if (y + 1 < height) Visit(index + width);
        }

        void Visit(int index)
        {
            if (!free[index] || visited[index])
                return;
            visited[index] = true;
            queue[Reachable++] = index;
        }
    }

    public bool CanCapture(Box target)
    {
        // Строгое пересечение как в Box.Intersects, с учётом возможного касания границ.
        int firstX = Math.Max(0, (int)Math.Floor((target.X - side - x0) / stride) + 1);
        int firstY = Math.Max(0, (int)Math.Floor((target.Y - side - y0) / stride) + 1);
        int lastX = Math.Min(width - 1, (int)Math.Ceiling((target.X + target.W - x0) / stride) - 1);
        int lastY = Math.Min(height - 1, (int)Math.Ceiling((target.Y + target.H - y0) / stride) - 1);
        for (int y = firstY; y <= lastY; y++)
            for (int x = firstX; x <= lastX; x++)
                if (visited[y * width + x])
                    return true;
        return false;
    }

    public static bool IsFree(ExperimentSettings settings, Box[] walls, float x, float y)
    {
        float size = settings.TankSize;
        if (x < 0 || y < 0 || x + size > settings.Width || y + size > settings.Height)
            return false;
        var body = new Box(x, y, size, size);
        foreach (Box wall in walls)
            if (body.Intersects(wall))
                return false;
        return true;
    }
}
