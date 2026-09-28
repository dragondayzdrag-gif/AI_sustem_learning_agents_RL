# Запуск на сервере и в Google Cloud

## Локальный worker

Worker не использует Unity API и запускается на Linux, Windows или в контейнере:

```text
dotnet TanksAI.Worker.dll --train --db /data/experiments.db --experiment <id> --seed 42
```

Параметр `--steps` задаёт дополнительный бюджет шагов. Без него запуск продолжается до значения из настроек эксперимента.

## Обмен результатами

1. Создайте эксперимент в UI и сохраните снимок БД.
2. Скопируйте этот файл на локальный диск каждой задачи.
3. Для каждого seed используйте отдельную копию БД и отдельную задачу.
4. После завершения загрузите снимки БД и импортируйте их через страницу **«База и сервер»**.

SQLite не следует размещать на сетевой файловой системе или использовать одновременно в нескольких worker. Cloud Storage подходит для передачи законченных снимков, но не для рабочей БД.

## Контейнер

`deploy/Dockerfile` собирает worker и содержит библиотеку SQLite. Пример:

```text
docker build -f deploy/Dockerfile -t tanksai-worker .
docker run --rm -v /local/data:/data tanksai-worker --train --db /data/experiments.db --experiment <id> --seed 42
```
