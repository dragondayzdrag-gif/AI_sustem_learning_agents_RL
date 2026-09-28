param(
    [ValidateSet('Verify','Windows','SmokeWindows','LinuxServer')][string]$Action = 'Verify',
    [string]$Unity = 'C:\Program Files\Unity\Hub\Editor\6000.5.8f1\Editor\Unity.exe'
)
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
New-Item -ItemType Directory -Force -Path (Join-Path $projectRoot 'artifacts') | Out-Null
$log = Join-Path $projectRoot "artifacts/unity-$Action.log"
$arguments = @('-batchmode', '-nographics', '-projectPath', ('"' + $projectRoot + '"'), '-executeMethod', "TanksAI.Editor.BuildTools.$Action", '-quit', '-logFile', ('"' + $log + '"'))
$process = Start-Process -FilePath $Unity -ArgumentList $arguments -WindowStyle Hidden -PassThru -Wait
Get-Content -LiteralPath $log -Tail 45
if ($process.ExitCode -ne 0) { throw "Unity failed ($($process.ExitCode)); see $log" }
