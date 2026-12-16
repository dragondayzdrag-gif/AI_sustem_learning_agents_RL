# Упаковка обученных весов в SQLite

Передайте каталог с `profile.json`, `training.json` и `weights.bin` и новый путь к SQLite. `training.json` включает `algorithm`, `trainingSeed` и фактическое число переходов `trainingTransitions`. Для каждого блока `QNetwork.ParameterBlocks` файл весов содержит длину `int32` и значения `float32` в порядке .NET, little endian. Профиль задаёт сеть с четырьмя движениями и входом только из лучей лидара, а также 30 эпизодов штатной оценки.

```powershell
dotnet run --project tools/lidar-rl/pack/LidarPack.csproj -c Release -- artifacts/lidar-rl/train/ppo-42 artifacts/lidar-rl/eval/ppo-42.db
```

Упаковщик записывает метаданные обучения, хеш и веса, фактический шаг контрольной точки и 30 оценочных эпизодов с температурой и длительностью действия из профиля. Он сверяет восстановленные настройки и веса и повторяет оценку через загрузчик модели Unity-ядра. Продолжение из файла использует DQN со свежими Adam и replay.
