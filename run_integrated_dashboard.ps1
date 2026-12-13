# 福島第一 統合HTMLダッシュボード 更新・生成スクリプト
#   .\run_integrated_dashboard.ps1                … 海側CSV差分取得 → 魚類PDF差分取得 → 統合HTMLダッシュボード生成
#   .\run_integrated_dashboard.ps1 -Open          … 生成後にブラウザで開く
#   .\run_integrated_dashboard.ps1 -Offline       … キャッシュのみで即座にHTML再生成
param(
    [switch]$Offline,
    [switch]$Open,
    [string]$OutHtml
)
$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$env:PYTHONIOENCODING = "utf-8"

if (-not $OutHtml) { $OutHtml = Join-Path $PSScriptRoot "output\fukushima_integrated_dashboard.html" }

Write-Host "=== 1/5 海側サンプリングポイント・排水路確定流量最新化 ==="
$seaArgs = @((Join-Path $PSScriptRoot "fetch_seaside.py"))
if ($Offline) { $seaArgs += "--offline" }
if (-not $Offline) {
    & python (Join-Path $PSScriptRoot "sediment.py")
    & python (Join-Path $PSScriptRoot "fetch_levels.py")
    & python (Join-Path $PSScriptRoot "fetch_water_points.py")
    if ($LASTEXITCODE -ne 0) { Write-Warning "Water refresh failed. Using stored data." }
}
& python @seaArgs
if ($LASTEXITCODE -ne 0) { throw "海側データの取得でエラーが発生しました。" }
$flArgs = @((Join-Path $PSScriptRoot "fetch_drain_flow.py"))
if ($Offline) { $flArgs += "--offline" }
& python @flArgs
& python (Join-Path $PSScriptRoot "compute_port_leakage.py")

Write-Host "`n=== 2/5 廃炉拡張データ（RO H-3・ALPS比率・PCV/注水量・MP線量率）最新化 ==="
$extArgs = @((Join-Path $PSScriptRoot "fetch_plant_ext.py"))
if ($Offline) { $extArgs += "--offline" }
& python @extArgs
if ($LASTEXITCODE -ne 0) { throw "廃炉拡張データの取得でエラーが発生しました。" }

Write-Host "`n=== 3/5 NUCIA 福島第一トラブル等情報（リスト＋詳細）差分取得 ==="
$nuciaArgs = @((Join-Path $PSScriptRoot "fetch_nucia.py"))
if ($Offline) { $nuciaArgs += "--offline" }
& python @nuciaArgs
if ($LASTEXITCODE -ne 0) { throw "NUCIAデータの取得でエラーが発生しました。" }

Write-Host "`n=== 4/5 魚介類・海藻類最新化（DryRunでキャッシュ更新） ==="
$cfg = Get-Content -Raw -Encoding UTF8 (Join-Path $PSScriptRoot "config.json") | ConvertFrom-Json
$tmpOut = Join-Path $env:TEMP ("fukushima_integrated_" + (Get-Date -Format "yyyyMMdd_HHmmss"))
$fishArgs = @((Join-Path $PSScriptRoot "update_fish.py"), "--workbook", $cfg.fish_workbook, "--out", $tmpOut)
if ($Offline) { $fishArgs += "--offline" }
& python @fishArgs
if ($LASTEXITCODE -ne 0) { throw "魚類データの取得でエラーが発生しました。" }
Remove-Item -LiteralPath $tmpOut -Recurse -Force -ErrorAction SilentlyContinue

Write-Host "`n=== 5/5 統合HTMLダッシュボード生成 ==="
& python (Join-Path $PSScriptRoot "build_integrated_dashboard.py") --out $OutHtml
if ($LASTEXITCODE -ne 0) { throw "統合HTMLダッシュボード生成でエラーが発生しました。" }

Write-Host "`n完了: $OutHtml"
if ($Open -and (Test-Path -LiteralPath $OutHtml)) { Start-Process $OutHtml }
