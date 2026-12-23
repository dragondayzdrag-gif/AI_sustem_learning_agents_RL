# tanksAI

## Эра Блейма и перенос навыков

[Цель за стеной](docs/blame-series/telegram-046/README.md) · [Видео, 40 секунд](docs/blame-series/telegram-046/tanksAI-046.mp4) · [Подпись для Telegram](<docs/blame-series/telegram-046/Пост для Telegram.txt>). Две версии одного заезда, сравнение по 4 896 парам и время до сохранения сети.

[Выбор одной сети для двух задач](docs/blame-series/joint-choice.md). При отборе по 2 000 ходов вместо 20 000 на отложенных заездах сохранилось минимум 98,51 % лучшего результата постоянного варианта. При переборе всех троек карт минимум 96,56 %. Анализ по архиву 043–046.

[Стоимость отбора по попаданиям](docs/blame-series/manual-cadence.md). В архиве при одинаковых 5 млн игровых ходов отбор по последним 25 проверкам сохранил 97,80 % доступных поздних попаданий, по каждой второй проверке — 80,91 %.

[Раунд 046](docs/blame-series/round-046.md) завершил проверку переноса в обе стороны. На сложных картах с тремя целями E уступила A в среднем 25,60 цели, если обе обучались с одной. При обучении с тремя E была впереди на 20,60 цели. [Отчёт Word](<docs/blame-series/review-046/Эра Блейма — перенос с одной цели на три 046.docx>).

[Ранний выбор по попаданиям](docs/blame-series/manual-split.md) на двух стартах после 500 тысяч шагов выбрал E134 во всех десяти случаях. Это результат на конкретной истории, который требует проверки на новых запусках.

[Сводка ожидания после паузы](docs/blame-series/waiting-time.md) охватывает десять раундов. В пределах следующих 10 000 ходов ожидание сократилось с 4 148 до 1 611 ходов. Показаны и потери.

[Прямой замер времени обучения](docs/blame-series/combined-speed.md) показал сокращение полного времени на 64,73 % на одном CPU. От запуска до готового снимка медианы 25,05 и 8,98 с. Получены те же 16 состояний сети.

[Проверка сопоставления шести обучений](docs/blame-series/pairing-sensitivity.md). В восьми сравнениях D с A исходное правило дало три успешные пары из шести. При изменении пар можно получить иной вывод на тех же весах. Это дополнительная проверка чувствительности.

[Разбор 001–040](docs/blame-series/scientist-review-040/review.md) · [Отчёт Word](<docs/blame-series/scientist-review-040/Эра Блейма — накопительный разбор 001–040.docx>) · [Прогнозы и факты 031–040](docs/blame-series/scientist-review-040/forecasts.md) · [Контекст для ИИ](<docs/blame-series/scientist-review-040/Контекст для другого ИИ.txt>) · [Текст поста](<docs/blame-series/scientist-review-040/Пост для канала.txt>).

В 012–040 сверены 38 280 итоговых заездов. После изменения проверки входных данных выявлены все 40 контрольных искажений. В самих запусках подмен не обнаружено.

[Ускорение обновления Adam](docs/blame-series/adam-speed.md) прошло сравнение на 16 парах. На CPU в .NET 8 время полного процесса уменьшилось на 11,73 % по медиане парных отношений. Все снимки совпали побайтно.

[Повторная оценка 48 сетей](docs/blame-series/panel-shift.md) показывает, как две карты влияют на средний счёт и почему для сравнения двух алгоритмов нужны одни и те же условия.

