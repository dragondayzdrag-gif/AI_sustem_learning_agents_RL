using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Text.RegularExpressions;

namespace TanksAI.Core
{
    public sealed class LabChatIntent
    {
        public string Action, Target, Reply;
        public int? Seed;
        public long? Steps;
        // Заполняется приложением при подтверждении команды текущему запуску.
        public string RunId;
    }

    public static class LabChatCommands
    {
        private const RegexOptions Options = RegexOptions.IgnoreCase | RegexOptions.CultureInvariant;
        private static readonly Regex Start = new Regex(@"^(?:старт|запусти(?:ть)?|начни|start)(?:\s+(?:эксперимент|обучение))?(?:\s+(?<tail>.+))?$", Options);
        private static readonly Regex TargetCommand = new Regex(@"^(?<action>статус|status|покажи модель|смотреть модель|открой модель|watch)(?:\s+(?<target>.+))?$", Options);
        private static readonly Regex Option = new Regex(@"(?:^|\s+)(?:(?:с\s+)?(?:seed|сид|зерно)\s*[:=]?\s*(?<seed>\d+)|(?:шаги|шагов|steps)\s*[:=]?\s*(?<steps>\d+(?:[ \u00a0]\d{3})*)|(?:на\s+)?(?<steps>\d+(?:[ \u00a0]\d{3})*)\s+шаг(?:а|ов)?)(?=\s|$)", Options);
        private static readonly Dictionary<string, string> Commands = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase)
        {
            { "список", "list" }, { "эксперименты", "list" }, { "список экспериментов", "list" }, { "покажи эксперименты", "list" }, { "list", "list" },
            { "пауза", "pause" }, { "поставь на паузу", "pause" }, { "pause", "pause" },
            { "продолжи", "resume" }, { "продолжи обучение", "resume" }, { "сними с паузы", "resume" }, { "resume", "resume" },
            { "стоп", "stop" }, { "останови", "stop" }, { "останови обучение", "stop" }, { "останови эксперимент", "stop" }, { "stop", "stop" },
            { "сохрани", "save" }, { "сохрани модель", "save" }, { "сохрани checkpoint", "save" }, { "save", "save" },
            { "оцени", "evaluate" }, { "оцени модель", "evaluate" }, { "запусти оценку", "evaluate" }, { "evaluate", "evaluate" },
            { "как идёт обучение", "status" }, { "как идет обучение", "status" }
        };

        public static LabChatIntent Parse(string input)
        {
            if (string.IsNullOrWhiteSpace(input)) return null;
            if (input.Length > 4000) throw new ArgumentException("Команда длиннее 4 000 символов.");
            string text = input.Trim().TrimStart('/').TrimEnd('.', '?', '!').Trim();
            if (Commands.TryGetValue(text, out string action)) return new LabChatIntent { Action = action };
            if (text.Equals("помощь", StringComparison.OrdinalIgnoreCase) || text.Equals("help", StringComparison.OrdinalIgnoreCase))
                return new LabChatIntent { Action = "answer", Reply = "Команды: «список экспериментов», «запусти эксперимент seed 44 на 1000 шагов», «статус», «пауза», «продолжи», «сохрани модель», «оцени модель», «стоп» и «покажи модель». Название эксперимента можно заключить в кавычки." };
            var read = TargetCommand.Match(text);
            if (read.Success)
            {
                string verb = read.Groups["action"].Value;
                bool status = verb.Equals("статус", StringComparison.OrdinalIgnoreCase) || verb.Equals("status", StringComparison.OrdinalIgnoreCase);
                return new LabChatIntent { Action = status ? "status" : "watch", Target = Unquote(read.Groups["target"].Value) };
            }
            var start = Start.Match(text);
            if (!start.Success) return null;
            var intent = new LabChatIntent { Action = "start" };
            string tail = start.Groups["tail"].Value.Trim();
            // Слова «seed» и «шагов» внутри названия в кавычках относятся к названию.
            if (tail.StartsWith("«") || tail.StartsWith("\""))
            {
                int end = tail.IndexOf(tail[0] == '«' ? '»' : '"', 1);
                if (end < 0) throw new ArgumentException("Закройте кавычки в названии эксперимента.");
                intent.Target = tail.Substring(1, end - 1);
                if (string.IsNullOrWhiteSpace(intent.Target)) throw new ArgumentException("Название в кавычках пустое.");
                tail = tail.Substring(end + 1).Trim();
            }
            string remainder = Option.Replace(tail, match =>
            {
                if (match.Groups["seed"].Success)
                {
                    if (intent.Seed.HasValue || !int.TryParse(match.Groups["seed"].Value, NumberStyles.None, CultureInfo.InvariantCulture, out int seed) || seed < 1)
                        throw new ArgumentException("Укажите один положительный seed до 2147483647.");
                    intent.Seed = seed;
                }
                else
                {
                    string number = match.Groups["steps"].Value.Replace(" ", "").Replace("\u00a0", "");
                    if (intent.Steps.HasValue || !long.TryParse(number, NumberStyles.None, CultureInfo.InvariantCulture, out long steps) || steps < 1 || steps > 1000000000)
                        throw new ArgumentException("Укажите один бюджет от 1 до 1 000 000 000 шагов.");
                    intent.Steps = steps;
                }
                return " ";
            }).Trim();
            if (remainder.Length != 0 && (intent.Target != null || Regex.IsMatch(remainder, @"(?:^|\s)(?:seed|сид|зерно|шаги|шагов|steps)(?=[:=\s]|$)", Options)))
                throw new ArgumentException("Проверьте команду. Например: запусти эксперимент «Название» seed 44 на 1000 шагов.");
            if (intent.Target == null) intent.Target = remainder;
            return intent;
        }

        private static string Unquote(string value)
        {
            value = value.Trim();
            if (value.Length >= 2 && ((value[0] == '"' && value[value.Length - 1] == '"') || (value[0] == '«' && value[value.Length - 1] == '»')))
                return value.Substring(1, value.Length - 2);
            return value;
        }

        public static string ResolveExperiment(IReadOnlyList<Dictionary<string, object>> catalog, string target, string selected)
        {
            if (string.IsNullOrWhiteSpace(target))
            {
                if (selected != null && catalog.Any(r => Equals(r["id"], selected))) return selected;
                throw new ArgumentException("Выберите эксперимент в чате или укажите его название в команде.");
            }
            target = target.Trim();
            var matches = catalog.Where(r => string.Equals((string)r["id"], target, StringComparison.OrdinalIgnoreCase)).ToList();
            if (matches.Count == 0)
                matches = catalog.Where(r => string.Equals((string)r["name"], target, StringComparison.OrdinalIgnoreCase) ||
                    (target.Length >= 4 && ((string)r["id"]).StartsWith(target, StringComparison.OrdinalIgnoreCase))).ToList();
            if (matches.Count == 1) return (string)matches[0]["id"];
            if (matches.Count == 0) throw new ArgumentException("Эксперимент «" + target + "» не найден. Команда «список экспериментов» покажет названия и ID.");
            throw new ArgumentException("Подходят несколько экспериментов. Уточните ID: " + string.Join(", ", matches.Take(5).Select(r => (string)r["id"])) + ".");
        }
    }
}
