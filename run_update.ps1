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
$planObj = Get-Content -Raw -Encoding UTF8 $planFile | ConvertFrom-Json
$count = @($planObj.ops).Count
$warn = @($planObj.warnings | Where-Object { $_ })
# 無人実行（-Yes）では、⚠ があれば終了コード 2 で呼び出し元に知らせる（書き込みは完了している）
function Exit-WithWarnings {
    if ($warn.Count -eq 0) { return }
    Write-Host "`n⚠ 更新できなかった項目・確認が必要な項目: $($warn.Count) 件"
    $warn | ForEach-Object { Write-Host "  $_" }
    if ($Yes) { exit 2 }
}
if ($count -eq 0) { Write-Host "`n書き込む内容はありません。"; Exit-WithWarnings; return }
if (-not $Yes) {
    $ans = Read-Host "`nレポートの内容（$count 件の書き込み操作）をブックに反映します。よろしいですか？ (y/N)"
    if ($ans -notmatch '^[yY]') { Write-Host "中止しました。"; return }
}
& (Join-Path $PSScriptRoot "apply_plan.ps1") -Plan $planFile
Exit-WithWarnings