[Проверка момента переключения](tools/blame-series/transfer/README.md#контроль-момента-переключения) сохраняет общее время высокой температуры на трёх стартах одной и той же сети. Вторая версия получает расписание соседнего старта.

[Проверка короткого отбора](tools/blame-series/transfer/README.md#два-или-три-старта-до-длинной-оценки) сравнивает 8 000 и 12 000 ходов на сеть. Карты для отбора и длинной игры проверяются по фактической геометрии.

[Распределение случайных действий](tools/blame-series/transfer/README.md#распределение-случайных-действий-в-обучении) проверяется отдельно от температуры выбора на готовых весах. В инструкции приведены формат истории и способ воспроизвести оба контрольных запуска.

[Разбор 001–030](docs/blame-series/scientist-review-030/review.md) · [Отчёт Word](<docs/blame-series/scientist-review-030/Эра Блейма — накопительный разбор 001–030.docx>) · [Прогнозы и факты 021–030](docs/blame-series/scientist-review-030/forecasts.md).

[Ускорение слоя с 38 входами](docs/blame-series/dense-speed.md). В новой серии из 16 пар полный процесс обучения занял на 19,79 % меньше времени. Совпали все сжатые снимки. Измерение относится к CPU с вектором из восьми чисел.

[Скорость полного обучения](docs/blame-series/gradient-speed.md). В 16 парах процесс занял 64,60 % прежнего времени по медиане отношений. Все снимки совпали побайтно.

[Выбор профиля до обучения](docs/blame-series/profile-transfer.md) и [сокращение проверки сети](docs/blame-series/probe-subsets.md). Две маленькие сети с показами в 027–028 обошлись дороже одной большой при каждом порядке сравнения.

[Проверка скорости продолжения](docs/blame-series/resume-speed.md). На 12 парах снимков медиана времени запуска с продолжением на 128 шагов и повторным сохранением снизилась с 10,92 до 0,72 с.

[Ручные опыты со стрельбой](docs/blame-series/manual-hits.md). E134 была четвёртой по раннему счёту и первой по числу попаданий. Сравнили 15 400 проверочных эпизодов, разделили попадания и касания.

[Одна сеть или две](docs/blame-series/task-cost.md) — сравнение стоимости при одинаковых требованиях к обеим задачам.

[Выбор сети по коротким заездам](docs/blame-series/shortlist.md) — проверка на 114 обученных моделях и ручных срезах.

[Разбор 001–020](docs/blame-series/scientist-review-020/review.md) · [Отчёт Word](<docs/blame-series/scientist-review-020/Эра Блейма — накопительный разбор 001–020.docx>) · [Прогнозы и факты](docs/blame-series/scientist-review-020/forecasts.md).

[Сравнение раундов и условия проверки](docs/blame-series/transfer-overview.md) · [Научный журнал](docs/blame-series/literature.md) · [Воспроизведение](tools/blame-series/transfer/README.md)

[Разбор 11 длительных запусков DQN](#эффективность-обучения-dqn) · [Графики и настройки компактной сети E130](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E130/R130)

[**Открыть tanksAI в браузере**](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/) · [Последний запуск](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E148/R147) · [9 режимов поиска](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#manual) · [20 ручных конфигураций DQN](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#collection)

Управляйте агентом с клавиатуры или сенсорного экрана. В конструкторе можно взять за основу сохранённый эксперимент, изменить настройки и сохранить черновик на устройстве. Пробная арена использует фиксированную карту. Демоверсия не запускает обучение и не передаёт черновики на сервер. Постоянные данные доступны в разделе [адресов](#адреса-демоверсии-tanksai).

`tanksAI` — Unity/C# лаборатория для воспроизводимых экспериментов по обучению танка с подкреплением. Настройки эксперимента, среды, сенсоров, нейросети и обучения создаются через интерфейс и сохраняются в SQLite.

## Быстрый старт

1. Откройте проект в Unity 6.0.5.8f1 или новее.
2. Откройте сцену `Assets/TanksAI/Scenes/Laboratory.unity` либо запустите проект.
3. На странице **«Новый эксперимент»** задайте параметры, создайте эксперимент и запустите его со страницы **«Эксперименты»**.

Новая база по умолчанию создаётся как `data/tanksai.db` в редакторе Unity и в папке данных приложения в готовой сборке.

## Эффективность обучения DQN

При отдельной [проверке E130 после обучения](tools/DqnPlayback/README.md) сравнили девять способов выбора действия на 20 общих стартах. На сохранении после 4,6 млн шагов сочетание NoisyNet и Softmax при температуре 0,003 дало в среднем 474 очка, охват 84,5 из 96 участков и сбор целей в 85,8 % отрезков по 500 ходов. При 0,001 средний счёт выше, а результативных отрезков меньше. Совместное применение реализовано в отдельной утилите воспроизведения. На сайте остаются исходные результаты штатных проверок.

Срез на 17 декабря 2026 года. Из ручной серии E041–E148 отобраны все запуски с лидаром и 32 целями длительностью от пяти часов. Время считается от старта сессии и включает проверки, сохранения и паузы. Запуски E118, E129, E130, E134 и E139–E145 суммарно прошли 61 758 510 учебных шагов. В анализ вошли 6 169 полных проверок по пять эпизодов. Оценка повторялась через 10 000 шагов на стартах 10001–10005, по 25 000 ходов на эпизод. Один запуск с начальным значением 42 на конфигурацию ограничивает выводы этой серией.

| Сравнение | Одинаковые условия внутри пары | Средний счёт за эпизод |
|---|---|---|
| E129 и E130, ширина двух слоёв | Первые 400 тыс. шагов, по 200 эпизодов | 1,620 и 1,355 |
| Те же сети к пятому часу | Последние 10 полных проверок, по 50 эпизодов | 2,34 и 3,54 |
| E134 и E142, два и пять слоёв | Первые 9,65 млн шагов, по 4 825 эпизодов | 1,262 и 0,912 |
| E143 и E144, средний слой из 16 и 4 нейронов | Первые 2 млн шагов, по 1 000 эпизодов | 0,886 и 0,874 |

В E129 и E130 менялась только ширина слоёв. Число весов и смещений одной сети при оценке уменьшилось с 91 397 до 5 381. По времени от старта до записи метрики на 400 тыс. шагов получилось 19 877 и 1 687 секунд. В последнем окне к пятому часу E130 опережала E129 на 51 %. При расширении окна до 100 эпизодов средние составили 1,94 у E129 и 4,31 у E130. Величина разницы зависит от окна. В E130 между первыми и последними 500 контрольными эпизодами средний счёт вырос с 1,840 до 4,468, а стандартное отклонение средних по пяти стартам выросло с 1,16 до 2,07.

При включённом NoisyNet в [TrainingEngine.SelectAction](Assets/TanksAI/Core/TrainingEngine.cs) температура равна нулю. Агент берёт максимум оценок после добавления шума. В отдельной диагностической паре E098 и E099 результаты 4 692 эпизодов до 340 тыс. шагов совпали при разных настройках стратегии. Для проверки Softmax нужна отдельная серия с выключенным шумом.

Команда `python tools/dqn-efficiency.py` на исходном снимке `data/tanksai.db` выводит обезличенные агрегаты в JSON. [Скрипт](tools/dqn-efficiency.py) открывает SQLite только для чтения и проверяет состав пар, интервалы и полноту проверок. Публичный каталог использует сокращённые временные ряды. Для расчёта времени по меткам UTC нужен локальный журнал.

## Среда Python L1

Стандартные настройки повторяют исходную Python-среду:

- арена 1200×800;
- танк `tank_2`, 96×96, стартует в `(600, 400)` лицом вверх;
- цели и стены имеют размер 64×64;
- планировка стен `create_L_1` содержит исходные 40 блоков;
- лидар строит исходные 16 лучей при `level=4`, `mirrored=true`, `start_angle=90`.

Действия сети имеют исходный порядок: `0 — влево`, `1 — вправо`, `2 — вверх`, `3 — вниз`, `4 — выстрел` при включённой стрельбе. К каждому типу сенсора добавляются шесть исходных признаков: ориентация `up/down/left/right`, угол до ближайшей цели и её расстояние. Поэтому стандартный Lidar даёт `16 × 2 + 6 = 38` входов. Пули имеют исходный белый круг диаметром 20 и могут выпускаться на каждом действии «выстрел».

Визуализация использует те же PNG-спрайты, цвета и рассчитанные ядром лучи. Лидары видны по умолчанию, когда выбран вход `Lidar`; они выходят из центра корпуса и перекрываются стенами и танком, как на исходном изображении Python. Для чёткого пиксельного рисунка спрайты импортируются без mipmap и сжатия, с фильтром Point. При запуске обучения арена открывается в крупном режиме; кнопка **«К панели»** возвращает подробные метрики. Пользователь может переключить планировку на ручную и изменить каждый параметр через UI.

## Эксперименты и анализ

### Как продолжить остановленное обучение

1. Нажмите **«Стоп и сохранить»** на арене или **«Остановить и сохранить»** на панели. Дождитесь статуса **«Остановлен»**.
2. Чтобы сразу продолжить, нажмите **«Возобновить»**. После перезапуска приложения откройте ту же базу, перейдите в **«Эксперименты»** и выберите нужный профиль.
3. Выберите **CPU** или **GPU · OpenCL**. В карточке нужного запуска нажмите **«Возобновить с последнего сохранения»**. Приложение восстановит состояние обучения, включая seed и оставшийся лимит шагов. Например, после остановки на шаге 400 из 1 000 останется 600 шагов.

Исходная запись останется в истории. У нового запуска появится ссылка на её номер. Для прерванного запуска доступен последний записанный шаг. При повреждении сохранения программа сообщит об ошибке. Если лимит исчерпан или нужна более ранняя точка, в поле **«Шаги»** укажите дополнительное число шагов, откройте **«Сохранения»**, выберите точку и нажмите **«Продолжить обучение из выбранного сохранения»**. Кнопка **«Запустить обучение»** начинает новый запуск с нуля.

### Выбор CPU или GPU

Устройство по умолчанию задаётся в **«Новый эксперимент» → «Обучение»**. У существующего эксперимента переключатель **«Обучать на»** действует для старта и продолжения. После повторного открытия базы показывается устройство последнего запуска с записанным выбором. Старые профили по умолчанию используют CPU.

На GPU через OpenCL выполняются прямой и обратный проходы минибатча DQN, расчёт ошибок и градиентов. Симуляция, выборка опыта, ограничение нормы градиента и Adam остаются на CPU. Для небольших сетей и коротких запусков CPU может быть быстрее. Различия округления могут со временем изменить траекторию. На панели обучения видно фактическое устройство. Если драйвер не предоставляет GPU с OpenCL 1.2, выберите CPU и повторите запуск. Веса и сохранения доступны без GPU.

### Эра Блейма

На вкладке **«Эра Блейма»** выберите эксперимент, задайте бюджет и нажмите **«Запустить исследование»**. Для локальной серии оставьте число вызовов Codex и запросов статей равным нулю. Укажите достаточно шагов, чтобы каждая модель прошла прогрев и выполнила обновления сети.

Под каждую гипотезу лаборатория обучает контроль и кандидата с одинаковыми начальными seed и бюджетом шагов. Кандидат меняет один механизм DQN. В истории серии видны программа, статья, карты и число стен, захваты целей, награда, затраты и причина остановки. При выделенном месте для контрольных точек модель кандидата можно открыть на арене. Параметр памяти задаёт расчётный предел одной модели в МиБ.

Положительный лимит запросов статей разрешает поиск аннотаций arXiv. Положительный лимит вызовов Codex разрешает отправлять локальному CLI сводку настроек, выбранные источники и результаты прежних проверок для предложения программы. Каждый вызов учитывается в бюджете. Результаты первого парного сравнения приведены в [отчёте](docs/BLAME_ERA.md).

### Чат в лаборатории

Откройте [Windows-плеер с библиотекой](scripts/watch-models.cmd), перейдите на вкладку **«Чат»** и выберите эксперимент справа. В режиме **«Команды»** Enter отправляет команду напрямую лаборатории. Профиль задаёт seed и число шагов по умолчанию.

| Что написать | Что произойдёт |
| --- | --- |
| `список экспериментов` | Покажет названия и короткие ID из открытой базы. |
| `запусти эксперимент seed 44 на 1000 шагов` | Создаст запуск выбранного профиля. Его номер появится в чате после записи в SQLite. |
| `статус` | Покажет ход текущего локального обучения или последний сохранённый запуск выбранного эксперимента. |
| `пауза`, `продолжи`, `сохрани модель`, `оцени модель`, `стоп` | Управляет обучением в этом плеере. При остановке сохраняется контрольная точка. |
| `покажи модель` | Откроет арену с последней моделью выбранного эксперимента. |

Для свободного вопроса выберите **«Codex»**. Например, «Объясни, что показывает средняя награда моего последнего запуска» или «Запусти этот профиль на тысячу шагов с seed 44». Перед изменением состояния лаборатория показывает действие и его параметры. Кнопка **«Выполнить»** применяет их. Ответ о запуске или его завершении приходит от лаборатории.

Режим Codex использует установленный в Windows `codex.exe`, текущий вход в Codex и интернет-соединение. Состояние входа можно проверить командой `codex login status`. В модель передаются набранное сообщение, сводка выбранного эксперимента и последние реплики режима Codex. У вкладки собственная переписка на время работы с открытой базой. Локальные команды доступны и без входа.

### Как посмотреть сохранённую модель

В Windows [откройте библиотеку проекта](scripts/watch-models.cmd) двойным щелчком. Плеер запустится с базой `data/tanksai.db`, в которую пишет локальный мост.

1. Откройте **«Эксперименты»**, выберите эксперимент и найдите нужный запуск по seed. Кнопка **«Смотреть модель»** откроет арену с последними сохранёнными весами этого запуска.
2. Чтобы посмотреть более раннюю версию, нажмите **«Сохранения» → «Смотреть»** напротив нужного шага обучения. Если модель хранится в другом файле SQLite, укажите его через **«База и сервер» → «Рабочая база» → «Открыть / создать БД»**.
3. По умолчанию включена **«Демонстрация»**. По достижении учебного лимита танк продолжает играть на той же арене с накопленным счётом. Если эксперимент заканчивает эпизод при захвате цели, следующая расстановка начнётся автоматически.
4. **«Пауза»** останавливает показ на текущем ходу. Нажмите **«Один шаг»**, чтобы посмотреть следующее действие, или **«Продолжить»**, чтобы снова включить воспроизведение. Можно изменить скорость, повторить расстановку, выбрать следующую или выйти кнопкой **«К экспериментам»**.
5. Чтобы сверить результат с записью в базе, включите **«Оценка»**. Переключение режима начинает текущую расстановку заново. В оценке действует исходный лимит шагов и виден итог эпизода. Счёт показывает число собранных целей, а сумма наград учитывает также остальные события.

Первый эпизод начинается с оценочного seed модели. Плеер использует правило выбора действий из её профиля. При температуре оценки 0 сеть выбирает действие с наибольшим выходом, при положительной температуре — по вероятностям Softmax. «Повтор действия» задаёт интервал между решениями сети. Кнопка «Один шаг» всегда продвигает физику на один ход. Просмотр работает на отдельной копии весов и среды.

Во время обучения кнопка **«Эксплуатация»** открывает непрерывный показ текущей сети. В этом режиме обучение стоит на паузе. **«Пауза»** и **«Продолжить»** управляют движением на показанной арене.

Для карты с семью стенами в библиотеке есть обученная модель **«Патруль · семь стен»**. Выберите этот эксперимент и нажмите **«Смотреть модель»**. Сеть обучена постоянно объезжать знакомую карту. [Маршрут, измерения и веса](docs/SEVEN_WALL_PATROL.md).

Для новых планировок откройте **«Лидар · PPO · свободная навигация»**. Модель училась с нуля по награде за сбор целей и штрафу за столкновение, видит только лучи. В демонстрации кнопка **«Переставить стены»** создаёт другую карту с теми же формами. Чтобы испытать свою планировку, задайте стены в редакторе настроек при размере арены 1200 × 800 и затем нажмите **«Стены из настроек»** в демонстрации. [Обучение, сравнение алгоритмов и готовые веса](docs/LIDAR_RL.md).

### Локальный мост для Codex

Из корня проекта [скрипт моста](scripts/bridge.ps1) позволяет создать эксперимент по JSON-профилю, запустить обучение и прочитать результаты в той же SQLite, которую по умолчанию открывает Unity Editor (`data/tanksai.db`). Открытый интерфейс обновляет список экспериментов и запусков примерно каждые три секунды. Поле `--db` позволяет явно выбрать другую базу, в том числе базу готового плеера.

```powershell
.\scripts\bridge.ps1 list
$profile = .\scripts\bridge.ps1 create --profile .\docs\profiles\lidar-hard.json | ConvertFrom-Json
if ($LASTEXITCODE -ne 0) { throw 'Ошибка создания профиля' }
foreach ($seed in 42, 43, 44) {
    .\scripts\bridge.ps1 train --experiment $profile.experiment_id --seed $seed --steps 250000
    if ($LASTEXITCODE -ne 0) { throw "Ошибка запуска для seed $seed" }
}
```

Повторный `create` для того же профиля возвращает сохранённый идентификатор. Каждый вызов `train` начинает отдельный запуск с нуля и выдаёт строки JSON о ходе обучения. Во втором терминале можно прочитать состояние последнего запуска.

```powershell
$all = .\scripts\bridge.ps1 list | ConvertFrom-Json
$lidar = $all.experiments | Where-Object name -eq 'Лидар · семь стен · эпизод 100' | Select-Object -First 1
$history = .\scripts\bridge.ps1 runs --experiment $lidar.experiment_id | ConvertFrom-Json
if ($history.runs.Count -gt 0) {
    .\scripts\bridge.ps1 status --run $history.runs[0].run_id
}
```

В ответе `status` поле `evaluation.mean_score` показывает среднее число захватов в последней оценке. Рядом указаны её шаг и число эпизодов. Контрольная точка доступна в Unity на странице «Эксперименты». Команда `.\scripts\test-bridge.ps1` проверяет весь цикл на временной базе.

Чтобы остановить запущенное через мост обучение, скопируйте `run_id` нужной строки из `runs` и передайте его команде `.\scripts\bridge.ps1 stop --run <run_id>`. Ответ `stop_requested: true` подтверждает получение запроса. Проверьте готовность через `status --run <run_id>`. У штатно остановленного запуска `status` равен `stopped`, время `ended_utc` заполнено и `checkpoint.step` совпадает с `steps`. В Unity из этой точки можно продолжить обучение.

### Сравнение нескольких экспериментов

Во вкладке **«Анализ»** выберите запуски в каталоге. Поиск помогает найти эксперимент по имени. Можно добавить весь эксперимент или отдельные seed из разных экспериментов. В таблице под графиком у каждого запуска свой цвет, значение показателя и шаг измерения. По горизонтали отложены переходы среды. Короткий запуск заканчивается на своём последнем измерении.

Чтобы сравнить качество к одному бюджету, нажмите на график или введите точный шаг. Таблица покажет последнее сохранённое измерение каждого запуска к этому моменту, его фактический шаг и число эпизодов. Например, при выборе 100 000 для запуска с замерами на 96 851 и 106 851 будет показан результат с шага 96 851. До первого замера ячейка остаётся пустой. Кнопка «К последним» возвращает итоговые значения.

Для проверки качества выбирайте **«Оценка»** и средний счёт — число собранных целей за эпизод. Доля успехов показывает, в какой части эпизодов танк собрал хотя бы одну цель. При сравнении учитывайте лимит шагов эпизода, число оценочных эпизодов и начальный seed оценки. Если оценку вручную повторили на том же шаге, в среднее и количество входят все записанные эпизоды этого шага.

В режиме **«Обучение»** отображаются эпизоды тренировочных сред. В **«Диагностике»** доступны ошибка обучения (loss), TD-ошибка, ε, размер replay, число обновлений и скорость. Новые запуски сохраняют диагностику на каждом шаге, кратном 1 000, при промежуточной записи и завершении. У старых запусков отображаются фактически сохранённые замеры. При длинной истории график сохраняет крайние точки и экстремумы по интервалам. CSV выбранной фазы содержит все исходные шаги и идентификаторы эксперимента и запуска.

То же сравнение доступно через локальный мост. Например, этот вызов берёт все запуски пяти последних экспериментов с историей. Для своего набора можно передать `--runs` и идентификаторы отдельных запусков через запятую.

```powershell
$experiments = (.\scripts\bridge.ps1 list | ConvertFrom-Json).experiments
$ids = @($experiments | Where-Object runs -gt 0 | Select-Object -First 5 -ExpandProperty experiment_id)
if ($ids.Count) {
    .\scripts\bridge.ps1 compare --experiments ($ids -join ',') --phase eval --metric MeanScore --step 100000
}
```

Для получения графиков целиком опустите `--step`. Для каждого запуска ответ содержит точки со своим `step`, значением `value` и количеством эпизодов `episodes` у эпизодических показателей.

### Результаты обучения

Почему жадная политика застревает, сколько целей собирает случайное управление и как проверить следующий вариант DQN — в [разборе «hard_test — копия 14»](docs/EXPERIMENT_2026-11-24.md).

Для этой карты доступен [профиль DQN с лидаром](docs/LIDAR_PROFILE.md) с настройками из формы Unity и результатами сравнения на трёх seed обучения.

SQLite хранит неизменяемые настройки эксперимента, запуски, эпизоды, метрики, события и полные checkpoint. На странице **«Анализ»** доступны графики обучения или оценки, сравнение запусков и экспорт эпизодов в CSV.

При открытии сохранённых настроек недостающие поля из ранних версий автоматически дополняются текущими значениями по умолчанию. Исходная запись и её контрольная сумма при этом не изменяются.

`saves/` — неизменяемый архив Python-экспериментов. Он не импортируется автоматически и не используется новым обучением.

## Возможности из Python-версии

Через UI доступны три исходных семейства наблюдений (`Lidar`, координаты/угол до цели и `Grid`), пять стратегий действий (`Greedy`, `LinearRandom`, `FixedRandom`, `Softmax`, `EpsilonGreedy`), стрельба, все награды, параметры среды и архитектура MLP. Отдельные ширина, высота и размер клетки Grid сохраняются вместе с экспериментом. Режим **«Эксплуатация»** выполняет выбранную стратегию без обучения в отдельной среде, а **«Оценить»** использует жадную политику.

Стандартные награды соответствуют исходному `config_neural.yml`: захват `1`, попадание пулей `0`, шаг `-0.001`, столкновение `0`, выстрел `-0.01`. Стандартный лимит эпизода — 25 000 шагов, как было описано и заложено счётчиком Python L1.

Оптимизированный learner намеренно отличается от старого цикла: поддерживает несколько сред, n-step return, prioritized replay, Huber loss, Double/Dueling DQN, NoisyNet, изолированную оценку и полное восстановление состояния. Подробная построчная сверка и перечень исправленных ошибок Python находятся в [docs/PYTHON_COMPATIBILITY.md](docs/PYTHON_COMPATIBILITY.md).

## Проверка

```powershell
.\scripts\test.ps1 -Benchmark -Learning
.\scripts\test.ps1 -Gpu
.\scripts\unity.ps1 Verify
.\scripts\compile-runtime.ps1
```

Для автономной визуальной проверки в development-сборке используется сценарий `--smoke-output`: он делает снимки всех экранов, выполняет запуск, оценку и checkpoint.

Для проверки остановки и продолжения запустите development-плеер с `--db <новая-пустая-база> --smoke-output <папка-снимков> --smoke-resume`. Добавьте `--smoke-gpu`, чтобы проверить переход с CPU на GPU. Для `-Gpu` и `--smoke-gpu` нужен работающий драйвер OpenCL с видеокартой.
Сценарий отдельно сохраняет крупный вид арены с лидарами и обычную панель обучения; пустые снимки, отсутствие лидаров и лучи за пределами арены считаются ошибкой. Один из кадров проверяет смещённый от центра танк. Для съёмки UI запустите development-плеер с видимым окном и `-force-d3d11`: скрытое окно может возвращать чёрные кадры. `compile-runtime.ps1` проверяет компиляцию C#-ядра и Unity Runtime даже без активной лицензии Editor.

## Сервер и Google Cloud

Worker запускается без графики и работает с локальной SQLite-копией:

```text
dotnet TanksAI.Worker.dll --train --db /data/experiments.db --experiment <id> --seed 42
```

Сохраните снимок БД в интерфейсе, запустите отдельную копию на каждую серверную задачу, а затем импортируйте законченные результаты. Dockerfile находится в `deploy/`.

Подробности слоёв — в [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).


## Обновление снимка

Сайт показывает снимок базы на 16 декабря 2026 года. В нём 148 экспериментов, 147 запусков и 76 402 эпизода. У девяти конфигураций пока нет запусков. На графиках сохранены края и локальные экстремумы рядов. Итоговые показатели рассчитаны до прореживания. Даты в интерфейсе показаны по Москве.

В архиве собраны последние 20 ручных конфигураций DQN на дату снимка, с E129 по E148. Все используют Double DQN, Dueling, NoisyNet, приоритетный выбор опыта и возврат за три шага. У 12 конфигураций есть полные проверки. Каждая включает пять заездов на повторяемых стартах 10001–10005. Краткие и неполные записи доступны в полном каталоге.

На общей дистанции в 400 тысяч шагов обучения E129 набрал 324 цели за 200 проверочных заездов, E130 — 271. Внутри запуска E130 средний результат вырос с 1,840 до 4,468 при сравнении первых и последних 500 заездов. У E134 он вырос с 1,154 до 1,330, у E148 остался на уровне 0,834. Длительность и условия различаются. Результат одной конфигурации не доказывает превосходства конкретного датчика или размера сети.

На главной странице сравниваются девять способов выбора хода для одного сохранения E130 после 4,6 млн шагов. В обучении использовались Double DQN, Dueling и NoisyNet. При воспроизведении на 20 общих стартах с фиксированными весами сочетание NoisyNet и Softmax при температуре 0,003 дало в среднем 474 очка и 85,8 % отрезков с целями. При 0,001 средний счёт выше (542,75), а доля результативных отрезков ниже (52,9 %). [Методика проверки](tools/DqnPlayback/README.md) отделяет эти заезды от исходного журнала обучения.

Обе записи показывают E130 без пропусков в темпе 26 ходов в секунду. На старте 40008 при температуре 0,003 показаны первые 500 ходов и 12 собранных целей. На старте 40012 при температуре 0,001 показаны последние 500 ходов, за которые счёт вырос с 982 до 1 008.

Закройте процессы, которые пишут в исходную базу. Для выгрузки нужны Python 3.10 или новее и локальная база. Номера подборки зафиксированы для этого доклада. При замене выборки сверяйте настройки, номера запусков и видео с данными, затем обновите условия выборки и проверки в экспорте и интерфейсе. Выполните в корне проекта следующие команды.

```powershell
python -B tools/export-web.py
python -B tools/export-web.py --check
python -B tools/web-registry.py --write
python -B tools/web-registry.py
python -m http.server 8080 --bind 127.0.0.1 --directory web
```

Для проверки готового сайта без базы достаточно двух последних команд. Откройте локальный сервер на порту 8080, проверьте конструктор, последний запуск и просмотр видео. При обновлении снимка проверьте обезличивание, даты, числа и адрес последнего запуска. Включите сайт и три реестра в один коммит. В GitHub Pages публикуется только содержимое `web/`, корень ветки `gh-pages`. Для новой публикации используйте дерево `HEAD:web` и текущую вершину `origin/gh-pages` как родителя. Обычная отправка без принудительной перезаписи защищает от потери чужих изменений.

<!-- tanksAI-public-links:start -->
## Адреса демоверсии tanksAI

[Открыть демоверсию](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/) · [Исходный код](https://github.com/dragondayzdrag-gif/AI_sustem_learning_agents_RL) · [Ветка публикации](https://github.com/dragondayzdrag-gif/AI_sustem_learning_agents_RL/tree/gh-pages)

Все страницы и файлы открыты для чтения без входа. У сайта один домен. Ссылки из меню, кнопок и счётчиков ведут в разделы ниже. Внешних переходов из приложения нет.

- [Обзор, запись агента и ручное управление](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#overview) · [Прямой адрес страницы](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/index.html)
- [Каталог экспериментов и результаты](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments)
- [Конструктор](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#constructor). Форма сохраняет черновики в браузере без HTTP-запроса. Обучение отключено.
- [Показатели и настройки всех опытов](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/index.json). Браузер загружает индекс и отдельные JSON по GET без авторизации.
- [Девять режимов поиска целей в E130](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#manual). Средний счёт, регулярность поиска и охват арены после обучения.
- [Ручные эксперименты DQN с E129 по E148](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#collection). Сравнение на равной дистанции, прогресс и переходы к графикам.

<details><summary>Прямые ссылки на параметры, запуски и графики</summary>

Номера действуют в пределах снимка. Нажмите номер запуска, чтобы увидеть его результаты, или JSON, чтобы скачать данные для графика.

| Параметры | Запуски и данные |
| --- | --- |
| [E148](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E148) | [R147](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E148/R147) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R147.json)) |
| [E147](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E147) | [R146](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E147/R146) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R146.json)) |
| [E146](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E146) | [R145](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E146/R145) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R145.json)) |
| [E145](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E145) | [R144](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E145/R144) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R144.json)) |
| [E144](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E144) | [R143](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E144/R143) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R143.json)) |
| [E143](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E143) | [R142](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E143/R142) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R142.json)) |
| [E142](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E142) | [R141](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E142/R141) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R141.json)) |
| [E141](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E141) | [R140](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E141/R140) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R140.json)) |
| [E140](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E140) | [R139](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E140/R139) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R139.json)) |
| [E139](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E139) | [R138](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E139/R138) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R138.json)) |
| [E138](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E138) | [R137](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E138/R137) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R137.json)) |
| [E137](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E137) | [R136](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E137/R136) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R136.json)) |
| [E136](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E136) | [R135](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E136/R135) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R135.json)) |
| [E135](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E135) | Только настройки |
| [E134](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E134) | [R134](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E134/R134) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R134.json)) |
| [E133](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E133) | [R133](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E133/R133) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R133.json)) |
| [E132](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E132) | [R132](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E132/R132) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R132.json)) |
| [E131](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E131) | [R131](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E131/R131) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R131.json)) |
| [E130](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E130) | [R130](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E130/R130) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R130.json)) |
| [E129](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E129) | [R129](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E129/R129) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R129.json)) |
| [E128](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E128) | [R128](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E128/R128) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R128.json)) |
| [E127](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E127) | Только настройки |
| [E126](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E126) | [R127](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E126/R127) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R127.json)) |
| [E125](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E125) | [R126](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E125/R126) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R126.json)) |
| [E124](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E124) | [R125](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E124/R125) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R125.json)) |
| [E123](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E123) | [R124](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E123/R124) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R124.json)) |
| [E122](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E122) | [R123](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E122/R123) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R123.json)) |
| [E121](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E121) | [R122](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E121/R122) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R122.json)) |
| [E120](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E120) | [R121](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E120/R121) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R121.json)) |
| [E119](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E119) | [R120](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E119/R120) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R120.json)) |
| [E118](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E118) | [R119](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E118/R119) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R119.json)) |
| [E117](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E117) | [R118](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E117/R118) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R118.json)) |
| [E116](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E116) | [R117](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E116/R117) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R117.json)) |
| [E115](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E115) | Только настройки |
| [E114](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E114) | [R116](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E114/R116) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R116.json)) |
| [E113](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E113) | [R115](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E113/R115) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R115.json)) |
| [E112](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E112) | [R114](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E112/R114) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R114.json)) |
| [E111](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E111) | [R113](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E111/R113) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R113.json)) |
| [E110](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E110) | [R112](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E110/R112) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R112.json)) |
| [E109](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E109) | [R111](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E109/R111) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R111.json)) |
| [E108](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E108) | [R110](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E108/R110) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R110.json)) |
| [E107](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E107) | [R109](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E107/R109) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R109.json)) |
| [E106](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E106) | [R107](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E106/R107) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R107.json)) |
| [E105](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E105) | [R106](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E105/R106) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R106.json)) |
| [E104](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E104) | Только настройки |
| [E103](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E103) | [R108](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E103/R108) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R108.json)), [R105](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E103/R105) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R105.json)) |
| [E102](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E102) | [R104](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E102/R104) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R104.json)) |
| [E101](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E101) | [R103](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E101/R103) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R103.json)) |
| [E100](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E100) | [R102](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E100/R102) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R102.json)) |
| [E099](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E099) | [R101](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E099/R101) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R101.json)) |
| [E098](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E098) | [R100](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E098/R100) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R100.json)) |
| [E097](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E097) | [R099](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E097/R099) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R099.json)) |
| [E096](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E096) | [R098](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E096/R098) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R098.json)) |
| [E095](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E095) | [R096](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E095/R096) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R096.json)) |
| [E094](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E094) | [R095](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E094/R095) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R095.json)) |
| [E093](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E093) | [R094](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E093/R094) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R094.json)) |
| [E092](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E092) | [R093](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E092/R093) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R093.json)) |
| [E091](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E091) | [R092](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E091/R092) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R092.json)) |
| [E090](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E090) | [R097](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E090/R097) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R097.json)), [R091](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E090/R091) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R091.json)) |
| [E089](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E089) | [R090](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E089/R090) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R090.json)) |
| [E088](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E088) | [R089](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E088/R089) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R089.json)) |
| [E087](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E087) | [R088](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E087/R088) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R088.json)) |
| [E086](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E086) | [R087](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E086/R087) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R087.json)) |
| [E085](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E085) | [R086](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E085/R086) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R086.json)) |
| [E084](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E084) | [R085](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E084/R085) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R085.json)) |
| [E083](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E083) | [R084](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E083/R084) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R084.json)) |
| [E082](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E082) | [R083](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E082/R083) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R083.json)) |
| [E081](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E081) | [R082](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E081/R082) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R082.json)) |
| [E080](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E080) | [R081](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E080/R081) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R081.json)) |
| [E079](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E079) | [R080](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E079/R080) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R080.json)) |
| [E078](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E078) | [R079](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E078/R079) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R079.json)) |
| [E077](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E077) | [R078](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E077/R078) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R078.json)) |
| [E076](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E076) | [R077](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E076/R077) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R077.json)) |
| [E075](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E075) | [R076](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E075/R076) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R076.json)) |
| [E074](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E074) | [R075](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E074/R075) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R075.json)) |
| [E073](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E073) | [R074](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E073/R074) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R074.json)) |
| [E072](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E072) | [R073](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E072/R073) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R073.json)) |
| [E071](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E071) | [R072](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E071/R072) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R072.json)) |
| [E070](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E070) | [R071](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E070/R071) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R071.json)) |
| [E069](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E069) | [R070](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E069/R070) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R070.json)) |
| [E068](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E068) | [R069](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E068/R069) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R069.json)) |
| [E067](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E067) | [R068](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E067/R068) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R068.json)) |
| [E066](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E066) | [R067](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E066/R067) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R067.json)) |
| [E065](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E065) | [R066](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E065/R066) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R066.json)) |
| [E064](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E064) | [R065](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E064/R065) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R065.json)) |
| [E063](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E063) | [R064](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E063/R064) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R064.json)) |
| [E062](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E062) | [R063](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E062/R063) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R063.json)) |
| [E061](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E061) | [R062](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E061/R062) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R062.json)) |
| [E060](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E060) | [R061](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E060/R061) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R061.json)) |
| [E059](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E059) | [R060](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E059/R060) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R060.json)) |
| [E058](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E058) | [R059](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E058/R059) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R059.json)), [R058](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E058/R058) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R058.json)) |
| [E057](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E057) | [R057](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E057/R057) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R057.json)) |
| [E056](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E056) | [R056](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E056/R056) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R056.json)) |
| [E055](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E055) | [R055](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E055/R055) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R055.json)) |
| [E054](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E054) | [R054](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E054/R054) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R054.json)) |
| [E053](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E053) | [R053](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E053/R053) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R053.json)) |
| [E052](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E052) | Только настройки |
| [E051](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E051) | [R052](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E051/R052) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R052.json)) |
| [E050](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E050) | [R051](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E050/R051) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R051.json)) |
| [E049](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E049) | [R050](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E049/R050) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R050.json)) |
| [E048](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E048) | [R049](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E048/R049) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R049.json)) |
| [E047](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E047) | [R048](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E047/R048) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R048.json)) |
| [E046](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E046) | [R047](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E046/R047) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R047.json)) |
| [E045](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E045) | [R046](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E045/R046) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R046.json)) |
| [E044](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E044) | [R045](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E044/R045) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R045.json)), [R044](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E044/R044) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R044.json)) |
| [E043](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E043) | [R043](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E043/R043) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R043.json)) |
| [E042](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E042) | [R042](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E042/R042) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R042.json)) |
| [E041](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E041) | [R041](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E041/R041) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R041.json)) |
| [E040](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E040) | Только настройки |
| [E039](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E039) | [R040](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E039/R040) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R040.json)) |
| [E038](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E038) | [R039](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E038/R039) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R039.json)) |
| [E037](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E037) | [R038](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E037/R038) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R038.json)) |
| [E036](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E036) | [R037](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E036/R037) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R037.json)) |
| [E035](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E035) | Только настройки |
| [E034](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E034) | [R036](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E034/R036) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R036.json)) |
| [E033](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E033) | [R035](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E033/R035) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R035.json)) |
| [E032](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E032) | [R034](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E032/R034) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R034.json)) |
| [E031](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E031) | [R033](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E031/R033) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R033.json)) |
| [E030](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E030) | [R032](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E030/R032) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R032.json)) |
| [E029](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E029) | [R031](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E029/R031) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R031.json)) |
| [E028](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E028) | [R030](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E028/R030) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R030.json)), [R029](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E028/R029) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R029.json)), [R028](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E028/R028) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R028.json)) |
| [E027](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E027) | [R027](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E027/R027) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R027.json)), [R026](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E027/R026) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R026.json)) |
| [E026](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E026) | [R025](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E026/R025) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R025.json)) |
| [E025](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E025) | [R024](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E025/R024) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R024.json)) |
| [E024](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E024) | [R023](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E024/R023) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R023.json)) |
| [E023](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E023) | [R022](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E023/R022) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R022.json)) |
| [E022](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E022) | [R021](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E022/R021) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R021.json)) |
| [E021](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E021) | [R020](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E021/R020) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R020.json)) |
| [E020](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E020) | [R019](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E020/R019) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R019.json)) |
| [E019](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E019) | [R018](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E019/R018) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R018.json)) |
| [E018](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E018) | [R017](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E018/R017) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R017.json)) |
| [E017](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E017) | [R016](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E017/R016) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R016.json)) |
| [E016](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E016) | [R015](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E016/R015) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R015.json)) |
| [E015](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E015) | [R014](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E015/R014) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R014.json)) |
| [E014](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E014) | [R013](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E014/R013) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R013.json)) |
| [E013](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E013) | [R012](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E013/R012) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R012.json)) |
| [E012](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E012) | [R011](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E012/R011) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R011.json)) |
| [E011](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E011) | [R010](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E011/R010) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R010.json)) |
| [E010](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E010) | [R009](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E010/R009) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R009.json)) |
| [E009](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E009) | [R008](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E009/R008) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R008.json)), [R007](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E009/R007) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R007.json)) |
| [E008](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E008) | [R006](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E008/R006) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R006.json)) |
| [E007](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E007) | [R005](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E007/R005) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R005.json)) |
| [E006](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E006) | [R004](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E006/R004) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R004.json)) |
| [E005](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E005) | [R003](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E005/R003) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R003.json)) |
| [E004](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E004) | [R002](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E004/R002) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R002.json)) |
| [E003](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E003) | Только настройки |
| [E002](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E002) | [R001](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E002/R001) ([JSON](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/data/runs/R001.json)) |
| [E001](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/#experiments/E001) | Только настройки |

</details>

<details><summary>Видео и файлы интерфейса</summary>

Все ресурсы загружаются методом GET без авторизации.

- [Оформление](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/site.css)
- [Навигация и графики](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/app.js)
- [Конструктор](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/builder.js)
- [Управление на арене](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/arena.js)
- [Знак проекта](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/media/mark.svg)
- [E130, старт 40008, первые 500 ходов](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/media/arena.mp4)
- [Начало заезда 40008](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/media/arena.jpg)
- [E130, старт 40012, последние 500 ходов](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/media/transfer.mp4)
- [Финиш заезда 40012](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/media/transfer.jpg)
- [Спрайт 1](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/media/tank_1.png)
- [Спрайт 2](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/media/tank_2.png)
- [Спрайт 3](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/media/tank_3.png)
- [Спрайт 4](https://dragondayzdrag-gif.github.io/AI_sustem_learning_agents_RL/media/tank_4.png)

</details>
<!-- tanksAI-public-links:end -->
