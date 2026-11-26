using System;
using System.Collections.Generic;
using System.IO;
using System.Reflection;
using System.Runtime.Serialization.Json;
using System.Text;

namespace TanksAI.Core
{
    [Serializable]
    public sealed class BlameBudget
    {
        [Setting("Серия", "Гипотез", "Максимум программ обучения за одну серию.", 1, 8)] public int MaxHypotheses = 1;
        [Setting("Серия", "Seed обучения", "Парных запусков на гипотезу. Для сравнения нескольких инициализаций выберите минимум три.", 1, 8)] public int SeedCount = 3;
        [Setting("Серия", "Шагов на модель", "Одинаковый бюджет обучения кандидата и контроля для каждого seed.", 1, 100000)] public int StepsPerArm = 2048;
        [Setting("Серия", "Время серии, с", "Общий срок для поиска, агента, обучения и оценки. Текущий шаг завершается перед остановкой.", 1, 1800)] public int MaxSeconds = 120;
        [Setting("Серия", "Вызовов Codex", "0 включает локальный поиск гипотез. Каждая попытка вызова расходует единицу.", 0, 8)] public int MaxAgentCalls = 0;
        [Setting("Серия", "Запросов статей", "1 разрешает один запрос публичных аннотаций за серию. При 0 используется встроенная литература.", 0, 1)] public int MaxPaperQueries = 0;
        [Setting("Оценка", "Эпизодов на карту", "Число одинаковых стартов для каждой модели на каждой из трёх проверочных карт.", 1, 16)] public int EvalEpisodes = 2;
        [Setting("Оценка", "Горизонт оценки", "Верхняя граница длины оценочного эпизода в шагах.", 1, 4096)] public int EvalHorizon = 256;
        [Setting("Серия", "Память модели, МиБ", "Предел расчётного объёма сети, replay и рабочих буферов одного запуска.", 8, 512)] public int MaxMemoryMiB = 192;
        [Setting("Серия", "Checkpoint, МиБ", "Суммарное место для сжатых контрольных точек кандидатов. При 0 сохраняются только измерения.", 0, 256)] public int MaxCheckpointMiB = 64;

        public List<string> Validate()
        {
            var errors = new List<string>();
            foreach (var field in typeof(BlameBudget).GetFields())
            {
                var range = field.GetCustomAttribute<SettingAttribute>();
                int value = (int)field.GetValue(this);
                if (value < range.Min || value > range.Max)
                    errors.Add(range.Label + ": от " + range.Min + " до " + range.Max);
            }
            return errors;
        }

        internal void RequireValid()
        {
            var errors = Validate();
            if (errors.Count > 0) throw new ArgumentException(string.Join("\n", errors));
        }

        public string ToJson() => BlameJson.Write(this);
        public static BlameBudget FromJson(string json)
        {
            var budget = BlameJson.Read<BlameBudget>(json);
            budget.RequireValid();
            return budget;
        }
    }

    internal static class BlameJson
    {
        public static string Write<T>(T value)
        {
            using (var stream = new MemoryStream())
            {
                new DataContractJsonSerializer(typeof(T)).WriteObject(stream, value);
                return Encoding.UTF8.GetString(stream.ToArray());
            }
        }

        public static T Read<T>(string json)
        {
            using (var stream = new MemoryStream(Encoding.UTF8.GetBytes(json)))
                return (T)new DataContractJsonSerializer(typeof(T)).ReadObject(stream);
        }
    }
}
