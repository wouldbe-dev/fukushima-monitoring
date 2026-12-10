# 福島第一 魚介類・海藻類データ 自動更新：取得 → レポート＆HTMLダッシュボード生成 → 確認 → Excelへ書き込み
#   .\run_fish_update.ps1                … 対話モード（書き込み前の確認あり）
#   .\run_fish_update.ps1 -DryRun        … 取得・レポート・HTMLダッシュボード生成だけ（ブックは変更しない）
#   .\run_fish_update.ps1 -Yes           … 確認なしで書き込む（タスクスケジューラ用）
#   .\run_fish_update.ps1 -OpenDashboard … 完了後にHTMLダッシュボードをブラウザで開く
#   .\run_fish_update.ps1 -Offline       … キャッシュのみ使用して実行
param(
    [switch]$DryRun,
    [switch]$Yes,
    [switch]$Offline,
    [switch]$OpenDashboard,
    [string]$Workbook
)
$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$env:PYTHONIOENCODING = "utf-8"

$cfg = Get-Content -Raw -Encoding UTF8 (Join-Path $PSScriptRoot "config.json") | ConvertFrom-Json
if (-not $Workbook) { $Workbook = $cfg.fish_workbook }
$out = Join-Path $PSScriptRoot ("output\fish_" + (Get-Date -Format "yyyyMMdd_HHmmss"))
$dashFile = Join-Path $PSScriptRoot "output\fish_dashboard.html"

$pyArgs = @((Join-Path $PSScriptRoot "update_fish.py"), "--workbook", $Workbook, "--out", $out, "--dashboard", $dashFile)
if ($Offline) { $pyArgs += "--offline" }
& python @pyArgs
if ($LASTEXITCODE -ne 0) { throw "データ取得・解析でエラーが発生しました。" }

if ($DryRun) {
    Write-Host "`n(DryRun) ブックは変更していません。レポート: $out\report.md"
    Write-Host "HTMLダッシュボード: $dashFile"
    if ($OpenDashboard -and (Test-Path -LiteralPath $dashFile)) { Start-Process $dashFile }
    return
}

$planFile = Join-Path $out "plan.json"
$planObj = Get-Content -Raw -Encoding UTF8 $planFile | ConvertFrom-Json
$count = @($planObj.ops).Count
$pvCount = @($planObj.pivots).Count
if ($count -eq 0 -and $pvCount -eq 0) {
    Write-Host "`n書き込む内容はありません。HTMLダッシュボード: $dashFile"
    if ($OpenDashboard -and (Test-Path -LiteralPath $dashFile)) { Start-Process $dashFile }
    return
}
if (-not $Yes) {
    $ans = Read-Host "`nレポートの内容（$count 件の書き込み操作・$pvCount 件のピボット更新）をブックに反映します。よろしいですか？ (y/N)"
    if ($ans -notmatch '^[yY]') { Write-Host "中止しました。"; return }
}
& (Join-Path $PSScriptRoot "apply_plan.ps1") -Plan $planFile
Write-Host "HTMLダッシュボード: $dashFile"
if ($OpenDashboard -and (Test-Path -LiteralPath $dashFile)) { Start-Process $dashFile }
