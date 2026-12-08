<#
ビルドした DesktopCalendar.exe を実際に起動して確かめる（リリース前の起動確認）。

使い方: pwsh packaging/smoke_test.ps1 -Exe dist/DesktopCalendar/DesktopCalendar.exe -Version 0.1.0
  終了コード 0 = 合格、1 = 不合格（app.log の中身と EXE の終了コードを出力する）

  1回目: 新しいデータフォルダで起動 → calendar.db・当日のバックアップ・app.log の
         "start (version <Version>)" ができ、プロセスが生きていることを確認して強制終了
  2回目: 同じデータフォルダで起動 → ログの start 行が2つになり（既存 DB を開き直せる）、
         プロセスが生きていることを確認して強制終了

データフォルダ（DESKTOP_CALENDAR_HOME）は $env:RUNNER_TEMP（無ければ $env:TEMP）の下に
日本語を含む名前 dc-smoke-テスト-<乱数> で作り、調べられるよう終了後も残す。
手元で動かすときは、ふだん使っているカレンダーを終了してから実行する（多重起動防止で即終了するため）。
#>
param(
    [Parameter(Mandatory = $true)][string]$Exe,
    [Parameter(Mandatory = $true)][string]$Version,
    [int]$TimeoutSeconds = 20,
    [int]$SettleSeconds = 3
)

$ErrorActionPreference = 'Stop'

# Actions のログで日本語のパスやログ行が文字化けしないよう UTF-8（BOM なし）で出力する
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)

$base = $env:RUNNER_TEMP
if (-not $base) { $base = $env:TEMP }
if (-not $base) { $base = [System.IO.Path]::GetTempPath() }
$dataDir = Join-Path $base ("dc-smoke-テスト-" + (Get-Random))
$dbPath = Join-Path $dataDir 'calendar.db'
$backupDir = Join-Path $dataDir 'backup'
$logPath = Join-Path (Join-Path $dataDir 'logs') 'app.log'
$startLine = "start (version $Version)"
$script:proc = $null
$script:startDay = Get-Date -Format 'yyyyMMdd'

function Get-LogText {
    if (-not (Test-Path -LiteralPath $logPath)) { return '' }
    try { return [string](Get-Content -LiteralPath $logPath -Raw -Encoding UTF8) } catch { return '' }
}

function Get-StartCount {
    $text = Get-LogText
    return ([regex]::Matches($text, [regex]::Escape($startLine))).Count
}

function Test-TodayBackup {
    if (-not (Test-Path -LiteralPath $backupDir)) { return $false }
    # 起動した日か今日の日付（日付の変わり目に起動したときのため）
    foreach ($day in @($script:startDay, (Get-Date -Format 'yyyyMMdd'))) {
        $found = @(Get-ChildItem -LiteralPath $backupDir -Filter "calendar_${day}_*.db" -ErrorAction SilentlyContinue)
        if ($found.Count -gt 0) { return $true }
    }
    return $false
}

function Stop-App {
    if ($script:proc -and -not $script:proc.HasExited) {
        Stop-Process -Id $script:proc.Id -Force -ErrorAction SilentlyContinue
        $null = $script:proc.WaitForExit(10000)
    }
}

function Fail([string]$Message) {
    Write-Host "SMOKE TEST FAILED: $Message"
    if ($script:proc) {
        if ($script:proc.HasExited) {
            Write-Host "exe exit code: $($script:proc.ExitCode)"
        } else {
            Write-Host 'exe is still running; stopping it'
            Stop-App
        }
    }
    Write-Host "data folder: $dataDir"
    Write-Host '----- app.log -----'
    $text = Get-LogText
    if ($text) { Write-Host $text } else { Write-Host '(app.log is missing or empty)' }
    Write-Host '-------------------'
    exit 1
}

# 条件が満たされるまで最大 $TimeoutSeconds 秒待つ。EXE が先に終了したら不合格。
function Wait-Ready([scriptblock]$Ready, [string]$What) {
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ($true) {
        if (& $Ready) { break }
        if ($script:proc.HasExited) { Fail "exe exited before: $What" }
        if ((Get-Date) -ge $deadline) { Fail "timed out after $TimeoutSeconds s waiting for: $What" }
        Start-Sleep -Milliseconds 500
    }
    # 準備ができた直後に落ちないことも確かめる
    Start-Sleep -Seconds $SettleSeconds
    if ($script:proc.HasExited) { Fail "exe exited after: $What" }
    if ((Get-LogText) -match ' (ERROR|CRITICAL) \[') { Fail "app.log has an error after: $What" }
}

function Start-App {
    $script:startDay = Get-Date -Format 'yyyyMMdd'
    $script:proc = Start-Process -FilePath $exePath -PassThru
    $null = $script:proc.Handle  # これを読んでおかないと終了後に ExitCode が取れないことがある
}

try {
    $exePath = (Resolve-Path -LiteralPath $Exe).Path
    New-Item -ItemType Directory -Path $dataDir -Force | Out-Null
    $env:DESKTOP_CALENDAR_HOME = $dataDir
    Write-Host "exe: $exePath"
    Write-Host "data folder: $dataDir"

    # 1回目: 新しいデータフォルダ
    Start-App
    Wait-Ready {
        (Test-Path -LiteralPath $dbPath) -and (Test-TodayBackup) -and ((Get-StartCount) -ge 1)
    } "first start (calendar.db, today's backup, '$startLine' in app.log)"
    Write-Host 'first start: OK'
    Stop-App

    # 2回目: 既存の DB を開き直す
    Start-App
    Wait-Ready { (Get-StartCount) -ge 2 } "second start ('$startLine' twice in app.log)"
    Write-Host 'second start: OK'
    Stop-App
} catch {
    Fail "unexpected error: $_"
}

Write-Host 'SMOKE TEST PASSED'
exit 0
