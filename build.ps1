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
Write-Output "Built $runtimeTarget. 嘉立创 EDA 专业版须单独安装；不随包再分发。"
} finally {
    foreach ($buildVariable in $savedBuildEnvironment.Keys) {
        [Environment]::SetEnvironmentVariable($buildVariable, $savedBuildEnvironment[$buildVariable], 'Process')
    }
}

