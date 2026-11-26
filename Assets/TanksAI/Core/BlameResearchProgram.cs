using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;

namespace TanksAI.Core
{
    public sealed class BlameResearchProposal
    {
        internal readonly BlameResearchProgram Compiled;
        public string Program => Compiled.Text;
        public string Hypothesis { get; }
        public string Origin { get; }
        public string SourceId { get; }
        public string ArticleTitle { get; }
        public string ArticleUrl { get; }

        internal BlameResearchProposal(BlameResearchProgram program, string hypothesis, string origin, BlamePaper paper)
        {
            Compiled = program;
            Hypothesis = hypothesis;
            Origin = origin;
            SourceId = paper.Id;
            ArticleTitle = paper.Title + " (" + paper.Venue + ", " + paper.Year + ")";
            ArticleUrl = paper.Url;
        }

        public ExperimentSettings Apply(ExperimentSettings baseline) => Compiled.Apply(baseline);
        public void Advance(ExperimentSettings settings, long completedSteps, int totalSteps)
            => Compiled.Advance(settings, completedSteps, totalSteps);
    }

    // Программа задаёт начальное состояние и до трёх переключений одного механизма обучения.
    public sealed class BlameResearchProgram
    {
        public const string Version = "blame/1";
        public string Text { get; }
        internal string Family { get; }
        readonly int[] percentages, values;

        BlameResearchProgram(string family, int[] percentages, int[] values)
        {
            Family = family;
            this.percentages = percentages;
            this.values = values;
            Text = Version + "\n" + string.Join("\n", percentages.Select((p, i) => FormattableString.Invariant($"{p} {family} {values[i]}")));
        }

        internal static BlameResearchProgram Compile(string text)
        {
            if (text == null || text.Length > 256) throw Invalid();
            string[] lines = text.Replace("\r\n", "\n").Trim().Split('\n');
            if (lines.Length < 2 || lines.Length > 5 || lines[0] != Version) throw Invalid();
            string family = null;
            var starts = new List<int>();
            var values = new List<int>();
            foreach (string line in lines.Skip(1))
            {
                string[] words = line.Split(new[] { ' ' }, StringSplitOptions.RemoveEmptyEntries);
                if (words.Length != 3 || !Number(words[0], out int percent) || !Number(words[2], out int value)) throw Invalid();
                if (starts.Count == 0)
                {
                    if (percent != 0) throw Invalid();
                    family = words[1];
                }
                else if (percent <= starts[starts.Count - 1] || percent > 95 || family != words[1] || value == values[values.Count - 1]) throw Invalid();
                switch (family)
                {
                    case "nstep": if (percent != 0 || value < 1 || value > 8) throw Invalid(); break;
                    case "replay": if (value > 100) throw Invalid(); break;
                    case "double": if (value > 1) throw Invalid(); break;
                    default: throw Invalid();
                }
                starts.Add(percent);
                values.Add(value);
            }
            return new BlameResearchProgram(family, starts.ToArray(), values.ToArray());
        }

        static bool Number(string word, out int value)
            => int.TryParse(word, NumberStyles.None, CultureInfo.InvariantCulture, out value) && value >= 0;

        static InvalidDataException Invalid() => new InvalidDataException("Некорректная программа обучения blame/1.");

        internal bool Changes(ExperimentSettings baseline)
        {
            if (Family == "nstep") return baseline.NStep != values[0];
            bool changesLearning = false;
            for (int i = 0; i < values.Length; i++)
            {
                long start = Boundary(percentages[i], baseline.TotalSteps);
                long end = i + 1 < values.Length ? Boundary(percentages[i + 1], baseline.TotalSteps) : baseline.TotalSteps;
                if (start >= end) return false;
                // Фаза действует перед Step, а оптимизатор проверяет счётчик уже после перехода.
                long firstStep = Math.Max(start + 1, baseline.WarmupSteps);
                long firstUpdate = (firstStep + baseline.TrainEvery - 1) / baseline.TrainEvery * baseline.TrainEvery;
                if (firstUpdate > end) continue;
                int value = values[i];
                if (Family == "double") changesLearning |= baseline.DoubleDqn != (value == 1);
                else if (value == 0) changesLearning |= baseline.PrioritizedReplay;
                else changesLearning |= !baseline.PrioritizedReplay || baseline.PriorityAlpha != value / 100f;
            }
            return changesLearning;
        }

        static long Boundary(int percent, int total) => (percent * (long)total + 99) / 100;

        public ExperimentSettings Apply(ExperimentSettings baseline)
        {
            if (baseline == null) throw new ArgumentNullException(nameof(baseline));
            var copy = baseline.Copy();
            Set(copy, values[0]);
            copy.RequireValid();
            return copy;
        }

        // Вызывается до Step. Checkpoint сохраняет параметры действующей фазы.
        public void Advance(ExperimentSettings settings, long completedSteps, int totalSteps)
        {
            for (int i = 1; i < percentages.Length; i++)
            {
                long threshold = Boundary(percentages[i], totalSteps);
                if (completedSteps < threshold) return;
                if (completedSteps == threshold) { Set(settings, values[i]); return; }
            }
        }

        void Set(ExperimentSettings s, int value)
        {
            switch (Family)
            {
                case "nstep": s.NStep = value; break;
                case "double": s.DoubleDqn = value == 1; break;
                case "replay":
                    s.PrioritizedReplay = value != 0;
                    if (value != 0) s.PriorityAlpha = value / 100f;
                    break;
            }
        }
    }
}
