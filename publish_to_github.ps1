# ローカルPC（日本IP：東電Akamai遮断なし）から全データを最新化し、
# ローカルExcel 2冊（開いている場合は自動スキップ）＆クラウド用ベースライン(data/)を更新して
# GitHub Pages へ自動反映するスクリプト（Windows タスクスケジューラ無人・非表示実行対応）
#
# 使い方:
#   .\publish_to_github.ps1                … 全系統取得 ＋ Excel更新(未オープン時) ＋ GitHub Push
#   .\publish_to_github.ps1 -SkipExcel     … Excelブックは触らず Webデータ＆GitHub Push のみ
#   .\publish_to_github.ps1 -NoPush        … ローカル更新＆HTML生成のみ（Pushしない）
#   .\publish_to_github.ps1 -Offline       … キャッシュからベースライン更新＆再ビルド
param(
    [switch]$Offline,
    [switch]$SkipExcel,
    [switch]$NoPush
)

$ErrorActionPreference = "Stop"
try { [Console]::OutputEncoding = [Text.Encoding]::UTF8 } catch {}
$env:PYTHONIOENCODING = "utf-8"
$env:GIT_TERMINAL_PROMPT = "0"
$env:GCM_INTERACTIVE = "Never"
$env:PYTHONUNBUFFERED = "1"

# タスクスケジューラ実行時でも確実にリポジトリルートを作業ディレクトリにする
Set-Location -LiteralPath $PSScriptRoot

# ログ出力設定（Start-Transcriptは非表示実行でWin32 0x5エラーになるため直接ファイル追記）
$logDir = Join-Path $PSScriptRoot "logs"
if (-not (Test-Path -LiteralPath $logDir)) { New-Item -ItemType Directory -Path $logDir | Out-Null }
$logFile = Join-Path $logDir ("publish_" + (Get-Date -Format "yyyyMMdd_HHmmss") + ".log")

function Write-Log {
    param([string]$Message)
    $line = "[$(Get-Date -Format 'HH:mm:ss')] $Message"
    Add-Content -LiteralPath $logFile -Value $line -Encoding UTF8
    Write-Host $line
}

function Invoke-Logged {
    param(
        [string]$Exe,
        [string[]]$ArgList
    )
    $started = Get-Date
    $label = if ($ArgList[0] -eq "-NoProfile") { "Excel" } else { $ArgList[0] }
    Write-Log "START $label"
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        & $Exe @ArgList 2>&1 | ForEach-Object {
            $txt = $_.ToString()
            Add-Content -LiteralPath $logFile -Value $txt -Encoding UTF8
            Write-Host $txt
        }
        $exitCode = $LASTEXITCODE
        Write-Log "END $label exit=$exitCode elapsed=$([int]((Get-Date)-$started).TotalSeconds)s"
        return $exitCode
    } finally {
        $ErrorActionPreference = $prevEap
    }
}

function Resolve-ToolPath {
    param([string]$Name, [string[]]$Candidates)
    $cmd = Get-Command $Name -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    foreach ($c in $Candidates) {
        if ($c -and (Test-Path -LiteralPath $c)) { return $c }
    }
    throw "$Name が見つかりません。PATH を確認してください。"
}

function Test-ExcelUnlocked {
    param([string]$Path)
    if (-not $Path -or -not (Test-Path -LiteralPath $Path)) { return $false }
    $dir = Split-Path -Parent $Path
    $leaf = Split-Path -Leaf $Path
    $lockFile = Join-Path $dir ("~$" + $leaf)
    if (Test-Path -LiteralPath $lockFile) { return $false }
    try {
        $fs = [System.IO.File]::Open($Path, [System.IO.FileMode]::Open, [System.IO.FileAccess]::ReadWrite, [System.IO.FileShare]::None)
        $fs.Close()
        $fs.Dispose()
        return $true
    } catch {
        return $false
    }
}

$py = Resolve-ToolPath "python" @(
    (Join-Path $env:LOCALAPPDATA "Programs\Python\Python312\python.exe"),
    (Join-Path $env:LOCALAPPDATA "Programs\Python\Python311\python.exe"),
    "C:\Python312\python.exe"
)
$git = Resolve-ToolPath "git" @(
    "C:\Program Files\Git\cmd\git.exe",
    "C:\Program Files (x86)\Git\cmd\git.exe"
)
$psExe = "powershell.exe"
$held = $false
$runStart = Get-Date

