# 更新計画(plan.json)をExcel本体(COM)でブックに書き込む。グラフ・書式はそのまま保持される。
param(
    [Parameter(Mandatory = $true)][string]$Plan,
    [string]$BackupDir = ""
)
$ErrorActionPreference = "Stop"
if (-not $BackupDir) { $BackupDir = Join-Path $PSScriptRoot "backup" }

$p = Get-Content -Raw -Encoding UTF8 $Plan | ConvertFrom-Json
$book = $p.workbook
if (-not (Test-Path -LiteralPath $book)) { throw "ブックが見つかりません: $book" }
if (@($p.ops).Count -eq 0) { Write-Host "書き込む内容はありません。"; return }

# バックアップ
New-Item -ItemType Directory -Force $BackupDir | Out-Null
$stamp = Get-Date -Format "yyyyMMdd_HHmmss"
$bk = Join-Path $BackupDir ("{0}_{1}{2}" -f [IO.Path]::GetFileNameWithoutExtension($book), $stamp, [IO.Path]::GetExtension($book))
Copy-Item -LiteralPath $book -Destination $bk
Write-Host "バックアップ: $bk"

$xl = New-Object -ComObject Excel.Application
$xl.Visible = $false
$xl.DisplayAlerts = $false
$wb = $null
try {
    $wb = $xl.Workbooks.Open($book, 0, $false)   # UpdateLinks=0（外部リンクを更新しない）
    if ($wb.ReadOnly) { throw "ブックが読み取り専用で開かれました。Excelでこのファイルを閉じてから再実行してください。" }

    $xl.ScreenUpdating = $false
    $xl.Calculation = -4135   # xlCalculationManual（大量書き込み中の再計算を止める）
    function ConvertTo-Cell($v) {
        if ($null -eq $v) { return "" }
        if ($v -is [pscustomobject] -and $v.date) {
            return ([datetime]::ParseExact($v.date, "yyyy-MM-dd", $null)).ToOADate()
        }
        if ($v -is [string]) {
            if ($v -notmatch '^=' -and $v -match '^[\d\s/\.\-:,]+$') { return "'" + $v }
            return $v
        }
        return [double]$v
    }
    function ConvertTo-Bgr([string]$hex) {
        $h = $hex.TrimStart('#')
        $r = [Convert]::ToInt32($h.Substring(0, 2), 16)
        $g = [Convert]::ToInt32($h.Substring(2, 2), 16)
        $b = [Convert]::ToInt32($h.Substring(4, 2), 16)
        return $r + ($g * 256) + ($b * 65536)
    }
    $n = 0
    foreach ($op in $p.ops) {
        if ($op.type -eq "add_sheet") {   # 新しいシートを追加（position="first" なら先頭、既定は末尾。既存ならスキップ）
            $exists = $false
            foreach ($s in $wb.Worksheets) {
                if ($s.Name -eq $op.sheet) { $exists = $true; break }
            }
            if (-not $exists) {
                if ($op.PSObject.Properties['position'] -and $op.position -eq "first") {
                    $firstWs = $wb.Worksheets.Item(1)
                    $nws = $wb.Worksheets.Add($firstWs)
                } else {
                    $lastWs = $wb.Worksheets.Item($wb.Worksheets.Count)
                    $nws = $wb.Worksheets.Add([Type]::Missing, $lastWs)
                }
                $nws.Name = $op.sheet
                Write-Host ("シートを追加: [{0}]" -f $op.sheet)
            }
            continue
        }
        $ws = $wb.Worksheets.Item($op.sheet)
        if ($op.type -eq "clear_range") {
            if ($ws.FilterMode) { $ws.ShowAllData() }
            if ($ws.AutoFilterMode) { $ws.AutoFilterMode = $false }
            [void]$ws.Range($op.cell).ClearContents()
            continue
        }
        if ($op.type -eq "clear_all") {
            if ($ws.FilterMode) { $ws.ShowAllData() }
            if ($ws.AutoFilterMode) { $ws.AutoFilterMode = $false }
            [void]$ws.Range($op.cell).Clear()
            continue
        }
        if ($op.type -eq "style") {
            $rng = $ws.Range($op.cell)
            if ($op.PSObject.Properties['bg'] -and $op.bg) { $rng.Interior.Color = ConvertTo-Bgr $op.bg }
            if ($op.PSObject.Properties['fg'] -and $op.fg) { $rng.Font.Color = ConvertTo-Bgr $op.fg }
            if ($op.PSObject.Properties['bold'] -and $null -ne $op.bold) { $rng.Font.Bold = [bool]$op.bold }
            if ($op.PSObject.Properties['size'] -and $op.size) { $rng.Font.Size = [double]$op.size }
            if ($op.PSObject.Properties['border'] -and $op.border) {
                $rng.Borders.LineStyle = 1
                $rng.Borders.Color = ConvertTo-Bgr "#D0D7E2"
            }
            if ($op.PSObject.Properties['autofilter'] -and $op.autofilter) {
                if ($ws.AutoFilterMode) { $ws.AutoFilterMode = $false }
                [void]$rng.AutoFilter()
            }
            if ($op.PSObject.Properties['freeze'] -and $op.freeze) {
                try {
                    $ws.Activate()
                    $xl.ActiveWindow.FreezePanes = $false
                    $ws.Range($op.freeze).Select() | Out-Null
                    $xl.ActiveWindow.FreezePanes = $true
                } catch {}
            }
            continue
        }
        if ($op.type -eq "add_chart") {
            # 同名グラフがあれば削除して作り直す（冪等）
            for ($ci = $ws.ChartObjects().Count; $ci -ge 1; $ci--) {
                if ($ws.ChartObjects($ci).Name -eq $op.name) {
                    $ws.ChartObjects($ci).Delete()
                }
            }
            $co = $ws.ChartObjects().Add([double]$op.left, [double]$op.top, [double]$op.width, [double]$op.height)
            $co.Name = [string]$op.name
            $ch = $co.Chart
            $ch.ChartType = if ($op.chart_type -eq "col") { 51 } else { 65 }  # 51=xlColumnClustered, 65=xlLineMarkers
            $ch.HasTitle = $true
            $ch.ChartTitle.Text = [string]$op.title
            $ch.ChartTitle.Font.Size = 11
            $ch.HasLegend = $true
            $ch.Legend.Position = -4107  # xlLegendPositionBottom
            # 既存系列があればクリア
            while ($ch.SeriesCollection().Count -gt 0) { $ch.SeriesCollection(1).Delete() }
            $xRng = $ws.Range($op.x_range)
            foreach ($ser in $op.series) {
                $s = $ch.SeriesCollection().NewSeries()
                $s.Name = [string]$ser.name
                $s.XValues = $xRng
                $s.Values = $ws.Range($ser.y_range)
                if ($ser.PSObject.Properties['color'] -and $ser.color) {
                    $bgr = ConvertTo-Bgr $ser.color
                    try {
                        if ($op.chart_type -eq "col") {
                            $s.Format.Fill.ForeColor.RGB = $bgr
                        } else {
                            $s.Format.Line.ForeColor.RGB = $bgr
                            $s.Format.Line.Weight = 2.0
                            $s.MarkerBackgroundColor = $bgr
                            $s.MarkerForegroundColor = $bgr
                        }
                    } catch {}
                }
            }
            if ($op.PSObject.Properties['log_y'] -and $op.log_y) {
                try { $ch.Axes(2).ScaleType = -4133 } catch {}  # xlLogarithmic
            }
            Write-Host ("グラフ作成: [{0}] {1}" -f $op.sheet, $op.title)
            continue
        }
        if ($op.type -eq "autofit") {
            [void]$ws.Range($op.cell).EntireColumn.AutoFit()
            continue
        }
        if ($op.type -eq "numfmt") {
            $ws.Range($op.cell).NumberFormatLocal = [string]$op.value
            continue
        }
        if ($op.type -eq "block") {   # 2次元の値をまとめて書く
            if ($ws.FilterMode) { $ws.ShowAllData() }
            if ($ws.AutoFilterMode) { $ws.AutoFilterMode = $false }
            $rows = @($op.values)
            $w = @($rows[0]).Count
            $arr = New-Object 'object[,]' $rows.Count, $w
            for ($r = 0; $r -lt $rows.Count; $r++) {
                $line = @($rows[$r])
                for ($i = 0; $i -lt $w; $i++) {
                    $arr[$r, $i] = ConvertTo-Cell $line[$i]
                }
            }
            $ws.Range($op.cell).Resize($rows.Count, $w).Formula = $arr
            $n += $rows.Count * $w
            Write-Host ("まとめて書き込み: [{0}] {1} から {2}行×{3}列" -f $op.sheet, $op.cell, $rows.Count, $w)
            continue
        }
        if ($op.type -eq "insert_rows") {
            $last = [int]$op.row + [int]$op.count - 1
            [void]$ws.Rows("$($op.row):$last").Insert()
            Write-Host ("行を挿入: [{0}] {1}～{2}行目" -f $op.sheet, $op.row, $last)
            continue
        }
        if ($op.type -eq "copy_rows") {   # 表のブロックを書式ごと複写（燃料体数）
            [void]$ws.Rows($op.src).Copy($ws.Rows("$($op.dest)"))
            Write-Host ("行をコピー: [{0}] {1} → {2}行目" -f $op.sheet, $op.src, $op.dest)
            continue
        }
        if ($op.type -eq "row") {
            $vals = @($op.values)
            $arr = New-Object 'object[,]' 1, $vals.Count
            for ($i = 0; $i -lt $vals.Count; $i++) {
                $arr[0, $i] = ConvertTo-Cell $vals[$i]
            }
            $rng = $ws.Range($op.cell).Resize(1, $vals.Count)
            $rng.Formula = $arr
            for ($i = 0; $i -lt $vals.Count; $i++) {   # 日付セルは日付表示にする
                $v = $vals[$i]
                if ($v -is [pscustomobject] -and $v.date) { $rng.Cells.Item(1, $i + 1).NumberFormatLocal = "yyyy/m/d" }
            }
            $n += $vals.Count
            continue
        }
        $rng = $ws.Range($op.cell)
        switch ($op.type) {
            "number"  { $rng.Value2 = [double]$op.value }
            "formula" { $rng.Formula = [string]$op.value }
            "date"    { $rng.Value2 = ([datetime]::ParseExact($op.value, "yyyy-MM-dd", $null)).ToOADate() }
            default {
                $s = [string]$op.value
                # 数値・日付に自動変換されそうな文字列は文字列として固定
                if ($s -match '^[\d\s/\.\-:,]+$') { $s = "'" + $s }
                $rng.Value2 = $s
            }
        }
        $n++
    }
    Write-Host "$n セルを書き込みました。"

    # グラフ系列の参照範囲を延長（例: 作業員!$C$3:$C$170 → $C$171）
    foreach ($c in $p.charts) {
        $sheetPat = [regex]::Escape($c.sheet)
        $pat = "('?$sheetPat'?!\`$[A-Z]+\`$\d+:\`$[A-Z]+\`$)$($c.old_end)(?!\d)"
        foreach ($ws in $wb.Worksheets) {
            foreach ($co in $ws.ChartObjects()) {
                $sc = $co.Chart.SeriesCollection()
                for ($i = 1; $i -le $sc.Count; $i++) {
                    try {
                        $s = $sc.Item($i)
                        $f = $s.Formula
                        $nf = [regex]::Replace($f, $pat, "`${1}$($c.new_end)")
                        if ($nf -ne $f) {
                            $s.Formula = $nf
                            Write-Host ("グラフ延長: [{0}] {1}" -f $ws.Name, $nf)
                        }
                    }
                    catch { }  # 数式を持たない系列（放出状況２の旧グラフなど）は対象外
                }
            }
        }
    }
    # ピボットテーブルの参照範囲を更新して再集計（共有キャッシュ・年グループ折りたたみ対応）
    if ($p.PSObject.Properties['pivots'] -and $p.pivots) {
        # まず元の CacheIndex とソース文字列でグループ化
        $groups = @{}
        $order = @()
        foreach ($pv in $p.pivots) {
            try {
                $pws = $wb.Worksheets.Item($pv.sheet)
                $pt = $pws.PivotTables($pv.name)
                $key = "{0}|{1}|{2}" -f $pv.sheet, $pt.CacheIndex, $pv.source
                if (-not $groups.ContainsKey($key)) {
                    $groups[$key] = @()
                    $order += $key
                }
                $groups[$key] += ,@{ sheet = $pv.sheet; name = $pv.name; source = [string]$pv.source; pt = $pt }
            } catch {
                Write-Warning ("ピボット取得失敗: [{0}] {1} ({2})" -f $pv.sheet, $pv.name, $_.Exception.Message)
            }
        }
        foreach ($key in $order) {
            $items = $groups[$key]
            $first = $items[0]
            $pt0 = $first.pt
            $src = $first.source
            $ok = $false
            try {
                $pc = $pt0.PivotCache()
                $pc.SourceData = $src
                $pc.Refresh()
                $ok = $true
                Write-Host ("ピボット更新: [{0}] {1} -> {2}" -f $first.sheet, $first.name, $src)
            } catch {
                # 共有キャッシュ等で直接 SourceData を変更できない場合は新キャッシュを作成して切り替え
                try {
                    $newPc = $wb.PivotCaches().Create(1, $src)
                    $pt0.ChangePivotCache($newPc)
                    $newIdx = $pt0.CacheIndex
                    for ($k = 1; $k -lt $items.Count; $k++) {
                        $items[$k].pt.CacheIndex = $newIdx
                    }
                    $pt0.PivotCache().Refresh()
                    $ok = $true
                    Write-Host ("ピボットキャッシュ再構成: [{0}] {1}他({2}件) -> {3}" -f $first.sheet, $first.name, $items.Count, $src)
                } catch {
                    Write-Warning ("ピボット更新失敗: [{0}] {1} ({2})" -f $first.sheet, $first.name, $_.Exception.Message)
                }
            }
            if ($ok) {
                # 年フィールドがあれば全項目を折りたたみ（新規追加年が四半期展開されるのを防ぐ）
                foreach ($it in $items) {
                    $pt = $it.pt
                    foreach ($pf in $pt.PivotFields()) {
                        if ($pf.Name -like '*年*') {
                            foreach ($pi in $pf.PivotItems()) {
                                try { $pi.ShowDetail = $false } catch {}
                            }
                        }
                    }
                }
            }
        }
    }

    $xl.Calculation = -4105   # xlCalculationAutomatic
    $xl.ScreenUpdating = $true
    $wb.Save()
    Write-Host "保存しました: $book"
}
finally {
    if ($wb) { $wb.Close($false) }
    $xl.Quit()
    [void][Runtime.InteropServices.Marshal]::ReleaseComObject($xl)
    [GC]::Collect()
}
