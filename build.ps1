param([string]$Python = 'python', [string]$DistPath = 'dist', [string]$WorkPath = 'build')
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$buildDataRoot = Join-Path (Join-Path $PSScriptRoot $WorkPath) 'local-process-data'
$buildEnvironment = @{
    TEMP = (Join-Path $buildDataRoot 'tmp')
    TMP = (Join-Path $buildDataRoot 'tmp')
    APPDATA = (Join-Path $buildDataRoot 'Roaming')
    LOCALAPPDATA = (Join-Path $buildDataRoot 'Local')
    PYINSTALLER_CONFIG_DIR = (Join-Path $buildDataRoot 'PyInstaller')
    PYTHONPYCACHEPREFIX = (Join-Path $buildDataRoot 'PythonCache')
}
$savedBuildEnvironment = @{}
foreach ($buildVariable in $buildEnvironment.Keys) {
    $savedBuildEnvironment[$buildVariable] = [Environment]::GetEnvironmentVariable($buildVariable, 'Process')
}
try {
foreach ($buildVariable in $buildEnvironment.Keys) {
    New-Item -ItemType Directory -Force -Path $buildEnvironment[$buildVariable] | Out-Null
    [Environment]::SetEnvironmentVariable($buildVariable, $buildEnvironment[$buildVariable], 'Process')
}
& $Python -m PyInstaller --noconfirm --distpath $DistPath --workpath $WorkPath 'BoardShell.spec'
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller build failed' }
$sampleSource = (Resolve-Path -LiteralPath 'samples').Path
$runtimeTarget = Join-Path (Join-Path $PSScriptRoot $DistPath) 'BoardShellCheck'
$sampleTarget = Join-Path $runtimeTarget 'samples'
Get-ChildItem -LiteralPath $sampleSource -Recurse -File | Where-Object {
    $_.Name -notlike 'library-discovery*' -and $_.Name -notin @('native-build.json','assembly-tall-cap.json') -and
    $_.FullName -notmatch '[\\/]__pycache__[\\/]'
} | ForEach-Object {
    $sampleRelative = $_.FullName.Substring($sampleSource.Length).TrimStart('\')
    $sampleDestination = Join-Path $sampleTarget $sampleRelative
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $sampleDestination) | Out-Null
    Copy-Item -LiteralPath $_.FullName -Destination $sampleDestination -Force
}
New-Item -ItemType Directory -Force -Path (Join-Path $runtimeTarget 'assets') | Out-Null
Copy-Item -LiteralPath 'assets\workbench.ico' -Destination (Join-Path $runtimeTarget 'assets\workbench.ico') -Force
Copy-Item -LiteralPath 'README.md' -Destination (Join-Path $runtimeTarget 'README.md') -Force
Copy-Item -LiteralPath 'licenses' -Destination (Join-Path $runtimeTarget 'licenses') -Recurse -Force
$runtimeDocs = Join-Path $runtimeTarget 'docs'
New-Item -ItemType Directory -Path $runtimeDocs -Force | Out-Null
Copy-Item -LiteralPath 'docs/共壳联调-v051.md' -Destination $runtimeDocs -Force
Copy-Item -LiteralPath 'docs/v0.5.1-两版共壳操作.md' -Destination $runtimeDocs -Force
Copy-Item -LiteralPath 'docs/v0.5.2-局部试打.md' -Destination $runtimeDocs -Force
Copy-Item -LiteralPath 'docs/v0.6.0-元件排布.md' -Destination $runtimeDocs -Force
Copy-Item -LiteralPath 'docs/v0.6.1-散热与共壳.md' -Destination $runtimeDocs -Force
Copy-Item -LiteralPath 'docs/v0.7.0-曲面试装.md' -Destination $runtimeDocs -Force
Copy-Item -LiteralPath 'docs/v0.8.0-联动验证.md' -Destination $runtimeDocs -Force
Copy-Item -LiteralPath 'docs/v0.8.1-异形板与曲面壳.md' -Destination $runtimeDocs -Force
$startCurvedPcb = @('@echo off','chcp 65001 >nul','cd /d "%~dp0"','start "" "%~dp0板壳校核.exe" --irregular-ui')
[IO.File]::WriteAllLines((Join-Path $runtimeTarget '启动异形板案例.cmd'),$startCurvedPcb,[Text.UTF8Encoding]::new($false))
Get-ChildItem -LiteralPath 'docs' -File -Filter 'v0.4.0-*.md' | ForEach-Object {
    Copy-Item -LiteralPath $_.FullName -Destination $runtimeDocs -Force
}
$start = @('@echo off','chcp 65001 >nul','cd /d "%~dp0"','start "" "%~dp0板壳校核.exe" --cohousing-ui')
[IO.File]::WriteAllLines((Join-Path $runtimeTarget '启动共壳设计.cmd'),$start,[Text.UTF8Encoding]::new($false))
$startPrint = @('@echo off','chcp 65001 >nul','cd /d "%~dp0"','start "" "%~dp0板壳校核.exe" --trial-ui')
[IO.File]::WriteAllLines((Join-Path $runtimeTarget '启动局部试打.cmd'),$startPrint,[Text.UTF8Encoding]::new($false))
$startLayout = @('@echo off','chcp 65001 >nul','cd /d "%~dp0"','start "" "%~dp0板壳校核.exe" --layout-ui')
[IO.File]::WriteAllLines((Join-Path $runtimeTarget '启动元件排布.cmd'),$startLayout,[Text.UTF8Encoding]::new($false))
$startAir = @('@echo off','chcp 65001 >nul','cd /d "%~dp0"','start "" "%~dp0板壳校核.exe" --thermal-ui')
[IO.File]::WriteAllLines((Join-Path $runtimeTarget '启动散热案例.cmd'),$startAir,[Text.UTF8Encoding]::new($false))
$startService = @('@echo off','chcp 65001 >nul','cd /d "%~dp0"','start "" "%~dp0板壳校核.exe" --service-ui')
[IO.File]::WriteAllLines((Join-Path $runtimeTarget '启动联动验证.cmd'),$startService,[Text.UTF8Encoding]::new($false))
$startCurve = @('@echo off','chcp 65001 >nul','cd /d "%~dp0"','start "" "%~dp0板壳校核.exe" --curve-ui')
[IO.File]::WriteAllLines((Join-Path $runtimeTarget '启动曲面试装.cmd'),$startCurve,[Text.UTF8Encoding]::new($false))
# Build a checked offline reference and editable copies. Never write into a user's project.
Copy-Item -LiteralPath 'docs/v0.9.0-设计复核.md' -Destination $runtimeDocs -Force
Copy-Item -LiteralPath 'docs/v0.9.1-改版复核.md' -Destination $runtimeDocs -Force
Copy-Item -LiteralPath 'docs/v0.11.1-操控与隔套试装.md' -Destination $runtimeDocs -Force
Copy-Item -LiteralPath 'docs/隔套与散热对比.html' -Destination $runtimeDocs -Force
Copy-Item -LiteralPath 'docs/v0.11.0-外壳与散热.md' -Destination $runtimeDocs -Force
Copy-Item -LiteralPath 'docs/v0.10.0-旧壳换板与更新.md' -Destination $runtimeDocs -Force
Copy-Item -LiteralPath 'docs/v0.9.3-生成底壳.md' -Destination $runtimeDocs -Force
Copy-Item -LiteralPath 'docs/v0.9.3-R1-卡顿与错位.md' -Destination $runtimeDocs -Force
Copy-Item -LiteralPath 'docs/v0.9.2-装配复核.md' -Destination $runtimeDocs -Force
$gen = Join-Path $buildDataRoot ('examples-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $gen | Out-Null
$designExamples = Join-Path $gen 'design'
& $Python -B -X utf8 'experiments/wiring/build.py' --projects $designExamples
if ($LASTEXITCODE -ne 0) { throw 'Project sample verification failed' }
$sampleDesign = Join-Path $sampleTarget 'design'
New-Item -ItemType Directory -Force -Path $sampleDesign | Out-Null
Get-ChildItem -LiteralPath $designExamples -File | ForEach-Object {
    Copy-Item -LiteralPath $_.FullName -Destination $sampleDesign -Force
}
$wireTarget = Join-Path $runtimeTarget 'experiments\wiring'
New-Item -ItemType Directory -Force -Path $wireTarget | Out-Null
& $Python -B -X utf8 'experiments/wiring/build.py' --output (Join-Path $gen 'index.html')
if ($LASTEXITCODE -ne 0) { throw 'Offline wire calculation differs from the source' }
Copy-Item -LiteralPath (Join-Path $gen 'index.html') -Destination $wireTarget -Force
Copy-Item -LiteralPath 'experiments/wiring/README.md' -Destination $wireTarget -Force
$traceLauncher = @('@echo off','setlocal','chcp 65001 >nul','cd /d "%~dp0"','set "BOARD_SHELL_UI_TRACE=1"','start "" "%~dp0板壳校核.exe"','endlocal')
[IO.File]::WriteAllLines((Join-Path $runtimeTarget '启动并记录卡顿.cmd'),$traceLauncher,[Text.UTF8Encoding]::new($false))
$commands = [ordered]@{
    '回退到内置版本.cmd' = '"%~dp0BoardShellCLI.exe" update rollback && echo 下次请从原目录启动。 && pause'
    '试用外壳与散热.cmd' = 'start "" "%~dp0板壳校核.exe" --cooling-ui'
    '试用隔套对比.cmd' = 'start "" "%~dp0板壳校核.exe" --spacer-ui'
    '试用贴壳导热.cmd' = 'start "" "%~dp0板壳校核.exe" --contact-ui'
    '试用免改壳支架.cmd' = 'start "" "%~dp0板壳校核.exe" --frame-ui'
    '启动旧壳换板.cmd' = 'start "" "%~dp0板壳校核.exe" --adapt-ui'
    '试用生成底壳.cmd' = 'start "" "%~dp0板壳校核.exe" --shell-ui'
    '试用装配复核.cmd' = 'start "" "%~dp0板壳校核.exe" --bench-ui'
    '启动设计工程.cmd' = 'start "" "%~dp0板壳校核.exe" --design-ui'
    '试用旧壳复核.cmd' = 'start "" "%~dp0板壳校核.exe" --design-copy "%~dp0samples\design\A02-四孔对齐镜头错窗.bscproj"'
    '试用接线换边.cmd' = 'start "" "%~dp0板壳校核.exe" --design-copy "%~dp0samples\design\C03-接线改到左边.bscproj"'
    '试用五面联查.cmd' = 'start "" "%~dp0板壳校核.exe" --design-copy "%~dp0samples\design\T04-错窗干涉与风量不足.bscproj"'
    '启动走线试验.cmd' = 'start "" "%~dp0experiments\wiring\index.html"'
}
foreach ($item in $commands.GetEnumerator()) {
    $lines = @('@echo off','chcp 65001 >nul','cd /d "%~dp0"',$item.Value)
    [IO.File]::WriteAllLines((Join-Path $runtimeTarget $item.Key),$lines,[Text.UTF8Encoding]::new($false))
}
Write-Output "Built $runtimeTarget. 嘉立创 EDA 专业版须单独安装；不随包再分发。"
} finally {
    foreach ($buildVariable in $savedBuildEnvironment.Keys) {
        [Environment]::SetEnvironmentVariable($buildVariable, $savedBuildEnvironment[$buildVariable], 'Process')
    }
}