try {
    Write-Log "=== 開始 (Python: $py) ==="
    $warnings = @()
    # Prevent idle sleep during this job only. Do not force the display on or alter the power plan.
    try {
        Add-Type -Namespace Monitor -Name JobPower -MemberDefinition @"
[System.Runtime.InteropServices.DllImport("kernel32.dll")]
public static extern uint SetThreadExecutionState(uint flags);
"@
        $held = [Monitor.JobPower]::SetThreadExecutionState([uint32]2147483649) -ne 0
        Write-Log "Idle sleep request active=$held pid=$PID"
    } catch { Write-Log "[WARN] Power request unavailable: $_" }
    if (-not $NoPush) {
        if ((& $git branch --show-current) -ne 'main') { throw "main 以外のブランチからは公開しません" }
        if (& $git diff --cached --name-only) { throw "ステージ済みの変更を保護するため中止" }
    }

    # --- 1/7 海側サンプリングポイント（海水表層・底層・海底土・護岸地下水・排水路） ---
    Write-Log "=== 1/7 海側サンプリングポイント・排水路確定流量最新化 ==="
    $a1 = @("fetch_seaside.py"); if ($Offline) { $a1 += "--offline" }
    $rc = Invoke-Logged $py $a1
    if ($rc -ne 0) { $warnings += "fetch_seaside (exit=$rc)"; Write-Log "[WARN] fetch_seaside exit=$rc (既存データ保持して継続)" }

    $a1b = @("fetch_drain_flow.py"); if ($Offline) { $a1b += "--offline" }
    $rc = Invoke-Logged $py $a1b
    if ($rc -ne 0) { $warnings += "fetch_drain_flow (exit=$rc)"; Write-Log "[WARN] fetch_drain_flow exit=$rc (既存データ保持して継続)" }

    $rc = Invoke-Logged $py @("compute_port_leakage.py")
    if ($rc -ne 0) { $warnings += "compute_port_leakage (exit=$rc)"; Write-Log "[WARN] compute_port_leakage exit=$rc (既存データ保持して継続)" }

    # --- 2/7 廃炉拡張データ（RO入口H-3・ALPS 5区分・1〜3号機PCV/注水量・MP-1〜8） ---
    Write-Log "=== 2/7 廃炉拡張データ最新化 ==="
    $a2 = @("fetch_plant_ext.py"); if ($Offline) { $a2 += "--offline" }
    $rc = Invoke-Logged $py $a2
    if ($rc -ne 0) { $warnings += "fetch_plant_ext (exit=$rc)"; Write-Log "[WARN] fetch_plant_ext exit=$rc (既存データ保持して継続)" }

    # --- 3/7 NUCIA 福島第一（リスト＋詳細） ---
    Write-Log "=== 3/7 NUCIA 福島第一 差分更新 ==="
    $a3 = @("fetch_nucia.py"); if ($Offline) { $a3 += "--offline" }
    $rc = Invoke-Logged $py $a3
    if ($rc -ne 0) { $warnings += "fetch_nucia (exit=$rc)"; Write-Log "[WARN] fetch_nucia exit=$rc (既存データ保持して継続)" }

    # config.json 読み込み（ローカル専用・Git管理外）
    $cfgPath = Join-Path $PSScriptRoot "config.json"
    $cfg = if (Test-Path -LiteralPath $cfgPath) { Get-Content -Raw -Encoding UTF8 $cfgPath | ConvertFrom-Json } else { $null }

    # --- 4/7 魚介類・海藻類（PDF取得 ＋ 開いていなければ魚類Excel更新） ---
    Write-Log "=== 4/7 魚介類・海藻類 差分更新 ==="
    if (-not $Offline) {
        $fishWb = if ($cfg -and $cfg.fish_workbook) { $cfg.fish_workbook } else { "" }
        if (-not $SkipExcel -and $fishWb -and (Test-ExcelUnlocked $fishWb)) {
            Write-Log "魚類Excelブックが未使用のため自動更新を実行します..."
            $rc = Invoke-Logged $psExe @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", (Join-Path $PSScriptRoot "run_fish_update.ps1"), "-Yes")
            if ($rc -ne 0) {
                $warnings += "run_fish_update (exit=$rc)"
                Write-Log "[WARN] 魚類Excel更新失敗 (exit=$rc) → PDF取得フォールバック実行"
                $null = Invoke-Logged $py @("-c", "import update_fish as uf; uf.discover_and_download_pdfs(offline=False)")
            }
        } else {
            if (-not $SkipExcel -and $fishWb) {
                Write-Log "[SKIP] 魚類Excelブックが開いているか未接続のため、PDF取得のみ実行します。"
            }
            $rc = Invoke-Logged $py @("-c", "import update_fish as uf; uf.discover_and_download_pdfs(offline=False)")
            if ($rc -ne 0) { $warnings += "fish_pdf (exit=$rc)"; Write-Log "[WARN] 魚類PDF取得 exit=$rc" }
        }
    }

    # --- 5/7 福一事故各種データ集（開いていなければ事故データExcel更新、開いていればクラウド差分のみ） ---
    Write-Log "=== 5/7 福一事故各種データ集 差分更新 ==="
    if (-not $Offline) {
        $accWb = if ($cfg -and $cfg.workbook) { $cfg.workbook } else { "" }
        if (-not $SkipExcel -and $accWb -and (Test-ExcelUnlocked $accWb)) {
            Write-Log "事故データ集Excelブックが未使用のため自動更新（作業員OCR含む）を実行します..."
            $rc = Invoke-Logged $psExe @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", (Join-Path $PSScriptRoot "run_update.ps1"), "-Yes")
            if ($rc -eq 2) {
                # ブックへの書き込みは完了。一部シートに ⚠ がある
                $warnings += "事故データ集の一部シートに⚠（上のレポート参照）"
                Write-Log "[WARN] 事故データ集: 一部シートを更新できていません。レポートの ⚠ を確認してください。"
            } elseif ($rc -ne 0) {
                $warnings += "run_update (exit=$rc)"
                Write-Log "[WARN] 事故データ集Excel更新失敗 (exit=$rc) → クラウド差分更新フォールバック実行"
                $null = Invoke-Logged $py @("update_accident_cloud.py")
            }
        } else {
            if (-not $SkipExcel -and $accWb) {
                Write-Log "[SKIP] 事故データ集Excelブックが開いているか未接続のため、Web側差分のみ更新します。"
            }
            $rc = Invoke-Logged $py @("update_accident_cloud.py")
            if ($rc -ne 0) { $warnings += "accident_cloud (exit=$rc)"; Write-Log "[WARN] accident_cloud exit=$rc" }
        }
    }

    # --- 6/7 クラウド用ベースライン (data/) ＆ 統合HTML生成 ---
    Write-Log "=== 6/7 クラウド用ベースライン (data/) ＆ 統合HTML生成 ==="
    if (-not $Offline) {
        $rc = Invoke-Logged $py @("fetch_tracer.py")
        if ($rc -ne 0) { $warnings += "tracer samples (exit=$rc)"; Write-Log "[WARN] retained previous K and harbour sample plans" }
        $rc = Invoke-Logged $py @("export_water_baseline.py")
        if ($rc -ne 0) { $warnings += "water baseline (exit=$rc)"; Write-Log "[WARN] previous water tables retained for failed sources" }
    }
    $rc = Invoke-Logged $py @("export_cloud_baselines.py")
    if ($rc -ne 0) { throw "export_cloud_baselines 失敗 (exit=$rc)" }
    $rc = Invoke-Logged $py @("build_site.py", "--out", "docs")
    if ($rc -ne 0) { throw "build_integrated_dashboard 失敗 (exit=$rc)" }
    New-Item -ItemType Directory -Path (Join-Path $PSScriptRoot "output") -Force | Out-Null
    Copy-Item (Join-Path $PSScriptRoot "docs\Integrated-dashboard.html") (Join-Path $PSScriptRoot "output\fukushima_integrated_dashboard.html") -Force

    # --- 7/7 GitHub へPush（GitHub Actions が自動で Pages 公開） ---
    Write-Log "=== 7/7 GitHub へPush ==="
    if ($NoPush) {
        Write-Log "(-NoPush 指定のため Push をスキップしました)"
    } else {
        $rc = Invoke-Logged $git @("add", "-u", "--", "data/")
        if ($rc -ne 0) { throw "git add 失敗 (exit=$rc)" }
        $st = & $git diff --cached --name-only -- data/
        if ($st) {
            $stamp = Get-Date -Format "yyyy-MM-dd HH:mm"
            $rc = Invoke-Logged $git @("commit", "-m", "Update monitoring data ($stamp)")
            if ($rc -ne 0) { throw "git commit 失敗 (exit=$rc)" }
        }
        # If the preceding run failed during push, retry the pending data commit too.
        if ($st -or (& $git log -1 --format=%s origin/main..HEAD) -like 'Update monitoring data (*') {
            $rc = Invoke-Logged $git @("pull", "--rebase", "--autostash", "origin", "main")
            if ($rc -ne 0) { throw "git pull --rebase 失敗 (exit=$rc)" }
            $rc = Invoke-Logged $git @("push", "origin", "main")
            if ($rc -ne 0) { throw "git push 失敗 (exit=$rc)" }
            Write-Log "Push完了: 数分以内に GitHub Pages へ自動反映されます。"
        } else {
            Write-Log "data/ に変更はありませんでした（最新状態です）。"
        }
    }

    if ($warnings.Count -gt 0) {
        Write-Log "[注意] 一部ステップで警告がありましたが処理を完了しました: $($warnings -join ', ')"
        Write-Log "=== 警告ありで終了（$($warnings.Count) 件） ==="
    } else {
        Write-Log "=== 正常終了 ==="
    }
} catch {
    Write-Log "[ERROR] $_"
    throw
} finally {
    if ($held) { $null = [Monitor.JobPower]::SetThreadExecutionState([uint32]2147483648) }
    Write-Log "FINISH elapsed=$([int]((Get-Date)-$runStart).TotalSeconds)s"
    # 古いログを30件までローテーション
    Get-ChildItem -Path $logDir -Filter "publish_*.log" -ErrorAction SilentlyContinue |
        Sort-Object LastWriteTime -Descending |
        Select-Object -Skip 30 |
        Remove-Item -Force -ErrorAction SilentlyContinue
}
