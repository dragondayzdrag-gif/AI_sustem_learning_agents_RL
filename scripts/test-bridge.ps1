$ErrorActionPreference = 'Stop'
$bridge = Join-Path $PSScriptRoot 'bridge.ps1'
$artifacts = Join-Path (Split-Path -Parent $PSScriptRoot) 'artifacts'
$workDirectory = Join-Path $artifacts ('проверка моста ' + [Guid]::NewGuid().ToString('N'))
$null = New-Item -ItemType Directory -Path $workDirectory

function Invoke-BridgeJson {
    $jsonLines = @(& $bridge @args)
    if ($LASTEXITCODE -ne 0) { throw "Команда моста $($args[0]) завершилась с кодом $LASTEXITCODE." }
    foreach ($line in $jsonLines) {
        ConvertFrom-Json -InputObject $line -ErrorAction Stop
    }
}

Push-Location -LiteralPath $workDirectory
try {
    # Вызов из другого каталога проверяет разрешение относительных путей.
    $database = 'проверка моста.db'
    $profile = 'профиль обучения.json'
    $name = 'Проверка локального обучения'
    $settings = @{
        Name = $name
        EnvironmentCount = 1
        EpisodeSteps = 8
        HiddenLayers = @(8)
        BatchSize = 4
        ReplayCapacity = 64
        WarmupSteps = 4
        TrainEvery = 1
        EvaluationInterval = 0
        EvaluationEpisodes = 2
    }
    [System.IO.File]::WriteAllText((Join-Path $workDirectory $profile), ($settings | ConvertTo-Json), [System.Text.UTF8Encoding]::new($false))

    $missingDatabase = @(& $bridge list --db $database 2>$null)
    if ($LASTEXITCODE -eq 0 -or $missingDatabase.Count -ne 0 -or (Test-Path -LiteralPath $database)) {
        throw 'Чтение отсутствующей базы должно возвращать ошибку без создания файла.'
    }

    $created = @(Invoke-BridgeJson create --db $database --profile $profile)
    if ($created.Count -ne 1 -or !$created[0].created -or !$created[0].experiment_id) {
        throw 'Мост не вернул идентификатор созданного эксперимента.'
    }
    $experiment = $created[0].experiment_id
    $duplicate = @(Invoke-BridgeJson create --db $database --profile $profile)
    if ($duplicate.Count -ne 1 -or $duplicate[0].created -or $duplicate[0].experiment_id -ne $experiment -or
        $duplicate[0].settings_hash -ne $created[0].settings_hash) {
        throw 'Повторный импорт не вернул исходный эксперимент.'
    }
    $listed = @(Invoke-BridgeJson list --db $database)
    if ($listed.Count -ne 1 -or $listed[0].experiments.Count -ne 1 -or
        $listed[0].experiments[0].experiment_id -ne $experiment -or $listed[0].experiments[0].name -cne $name) {
        throw 'Список не содержит созданный эксперимент с исходным названием.'
    }

    $seed = 17
    $steps = 2024
    $events = @(Invoke-BridgeJson train --db $database --experiment $experiment --seed $seed --steps $steps)
    $finalEvents = @($events | Where-Object event -eq 'final')
    if ($finalEvents.Count -ne 1 -or $events[-1].event -ne 'final' -or $finalEvents[0].status -ne 'completed' -or
        $finalEvents[0].steps -ne $steps -or $finalEvents[0].budget_end -ne $steps -or !$finalEvents[0].run_id) {
        throw 'Обучение не завершилось с заданным бюджетом.'
    }
    $run = $finalEvents[0].run_id
    $runs = @(Invoke-BridgeJson runs --db $database --experiment $experiment)
    if ($runs.Count -ne 1 -or $runs[0].runs.Count -ne 1 -or $runs[0].runs[0].run_id -ne $run -or $runs[0].runs[0].seed -ne $seed) {
        throw 'Список запусков не содержит завершившееся обучение с заданным seed.'
    }
    $status = @(Invoke-BridgeJson status --db $database --run $run)
    if ($status.Count -ne 1 -or $status[0].run_id -ne $run -or $status[0].status -ne 'completed' -or
        $status[0].steps -ne $steps -or $status[0].metrics.updates -lt 1 -or $status[0].evaluation.episodes -ne 2 -or
        $status[0].checkpoint.step -ne $steps -or !$status[0].checkpoint.sha256) {
        throw 'Статус не содержит итоговые метрики, оценку и сохранённый checkpoint.'
    }

    $errorStdout = @(& $bridge status --db $database --run 'отсутствующий-запуск' 2>$null)
    if ($LASTEXITCODE -eq 0 -or $errorStdout.Count -ne 0) {
        throw 'Отсутствующий запуск должен возвращать ненулевой код и пустой stdout.'
    }

    $stopBudget = 20000000
    $backgroundTrain = Start-Job -ArgumentList $bridge, $workDirectory, $database, $experiment, $stopBudget -ScriptBlock {
        param($bridge, $workDirectory, $database, $experiment, $stopBudget)
        $ErrorActionPreference = 'Stop'
        Set-Location -LiteralPath $workDirectory
        & $bridge train --db $database --experiment $experiment --seed 18 --steps $stopBudget
        if ($LASTEXITCODE -ne 0) { throw "Фоновое обучение завершилось с кодом $LASTEXITCODE." }
    }
    try {
        $backgroundRun = $null
        $deadline = [DateTime]::UtcNow.AddSeconds(30)
        do {
            foreach ($line in @(Receive-Job -Job $backgroundTrain)) {
                $progress = ConvertFrom-Json -InputObject $line
                if ($progress.event -eq 'progress' -and $progress.run_id) { $backgroundRun = $progress.run_id }
            }
            if (!$backgroundRun) { Start-Sleep -Milliseconds 200 }
        } while (!$backgroundRun -and $backgroundTrain.State -eq 'Running' -and [DateTime]::UtcNow -lt $deadline)
        if (!$backgroundRun) { throw 'Мост не сообщил идентификатор фонового запуска.' }

        $request = @(Invoke-BridgeJson stop --db $database --run $backgroundRun)
        if ($request.Count -ne 1 -or $request[0].run_id -ne $backgroundRun -or !$request[0].stop_requested) {
            throw 'Мост не подтвердил запрос остановки фонового обучения.'
        }
        # stop подтверждает запрос. Готовность checkpoint подтверждает статус после завершения Worker.
        $null = Wait-Job -Job $backgroundTrain -Timeout 30
        if ($backgroundTrain.State -ne 'Completed') { throw 'Фоновое обучение не завершилось после запроса остановки.' }
        $backgroundEvents = @(Receive-Job -Job $backgroundTrain | ForEach-Object { ConvertFrom-Json -InputObject $_ })
        $stopped = @(Invoke-BridgeJson status --db $database --run $backgroundRun)
        if ($backgroundEvents.Count -eq 0 -or $backgroundEvents[-1].event -ne 'final' -or
            $backgroundEvents[-1].status -ne 'stopped' -or $stopped.Count -ne 1 -or $stopped[0].status -ne 'stopped' -or
            $stopped[0].steps -lt 1 -or $stopped[0].steps -ge $stopBudget -or $stopped[0].checkpoint.step -ne $stopped[0].steps -or
            !$stopped[0].checkpoint.sha256) {
            throw 'Остановленный запуск не сохранил итоговый checkpoint.'
        }
        $repeatStop = @(Invoke-BridgeJson stop --db $database --run $backgroundRun)
        if ($repeatStop.Count -ne 1 -or $repeatStop[0].run_id -ne $backgroundRun -or $repeatStop[0].status -ne 'stopped') {
            throw 'Повторный запрос остановки изменил состояние завершённого запуска.'
        }
        $ids = "$run,$backgroundRun"
        $comparison = Invoke-BridgeJson compare --db $database --runs $ids --phase train --metric Loss
        if ($comparison.runs.Count -ne 2 -or $comparison.runs[0].run_id -ne $run -or
            $comparison.runs[1].run_id -ne $backgroundRun -or $comparison.runs[0].points.step -notcontains 1000 -or
            $comparison.runs[0].points.step -notcontains 2000) {
            throw 'В сравнении потерян выбранный запуск или регулярный замер обучения.'
        }
        $evaluation = Invoke-BridgeJson compare --db $database --experiments $experiment
        $complete = $evaluation.runs | Where-Object run_id -eq $run
        if ($evaluation.phase -ne 'eval' -or $evaluation.runs.Count -ne 2 -or $complete.points[-1].episodes -ne 2 -or
            $complete.points[-1].value -ne $status[0].evaluation.mean_score) {
            throw 'Средний счёт или размер оценки в сравнении расходится с результатом запуска.'
        }
        $early = Invoke-BridgeJson compare --db $database --runs $ids --step 0
        if ($early.requested_step -ne 0 -or $early.runs.Count -ne 2 -or $early.runs[0].points.Count -ne 0) {
            throw 'В сравнении до первой оценки появилось вымышленное измерение.'
        }
    } finally {
        Remove-Job -Job $backgroundTrain -Force
    }
    'TANKSAI_BRIDGE_SMOKE_PASS'
} finally {
    Pop-Location
    $resolvedWorkDirectory = [System.IO.Path]::GetFullPath($workDirectory)
    if ([System.IO.Path]::GetDirectoryName($resolvedWorkDirectory) -eq $artifacts) {
        Remove-Item -LiteralPath $resolvedWorkDirectory -Recurse -Force
    }
}
