param([string]$Dotnet, [switch]$Benchmark, [switch]$Learning, [switch]$Gpu)
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
if (-not $Dotnet) {
    $command = Get-Command dotnet -ErrorAction SilentlyContinue
    if ($command) { $Dotnet = $command.Source }
    else { $Dotnet = 'C:\Program Files\Unity\Hub\Editor\6000.5.8f1\Editor\Data\DotNetSdk\dotnet.exe' }
}
if (-not (Test-Path -LiteralPath $Dotnet)) { throw 'Install .NET 8 SDK or pass -Dotnet with the Unity bundled SDK path.' }
$env:DOTNET_CLI_HOME = Join-Path $projectRoot 'artifacts/dotnet-home'
$env:DOTNET_SKIP_FIRST_TIME_EXPERIENCE = '1'
$env:DOTNET_CLI_TELEMETRY_OPTOUT = '1'
Push-Location $projectRoot
try {
    & $Dotnet restore Tests/TanksAI.Tests.csproj --configfile (Join-Path $projectRoot 'NuGet.Config')
    if ($LASTEXITCODE -ne 0) { throw "Restore failed: $LASTEXITCODE" }
    $arguments = @('run', '--no-restore', '--project', 'Tests/TanksAI.Tests.csproj', '--configuration', 'Release')
    if ($Benchmark -or $Learning -or $Gpu) { $arguments += '--' }
    if ($Gpu) { $arguments += '--gpu' }
    if ($Benchmark) { $arguments += '--benchmark' }
    if ($Learning) { $arguments += '--learning' }
    & $Dotnet @arguments
    if ($LASTEXITCODE -ne 0) { throw "Tests failed: $LASTEXITCODE" }
} finally { Pop-Location }
