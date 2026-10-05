param(
    [string]$UnityData = 'C:\Program Files\Unity\Hub\Editor\6000.5.8f1\Editor\Data'
)
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$output = Join-Path $projectRoot 'artifacts/runtime-compile'
New-Item -ItemType Directory -Path $output -Force | Out-Null
$dotnet = Join-Path $UnityData 'DotNetSdk/dotnet.exe'
$sdkRoot = Join-Path $UnityData 'DotNetSdk/sdk'
$refRoot = Join-Path $UnityData 'DotNetSdk/packs/Microsoft.NETCore.App.Ref'
foreach ($path in @($sdkRoot, $refRoot)) {
    if (!(Test-Path -LiteralPath $path)) { throw "Не найден компонент Unity SDK: $path" }
}
$sdkVersion = Get-ChildItem -LiteralPath $sdkRoot -Directory | Sort-Object { [version]$_.Name } -Descending | Select-Object -First 1
$refVersion = Get-ChildItem -LiteralPath $refRoot -Directory | Sort-Object { [version]$_.Name } -Descending | Select-Object -First 1
if ($null -eq $sdkVersion -or $null -eq $refVersion) { throw 'Не найдены версии компилятора и reference assemblies Unity SDK.' }
$csc = Join-Path $sdkVersion.FullName 'Roslyn/bincore/csc.dll'
$framework = Join-Path $refVersion.FullName 'ref/net8.0'
$unityEngine = Join-Path $UnityData 'Managed/UnityEngine'
foreach ($path in @($dotnet, $csc, $framework, $unityEngine)) {
    if (!(Test-Path -LiteralPath $path)) { throw "Не найден компонент Unity SDK: $path" }
}
$references = @(Get-ChildItem -LiteralPath $framework -Filter '*.dll' | ForEach-Object { '/r:"' + $_.FullName + '"' })
$engineReferences = @(Get-ChildItem -LiteralPath $unityEngine -Filter 'UnityEngine*.dll' | ForEach-Object { '/r:"' + $_.FullName + '"' })
$engineReferences += '/r:"' + (Join-Path $unityEngine 'Unity.Scripting.dll') + '"'
$coreDll = Join-Path $output 'TanksAI.Core.dll'
$coreSources = @(Get-ChildItem -LiteralPath (Join-Path $projectRoot 'Assets/TanksAI/Core') -Filter '*.cs' | ForEach-Object { '"' + $_.FullName + '"' })
$coreArgs = @('/nologo', '/target:library', '/langversion:latest', ('/out:"' + $coreDll + '"')) + $references + $coreSources
$coreResponse = Join-Path $output 'core.rsp'
[System.IO.File]::WriteAllLines($coreResponse, $coreArgs, [System.Text.UTF8Encoding]::new($false))
& $dotnet $csc ('@' + $coreResponse)
if ($LASTEXITCODE -ne 0) { throw 'Компиляция TanksAI.Core завершилась ошибкой.' }
$runtimeDll = Join-Path $output 'TanksAI.Runtime.dll'
$runtimeSources = @(Get-ChildItem -LiteralPath (Join-Path $projectRoot 'Assets/TanksAI/Runtime') -Filter '*.cs' | ForEach-Object { '"' + $_.FullName + '"' })
$runtimeArgs = @('/nologo', '/target:library', '/langversion:latest', '/define:DEVELOPMENT_BUILD', ('/out:"' + $runtimeDll + '"'), ('/r:"' + $coreDll + '"')) + $references + $engineReferences + $runtimeSources
$runtimeResponse = Join-Path $output 'runtime.rsp'
[System.IO.File]::WriteAllLines($runtimeResponse, $runtimeArgs, [System.Text.UTF8Encoding]::new($false))
& $dotnet $csc ('@' + $runtimeResponse)
if ($LASTEXITCODE -ne 0) { throw 'Компиляция TanksAI.Runtime завершилась ошибкой.' }
'TANKSAI_RUNTIME_COMPILE_PASS'
