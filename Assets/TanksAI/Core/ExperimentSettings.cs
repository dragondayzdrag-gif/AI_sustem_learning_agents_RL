using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Runtime.Serialization.Json;
using System.Text;

namespace TanksAI.Core
{
    [AttributeUsage(AttributeTargets.Field)]
    public sealed class SettingAttribute : Attribute
    {
        public readonly string Group, Label, Help;
        public readonly double Min, Max;
        public SettingAttribute(string group, string label, string help, double min = -1e9, double max = 1e9)
        { Group = group; Label = label; Help = help; Min = min; Max = max; }
    }
    public enum SensorKind { Coordinates, AngleDistance, Lidar, Grid }
    public enum ActionPolicy { EpsilonGreedy, Greedy, FixedRandom, LinearRandom, Softmax }
    public enum ActivationKind { Relu, LeakyRelu, Tanh }
    public enum TrainingDevice { CPU, GPU }
    [Serializable]
    public sealed class WallSpec
    {
        public float X, Y, Width, Height;
        public WallSpec() { }
        public WallSpec(float x, float y, float w, float h) { X = x; Y = y; Width = w; Height = h; }
    }
    [Serializable]
    public sealed class ExperimentSettings
    {
        public const int CurrentVersion = 1;
        public int SchemaVersion = CurrentVersion;
        [Setting("Эксперимент", "Название", "Уникальный идентификатор создаётся автоматически.")]
        public string Name = "Новый эксперимент";
        [Setting("Эксперимент", "Описание", "Гипотеза эксперимента и примечания.")]
        public string Notes = "";
        [Setting("Эксперимент", "Seed", "Начальное состояние генераторов. Сервер может переопределить seed запуска.", 1, int.MaxValue)]
        public int Seed = 42;
        [Setting("Эксперимент", "Шагов обучения", "Общее число переходов по всем средам.", 1, 1000000000)]
        public int TotalSteps = 100000;
        [Setting("Эксперимент", "Число сред", "Независимые среды собирают опыт в общий replay; один learner.", 1, 64)]
        public int EnvironmentCount = 4;
        [Setting("Эксперимент", "Checkpoint каждые N шагов", "Полное состояние обучения, включая replay и Adam, сжимается в БД.", 100, 1000000000)]
        public int CheckpointInterval = 25000;
        [Setting("Среда", "Ширина", "Размер арены в единицах симуляции.", 128, 8192)] public float Width = 1200;
        [Setting("Среда", "Высота", "Размер арены в единицах симуляции.", 128, 8192)] public float Height = 800;
        [Setting("Среда", "Планировка Python L1", "Точная планировка стен исходной Python-среды. Выключите для ручного списка стен.")] public bool UsePythonL1Layout = true;
        [Setting("Среда", "Переставлять стены", "В начале каждого эпизода меняет положение прямоугольников из ручного списка стен.")] public bool RandomizeWalls = false;
        [Setting("Среда", "Seed планировки", "Вместе с seed среды и номером эпизода определяет расстановку стен.", int.MinValue, int.MaxValue)] public int WallLayoutSeed = 1;
        [Setting("Среда", "Случайный старт танка", "В исходной среде танк начинает в точке (600, 400), лицом вверх.")] public bool RandomTankSpawn = false;
        [Setting("Среда", "Спрайт танка", "Номер исходного спрайта: 1–4. Python-эксперименты использовали tank_2.", 1, 4)] public int TankSprite = 2;
        [Setting("Среда", "Размер танка", "Квадратный корпус для столкновений. Исходный спрайт 16×16 масштабировался в 96×96.", 4, 128)] public float TankSize = 96;
        [Setting("Среда", "Скорость танка", "Расстояние за одно действие.", 1, 128)] public float MoveSpeed = 10;
        [Setting("Среда", "Целей", "Количество одновременно доступных целей.", 1, 32)] public int TargetCount = 1;
        [Setting("Среда", "Размер цели", "Квадрат захвата. В Python это блок 4×16 = 64.", 4, 128)] public float TargetSize = 64;
        [Setting("Среда", "Шагов в эпизоде", "Исходная Python-среда сбрасывала танк и цели через 25 000 шагов. Здесь лимит оформлен как truncation с bootstrap.", 1, 1000000)] public int EpisodeSteps = 25000;
        [Setting("Среда", "Завершать при захвате", "Истинный terminal: целевая Q не переносится за захват.")] public bool EndOnCapture = false;
        [Setting("Среда", "Стрельба", "Добавляет пятое действие.")] public bool Shooting = false;
        [Setting("Среда", "Скорость пули", "Расстояние за шаг; исходное значение Python — 20.", 1, 1000)] public float BulletSpeed = 20;
        [Setting("Среда", "Размер пули", "Диаметр белой пули исходной среды.", 1, 32)] public float BulletSize = 20;
        [Setting("Среда", "Перезарядка, шаги", "1 повторяет Python: выстрел возможен в каждом действии «стрельба».", 1, 1000)] public int FireCooldown = 1;
        public List<WallSpec> Walls = new List<WallSpec>();
        [Setting("Сенсоры", "Тип входа", "Размер сети рассчитывается из сенсора автоматически. Исходная конфигурация использовала Lidar.")] public SensorKind Sensor = SensorKind.Lidar;
        [Setting("Сенсоры", "Уровень лидара", "1 + 2 × level лучей спереди.", 1, 32)] public int LidarLevel = 4;
        [Setting("Сенсоры", "Лидар сзади", "Добавить зеркальный веер; совпадающие лучи исключаются.")] public bool LidarMirrored = true;
        [Setting("Сенсоры", "Вращать лидар", "Относительно ориентации танка.")] public bool LidarRotate = false;
        [Setting("Сенсоры", "Дальность лидара", "Расстояния нормализованы на дальность.", 1, 12000)] public float LidarDistance = 300;
        [Setting("Сенсоры", "Только лучи лидара", "Передаёт сети расстояние и тип попадания каждого луча. Выберите Lidar и отключите положение танка.")] public bool LidarOnly = false;
        [Setting("Сенсоры", "Положение танка при лидаре", "При входе Lidar добавляет в конец наблюдения координаты центра танка относительно размеров арены. Используйте для маршрутов на знакомой карте.")] public bool LidarPosition = false;
        [Setting("Сенсоры", "Полуугол лидара", "От центрального луча до края веера, в градусах.", 1, 90)] public float LidarAngle = 90;
        [Setting("Сенсоры", "Ширина Grid", "Ширина сеточного сенсора; исходное значение — 1200.", 4, 8192)] public int GridWidth = 1200;
        [Setting("Сенсоры", "Высота Grid", "Высота сеточного сенсора; исходное значение — 800.", 4, 8192)] public int GridHeight = 800;
        [Setting("Сенсоры", "Размер клетки Grid", "Как в Python, неполная крайняя клетка не создаётся.", 4, 1024)] public int GridCellSize = 100;
        [Setting("Нейросеть", "Скрытые слои", "Размер каждого скрытого слоя; от 1 до 6 слоёв.", 4, 512)] public int[] HiddenLayers = { 64, 64 };
        [Setting("Нейросеть", "Активация", "Нелинейность скрытых слоёв.")] public ActivationKind Activation = ActivationKind.Relu;
        [Setting("Нейросеть", "Dueling DQN", "Отдельные линейные value и advantage головы.")] public bool Dueling = true;
        [Setting("Нейросеть", "Double DQN", "Online выбирает действие, target оценивает его.")] public bool DoubleDqn = true;
        [Setting("Нейросеть", "NoisyNet", "Обучаемый факторизованный шум во всех линейных слоях, как в исходной Python-модели; при оценке отключён.")] public bool Noisy = false;
        [Setting("Нейросеть", "Начальная сигма шума", "Масштаб обучаемого шума NoisyNet.", 0.001, 2)] public float NoiseSigma = 0.5f;
        [Setting("Обучение", "Устройство обучения", "CPU — процессор. GPU — расчёт минибатча DQN на видеокарте через OpenCL.")] public TrainingDevice Device = TrainingDevice.CPU;
        [Setting("Обучение", "Скорость обучения", "Шаг оптимизатора Adam.", 0.000001, 0.1)] public float LearningRate = 0.0003f;
        [Setting("Обучение", "Дисконтирование (gamma)", "Коэффициент будущих наград.", 0, 1)] public float Gamma = 0.99f;
        [Setting("Обучение", "Размер минибатча", "Число переходов в одном обновлении.", 1, 1024)] public int BatchSize = 64;
        [Setting("Обучение", "Ёмкость replay", "Размер кольцевого буфера переходов.", 64, 1000000)] public int ReplayCapacity = 50000;
        [Setting("Обучение", "Прогрев, шаги", "Переходов до первой оптимизации.", 1, 1000000)] public int WarmupSteps = 1000;
        [Setting("Обучение", "Обновлять каждые N шагов", "Отношение сбора данных к обучению.", 1, 10000)] public int TrainEvery = 4;
        [Setting("Обучение", "Обновлений за итерацию", "Количество минибатчей на один момент обновления.", 1, 32)] public int GradientSteps = 1;
        [Setting("Обучение", "Шагов в N-step return", "Награда на нескольких последовательных шагах одной среды.", 1, 32)] public int NStep = 3;
        [Setting("Обучение", "Порог Huber", "Порог устойчивой к выбросам функции ошибки.", 0.01, 100)] public float HuberDelta = 1;
        [Setting("Обучение", "Ограничение градиента", "Максимальная глобальная L2-норма градиента.", 0.01, 1000)] public float GradientClip = 10;
        [Setting("Обучение", "Целевая сеть каждые N обновлений", "Период копирования или смешивания целевой сети.", 1, 100000)] public int TargetUpdateInterval = 250;
        [Setting("Обучение", "Коэффициент смешивания target tau", "1 = полное копирование; меньше 1 = Polyak averaging.", 0.0001, 1)] public float TargetTau = 1;
        [Setting("Обучение", "Приоритетный replay", "Sum/min tree и importance sampling; выключение даёт uniform replay.")] public bool PrioritizedReplay = true;
        [Setting("Обучение", "Степень приоритета PER alpha", "Степень влияния TD-error на приоритет.", 0, 1)] public float PriorityAlpha = 0.6f;
        [Setting("Обучение", "Начальная поправка PER beta", "Компенсация смещения; линейно возрастает до 1.", 0, 1)] public float PriorityBeta = 0.4f;
        [Setting("Обучение", "Минимум приоритета PER epsilon", "Минимальная добавка к приоритету.", 0.000001, 1)] public float PriorityEpsilon = 0.00001f;
        [Setting("Стратегия", "Выбор действия", "Greedy, epsilon, фиксированная/линейная случайность или softmax.")] public ActionPolicy Policy = ActionPolicy.EpsilonGreedy;
        [Setting("Стратегия", "Начальная вероятность epsilon", "Начальная вероятность случайного действия.", 0, 1)] public float EpsilonStart = 1;
        [Setting("Стратегия", "Конечная вероятность epsilon", "Конечная вероятность случайного действия.", 0, 1)] public float EpsilonEnd = 0.05f;
        [Setting("Стратегия", "Шагов снижения epsilon", "Длина линейного спада; учитываются переходы всех сред.", 1, 1000000000)] public int EpsilonDecaySteps = 50000;
        [Setting("Стратегия", "Фиксированная случайность", "Вероятность для FixedRandom.", 0, 1)] public float RandomProbability = 0.05f;
        [Setting("Стратегия", "Температура Softmax", "Меньше — ближе к жадной стратегии.", 0.001, 100)] public float Temperature = 0.1f;
        [Setting("Награды", "Захват корпусом", "Награда за касание цели.", -1000, 1000)] public float CaptureReward = 1;
        [Setting("Награды", "Попадание пулей", "Награда в момент попадания; в исходном config_neural.yml равна 0.", -1000, 1000)] public float HitReward = 0;
        [Setting("Награды", "Шаг", "Награда за каждый переход.", -1000, 1000)] public float StepReward = -0.001f;
        [Setting("Награды", "Столкновение", "Штраф за стену/границу; исходная среда только откатывала позицию и не штрафовала.", -1000, 1000)] public float CollisionReward = 0;
        [Setting("Награды", "Выстрел", "Применяется только когда выстрел действительно произошёл.", -1000, 1000)] public float ShotReward = -0.01f;
        [Setting("Награды", "Лимит эпизода", "Награда при истечении лимита шагов.", -1000, 1000)] public float TimeoutReward = 0;
        [Setting("Награды", "Приближение", "Добавлять награду за сокращение расстояния до прежней цели.")] public bool ApproachReward = false;
        [Setting("Награды", "Коэффициент приближения", "Множитель изменения расстояния.", 0, 100)] public float ApproachScale = 0.00009f;
        [Setting("Награды", "Минимум приближения", "Нижняя граница изменения расстояния до умножения.", -10000, 0)] public float ApproachMinimum = -1;
        [Setting("Оценка", "Оценивать каждые N шагов", "Отдельные среды и RNG; 0 отключает периодическую оценку.", 0, 1000000000)] public int EvaluationInterval = 10000;
        [Setting("Оценка", "Эпизодов оценки", "Оценка сохранённого правила без replay, шума сети и обновлений.", 1, 1000)] public int EvaluationEpisodes = 5;
        [Setting("Оценка", "Seed оценки", "Одинаковый набор начальных состояний для сравнения запусков.", 1, int.MaxValue)] public int EvaluationSeed = 10001;
        [Setting("Оценка", "Температура оценки и показа", "0 выбирает действие с наибольшим Q. Положительное число задаёт Softmax с seed эпизода.", 0, 100)] public float PlaybackTemperature = 0;
        [Setting("Оценка", "Повтор действия", "Число физических шагов с одним действием перед новым решением при оценке и показе.", 1, 16)] public int EvaluationActionRepeat = 1;

