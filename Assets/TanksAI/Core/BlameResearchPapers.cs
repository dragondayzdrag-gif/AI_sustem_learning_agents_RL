using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Net.Http;
using System.Runtime.Serialization;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using System.Xml;
using System.Xml.Linq;

namespace TanksAI.Core
{
    [DataContract]
    public sealed class BlamePaper
    {
        [DataMember] public string Id { get; private set; }
        [DataMember] public string Title { get; private set; }
        [DataMember] public string Authors { get; private set; }
        [DataMember] public string Venue { get; private set; }
        [DataMember] public int Year { get; private set; }
        [DataMember] public string Url { get; private set; }
        [DataMember] public string Abstract { get; private set; }

        internal BlamePaper(string id, string title, string authors, string venue, int year, string url, string summary)
        {
            Id = id; Title = title; Authors = authors; Venue = venue; Year = year; Url = url; Abstract = summary;
        }
    }

    public static partial class BlameResearchAgent
    {
        public static IReadOnlyList<BlamePaper> Catalog { get; } = Array.AsReadOnly(new[]
        {
            new BlamePaper("rainbow", "Rainbow: Combining Improvements in Deep Reinforcement Learning", "Matteo Hessel и др.", "arXiv", 2017,
                "https://arxiv.org/abs/1710.02298", "Авторы совместили шесть расширений DQN и оценили вклад каждого на Atari. Многошаговый возврат переносит награду через несколько переходов."),
            new BlamePaper("per", "Prioritized Experience Replay", "Tom Schaul, John Quan, Ioannis Antonoglou, David Silver", "ICLR", 2016,
                "https://arxiv.org/abs/1511.05952", "Приоритет на основе ошибки предсказания меняет частоту выборки переходов. Авторы сравнили приоритетную и равномерную выборки на Atari."),
            new BlamePaper("double-q", "Deep Reinforcement Learning with Double Q-learning", "Hado van Hasselt, Arthur Guez, David Silver", "AAAI", 2016,
                "https://doi.org/10.1609/aaai.v30i1.10295", "Разделение выбора и оценки действия уменьшало завышение Q на рассмотренных играх Atari."),
            new BlamePaper("few-runs", "Deep Reinforcement Learning at the Edge of the Statistical Precipice", "Rishabh Agarwal и др.", "NeurIPS", 2021,
                "https://proceedings.neurips.cc/paper_files/paper/2021/hash/f514cec81cb148559cf475e7426eed5e-Abstract.html",
                "При малом числе запусков авторы показывают неопределённость агрегированных оценок и предлагают интервалы и профили результатов. Выводы об одной игре требуют собственных измерений.")
        });

        const int MaxPapers = 4, MaxFeedBytes = 256 * 1024;
        const string Search = "https://export.arxiv.org/api/query?search_query=cat%3Acs.LG%20AND%20%28ti%3A%22experience%20replay%22%20OR%20ti%3A%22Q-learning%22%29&start=0&max_results=4&sortBy=submittedDate&sortOrder=descending";
        static readonly SemaphoreSlim FeedLock = new SemaphoreSlim(1, 1);
        static DateTime nextRequest;

