# ローカルPC（日本IP：東電Akamai遮断なし）から全データを最新化し、
# クラウド用ベースライン(data/)を更新して GitHub Pages へ自動反映するスクリプト
#   .\publish_to_github.ps1           … 全データ取得 → ベースライン更新 → コミット＆Push
#   .\publish_to_github.ps1 -Offline  … キャッシュからベースライン更新 → コミット＆Push
param(
    [switch]$Offline
)
$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$env:PYTHONIOENCODING = "utf-8"

Write-Host "=== 1/6 海側サンプリングポイント最新化 ==="
$a1 = @("fetch_seaside.py"); if ($Offline) { $a1 += "--offline" }
& python @a1; if ($LASTEXITCODE -ne 0) { throw "fetch_seaside 失敗" }

Write-Host "`n=== 2/6 廃炉拡張データ（RO H-3・ALPS比率・PCV/注水量・MP）最新化 ==="
$a2 = @("fetch_plant_ext.py"); if ($Offline) { $a2 += "--offline" }
& python @a2; if ($LASTEXITCODE -ne 0) { throw "fetch_plant_ext 失敗" }

Write-Host "`n=== 3/6 NUCIA 福島第一（リスト＋詳細）差分更新 ==="
$a3 = @("fetch_nucia.py"); if ($Offline) { $a3 += "--offline" }
& python @a3; if ($LASTEXITCODE -ne 0) { throw "fetch_nucia 失敗" }

Write-Host "`n=== 4/6 魚介類PDF・事故データ集（作業員OCR・一斉メール・放出量等）差分更新 ==="
if (-not $Offline) {
    & python -c "import update_fish as uf; uf.discover_and_download_pdfs(offline=False)"
    & python update_accident_cloud.py
}

Write-Host "`n=== 5/6 クラウド用ベースライン (data/) ＆ 統合HTML生成 ==="
& python export_cloud_baselines.py; if ($LASTEXITCODE -ne 0) { throw "export_cloud_baselines 失敗" }
& python build_integrated_dashboard.py; if ($LASTEXITCODE -ne 0) { throw "build_integrated_dashboard 失敗" }

Write-Host "`n=== 6/6 GitHub へPush（GitHub Actions が自動で Pages 公開） ==="
git add data/
$st = git status --porcelain data/
if ($st) {
    $stamp = Get-Date -Format "yyyy-MM-dd HH:mm"
    git commit -m "Update monitoring data ($stamp)"
    git push origin main
    Write-Host "Push完了: 数分以内に GitHub Pages へ自動反映されます。"
} else {
    Write-Host "data/ に変更はありませんでした。"
}
