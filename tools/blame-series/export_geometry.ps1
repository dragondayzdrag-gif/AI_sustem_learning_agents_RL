<#
.SYNOPSIS
Снимает исходное состояние проверочных карт штатным проигрывателем весов.
Параметр Engine должен указывать на доверенную сборку BlameTransfer этого проекта.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Engine,
    [Parameter(Mandatory)][string]$Checkpoint,
    [Parameter(Mandatory)][string]$Design
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$cfg = Get-Content -LiteralPath $Design -Raw -Encoding UTF8 | ConvertFrom-Json
$assembly = [Reflection.Assembly]::LoadFrom((Resolve-Path -LiteralPath $Engine).Path)
$restore = [TanksAI.Core.TrainingEngine].GetMethod('RestorePlayback', [Reflection.BindingFlags]'Static,NonPublic,Public')
$payload = [IO.File]::ReadAllBytes((Resolve-Path -LiteralPath $Checkpoint).Path)
$playback = $restore.Invoke($null, [object[]]@($payload, $true, [Threading.CancellationToken]::None))
$flags = [Reflection.BindingFlags]'Instance,NonPublic'
$settings = $playback.GetType().GetField('settings', $flags).GetValue($playback)
$rules = $playback.GetType().GetField('arenaRules', $flags).GetValue($playback)
if ($settings.Shooting -or $rules.LegacyObservations -or ($rules.FractionalSpawns -and !$settings.LidarOnly)) {
    throw 'Расчёт применим только к современным профилям без стрельбы с целочисленным размещением целей.'
}
if ($null -ne $cfg.PSObject.Properties['targetCount']) {
    if ($cfg.targetCount -isnot [long] -and $cfg.targetCount -isnot [int] -or
        $cfg.targetCount -lt 1 -or $cfg.targetCount -gt 32) {
        throw 'Число целей должно быть целым от 1 до 32.'
    }
    $settings.TargetCount = [int]$cfg.targetCount
}
$cases = foreach ($map in $cfg.maps) {
    $arena = [Activator]::CreateInstance($assembly.GetType('TanksAI.Core.BlameArena'), [object[]]@($settings, [int]$map[0], [int]$map[1]))
    $arena.Apply($settings)
    if ($settings.RandomizeWalls) { throw 'Проверочная карта не зафиксирована.' }
    foreach ($start in $cfg.starts) {
        $playback.SetSeed([int]$start)
        $state = $playback.Snapshot()
        [ordered]@{
            family = $map[0]
            mapSeed = $map[1]
            start = $start
            width = $settings.Width
            height = $settings.Height
            speed = $settings.MoveSpeed
            tank = $state.Tank
            targets = $state.Targets
            walls = $state.Walls
        }
    }
}
ConvertTo-Json -InputObject @($cases) -Depth 6 -Compress
