# -*- coding: utf-8 -*-
"""
福島第一 魚介類・海藻類 インタラクティブHTMLダッシュボード生成モジュール

外部CDN不要（完全オフライン動作）の単一HTMLファイル `fish_dashboard.html` を生成する。
update_fish.py から自動呼び出しされるほか、単体実行も可能。
"""
import datetime as dt
import json
import statistics
from collections import defaultdict
from pathlib import Path


def _num(v):
    return float(v) if isinstance(v, (int, float)) else None


def _nd0(v):
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str) and (v.upper() == "ND" or v.startswith("ND(") or v.startswith("＜") or v.startswith("<")):
        return 0.0
    return None


def _limit_val(v):
    """ND(4.0) や ＜2.4E+00 から検出限界値（数値）を取り出す（グラフの参考プロット用）。"""
    if isinstance(v, (int, float)):
        return None
    if not isinstance(v, str):
        return None
    s = v.strip()
    if s.startswith("＜") or s.startswith("<"):
        try:
            return float(s[1:].strip())
        except ValueError:
            return None
    if s.upper().startswith("ND(") and s.endswith(")"):
        try:
            return float(s[3:-1].strip())
        except ValueError:
            return None
    return None


def _build_payload(port_in_rows: list[dict], data: dict[str, list[dict]], generated_at: str) -> dict:
    """ブラウザ側で高速・軽量に動作するようコンパクトなJSONペイロードを構築する。"""
    def pack_cs(rows):
        places, species, labs, pdfs = [], [], [], []
        p_idx, s_idx, l_idx, f_idx = {}, {}, {}, {}
        def intern(val, lst, idx):
            v = val or ""
            if v not in idx:
                idx[v] = len(lst)
                lst.append(v)
            return idx[v]
        packed = []
        for r in rows:
            # [date, sp_i, no, pl_i, cs134, cs137, cs_tot, nd0, ub, lab_i, pdf_i]
            c134, c137, tot = r.get("cs134"), r.get("cs137"), r.get("cs_total")
            # 手入力Excelの誤記（例: 2014/10/31 ニベ Cs-137=31 に対し合計=3）を自動補正
            if isinstance(c137, (int, float)) and isinstance(tot, (int, float)) and tot < c137 - 1.5:
                tot = round((float(c134) if isinstance(c134, (int, float)) else 0.0) + float(c137), 4)
            nd0 = _nd0(tot)
            nd0_v = 0.0 if nd0 is None else round(nd0, 4)
            # 上限値 (Upper Bound: ND は検出限界値 DL を代入)
            u134 = float(c134) if isinstance(c134, (int, float)) else _limit_val(c134)
            u137 = float(c137) if isinstance(c137, (int, float)) else _limit_val(c137)
            if u134 is not None or u137 is not None:
                ub_v = round(max(nd0_v, (u134 or 0.0) + (u137 or 0.0)), 4)
            else:
                ub_v = nd0_v
            packed.append([
                r["date"],
                intern(r.get("species", ""), species, s_idx),
                r.get("no", "") or "",
                intern(r.get("place", ""), places, p_idx),
                c134,
                c137,
                tot,
                nd0_v,
                ub_v,
                intern(r.get("lab", ""), labs, l_idx),
                intern(r.get("pdf", ""), pdfs, f_idx),
            ])
        return {"places": places, "species": species, "labs": labs, "pdfs": pdfs, "rows": packed}

    sw_packed = []
    for r in data.get("seaweed", []):
        sw_packed.append({
            "d": r["date"], "pl": r.get("place", ""), "sp": r.get("species", ""),
            "h3lf": r.get("h3_l_free"), "h3lo": r.get("h3_l_org"),
            "h3kf": r.get("h3_kg_free"), "h3ko": r.get("h3_kg_org"),
            "i129": r.get("i129"), "c134": r.get("cs134"), "c137": r.get("cs137"),
            "ctot": r.get("cs_total"), "nd0": _nd0(r.get("cs_total")),
            "lab": r.get("lab", ""), "pdf": r.get("pdf", ""),
            "h3lf_lim": _limit_val(r.get("h3_l_free")),
            "h3lo_lim": _limit_val(r.get("h3_l_org")),
        })

    h3_packed = []
    for r in data.get("fish_h3", []):
        h3_packed.append({
            "d": r["date"], "pl": r.get("place", ""), "sp": r.get("species", ""), "no": r.get("no", "") or "",
            "h3lf": r.get("h3_l_free"), "h3lo": r.get("h3_l_org"),
            "h3kf": r.get("h3_kg_free"), "h3ko": r.get("h3_kg_org"),
            "rcs": r.get("ref_cs"), "lab": r.get("lab", ""),
            "swd": r.get("sw_date") or "", "swh3": r.get("sw_h3"),
            "pdf": r.get("pdf", ""),
            "h3lf_lim": _limit_val(r.get("h3_l_free")),
            "swh3_lim": _limit_val(r.get("sw_h3")),
        })

    sr_packed = []
    for r in data.get("fish_sr", []):
        sr_packed.append({
            "d": r["date"], "pl": r.get("place", ""), "sp": r.get("species", ""), "no": r.get("no", "") or "",
            "sr": r.get("sr90"), "sr_lim": _limit_val(r.get("sr90")),
            "rcs": r.get("ref_cs"), "lab": r.get("lab", ""), "pdf": r.get("pdf", ""),
        })

    return {
        "generated_at": generated_at,
        "port_in": pack_cs(port_in_rows),
        "port_out": pack_cs(data.get("port_out", [])),
        "seaweed": sw_packed,
        "fish_h3": h3_packed,
        "fish_sr": sr_packed,
    }


HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<meta name="robots" content="noindex, nofollow, noarchive, nosnippet, noimageindex">
<meta name="googlebot" content="noindex, nofollow, noarchive, nosnippet">
<title>福島第一 魚介類・海藻類 放射性物質モニタリング ダッシュボード</title>
<style>
:root {
  --bg: #f4f6f9;
  --surface: #ffffff;
  --surface-alt: #f8fafc;
  --border: #dfe5ee;
  --text: #1b2533;
  --muted: #5c6b7f;
  --accent: #1d5fd6;
  --accent-soft: #e8f0fe;
  --in-color: #d9483b;
  --out-color: #1d6fd6;
  --sw-color: #15803d;
  --h3-color: #0284c7;
  --sea-color: #f59e0b;
  --sr-color: #7c3aed;
  --danger: #c81e1e;
  --radius: 10px;
  --shadow: 0 1px 3px rgba(15, 23, 42, 0.06), 0 1px 2px rgba(15, 23, 42, 0.04);
}
* { box-sizing: border-box; }
body {
  margin: 0;
  font-family: "BIZ UDPGothic", "UD デジタル 教科書体 NK-R", "Meiryo", "Yu Gothic UI", "Segoe UI", system-ui, sans-serif;
  background: var(--bg);
  color: var(--text);
  line-height: 1.5;
}
header {
  background: linear-gradient(135deg, #0f294a 0%, #1b4378 100%);
  color: #fff;
  padding: 18px 24px 0 24px;
  box-shadow: 0 2px 8px rgba(15, 23, 42, 0.14);
}
.head-top {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: baseline;
  gap: 8px 16px;
  max-width: 1460px;
  margin: 0 auto 14px auto;
}
.head-top h1 {
  margin: 0;
  font-size: 1.25rem;
  font-weight: 700;
  letter-spacing: 0.02em;
}
.head-meta {
  font-size: 0.82rem;
  color: #cbd9ee;
}
.tabs {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  max-width: 1460px;
  margin: 0 auto;
}
.tab-btn {
  border: none;
  background: rgba(255,255,255,0.12);
  color: #dbe7f7;
  padding: 10px 18px;
  font-size: 0.9rem;
  font-weight: 600;
  border-radius: 8px 8px 0 0;
  cursor: pointer;
  transition: background 0.15s, color 0.15s;
}
.tab-btn:hover { background: rgba(255,255,255,0.22); color: #fff; }
.tab-btn.active { background: var(--bg); color: var(--text); }
main {
  max-width: 1460px;
  margin: 0 auto;
  padding: 20px 24px 48px 24px;
}
.panel { display: none; }
.panel.active { display: block; }
.kpi-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
  gap: 14px;
  margin-bottom: 18px;
}
.kpi {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 14px 16px;
  box-shadow: var(--shadow);
  border-top: 3px solid var(--accent);
}
.kpi.in { border-top-color: var(--in-color); }
.kpi.out { border-top-color: var(--out-color); }
.kpi.sw { border-top-color: var(--sw-color); }
.kpi.h3 { border-top-color: var(--h3-color); }
.kpi.sr { border-top-color: var(--sr-color); }
.kpi-label { font-size: 0.78rem; color: var(--muted); font-weight: 600; }
.kpi-val { font-size: 1.55rem; font-weight: 700; margin: 4px 0 2px 0; font-variant-numeric: tabular-nums; }
.kpi-sub { font-size: 0.78rem; color: var(--muted); }
.card {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 16px 18px;
  margin-bottom: 18px;
  box-shadow: var(--shadow);
}
.card-head {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  margin-bottom: 12px;
}
.card-head h2 {
  margin: 0;
  font-size: 1.02rem;
  font-weight: 700;
}
.controls {
  display: flex;
  flex-wrap: wrap;
  gap: 10px 14px;
  align-items: center;
  background: var(--surface-alt);
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 10px 14px;
  margin-bottom: 14px;
  font-size: 0.85rem;
}
.ctrl-group {
  display: flex;
  align-items: center;
  gap: 6px;
}
.ctrl-group label { color: var(--muted); font-weight: 600; white-space: nowrap; }
select, input[type="text"], input[type="number"] {
  border: 1px solid #cbd5e1;
  border-radius: 6px;
  padding: 5px 8px;
  font-size: 0.85rem;
  background: #fff;
  color: var(--text);
}
select { max-width: 240px; }
.btn {
  border: 1px solid #cbd5e1;
  background: #fff;
  color: var(--text);
  border-radius: 6px;
  padding: 5px 11px;
  font-size: 0.82rem;
  font-weight: 600;
  cursor: pointer;
}
.btn:hover { background: #f1f5f9; }
.btn.primary { background: var(--accent); color: #fff; border-color: var(--accent); }
.btn.primary:hover { background: #174eb5; }
.btn.active-toggle { background: var(--accent-soft); color: var(--accent); border-color: var(--accent); }
.chart-wrap {
  position: relative;
  width: 100%;
  height: 390px;
}
.chart-wrap.tall { height: 430px; }
canvas.chart-cv {
  width: 100%;
  height: 100%;
  display: block;
}
.legend {
  display: flex;
  flex-wrap: wrap;
  gap: 14px;
  font-size: 0.82rem;
  color: var(--muted);
  margin-top: 6px;
}
.legend-item { display: inline-flex; align-items: center; gap: 5px; }
.swatch { width: 11px; height: 11px; border-radius: 3px; display: inline-block; }
.swatch.circle { border-radius: 50%; }
.swatch.dashed { width: 16px; height: 0; border-top: 2px dashed var(--danger); background: none; }
.tooltip {
  position: fixed;
  pointer-events: none;
  z-index: 9999;
  background: rgba(15, 23, 42, 0.94);
  color: #f8fafc;
  padding: 8px 11px;
  border-radius: 7px;
  font-size: 0.8rem;
  line-height: 1.45;
  box-shadow: 0 6px 18px rgba(0,0,0,0.22);
  display: none;
  max-width: 340px;
  white-space: pre-line;
}
.split-2 {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 18px;
}
@media (max-width: 1024px) {
  .split-2 { grid-template-columns: 1fr; }
}
.tbl-wrap {
  overflow-x: auto;
  max-height: 460px;
  overflow-y: auto;
  border: 1px solid var(--border);
  border-radius: 8px;
}
table {
  width: 100%;
  border-collapse: collapse;
  font-size: 0.83rem;
  font-variant-numeric: tabular-nums;
}
thead th {
  position: sticky;
  top: 0;
  background: #edf2f8;
  color: var(--text);
  font-weight: 700;
  text-align: left;
  padding: 8px 10px;
  border-bottom: 1px solid #cfd8e5;
  white-space: nowrap;
  cursor: pointer;
  user-select: none;
}
thead th.num, tbody td.num { text-align: right; }
tbody td {
  padding: 6px 10px;
  border-bottom: 1px solid #eef2f7;
  white-space: nowrap;
}
tbody tr:hover { background: #f5f8fd; }
tbody tr.clickable { cursor: pointer; }
tbody tr.over100 { background: #fef2f2; }
tbody tr.over100:hover { background: #fee2e2; }
.badge-over {
  display: inline-block;
  background: #fee2e2;
  color: #b91c1c;
  font-weight: 700;
  padding: 1px 6px;
  border-radius: 4px;
}
.badge-nd {
  color: #8a99ad;
}
.pager {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  margin-top: 10px;
  font-size: 0.83rem;
  color: var(--muted);
}
.note-line {
  font-size: 0.8rem;
  color: var(--muted);
  margin: 4px 0 0 0;
}
.src-line {
  font-size: 0.74rem;
  color: #64748b;
  margin: 8px 0 0 0;
  padding-top: 6px;
  border-top: 1px dashed #e2e8f0;
  line-height: 1.45;
}
.src-line a { color: #2563eb; text-decoration: none; }
.src-line a:hover { text-decoration: underline; }
</style>
</head>
<body>
<header>
  <div class="head-top">
    <h1>福島第一原子力発電所 魚介類・海藻類モニタリング ダッシュボード</h1>
    <div class="head-meta" id="headMeta"></div>
  </div>
  <nav class="tabs">
    <button class="tab-btn active" data-tab="overview">総合比較（港湾内 vs 港湾外）</button>
    <button class="tab-btn" data-tab="port_in">港湾内 詳細</button>
    <button class="tab-btn" data-tab="port_out">港湾外（20km圏内）詳細</button>
    <button class="tab-btn" data-tab="seaweed">海藻類（H-3 / I-129 / Cs）</button>
    <button class="tab-btn" data-tab="h3_sr">魚介類 H-3 / Sr-90</button>
  </nav>
</header>

<main>
  <!-- TAB 1: OVERVIEW -->
  <section id="tab-overview" class="panel active">
    <div class="kpi-grid" id="overviewKpis"></div>

    <div class="card">
      <div class="card-head">
        <h2>年別推移比較：港湾内 vs 港湾外（20km圏内）</h2>
        <div class="ctrl-group">
          <label>指標</label>
          <select id="ovMetric">
            <option value="mean">平均値（Bq/kg生）</option>
            <option value="max">最大値（Bq/kg生）</option>
            <option value="median">中央値（Bq/kg生）</option>
            <option value="rate100">100 Bq/kg以上の割合（%）</option>
            <option value="count">採取件数</option>
          </select>
          <select id="ovNdMode">
            <option value="both">ND扱い：下限(0)＋上限(検出限界) 併記</option>
            <option value="lo">ND扱い：下限(ND=0)のみ</option>
            <option value="hi">ND扱い：上限(ND=検出限界)のみ</option>
          </select>
          <button class="btn active-toggle" id="ovScaleBtn" data-log="1">対数軸 (Log)</button>
          <button class="btn" onclick="saveCanvasPng('ovChart','overview_yearly.png')">PNG保存</button>
          <button class="btn primary" id="ovChartCsvBtn">CSV</button>
        </div>
      </div>
      <div class="chart-wrap"><canvas id="ovChart" class="chart-cv"></canvas></div>
      <div class="legend" id="ovLegend"></div>
      <p class="src-line">出典: <a href="https://www.tepco.co.jp/decommission/data/analysis/index-j.html" target="_blank" rel="noopener">東京電力「魚介類の核種分析結果＜福島第一原子力発電所港湾内／20km圏内海域＞」公表PDF</a>（港湾内・港湾外 2012年〜最新）</p>
    </div>

    <div class="card">
      <div class="card-head">
        <h2>年別サマリー比較表（2012年〜最新）</h2>
        <button class="btn" id="ovCsvBtn">CSVダウンロード</button>
      </div>
      <div class="tbl-wrap"><table id="ovTable"></table></div>
      <p class="src-line">出典: 東京電力「魚介類の核種分析結果（港湾内／20km圏内海域）」公表PDF 集計値（下限: ND=0、上限: ND=検出限界値DL）</p>
    </div>
  </section>

  <!-- TAB 2: PORT IN -->
  <section id="tab-port_in" class="panel">
    <div class="controls" id="inControls">
      <div class="ctrl-group"><label>年</label><select id="inYearFrom"></select>〜<select id="inYearTo"></select></div>
      <div class="ctrl-group"><label>魚種</label><select id="inSpecies"></select></div>
      <div class="ctrl-group"><label>場所</label><select id="inPlace"></select></div>
      <div class="ctrl-group"><label>検索</label><input type="text" id="inSearch" placeholder="魚種・場所・PDF名" style="width:150px"></div>
      <div class="ctrl-group">
        <label><input type="checkbox" id="inShowNd" checked> NDを0.1付近に表示(Log)</label>
      </div>
      <button class="btn active-toggle" id="inScaleBtn" data-log="1">対数軸 (Log)</button>
      <button class="btn" id="inResetBtn">条件リセット</button>
      <button class="btn primary" id="inCsvBtn">絞込CSV出力</button>
    </div>

    <div class="kpi-grid" id="inKpis"></div>

    <div class="card">
      <div class="card-head">
        <h2>港湾内 Cs合計 時系列推移</h2>
        <div class="ctrl-group">
          <button class="btn" onclick="saveCanvasPng('inChart','port_in_cs.png')">PNG保存</button>
          <button class="btn primary" id="inChartCsvBtn">CSV</button>
        </div>
      </div>
      <div class="chart-wrap tall"><canvas id="inChart" class="chart-cv"></canvas></div>
      <div class="legend">
        <span class="legend-item"><span class="swatch circle" style="background:var(--in-color)"></span>検出値（100 Bq/kg未満）</span>
        <span class="legend-item"><span class="swatch circle" style="background:#7f1d1d"></span>100 Bq/kg以上（基準値超過）</span>
        <span class="legend-item"><span class="swatch circle" style="background:#94a3b8"></span>ND（不検出）</span>
        <span class="legend-item"><span class="swatch dashed"></span>食品基準値 100 Bq/kg</span>
      </div>
      <p class="src-line">出典: <a href="https://www.tepco.co.jp/decommission/data/analysis/index-j.html" target="_blank" rel="noopener">東京電力「魚介類の核種分析結果＜福島第一原子力発電所港湾内＞」公表PDF</a>（2012年〜最新）</p>
    </div>

    <div class="split-2">
      <div class="card">
        <div class="card-head"><h2>魚種別サマリー（行クリックで絞り込み）</h2></div>
        <div class="tbl-wrap"><table id="inSpTable"></table></div>
        <p class="src-line">出典: 東京電力「魚介類の核種分析結果（港湾内）」公表PDF</p>
      </div>
      <div class="card">
        <div class="card-head"><h2>採取場所別サマリー（行クリックで絞り込み）</h2></div>
        <div class="tbl-wrap"><table id="inPlTable"></table></div>
        <p class="src-line">出典: 東京電力「魚介類の核種分析結果（港湾内）」公表PDF</p>
      </div>
    </div>

    <div class="card">
      <div class="card-head"><h2>データ一覧（新しい順 / ヘッダクリックで並替）</h2></div>
      <div class="tbl-wrap"><table id="inDataTable"></table></div>
      <div class="pager" id="inPager"></div>
      <p class="src-line">出典: 東京電力「魚介類の核種分析結果（港湾内）」公表PDF（2014/10/31ニベ誤記補正済み）</p>
    </div>
  </section>

  <!-- TAB 3: PORT OUT -->
  <section id="tab-port_out" class="panel">
    <div class="controls" id="outControls">
      <div class="ctrl-group"><label>年</label><select id="outYearFrom"></select>〜<select id="outYearTo"></select></div>
      <div class="ctrl-group"><label>魚種</label><select id="outSpecies"></select></div>
      <div class="ctrl-group"><label>場所</label><select id="outPlace"></select></div>
      <div class="ctrl-group"><label>検索</label><input type="text" id="outSearch" placeholder="魚種・T-S1・分析機関" style="width:160px"></div>
      <div class="ctrl-group">
        <label><input type="checkbox" id="outOnlyDetected"> 検出値のみ表示</label>
      </div>
      <button class="btn active-toggle" id="outScaleBtn" data-log="1">対数軸 (Log)</button>
      <button class="btn" id="outResetBtn">条件リセット</button>
      <button class="btn primary" id="outCsvBtn">絞込CSV出力</button>
    </div>

    <div class="kpi-grid" id="outKpis"></div>

    <div class="card">
      <div class="card-head">
        <h2>港湾外（20km圏内）Cs合計 時系列推移</h2>
        <div class="ctrl-group">
          <button class="btn" onclick="saveCanvasPng('outChart','port_out_cs.png')">PNG保存</button>
          <button class="btn primary" id="outChartCsvBtn">CSV</button>
        </div>
      </div>
      <div class="chart-wrap tall"><canvas id="outChart" class="chart-cv"></canvas></div>
      <div class="legend">
        <span class="legend-item"><span class="swatch circle" style="background:var(--out-color)"></span>検出値（100 Bq/kg未満）</span>
        <span class="legend-item"><span class="swatch circle" style="background:#b91c1c"></span>100 Bq/kg以上（基準値超過）</span>
        <span class="legend-item"><span class="swatch circle" style="background:#94a3b8"></span>ND（不検出）</span>
        <span class="legend-item"><span class="swatch dashed"></span>食品基準値 100 Bq/kg</span>
      </div>
      <p class="src-line">出典: <a href="https://www.tepco.co.jp/decommission/data/analysis/index-j.html" target="_blank" rel="noopener">東京電力「魚介類の核種分析結果＜福島第一原子力発電所20km圏内海域＞」公表PDF</a>（2012年〜最新）</p>
    </div>

    <div class="split-2">
      <div class="card">
        <div class="card-head"><h2>魚種別サマリー（行クリックで絞り込み）</h2></div>
        <div class="tbl-wrap"><table id="outSpTable"></table></div>
        <p class="src-line">出典: 東京電力「魚介類の核種分析結果（20km圏内海域）」公表PDF</p>
      </div>
      <div class="card">
        <div class="card-head"><h2>採取地点別サマリー（行クリックで絞り込み）</h2></div>
        <div class="tbl-wrap"><table id="outPlTable"></table></div>
        <p class="src-line">出典: 東京電力「魚介類の核種分析結果（20km圏内海域）」公表PDF</p>
      </div>
    </div>

    <div class="card">
      <div class="card-head"><h2>データ一覧（新しい順 / ヘッダクリックで並替）</h2></div>
      <div class="tbl-wrap"><table id="outDataTable"></table></div>
      <div class="pager" id="outPager"></div>
      <p class="src-line">出典: 東京電力「魚介類の核種分析結果（20km圏内海域）」公表PDF</p>
    </div>
  </section>

  <!-- TAB 4: SEAWEED -->
  <section id="tab-seaweed" class="panel">
    <div class="controls">
      <div class="ctrl-group"><label>採取地点</label><select id="swPlace"></select></div>
      <div class="ctrl-group"><label>種類</label><select id="swSpecies"></select></div>
      <button class="btn" id="swResetBtn">条件リセット</button>
      <button class="btn primary" id="swCsvBtn">CSV出力</button>
    </div>

    <div class="split-2">
      <div class="card">
        <div class="card-head">
          <h2>海藻類 Cs合計 推移（Bq/kg生）</h2>
          <div class="ctrl-group">
            <button class="btn" onclick="saveCanvasPng('swCsChart','seaweed_cs.png')">PNG保存</button>
            <button class="btn primary" id="swCsCsvBtn">CSV</button>
          </div>
        </div>
        <div class="chart-wrap"><canvas id="swCsChart" class="chart-cv"></canvas></div>
        <div class="legend" id="swCsLegend"></div>
        <p class="src-line">出典: <a href="https://www.tepco.co.jp/decommission/data/analysis/index-j.html" target="_blank" rel="noopener">東京電力「海藻類の核種分析結果」公表PDF</a></p>
      </div>
      <div class="card">
        <div class="card-head">
          <h2>海藻類 H-3 組織自由水型 推移（Bq/L）</h2>
          <div class="ctrl-group">
            <button class="btn" onclick="saveCanvasPng('swH3Chart','seaweed_h3.png')">PNG保存</button>
            <button class="btn primary" id="swH3CsvBtn">CSV</button>
          </div>
        </div>
        <div class="chart-wrap"><canvas id="swH3Chart" class="chart-cv"></canvas></div>
        <div class="legend">
          <span class="legend-item"><span class="swatch circle" style="background:#0284c7"></span>検出値（●）</span>
          <span class="legend-item"><span class="swatch circle" style="background:#fff;border:2px solid #94a3b8"></span>検出限界未満 ＜値（○）</span>
          <span class="legend-item"><span class="swatch dashed" style="border-top-color:#0284c7"></span>ALPS処理水放出開始 (2023/8/24)</span>
        </div>
        <p class="src-line">出典: <a href="https://www.tepco.co.jp/decommission/data/analysis/index-j.html" target="_blank" rel="noopener">東京電力「海藻類の核種分析結果（トリチウム 組織自由水型）」公表PDF</a></p>
      </div>
    </div>

    <div class="card">
      <div class="card-head"><h2>海藻類 全データ一覧（H-3 / I-129 / Cs）</h2></div>
      <div class="tbl-wrap"><table id="swTable"></table></div>
      <p class="src-line">出典: 東京電力「海藻類の核種分析結果」公表PDF</p>
    </div>
  </section>

  <!-- TAB 5: H-3 & Sr-90 -->
  <section id="tab-h3_sr" class="panel">
    <div class="card">
      <div class="card-head">
        <h2>H-3（組織自由水型）1Fからの距離帯別・ALPS処理水放出前後 比較（Bq/L）</h2>
        <div class="ctrl-group">
          <label><input type="checkbox" class="h3z-chk" value="z0" checked> ごく近傍(海藻 T-K)</label>
          <label><input type="checkbox" class="h3z-chk" value="z1" checked> 近傍沿岸(2〜4km)</label>
          <label><input type="checkbox" class="h3z-chk" value="z2" checked> やや遠方沿岸</label>
          <label><input type="checkbox" class="h3z-chk" value="z3" checked> 遠方沖合(10〜18km)</label>
          <button class="btn" id="h3DistScaleBtn" data-log="0">線形軸</button>
          <button class="btn" onclick="saveCanvasPng('h3DistChart','h3_by_distance.png')">PNG保存</button>
          <button class="btn primary" id="h3DistCsvBtn">距離別比較CSV</button>
        </div>
      </div>
      <div class="kpi-grid" id="h3ImpactKpis" style="margin-bottom:12px"></div>
      <div class="chart-wrap"><canvas id="h3DistChart" class="chart-cv"></canvas></div>
      <div class="legend">
        <span class="legend-item"><span class="swatch circle" style="background:#d9483b"></span>ごく近傍・海藻（1F港湾外 T-K2/T-K3）</span>
        <span class="legend-item"><span class="swatch circle" style="background:#ea580c"></span>近傍沿岸・魚（2〜4km: T-S4/S3/S8/S7）</span>
        <span class="legend-item"><span class="swatch circle" style="background:#16a34a"></span>やや遠方沿岸・魚（T-S5/S2/S1）</span>
        <span class="legend-item"><span class="swatch circle" style="background:#2563eb"></span>遠方沖合・魚（10〜18km: T-B3/B4/B1/B2）</span>
        <span class="legend-item"><span class="swatch circle" style="background:#fff;border:2px solid #94a3b8"></span>検出限界未満（○）</span>
        <span class="legend-item"><span class="swatch dashed" style="border-top-color:#0284c7"></span>ALPS処理水放出開始 (2023/8/24)</span>
      </div>
      <p class="note-line">※ 下表の行をクリックすると、下の「魚介類 vs 参考海水」詳細グラフをその地点に絞り込めます。検出件数の増加には2022年の監視地点拡大（1地点→11地点）が含まれるため、各地点ごとの「放出前 vs 放出後」の中央値・最大値で比較できます。</p>
      <div class="tbl-wrap" style="margin-top:12px;max-height:420px"><table id="h3DistTable"></table></div>
      <p class="src-line">出典: <a href="https://www.tepco.co.jp/decommission/data/analysis/index-j.html" target="_blank" rel="noopener">東京電力「魚介類・海藻類のトリチウム（組織自由水型）分析結果」公表PDF</a></p>
    </div>

    <div class="card">
      <div class="card-head">
        <h2>魚介類 トリチウム（H-3 組織自由水型）vs 参考海水 H-3 詳細推移（Bq/L）</h2>
        <div class="ctrl-group">
          <label>採取地点</label><select id="h3Place"></select>
          <button class="btn" id="h3ScaleBtn" data-log="0">線形軸</button>
          <button class="btn" onclick="saveCanvasPng('h3Chart','fish_h3.png')">PNG保存</button>
          <button class="btn primary" id="h3CsvBtn">H-3 CSV出力</button>
        </div>
      </div>
      <div class="chart-wrap"><canvas id="h3Chart" class="chart-cv"></canvas></div>
      <div class="legend">
        <span class="legend-item"><span class="swatch circle" style="background:var(--h3-color)"></span>魚介類 H-3 組織自由水型（検出値 ● / ＜限界値 ○）</span>
        <span class="legend-item"><span class="swatch circle" style="background:var(--sea-color)"></span>参考海水 H-3（検出値 ● / ＜限界値 ○）</span>
        <span class="legend-item"><span class="swatch dashed" style="border-top-color:#0284c7"></span>ALPS処理水放出開始 (2023/8/24)</span>
      </div>
      <p class="note-line">※ WHO飲料水水質ガイドライン指標：10,000 Bq/L（1.0E+04）。魚介類の組織自由水型H-3は周辺の海水H-3と同程度で推移しているか比較できます。</p>
      <div class="tbl-wrap" style="margin-top:12px;max-height:320px"><table id="h3Table"></table></div>
      <p class="src-line">出典: <a href="https://www.tepco.co.jp/decommission/data/analysis/index-j.html" target="_blank" rel="noopener">東京電力「魚介類のトリチウム分析結果（参考海水併記）」公表PDF</a></p>
    </div>

    <div class="card">
      <div class="card-head">
        <h2>魚介類 ストロンチウム90（Sr-90）推移（Bq/kg生）</h2>
        <div class="ctrl-group">
          <label>採取地点</label><select id="srPlace"></select>
          <label>魚種</label><select id="srSpecies"></select>
          <button class="btn active-toggle" id="srScaleBtn" data-log="1">対数軸 (Log)</button>
          <button class="btn" onclick="saveCanvasPng('srChart','fish_sr90.png')">PNG保存</button>
          <button class="btn primary" id="srCsvBtn">Sr-90 CSV出力</button>
        </div>
      </div>
      <div class="chart-wrap"><canvas id="srChart" class="chart-cv"></canvas></div>
      <div class="legend">
        <span class="legend-item"><span class="swatch circle" style="background:var(--sr-color)"></span>Sr-90 検出値（●）</span>
        <span class="legend-item"><span class="swatch circle" style="background:#fff;border:2px solid #94a3b8"></span>検出限界未満 ＜/ND値（○）</span>
      </div>
      <div class="tbl-wrap" style="margin-top:12px;max-height:320px"><table id="srTable"></table></div>
      <p class="src-line">出典: <a href="https://www.tepco.co.jp/decommission/data/analysis/index-j.html" target="_blank" rel="noopener">東京電力「魚介類のストロンチウム90分析結果」公表PDF</a></p>
    </div>
  </section>
</main>

<div class="tooltip" id="tooltip"></div>

<script>
const DATA = __PAYLOAD_JSON__;
const ALPS_TS = Date.parse("2023-08-24");

// ------------------------------------------------------------ Utility
const $ = id => document.getElementById(id);
const fmtNum = (v, d=1) => (v === null || v === undefined || Number.isNaN(v)) ? "-" : Number(v).toLocaleString("ja-JP", {maximumFractionDigits: d});
const fmtInt = v => (v === null || v === undefined) ? "-" : Math.round(v).toLocaleString("ja-JP");
const fmtPct = v => (v === null || v === undefined || Number.isNaN(v)) ? "-" : (v * 100).toFixed(1) + "%";
const esc = s => String(s ?? "").replace(/[&<>"']/g, m => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[m]));

function median(arr) {
  if (!arr.length) return null;
  const s = arr.slice().sort((a,b) => a - b);
  const mid = Math.floor(s.length / 2);
  return s.length % 2 ? s[mid] : (s[mid - 1] + s[mid]) / 2;
}

function downloadCsv(filename, headers, rows) {
  const escCsv = v => {
    const s = v === null || v === undefined ? "" : String(v);
    return /[",\n\r]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
  };
  const lines = [headers.map(escCsv).join(",")];
  for (const r of rows) lines.push(r.map(escCsv).join(","));
  const blob = new Blob(["\uFEFF" + lines.join("\r\n")], {type: "text/csv;charset=utf-8;"});
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

const CHART_FONT = "'BIZ UDPGothic', 'UD デジタル 教科書体 NK-R', 'Meiryo', 'Yu Gothic UI', sans-serif";

function saveCanvasPng(canvasId, filename) {
  const cv = $(canvasId);
  if (!cv) return;
  const rect = cv.getBoundingClientRect();
  const cw = Math.max(300, Math.round(rect.width || cv.width));
  const ch = Math.max(200, Math.round(rect.height || cv.height));
  const dpr = Math.max(1, Math.min(3, cv.width / cw || (window.devicePixelRatio || 1)));

  const card = cv.closest(".card");
  const titleEl = card ? card.querySelector(".card-head h2, .card-head h3") : null;
  const titleText = (cv.dataset.exportTitle || "").trim()
    || (titleEl ? titleEl.textContent.replace(/\s+/g, " ").trim() : "");
  const legEl = card ? card.querySelector(".legend") : null;
  const srcEl = card ? card.querySelector(".src-line") : null;
  const srcText = srcEl ? srcEl.textContent.replace(/\s+/g, " ").trim() : "";

  const legendItems = [];
  if (legEl) {
    legEl.querySelectorAll(".legend-item").forEach(el => {
      const ecs = getComputedStyle(el);
      if (ecs.display === "none" || ecs.visibility === "hidden") return;
      const label = el.textContent.replace(/\s+/g, " ").trim();
      if (!label) return;
      const sw = el.querySelector(".swatch");
      let style = {kind: "rect", fill: "#475569", stroke: "", swW: 14, swH: 14, bold: !!el.querySelector("b")};
      if (sw) {
        const scs = getComputedStyle(sw);
        const bg = scs.backgroundColor && scs.backgroundColor !== "rgba(0, 0, 0, 0)" && scs.backgroundColor !== "transparent" ? scs.backgroundColor : "";
        const btc = scs.borderTopColor || "";
        const btw = parseFloat(scs.borderTopWidth) || 0;
        const sh = parseFloat(scs.height) || 11;
        if (sw.classList.contains("dashed")) {
          style.kind = "dashed";
          style.stroke = btc || "#dc2626";
          style.swW = 22; style.swH = Math.max(2.5, btw || 2.5);
        } else if (sw.classList.contains("circle")) {
          style.kind = "circle";
          style.fill = bg || "#ffffff";
          style.stroke = btw > 0 ? btc : "";
          style.swW = 13; style.swH = 13;
        } else if (sh <= 5) {
          style.kind = "line";
          style.fill = bg || btc || "#475569";
          style.swW = 22; style.swH = Math.max(3, sh);
        } else {
          style.kind = "rect";
          style.fill = bg || "#475569";
          style.stroke = btw > 0 ? btc : "";
          style.swW = 14; style.swH = 14;
        }
      }
      legendItems.push({label, style});
    });
  }

  // 計測用コンテキスト（UDフォント・資料貼付時に約9〜10pt相当で見やすいサイズ）
  const mCv = document.createElement("canvas");
  const mCtx = mCv.getContext("2d");
  const fontFamily = CHART_FONT;
  const padX = 22, padTop = 18, padBot = 16;
  const outW = cw + padX * 2;
  const maxTextW = cw;

  const wrapChars = (ctx, text, maxW) => {
    if (!text) return [];
    const lines = [];
    let cur = "";
    for (const c of text) {
      if (cur && ctx.measureText(cur + c).width > maxW) {
        lines.push(cur);
        cur = c;
      } else {
        cur += c;
      }
    }
    if (cur) lines.push(cur);
    return lines;
  };

  // タイトル行の折り返し計測
  mCtx.font = `700 20px ${fontFamily}`;
  const titleLines = wrapChars(mCtx, titleText, maxTextW);
  const titleH = titleLines.length ? titleLines.length * 27 + 10 : 0;

  // 凡例の複数行折り返しレイアウト計算
  const legRows = [];
  if (legendItems.length) {
    let row = [], rx = 0;
    const itemGap = 20, swGap = 8;
    for (const it of legendItems) {
      mCtx.font = `${it.style.bold ? 700 : 500} 15px ${fontFamily}`;
      const tw = Math.ceil(mCtx.measureText(it.label).width);
      const iw = it.style.swW + swGap + tw;
      if (row.length && rx + iw > maxTextW) {
        legRows.push(row);
        row = []; rx = 0;
      }
      row.push({...it, x: rx, tw, iw});
      rx += iw + itemGap;
    }
    if (row.length) legRows.push(row);
  }
  const legLineH = 24;
  const legH = legRows.length ? legRows.length * legLineH + 14 : 0;

  // 出典行の折り返し計測
  mCtx.font = `400 13px ${fontFamily}`;
  const srcLines = wrapChars(mCtx, srcText, maxTextW);
  const srcH = srcLines.length ? srcLines.length * 19 + 8 : 0;

  const outH = padTop + titleH + ch + legH + srcH + padBot;
  const tmp = document.createElement("canvas");
  tmp.width = Math.round(outW * dpr);
  tmp.height = Math.round(outH * dpr);
  const ctx = tmp.getContext("2d");
  ctx.scale(dpr, dpr);

  // 白背景
  ctx.fillStyle = "#ffffff";
  ctx.fillRect(0, 0, outW, outH);

  let curY = padTop;
  // 1) タイトル描画
  if (titleLines.length) {
    ctx.fillStyle = "#0f172a";
    ctx.font = `700 20px ${fontFamily}`;
    ctx.textAlign = "left";
    ctx.textBaseline = "top";
    for (const ln of titleLines) {
      ctx.fillText(ln, padX, curY);
      curY += 27;
    }
    curY += 10;
  }

  // 2) 元グラフキャンバスを合成
  ctx.drawImage(cv, padX, curY, cw, ch);
  curY += ch;

  // 3) 凡例描画
  if (legRows.length) {
    curY += 10;
    ctx.textAlign = "left";
    ctx.textBaseline = "middle";
    for (const row of legRows) {
      const cy = curY + legLineH / 2;
      for (const it of row) {
        const sx = padX + it.x;
        const st = it.style;
        ctx.save();
        if (st.kind === "dashed") {
          ctx.strokeStyle = st.stroke;
          ctx.lineWidth = st.swH;
          ctx.setLineDash([5, 3]);
          ctx.beginPath();
          ctx.moveTo(sx, cy);
          ctx.lineTo(sx + st.swW, cy);
          ctx.stroke();
        } else if (st.kind === "line") {
          ctx.fillStyle = st.fill;
          ctx.fillRect(sx, cy - st.swH / 2, st.swW, st.swH);
        } else if (st.kind === "circle") {
          const r = st.swW / 2;
          ctx.beginPath();
          ctx.arc(sx + r, cy, r - (st.stroke ? 1 : 0), 0, Math.PI * 2);
          ctx.fillStyle = st.fill;
          ctx.fill();
          if (st.stroke) {
            ctx.strokeStyle = st.stroke;
            ctx.lineWidth = 1.8;
            ctx.stroke();
          }
        } else {
          ctx.fillStyle = st.fill;
          ctx.fillRect(sx, cy - st.swH / 2, st.swW, st.swH);
          if (st.stroke) {
            ctx.strokeStyle = st.stroke;
            ctx.lineWidth = 1.4;
            ctx.strokeRect(sx, cy - st.swH / 2, st.swW, st.swH);
          }
        }
        ctx.restore();
        ctx.fillStyle = "#1e293b";
        ctx.font = `${st.bold ? 700 : 500} 15px ${fontFamily}`;
        ctx.fillText(it.label, sx + st.swW + 8, cy);
      }
      curY += legLineH;
    }
    curY += 4;
  }

  // 4) 出典描画
  if (srcLines.length) {
    curY += 4;
    ctx.fillStyle = "#475569";
    ctx.font = `400 13px ${fontFamily}`;
    ctx.textAlign = "left";
    ctx.textBaseline = "top";
    for (const ln of srcLines) {
      ctx.fillText(ln, padX, curY);
      curY += 19;
    }
  }

  const a = document.createElement("a");
  a.href = tmp.toDataURL("image/png");
  a.download = filename;
  a.click();
}

// ------------------------------------------------------------ Interactive Canvas Chart Engine
const tooltipEl = $("tooltip");
const chartRegistry = new Map();

function setupCanvas(cv) {
  const rect = cv.getBoundingClientRect();
  const dpr = window.devicePixelRatio || 1;
  const w = Math.max(300, Math.round(rect.width));
  const h = Math.max(200, Math.round(rect.height));
  if (cv.width !== w * dpr || cv.height !== h * dpr) {
    cv.width = w * dpr;
    cv.height = h * dpr;
  }
  const ctx = cv.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, w, h);
  return {ctx, w, h};
}

function attachHover(cv, hitPoints) {
  chartRegistry.set(cv.id, hitPoints);
  if (cv.dataset.hoverBound) return;
  cv.dataset.hoverBound = "1";
  cv.addEventListener("mousemove", e => {
    const pts = chartRegistry.get(cv.id);
    if (!pts || !pts.length) { tooltipEl.style.display = "none"; return; }
    const rect = cv.getBoundingClientRect();
    const mx = e.clientX - rect.left;
    const my = e.clientY - rect.top;
    let best = null, bestD2 = 169; // 13px radius
    for (let i = 0; i < pts.length; i++) {
      const p = pts[i];
      const dx = p.px - mx, dy = p.py - my;
      const d2 = dx * dx + dy * dy;
      if (d2 < bestD2) { bestD2 = d2; best = p; }
    }
    if (best) {
      tooltipEl.textContent = best.tip;
      tooltipEl.style.display = "block";
      const tx = Math.min(window.innerWidth - 350, e.clientX + 14);
      const ty = Math.min(window.innerHeight - 120, e.clientY + 14);
      tooltipEl.style.left = Math.max(8, tx) + "px";
      tooltipEl.style.top = Math.max(8, ty) + "px";
    } else {
      tooltipEl.style.display = "none";
    }
  });
  cv.addEventListener("mouseleave", () => { tooltipEl.style.display = "none"; });
}

function niceLinearTicks(minV, maxV, count=6) {
  if (maxV <= minV) maxV = minV + 1;
  const span = maxV - minV;
  const rawStep = span / count;
  const mag = Math.pow(10, Math.floor(Math.log10(rawStep)));
  const norm = rawStep / mag;
  const step = (norm <= 1 ? 1 : norm <= 2 ? 2 : norm <= 5 ? 5 : 10) * mag;
  const lo = Math.floor(minV / step) * step;
  const hi = Math.ceil(maxV / step) * step;
  const ticks = [];
  for (let v = lo; v <= hi + step * 0.001; v += step) ticks.push(Number(v.toPrecision(10)));
  return {lo, hi, ticks};
}

function drawAxisGrid(ctx, pad, plotW, plotH, yMap, yTicks, yFmt, xTicks, xMap, xFmt) {
  ctx.strokeStyle = "#e5ebf3";
  ctx.lineWidth = 1;
  ctx.fillStyle = "#475569";
  ctx.font = `13.5px ${CHART_FONT}`;
  // Horizontal grid + Y labels
  ctx.textAlign = "right";
  ctx.textBaseline = "middle";
  for (const v of yTicks) {
    const py = yMap(v);
    if (py < pad.t - 2 || py > pad.t + plotH + 2) continue;
    ctx.beginPath();
    ctx.moveTo(pad.l, py);
    ctx.lineTo(pad.l + plotW, py);
    ctx.stroke();
    ctx.fillText(yFmt(v), pad.l - 7, py);
  }
  // Vertical grid + X labels
  ctx.textAlign = "center";
  ctx.textBaseline = "top";
  for (const x of xTicks) {
    const px = xMap(x);
    if (px < pad.l - 2 || px > pad.l + plotW + 2) continue;
    ctx.beginPath();
    ctx.moveTo(px, pad.t);
    ctx.lineTo(px, pad.t + plotH);
    ctx.stroke();
    ctx.fillText(xFmt(x), px, pad.t + plotH + 7);
  }
  // Border
  ctx.strokeStyle = "#cbd5e1";
  ctx.strokeRect(pad.l, pad.t, plotW, plotH);
}

function fmtAxisJp(v) {
  if (v === 0) return "0";
  const a = Math.abs(v);
  const sign = v < 0 ? "-" : "";
  const fmtTrim = n => {
    const r = Number(n.toPrecision(6));
    return Number.isInteger(r) ? r.toLocaleString("ja-JP") : String(r);
  };
  if (a >= 1e8) return sign + fmtTrim(a / 1e8) + "億";
  if (a >= 1e4) return sign + fmtTrim(a / 1e4) + "万";
  if (a >= 1000) return sign + a.toLocaleString("ja-JP");
  if (a >= 1) return sign + String(Number(a.toPrecision(6)));
  return sign + a.toPrecision(1);
}

function drawTimeScatter(canvasId, seriesList, opts={}) {
  const cv = $(canvasId);
  if (opts.title !== undefined) cv.dataset.exportTitle = opts.title || "";
  const {ctx, w, h} = setupCanvas(cv);

  const allPts = [];
  for (const s of seriesList) for (const p of s.points) allPts.push(p);
  if (!allPts.length) {
    ctx.fillStyle = "#64748b";
    ctx.font = `15px ${CHART_FONT}`;
    ctx.textAlign = "center";
    ctx.fillText("表示するデータがありません", w / 2, h / 2);
    attachHover(cv, []);
    return;
  }

  let minX = Infinity, maxX = -Infinity, minY = Infinity, minAllY = Infinity, maxY = -Infinity;
  for (const p of allPts) {
    if (p.x < minX) minX = p.x;
    if (p.x > maxX) maxX = p.x;
    if (p.y > 0 && p.y < minY) minY = p.y;
    if (p.y < minAllY) minAllY = p.y;
    if (p.y > maxY) maxY = p.y;
  }
  if (opts.refY && opts.refY > maxY) maxY = opts.refY;
  if (opts.minX !== undefined && Number.isFinite(opts.minX)) minX = Math.min(minX, opts.minX);
  if (opts.maxX !== undefined && Number.isFinite(opts.maxX)) maxX = Math.max(maxX, opts.maxX);
  if (minX === maxX) { minX -= 86400000 * 30; maxX += 86400000 * 30; }
  const xSpan = maxX - minX;
  minX -= xSpan * 0.02; maxX += xSpan * 0.02;

  const useLog = !!opts.log;
  let yTicks, loExp, hiExp, linNt;
  if (useLog) {
    const floorY = opts.logFloor || Math.pow(10, Math.floor(Math.log10(Math.max(1e-4, minY))));
    loExp = opts.logMin !== undefined ? Math.floor(Math.log10(opts.logMin)) : Math.floor(Math.log10(Math.min(floorY, Math.max(1e-4, minY))));
    hiExp = opts.logMax !== undefined ? Math.ceil(Math.log10(opts.logMax)) : Math.ceil(Math.log10(Math.max(1e-3, maxY * 1.15)));
    if (hiExp - loExp < 2) {
      // 範囲が1桁以内の場合は上下に余白を確保し、目盛りが2本だけになるのを防ぐ
      loExp = Math.min(loExp, hiExp - 2);
    }
    yTicks = [];
    for (let e = loExp; e <= hiExp; e++) {
      yTicks.push(Math.pow(10, e));
      if ((hiExp - loExp) <= 2 && e < hiExp) {
        yTicks.push(2 * Math.pow(10, e), 5 * Math.pow(10, e));
      }
    }
  } else {
    const loVal = minAllY < 0 ? minAllY * 1.08 : 0;
    const hiVal = maxY > 0 ? maxY * 1.12 : (minAllY < 0 ? 0 : 0.01);
    linNt = niceLinearTicks(loVal, Math.max(loVal + 0.01, hiVal), 6);
    yTicks = linNt.ticks;
  }
  const yFmt = opts.yFmt || fmtAxisJp;

  // Y軸ラベルの最大幅を実測して左余白を動的確保（数字切れを完全防止）
  ctx.font = `13.5px ${CHART_FONT}`;
  const maxYLabelW = yTicks.reduce((mx, v) => Math.max(mx, ctx.measureText(yFmt(v)).width), 28);
  const pad = {l: Math.max(opts.padL || 52, Math.ceil(maxYLabelW) + 14), r: 28, t: 22, b: 40};
  const plotW = w - pad.l - pad.r;
  const plotH = h - pad.t - pad.b;

  const yMap = useLog
    ? v => {
        const clamped = Math.max(Math.pow(10, loExp), v);
        const frac = (Math.log10(clamped) - loExp) / Math.max(1, hiExp - loExp);
        return pad.t + plotH - frac * plotH;
      }
    : v => pad.t + plotH - ((v - linNt.lo) / Math.max(1e-9, linNt.hi - linNt.lo)) * plotH;
  const xMap = x => pad.l + ((x - minX) / (maxX - minX)) * plotW;

  // Build X year ticks（プロット幅に応じて自動間引きし、年号の重なり・右端切れを防止）
  const y0 = new Date(minX).getFullYear();
  const y1 = new Date(maxX).getFullYear();
  const xTicks = [];
  const spanYr = Math.max(1, y1 - y0);
  const maxLabels = Math.max(3, Math.floor(plotW / 68));
  const stepYr = Math.max(1, Math.ceil(spanYr / maxLabels));
  const startYr = stepYr > 1 ? Math.ceil(y0 / stepYr) * stepYr : y0;
  for (let yr = startYr; yr <= y1 + 1; yr += stepYr) {
    const ts = Date.UTC(yr, 0, 1);
    if (ts >= minX && ts <= maxX) xTicks.push(ts);
  }
  if (xTicks.length < 3) {
    xTicks.length = 0;
    for (let i = 0; i <= 4; i++) xTicks.push(minX + (maxX - minX) * i / 4);
  }
  const xFmt = ts => {
    const d = new Date(ts);
    return (y1 - y0) >= 2 ? `${d.getFullYear()}年` : `${d.getFullYear()}/${d.getMonth()+1}`;
  };

  drawAxisGrid(ctx, pad, plotW, plotH, yMap, yTicks, yFmt, xTicks, xMap, xFmt);

  // 負の値を含む線形グラフでは Y=0 に見やすい基準線を引く
  if (!useLog && linNt && linNt.lo < 0 && linNt.hi > 0) {
    const zy = yMap(0);
    ctx.save();
    ctx.strokeStyle = "#64748b";
    ctx.lineWidth = 1.2;
    ctx.beginPath();
    ctx.moveTo(pad.l, zy);
    ctx.lineTo(pad.l + plotW, zy);
    ctx.stroke();
    ctx.restore();
  }

  // ALPS vertical reference line (2023-08-24) — H-3グラフのみ明示指定で表示
  if (opts.showAlps === true && ALPS_TS >= minX && ALPS_TS <= maxX) {
    const ax = xMap(ALPS_TS);
    ctx.save();
    ctx.strokeStyle = "#0284c7";
    ctx.lineWidth = 1.4;
    ctx.setLineDash([5, 4]);
    ctx.beginPath();
    ctx.moveTo(ax, pad.t);
    ctx.lineTo(ax, pad.t + plotH);
    ctx.stroke();
    ctx.fillStyle = "#0284c7";
    ctx.font = `700 12.5px ${CHART_FONT}`;
    ctx.textAlign = "left";
    ctx.textBaseline = "top";
    ctx.fillText("ALPS放出開始", Math.min(ax + 5, pad.l + plotW - 96), pad.t + 6);
    ctx.restore();
  }

  // Optional custom vertical milestone lines (e.g. 海側遮水壁閉合 2015-10-26)
  if (Array.isArray(opts.vLines)) {
    for (const vl of opts.vLines) {
      if (vl.x < minX || vl.x > maxX) continue;
      const vx = xMap(vl.x);
      ctx.save();
      ctx.strokeStyle = vl.color || "#64748b";
      ctx.lineWidth = vl.width || 1.3;
      ctx.setLineDash(vl.dash || [4, 4]);
      ctx.beginPath();
      ctx.moveTo(vx, pad.t);
      ctx.lineTo(vx, pad.t + plotH);
      ctx.stroke();
      if (vl.label) {
        ctx.fillStyle = vl.color || "#475569";
        ctx.font = `700 12px ${CHART_FONT}`;
        ctx.textAlign = "left";
        ctx.textBaseline = "top";
        ctx.fillText(vl.label, Math.min(vx + 5, pad.l + plotW - 110), pad.t + (vl.topOffset || 6));
      }
      ctx.restore();
    }
  }

  // Reference horizontal line(s) (e.g., 100 Bq/kg, 告示濃度限度, WHO, ALPS停止基準)
  const refList = Array.isArray(opts.refLines) ? opts.refLines.slice() : [];
  if (opts.refY) refList.push({y: opts.refY, label: opts.refLabel || `基準値 ${opts.refY}`, color: "#dc2626"});
  for (const rl of refList) {
    const ry = yMap(rl.y);
    if (ry >= pad.t && ry <= pad.t + plotH) {
      ctx.save();
      ctx.strokeStyle = rl.color || "#dc2626";
      ctx.lineWidth = rl.width || 1.4;
      ctx.setLineDash(rl.dash || [6, 4]);
      ctx.beginPath();
      ctx.moveTo(pad.l, ry);
      ctx.lineTo(pad.l + plotW, ry);
      ctx.stroke();
      ctx.fillStyle = rl.color || "#dc2626";
      ctx.font = `700 13.5px ${CHART_FONT}`;
      ctx.textAlign = "right";
      ctx.textBaseline = "bottom";
      ctx.fillText(rl.label || `基準値 ${rl.y}`, pad.l + plotW - 6, Math.max(pad.t + 18, ry - 5));
      ctx.restore();
    }
  }

  // Optional shaded uncertainty bands between lower and upper bounds
  if (Array.isArray(opts.bands)) {
    for (const b of opts.bands) {
      const pairs = b.pairs || [];
      if (pairs.length < 2) continue;
      const gapMs = (b.maxGapDays || 70) * 86400000;
      const segs = [];
      let cur = [];
      for (const p of pairs) {
        if (cur.length && (p.x - cur[cur.length - 1].x) > gapMs) {
          if (cur.length >= 2) segs.push(cur);
          cur = [];
        }
        cur.push(p);
      }
      if (cur.length >= 2) segs.push(cur);
      ctx.save();
      ctx.fillStyle = b.fill || "rgba(37,99,235,0.12)";
      for (const seg of segs) {
        ctx.beginPath();
        seg.forEach((p, idx) => {
          const px = xMap(p.x), py = yMap(p.hi);
          if (idx === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
        });
        for (let i = seg.length - 1; i >= 0; i--) {
          const p = seg[i];
          ctx.lineTo(xMap(p.x), yMap(p.lo));
        }
        ctx.closePath();
        ctx.fill();
      }
      ctx.restore();
    }
  }

  // Plot series (connect line if requested, then points)
  const hitPoints = [];
  for (const s of seriesList) {
    if (s.connect && s.points.length > 1) {
      ctx.save();
      ctx.strokeStyle = s.color;
      ctx.lineWidth = s.width || 1.8;
      if (s.dashed) ctx.setLineDash([5, 4]);
      ctx.globalAlpha = s.dashed ? 0.78 : 0.8;
      ctx.beginPath();
      let started = false;
      let prevX = null;
      const gapMs = s.maxGapDays ? s.maxGapDays * 86400000 : 0;
      for (const p of s.points) {
        if (p.hollow && !s.dashed) { started = false; prevX = null; continue; }
        const px = xMap(p.x), py = yMap(p.y);
        if (!started || (gapMs && prevX !== null && (p.x - prevX) > gapMs)) {
          ctx.moveTo(px, py);
          started = true;
        } else {
          ctx.lineTo(px, py);
        }
        prevX = p.x;
      }
      ctx.stroke();
      ctx.restore();
    }
    const r = s.radius || (allPts.length > 4000 ? 2.4 : allPts.length > 1000 ? 3.0 : 4.2);
    for (const p of s.points) {
      const px = xMap(p.x), py = yMap(p.y);
      ctx.beginPath();
      ctx.arc(px, py, p.r || r, 0, Math.PI * 2);
      if (p.hollow) {
        ctx.fillStyle = "#ffffff";
        ctx.fill();
        ctx.strokeStyle = p.color || s.color;
        ctx.lineWidth = 1.5;
        ctx.stroke();
      } else {
        ctx.fillStyle = p.color || s.color;
        ctx.globalAlpha = s.alpha ?? (allPts.length > 4000 ? 0.65 : 0.85);
        ctx.fill();
        ctx.globalAlpha = 1;
      }
      hitPoints.push({px, py, tip: p.tip});
    }
  }
  // Optional callout annotations (e.g. RO H-3 event peaks)
  if (Array.isArray(opts.annotations)) {
    for (const an of opts.annotations) {
      if (an.x < minX || an.x > maxX) continue;
      const ax = xMap(an.x), ay = yMap(an.y);
      const tx = Math.max(pad.l + 48, Math.min(pad.l + plotW - 60, ax + (an.dx || 0)));
      const ty = Math.max(pad.t + 16, Math.min(pad.t + plotH - 18, ay + (an.dy || 34)));
      const col = an.color || "#dc2626";
      ctx.save();
      // Arrow line pointing toward the peak
      ctx.strokeStyle = col;
      ctx.lineWidth = 1.6;
      ctx.beginPath();
      const sy = ty > ay ? ty - 12 : ty + 12;
      const ey = ty > ay ? ay + 9 : ay - 9;
      ctx.moveTo(ax, sy);
      ctx.lineTo(ax, ey);
      ctx.stroke();
      // Arrowhead
      const dir = ty > ay ? 1 : -1;
      ctx.fillStyle = col;
      ctx.beginPath();
      ctx.moveTo(ax, ey);
      ctx.lineTo(ax - 4.5, ey + dir * 7);
      ctx.lineTo(ax + 4.5, ey + dir * 7);
      ctx.closePath();
      ctx.fill();
      // Multi-line label box
      const lines = String(an.label || "").split("\n");
      ctx.font = `700 12.5px ${CHART_FONT}`;
      const mw = Math.max(...lines.map(l => ctx.measureText(l).width));
      const bh = lines.length * 16 + 8;
      const bx = Math.max(pad.l + 4, Math.min(pad.l + plotW - mw - 14, tx - mw / 2 - 6));
      const by = ty > ay ? ty - 10 : ty - bh + 10;
      ctx.fillStyle = "rgba(255,255,255,0.92)";
      ctx.strokeStyle = "rgba(220,38,38,0.45)";
      ctx.lineWidth = 1;
      ctx.fillRect(bx, by, mw + 12, bh);
      ctx.strokeRect(bx, by, mw + 12, bh);
      ctx.fillStyle = "#1e293b";
      ctx.textAlign = "left";
      ctx.textBaseline = "top";
      lines.forEach((ln, idx) => ctx.fillText(ln, bx + 6, by + 4 + idx * 16));
      ctx.restore();
    }
  }
  attachHover(cv, hitPoints);
}

function drawYearlyCompare(canvasId, years, seriesList, opts={}) {
  const cv = $(canvasId);
  if (opts.title !== undefined) cv.dataset.exportTitle = opts.title || "";
  const {ctx, w, h} = setupCanvas(cv);

  let minY = Infinity, maxY = -Infinity;
  for (const s of seriesList) {
    for (const v of s.values) {
      if (v !== null && v !== undefined) {
        if (v > 0 && v < minY) minY = v;
        if (v > maxY) maxY = v;
      }
    }
  }
  if (!Number.isFinite(maxY)) maxY = 1;
  const useLog = !!opts.log && minY < Infinity;
  let yTicks, loExp, hiExp, linNt;
  if (useLog) {
    loExp = Math.floor(Math.log10(Math.max(0.1, minY)));
    hiExp = Math.ceil(Math.log10(Math.max(1, maxY * 1.2)));
    yTicks = [];
    for (let e = loExp; e <= hiExp; e++) yTicks.push(Math.pow(10, e));
  } else {
    linNt = niceLinearTicks(0, maxY * 1.12, 6);
    yTicks = linNt.ticks;
  }
  const yFmt = opts.yFmt || fmtAxisJp;
  ctx.font = `13.5px ${CHART_FONT}`;
  const maxYLabelW = yTicks.reduce((mx, v) => Math.max(mx, ctx.measureText(yFmt(v)).width), 28);
  const pad = {l: Math.max(52, Math.ceil(maxYLabelW) + 14), r: 28, t: 22, b: 40};
  const plotW = w - pad.l - pad.r;
  const plotH = h - pad.t - pad.b;

  const yMap = useLog
    ? v => {
        const cl = Math.max(Math.pow(10, loExp), v);
        return pad.t + plotH - ((Math.log10(cl) - loExp) / Math.max(1, hiExp - loExp)) * plotH;
      }
    : v => pad.t + plotH - ((v - linNt.lo) / Math.max(1e-9, linNt.hi - linNt.lo)) * plotH;

  const xMap = idx => pad.l + ((idx + 0.5) / years.length) * plotW;
  const stepX = Math.max(1, Math.ceil((years.length * 52) / Math.max(100, plotW)));
  const xTicks = years.map((_, i) => i).filter(i => i % stepX === 0);
  const xLbl = i => /^\d{4}$/.test(String(years[i])) ? years[i] + "年" : String(years[i]);
  drawAxisGrid(ctx, pad, plotW, plotH, yMap, yTicks, yFmt, xTicks, xMap, xLbl);

  const hitPoints = [];
  if (opts.bar) {
    const grpW = (plotW / years.length) * 0.72;
    const bw = grpW / seriesList.length;
    seriesList.forEach((s, si) => {
      ctx.fillStyle = s.color;
      s.values.forEach((v, i) => {
        if (v === null || v === undefined) return;
        const x = xMap(i) - grpW / 2 + si * bw + 1;
        const py = yMap(v);
        const bh = Math.max(1, pad.t + plotH - py);
        ctx.fillRect(x, py, Math.max(2, bw - 2), bh);
        hitPoints.push({px: x + bw / 2, py, tip: `${years[i]}年 ${s.name}\n${opts.tipFmt(v)}`});
      });
    });
  } else {
    seriesList.forEach(s => {
      ctx.save();
      ctx.strokeStyle = s.color;
      ctx.lineWidth = s.dashed ? 1.8 : 2.4;
      if (s.dashed) ctx.setLineDash([5, 4]);
      ctx.beginPath();
      let started = false;
      s.values.forEach((v, i) => {
        if (v === null || v === undefined || (useLog && v <= 0)) { started = false; return; }
        const px = xMap(i), py = yMap(v);
        if (!started) { ctx.moveTo(px, py); started = true; } else { ctx.lineTo(px, py); }
      });
      ctx.stroke();
      ctx.restore();
      s.values.forEach((v, i) => {
        if (v === null || v === undefined) return;
        const valPlot = (useLog && v <= 0) ? Math.pow(10, Math.floor(Math.log10(Math.max(0.1, minY)))) : v;
        const px = xMap(i), py = yMap(valPlot);
        ctx.beginPath();
        ctx.arc(px, py, s.dashed ? 3.2 : 4.2, 0, Math.PI * 2);
        ctx.fillStyle = (s.dashed || (useLog && v <= 0)) ? "#fff" : s.color;
        ctx.fill();
        ctx.strokeStyle = s.color;
        ctx.lineWidth = 1.6;
        ctx.stroke();
        hitPoints.push({px, py, tip: `${years[i]}年 ${s.name}\n${opts.tipFmt(v)}`});
      });
    });
  }
  attachHover(cv, hitPoints);
}

// ------------------------------------------------------------ Data Preparation
function unpackCs(pack) {
  return pack.rows.map(r => ({
    d: r[0], ts: Date.parse(r[0]), yr: +r[0].slice(0, 4),
    sp: pack.species[r[1]], no: r[2], pl: pack.places[r[3]],
    c134: r[4], c137: r[5], ctot: r[6], nd0: r[7], ub: r[8],
    detected: typeof r[6] === "number",
    lab: pack.labs[r[9]], pdf: pack.pdfs[r[10]],
  }));
}

const IN_ROWS = unpackCs(DATA.port_in);
const OUT_ROWS = unpackCs(DATA.port_out);
const SW_ROWS = DATA.seaweed.map(r => ({...r, ts: Date.parse(r.d), yr: +r.d.slice(0, 4)}));
const H3_ROWS = DATA.fish_h3.map(r => ({...r, ts: Date.parse(r.d), yr: +r.d.slice(0, 4), swts: r.swd ? Date.parse(r.swd) : null}));
const SR_ROWS = DATA.fish_sr.map(r => ({...r, ts: Date.parse(r.d), yr: +r.d.slice(0, 4)}));

function statsByYear(rows) {
  const m = new Map();
  for (const r of rows) {
    if (!m.has(r.yr)) m.set(r.yr, []);
    m.get(r.yr).push(r);
  }
  const out = new Map();
  for (const [yr, arr] of m) {
    const n = arr.length;
    const lo = arr.map(x => x.nd0);
    const hi = arr.map(x => x.ub);
    const over100 = lo.filter(v => v >= 100).length;
    out.set(yr, {
      count: n, max: Math.max(...lo), min: Math.min(...lo),
      mean: lo.reduce((a,b) => a + b, 0) / n,
      meanHi: hi.reduce((a,b) => a + b, 0) / n,
      median: median(lo),
      medianHi: median(hi),
      over100, rate100: over100 / n,
    });
  }
  return out;
}

const IN_YEARLY = statsByYear(IN_ROWS);
const OUT_YEARLY = statsByYear(OUT_ROWS);
const ALL_YEARS = Array.from(new Set([...IN_YEARLY.keys(), ...OUT_YEARLY.keys()])).sort((a,b) => a - b);

// ------------------------------------------------------------ Header & Overview
$("headMeta").textContent =
  `更新日時: ${DATA.generated_at} ｜ 港湾内 ${fmtInt(IN_ROWS.length)}件・港湾外 ${fmtInt(OUT_ROWS.length)}件・海藻類 ${fmtInt(SW_ROWS.length)}件・H-3 ${fmtInt(H3_ROWS.length)}件・Sr-90 ${fmtInt(SR_ROWS.length)}件`;

function renderOverview() {
  const latestYr = ALL_YEARS[ALL_YEARS.length - 1];
  const inLat = IN_YEARLY.get(latestYr);
  const outLat = OUT_YEARLY.get(latestYr);
  const inMaxD = IN_ROWS.length ? IN_ROWS[IN_ROWS.length - 1].d : "-";
  const outMaxD = OUT_ROWS.length ? OUT_ROWS[OUT_ROWS.length - 1].d : "-";
  const swMaxD = SW_ROWS.length ? SW_ROWS[SW_ROWS.length - 1].d : "-";
  const h3MaxD = H3_ROWS.length ? H3_ROWS[H3_ROWS.length - 1].d : "-";
  const srMaxD = SR_ROWS.length ? SR_ROWS[SR_ROWS.length - 1].d : "-";

  $("overviewKpis").innerHTML = `
    <div class="kpi in">
      <div class="kpi-label">港湾内 魚介類（Cs）</div>
      <div class="kpi-val">${fmtInt(IN_ROWS.length)} <span style="font-size:0.85rem;font-weight:500">件</span></div>
      <div class="kpi-sub">最新: ${inMaxD} ／ ${latestYr}年 最大 ${inLat ? fmtNum(inLat.max, 1) : "-"} Bq/kg（100Bq超過 ${inLat ? inLat.over100 : 0}件）</div>
    </div>
    <div class="kpi out">
      <div class="kpi-label">港湾外 20km圏内（Cs）</div>
      <div class="kpi-val">${fmtInt(OUT_ROWS.length)} <span style="font-size:0.85rem;font-weight:500">件</span></div>
      <div class="kpi-sub">最新: ${outMaxD} ／ ${latestYr}年 最大 ${outLat ? fmtNum(outLat.max, 1) : "-"} Bq/kg（100Bq超過 ${outLat ? outLat.over100 : 0}件）</div>
    </div>
    <div class="kpi sw">
      <div class="kpi-label">海藻類（H-3 / I-129 / Cs）</div>
      <div class="kpi-val">${fmtInt(SW_ROWS.length)} <span style="font-size:0.85rem;font-weight:500">件</span></div>
      <div class="kpi-sub">最新: ${swMaxD} ／ 地点: 港湾内(T-K1)・北側(T-K2)・南側(T-K3)</div>
    </div>
    <div class="kpi h3">
      <div class="kpi-label">魚介類 トリチウム (H-3)</div>
      <div class="kpi-val">${fmtInt(H3_ROWS.length)} <span style="font-size:0.85rem;font-weight:500">件</span></div>
      <div class="kpi-sub">最新: ${h3MaxD} ／ 参考海水H-3との比較対応</div>
    </div>
    <div class="kpi sr">
      <div class="kpi-label">魚介類 ストロンチウム (Sr-90)</div>
      <div class="kpi-val">${fmtInt(SR_ROWS.length)} <span style="font-size:0.85rem;font-weight:500">件</span></div>
      <div class="kpi-sub">最新: ${srMaxD} ／ 2012年〜全期間収録</div>
    </div>`;

  // Table (下限 ND=0 〜 上限 ND=検出限界値 の両建て表示)
  const rngFmt = (lo, hi) => Math.abs(hi - lo) < 0.05 ? fmtNum(lo, 1) : `${fmtNum(lo, 1)}〜${fmtNum(hi, 1)}`;
  const thead = `<thead><tr>
    <th>年</th>
    <th class="num">港湾内 件数</th><th class="num">港湾内 最大</th><th class="num">港湾内 平均(0〜DL)</th><th class="num">港湾内 中央(0〜DL)</th><th class="num">港湾内 100Bq以上</th>
    <th class="num">港湾外 件数</th><th class="num">港湾外 最大</th><th class="num">港湾外 平均(0〜DL)</th><th class="num">港湾外 中央(0〜DL)</th><th class="num">港湾外 100Bq以上</th>
  </tr></thead>`;
  const trs = ALL_YEARS.slice().reverse().map(yr => {
    const a = IN_YEARLY.get(yr), b = OUT_YEARLY.get(yr);
    return `<tr>
      <td><b>${yr}年</b></td>
      <td class="num">${a ? fmtInt(a.count) : "-"}</td>
      <td class="num">${a ? fmtNum(a.max, 1) : "-"}</td>
      <td class="num">${a ? rngFmt(a.mean, a.meanHi) : "-"}</td>
      <td class="num">${a ? rngFmt(a.median, a.medianHi) : "-"}</td>
      <td class="num">${a ? `${fmtInt(a.over100)} (${fmtPct(a.rate100)})` : "-"}</td>
      <td class="num">${b ? fmtInt(b.count) : "-"}</td>
      <td class="num">${b ? fmtNum(b.max, 1) : "-"}</td>
      <td class="num">${b ? rngFmt(b.mean, b.meanHi) : "-"}</td>
      <td class="num">${b ? rngFmt(b.median, b.medianHi) : "-"}</td>
      <td class="num">${b ? `${fmtInt(b.over100)} (${fmtPct(b.rate100)})` : "-"}</td>
    </tr>`;
  }).join("");
  $("ovTable").innerHTML = thead + "<tbody>" + trs + "</tbody>";

  drawOverviewChart();
}

function drawOverviewChart() {
  const metric = $("ovMetric").value;
  const ndMode = $("ovNdMode").value;
  const isBar = metric === "rate100" || metric === "count";
  const hasNd = metric === "mean" || metric === "median";
  $("ovScaleBtn").style.display = isBar ? "none" : "";
  $("ovNdMode").style.display = hasNd ? "" : "none";
  const useLog = !isBar && $("ovScaleBtn").dataset.log === "1";

  const getVal = (map, yr, prop) => {
    const st = map.get(yr);
    if (!st) return null;
    return prop === "rate100" ? st.rate100 * 100 : st[prop];
  };
  const hiProp = metric === "mean" ? "meanHi" : "medianHi";
  const series = [];
  if (hasNd && ndMode === "both") {
    series.push({name: "港湾内 下限(ND=0)", color: "#d9483b", values: ALL_YEARS.map(y => getVal(IN_YEARLY, y, metric))});
    series.push({name: "港湾内 上限(ND=DL)", color: "#d9483b", dashed: true, values: ALL_YEARS.map(y => getVal(IN_YEARLY, y, hiProp))});
    series.push({name: "港湾外 下限(ND=0)", color: "#1d6fd6", values: ALL_YEARS.map(y => getVal(OUT_YEARLY, y, metric))});
    series.push({name: "港湾外 上限(ND=DL)", color: "#1d6fd6", dashed: true, values: ALL_YEARS.map(y => getVal(OUT_YEARLY, y, hiProp))});
  } else {
    const p = (hasNd && ndMode === "hi") ? hiProp : metric;
    const tag = hasNd ? (ndMode === "hi" ? " 上限(ND=DL)" : " 下限(ND=0)") : "";
    series.push({name: "港湾内" + tag, color: "#d9483b", dashed: hasNd && ndMode === "hi", values: ALL_YEARS.map(y => getVal(IN_YEARLY, y, p))});
    series.push({name: "港湾外" + tag, color: "#1d6fd6", dashed: hasNd && ndMode === "hi", values: ALL_YEARS.map(y => getVal(OUT_YEARLY, y, p))});
  }
  const tipFmt = v => metric === "rate100" ? v.toFixed(1) + "%" : metric === "count" ? fmtInt(v) + " 件" : fmtNum(v, 2) + " Bq/kg";
  const yFmt = v => metric === "rate100" ? v.toFixed(0) + "%" : v >= 1000 ? v.toLocaleString("ja-JP") : String(v);
  const ovLbl = $("ovMetric").selectedOptions[0]?.textContent?.trim() || "";
  drawYearlyCompare("ovChart", ALL_YEARS, series, {log: useLog, bar: isBar, tipFmt, yFmt, title: `港湾内 vs 港湾外 魚介類 Cs合計 年別推移（${ovLbl}）`});
  $("ovLegend").innerHTML = hasNd && ndMode === "both" ? `
    <span class="legend-item"><span class="swatch" style="background:#d9483b"></span>港湾内 実線=下限(ND=0) / 破線=上限(ND=検出限界)</span>
    <span class="legend-item"><span class="swatch" style="background:#1d6fd6"></span>港湾外 実線=下限(ND=0) / 破線=上限(ND=検出限界)</span>` : `
    <span class="legend-item"><span class="swatch" style="background:#d9483b"></span>港湾内</span>
    <span class="legend-item"><span class="swatch" style="background:#1d6fd6"></span>港湾外（20km圏内）</span>`;
}

$("ovMetric").addEventListener("change", drawOverviewChart);
$("ovNdMode").addEventListener("change", drawOverviewChart);
$("ovScaleBtn").addEventListener("click", e => {
  const b = e.currentTarget;
  b.dataset.log = b.dataset.log === "1" ? "0" : "1";
  b.textContent = b.dataset.log === "1" ? "対数軸 (Log)" : "線形軸";
  b.classList.toggle("active-toggle", b.dataset.log === "1");
  drawOverviewChart();
});
$("ovCsvBtn").addEventListener("click", () => {
  const hdr = ["年","港湾内件数","港湾内最大","港湾内平均(ND=0)","港湾内平均(ND=DL)","港湾内中央(ND=0)","港湾内中央(ND=DL)","港湾内100Bq以上","港湾内超過率","港湾外件数","港湾外最大","港湾外平均(ND=0)","港湾外平均(ND=DL)","港湾外中央(ND=0)","港湾外中央(ND=DL)","港湾外100Bq以上","港湾外超過率"];
  const rows = ALL_YEARS.map(yr => {
    const a = IN_YEARLY.get(yr), b = OUT_YEARLY.get(yr);
    return [yr, a?.count??"", a?.max??"", a?+a.mean.toFixed(2):"", a?+a.meanHi.toFixed(2):"", a?.median??"", a?.medianHi??"", a?.over100??"", a?+(a.rate100*100).toFixed(2):"",
                b?.count??"", b?.max??"", b?+b.mean.toFixed(2):"", b?+b.meanHi.toFixed(2):"", b?.median??"", b?.medianHi??"", b?.over100??"", b?+(b.rate100*100).toFixed(2):""];
  });
  downloadCsv("fukushima_yearly_comparison.csv", hdr, rows);
});

// ------------------------------------------------------------ Generic Cs Explorer (Port In & Port Out)
function createCsExplorer(cfg) {
  const rows = cfg.rows;
  const years = Array.from(new Set(rows.map(r => r.yr))).sort((a,b) => a - b);
  const spCounts = new Map(), plCounts = new Map();
  for (const r of rows) {
    spCounts.set(r.sp, (spCounts.get(r.sp) || 0) + 1);
    plCounts.set(r.pl, (plCounts.get(r.pl) || 0) + 1);
  }
  const spList = [...spCounts.entries()].sort((a,b) => b[1] - a[1]);
  const plList = [...plCounts.entries()].sort((a,b) => b[1] - a[1]);

  const fillSel = (el, opts) => { el.innerHTML = opts.map(([v,t]) => `<option value="${esc(v)}">${esc(t)}</option>`).join(""); };
  fillSel($(cfg.yrFrom), years.map(y => [y, y + "年"]));
  fillSel($(cfg.yrTo), years.map(y => [y, y + "年"]));
  $(cfg.yrFrom).value = years[0];
  $(cfg.yrTo).value = years[years.length - 1];
  fillSel($(cfg.spSel), [["", `すべての魚種 (${spList.length}種)`], ...spList.map(([k,n]) => [k, `${k} (${n})`])]);
  fillSel($(cfg.plSel), [["", `すべての場所 (${plList.length}地点)`], ...plList.map(([k,n]) => [k, `${k} (${n})`])]);

  let sortKey = "d", sortDir = -1, page = 1;
  const pageSize = 50;
  let filtered = [];

  function filterRows() {
    const y1 = +$(cfg.yrFrom).value, y2 = +$(cfg.yrTo).value;
    const sp = $(cfg.spSel).value, pl = $(cfg.plSel).value;
    const q = $(cfg.search).value.trim().toLowerCase();
    const onlyDet = cfg.onlyDet ? $(cfg.onlyDet).checked : false;
    filtered = rows.filter(r => {
      if (r.yr < y1 || r.yr > y2) return false;
      if (sp && r.sp !== sp) return false;
      if (pl && r.pl !== pl) return false;
      if (onlyDet && !r.detected) return false;
      if (q && !(r.sp.toLowerCase().includes(q) || r.pl.toLowerCase().includes(q) || r.pdf.toLowerCase().includes(q) || r.lab.toLowerCase().includes(q))) return false;
      return true;
    });
    page = 1;
    renderAll();
  }

  function renderAll() {
    const n = filtered.length;
    const vals = filtered.map(r => r.nd0);
    const ubs = filtered.map(r => r.ub);
    const detCount = filtered.filter(r => r.detected).length;
    const over100 = filtered.filter(r => r.nd0 >= 100).length;
    const maxV = n ? Math.max(...vals) : null;
    const meanLo = n ? vals.reduce((a,b)=>a+b,0) / n : null;
    const meanHi = n ? ubs.reduce((a,b)=>a+b,0) / n : null;
    const medLo = median(vals);
    const medHi = median(ubs);

    $(cfg.kpis).innerHTML = `
      <div class="kpi ${cfg.kpiClass}"><div class="kpi-label">該当件数（検出件数）</div><div class="kpi-val">${fmtInt(n)}</div><div class="kpi-sub">検出: ${fmtInt(detCount)}件 (${n ? fmtPct(detCount/n) : "-"})</div></div>
      <div class="kpi ${cfg.kpiClass}"><div class="kpi-label">Cs合計 最大値</div><div class="kpi-val">${maxV !== null ? fmtNum(maxV, 1) : "-"}</div><div class="kpi-sub">Bq/kg(生)</div></div>
      <div class="kpi ${cfg.kpiClass}"><div class="kpi-label">Cs合計 平均（下限0〜上限DL）</div><div class="kpi-val" style="font-size:1.3rem">${meanLo !== null ? `${fmtNum(meanLo, 1)}〜${fmtNum(meanHi, 1)}` : "-"}</div><div class="kpi-sub">中央値: ${medLo !== null ? `${fmtNum(medLo, 1)}〜${fmtNum(medHi, 1)}` : "-"} Bq/kg生</div></div>
      <div class="kpi ${cfg.kpiClass}"><div class="kpi-label">100 Bq/kg以上（基準値超過）</div><div class="kpi-val" style="color:${over100 ? 'var(--danger)' : 'inherit'}">${fmtInt(over100)}</div><div class="kpi-sub">超過割合: ${n ? fmtPct(over100/n) : "-"}</div></div>`;

    // Chart
    const useLog = $(cfg.scaleBtn).dataset.log === "1";
    const showNd = cfg.showNd ? $(cfg.showNd).checked : !$(cfg.onlyDet).checked;
    const ptsNd = [], ptsDet = [], ptsOver = [];
    const ndY = useLog ? 0.2 : 0;
    for (const r of filtered) {
      if (!r.detected) {
        if (!showNd) continue;
        ptsNd.push({x: r.ts, y: ndY, tip: `${r.d} | ${r.sp} ${r.no}\n場所: ${r.pl}\nCs-134: ${r.c134} / Cs-137: ${r.c137}\nCs合計: ND`});
      } else if (r.nd0 >= 100) {
        ptsOver.push({x: r.ts, y: r.nd0, tip: `${r.d} | ${r.sp} ${r.no}\n場所: ${r.pl}\nCs-134: ${r.c134} / Cs-137: ${r.c137}\nCs合計: ${fmtNum(r.nd0, 1)} Bq/kg [100Bq超過]`});
      } else {
        ptsDet.push({x: r.ts, y: r.nd0, tip: `${r.d} | ${r.sp} ${r.no}\n場所: ${r.pl}\nCs-134: ${r.c134} / Cs-137: ${r.c137}\nCs合計: ${fmtNum(r.nd0, 1)} Bq/kg`});
      }
    }
    const spSelV = $(cfg.spSel).value, plSelV = $(cfg.plSel).value;
    const fTags = [spSelV, plSelV].filter(Boolean);
    const baseT = cfg.chartId === "inChart" ? "港湾内 魚介類 Cs合計 時系列推移（Bq/kg生）" : "港湾外（20km圏内）魚介類 Cs合計 時系列推移（Bq/kg生）";
    const expT = fTags.length ? `${baseT}｜${fTags.join("・")}` : baseT;
    drawTimeScatter(cfg.chartId, [
      {name: "ND", color: "#94a3b8", alpha: 0.45, points: ptsNd},
      {name: "検出", color: cfg.color, points: ptsDet},
      {name: "100Bq以上", color: cfg.overColor, points: ptsOver},
    ], {log: useLog, logFloor: 0.1, refY: 100, refLabel: "基準値 100 Bq/kg", title: expT});

    // Breakdown tables (species & place)
    function buildGroupTable(tblId, keyProp, selId) {
      const grp = new Map();
      for (const r of filtered) {
        const k = r[keyProp];
        if (!grp.has(k)) grp.set(k, []);
        grp.get(k).push(r);
      }
      const list = [...grp.entries()].map(([k, arr]) => {
        const vs = arr.map(x => x.nd0);
        const hs = arr.map(x => x.ub);
        const det = arr.filter(x => x.detected).length;
        const ov = vs.filter(v => v >= 100).length;
        return {k, n: arr.length, detRate: det / arr.length, max: Math.max(...vs), meanLo: vs.reduce((a,b)=>a+b,0)/arr.length, meanHi: hs.reduce((a,b)=>a+b,0)/arr.length, med: median(vs), ov};
      }).sort((a,b) => b.n - a.n);
      const tbl = $(tblId);
      tbl.innerHTML = `<thead><tr><th>${keyProp==="sp"?"魚種(部位)":"採取場所"}</th><th class="num">件数</th><th class="num">検出率</th><th class="num">最大</th><th class="num">平均(0〜DL)</th><th class="num">中央(0)</th><th class="num">100Bq以上</th></tr></thead>` +
        "<tbody>" + list.slice(0, 100).map(g => `<tr class="clickable" data-k="${esc(g.k)}">
          <td>${esc(g.k)}</td><td class="num">${fmtInt(g.n)}</td><td class="num">${fmtPct(g.detRate)}</td>
          <td class="num">${fmtNum(g.max,1)}</td><td class="num">${fmtNum(g.meanLo,1)}〜${fmtNum(g.meanHi,1)}</td><td class="num">${fmtNum(g.med,1)}</td>
          <td class="num">${g.ov ? `<span class="badge-over">${fmtInt(g.ov)}</span>` : "0"}</td>
        </tr>`).join("") + "</tbody>";
      tbl.querySelectorAll("tbody tr").forEach(tr => {
        tr.addEventListener("click", () => {
          const sel = $(selId);
          sel.value = sel.value === tr.dataset.k ? "" : tr.dataset.k;
          filterRows();
        });
      });
    }
    buildGroupTable(cfg.spTbl, "sp", cfg.spSel);
    buildGroupTable(cfg.plTbl, "pl", cfg.plSel);
    renderDataTable();
  }

  function renderDataTable() {
    const sorted = filtered.slice().sort((a,b) => {
      const va = a[sortKey], vb = b[sortKey];
      if (va === vb) return 0;
      if (typeof va === "number" && typeof vb === "number") return (va - vb) * sortDir;
      return String(va ?? "").localeCompare(String(vb ?? ""), "ja") * sortDir;
    });
    const totalPages = Math.max(1, Math.ceil(sorted.length / pageSize));
    if (page > totalPages) page = totalPages;
    const slice = sorted.slice((page - 1) * pageSize, page * pageSize);

    const cols = [
      ["d","採取日",false],["sp","魚種(部位)",false],["no","No.",false],["pl","採取場所",false],
      ["c134","Cs-134",true],["c137","Cs-137",true],["nd0","Cs合計",true],
      ...(cfg.hasLab ? [["lab","分析機関",false]] : []),
      ["pdf","出典PDF",false],
    ];
    const th = cols.map(([k,lbl,num]) => `<th class="${num?'num':''}" data-sort="${k}">${lbl}${sortKey===k?(sortDir>0?" ▲":" ▼"):""}</th>`).join("");
    const tb = slice.map(r => `<tr class="${r.nd0>=100?'over100':''}">
      <td>${r.d}</td><td>${esc(r.sp)}</td><td>${esc(r.no)}</td><td>${esc(r.pl)}</td>
      <td class="num">${typeof r.c134==="number"?fmtNum(r.c134,1):`<span class="badge-nd">${esc(r.c134)}</span>`}</td>
      <td class="num">${typeof r.c137==="number"?fmtNum(r.c137,1):`<span class="badge-nd">${esc(r.c137)}</span>`}</td>
      <td class="num">${r.nd0>=100?`<span class="badge-over">${fmtNum(r.nd0,1)}</span>`:(r.detected?fmtNum(r.nd0,1):`<span class="badge-nd">ND</span>`)}</td>
      ${cfg.hasLab ? `<td>${esc(r.lab)}</td>` : ""}
      <td style="color:var(--muted)">${esc(r.pdf)}</td>
    </tr>`).join("");
    const tbl = $(cfg.dataTbl);
    tbl.innerHTML = `<thead><tr>${th}</tr></thead><tbody>${tb}</tbody>`;
    tbl.querySelectorAll("thead th").forEach(el => {
      el.addEventListener("click", () => {
        const k = el.dataset.sort;
        if (sortKey === k) sortDir *= -1; else { sortKey = k; sortDir = k === "d" || k === "nd0" ? -1 : 1; }
        renderDataTable();
      });
    });
    $(cfg.pager).innerHTML = `
      <span>全 ${fmtInt(sorted.length)} 件中 ${sorted.length ? fmtInt((page-1)*pageSize+1) : 0}〜${fmtInt(Math.min(page*pageSize, sorted.length))} 件を表示（ページ ${page} / ${totalPages}）</span>
      <div>
        <button class="btn" id="${cfg.pager}_prev" ${page<=1?"disabled":""}>前へ</button>
        <button class="btn" id="${cfg.pager}_next" ${page>=totalPages?"disabled":""}>次へ</button>
      </div>`;
    $(`${cfg.pager}_prev`).onclick = () => { if (page > 1) { page--; renderDataTable(); } };
    $(`${cfg.pager}_next`).onclick = () => { if (page < totalPages) { page++; renderDataTable(); } };
  }

  [cfg.yrFrom, cfg.yrTo, cfg.spSel, cfg.plSel].forEach(id => $(id).addEventListener("change", filterRows));
  if (cfg.showNd) $(cfg.showNd).addEventListener("change", filterRows);
  if (cfg.onlyDet) $(cfg.onlyDet).addEventListener("change", filterRows);
  $(cfg.search).addEventListener("input", filterRows);
  $(cfg.scaleBtn).addEventListener("click", e => {
    const b = e.currentTarget;
    b.dataset.log = b.dataset.log === "1" ? "0" : "1";
    b.textContent = b.dataset.log === "1" ? "対数軸 (Log)" : "線形軸";
    b.classList.toggle("active-toggle", b.dataset.log === "1");
    renderAll();
  });
  $(cfg.resetBtn).addEventListener("click", () => {
    $(cfg.yrFrom).value = years[0]; $(cfg.yrTo).value = years[years.length - 1];
    $(cfg.spSel).value = ""; $(cfg.plSel).value = ""; $(cfg.search).value = "";
    if (cfg.onlyDet) $(cfg.onlyDet).checked = false;
    filterRows();
  });
  $(cfg.csvBtn).addEventListener("click", () => {
    const hdr = ["採取日","魚種(部位)","No.","採取場所","Cs-134","Cs-137","Cs合計","Cs合計(ND:0)","分析機関","出典PDF"];
    downloadCsv(cfg.csvName, hdr, filtered.map(r => [r.d, r.sp, r.no, r.pl, r.c134, r.c137, r.ctot, r.nd0, r.lab, r.pdf]));
  });

  return {refresh: filterRows, redraw: renderAll};
}

const inExplorer = createCsExplorer({
  rows: IN_ROWS, kpiClass: "in", color: "#d9483b", overColor: "#7f1d1d", hasLab: false,
  yrFrom: "inYearFrom", yrTo: "inYearTo", spSel: "inSpecies", plSel: "inPlace", search: "inSearch",
  showNd: "inShowNd", scaleBtn: "inScaleBtn", resetBtn: "inResetBtn", csvBtn: "inCsvBtn",
  kpis: "inKpis", chartId: "inChart", spTbl: "inSpTable", plTbl: "inPlTable", dataTbl: "inDataTable", pager: "inPager",
  csvName: "fukushima_port_in_filtered.csv",
});
const outExplorer = createCsExplorer({
  rows: OUT_ROWS, kpiClass: "out", color: "#1d6fd6", overColor: "#b91c1c", hasLab: true,
  yrFrom: "outYearFrom", yrTo: "outYearTo", spSel: "outSpecies", plSel: "outPlace", search: "outSearch",
  onlyDet: "outOnlyDetected", scaleBtn: "outScaleBtn", resetBtn: "outResetBtn", csvBtn: "outCsvBtn",
  kpis: "outKpis", chartId: "outChart", spTbl: "outSpTable", plTbl: "outPlTable", dataTbl: "outDataTable", pager: "outPager",
  csvName: "fukushima_port_out_filtered.csv",
});

// ------------------------------------------------------------ Seaweed Tab
const swPlaces = Array.from(new Set(SW_ROWS.map(r => r.pl))).sort();
const swSpecies = Array.from(new Set(SW_ROWS.map(r => r.sp))).sort();
$("swPlace").innerHTML = `<option value="">すべて (${swPlaces.length})</option>` + swPlaces.map(p => `<option value="${esc(p)}">${esc(p)}</option>`).join("");
$("swSpecies").innerHTML = `<option value="">すべて (${swSpecies.length})</option>` + swSpecies.map(s => `<option value="${esc(s)}">${esc(s)}</option>`).join("");
const SW_COLORS = ["#d9483b", "#1d6fd6", "#15803d", "#d97706", "#7c3aed"];

function renderSeaweed() {
  const pl = $("swPlace").value, sp = $("swSpecies").value;
  const rows = SW_ROWS.filter(r => (!pl || r.pl === pl) && (!sp || r.sp === sp));

  // Cs chart by place
  const byPl = new Map();
  for (const r of rows) {
    if (r.nd0 === null || r.nd0 === undefined) continue;
    if (!byPl.has(r.pl)) byPl.set(r.pl, []);
    byPl.get(r.pl).push({
      x: r.ts, y: r.nd0,
      tip: `${r.d} | ${r.pl} (${r.sp})\nCs-134: ${r.c134} / Cs-137: ${r.c137}\nCs合計: ${r.ctot} Bq/kg生`,
    });
  }
  const csSeries = [...byPl.entries()].map(([k, pts], i) => ({
    name: k, color: SW_COLORS[i % SW_COLORS.length], connect: true, radius: 4.5, points: pts,
  }));
  const swTags = [$("swPlace").value, $("swSpecies").value].filter(Boolean);
  const swSuffix = swTags.length ? `｜${swTags.join("・")}` : "";
  drawTimeScatter("swCsChart", csSeries, {log: false, title: `海藻類 Cs合計 推移（Bq/kg生）${swSuffix}`});
  $("swCsLegend").innerHTML = csSeries.map(s => `<span class="legend-item"><span class="swatch circle" style="background:${s.color}"></span>${esc(s.name)}</span>`).join("");

  // H-3 chart (detected solid, <limit hollow)
  const h3Det = [], h3Lim = [];
  for (const r of rows) {
    if (typeof r.h3lf === "number") {
      h3Det.push({x: r.ts, y: r.h3lf, tip: `${r.d} | ${r.pl} (${r.sp})\nH-3 組織自由水型: ${r.h3lf} Bq/L\nH-3 有機結合型: ${r.h3lo} Bq/L`});
    } else if (r.h3lf_lim !== null) {
      h3Lim.push({x: r.ts, y: r.h3lf_lim, hollow: true, color: "#64748b", tip: `${r.d} | ${r.pl} (${r.sp})\nH-3 組織自由水型: ${r.h3lf} Bq/L (検出限界未満)\nH-3 有機結合型: ${r.h3lo} Bq/L`});
    }
  }
  drawTimeScatter("swH3Chart", [
    {name: "検出値", color: "#0284c7", radius: 5, points: h3Det},
    {name: "検出限界未満", color: "#64748b", radius: 4.5, points: h3Lim},
  ], {log: false, showAlps: true, title: `海藻類 H-3 組織自由水型 推移（Bq/L）${swSuffix}`});

  // Table
  $("swTable").innerHTML = `<thead><tr>
    <th>採取日</th><th>採取地点</th><th>試料名</th>
    <th class="num">H-3 自由水(Bq/L)</th><th class="num">H-3 有機(Bq/L)</th>
    <th class="num">H-3 自由水(Bq/kg)</th><th class="num">H-3 有機(Bq/kg)</th>
    <th class="num">I-129</th><th class="num">Cs-134</th><th class="num">Cs-137</th><th class="num">Cs合計</th>
    <th>分析機関</th><th>出典PDF</th>
  </tr></thead><tbody>` + rows.slice().reverse().map(r => `<tr>
    <td>${r.d}</td><td>${esc(r.pl)}</td><td>${esc(r.sp)}</td>
    <td class="num">${esc(r.h3lf)}</td><td class="num">${esc(r.h3lo)}</td>
    <td class="num">${esc(r.h3kf)}</td><td class="num">${esc(r.h3ko)}</td>
    <td class="num">${esc(r.i129)}</td><td class="num">${esc(r.c134)}</td><td class="num">${esc(r.c137)}</td>
    <td class="num"><b>${esc(r.ctot)}</b></td><td>${esc(r.lab)}</td><td style="color:var(--muted)">${esc(r.pdf)}</td>
  </tr>`).join("") + "</tbody>";
}
$("swPlace").addEventListener("change", renderSeaweed);
$("swSpecies").addEventListener("change", renderSeaweed);
$("swResetBtn").addEventListener("click", () => { $("swPlace").value = ""; $("swSpecies").value = ""; renderSeaweed(); });
$("swCsvBtn").addEventListener("click", () => {
  const hdr = ["採取日","採取地点","試料名","H-3自由水(Bq/L)","H-3有機(Bq/L)","H-3自由水(Bq/kg生)","H-3有機(Bq/kg生)","I-129","Cs-134","Cs-137","Cs合計","分析機関","出典PDF"];
  downloadCsv("fukushima_seaweed.csv", hdr, SW_ROWS.map(r => [r.d,r.pl,r.sp,r.h3lf,r.h3lo,r.h3kf,r.h3ko,r.i129,r.c134,r.c137,r.ctot,r.lab,r.pdf]));
});

// ------------------------------------------------------------ H-3 & Sr-90 Tab
const H3_ZONES = [
  {id: "z0", label: "ごく近傍（海藻・1F港湾外）", color: "#d9483b", codes: ["T-K2", "T-K3", "T-K1"]},
  {id: "z1", label: "近傍沿岸（2〜4km）", color: "#ea580c", codes: ["T-S4", "T-S3", "T-S8", "T-S7"]},
  {id: "z2", label: "やや遠方沿岸", color: "#16a34a", codes: ["T-S5", "T-S2", "T-S1"]},
  {id: "z3", label: "遠方沖合（10〜18km）", color: "#2563eb", codes: ["T-B3", "T-B4", "T-B1", "T-B2"]},
];
const PL_ORDER = ["T-K2", "T-K3", "T-K1", "T-S4", "T-S3", "T-S8", "T-S7", "T-S5", "T-S2", "T-S1", "T-B3", "T-B4", "T-B1", "T-B2"];
function h3ZoneOf(pl, isSeaweed=false) {
  if (isSeaweed) return H3_ZONES[0];
  for (const z of H3_ZONES) if (z.codes.some(c => pl.includes(c))) return z;
  return H3_ZONES[2];
}
function plRank(pl) {
  const i = PL_ORDER.findIndex(c => pl.includes(c));
  return i >= 0 ? i : 99;
}

const h3Places = Array.from(new Set(H3_ROWS.map(r => r.pl).filter(Boolean))).sort((a,b) => plRank(a) - plRank(b));
$("h3Place").innerHTML = `<option value="">すべて (${h3Places.length}地点)</option>` + h3Places.map(p => `<option value="${esc(p)}">${esc(p)}</option>`).join("");
const srPlaces = Array.from(new Set(SR_ROWS.map(r => r.pl))).sort();
const srSpecies = Array.from(new Set(SR_ROWS.map(r => r.sp))).sort();
$("srPlace").innerHTML = `<option value="">すべて (${srPlaces.length}地点)</option>` + srPlaces.map(p => `<option value="${esc(p)}">${esc(p)}</option>`).join("");
$("srSpecies").innerHTML = `<option value="">すべて (${srSpecies.length}種)</option>` + srSpecies.map(s => `<option value="${esc(s)}">${esc(s)}</option>`).join("");

let h3DistCsvCache = [];
function renderH3Distance() {
  const enabled = new Set([...document.querySelectorAll(".h3z-chk:checked")].map(el => el.value));
  const useLog = $("h3DistScaleBtn").dataset.log === "1";

  // Unified items (seaweed H-3 + fish H-3)
  const items = [];
  for (const r of SW_ROWS) {
    if (r.h3lf === null || r.h3lf === "-") continue;
    items.push({d: r.d, ts: r.ts, pl: r.pl, sp: "海藻:" + r.sp, val: r.h3lf, lim: r.h3lf_lim, obt: r.h3lo, sw: null, zone: h3ZoneOf(r.pl, true), isSw: true});
  }
  for (const r of H3_ROWS) {
    items.push({d: r.d, ts: r.ts, pl: r.pl, sp: r.sp, val: r.h3lf, lim: r.h3lf_lim, obt: r.h3lo, sw: r.swh3, zone: h3ZoneOf(r.pl, false), isSw: false});
  }

  // KPI cards (OBT & zone maxima post-ALPS)
  const obtDet = items.filter(x => typeof x.obt === "number").length;
  const maxByZone = zid => {
    const pre = items.filter(x => x.zone.id === zid && x.ts < ALPS_TS && typeof x.val === "number").map(x => x.val);
    const post = items.filter(x => x.zone.id === zid && x.ts >= ALPS_TS && typeof x.val === "number").map(x => x.val);
    return {
      preMax: pre.length ? Math.max(...pre) : null,
      postMax: post.length ? Math.max(...post) : null,
      postMed: median(post),
    };
  };
  const z0 = maxByZone("z0"), z1 = maxByZone("z1"), z3 = maxByZone("z3");
  $("h3ImpactKpis").innerHTML = `
    <div class="kpi" style="border-top-color:#d9483b"><div class="kpi-label">ごく近傍・海藻 (T-K2/K3)</div><div class="kpi-val">${z0.postMax ? fmtNum(z0.postMax,2) : "-"} <span style="font-size:0.8rem">Bq/L</span></div><div class="kpi-sub">放出前最大 ${z0.preMax ? fmtNum(z0.preMax,2) : "-"} → 放出後最大 ${z0.postMax ? fmtNum(z0.postMax,2) : "-"}</div></div>
    <div class="kpi" style="border-top-color:#ea580c"><div class="kpi-label">近傍沿岸・魚 (2〜4km)</div><div class="kpi-val">${z1.postMax ? fmtNum(z1.postMax,2) : "-"} <span style="font-size:0.8rem">Bq/L</span></div><div class="kpi-sub">放出前最大 ${z1.preMax ? fmtNum(z1.preMax,2) : "-"} ／ 放出後中央値 ${z1.postMed ? fmtNum(z1.postMed,3) : "-"}</div></div>
    <div class="kpi" style="border-top-color:#2563eb"><div class="kpi-label">遠方沖合・魚 (10〜18km)</div><div class="kpi-val">${z3.postMax ? fmtNum(z3.postMax,2) : "-"} <span style="font-size:0.8rem">Bq/L</span></div><div class="kpi-sub">放出前最大 ${z3.preMax ? fmtNum(z3.preMax,2) : "-"} ／ 放出後中央値 ${z3.postMed ? fmtNum(z3.postMed,3) : "-"}</div></div>
    <div class="kpi h3"><div class="kpi-label">有機結合型 (OBT) 検出件数</div><div class="kpi-val">${obtDet} <span style="font-size:0.8rem">件 / ${items.length}件</span></div><div class="kpi-sub">全期間すべて検出限界未満（WHO指標 10,000 Bq/L）</div></div>`;

  // Scatter by distance zone (draw far -> near so near spikes stay visible on top)
  const series = [];
  for (const z of H3_ZONES.slice().reverse()) {
    if (!enabled.has(z.id)) continue;
    const pts = [];
    for (const x of items) {
      if (x.zone.id !== z.id) continue;
      const period = x.ts >= ALPS_TS ? "放出後" : "放出前";
      if (typeof x.val === "number") {
        pts.push({x: x.ts, y: x.val, tip: `${x.d} (${period}) | ${z.label}\n${x.pl} / ${x.sp}\nH-3 自由水: ${x.val} Bq/L${x.sw !== null && x.sw !== undefined ? `\n参考海水: ${x.sw} Bq/L` : ""}`});
      } else if (x.lim !== null) {
        pts.push({x: x.ts, y: x.lim, hollow: true, color: z.color, tip: `${x.d} (${period}) | ${z.label}\n${x.pl} / ${x.sp}\nH-3 自由水: ${x.val} Bq/L (検出限界未満)`});
      }
    }
    series.push({name: z.label, color: z.color, radius: z.id === "z0" ? 4.8 : 3.9, alpha: 0.85, points: pts});
  }
  drawTimeScatter("h3DistChart", series, {log: useLog, logFloor: 0.02, showAlps: true});

  // Comparison table by zone + station (Pre vs Post)
  const byPl = new Map();
  for (const x of items) {
    const key = (x.isSw ? "海藻|" : "魚|") + x.pl;
    if (!byPl.has(key)) byPl.set(key, {zone: x.zone, pl: x.pl, isSw: x.isSw, pre: [], post: []});
    byPl.get(key)[x.ts < ALPS_TS ? "pre" : "post"].push(x);
  }
  const summarize = arr => {
    const n = arr.length;
    const fv = arr.filter(x => typeof x.val === "number").map(x => x.val);
    const sv = arr.filter(x => typeof x.sw === "number").map(x => x.sw);
    return {
      n, det: fv.length, rate: n ? fv.length / n : null,
      med: median(fv), max: fv.length ? Math.max(...fv) : null,
      swMax: sv.length ? Math.max(...sv) : null,
    };
  };
  const ordered = [...byPl.values()].sort((a,b) => plRank(a.pl) - plRank(b.pl));
  h3DistCsvCache = [];
  const rowsHtml = [];
  for (const z of H3_ZONES) {
    const zItems = items.filter(x => x.zone.id === z.id);
    const zPre = summarize(zItems.filter(x => x.ts < ALPS_TS));
    const zPost = summarize(zItems.filter(x => x.ts >= ALPS_TS));
    const ratio = (zPre.max && zPost.max) ? (zPost.max / zPre.max) : null;
    rowsHtml.push(`<tr style="background:#f1f5f9;font-weight:700">
      <td><span class="swatch circle" style="background:${z.color};vertical-align:middle;margin-right:5px"></span>${esc(z.label)}</td>
      <td>【距離帯 合計】</td>
      <td class="num">${zPre.det}/${zPre.n} (${zPre.n ? fmtPct(zPre.rate) : "-"})</td>
      <td class="num">${zPre.med !== null ? zPre.med.toFixed(3) : "-"}</td>
      <td class="num">${zPre.max !== null ? zPre.max.toFixed(3) : "-"}</td>
      <td class="num">${zPost.det}/${zPost.n} (${zPost.n ? fmtPct(zPost.rate) : "-"})</td>
      <td class="num">${zPost.med !== null ? zPost.med.toFixed(3) : "-"}</td>
      <td class="num">${zPost.max !== null ? zPost.max.toFixed(3) : "-"}</td>
      <td class="num">${zPost.swMax !== null ? zPost.swMax.toFixed(3) : "-"}</td>
      <td class="num">${ratio !== null ? ratio.toFixed(1) + "倍" : "-"}</td>
    </tr>`);
    h3DistCsvCache.push([z.label, "【距離帯合計】", zPre.det, zPre.n, zPre.med??"", zPre.max??"", zPost.det, zPost.n, zPost.med??"", zPost.max??"", zPost.swMax??"", ratio?+ratio.toFixed(2):""]);
    for (const g of ordered.filter(o => o.zone.id === z.id)) {
      const a = summarize(g.pre), b = summarize(g.post);
      const r = (a.max && b.max) ? (b.max / a.max) : null;
      const hi = b.max !== null && b.max >= 0.3;
      rowsHtml.push(`<tr class="${g.isSw ? '' : 'clickable'}" data-pl="${esc(g.pl)}">
        <td style="color:var(--muted);padding-left:20px">${g.isSw ? "海藻" : "魚介類"}</td>
        <td>${esc(g.pl)}</td>
        <td class="num">${a.det}/${a.n} (${a.n ? fmtPct(a.rate) : "-"})</td>
        <td class="num">${a.med !== null ? a.med.toFixed(3) : "-"}</td>
        <td class="num">${a.max !== null ? a.max.toFixed(3) : "-"}</td>
        <td class="num">${b.det}/${b.n} (${b.n ? fmtPct(b.rate) : "-"})</td>
        <td class="num">${b.med !== null ? b.med.toFixed(3) : "-"}</td>
        <td class="num">${hi ? `<span class="badge-over">${b.max.toFixed(3)}</span>` : (b.max !== null ? b.max.toFixed(3) : "-")}</td>
        <td class="num">${b.swMax !== null ? b.swMax.toFixed(3) : "-"}</td>
        <td class="num">${r !== null ? r.toFixed(1) + "倍" : "-"}</td>
      </tr>`);
      h3DistCsvCache.push([z.label, g.pl, a.det, a.n, a.med??"", a.max??"", b.det, b.n, b.med??"", b.max??"", b.swMax??"", r?+r.toFixed(2):""]);
    }
  }
  const tbl = $("h3DistTable");
  tbl.innerHTML = `<thead><tr>
    <th>距離帯</th><th>採取地点</th>
    <th class="num">放出前 検出/件数</th><th class="num">放出前 中央値</th><th class="num">放出前 最大</th>
    <th class="num">放出後 検出/件数</th><th class="num">放出後 中央値</th><th class="num">放出後 最大</th>
    <th class="num">放出後 海水最大</th><th class="num">最大値比(後/前)</th>
  </tr></thead><tbody>${rowsHtml.join("")}</tbody>`;
  tbl.querySelectorAll("tbody tr.clickable").forEach(tr => {
    tr.addEventListener("click", () => {
      const sel = $("h3Place");
      sel.value = sel.value === tr.dataset.pl ? "" : tr.dataset.pl;
      renderH3();
    });
  });
}

function renderH3() {
  const pl = $("h3Place").value;
  const rows = H3_ROWS.filter(r => !pl || r.pl === pl);
  const useLog = $("h3ScaleBtn").dataset.log === "1";

  const fishPts = [], seaPts = [];
  for (const r of rows) {
    if (typeof r.h3lf === "number") {
      fishPts.push({x: r.ts, y: r.h3lf, tip: `${r.d} | ${r.pl} ${r.sp}\n魚 H-3(自由水): ${r.h3lf} Bq/L\n魚 H-3(有機): ${r.h3lo} Bq/L\n参考海水H-3: ${r.swh3 ?? "-"} Bq/L`});
    } else if (r.h3lf_lim !== null) {
      fishPts.push({x: r.ts, y: r.h3lf_lim, hollow: true, color: "#0284c7", tip: `${r.d} | ${r.pl} ${r.sp}\n魚 H-3(自由水): ${r.h3lf} Bq/L (検出限界未満)`});
    }
    if (r.swts) {
      if (typeof r.swh3 === "number") {
        seaPts.push({x: r.swts, y: r.swh3, tip: `${r.swd} | ${r.pl} 参考海水\n海水 H-3: ${r.swh3} Bq/L`});
      } else if (r.swh3_lim !== null) {
        seaPts.push({x: r.swts, y: r.swh3_lim, hollow: true, color: "#f59e0b", tip: `${r.swd} | ${r.pl} 参考海水\n海水 H-3: ${r.swh3} Bq/L (検出限界未満)`});
      }
    }
  }
  drawTimeScatter("h3Chart", [
    {name: "参考海水 H-3", color: "#f59e0b", radius: 3.8, alpha: 0.75, points: seaPts},
    {name: "魚介類 H-3(自由水)", color: "#0284c7", radius: 4.0, alpha: 0.85, points: fishPts},
  ], {log: useLog, logFloor: 0.01, showAlps: true, title: pl ? `魚介類 トリチウム（H-3）推移（Bq/L）｜${pl}` : "魚介類 トリチウム（H-3）推移（Bq/L）"});

  $("h3Table").innerHTML = `<thead><tr>
    <th>採取日</th><th>採取地点</th><th>魚種(部位)</th>
    <th class="num">H-3 自由水(Bq/L)</th><th class="num">H-3 有機(Bq/L)</th>
    <th class="num">H-3 自由水(Bq/kg)</th><th class="num">H-3 有機(Bq/kg)</th>
    <th class="num">参考Cs合計</th><th>海水採取日</th><th class="num">参考海水H-3(Bq/L)</th><th>分析機関</th>
  </tr></thead><tbody>` + rows.slice().reverse().map(r => `<tr>
    <td>${r.d}</td><td>${esc(r.pl)}</td><td>${esc(r.sp)} ${esc(r.no)}</td>
    <td class="num"><b>${esc(r.h3lf)}</b></td><td class="num">${esc(r.h3lo)}</td>
    <td class="num">${esc(r.h3kf)}</td><td class="num">${esc(r.h3ko)}</td>
    <td class="num">${esc(r.rcs)}</td><td>${esc(r.swd)}</td><td class="num">${esc(r.swh3)}</td><td>${esc(r.lab)}</td>
  </tr>`).join("") + "</tbody>";
}

function renderSr() {
  const pl = $("srPlace").value, sp = $("srSpecies").value;
  const rows = SR_ROWS.filter(r => (!pl || r.pl === pl) && (!sp || r.sp === sp));
  const useLog = $("srScaleBtn").dataset.log === "1";

  const detPts = [], limPts = [];
  for (const r of rows) {
    if (typeof r.sr === "number") {
      detPts.push({x: r.ts, y: r.sr, tip: `${r.d} | ${r.pl}\n${r.sp} ${r.no}\nSr-90: ${r.sr} Bq/kg生\n参考Cs合計: ${r.rcs}`});
    } else if (r.sr_lim !== null) {
      limPts.push({x: r.ts, y: r.sr_lim, hollow: true, color: "#94a3b8", tip: `${r.d} | ${r.pl}\n${r.sp} ${r.no}\nSr-90: ${r.sr} Bq/kg生 (検出限界未満)\n参考Cs合計: ${r.rcs}`});
    }
  }
  const srTags = [pl, sp].filter(Boolean);
  drawTimeScatter("srChart", [
    {name: "検出限界未満", color: "#94a3b8", radius: 3.6, points: limPts},
    {name: "Sr-90 検出値", color: "#7c3aed", radius: 4.2, points: detPts},
  ], {log: useLog, logFloor: 0.001, title: srTags.length ? `魚介類 Sr-90 推移（Bq/kg生）｜${srTags.join("・")}` : "魚介類 Sr-90 推移（Bq/kg生）"});

  $("srTable").innerHTML = `<thead><tr>
    <th>採取日</th><th>採取地点</th><th>魚種(部位)</th><th>No.</th>
    <th class="num">Sr-90 (Bq/kg生)</th><th class="num">参考Cs合計</th><th>分析機関</th><th>出典PDF</th>
  </tr></thead><tbody>` + rows.slice().reverse().map(r => `<tr>
    <td>${r.d}</td><td>${esc(r.pl)}</td><td>${esc(r.sp)}</td><td>${esc(r.no)}</td>
    <td class="num"><b>${esc(r.sr)}</b></td><td class="num">${esc(r.rcs)}</td><td>${esc(r.lab)}</td><td style="color:var(--muted)">${esc(r.pdf)}</td>
  </tr>`).join("") + "</tbody>";
}

document.querySelectorAll(".h3z-chk").forEach(el => el.addEventListener("change", renderH3Distance));
$("h3DistScaleBtn").addEventListener("click", e => {
  const b = e.currentTarget;
  b.dataset.log = b.dataset.log === "1" ? "0" : "1";
  b.textContent = b.dataset.log === "1" ? "対数軸 (Log)" : "線形軸";
  b.classList.toggle("active-toggle", b.dataset.log === "1");
  renderH3Distance();
});
$("h3DistCsvBtn").addEventListener("click", () => {
  const hdr = ["距離帯","採取地点","放出前検出","放出前件数","放出前中央値","放出前最大","放出後検出","放出後件数","放出後中央値","放出後最大","放出後海水最大","最大値比(後/前)"];
  downloadCsv("fukushima_h3_distance_comparison.csv", hdr, h3DistCsvCache);
});
$("h3Place").addEventListener("change", renderH3);
$("h3ScaleBtn").addEventListener("click", e => {
  const b = e.currentTarget;
  b.dataset.log = b.dataset.log === "1" ? "0" : "1";
  b.textContent = b.dataset.log === "1" ? "対数軸 (Log)" : "線形軸";
  b.classList.toggle("active-toggle", b.dataset.log === "1");
  renderH3();
});
$("h3CsvBtn").addEventListener("click", () => {
  const hdr = ["採取日","採取地点","魚種(部位)","No.","H-3自由水(Bq/L)","H-3有機(Bq/L)","H-3自由水(Bq/kg生)","H-3有機(Bq/kg生)","参考Cs合計","参考海水採取日","参考海水H-3(Bq/L)","分析機関","出典PDF"];
  downloadCsv("fukushima_fish_h3.csv", hdr, H3_ROWS.map(r => [r.d,r.pl,r.sp,r.no,r.h3lf,r.h3lo,r.h3kf,r.h3ko,r.rcs,r.swd,r.swh3,r.lab,r.pdf]));
});
$("srPlace").addEventListener("change", renderSr);
$("srSpecies").addEventListener("change", renderSr);
$("srScaleBtn").addEventListener("click", e => {
  const b = e.currentTarget;
  b.dataset.log = b.dataset.log === "1" ? "0" : "1";
  b.textContent = b.dataset.log === "1" ? "対数軸 (Log)" : "線形軸";
  b.classList.toggle("active-toggle", b.dataset.log === "1");
  renderSr();
});
$("srCsvBtn").addEventListener("click", () => {
  const hdr = ["採取日","採取地点","魚種(部位)","No.","Sr-90(Bq/kg生)","参考Cs合計","分析機関","出典PDF"];
  downloadCsv("fukushima_fish_sr90.csv", hdr, SR_ROWS.map(r => [r.d,r.pl,r.sp,r.no,r.sr,r.rcs,r.lab,r.pdf]));
});
$("ovChartCsvBtn").addEventListener("click", () => $("ovCsvBtn").click());
$("inChartCsvBtn").addEventListener("click", () => $("inCsvBtn").click());
$("outChartCsvBtn").addEventListener("click", () => $("outCsvBtn").click());
$("swCsCsvBtn").addEventListener("click", () => $("swCsvBtn").click());
$("swH3CsvBtn").addEventListener("click", () => $("swCsvBtn").click());

// ------------------------------------------------------------ Tabs & Resize
const renderedTabs = new Set(["overview"]);
function activateTab(tab) {
  document.querySelectorAll(".tab-btn").forEach(b => b.classList.toggle("active", b.dataset.tab === tab));
  document.querySelectorAll(".panel").forEach(p => p.classList.toggle("active", p.id === "tab-" + tab));
  if (tab === "overview") drawOverviewChart();
  if (tab === "port_in") { if (!renderedTabs.has(tab)) { inExplorer.refresh(); renderedTabs.add(tab); } else inExplorer.redraw(); }
  if (tab === "port_out") { if (!renderedTabs.has(tab)) { outExplorer.refresh(); renderedTabs.add(tab); } else outExplorer.redraw(); }
  if (tab === "seaweed") { renderSeaweed(); renderedTabs.add(tab); }
  if (tab === "h3_sr") { renderH3Distance(); renderH3(); renderSr(); renderedTabs.add(tab); }
}
document.querySelectorAll(".tab-btn").forEach(b => b.addEventListener("click", () => activateTab(b.dataset.tab)));
window.addEventListener("resize", () => {
  const active = document.querySelector(".tab-btn.active")?.dataset.tab || "overview";
  activateTab(active);
});

renderOverview();
</script>
</body>
</html>
"""


def generate_dashboard(port_in_rows: list[dict], data: dict[str, list[dict]], out_html: Path, generated_at: str | None = None) -> Path:
    if generated_at is None:
        generated_at = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    payload = _build_payload(port_in_rows, data, generated_at)
    # </script> エスケープで安全に埋め込み
    json_str = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    html = HTML_TEMPLATE.replace("__PAYLOAD_JSON__", json_str)
    out_html.parent.mkdir(parents=True, exist_ok=True)
    out_html.write_text(html, encoding="utf-8")
    return out_html


if __name__ == "__main__":
    # 単体実行テスト用：cache/parsed_fish.json から直接ダッシュボードを生成
    import update_fish as uf
    pdfs = uf.discover_and_download_pdfs(offline=True)
    data = uf.load_and_parse_all(pdfs)
    out = uf.TOOL_DIR / "output" / "fish_dashboard.html"
    generate_dashboard(data["port_in"], data, out)
    print(f"生成完了: {out} ({out.stat().st_size:,} bytes)")
