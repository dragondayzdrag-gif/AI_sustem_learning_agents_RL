using System;
using System.IO;
using TanksAI.Core;

internal static class TransferInputEncoding
{
    private const string Prefix = "blame-input-v1:";

    // Метка целиком хранится в штатном поле Notes и переходит в checkpoint вместе с профилем.
    public static string Resolve(ExperimentSettings settings, int? observationSize = null, bool legacy = false)
    {
        string notes = settings.Notes;
        if (notes == null || !notes.StartsWith(Prefix, StringComparison.Ordinal)) return null;
        string name = notes switch
        {
            Prefix + "xy1200" => "xy1200",
            Prefix + "polar300" => "polar300",
            Prefix + "xy300" => "xy300",
            _ => throw new InvalidDataException("Неизвестная кодировка blame-input-v1 в Notes.")
        };
        if (legacy || settings.Sensor != SensorKind.Lidar || settings.LidarOnly || settings.LidarPosition ||
            settings.LidarRotate || settings.Shooting || settings.Device != TrainingDevice.CPU ||
            settings.Width != 480 || settings.Height != 320 || (observationSize ?? settings.ObservationSize) != 38)
            throw new InvalidDataException("Для blame-input-v1 нужны современный Lidar с 38 входами, CPU, арена 480×320 и отключённые LidarOnly, LidarPosition, LidarRotate и Shooting.");
        return name;
    }

    // Берём ту же ближайшую цель и уже вычисленное расстояние до штатного ограничения.
    public static void Apply(ExperimentSettings settings, float[] output, float dx, float dy, float distance)
    {
        string name = Resolve(settings, output.Length);
        if (name == null) return;
        if (name == "polar300")
        {
            output[^1] = distance / 300f;
            return;
        }
        float scale = name == "xy1200" ? 1200f : 300f;
        output[^2] = dx / scale;
        output[^1] = dy / scale;
    }
}
