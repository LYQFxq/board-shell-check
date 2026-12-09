param([string]$Python = 'python')
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$env:TEMP = Join-Path $PSScriptRoot 'build\tmp'
$env:TMP = $env:TEMP
New-Item -ItemType Directory -Force -Path $env:TEMP | Out-Null
& $Python -m PyInstaller --noconfirm 'BoardShell.spec'
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller build failed' }
Copy-Item -LiteralPath 'samples' -Destination 'dist\BoardShellCheck\samples' -Recurse -Force
Copy-Item -LiteralPath 'assets' -Destination 'dist\BoardShellCheck\assets' -Recurse -Force
Copy-Item -LiteralPath 'README.md' -Destination 'dist\BoardShellCheck\README.md' -Force
Copy-Item -LiteralPath 'licenses' -Destination 'dist\BoardShellCheck\licenses' -Recurse -Force
Write-Output 'Built dist/BoardShellCheck. 嘉立创 EDA 专业版须单独安装；不随包再分发。'

