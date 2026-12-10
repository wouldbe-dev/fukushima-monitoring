# マスターExcelブック（福一事故各種データ集・福島港湾魚類）の既知5+1行を
# Excel本体(COM)経由＋自動バックアップ付きで安全に補正するスクリプト
$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$env:PYTHONIOENCODING = "utf-8"

$outDir = Join-Path $PSScriptRoot "out_fix_master"
Write-Host "=== 1/3 補正計画 (plan.json) を生成 ==="
& python (Join-Path $PSScriptRoot "fix_master_workbooks.py") --out-dir $outDir
if ($LASTEXITCODE -ne 0) { throw "補正計画の生成に失敗しました。" }

Write-Host "`n=== 2/3 福一事故各種データ集（汚染水5行）をExcel COM経由で安全に補正 ==="
& powershell -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot "apply_plan.ps1") -Plan (Join-Path $outDir "plan_fix_water.json")
if ($LASTEXITCODE -ne 0) { throw "汚染水ブックの補正に失敗しました。" }

Write-Host "`n=== 3/3 福島港湾魚類ブック（統合シート ニベ1行）をExcel COM経由で安全に補正 ==="
& powershell -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot "apply_plan.ps1") -Plan (Join-Path $outDir "plan_fix_fish.json")
if ($LASTEXITCODE -ne 0) { throw "魚類ブックの補正に失敗しました。" }

Write-Host "`n完了: 両マスターブックの補正が正常に終了しました（バックアップは backup\ に保存済み）。"