        public int ActionCount { get { return Shooting ? 5 : 4; } }
        public List<WallSpec> EffectiveWalls()
        {
            return UsePythonL1Layout ? PythonL1Walls(Width, Height) : (Walls ?? new List<WallSpec>()).Select(CopyWall).ToList();
        }
        internal static WallSpec CopyWall(WallSpec wall)
        {
            return wall == null ? null : new WallSpec(wall.X, wall.Y, wall.Width, wall.Height);
        }
        public int GetWallLayoutSeed(int environmentSeed, int episodeIndex)
        {
            return unchecked(WallLayoutSeed + environmentSeed * (int)0x9E3779B9u + episodeIndex * (int)0x85EBCA6Bu);
        }
        public List<WallSpec> GenerateWallLayout(int mapSeed)
        {
            if (UsePythonL1Layout || Walls == null || Walls.Count == 0 || Walls.Any(wall => !ValidWall(wall)))
                throw new ArgumentException("Для перестановки задайте корректный ручной список стен.");
            var layout = TryGenerateWallLayout(mapSeed);
            // Для плотных арен используем опорную карту, которую проверила валидация.
            if (layout == null && mapSeed != WallLayoutSeed) layout = TryGenerateWallLayout(WallLayoutSeed);
            return layout ?? throw new ArgumentException("На арене не хватает места для перестановки стен с проходами для танка.");
        }
        private List<WallSpec> TryGenerateWallLayout(int mapSeed)
        {
            float clearance = TankSize + MoveSpeed + 1;
            int margin = (int)Math.Ceiling(clearance);
            var random = new RandomSource(mapSeed);
            var order = Enumerable.Range(0, Walls.Count)
                .OrderByDescending(i => (Walls[i].Width + clearance) * (Walls[i].Height + clearance)).ToArray();
            var maxX = order.Select(i => (int)Math.Floor(Width - margin - Walls[i].Width)).ToArray();
            var maxY = order.Select(i => (int)Math.Floor(Height - margin - Walls[i].Height)).ToArray();
            if (maxX.Any(value => value < margin) || maxY.Any(value => value < margin)) return null;
            var placed = new Box[Walls.Count];
            for (int attempt = 0; attempt < 32; attempt++)
            {
                int count = 0;
                for (; count < order.Length; count++)
                {
                    var shape = Walls[order[count]];
                    bool found = false;
                    for (int probe = 0; probe < 128; probe++)
                    {
                        var candidate = new Box(margin + random.Next(maxX[count] - margin + 1),
                            margin + random.Next(maxY[count] - margin + 1), shape.Width, shape.Height);
                        var buffer = new Box(candidate.X - clearance, candidate.Y - clearance,
                            candidate.W + 2 * clearance, candidate.H + 2 * clearance);
                        bool blocked = false;
                        for (int previous = 0; previous < count; previous++)
                        {
                            if (!buffer.Intersects(placed[previous])) continue;
                            blocked = true;
                            break;
                        }
                        if (blocked) continue;
                        placed[count] = candidate;
                        found = true;
                        break;
                    }
                    if (!found) break;
                }
                if (count != order.Length) continue;
                var result = new WallSpec[Walls.Count];
                for (int i = 0; i < placed.Length; i++)
                    result[order[i]] = new WallSpec(placed[i].X, placed[i].Y, placed[i].W, placed[i].H);
                return result.ToList();
            }
            return null;
        }
        public static List<WallSpec> PythonL1Walls(float width = 1200, float height = 800)
        {
            // create_L_1 from q_agent.py: exact tile sequence scaled from the original 1200×800 arena.
            float sx = width / 1200f, sy = height / 800f;
            var result = new List<WallSpec>();
            Action<float, float> tile = (x, y) => result.Add(new WallSpec(x * sx, y * sy, 64 * sx, 64 * sy));
            for (int i = 0; i < 4; i++) tile(320, 64 * i);
            for (int i = 0; i < 5; i++) tile(128 + 64 * i, 192);
            for (int i = 0; i < 5; i++) tile(816, 64 * i);
            for (int i = 0; i < 6; i++) tile(1008 - 64 * i, 192);
            for (int i = 0; i < 5; i++) tile(320, 736 - 64 * i);
            for (int i = 0; i < 6; i++) tile(128 + 64 * i, 544);
            for (int i = 0; i < 4; i++) tile(816, 736 - 64 * i);
            for (int i = 0; i < 5; i++) tile(1008 - 64 * i, 544);
            return result;
        }
        public float[] LidarAngles()
        {
            var values = new List<float> { 0 };
            for (int i = 1; i <= LidarLevel; i++) { values.Add(LidarAngle * i / LidarLevel); values.Add(-LidarAngle * i / LidarLevel); }
            if (LidarMirrored)
            {
                // Mirrors generate_lidars exactly: the rear centre ray plus every rear pair
                // except the duplicate ±90° pair when the fan is 180° wide.
                values.Add(-180);
                for (int i = 1; i <= LidarLevel; i++)
                {
                    if (Math.Abs(LidarAngle) == 90 && i == LidarLevel) continue;
                    float offset = LidarAngle * i / LidarLevel;
                    values.Add(180 + offset); values.Add(180 - offset);
                }
            }
            return values.ToArray();
        }
        public int ObservationSize
        {
            get
            {
                int count = Sensor == SensorKind.Coordinates ? 4 : Sensor == SensorKind.AngleDistance ? 2 :
                    Sensor == SensorKind.Lidar ? LidarAngles().Length * 2 : (GridWidth / GridCellSize) * (GridHeight / GridCellSize);
                // tank.get_data в Python всегда дополнял вход: up, down, left, right,
                // угол до цели / 180 и min(1200, расстояние до цели) / 1200.
                return LidarOnly ? count : count + 6 + (IncludesLidarPosition ? 2 : 0);
            }
        }
        internal bool IncludesLidarPosition => Sensor == SensorKind.Lidar && LidarPosition;
        public static IEnumerable<FieldInfo> Fields { get { return typeof(ExperimentSettings).GetFields().Where(f => f.GetCustomAttribute<SettingAttribute>() != null); } }
        public List<string> Validate()
        {
            var errors = new List<string>();
            if (SchemaVersion != CurrentVersion) errors.Add("Неподдерживаемая версия настроек.");
            foreach (var f in Fields)
            {
                var a = f.GetCustomAttribute<SettingAttribute>(); var v = f.GetValue(this);
                if (f.FieldType == typeof(int) || f.FieldType == typeof(float))
                { double n = Convert.ToDouble(v); if (double.IsNaN(n) || double.IsInfinity(n) || n < a.Min || n > a.Max) errors.Add(a.Label + ": допустимо " + a.Min + " … " + a.Max); }
                if (f.FieldType.IsEnum && !Enum.IsDefined(f.FieldType, v)) errors.Add(a.Label + ": неизвестное значение.");
            }
            if (string.IsNullOrWhiteSpace(Name) || Name.Length > 200) errors.Add("Название: 1–200 символов.");
            if ((Notes ?? "").Length > 10000) errors.Add("Описание: не более 10000 символов.");
            if (HiddenLayers == null || HiddenLayers.Length < 1 || HiddenLayers.Length > 6 || HiddenLayers.Any(n => n < 4 || n > 512)) errors.Add("Сеть: от 1 до 6 слоёв по 4–512 нейронов.");
            if (ReplayCapacity < BatchSize || WarmupSteps > ReplayCapacity || WarmupSteps < BatchSize) errors.Add("Batch ≤ прогрев ≤ replay capacity.");
            if (EpsilonEnd > EpsilonStart) errors.Add("Epsilon end должен быть ≤ start.");
            if (TankSize * 2 >= Math.Min(Width, Height) || TargetSize * 2 >= Math.Min(Width, Height)) errors.Add("Арена слишком мала для танка/цели.");
            if (MoveSpeed > TankSize) errors.Add("Скорость танка должна быть ≤ его размера.");
            if (GridWidth < GridCellSize || GridHeight < GridCellSize) errors.Add("Grid должен содержать хотя бы одну полную клетку по каждой оси.");
            if (LidarOnly && (Sensor != SensorKind.Lidar || LidarPosition)) errors.Add("Для режима «Только лучи лидара» выберите Lidar и отключите положение танка.");
            if (GridCellSize > 0 && LidarLevel > 0 && Width > 0 && Height > 0)
            {
                if (ObservationSize > 8192) errors.Add("Максимум 8192 входных признака; увеличьте размер клетки.");
                if ((long)ObservationSize * ReplayCapacity * 8 > 1024L * 1024 * 1024) errors.Add("Replay превышает 1 GiB: уменьшите ёмкость или число признаков.");
            }
            if (TankSprite < 1 || TankSprite > 4) errors.Add("Спрайт танка: допустимы номера 1–4.");
            if (Walls == null) errors.Add("Список стен отсутствует.");
            else
            {
                var effectiveWalls = EffectiveWalls();
                if (effectiveWalls.Count > 128) errors.Add("Максимум 128 стен.");
                if (effectiveWalls.Any(wall => !ValidWall(wall)))
                    errors.Add("Стена должна находиться внутри арены и иметь положительный размер.");
                if (RandomizeWalls && (UsePythonL1Layout || Walls.Count == 0))
                    errors.Add("Для перестановки стен задайте ручной список стен.");
                if (RandomizeWalls && errors.Count == 0 && TryGenerateWallLayout(WallLayoutSeed) == null)
                    errors.Add("На арене не хватает места для перестановки стен с проходами для танка.");
            }
            return errors;
        }
        private bool ValidWall(WallSpec wall)
        {
            return wall != null && Finite(wall.X) && Finite(wall.Y) && Finite(wall.Width) && Finite(wall.Height) &&
                wall.X >= 0 && wall.Y >= 0 && wall.Width > 0 && wall.Height > 0 &&
                wall.X + wall.Width <= Width && wall.Y + wall.Height <= Height;
        }
        public static bool Finite(float v) { return !float.IsNaN(v) && !float.IsInfinity(v); }
        public void RequireValid() { var errors = Validate(); if (errors.Count != 0) throw new ArgumentException(string.Join("\n", errors)); }
        public string ToJson() { using (var s = new MemoryStream()) { new DataContractJsonSerializer(typeof(ExperimentSettings)).WriteObject(s, this); return Encoding.UTF8.GetString(s.ToArray()); } }
        // DataContractJsonSerializer считает поля [Serializable] обязательными. Старые БД уже
        // содержат снимки до добавления некоторых полей, поэтому перед чтением дополняем JSON
        // сериализованными значениями нового стандартного эксперимента.
        internal static Dictionary<string, string> JsonObjectMembers(string json)
        {
            if (json == null) throw new ArgumentNullException(nameof(json));
            int p = 0;
            Action skip = () => { while (p < json.Length && char.IsWhiteSpace(json[p])) p++; };
            skip();
            if (p >= json.Length || json[p++] != '{') throw new InvalidDataException("Настройки эксперимента должны быть JSON-объектом.");
            var result = new Dictionary<string, string>();
            while (true)
            {
                skip();
                if (p < json.Length && json[p] == '}') { p++; break; }
                if (p >= json.Length || json[p++] != '\"') throw new InvalidDataException("Некорректное имя настройки в JSON.");
                var key = new StringBuilder(); bool escaped = false, closed = false;
                while (p < json.Length)
                {
                    char c = json[p++];
                    if (escaped) { key.Append(c); escaped = false; continue; }
                    if (c == '\\') { escaped = true; continue; }
                    if (c == '\"') { closed = true; break; }
                    key.Append(c);
                }
                if (!closed) throw new InvalidDataException("Незакрытое имя настройки в JSON.");
                skip();
                if (p >= json.Length || json[p++] != ':') throw new InvalidDataException("Отсутствует значение настройки в JSON.");
                skip(); int start = p, depth = 0; bool valueString = false; escaped = false;
                while (p < json.Length)
                {
                    char c = json[p];
                    if (valueString)
                    {
                        p++;
                        if (escaped) { escaped = false; continue; }
                        if (c == '\\') { escaped = true; continue; }
                        if (c == '\"') valueString = false;
                        continue;
                    }
                    if (c == '\"') { valueString = true; p++; continue; }
                    if (c == '{' || c == '[') { depth++; p++; continue; }
                    if (c == '}' || c == ']')
                    {
                        if (depth == 0) break;
                        depth--; p++; continue;
                    }
                    if (c == ',' && depth == 0) break;
                    p++;
                }
                if (p == start || valueString || depth != 0) throw new InvalidDataException("Некорректное значение настройки в JSON.");
                result[key.ToString()] = json.Substring(start, p - start).Trim();
                if (p >= json.Length || json[p] == '}') { if (p < json.Length) p++; break; }
                p++;
            }
            skip();
            if (p != json.Length) throw new InvalidDataException("Лишние данные после настроек эксперимента.");
            return result;
        }
        private static string CompleteJson(string json)
        {
            var defaults = JsonObjectMembers(new ExperimentSettings().ToJson());
            foreach (var pair in JsonObjectMembers(json)) if (defaults.ContainsKey(pair.Key)) defaults[pair.Key] = pair.Value;
            var output = new StringBuilder("{"); bool first = true;
            foreach (var pair in defaults.OrderBy(pair => pair.Key))
            {
                if (!first) output.Append(','); first = false;
                output.Append('\"').Append(pair.Key).Append("\":").Append(pair.Value);
            }
            return output.Append('}').ToString();
        }
        public static ExperimentSettings FromJson(string json)
        {
            string complete = CompleteJson(json);
            using (var s = new MemoryStream(Encoding.UTF8.GetBytes(complete)))
            {
                var value = (ExperimentSettings)new DataContractJsonSerializer(typeof(ExperimentSettings)).ReadObject(s);
                value.RequireValid(); return value;
            }
        }
        public ExperimentSettings Copy() { return FromJson(ToJson()); }
    }
}
