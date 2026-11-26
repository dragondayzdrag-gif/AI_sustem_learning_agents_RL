using System;
using System.Collections.Generic;
using TanksAI.Core;
using UnityEngine;

namespace TanksAI.Runtime
{
    // Линии один раз растеризуются в координатах графика. IMGUI только показывает текстуру.
    internal sealed class AnalysisChart : IDisposable
    {
        private Texture2D texture;
        private Color32[] pixels;
        private int revision = -1;
        private double xMin, xMax, xTick, yMin, yMax, yTick;
        private bool hasPoints;
        internal Rect LastPlot { get; private set; }
        private static readonly Color Panel = new Color32(21, 31, 39, 255);
        private static readonly Color Grid = new Color32(46, 65, 77, 255);
        private static readonly Color Axis = new Color32(98, 123, 137, 255);

        internal bool TryPickStep(out long step)
        {
            step = 0;
            var e = Event.current;
            if (!hasPoints || e.type != EventType.MouseDown || e.button != 0 || !LastPlot.Contains(e.mousePosition)) return false;
            double fraction = (e.mousePosition.x - LastPlot.x) / LastPlot.width;
            double value = Math.Round(xMin + fraction * (xMax - xMin));
            step = value >= long.MaxValue ? long.MaxValue : (long)Math.Max(0, value);
            e.Use();
            return true;
        }
        internal void Draw(Rect rect, int version, AnalysisMetric metric, long? selectedStep, List<AnalysisRun> selected,
            Dictionary<string, AnalysisSeries> curves, Dictionary<string, Color> colors, string title,
            GUIStyle heading, GUIStyle small, GUIStyle right)
        {
            if (Event.current.type != EventType.Repaint) return;
            Fill(rect, Panel);
            GUI.Label(new Rect(rect.x + 14, rect.y + 5, rect.width - 330, 27), title, heading);
            GUI.Label(new Rect(rect.xMax - 308, rect.y + 5, 294, 27), "Нажмите на график, чтобы выбрать шаг обучения", right);
            LastPlot = new Rect(rect.x + 82, rect.y + 43, rect.width - 128, rect.height - 75);
            int w = Math.Min(1800, Math.Max(2, Mathf.RoundToInt(LastPlot.width)));
            int h = Math.Min(900, Math.Max(2, Mathf.RoundToInt(LastPlot.height)));
            if (version != revision || texture == null || texture.width != w || texture.height != h)
            {
                PrepareTexture(w, h);
                hasPoints = SetAxes(metric, selectedStep, selected, curves);
                if (hasPoints) RenderSeries(selected, curves, colors);
                revision = version;
            }
            if (!hasPoints)
            {
                string hint = selected.Count == 0 ? "Откройте «Выбор запусков», чтобы построить график." : "Для выбранных запусков пока нет измерений этой метрики.";
                GUI.Label(new Rect(rect.x + 15, rect.center.y - 18, rect.width - 30, 34), hint, small);
                return;
            }
            var plot = LastPlot;
            for (int i = 0; i <= 10; i++)
            {
                double number = yMin + i * yTick;
                if (number > yMax + yTick * 0.001) break;
                float y = plot.yMax - (float)((number - yMin) / (yMax - yMin)) * plot.height;
                Fill(new Rect(plot.x, y, plot.width, 1), Grid);
                if (Math.Abs(number) < yTick * 0.00001) number = 0;
                double label = metric == AnalysisMetric.SuccessRate ? number * 100 : number;
                GUI.Label(new Rect(rect.x + 3, y - 10, plot.x - rect.x - 11, 20), ExperimentApp.ChartNumber(label), right);
            }
            for (int i = 0; i <= 10; i++)
            {
                double number = xMin + i * xTick;
                if (number > xMax + xTick * 0.001) break;
                float x = plot.x + (float)((number - xMin) / (xMax - xMin)) * plot.width;
                Fill(new Rect(x, plot.y, 1, plot.height), Grid);
                string label = number >= 1e8 ? ExperimentApp.ChartNumber(number) : number.ToString("N0", ExperimentApp.AnalysisCulture);
                float width = small.CalcSize(new GUIContent(label)).x + 2;
                GUI.Label(new Rect(x - width / 2, plot.yMax + 3, width, 20), label, small);
            }
            Fill(new Rect(plot.x, plot.yMax, plot.width, 1), Axis);
            Fill(new Rect(plot.x, plot.y, 1, plot.height), Axis);
            GUI.DrawTexture(plot, texture, ScaleMode.StretchToFill, true);
            if (selectedStep.HasValue)
            {
                float marker = plot.x + (float)((selectedStep.Value - xMin) / (xMax - xMin)) * plot.width;
                for (float y = plot.y; y < plot.yMax; y += 8)
                    Fill(new Rect(marker - 1, y, 2, Math.Min(5, plot.yMax - y)), Color.white);
                Fill(new Rect(marker - 3, plot.y - 3, 6, 3), Color.white);
            }
        }
        private bool SetAxes(AnalysisMetric metric, long? selectedStep, List<AnalysisRun> selected, Dictionary<string, AnalysisSeries> curves)
        {
            double low = double.PositiveInfinity, high = double.NegativeInfinity;
            long first = long.MaxValue, last = 0;
            foreach (var run in selected)
            {
                if (!curves.TryGetValue(run.RunId, out var series)) continue;
                foreach (var p in series.Points)
                {
                    first = Math.Min(first, p.Step); last = Math.Max(last, p.Step);
                    low = Math.Min(low, p.Value); high = Math.Max(high, p.Value);
                }
            }
            if (double.IsPositiveInfinity(low)) return false;
            if (selectedStep.HasValue)
            {
                first = Math.Min(first, selectedStep.Value);
                last = Math.Max(last, selectedStep.Value);
            }
            if (first == last) first = 0;
            xTick = Math.Max(1, Math.Ceiling(NiceTick((last - (double)first) / 5)));
            xMin = Math.Floor(first / xTick) * xTick;
            xMax = Math.Max(xMin + xTick, Math.Ceiling(last / xTick) * xTick);
            if (metric == AnalysisMetric.SuccessRate || metric == AnalysisMetric.Epsilon)
            { yMin = 0; yMax = 1; yTick = 0.25; return true; }

            double padding = high > low ? (high - low) * 0.045 : Math.Max(0.001, Math.Abs(low) * 0.08);
            if (low == 0 && high == 0) padding = 1;
            bool nonNegative = metric != AnalysisMetric.MeanReturn && low >= 0;
            double lower = nonNegative ? Math.Max(0, low - padding) : low - padding;
            yTick = NiceTick((high + padding - lower) / 4);
            yMin = Math.Floor(lower / yTick) * yTick;
            yMax = Math.Max(yMin + yTick, Math.Ceiling((high + padding) / yTick) * yTick);
            return true;
        }
        private static double NiceTick(double target)
        {
            if (target <= 0) return 1;
            double factor = Math.Pow(10, Math.Floor(Math.Log10(target)));
            double ratio = target / factor;
            if (ratio <= 1) return factor;
            if (ratio <= 2) return 2 * factor;
            if (ratio <= 2.5) return 2.5 * factor;
            return (ratio <= 5 ? 5 : 10) * factor;
        }
        private void PrepareTexture(int w, int h)
        {
            if (texture != null && texture.width == w && texture.height == h) { Array.Clear(pixels, 0, pixels.Length); return; }
            Dispose();
            texture = new Texture2D(w, h, TextureFormat.RGBA32, false) { filterMode = FilterMode.Bilinear, wrapMode = TextureWrapMode.Clamp };
            pixels = new Color32[w * h];
        }
        private void RenderSeries(List<AnalysisRun> selected, Dictionary<string, AnalysisSeries> curves, Dictionary<string, Color> colors)
        {
            int w = texture.width, h = texture.height;
            foreach (var run in selected)
            {
                if (!curves.TryGetValue(run.RunId, out var s)) continue;
                Color32 color = colors[run.RunId];
                int px = 0, py = 0;
                for (int i = 0; i < s.Points.Count; i++)
                {
                    var p = s.Points[i];
                    int x = PixelAt((p.Step - xMin) / (xMax - xMin), w);
                    int y = PixelAt((p.Value - yMin) / (yMax - yMin), h);
                    if (i > 0) DrawSegment(px, py, x, y, color, w, h);
                    if (s.Points.Count <= 20 || i == s.Points.Count - 1)
                        for (int j = -2; j <= 2; j++) for (int k = -2; k <= 2; k++)
                            if (j * j + k * k <= 5) PutPixel(x + j, y + k, color, w, h);
                    px = x; py = y;
                }
            }
            texture.SetPixels32(pixels); texture.Apply(false, false);
        }
        private static int PixelAt(double position, int size)
        {
            if (!(position > 0)) return 0;
            return position >= 1 ? size - 1 : Mathf.RoundToInt((float)(position * (size - 1)));
        }
        private void DrawSegment(int x, int y, int targetX, int targetY, Color32 color, int w, int h)
        {
            int dx = Math.Abs(targetX - x), dy = Math.Abs(targetY - y);
            int sx = x < targetX ? 1 : -1, sy = y < targetY ? 1 : -1, error = dx - dy;
            while (true)
            {
                PutPixel(x, y, color, w, h);
                if (dx >= dy) PutPixel(x, y + 1, color, w, h);
                else PutPixel(x + 1, y, color, w, h);
                if (x == targetX && y == targetY) break;
                int twice = error * 2;
                if (twice > -dy) { error -= dy; x += sx; }
                if (twice < dx) { error += dx; y += sy; }
            }
        }
        private void PutPixel(int x, int y, Color32 color, int w, int h)
        {
            if ((uint)x < (uint)w && (uint)y < (uint)h) pixels[y * w + x] = color;
        }
        private static void Fill(Rect r, Color color)
        {
            Color old = GUI.color; GUI.color = color; GUI.DrawTexture(r, Texture2D.whiteTexture); GUI.color = old;
        }
        public void Dispose()
        {
            if (texture != null) UnityEngine.Object.Destroy(texture);
            texture = null; pixels = null;
        }
    }
}
