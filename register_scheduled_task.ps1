# Windows タスクスケジューラへ定期更新タスクを登録／解除するスクリプト
# 使い方:
#   .\register_scheduled_task.ps1              … 毎週 火・金 08:00 で登録（既定）
#   .\register_scheduled_task.ps1 -TestRun     … 登録後にすぐ1回バックグラウンド実行テスト
#   .\register_scheduled_task.ps1 -Unregister  … タスクを削除（自動実行を停止）
param(
    [string]$TaskName = "FukushimaMonitoringAutoUpdate",
    [string[]]$DaysOfWeek = @("Tuesday", "Friday"),
    [string]$Time = "08:00",
    [switch]$SkipExcel,
    [switch]$Unregister,
    [switch]$TestRun
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [Text.Encoding]::UTF8

if ($Unregister) {
    $existing = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($existing) {
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
        Write-Host "タスク '$TaskName' を削除しました。"
    } else {
        Write-Host "タスク '$TaskName' は登録されていません。"
    }
    return
}

$scriptPath = Join-Path $PSScriptRoot "publish_to_github.ps1"
if (-not (Test-Path -LiteralPath $scriptPath)) {
    throw "スクリプトが見つかりません: $scriptPath"
}

$argStr = "-NoProfile -NonInteractive -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$scriptPath`""
if ($SkipExcel) { $argStr += " -SkipExcel" }

$action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument $argStr -WorkingDirectory $PSScriptRoot
$trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek $DaysOfWeek -At $Time
$settings = New-ScheduledTaskSettingsSet `
    -StartWhenAvailable `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -RunOnlyIfNetworkAvailable `
    -MultipleInstances IgnoreNew `
    -RestartCount 2 -RestartInterval (New-TimeSpan -Minutes 15) `
    -ExecutionTimeLimit (New-TimeSpan -Hours 4)

$principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited

$desc = "福島第一モニタリング全データ（東電Akamai保護データ・NUCIA・魚介類・ローカルExcel2冊）を定期更新し、GitHub Pages へ自動反映する"

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $action `
    -Trigger $trigger `
    -Settings $settings `
    -Principal $principal `
    -Description $desc `
    -Force | Out-Null

$info = Get-ScheduledTaskInfo -TaskName $TaskName
Write-Host "=== Windows タスクスケジューラ登録完了 ==="
Write-Host "タスク名     : $TaskName"
Write-Host "スケジュール : 毎週 $($DaysOfWeek -join '・') $Time（電源OFF/スリープ時は次回起動時に自動実行）"
Write-Host "次回実行予定 : $($info.NextRunTime)"
Write-Host "実行内容     : $scriptPath"
Write-Host "ログ出力先   : $(Join-Path $PSScriptRoot 'logs')"

if ($TestRun) {
    Write-Host "`nテスト実行を開始します（バックグラウンド実行・進捗は logs\ フォルダに記録されます）..."
    Start-ScheduledTask -TaskName $TaskName
}
