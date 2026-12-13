param(
    [ValidateRange(1,19)][int]$CaseNumber=13,
    [string]$Eda='E:\电脑软件\lceda-pro\lceda-pro.exe',
    [string]$Output=''
)
$ErrorActionPreference='Stop'
$package=(Resolve-Path -LiteralPath $PSScriptRoot).Path
$exe=Join-Path $package 'BoardShellCLI.exe'
$fixtures=Join-Path $package 'samples'
$index=Join-Path $package '复现参数\工况清单.json'
if (!(Test-Path -LiteralPath $exe -PathType Leaf)) { throw '请使用完整 Windows 测试包内的脚本。' }
if (!(Test-Path -LiteralPath $Eda -PathType Leaf)) { throw '未找到嘉立创 EDA 专业版。请用 -Eda 指定 lceda-pro.exe。' }
$manifest=Get-Content -Encoding UTF8 -LiteralPath $index -Raw | ConvertFrom-Json
$choices=@($manifest.cases | Where-Object { $_.number -eq $CaseNumber })
if ($manifest.version -ne '0.4.0' -or $choices.Count -ne 1) { throw '工况清单不完整，请重新解压。' }
$selected=$choices[0]
function Get-BoardShellSamplePath {
    param([string]$Name)
    $actual=(Resolve-Path -LiteralPath (Join-Path $fixtures $Name)).Path
    if (!$actual.StartsWith($fixtures+'\',[StringComparison]::OrdinalIgnoreCase) -or !(Test-Path -LiteralPath $actual -PathType Leaf)) {
        throw '样件位置不符，请重新解压。'
    }
    return $actual
}
$key=$selected.case
if ($key -notmatch '^[0-9]{2}-[a-z0-9-]+$') {throw '工况编号无效。'}
$params=Join-Path $package ('复现参数\'+$key+'.json')
if ((Get-FileHash -LiteralPath $params -Algorithm SHA256).Hash -ne $selected.config_sha256) { throw '配对参数已改变，请核对解压文件。' }
if (!$Output) { $Output=Join-Path $package '本地复测' }
$folder=Join-Path ([IO.Path]::GetFullPath($Output)) ($key+'_'+(Get-Date -Format 'yyyyMMdd_HHmmss_fff'))
if (Test-Path -LiteralPath $folder) {throw '复测目录已存在，请稍后重试。'}
if ($folder.StartsWith($fixtures+'\',[StringComparison]::OrdinalIgnoreCase)) {throw '请选择样件目录以外的输出位置。'}
$runtime=Join-Path $folder 'private-runtime'
$result=Join-Path $folder 'report'
$arguments=@('--cli',$Eda,'--project',(Get-BoardShellSamplePath $selected.project),'--pcb',$selected.pcb_id,
             '--config',$params,'--workspace',$runtime,'--output',$result)
if ($selected.assembly) {
    $arguments+=@('--stl',(Get-BoardShellSamplePath $selected.mechanical),'--stl-units','mm','--section-axis','z',
                  '--section-mm','-1.5','--max-chord-error-mm','0.02','--assembly',(Get-BoardShellSamplePath $selected.assembly))
} else { $arguments+=@('--dxf',(Get-BoardShellSamplePath $selected.mechanical)) }
New-Item -ItemType Directory -Path $runtime | Out-Null
Write-Output "工况 $key 正在从嘉立创 EDA 重新读取样件。"
& $exe @arguments | Out-Null
if ($LASTEXITCODE -ne 0) {throw "原生读取或计算未完成，退出码 $LASTEXITCODE。"}
$report=Get-Content -Encoding UTF8 -Raw -LiteralPath (Join-Path $result '检查结果.json') | ConvertFrom-Json
if ($report.pcb.pcb_id -ne $selected.pcb_id -or $report.result.status -ne $selected.expected_status) {
    throw "实际结果与演示工况预期不一致。请查看 $result。"
}
Write-Output ("与预期一致。校核结论 = "+ $report.result.status)
Write-Output ("本地报告  "+(Join-Path $result '检查报告.html'))
Write-Output 'pass 为所选范围通过，fail 表示检出问题，incomplete 表示资料不足。请勿分享 private-runtime。'
