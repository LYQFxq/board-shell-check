param([string]$Python = 'python')
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$env:TEMP = Join-Path $PSScriptRoot 'build\tmp'
$env:TMP = $env:TEMP
New-Item -ItemType Directory -Force -Path $env:TEMP | Out-Null
& $Python -m PyInstaller --noconfirm 'BoardShell.spec'
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller build failed' }
$sampleSource = (Resolve-Path -LiteralPath 'samples').Path
$sampleTarget = Join-Path $PSScriptRoot 'dist\BoardShellCheck\samples'
Get-ChildItem -LiteralPath $sampleSource -Recurse -File | Where-Object {
    $_.Name -notlike 'library-discovery*' -and $_.Name -notin @('native-build.json','assembly-tall-cap.json') -and
    $_.FullName -notmatch '[\\/]__pycache__[\\/]'
} | ForEach-Object {
    $sampleRelative = $_.FullName.Substring($sampleSource.Length).TrimStart('\')
    $sampleDestination = Join-Path $sampleTarget $sampleRelative
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $sampleDestination) | Out-Null
    Copy-Item -LiteralPath $_.FullName -Destination $sampleDestination -Force
}
New-Item -ItemType Directory -Force -Path 'dist\BoardShellCheck\assets' | Out-Null
Copy-Item -LiteralPath 'assets\workbench.ico' -Destination 'dist\BoardShellCheck\assets\workbench.ico' -Force
Copy-Item -LiteralPath 'README.md' -Destination 'dist\BoardShellCheck\README.md' -Force
Copy-Item -LiteralPath 'licenses' -Destination 'dist\BoardShellCheck\licenses' -Recurse -Force
Write-Output 'Built dist/BoardShellCheck. 嘉立创 EDA 专业版须单独安装；不随包再分发。'

