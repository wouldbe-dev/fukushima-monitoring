# 福一データ集 自動更新：取得 → レポート表示 → 確認 → Excelへ書き込み
#   .\run_update.ps1            … 対話モード（作業員数の手入力・書き込み前の確認あり）
#   .\run_update.ps1 -DryRun    … 取得とレポート作成だけ（ブックは変更しない）
#   .\run_update.ps1 -Yes       … 確認なしで書き込む（タスクスケジューラ用。作業員数はスキップ）
param(
    [switch]$DryRun,
    [switch]$Yes,
    [string]$Workbook
)
$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$env:PYTHONIOENCODING = "utf-8"

$cfg = Get-Content -Raw -Encoding UTF8 (Join-Path $PSScriptRoot "config.json") | ConvertFrom-Json
if (-not $Workbook) { $Workbook = $cfg.workbook }
$out = Join-Path $PSScriptRoot ("output\" + (Get-Date -Format "yyyyMMdd_HHmmss"))

$pyArgs = @((Join-Path $PSScriptRoot "update_fukushima.py"), "--workbook", $Workbook, "--out", $out)
if (-not $Yes -and -not $DryRun) { $pyArgs += "--interactive" }
& python @pyArgs
if ($LASTEXITCODE -ne 0) { throw "データ取得でエラーが発生しました。" }

if ($DryRun) { Write-Host "`n(DryRun) ブックは変更していません。レポート: $out\report.md"; return }

$planFile = Join-Path $out "plan.json"
$count = @((Get-Content -Raw -Encoding UTF8 $planFile | ConvertFrom-Json).ops).Count
if ($count -eq 0) { Write-Host "`n書き込む内容はありません。"; return }
if (-not $Yes) {
    $ans = Read-Host "`nレポートの内容（$count 件の書き込み操作）をブックに反映します。よろしいですか？ (y/N)"
    if ($ans -notmatch '^[yY]') { Write-Host "中止しました。"; return }
}
& (Join-Path $PSScriptRoot "apply_plan.ps1") -Plan $planFile
