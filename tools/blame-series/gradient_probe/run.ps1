#requires -Version 7.3
param(
    [Parameter(Mandatory)][string]$Folder,
    [switch]$Measure,
    [string]$Sdk = 'C:\Program Files\Unity\Hub\Editor\6000.5.8f1\Editor\Data\DotNetSdk'
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$utf8 = [Text.UTF8Encoding]::new($false, $true)

function Get-PlainPath([string]$Path) {
    if ($Path -notmatch '^[A-Za-z]:[\\/][^:]*$') { throw "Нужен абсолютный локальный путь: $Path" }
    $full = [IO.Path]::GetFullPath($Path)
    if ([IO.DriveInfo]::new([IO.Path]::GetPathRoot($full)).DriveType -ne 'Fixed') { throw 'Нужен локальный диск.' }
    $item = Get-Item -LiteralPath $full -Force
    $p = $item
    while ($p) {
        if ($p.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw "Ссылка в пути: $($p.FullName)" }
        $p = if ($p -is [IO.FileInfo]) { $p.Directory } else { $p.Parent }
    }
    return $item.FullName
}

function Get-TextHash([string]$Text) {
    return [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($utf8.GetBytes($Text)))
}

function Read-Source([string]$Path) {
    return [IO.File]::ReadAllText((Get-PlainPath $Path), $utf8).Replace("`r`n", "`n")
}

function Replace-Once([string]$Text, [string]$Before, [string]$After) {
    $pos = $Text.IndexOf($Before, [StringComparison]::Ordinal)
    if ($pos -lt 0 -or $pos -ne $Text.LastIndexOf($Before, [StringComparison]::Ordinal)) {
        throw "Отсутствует однозначная точка замены: $Before"
    }
    return $Text.Remove($pos, $Before.Length).Insert($pos, $After)
}

function Write-NewSource([string]$Name, [string]$Text) {
    $path = Join-Path $run $Name
    $stream = [IO.File]::Open($path, 'CreateNew', 'Write', 'None')
    $bytes = $utf8.GetBytes($Text)
    try { $stream.Write($bytes, 0, $bytes.Length) } finally { $stream.Dispose() }
    if ((Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash -cne (Get-TextHash $Text)) {
        throw "Записанный файл изменился: $Name"
    }
}

function Invoke-IsolatedDotnet([string[]]$Arguments, [int]$Seconds) {
    $start = [Diagnostics.ProcessStartInfo]::new($dotnet)
    $start.UseShellExecute = $false
    $start.CreateNoWindow = $true
    $start.WorkingDirectory = $run
    foreach ($arg in $Arguments) { $start.ArgumentList.Add($arg) }
    foreach ($name in 'TEMP', 'TMP', 'DOTNET_CLI_HOME') { $start.Environment[$name] = $run }
    $start.Environment['DOTNET_PROCESSOR_COUNT'] = '1'
    $start.Environment['DOTNET_CLI_TELEMETRY_OPTOUT'] = '1'
    $start.Environment['DOTNET_TieredCompilation'] = '0'
    $process = [Diagnostics.Process]::Start($start)
    try {
        if (!$process.WaitForExit($Seconds * 1000)) {
            $process.Kill($true)
            $process.WaitForExit()
            throw "Превышен лимит $Seconds с."
        }
        if ($process.ExitCode) { throw "dotnet завершился с кодом $($process.ExitCode)." }
    } finally { $process.Dispose() }
}

$mode = if ($Measure) { 'measure' } else { 'smoke' }
$project = Get-PlainPath (Join-Path $PSScriptRoot '..\..\..')
$base = Get-PlainPath $Folder
if (![IO.Directory]::Exists($base) -or $base.Equals($project, 'OrdinalIgnoreCase') -or
    $base.StartsWith($project + '\', 'OrdinalIgnoreCase')) { throw 'Нужен существующий каталог вне проекта.' }
$run = Join-Path $base $mode
if (Test-Path -LiteralPath $run) { throw "Назначение занято: $run" }
$dotnet = Get-PlainPath (Join-Path $Sdk 'dotnet.exe')
$csc = Get-PlainPath (Join-Path $Sdk 'sdk\8.0.318\Roslyn\bincore\csc.dll')
$refs = Get-PlainPath (Join-Path $Sdk 'packs\Microsoft.NETCore.App.Ref\8.0.21\ref\net8.0')
$core = Join-Path $project 'Assets\TanksAI\Core'
$hashes = [ordered]@{
    'QNetwork.cs' = '08BAE7A9E451833C95DC1BDB679ADE309AA7A2AB26CC960E4A2E05375ECF45E7'
    'ExperimentSettings.cs' = 'C9B18822A9A51267685867E6FC476AE983986E9D793E4D2177AA2DB6487F25C4'
    'RandomSource.cs' = '00D04BF05A4F1EF1C3B728B0FC79B9FA9ED2DB36359B4B64052CFF8ED59A6198'
    'TankEnvironment.cs' = '465B16D3C2EA46EDED75F77038AA7080162876DFE877A6A9A3E19660161AF51D'
}
$source = @{}
foreach ($name in $hashes.Keys) {
    $source[$name] = Read-Source (Join-Path $core $name)
    if ((Get-TextHash $source[$name]) -cne $hashes[$name]) { throw "Другая версия Core: $name" }
}
foreach ($name in 'Trial.cs', 'Probe.cs', 'run.ps1') {
    $source[$name] = Read-Source (Join-Path $PSScriptRoot $name)
    $hashes[$name] = Get-TextHash $source[$name]
}

# Для ExperimentSettings требуется только исходная структура Box, без класса среды.
$envText = $source['TankEnvironment.cs']
$end = $envText.IndexOf('    public struct Projectile', [StringComparison]::Ordinal)
if ($end -le 0 -or $end -ne $envText.LastIndexOf('    public struct Projectile', [StringComparison]::Ordinal)) {
    throw 'Не найдена граница Box.'
}
$units = [ordered]@{
    'Box.cs' = $envText.Substring(0, $end) + "}`n"
    'ExperimentSettings.cs' = $source['ExperimentSettings.cs']
    'RandomSource.cs' = $source['RandomSource.cs']
    'Probe.cs' = $source['Probe.cs']
}
$simd = 'bool vectorize = !usingNoise && Vector.IsHardwareAccelerated && InputSize >= width;'
$skip = 'trunk[i].Backward(gShared, i != 0)'
$variants = [ordered]@{ A = '00'; B = '01'; C = '10'; D = '11' }
foreach ($key in $variants.Keys) {
    $bits = $variants[$key]
    $vectorLine = if ($bits[0] -eq '1') { $simd } else { 'bool vectorize = false;' }
    $inputCall = if ($bits[1] -eq '1') { $skip } else { 'trunk[i].Backward(gShared, true)' }
    $text = Replace-Once $source['QNetwork.cs'] $simd $vectorLine
    $text = Replace-Once $text $skip $inputCall
    $ns = "namespace TanksAI.Core.$key"
    $units["QNetwork.$key.cs"] = Replace-Once $text 'namespace TanksAI.Core' $ns
    $units["Trial.$key.cs"] = Replace-Once $source['Trial.cs'] 'namespace TanksAI.Core.Variant' $ns
}

New-Item -Path $run -ItemType Directory -ErrorAction Stop | Out-Null
if ((Get-PlainPath $run) -cne $run) { throw 'Изменилось назначение.' }
foreach ($name in $units.Keys) { Write-NewSource $name $units[$name] }
$compilerArgs = @('/nologo', '/nostdlib+', '/target:exe', '/optimize+', '/debug-', '/deterministic+',
    '/langversion:12', '/warnaserror+', '/out:Probe.dll')
$compilerArgs += @(Get-ChildItem -LiteralPath $refs -File -Filter '*.dll' | Sort-Object Name |
    ForEach-Object { '/r:"' + $_.FullName + '"' })
$compilerArgs += @($units.Keys)
Write-NewSource 'compile.rsp' ($compilerArgs -join "`n")
Write-NewSource 'Probe.runtimeconfig.json' '{"runtimeOptions":{"tfm":"net8.0","framework":{"name":"Microsoft.NETCore.App","version":"8.0.0"},"configProperties":{"System.Runtime.TieredCompilation":false}}}'
Invoke-IsolatedDotnet @($csc, '/noconfig', '@compile.rsp') 60
$dllHash = (Get-FileHash -LiteralPath (Join-Path $run 'Probe.dll') -Algorithm SHA256).Hash
Write-NewSource 'manifest.json' (ConvertTo-Json -InputObject ([ordered]@{
    sdk = '8.0.318'; references = '8.0.21'; sha256 = $hashes; variants = $variants; assemblySha256 = $dllHash
}))
Invoke-IsolatedDotnet @('Probe.dll', $mode) 60
$report = Join-Path $run 'report.json'
if (![IO.File]::Exists($report)) { throw 'Не создан отчёт.' }
$report
