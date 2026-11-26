param(
    [Parameter(Mandatory)][string]$RoundDirectory,
    [string]$UnityData = 'C:\Program Files\Unity\Hub\Editor\6000.5.8f1\Editor\Data',
    [string]$PlayerManaged = (Join-Path $PSScriptRoot '..\..\Builds\BlameEra\TanksAI_Data\Managed')
)

$ErrorActionPreference = 'Stop'
$roundPath = (Resolve-Path -LiteralPath $RoundDirectory).Path
$managed = (Resolve-Path -LiteralPath $PlayerManaged).Path
$coreHash = (Get-FileHash (Join-Path $managed 'TanksAI.Core.dll')).Hash
if ($coreHash -ne '2211D95D628C503A2223C61614682E4F74AFFDA24E32D674F126919D7ED6F8AE') {
    throw 'Версия ядра отличается от использованной для независимых прогонов.'
}
$models = @(Get-Content -LiteralPath (Join-Path $roundPath 'checkpoints.json') -Raw -Encoding utf8 | ConvertFrom-Json)
$expected = foreach ($arm in @('dqn','ppo','a2c')) { foreach ($seed in 141..146) { "$arm-$seed" } }
$actual = @($models | ForEach-Object { "$($_.arm)-$($_.seed)" })
if ($models.Count -ne 18 -or (Compare-Object ($expected | Sort-Object) ($actual | Sort-Object))) {
    throw 'Ожидаются по шесть контрольных точек для DQN, PPO и A2C.'
}

$outDir = New-Item -ItemType Directory -Path (Join-Path $roundPath 'verification') -Force
$binary = Join-Path $outDir 'VerifyPlaybackPolicy.exe'
$sdk = Get-ChildItem (Join-Path $UnityData 'DotNetSdk\sdk') -Directory | Sort-Object { [version]$_.Name } -Descending | Select-Object -First 1
$refs = @('mscorlib.dll','netstandard.dll','System.dll','System.Core.dll','System.IO.Compression.dll','TanksAI.Core.dll') |
    ForEach-Object { '/r:' + (Join-Path $managed $_) }
& (Join-Path $UnityData 'DotNetSdk\dotnet.exe') (Join-Path $sdk.FullName 'Roslyn\bincore\csc.dll') /nologo /target:exe /langversion:latest /nostdlib+ ('/out:' + $binary) $refs (Join-Path $PSScriptRoot 'VerifyPlaybackPolicy.cs')
if ($LASTEXITCODE -ne 0) { throw 'Не удалось собрать проверку политик.' }

$oldMonoPath = $env:MONO_PATH
try {
    $env:MONO_PATH = $managed
    $results = foreach ($model in $models) {
        $armSeed = "$($model.arm)-$($model.seed)"
        $probes = Join-Path $roundPath "original/$armSeed/export-probes.bin"
        $response = & (Join-Path $UnityData 'MonoBleedingEdge\bin\mono.exe') $binary (Join-Path $roundPath 'campaign.db') $model.checkpoint_id $probes
        if ($LASTEXITCODE -ne 0 -or $response -notmatch 'PASS checkpoint=([a-f0-9]+) probes=(\d+) actions_equal=(\d+) max_abs_error=(\S+)') {
            throw "Не удалось подтвердить соответствие политики $armSeed."
        }
        if ($Matches[1] -ne $model.checkpoint_id) { throw "ID проверенных весов не совпадает у $armSeed." }
        [pscustomobject]@{
            arm = $model.arm
            seed = $model.seed
            checkpoint_id = $model.checkpoint_id
            probes_sha256 = (Get-FileHash -LiteralPath $probes).Hash
            probes = [int]$Matches[2]
            actions_equal = [int]$Matches[3]
            max_abs_error = [double]::Parse($Matches[4], [Globalization.CultureInfo]::InvariantCulture)
        }
    }
} finally { $env:MONO_PATH = $oldMonoPath }

$report = [ordered]@{release_core_sha256=$coreHash; models=$results}
$report | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $outDir 'original-vs-player.json') -Encoding utf8
Write-Output "Проверено моделей: $($results.Count). Сверено жадных действий: $(($results | Measure-Object -Sum actions_equal).Sum)."
