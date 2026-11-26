$workerArguments = @($args)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false

$projectRoot = Split-Path -Parent $PSScriptRoot
$artifacts = Join-Path $projectRoot 'artifacts'
$buildArtifacts = Join-Path $artifacts 'bridge-build'
$workerProject = Join-Path $projectRoot 'Worker/TanksAI.Worker.csproj'
$nugetConfig = Join-Path $projectRoot 'NuGet.Config'
$oldCliHome = $env:DOTNET_CLI_HOME
$oldTelemetry = $env:DOTNET_CLI_TELEMETRY_OPTOUT
$oldEncoding = [Console]::OutputEncoding
$runDirectory = $null
$workerExitCode = 1

try {
    $env:DOTNET_CLI_HOME = Join-Path $artifacts 'dotnet-home'
    $env:DOTNET_CLI_TELEMETRY_OPTOUT = '1'
    [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)

    $dotnetCandidates = @(Get-Command dotnet -CommandType Application -ErrorAction SilentlyContinue |
        Select-Object -ExpandProperty Source)
    if ($env:OS -eq 'Windows_NT') {
        $unityEditors = Join-Path $env:ProgramFiles 'Unity/Hub/Editor'
        $dotnetCandidates += @(Get-ChildItem -LiteralPath $unityEditors -Directory -ErrorAction SilentlyContinue |
            Sort-Object Name -Descending | ForEach-Object { Join-Path $_.FullName 'Editor/Data/DotNetSdk/dotnet.exe' })
    }
    $dotnet = $dotnetCandidates | Where-Object {
        (Test-Path -LiteralPath $_ -PathType Leaf) -and (& $_ --list-sdks | Where-Object { $_ -match '^8\.' })
    } | Select-Object -First 1
    if (!$dotnet) {
        throw 'Для запуска моста нужен .NET 8 SDK в PATH или в стандартной папке Unity Hub.'
    }

    # Сборки одного проекта разделяют артефакты, а запущенные Worker используют собственные копии.
    $lockPath = if ($env:OS -eq 'Windows_NT') { $projectRoot.ToUpperInvariant() } else { $projectRoot }
    $sha = [System.Security.Cryptography.SHA256]::Create()
    try {
        $lockHash = [BitConverter]::ToString($sha.ComputeHash([System.Text.Encoding]::UTF8.GetBytes($lockPath)))
    } finally {
        $sha.Dispose()
    }
    $buildLock = [System.Threading.Mutex]::new($false, "TanksAI.Bridge.$lockHash")
    try {
        try {
            $null = $buildLock.WaitOne()
        } catch [System.Threading.AbandonedMutexException] {
            # ОС передала блокировку. Сборка перепроверит артефакты прерванного процесса.
        }
        try {
            Push-Location -LiteralPath $projectRoot
            try {
                $buildOutput = & {
                    $ErrorActionPreference = 'Continue'
                    & $dotnet build $workerProject --configuration Release --artifacts-path $buildArtifacts `
                        --nologo --verbosity quiet "-p:RestoreConfigFile=$nugetConfig" -p:UseAppHost=false 2>&1
                }
                if ($LASTEXITCODE -ne 0) {
                    foreach ($line in $buildOutput) { [Console]::Error.WriteLine([string]$line) }
                    throw 'Сборка Worker завершилась ошибкой.'
                }
            } finally {
                Pop-Location
            }

            $buildDirectory = Join-Path $buildArtifacts 'bin/TanksAI.Worker/release'
            $runDirectory = Join-Path $buildArtifacts ('run-' + [Guid]::NewGuid().ToString('N'))
            $null = New-Item -ItemType Directory -Path $runDirectory
            Get-ChildItem -LiteralPath $buildDirectory | Copy-Item -Destination $runDirectory -Recurse
        } finally {
            $buildLock.ReleaseMutex()
        }
    } finally {
        $buildLock.Dispose()
    }

    if ($workerArguments.Count -gt 0 -and $workerArguments -notcontains '--db') {
        $workerArguments += @('--db', (Join-Path $projectRoot 'data/tanksai.db'))
    }
    $workerDll = Join-Path $runDirectory 'TanksAI.Worker.dll'
    & $dotnet $workerDll bridge @workerArguments
    $workerExitCode = $LASTEXITCODE
} catch {
    [Console]::Error.WriteLine($_.Exception.Message)
} finally {
    if ($runDirectory) {
        $resolvedRunDirectory = [System.IO.Path]::GetFullPath($runDirectory)
        if ([System.IO.Path]::GetDirectoryName($resolvedRunDirectory) -eq $buildArtifacts) {
            Remove-Item -LiteralPath $resolvedRunDirectory -Recurse -Force -ErrorAction SilentlyContinue
        }
    }
    [Console]::OutputEncoding = $oldEncoding
    $env:DOTNET_CLI_HOME = $oldCliHome
    $env:DOTNET_CLI_TELEMETRY_OPTOUT = $oldTelemetry
}

exit $workerExitCode
