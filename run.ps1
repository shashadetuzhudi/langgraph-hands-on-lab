# run.ps1 —— 运行某一章 src 下的实验脚本，并把输出留档到该章 output/
# 兼容 Windows PowerShell 5.1（本机只有 5.1，所以不用 Tee-Object -Encoding）。
# 用法（在项目根目录）：
#   powershell -NoProfile -ExecutionPolicy Bypass -File .\run.ps1 M0 smoke_chat.py
#   或双击 / 在 cmd 里：run.cmd M0 smoke_chat.py
# 若你的会话允许执行本地脚本，也可直接：.\run.ps1 M0 smoke_chat.py
param(
    [Parameter(Mandatory = $true)][string]$Chapter,   # 如 M0
    [Parameter(Mandatory = $true)][string]$Script,    # 如 smoke_chat.py
    [Parameter(ValueFromRemainingArguments = $true)][string[]]$Rest
)
$ErrorActionPreference = "Continue"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root

# 章节文件夹以 "M0_" 这样的前缀命名，取第一个匹配的
$dir = Get-ChildItem -Directory | Where-Object { $_.Name -like "${Chapter}_*" } | Select-Object -First 1
if (-not $dir) { Write-Host "找不到章节文件夹：${Chapter}_*"; exit 1 }
$scriptPath = Join-Path $dir.FullName "src\$Script"
if (-not (Test-Path $scriptPath)) { Write-Host "找不到脚本：$scriptPath"; exit 1 }

$outDir = Join-Path $dir.FullName "output"
if (-not (Test-Path $outDir)) { New-Item -ItemType Directory -Path $outDir | Out-Null }
$logName = [System.IO.Path]::GetFileNameWithoutExtension($Script) + ".log"
$logPath = Join-Path $outDir $logName

$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch {}

$lines = New-Object System.Collections.Generic.List[string]
$lines.Add("== run $Chapter / $Script ($(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')) ==")
Write-Host $lines[0]

& "$root\.venv\Scripts\python.exe" $scriptPath @Rest 2>&1 | ForEach-Object {
    $line = if ($_ -is [System.Management.Automation.ErrorRecord]) { [string]$_.Exception.Message } else { "$_" }
    $lines.Add($line)
    Write-Host $line
}
$code = $LASTEXITCODE
$lines.Add("== exit code $code ==")
Write-Host $lines[$lines.Count - 1]
[System.IO.File]::WriteAllLines($logPath, $lines, (New-Object System.Text.UTF8Encoding $false))
exit $code
