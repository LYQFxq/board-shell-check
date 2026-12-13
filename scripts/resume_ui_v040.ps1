param([string]$Runtime = '')
$ErrorActionPreference = 'Stop'
$taskRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
if (-not $Runtime) { $Runtime = Join-Path $taskRoot 'dist-v040/BoardShellCheck' }
$taskRuntime = (Resolve-Path -LiteralPath $Runtime).Path
$taskBuild = Get-Content -Encoding utf8 -LiteralPath (Join-Path $taskRoot 'evidence/v0.4.0-build-info.json') -Raw | ConvertFrom-Json
if ($taskBuild.version -ne '0.4.0') { throw 'Expected v0.4.0 build metadata' }
foreach ($taskName in @('板壳校核.exe','BoardShellCLI.exe')) {
    $taskHash = (Get-FileHash -LiteralPath (Join-Path $taskRuntime $taskName) -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($taskHash -ne $taskBuild.executables.$taskName) { throw "Build hash mismatch: $taskName" }
}
$taskStamp = Get-Date -Format 'yyyyMMdd_HHmmss_fff'
$taskSession = Join-Path $taskRoot ('work/ui-v040-resume-' + $taskStamp)
$taskReports = Join-Path $taskRoot ('evidence/v0.4.0-gui-resume-' + $taskStamp)
if ((Test-Path -LiteralPath $taskSession) -or (Test-Path -LiteralPath $taskReports)) { throw 'Use a fresh session' }
New-Item -ItemType Directory -Path $taskSession | Out-Null
Get-ChildItem -LiteralPath $taskRuntime -Force | Where-Object { $_.Name -ne '.runtime' } | ForEach-Object {
    Copy-Item -LiteralPath $_.FullName -Destination $taskSession -Recurse
}
$taskExe = Join-Path $taskSession '板壳校核.exe'
$taskArgs = @('--ui-acceptance-output', ('"{0}"' -f $taskReports))
$taskApp = Start-Process -FilePath $taskExe -ArgumentList $taskArgs -WorkingDirectory $taskSession -WindowStyle Normal -PassThru
Write-Output "Opened owned acceptance application PID=$($taskApp.Id)"
Write-Output "New reports: $taskReports"
Write-Output 'Keep this window expanded. Switching to another app is allowed; minimizing pauses acceptance.'
Write-Output 'This command does not record a video or certify visual acceptance. Review the new reports and actual images separately.'
