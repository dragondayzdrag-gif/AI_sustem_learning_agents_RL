param([string]$Dotnet)
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
if (-not $Dotnet) {
    $command = Get-Command dotnet -ErrorAction SilentlyContinue
    $Dotnet = if ($command) { $command.Source } else { 'C:\Program Files\Unity\Hub\Editor\6000.5.8f1\Editor\Data\DotNetSdk\dotnet.exe' }
}
$env:DOTNET_CLI_HOME = Join-Path $projectRoot 'artifacts/dotnet-home'
$env:DOTNET_CLI_TELEMETRY_OPTOUT = '1'
Push-Location $projectRoot
try {
    & $Dotnet restore Worker/TanksAI.Worker.csproj --configfile NuGet.Config
    if ($LASTEXITCODE -ne 0) { throw 'Worker restore failed.' }
    & $Dotnet publish Worker/TanksAI.Worker.csproj --no-restore -c Release -o Builds/Worker
    if ($LASTEXITCODE -ne 0) { throw 'Worker build failed.' }
} finally { Pop-Location }