        public static async Task<IReadOnlyList<BlamePaper>> DiscoverAsync(CancellationToken cancellationToken)
        {
            await FeedLock.WaitAsync(cancellationToken).ConfigureAwait(false);
            try
            {
                TimeSpan pause = nextRequest - DateTime.UtcNow;
                if (pause > TimeSpan.Zero) await Task.Delay(pause, cancellationToken).ConfigureAwait(false);
                nextRequest = DateTime.UtcNow.AddSeconds(3);
                using (var deadline = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken))
                using (var client = new HttpClient(new HttpClientHandler { AllowAutoRedirect = false, UseCookies = false }))
                {
                    deadline.CancelAfter(TimeSpan.FromSeconds(12));
                    client.DefaultRequestHeaders.UserAgent.ParseAdd("tanksAI-research/1.0");
                    try
                    {
                        using (var reply = await client.GetAsync(Search, HttpCompletionOption.ResponseHeadersRead, deadline.Token).ConfigureAwait(false))
                        {
                            reply.EnsureSuccessStatusCode();
                            if (reply.Content.Headers.ContentLength > MaxFeedBytes) throw new InvalidDataException("Выдача arXiv превышает 256 КиБ.");
                            using (deadline.Token.Register(reply.Dispose))
                            using (var source = await reply.Content.ReadAsStreamAsync().ConfigureAwait(false))
                            using (var buffer = new MemoryStream())
                            {
                                var chunk = new byte[4096];
                                int count;
                                while ((count = await source.ReadAsync(chunk, 0, chunk.Length, deadline.Token).ConfigureAwait(false)) != 0)
                                {
                                    if (buffer.Length + count > MaxFeedBytes) throw new InvalidDataException("Выдача arXiv превышает 256 КиБ.");
                                    buffer.Write(chunk, 0, count);
                                }
                                buffer.Position = 0;
                                return ReadFeed(buffer);
                            }
                        }
                    }
                    catch (Exception) when (deadline.IsCancellationRequested)
                    {
                        cancellationToken.ThrowIfCancellationRequested();
                        throw new TimeoutException("arXiv не ответил за 12 секунд.");
                    }
                }
            }
            finally { FeedLock.Release(); }
        }

        internal static IReadOnlyList<BlamePaper> ReadFeed(Stream stream)
        {
            XNamespace atom = "http://www.w3.org/2005/Atom";
            using (var reader = XmlReader.Create(stream, new XmlReaderSettings { DtdProcessing = DtdProcessing.Prohibit, XmlResolver = null, MaxCharactersInDocument = MaxFeedBytes }))
            {
                var feed = XDocument.Load(reader).Root;
                if (feed?.Name != atom + "feed") throw new InvalidDataException("Ответ arXiv не содержит ленту Atom.");
                var papers = new List<BlamePaper>();
                foreach (var entry in feed.Elements(atom + "entry").Take(MaxPapers))
                {
                    string url = (string)entry.Element(atom + "id") ?? "";
                    if (url.StartsWith("http://arxiv.org/api/errors", StringComparison.Ordinal) || url.StartsWith("https://arxiv.org/api/errors", StringComparison.Ordinal))
                        throw new InvalidDataException("arXiv вернул ошибку запроса.");
                    var id = Regex.Match(url, @"^https?://arxiv\.org/abs/([0-9]{4}\.[0-9]{4,5}(?:v[1-9][0-9]{0,2})?)\z");
                    string title = Plain((string)entry.Element(atom + "title"), 256);
                    string summary = Plain((string)entry.Element(atom + "summary"), 1600);
                    string authors = Plain(string.Join(", ", entry.Elements(atom + "author").Take(8).Select(a => (string)a.Element(atom + "name"))), 320);
                    if (!id.Success || title.Length == 0 || summary.Length == 0 || authors.Length == 0 ||
                        !DateTimeOffset.TryParse((string)entry.Element(atom + "published"), CultureInfo.InvariantCulture, DateTimeStyles.AssumeUniversal, out var published)) continue;
                    string key = "arxiv:" + id.Groups[1].Value;
                    if (papers.Any(p => p.Id == key)) continue;
                    papers.Add(new BlamePaper(key, title, authors, "arXiv", published.Year, "https://arxiv.org/abs/" + id.Groups[1].Value, summary));
                }
                return papers.AsReadOnly();
            }
        }

        static string Plain(string text, int limit)
        {
            string clean = Regex.Replace(text ?? "", @"\s+", " ").Trim();
            if (clean.Length <= limit) return clean;
            return clean.Substring(0, char.IsHighSurrogate(clean[limit - 1]) ? limit - 1 : limit);
        }
    }
}
