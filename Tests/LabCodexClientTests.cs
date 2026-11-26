using System;
using System.IO;
using System.Text;
using System.Threading;
using TanksAI.Core;

internal static class LabCodexClientTests
{
    public static void Run()
    {
        const string answer = "{\"action\":\"answer\",\"target\":\"\",\"reply\":\"Привет, что сравниваем?\",\"seed\":null,\"steps\":null}";
        const string start = "{\"action\":\"start\",\"target\":\"Лидар №7\",\"reply\":\"\",\"seed\":42,\"steps\":1000000000}";
        LabChatIntent greeting = Parse(answer);
        LabChatIntent training = Parse(start);
        if (greeting.Reply != "Привет, что сравниваем?" || greeting.Seed != null || training.Action != "start" ||
            training.Target != "Лидар №7" || training.Seed != 42 || training.Steps != 1000000000)
            throw new Exception("Потеряны поля или кириллица в ответе Codex.");
        Reject(start.Replace("\"start\"", "\"unknown\""));
        Reject(start.Replace("\"start\"", "\"stop\""));
        Reject(start.Replace("\"reply\":\"\"", "\"reply\":\"Запуск завершён\""));
        Reject(start.Replace("42", "\"42\""));
        Reject(start.Replace("42", "-1"));
        Reject(start.Replace("1000000000", "1000000001"));
        Reject(start.Replace("1000000000", "1.5"));
        Reject(answer.Replace("\"target\":\"\",", ""));
        Reject(answer.Replace("\"action\":", "\"x\":false,\"action\":"));
        Reject(answer.Replace("\"target\":", "\"reply\":"));
        Reject(answer + answer);
        Reject("[]");
        try
        {
            LabCodexClient.PlanAsync("Привет", "", new CancellationToken(true)).GetAwaiter().GetResult();
            throw new Exception("Уже отменённый запрос Codex был запущен.");
        }
        catch (OperationCanceledException) { }
    }

    static LabChatIntent Parse(string json) => LabCodexClient.ParseResponse(Encoding.UTF8.GetBytes(json));

    static void Reject(string json)
    {
        try { Parse(json); }
        catch (InvalidDataException) { return; }
        throw new Exception("Чат принял некорректный JSON модели.");
    }
}
