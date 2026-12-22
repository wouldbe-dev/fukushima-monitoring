# -*- coding: utf-8 -*-
"""
福島第一 統合モニタリング HTMLダッシュボード生成スクリプト

以下のすべてを1つの完全オフラインHTMLファイル `output/fukushima_integrated_dashboard.html` へ統合する：
  Tab 1: 海側サンプリングマップ＆推移（構内・港湾拡大図 ⇔ 20km広域海域図、73地点クリックで時系列グラフ・2地点比較・媒体切替）
  Tab 2: 廃炉・汚染水・排水・設備（福一事故各種データ集の全指標：汚染水・ALPS放出・地下水対策・排水路7地点比較・大気放出・作業員・被ばく・不適合・トラブル）
  Tab 3: 魚介類 総合比較（港湾内 vs 港湾外）
  Tab 4: 港湾内 魚介類 詳細（2,776件）
  Tab 5: 港湾外 20km圏内 詳細（14,326件）
  Tab 6: 海藻類（H-3 / I-129 / Cs）
  Tab 7: 魚介類 H-3（距離帯別・放出前後比較）＆ Sr-90
"""
import os
import argparse
import datetime as dt
import json
import re
from pathlib import Path

import openpyxl

import build_dashboard as bd
import compute_port_leakage as cpl
import extract_accident_data as ead
import fetch_seaside as fs
import update_fish as uf

TOOL_DIR = Path(__file__).resolve().parent


def load_port_in_from_fish_wb(fish_wb_path: Path, fallback_rows: list[dict]) -> list[dict]:
    rows = []
    loaded_excel = False
    if fish_wb_path and fish_wb_path.exists():
        try:
            wb = openpyxl.load_workbook(fish_wb_path, data_only=True)
            if "統合" in wb.sheetnames:
                ws = wb["統合"]
                for r in range(2, ws.max_row + 1):
                    d = uf.cell_to_date(ws.cell(r, 4).value)
                    sp = ws.cell(r, 1).value
                    if not d or not sp:
                        continue
                    rows.append({
                        "species": uf.norm_text(sp),
                        "no": uf.norm_text(ws.cell(r, 2).value or ""),
                        "place": uf.clean_place(ws.cell(r, 3).value or ""),
                        "date": d.isoformat(),
                        "cs134": ws.cell(r, 5).value,
                        "cs137": ws.cell(r, 6).value,
                        "cs_total": ws.cell(r, 7).value,
                        "lab": "",
                        "pdf": "",
                    })
                loaded_excel = True
            wb.close()
        except OSError:
            loaded_excel = False

    if not loaded_excel:
        base_p = TOOL_DIR / "data" / "fish_port_in_base.json"
        if base_p.exists():
            rows = json.loads(base_p.read_text(encoding="utf-8"))
        else:
            rows = list(fallback_rows)

    # 新規PDFから取得された未収録行（クラウド更新時等）を重複なくマージ
    seen = {(r["date"], r["species"], r.get("no", ""), r.get("place", "")) for r in rows}
    for r in fallback_rows:
        k = (r["date"], r["species"], r.get("no", ""), r.get("place", ""))
        if k not in seen:
            rows.append(r)
            seen.add(k)
    rows.sort(key=lambda x: (x["date"], x["place"], x["species"], x["no"]))
    return rows


def build_integrated_html(out_html: Path, accident_wb: str = "", fish_wb: str = "") -> Path:
    cfg_p = TOOL_DIR / "config.json"
    cfg = json.loads(cfg_p.read_text(encoding="utf-8")) if cfg_p.exists() else {}
    fish_wb_path = Path(fish_wb) if fish_wb else Path(cfg.get("fish_workbook", TOOL_DIR / "output" / "20231102_福島港湾魚類.xlsx"))
    acc_wb_path = ead.find_accident_workbook(accident_wb)

    # 1) 魚類・海藻類データ（クラウド上で東電PDF取得がAkamai遮断された場合は data/parsed_fish_all.json から補完）
    pdfs = uf.discover_and_download_pdfs(offline=True)
    fish_data = uf.load_and_parse_all(pdfs)
    fish_base_p = TOOL_DIR / "data" / "parsed_fish_all.json"
    if len(fish_data.get("port_out", [])) < 100 and fish_base_p.exists():
        fb = json.loads(fish_base_p.read_text(encoding="utf-8"))
        for k in ("port_out", "seaweed", "fish_h3", "fish_sr"):
            if len(fish_data.get(k, [])) < len(fb.get(k, [])):
                fish_data[k] = fb[k]
    port_in_rows = load_port_in_from_fish_wb(fish_wb_path, fish_data["port_in"])

    # 2) 海側サンプリングデータ（cache/ 優先、無ければ data/parsed_seaside.json を使用）
    seaside_p = fs.OUT_JSON if (fs.OUT_JSON.exists() and fs.OUT_JSON.stat().st_size > 100_000) else (TOOL_DIR / "data" / "parsed_seaside.json")
    if not seaside_p.exists():
        raise FileNotFoundError(f"海側データキャッシュが見つかりません: {fs.OUT_JSON}（先に fetch_seaside.py を実行してください）")
    seaside_raw = json.loads(seaside_p.read_text(encoding="utf-8"))
    stations = ead.attach_biota_to_seaside(seaside_raw, port_in_rows, fish_data)

    # 3) 事故データ集 ＋ 拡張データ（RO H-3 / ALPS比率 / PCV・注水量 / MP線量率）＋ NUCIA事案詳細
    accident = ead.extract_accident_workbook(acc_wb_path)
    def _load_ext(cache_name: str):
        cp = TOOL_DIR / "cache" / cache_name
        dp = TOOL_DIR / "data" / cache_name
        c_obj = json.loads(cp.read_text(encoding="utf-8")) if cp.exists() else {}
        d_obj = json.loads(dp.read_text(encoding="utf-8")) if dp.exists() else {}
        return (c_obj, cp) if len(json.dumps(c_obj)) >= len(json.dumps(d_obj)) * 0.5 and c_obj else (d_obj, dp)

    plant_ext, ext_p = _load_ext("parsed_plant_ext.json")
    nucia_data, nucia_p = _load_ext("parsed_nucia.json")
    try:
        port_leakage = cpl.compute_all()
        cpl.CACHE_DIR.mkdir(parents=True, exist_ok=True)
        cpl.OUT_JSON.write_text(json.dumps(port_leakage, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        leak_p = cpl.OUT_JSON
    except Exception:
        if os.environ.get("GITHUB_ACTIONS"):
            raise
        port_leakage, leak_p = _load_ext("parsed_port_leakage.json")
    drain_flow_p = TOOL_DIR / "cache" / "parsed_drain_flow.json"
    if not drain_flow_p.exists():
        drain_flow_p = TOOL_DIR / "data" / "parsed_drain_flow.json"

    def _mtime(p: Path | None) -> str:
        if p and p.exists():
            return dt.datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d %H:%M")
        return ""

    seaside_csv_cnt = len(list((TOOL_DIR / "cache" / "seaside_csv").glob("*.csv"))) if (TOOL_DIR / "cache" / "seaside_csv").exists() else 0
    hist_2tb_p = TOOL_DIR / "cache" / "parsed_2tb_history.json"
    if not hist_2tb_p.exists():
        hist_2tb_p = TOOL_DIR / "data" / "parsed_2tb_history.json"
    hist_2tb_cnt = 0
    if hist_2tb_p.exists():
        try:
            hist_2tb_cnt = len(json.loads(hist_2tb_p.read_text(encoding="utf-8")).get("files", {}))
        except Exception:
            hist_2tb_cnt = 0
    source_meta = {
        "seaside_updated": seaside_raw.get("updated_at", _mtime(fs.OUT_JSON)),
        "seaside_csv_cnt": seaside_csv_cnt,
        "hist_2tb_updated": _mtime(hist_2tb_p),
        "hist_2tb_pdf_cnt": hist_2tb_cnt,
        "drain_pdf_updated": _mtime(TOOL_DIR / "cache" / "drain_pdf_all.json"),
        "fish_pdf_cnt": len(pdfs),
        "fish_wb_updated": _mtime(fish_wb_path),
        "acc_wb_updated": _mtime(acc_wb_path),
        "plant_ext_updated": plant_ext.get("updated_at", _mtime(ext_p)),
        "nucia_updated": nucia_data.get("updated_at", _mtime(nucia_p)),
        "drain_flow_updated": _mtime(drain_flow_p),
        "port_leakage_updated": port_leakage.get("updated_at", _mtime(leak_p)),
    }

    # 4) 既存魚類ダッシュボードHTMLから、5タブ分のHTMLとJSロジックを安全に流用
    now_str = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    fish_payload = bd._build_payload(port_in_rows, fish_data, now_str)
    fish_payload["seaside"] = stations
    fish_payload["accident"] = accident
    fish_payload["plant_ext"] = plant_ext
    fish_payload["nucia"] = nucia_data
    fish_payload["port_leakage"] = port_leakage
    fish_payload["source_meta"] = source_meta
    fish_payload["map_images"] = ead.get_official_map_images_b64()

    # build_dashboard.HTML_TEMPLATE の <style>, 魚類5タブ <section>, <script> 本体を再利用しつつ
    # 海側マップタブ＆廃炉データタブを先頭2タブとして組み込む
    tpl = bd.HTML_TEMPLATE
    m_style = re.search(r"<style>(.*?)</style>", tpl, re.S)
    base_css = m_style.group(1) if m_style else ""
    m_main = re.search(r"<main>(.*?)</main>", tpl, re.S)
    fish_sections = m_main.group(1) if m_main else ""
    # 魚類タブ1(overview)の初期activeを外す（海側マップを初期表示にするため）
    fish_sections = fish_sections.replace('id="tab-overview" class="panel active"', 'id="tab-overview" class="panel"', 1)

    m_script = re.search(r"<script>(.*)</script>", tpl, re.S)
    fish_js = m_script.group(1) if m_script else ""
    # 末尾の Tabs & Resize + renderOverview() を統合版ルーターへ差し替え
    cut_idx = fish_js.find("// ------------------------------------------------------------ Tabs & Resize")
    if cut_idx > 0:
        fish_js = fish_js[:cut_idx]

    json_str = json.dumps(fish_payload, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")

    full_html = INTEGRATED_TEMPLATE.replace("__BASE_CSS__", base_css) \
        .replace("__FISH_SECTIONS__", fish_sections) \
        .replace("__FISH_JS__", fish_js) \
        .replace("__PAYLOAD_JSON__", json_str)

    out_html.parent.mkdir(parents=True, exist_ok=True)
    from build_water_points import build_water_points
    build_water_points(out_html.with_name("water.html"), seaside_raw)
    if out_html.with_name("Fukushima-1F-3D.html").is_file():
        from attach_water import attach
        attach(out_html.with_name("Fukushima-1F-3D.html"),out_html.with_name("water.html"))
        full_html = full_html.replace('id="waterExplorer"', 'href="./Fukushima-1F-3D.html" target="_blank" style="color:inherit" rel="noopener">地下構造3D ↗</a><a id="waterExplorer"', 1)
    from shore import install
    full_html=install(full_html,out_html.with_name("water.html"),False)
    out_html.write_text(full_html, encoding="utf-8")
    return out_html


INTEGRATED_TEMPLATE = r"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<meta name="robots" content="noindex, nofollow, noarchive, nosnippet, noimageindex">
<meta name="googlebot" content="noindex, nofollow, noarchive, nosnippet">
<title>福島第一 統合モニタリング ダッシュボード（海側マップ・廃炉データ・魚介類）</title>
<style>
__BASE_CSS__
/* ---- Integrated Dashboard Extensions ---- */
.map-layout {
  display: grid;
  grid-template-columns: minmax(460px, 1.08fr) minmax(420px, 1fr);
  gap: 18px;
  align-items: start;
}
@media (max-width: 1180px) {
  .map-layout { grid-template-columns: 1fr; }
}
.map-box {
  position: relative;
  background: #f8fafc;
  border: 1px solid var(--border);
  border-radius: 10px;
  overflow: hidden;
  display: flex;
  justify-content: center;
  align-items: center;
}
.alps-stack-bar {
  display: flex;
  height: 28px;
  border-radius: 8px;
  overflow: hidden;
  border: 1px solid var(--border);
  margin: 6px 0 10px;
}
.alps-stack-seg {
  display: flex;
  align-items: center;
  justify-content: center;
  color: #fff;
  font-size: 0.74rem;
  font-weight: 700;
  white-space: nowrap;
  overflow: hidden;
  transition: opacity 0.15s;
}
.alps-stack-seg:hover { opacity: 0.88; }
.ext-kpi-row {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(120px, 1fr));
  gap: 8px;
  margin-bottom: 10px;
}
.nucia-badge {
  display: inline-block;
  padding: 2px 7px;
  border-radius: 999px;
  font-size: 0.72rem;
  font-weight: 700;
  white-space: nowrap;
}
.nucia-badge.nb-T { background: #fee2e2; color: #b91c1c; border: 1px solid #fca5a5; }
.nucia-badge.nb-M { background: #fef3c7; color: #b45309; border: 1px solid #fcd34d; }
.nucia-badge.nb-S { background: #dbeafe; color: #1d4ed8; border: 1px solid #93c5fd; }
.nucia-badge.nb-mail { background: #f1f5f9; color: #475569; border: 1px solid #cbd5e1; }
.st-badge { display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 0.72rem; font-weight: 700; white-space: nowrap; }
.st-ok { background: #dcfce7; color: #166534; border: 1px solid #86efac; }
.st-per { background: #e0f2fe; color: #075985; border: 1px solid #7dd3fc; }
.st-man { background: #fef3c7; color: #92400e; border: 1px solid #fcd34d; }
.st-warn { background: #fee2e2; color: #991b1b; border: 1px solid #fca5a5; }
.nucia-detail {
  margin-top: 14px;
  background: #f8fafc;
  border: 1.5px solid #93c5fd;
  border-radius: 10px;
  padding: 14px 16px;
}
.nucia-detail-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 12px;
  border-bottom: 1px solid var(--border);
  padding-bottom: 10px;
  margin-bottom: 10px;
}
.nucia-detail-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 14px;
  font-size: 0.8rem;
  color: var(--muted);
  margin-top: 4px;
}
.nucia-sec {
  margin-top: 10px;
}
.nucia-sec h4 {
  font-size: 0.83rem;
  color: #0f294a;
  margin: 0 0 4px 0;
  border-left: 3px solid #2563eb;
  padding-left: 7px;
}
.nucia-sec pre {
  margin: 0;
  white-space: pre-wrap;
  word-break: break-word;
  font-family: inherit;
  font-size: 0.83rem;
  line-height: 1.58;
  background: #fff;
  border: 1px solid #e2e8f0;
  border-radius: 6px;
  padding: 8px 10px;
  color: #1e293b;
}
.nucia-att-list {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 4px;
}
.nucia-att-list a {
  display: inline-block;
  padding: 3px 9px;
  background: #fff;
  border: 1px solid #cbd5e1;
  border-radius: 6px;
  font-size: 0.78rem;
  color: #1d4ed8;
  text-decoration: none;
}
.nucia-att-list a:hover { background: #eff6ff; border-color: #3b82f6; }
tr.trb-selected td { background: #eff6ff !important; }
.map-svg {
  width: auto;
  max-width: 100%;
  max-height: 600px;
  height: auto;
  display: block;
  user-select: none;
}
.pin-g { cursor: pointer; }
.pin-g:hover .pin-dot { stroke: #0f172a; stroke-width: 2.8; }
.pin-g.selected .pin-dot { stroke: #facc15; stroke-width: 3.6; }
.pin-label {
  font-size: 10px;
  font-weight: 700;
  fill: #0f172a;
  paint-order: stroke;
  stroke: rgba(255,255,255,0.95);
  stroke-width: 3.2px;
  pointer-events: none;
}
.colorbar {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 0.78rem;
  color: var(--muted);
  margin-top: 8px;
  flex-wrap: wrap;
}
.cb-grad {
  width: 150px;
  height: 10px;
  border-radius: 5px;
  background: linear-gradient(90deg, #2563eb 0%, #10b981 35%, #f59e0b 68%, #dc2626 100%);
  border: 1px solid #cbd5e1;
}
.pill-row {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-bottom: 10px;
}
.pill {
  border: 1px solid #cbd5e1;
  background: #fff;
  color: var(--text);
  border-radius: 999px;
  padding: 4px 11px;
  font-size: 0.8rem;
  font-weight: 600;
  cursor: pointer;
}
.pill:hover { background: #f1f5f9; }
.pill.active { background: var(--accent); color: #fff; border-color: var(--accent); }
.mini-kpi-grid {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 8px;
  margin-bottom: 12px;
}
@media (max-width: 640px) { .mini-kpi-grid { grid-template-columns: repeat(2, 1fr); } }
.mini-kpi {
  background: var(--surface-alt);
  border: 1px solid var(--border);
  border-radius: 7px;
  padding: 8px 10px;
}
.mini-kpi .lbl { font-size: 0.73rem; color: var(--muted); font-weight: 600; }
.mini-kpi .val { font-size: 1.05rem; font-weight: 700; margin-top: 2px; font-variant-numeric: tabular-nums; }
.cat-tag {
  display: inline-block;
  padding: 1px 7px;
  border-radius: 4px;
  font-size: 0.75rem;
  font-weight: 600;
  background: #e2e8f0;
  color: #334155;
}
.cat-tag.eq { background: #dbeafe; color: #1e40af; }
.cat-tag.fire { background: #fef3c7; color: #92400e; }
.cat-tag.dev { background: #fee2e2; color: #991b1b; }
.cat-tag.inj { background: #f3e8ff; color: #6b21a8; }
/* ---- Port Leakage Tab Layout ---- */
.leak-toolbar {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 12px 16px;
  margin-bottom: 16px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.leak-bar-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 14px;
}
.leak-bar-lbl {
  font-size: 0.78rem;
  font-weight: 700;
  color: var(--muted);
  min-width: 72px;
}
.leak-pills {
  display: inline-flex;
  flex-wrap: wrap;
  gap: 5px;
}
.leak-pill {
  padding: 5px 11px;
  border-radius: 999px;
  border: 1px solid var(--border);
  background: #f8fafc;
  color: #334155;
  font-size: 0.82rem;
  font-weight: 600;
  cursor: pointer;
  transition: all 0.12s ease;
}
.leak-pill:hover { background: #e2e8f0; }
.leak-pill.active {
  background: #1d4ed8;
  border-color: #1d4ed8;
  color: #ffffff;
}
.leak-step-badge {
  display: inline-block;
  background: #1e293b;
  color: #ffffff;
  font-size: 0.72rem;
  font-weight: 700;
  padding: 2px 8px;
  border-radius: 4px;
  margin-right: 8px;
  vertical-align: middle;
  letter-spacing: 0.03em;
}
.leak-eq-flow {
  display: flex;
  flex-wrap: wrap;
  align-items: stretch;
  gap: 8px;
  margin-top: 4px;
}
.leak-eq-box {
  flex: 1 1 200px;
  background: #f8fafc;
  border: 1px solid var(--border);
  border-top: 4px solid #1d4ed8;
  border-radius: 8px;
  padding: 11px 14px;
}
.leak-eq-box.c-total { border-top-color: #1d4ed8; background: #eff6ff; }
.leak-eq-box.c-drain { border-top-color: #16a34a; background: #f0fdf4; }
.leak-eq-box.c-sub   { border-top-color: #7c3aed; background: #f5f3ff; }
.leak-eq-box.c-other { border-top-color: #d97706; background: #fffbeb; }
.leak-eq-title { font-size: 0.78rem; font-weight: 700; color: #334155; }
.leak-eq-val { font-size: 1.25rem; font-weight: 800; color: #0f172a; margin: 4px 0 3px; font-variant-numeric: tabular-nums; }
.leak-eq-sub { font-size: 0.75rem; color: #475569; line-height: 1.45; }
.leak-eq-op {
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 1.35rem;
  font-weight: 800;
  color: #64748b;
  padding: 0 2px;
}
.leak-share-wrap {
  margin-top: 12px;
  padding-top: 10px;
  border-top: 1px dashed var(--border);
}
.leak-share-bar {
  display: flex;
  height: 24px;
  border-radius: 6px;
  overflow: hidden;
  background: #e2e8f0;
  margin: 6px 0;
}
.leak-share-seg {
  display: flex;
  align-items: center;
  justify-content: center;
  color: #ffffff;
  font-size: 0.74rem;
  font-weight: 700;
  white-space: nowrap;
  overflow: hidden;
  padding: 0 4px;
}
.leak-callout {
  margin-top: 10px;
  padding: 10px 13px;
  background: #f8fafc;
  border-left: 4px solid #1d4ed8;
  border-radius: 0 6px 6px 0;
  font-size: 0.84rem;
  line-height: 1.65;
  color: #1e293b;
}
.leak-callout.warn { background: #fffbeb; border-left-color: #d97706; }
.leak-drain-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.55fr) minmax(300px, 1fr);
  gap: 18px;
  align-items: start;
}
@media (max-width: 1120px) { .leak-drain-grid { grid-template-columns: 1fr; } }
.leak-details {
  border: 1px solid var(--border);
  border-radius: 10px;
  background: var(--surface);
  padding: 12px 16px;
}
.leak-details > summary {
  cursor: pointer;
  font-weight: 700;
  font-size: 0.92rem;
  color: #0f172a;
  list-style: none;
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.leak-details > summary::after { content: "▼ 詳しく見る"; font-size: 0.78rem; color: #1d4ed8; font-weight: 600; }
.leak-details[open] > summary::after { content: "▲ 閉じる"; }
.sec-band {
  font-size: 0.92rem;
  font-weight: 700;
  color: #0e3b43;
  border-left: 4px solid #086b64;
  padding: 2px 0 2px 10px;
  margin: 18px 0 10px;
  letter-spacing: 0.02em;
}
.sec-band:first-of-type { margin-top: 6px; }
.subtab-bar {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  background: #ffffff;
  border: 1px solid #d2e0e0;
  border-radius: 10px;
  padding: 8px 12px;
  margin-bottom: 14px;
  align-items: center;
}
.subtab-btn {
  padding: 6px 14px;
  border-radius: 999px;
  border: 1px solid #cbdce0;
  background: #f4f8f8;
  color: #1f4b56;
  font-size: 0.83rem;
  font-weight: 600;
  cursor: pointer;
}
.subtab-btn:hover { background: #e3f3ef; border-color: #086b64; color: #086b64; }
.subtab-btn.active { background: #086b64; border-color: #086b64; color: #ffffff; }
.detail-tools-bar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  background: #eef6f5;
  border: 1px solid #c4deda;
  border-radius: 10px;
  padding: 10px 14px;
  margin-top: 14px;
}
.detail-tools-bar .dt-lbl {
  font-size: 0.8rem;
  font-weight: 700;
  color: #0d4b4a;
  margin-right: 4px;
}
.detail-tools-bar a, .detail-tools-bar button {
  font-size: 0.8rem !important;
  padding: 6px 11px !important;
  border-radius: 6px !important;
  line-height: 1.3;
  white-space: nowrap;
  text-decoration: none;
  border: 1px solid #9cc7c1 !important;
  color: #0f3f45;
  background: #ffffff;
}
.detail-tools-bar a:hover, .detail-tools-bar button:hover {
  background: #086b64 !important;
  color: #ffffff !important;
  border-color: #086b64 !important;
}
.st-span-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 10px;
  font-size: 0.78rem;
  color: #334155;
  background: #f1f5f9;
  border: 1px solid #cbd5e1;
  border-radius: 7px;
  padding: 5px 10px;
  margin-bottom: 8px;
}
.st-span-tag {
  display: inline-block;
  font-size: 0.72rem;
  font-weight: 700;
  padding: 1px 7px;
  border-radius: 999px;
  background: #dbeafe;
  color: #1e40af;
}
.st-span-tag.new { background: #dcfce7; color: #166534; }
.st-span-tag.csv { background: #fef3c7; color: #92400e; }
.st-span-tag.old { background: #e2e8f0; color: #475569; }
</style>
</head>
<body>
<header>
  <div class="head-top">
    <h1>福島第一原子力発電所 統合モニタリング ダッシュボード</h1>
    <div class="head-meta" id="headMeta"></div>
  </div>
  <nav class="tabs" aria-label="ダッシュボード区分">
    <button class="tab-btn active" data-tab="seaside_map">海側マップ・水質</button>
    <button class="tab-btn" data-tab="port_leakage">港湾収支・漏洩推計</button>
    <button class="tab-btn" data-tab="water_alps">汚染水・ALPS・廃棄物</button>
    <button class="tab-btn" data-tab="plant_ops">設備・線量・トラブル</button>
    <button class="tab-btn" data-tab="biota">魚介類・海藻</button>
    <button class="tab-btn" data-tab="sources">出典・更新状況</button>
  </nav>
</header>

<main>
  <!-- TAB 0: SEA-SIDE SAMPLING MAP -->
  <section id="tab-seaside_map" class="panel active">
    <div class="controls">
      <div class="ctrl-group">
        <label>マップ範囲</label>
        <button class="btn active-toggle" id="mapViewPort">港湾・防波堤・遮水壁前</button>
        <button class="btn" id="mapViewWells">護岸観測孔（拡大図）</button>
        <button class="btn" id="mapViewSite">構内排水路</button>
        <button class="btn" id="mapViewNear">近傍 2〜3km</button>
        <button class="btn" id="mapViewWide">沿岸20km広域</button>
      </div>
      <div class="ctrl-group">
        <label>表示レイヤ</label>
        <select id="mapLayer">
          <option value="all">すべて表示</option>
          <option value="seawater">海水（表層）のみ</option>
          <option value="seawater_btm">海水（底層）のみ</option>
          <option value="drain">構内排水路のみ</option>
          <option value="well">護岸地下水観測孔のみ</option>
          <option value="seabed">海底土のみ</option>
          <option value="biota">魚介類・海藻類のみ</option>
        </select>
      </div>
      <div class="ctrl-group">
        <label>色分け核種</label>
        <select id="mapNuc">
          <option value="Cs-137">Cs-137 (Bq/L・kg)</option>
          <option value="H-3">H-3 トリチウム (Bq/L)</option>
          <option value="全β">全β放射能 (Bq/L)</option>
          <option value="Sr-90">Sr-90 (Bq/L・kg)</option>
        </select>
      </div>
      <div class="ctrl-group">
        <label>色分け指標</label>
        <select id="mapStat">
          <option value="recent_max">直近1年の最大値</option>
          <option value="latest">最新値</option>
          <option value="all_max">全期間の最大値</option>
        </select>
        <label style="margin-left:6px;cursor:pointer"><input type="checkbox" id="mapShowLegacy"> 廃止孔(2013-14)も表示</label>
      </div>
    </div>
    <div class="pill-row" id="mapAlertBar" style="margin-bottom:12px"></div>

    <div class="map-layout">
      <!-- Left: Interactive Map -->
      <div class="card" style="margin-bottom:0">
        <div class="card-head">
          <h2 id="mapTitle">港湾・防波堤先端・護岸拡大マップ（東電公式位置図）</h2>
          <span style="font-size:0.78rem;color:var(--muted)">地点ピンをクリックすると右側に推移グラフを表示</span>
        </div>
        <div class="map-box">
          <svg id="mapSvg" class="map-svg" viewBox="0 0 900 622"></svg>
        </div>
        <div class="colorbar">
          <span>濃度（対数カラー）:</span>
          <span>低</span><span class="cb-grad"></span><span>高</span>
          <span class="legend-item"><span class="swatch circle" style="background:#94a3b8"></span>ND / 検出限界未満のみ</span>
          <span class="legend-item"><span class="swatch circle" style="background:#cbd5e1;border:1px dashed #64748b"></span>該当核種データなし</span>
        </div>
        <p class="src-line">出典: <a href="https://www.tepco.co.jp/decommission/data/daily_analysis/index-j.html" target="_blank" rel="noopener">東京電力 公式位置図（港湾・2tb-east護岸観測孔・排水路・近傍2〜3km・沿岸20km）＋ 日々の放射性物質の分析結果CSV / 過去PDF</a></p>
      </div>

      <!-- Right: Selected Station Time-Series Inspector -->
      <div class="card" style="margin-bottom:0">
        <div class="card-head">
          <h2 id="stTitle">地点を選択してください</h2>
          <div class="ctrl-group">
            <button class="btn active-toggle" id="stScaleBtn" data-log="1">対数軸 (Log)</button>
            <button class="btn" onclick="saveCanvasPng('stChart','station_trend.png')">PNG保存</button>
            <button class="btn primary" id="stCsvBtn">地点CSV</button>
          </div>
        </div>
        <div class="pill-row" id="stMediaPills"></div>
        <div class="st-span-bar" id="stSpanBar"></div>
        <div class="controls" style="padding:7px 10px;margin-bottom:10px">
          <div class="ctrl-group"><label>核種</label><select id="stNucSel"></select></div>
          <div class="ctrl-group"><label>比較地点</label><select id="stCompareSel"></select></div>
          <div class="ctrl-group"><label style="cursor:pointer"><input type="checkbox" id="stRefChk" checked> 基準線表示</label></div>
          <div class="ctrl-group" id="stBtmOverlayWrap" style="display:none"><label style="cursor:pointer;color:#0f766e;font-weight:700"><input type="checkbox" id="stBtmOverlayChk"> 表層 vs 底層 重ね比較</label></div>
        </div>
        <div class="mini-kpi-grid" id="stKpis"></div>
        <div class="chart-wrap" style="height:325px"><canvas id="stChart" class="chart-cv"></canvas></div>
        <div class="legend" id="stLegend"></div>
        <p class="note-line" id="stNote"></p>
        <p class="src-line" id="stSrcLine"></p>
      </div>
    </div>

    <div class="card" style="margin-top:18px">
      <div class="card-head">
        <h2>海側サンプリング全地点サマリー（行クリックでマップ＆グラフ表示）</h2>
        <div class="ctrl-group">
          <input type="text" id="mapTblSearch" placeholder="地点名・T-S4・No.1・排水路で検索" style="width:220px">
          <button class="btn" id="mapTblCsvBtn">一覧CSV</button>
        </div>
      </div>
      <div class="tbl-wrap"><table id="mapStationTable"></table></div>
      <p class="src-line">出典: <a href="https://www.tepco.co.jp/decommission/data/daily_analysis/index-j.html" target="_blank" rel="noopener">東京電力「日々の放射性物質の分析結果」CSV（2015〜最新）</a>・2tb-east過去PDF（2013〜2019）・構内排水路PDF（2018〜2019）・魚介類/海藻類公表PDF</p>
    </div>
  </section>

  <!-- TAB 0B: PORT LEAKAGE ESTIMATION & REVERSE PATHWAY ATTRIBUTION -->
  <section id="tab-port_leakage" class="panel">
    <div class="ref-basis">港湾8区画・0.44/日 ｜ 図の上下端はNDを0・検出限界とした比較。半値の基準値、外海補正、経路別の試算は共通画面で確認できます。<button onclick="showShore(true)">共通収支を開く</button></div>
    <!-- Unified Top Control Bar -->
    <div class="leak-toolbar">
      <div class="leak-bar-row">
        <span class="leak-bar-lbl">① 対象核種</span>
        <div class="leak-pills" id="leakNucPills">
          <button class="leak-pill active" data-val="H-3">H-3（トリチウム）</button>
          <button class="leak-pill" data-val="Cs-137">Cs-137（セシウム137）</button>
          <button class="leak-pill" data-val="全β">全β（※天然K-40含む）</button>
          <button class="leak-pill" data-val="Cs-134">Cs-134（参考・2018以降ND）</button>
        </div>
        <span class="leak-bar-lbl" style="margin-left:10px">② 基準手法</span>
        <div class="leak-pills" id="leakBaseModelPills">
          <button class="leak-pill active" data-val="vor">町田らボロノイ法（8地点）</button>
          <button class="leak-pill" data-val="cnic">CNIC簡易法（港湾内西側）</button>
        </div>
      </div>
      <div class="leak-bar-row">
        <span class="leak-bar-lbl">③ 集計時期</span>
        <div class="leak-pills" id="leakScopePills">
          <button class="leak-pill active" data-val="avg12">直近12か月平均</button>
          <button class="leak-pill" data-val="latest">最新確定月</button>
          <button class="leak-pill" data-val="2023-05">2023年5月（CNIC検証月）</button>
        </div>
        <select id="leakCustomYmSel" style="font-size:0.8rem;padding:4px 8px"></select>
        <span class="leak-bar-lbl" style="margin-left:10px">④ グラフ期間</span>
        <div class="leak-pills" id="leakPeriodPills">
          <button class="leak-pill" data-val="all">全期間（2013/6〜）</button>
          <button class="leak-pill active" data-val="post_wall">遮水壁閉合後（2015/11〜）</button>
          <button class="leak-pill" data-val="last5y">直近5年</button>
          <button class="leak-pill" data-val="last2y">直近2年</button>
        </div>
        <div class="leak-pills" id="leakScalePills" style="margin-left:auto">
          <button class="leak-pill active" data-val="lin">線形（0基準）</button>
          <button class="leak-pill" data-val="log">対数（Log）</button>
        </div>
      </div>
    </div>

    <!-- Visual Equation Summary Card -->
    <div class="card" style="margin-bottom:16px">
      <div class="card-head" style="margin-bottom:8px">
        <h2 id="leakEqHeading"><span class="leak-step-badge">全体像</span>専用港からの漏洩量と経路別逆算（直近12か月平均・月次）</h2>
        <div class="ctrl-group">
          <button class="btn" id="leakAllCsvBtn">全月次推計CSV</button>
        </div>
      </div>
      <div class="leak-eq-flow" id="leakEqFlow"></div>
      <div class="leak-share-wrap" id="leakShareWrap"></div>
      <div class="leak-callout" id="leakCallout"></div>
    </div>

    <!-- STEP 1: Full-width Port Leakage 2-Method Comparison -->
    <div class="card" style="margin-bottom:16px">
      <div class="card-head">
        <h2 id="leakMainTitle"><span class="leak-step-badge">STEP 1</span>専用港への放射性物質漏洩量 推計推移（2手法比較・月次）</h2>
        <div class="ctrl-group">
          <div class="leak-pills" id="leakMethodPills">
            <button class="leak-pill active" data-val="both">両手法を比較</button>
            <button class="leak-pill" data-val="vor">町田らボロノイ法</button>
            <button class="leak-pill" data-val="cnic">CNIC簡易法</button>
          </div>
          <button class="btn" onclick="saveCanvasPng('leakMainChart','port_leakage_estimation.png')">PNG保存</button>
          <button class="btn primary" id="leakMainCsvBtn">CSV</button>
        </div>
      </div>
      <div class="chart-wrap"><canvas id="leakMainChart" style="height:350px"></canvas></div>
      <div class="legend" id="leakMainLegend"></div>
      <p class="note-line" id="leakMainNote"></p>
      <p class="src-line">推計手法: 原子力資料情報室 CNIC BRIEF（2023年8月）／ 町田昌彦ほか（2022）日本原子力学会和文論文誌 Vol.21 No.1 pp.33-49（doi:10.3327/taesj.J20.036）｜ 一次データ: 東京電力「日々の分析結果」港湾内海水CSV・2tb-east過去PDF</p>
    </div>

    <!-- STEP 2: Full-width Pathway Decomposition & Reverse Calculation -->
    <div class="card" style="margin-bottom:16px">
      <div class="card-head">
        <h2 id="leakDecompTitle"><span class="leak-step-badge">STEP 2</span>経路別の分解 ＆「その他経路」逆算推移（2015/5〜最新）</h2>
        <div class="ctrl-group">
          <div class="leak-pills" id="leakDecompModelPills">
            <button class="leak-pill active" data-val="vor">ボロノイ基準</button>
            <button class="leak-pill" data-val="cnic">CNIC基準</button>
          </div>
          <div class="leak-pills" id="leakDecompPills">
            <button class="leak-pill active" data-val="balance">全体収支（漏洩 vs 排水路＋サブドレン vs その他）</button>
            <button class="leak-pill" data-val="other_only">その他経路のみ（2手法比較）</button>
            <button class="leak-pill" data-val="yearly">年次合計（棒グラフ）</button>
          </div>
          <button class="btn" onclick="saveCanvasPng('leakDecompChart','port_leakage_pathways.png')">PNG保存</button>
          <button class="btn primary" id="leakDecompCsvBtn">CSV</button>
        </div>
      </div>
      <div class="chart-wrap"><canvas id="leakDecompChart" style="height:330px"></canvas></div>
      <div class="legend" id="leakDecompLegend"></div>
      <p class="note-line" id="leakDecompNote"></p>
      <p class="src-line">出典: 東京電力 構内排水路 週次確定流量PDF（2015/5〜最新）・サブドレン等排水実績・港湾内海水モニタリングより逆算</p>
    </div>

    <!-- STEP 3: Drainage Channels Time Series + Live Channel Breakdown Table -->
    <div class="card" style="margin-bottom:16px">
      <div class="card-head">
        <h2 id="leakDrainChTitle"><span class="leak-step-badge">STEP 3</span>構内排水路 チャンネル別放出量（港湾内流入＋港湾外参考）</h2>
        <div class="ctrl-group">
          <div class="leak-pills" id="leakDrainBoundPills">
            <button class="leak-pill active" data-val="max">上限（ND=検出限界値）</button>
            <button class="leak-pill" data-val="min">下限（ND=0）</button>
          </div>
          <button class="btn" onclick="saveCanvasPng('leakDrainChChart','drainage_channel_release.png')">PNG保存</button>
          <button class="btn primary" id="leakDrainChCsvBtn">CSV</button>
        </div>
      </div>
      <div class="leak-drain-grid">
        <div>
          <div class="chart-wrap"><canvas id="leakDrainChChart" style="height:300px"></canvas></div>
          <div class="legend" id="leakDrainChLegend"></div>
          <p class="note-line" id="leakDrainChNote"></p>
        </div>
        <div>
          <h3 id="leakDrainTblTitle" style="margin:0 0 8px;font-size:0.86rem;color:#0f172a">排水路チャンネル別内訳</h3>
          <div class="tbl-wrap"><table id="leakDrainChTable"></table></div>
          <p class="note-line" style="margin-top:6px">※ 港湾内流入（K・A・物揚場・C/BC・D）のみが専用港収支の対象。Dは2022年8月30日から港内。5/6号機排水路および地下水バイパスは港湾外へ直接放出。</p>
        </div>
      </div>
      <p class="src-line">出典: 東京電力「構内排水路のサンプリングデータ」週次確定流量PDF（流量 m³/秒 × 濃度 Bq/L × 86,400 × 1,000）。付替時期は町田ら(2022) Table 2に準拠</p>
    </div>

    <!-- STEP 4: CNIC Table 1 Style Multi-Pathway Comparison -->
    <div class="card" style="margin-bottom:16px">
      <div class="card-head">
        <h2 id="leakSummaryTitle"><span class="leak-step-badge">STEP 4</span>福島第一原発 経路別 放射性物質放出量 総合比較表（CNIC表1形式・月次）</h2>
        <div class="ctrl-group">
          <button class="btn primary" id="leakSummaryCsvBtn">比較表CSV</button>
        </div>
      </div>
      <div class="tbl-wrap"><table id="leakSummaryTable"></table></div>
      <p class="note-line" id="leakSummaryNote" style="margin-top:8px"></p>
      <p class="src-line">出典: 東京電力 港湾内海水・構内排水路確定流量・サブドレン/地下水バイパス実績・建屋大気放出評価・ALPS処理水放出実績（29核種排水前分析PDF）および放射線影響評価報告書（2021）</p>
    </div>

    <!-- STEP 5: Collapsible Methodology & Voronoi Calibration -->
    <details class="leak-details">
      <summary>推計手法・数式・ボロノイ8セル容積較正・解釈上の留意点（CNIC 2023 ／ 町田ら 2022）</summary>
      <div class="split-2" style="margin-top:14px">
        <div style="font-size:0.83rem;line-height:1.7;color:#334155">
          <h3 style="margin:0 0 6px;font-size:0.9rem;color:#0f172a">① 2つの専用港漏洩量 推計モデル</h3>
          <ul style="margin:0 0 10px;padding-left:18px">
            <li><b>手法1（CNIC簡易法・2023年8月）</b>：代表地点「<b>港湾内西側</b>」の月平均濃度を使用。専用港面積 <code>254,000 m²</code>、水深（高位 <code>6.0 m</code>／下位 <code>5.5 m</code>）、外洋交換率 <code>0.44 /日</code>（Kanda 2013）、月次換算 <code>30日</code> を乗算。高位は検出値のみ平均、下位はND＝検出限界値置換平均（2023年5月検証値：Cs-137 70〜96億・全β 2,500〜2,900億・H-3 430〜530億 Bq/月と一致）。</li>
            <li><b>手法2（町田ら ボロノイ分割法・2022年）</b>：1〜4号機取水口開渠部（シルトフェンス内側）を除く1F専用港Target Areaを<b>8地点</b>でボロノイ分割し、各地点の月平均濃度×セル海水容積の総和（港湾内インベントリー）に <code>0.44 /日 × 月実日数</code> を乗算。NDは<b>上限（検出限界値）</b>と<b>下限（0）</b>の2値で幅を評価。2023年7月の6号機取水口前→5号機取水口前への移設を自動継承（論文Table 1の2015〜2020年122点に対する中央誤差 <b>1.5%</b>［上限］／<b>2.4%</b>［下限］）。</li>
            <li><b>経路別逆算（排水路＋サブドレン vs その他経路）</b>：毎週公表される東電「構内排水路」確定流量PDFから日次流量（<code>m³/秒</code>）を取得し、港湾内へ流入する排水路（物揚場・BC・C［2014/6〜］・K［2015/4〜］・A［2018/3〜］・D［2022/8/30〜］）の放出量（<code>濃度×流量×86,400×1,000</code>）を積算。H-3については港湾内排水であるサブドレン等浄化水を加算し、専用港漏洩量推計との差分を<b>「その他経路（護岸地下水浸透・海底土再懸濁・未確認経路等）」</b>として逆算。</li>
          </ul>
          <h3 style="margin:8px 0 6px;font-size:0.9rem;color:#0f172a">② 解釈上の重要な留意点</h3>
          <ul style="margin:0;padding-left:18px">
            <li><b>全β（全ベータ）に含まれる天然K-40</b>：海水には天然放射性核種カリウム40（K-40）が約 <b>12 Bq/L</b> 含まれるため、海水全β測定値（約13〜15 Bq/L → 推計約2,500〜2,900億 Bq/月）および「その他経路」には天然K-40の寄与が大きく含まれます。</li>
            <li><b>Cs-134の2018年9月以降の扱い</b>：Cs-134は半減期約2年のため減衰し、港湾内西側では2018年9月以降すべてND（検出0件）です。CNIC下位推計（約55〜65億 Bq/月）は検出限界値を代入した値であり、実態は下限参考（ND=0）との間にあります。</li>
            <li><b>H-3の逆算下限が負（≈0）となる月</b>：海側遮水壁閉合（2015/10）以降、乾季等では港湾内の複数地点がH-3検出限界未満（ND）となり、ボロノイ下限（ND=0）が既知流入（排水路＋サブドレン）を下回ることがあります。これは下限ベースでは未確認経路の寄与が小さく、既知経路で概ね説明可能であることを示します（町田ら Fig.6 と整合）。</li>
            <li><b>外洋交換率（0.44 /日）の前提</b>：事故初期の減衰実測値（Kanda 2013）を定数適用しており、防波堤補修後の閉鎖性向上（過大側）や豪雨時の淡水流出増（過小側）による変動幅を含みます。</li>
          </ul>
        </div>
        <div>
          <h3 style="margin:0 0 6px;font-size:0.9rem;color:#0f172a">町田ら(2022) ボロノイ8セル海水容積（較正値）</h3>
          <div class="tbl-wrap"><table id="leakVorCellsTable"></table></div>
          <p class="note-line" style="margin-top:8px">※ 2013/6〜2015/2の未観測セルは論文Fig.3(b-c)の最近接再分配ルール（港湾中央→物揚場前、南側→東側、北側→西側）を適用。総容積 1,469,692 m³（CNIC設定 254,000 m²×5.5〜6.0m = 139.7〜152.4万 m³ と整合）。</p>
        </div>
      </div>
    </details>
    <div class="detail-tools-bar">
      <span class="dt-lbl">詳細解析・関連ツール</span>
      <a id="waterExplorer" href="./water.html" target="_blank" rel="noopener">水質・水位の時系列 ↗</a>
    </div>
  </section>

  <!-- TAB 2: WATER / ALPS / WASTE (汚染水・ALPS処理水・廃棄物・地下水対策) -->
  <section id="tab-water_alps" class="panel">
    <div class="kpi-grid" id="waterAlpsKpis"></div>

    <div class="sec-band">汚染水・滞留水・地下水対策・廃棄物</div>
    <div class="split-2">
      <div class="card">
        <div class="card-head">
          <h2>汚染水・ALPS処理水・建屋滞留水の推移（m³）</h2>
          <div class="ctrl-group">
            <button class="btn" onclick="saveCanvasPng('plWaterChart','plant_water.png')">PNG保存</button>
            <button class="btn primary" id="plWaterCsvBtn">CSV</button>
          </div>
        </div>
        <div class="chart-wrap"><canvas id="plWaterChart" class="chart-cv"></canvas></div>
        <div class="legend">
          <span class="legend-item"><span class="swatch" style="background:#0f294a"></span>総貯蔵量（タンク＋建屋）</span>
          <span class="legend-item"><span class="swatch" style="background:#1d6fd6"></span>ALPS等処理水</span>
          <span class="legend-item"><span class="swatch" style="background:#94a3b8"></span>処理水タンク容量</span>
          <span class="legend-item"><span class="swatch" style="background:#d9483b"></span>建屋滞留水合計</span>
        </div>
        <p class="src-line">出典: <a href="https://www.tepco.co.jp/decommission/information/newsrelease/watermanagement/index-j.html" target="_blank" rel="noopener">東京電力「高濃度の放射性物質を含むたまり水の貯蔵及び処理の状況について」週次公表PDF</a>（事故データ集 汚染水シート）</p>
      </div>

      <div class="card">
        <div class="card-head">
          <h2>地下水対策：排水量・建屋流入量・浪江降水量</h2>
          <div class="ctrl-group">
            <select id="plGwMode">
              <option value="gwd">建屋への地下水流入①・ドレン移送②・合計③ (m³/日)</option>
              <option value="vol">月別排水量：サブドレン vs 地下水バイパス (m³/月)</option>
              <option value="h3">月別H-3排出量：サブドレン vs バイパス (GBq/月)</option>
              <option value="rain">月別 浪江降水量 (mm/月) — 降雨影響確認用</option>
            </select>
            <button class="btn" onclick="saveCanvasPng('plGwChart','groundwater_ops.png')">PNG保存</button>
            <button class="btn primary" id="plGwCsvBtn">CSV</button>
          </div>
        </div>
        <div class="chart-wrap"><canvas id="plGwChart" class="chart-cv"></canvas></div>
        <div class="legend" id="plGwLegend"></div>
        <p class="src-line" id="plGwSrc"></p>
      </div>
    </div>

    <div class="split-2">
      <div class="card">
        <div class="card-head">
          <h2>週次「たまり水」詳細推移（RO処理水・Sr・濃縮廃液・建屋内訳・水位）</h2>
          <div class="ctrl-group">
            <select id="plWaterDetMode">
              <option value="ro_sr_conc">RO処理水(淡水)・Sr処理水・濃縮廃液（m³）</option>
              <option value="ro_only">RO処理水（淡水）貯蔵量 vs タンク容量（1.2万m³）</option>
              <option value="bldg_all">建屋内滞留水 内訳（1〜4号機・PMB・HTI m³）</option>
              <option value="bldg_lv">建屋水位推移（2・3号機・PMB・HTI T.P.+mm）</option>
              <option value="brine">濃縮塩水 貯蔵量推移（2011〜2015年履歴）</option>
              <option value="inj_day">原子炉注水量 推移（日量 m³/日）</option>
              <option value="alps_wk">ALPS等処理水 週間増減量（m³/週）</option>
            </select>
            <button class="btn" onclick="saveCanvasPng('plWaterDetChart','weekly_water_detail.png')">PNG保存</button>
            <button class="btn primary" id="plWaterDetCsvBtn">CSV</button>
          </div>
        </div>
        <div class="ext-kpi-row" id="plWaterDetKpis"></div>
        <div class="chart-wrap" style="height:310px"><canvas id="plWaterDetChart" class="chart-cv"></canvas></div>
        <div class="legend" id="plWaterDetLegend"></div>
        <p class="note-line" id="plWaterDetNote"></p>
        <p class="src-line">出典: <a href="https://www.tepco.co.jp/decommission/information/newsrelease/watermanagement/index-j.html" target="_blank" rel="noopener">東京電力「高濃度の放射性物質を含むたまり水の貯蔵及び処理の状況について」週次公表PDF</a>（事故データ集 汚染水シート・水位計0%以上）</p>
      </div>

      <div class="card">
        <div class="card-head">
          <h2>放射性廃棄物の保管・発生推移（固体廃棄物 ＆ 水処理二次廃棄物）</h2>
          <div class="ctrl-group">
            <select id="plWasteMode">
              <option value="solid_all">固体廃棄物 合計推移（ガレキ・伐採木・使用済保護衣 m³）</option>
              <option value="rubble_brk">瓦礫類 保管区分別内訳（屋外・シート・覆土式・貯蔵庫 m³）</option>
              <option value="trees_brk">伐採木 保管区分別内訳（屋外集積・一時保管槽 m³）</option>
              <option value="sec_vessels">水処理二次廃棄物：使用済ベッセル・HIC等（本・体）</option>
              <option value="sec_sludge">水処理二次廃棄物：廃スラッジ・濃縮廃液（m³・容量線付）</option>
            </select>
            <button class="btn" onclick="saveCanvasPng('plWasteChart','waste_storage_trend.png')">PNG保存</button>
            <button class="btn primary" id="plWasteCsvBtn">CSV</button>
          </div>
        </div>
        <div class="ext-kpi-row" id="plWasteKpis"></div>
        <div class="chart-wrap" style="height:310px"><canvas id="plWasteChart" class="chart-cv"></canvas></div>
        <div class="legend" id="plWasteLegend"></div>
        <p class="note-line" id="plWasteNote"></p>
        <p class="src-line" id="plWasteSrc">出典: <a href="https://www.tepco.co.jp/decommission/information/committee/roadmap_progress/index-j.html" target="_blank" rel="noopener">東京電力 廃炉・汚染水・処理水対策チーム「ガレキ・伐採木・水処理二次廃棄物の管理状況」月次PDF</a> ＆ 週次「たまり水」PDF</p>
      </div>
    </div>

    <div class="sec-band">ALPS処理水・海洋放出・RO装置入口トリチウム</div>
    <div class="split-2">
      <div class="card">
        <div class="card-head">
          <h2>RO装置入口 トリチウム（H-3）濃度推移（2011〜最新）</h2>
          <div class="ctrl-group">
            <label style="cursor:pointer;font-size:0.78rem"><input type="checkbox" id="plRoAnnotChk" checked> 要因注記</label>
            <label style="cursor:pointer;font-size:0.78rem"><input type="checkbox" id="plRoConnChk"> 折れ線</label>
            <button class="btn" id="plRoScaleBtn" data-log="0">線形軸 (0〜)</button>
            <button class="btn" onclick="saveCanvasPng('plRoChart','ro_inlet_tritium.png')">PNG保存</button>
            <button class="btn primary" id="plRoCsvBtn">CSV</button>
          </div>
        </div>
        <div class="ext-kpi-row" id="plRoKpis"></div>
        <div class="chart-wrap" style="height:310px"><canvas id="plRoChart" class="chart-cv"></canvas></div>
        <div class="legend" id="plRoLegend"></div>
        <p class="note-line" id="plRoNote"></p>
        <p class="src-line">出典: <a href="https://www.tepco.co.jp/decommission/progress/watertreatment/images/exit.pdf" target="_blank" rel="noopener">東京電力「多核種除去設備出口の放射能濃度」(exit.pdf 28頁参考図)</a> ＋ <a href="https://www.tepco.co.jp/decommission/data/analysis/index-j.html" target="_blank" rel="noopener">月次「水処理設備の放射能濃度測定結果」(water_*.pdf)</a></p>
      </div>

      <div class="card">
        <div class="card-head">
          <h2>ALPS処理水（告示比&lt;1）vs 処理途上水（≧1）比率＆タンク収支</h2>
          <div class="ctrl-group">
            <select id="plAlpsRatioMode">
              <option value="bands">告示濃度比総和 5区分内訳（ALPS処理水 vs 処理途上水）</option>
              <option value="balance">海洋放出開始以降（2023/8〜）のタンク貯蔵・放出収支</option>
            </select>
            <button class="btn" onclick="saveCanvasPng('plAlpsRatioChart','alps_ratio.png')">PNG保存</button>
            <button class="btn primary" id="plAlpsRatioCsvBtn">CSV</button>
          </div>
        </div>
        <div class="ext-kpi-row" id="plAlpsRatioKpis"></div>
        <div id="plAlpsStackWrap"></div>
        <div class="chart-wrap" style="height:260px"><canvas id="plAlpsRatioChart" class="chart-cv"></canvas></div>
        <div class="legend" id="plAlpsRatioLegend"></div>
        <p class="note-line" id="plAlpsRatioNote"></p>
        <p class="src-line">出典: <a href="https://www.tepco.co.jp/decommission/progress/watertreatment/alpsstate/index-j.html" target="_blank" rel="noopener">東京電力 処理水ポータル「ALPS処理水等の低減状況」</a> ＆ <a href="https://www.tepco.co.jp/decommission/progress/watermanagement/purification/index-j.html" target="_blank" rel="noopener">「タンク保管状況」</a></p>
      </div>
    </div>

    <div class="card">
      <div class="card-head">
        <h2>ALPS処理水 海洋放出実績（回次別）</h2>
        <div class="ctrl-group">
          <select id="plDisMetric">
            <option value="tritium">トリチウム総量（兆Bq）</option>
            <option value="max3km">3km以内最大濃度（Bq/L）</option>
            <option value="vol">放出量（m³）</option>
          </select>
          <button class="btn" onclick="saveCanvasPng('plDisChart','alps_discharge.png')">PNG保存</button>
          <button class="btn primary" id="plDisCsvBtn">CSV</button>
        </div>
      </div>
      <div class="chart-wrap"><canvas id="plDisChart" class="chart-cv"></canvas></div>
      <div class="legend" id="plDisLegend"></div>
      <p class="src-line">出典: <a href="https://www.tepco.co.jp/decommission/progress/watertreatment/performance_of_discharges/index-j.html" target="_blank" rel="noopener">東京電力 処理水ポータル「ALPS処理水 放出実績」</a></p>
    </div>

    <div class="card">
      <div class="card-head">
        <h2>ALPS処理水 海洋放出 トリチウム以外の放射性物質（回次別・累計）</h2>
        <div class="ctrl-group">
          <select id="plAlpsNucSel">
            <option value="C-14">C-14（炭素14）</option>
            <option value="Tc-99">Tc-99（テクネチウム99）</option>
            <option value="I-129">I-129（ヨウ素129）</option>
            <option value="Sr-90">Sr-90（ストロンチウム90）</option>
            <option value="Y-90">Y-90（イットリウム90）</option>
            <option value="Co-60">Co-60（コバルト60）</option>
            <option value="Cs-137">Cs-137（セシウム137）</option>
            <option value="Sb-125">Sb-125（アンチモン125）</option>
            <option value="Te-125m">Te-125m（テルル125m）</option>
            <option value="ratio_sum">告示濃度比総和（規制基準 &lt; 1）</option>
          </select>
          <select id="plAlpsNucMetric">
            <option value="bq">回次別 放出量（万Bq）</option>
            <option value="cum">累計放出量 推移（億Bq）</option>
            <option value="bql">排水前 濃度（Bq/L）</option>
          </select>
          <button class="btn" onclick="saveCanvasPng('plAlpsNucChart','alps_non_tritium_nuclides.png')">PNG保存</button>
          <button class="btn primary" id="plAlpsNucCsvBtn">回次別CSV</button>
          <button class="btn" id="plAlpsNucTotCsvBtn">累計表CSV</button>
        </div>
      </div>
      <div class="split-2">
        <div>
          <div class="ext-kpi-row" id="plAlpsNucKpis"></div>
          <div class="chart-wrap" style="height:310px"><canvas id="plAlpsNucChart" class="chart-cv"></canvas></div>
          <div class="legend" id="plAlpsNucLegend"></div>
          <p class="note-line" id="plAlpsNucNote"></p>
        </div>
        <div>
          <div style="font-size:0.84rem;font-weight:700;color:var(--primary);margin-bottom:6px">検出核種別 累計放出量一覧（行クリックで左グラフを切替）</div>
          <div class="tbl-wrap" style="max-height:390px"><table id="plAlpsNucTable"></table></div>
        </div>
      </div>
      <p class="src-line">出典: <a href="https://www.tepco.co.jp/decommission/progress/watertreatment/performance_of_discharges/index-j.html" target="_blank" rel="noopener">東京電力 処理水ポータル「ALPS処理水 放出実績」</a> ＆ 各回「測定・確認用タンク水の排水前分析結果（29核種）」PDF（放出量 m³ × 排水前分析値 Bq/L で算出）</p>
    </div>
  </section>

  <!-- TAB 3: PLANT OPS / DOSE / DRAINAGE / INCIDENTS (設備・線量・トラブル) -->
  <section id="tab-plant_ops" class="panel">
    <div class="kpi-grid" id="plantOpsKpis"></div>

    <div class="sec-band">原子炉設備・敷地境界線量・大気放出・構内排水路</div>
    <div class="split-2">
      <div class="card">
        <div class="card-head">
          <h2>1〜3号機 格納容器(PCV)温度・RPV温度・原子炉注水量（2012〜最新）</h2>
          <div class="ctrl-group">
            <select id="plReactorMode">
              <option value="pcv">PCV（格納容器）温度（℃）</option>
              <option value="rpv">RPV（圧力容器底部）温度（℃）</option>
              <option value="inj">合計炉注水流量（m³/h）</option>
            </select>
            <button class="btn" onclick="saveCanvasPng('plReactorChart','reactor_pcv_inj.png')">PNG保存</button>
            <button class="btn primary" id="plReaCsvBtn">CSV</button>
          </div>
        </div>
        <div class="ext-kpi-row" id="plReactorKpis"></div>
        <div class="chart-wrap" style="height:290px"><canvas id="plReactorChart" class="chart-cv"></canvas></div>
        <div class="legend" id="plReactorLegend"></div>
        <p class="note-line" id="plReactorNote"></p>
        <p class="src-line">出典: <a href="https://www.tepco.co.jp/decommission/data/plant_data/archive/index-j.html" target="_blank" rel="noopener">東京電力「プラント関連パラメータ」（1時間・6時間データアーカイブCSV、週次中央値）</a></p>
      </div>

      <div class="card">
        <div class="card-head">
          <h2>敷地境界モニタリングポスト（MP-1〜MP-8）空間線量率（2012〜最新）</h2>
          <div class="ctrl-group">
            <select id="plMpGroup">
              <option value="all">全8ポスト (MP-1〜8)</option>
              <option value="high">高線量側 (MP-3,4,5,8)</option>
              <option value="low">低線量側 (MP-1,2,6,7)</option>
            </select>
            <button class="btn active-toggle" id="plMpScaleBtn" data-log="1">対数軸 (Log)</button>
            <button class="btn" onclick="saveCanvasPng('plMpChart','monitoring_post.png')">PNG保存</button>
            <button class="btn primary" id="plMpCsvBtn">CSV</button>
          </div>
        </div>
        <div class="ext-kpi-row" id="plMpKpis"></div>
        <div class="chart-wrap" style="height:290px"><canvas id="plMpChart" class="chart-cv"></canvas></div>
        <div class="legend" id="plMpLegend"></div>
        <p class="note-line" id="plMpNote"></p>
        <p class="src-line">出典: <a href="https://www.tepco.co.jp/decommission/data/monitoring/monitoring_post/index-j.html" target="_blank" rel="noopener">東京電力「福島第一原子力発電所モニタリングポスト計測結果」CSV（月2回代表日平均）</a></p>
      </div>
    </div>

    <div class="split-2">
      <div class="card">
        <div class="card-head">
          <h2>1〜4号機 原子炉建屋からの大気への放射性物質放出量（Bq/時）</h2>
          <div class="ctrl-group">
            <select id="plAirMode">
              <option value="all">全号機（1〜4号）＋ 合計</option>
              <option value="total">1〜4号機合計のみ</option>
              <option value="units">1〜4号機 個別のみ</option>
            </select>
            <button class="btn active-toggle" id="plAirScaleBtn" data-log="1">対数軸 (Log)</button>
            <button class="btn" onclick="saveCanvasPng('plAirChart','air_release.png')">PNG保存</button>
            <button class="btn primary" id="plAirCsvBtn">CSV</button>
          </div>
        </div>
        <div class="ext-kpi-row" id="plAirKpis"></div>
        <div class="chart-wrap" style="height:310px"><canvas id="plAirChart" class="chart-cv"></canvas></div>
        <div class="legend" id="plAirLegend"></div>
        <p class="note-line" id="plAirNote"></p>
        <p class="src-line">出典: <a href="https://www.tepco.co.jp/decommission/information/committee/roadmap_progress/index-j.html" target="_blank" rel="noopener">東京電力「福島第一原子力発電所 原子炉建屋からの追加的放出量の評価結果」月次公表資料</a></p>
      </div>

      <div class="card">
        <div class="card-head">
          <h2>構内排水路 7地点の月別推移比較（Bq/L）</h2>
          <div class="ctrl-group">
            <select id="plDrainTarget">
              <option value="all">全7排水路</option>
              <option value="drain_K">K排水路のみ</option>
              <option value="drain_A">A排水路のみ</option>
              <option value="drain_mono">物揚場排水路のみ</option>
              <option value="drain_BC">BC排水路のみ</option>
              <option value="drain_C">C排水路のみ</option>
              <option value="drain_D">D排水路のみ</option>
              <option value="drain_56">5・6号機排水路のみ</option>
            </select>
            <select id="plDrainNuc">
              <option value="Cs-137">Cs-137</option>
              <option value="全β">全β</option>
              <option value="H-3">H-3 (トリチウム)</option>
            </select>
            <select id="plDrainAgg">
              <option value="both">下限(0)＋上限(DL) 併記</option>
              <option value="nd0_mean">下限平均 (ND=0)</option>
              <option value="dl_mean">上限平均 (ND=検出限界)</option>
              <option value="det_mean">検出値のみの平均</option>
              <option value="max">月最大値</option>
              <option value="det_rate">検出率（%）</option>
            </select>
            <button class="btn active-toggle" id="plDrainScaleBtn" data-log="1">対数軸 (Log)</button>
            <button class="btn" onclick="saveCanvasPng('plDrainChart','drainage_monthly.png')">PNG保存</button>
            <button class="btn primary" id="plDrainCsvBtn">CSV</button>
          </div>
        </div>
        <div class="chart-wrap" style="height:310px"><canvas id="plDrainChart" class="chart-cv"></canvas></div>
        <div class="legend" id="plDrainLegend"></div>
        <p class="src-line">出典: <a href="https://www.tepco.co.jp/decommission/data/daily_analysis/drainage_channel/index-j.html" target="_blank" rel="noopener">東京電力「日々の放射性物質の分析結果（構内排水路）」CSV</a> ＋ 構内排水路分析結果PDF（2018〜2019年補完）</p>
      </div>
    </div>

    <div class="sec-band">作業員・被ばく・不適合・トラブル事案（NUCIA・一斉メール）</div>
    <div class="card">
      <div class="card-head">
        <h2>平日1日あたり平均作業員数・年度別被ばく線量・不適合・NUCIA年次推移</h2>
        <div class="ctrl-group">
          <select id="plWorkMode">
            <option value="workers">月別 平均作業員数（人/日）</option>
            <option value="exp_avg">年度別 平均被ばく線量（mSv）</option>
            <option value="exp_max">年度別 最大被ばく線量（mSv）</option>
            <option value="futeki">四半期別 不適合件数（旧G区分＋新CAQ区分）</option>
            <option value="nucia_yr">年別 NUCIA登録件数（T:トラブル / M:保全品質 / S:その他）</option>
          </select>
          <button class="btn" onclick="saveCanvasPng('plWorkChart','workers_exposure.png')">PNG保存</button>
          <button class="btn primary" id="plWorkCsvBtn">CSV</button>
        </div>
      </div>
      <div class="chart-wrap" style="height:300px"><canvas id="plWorkChart" class="chart-cv"></canvas></div>
      <div class="legend" id="plWorkLegend"></div>
      <p class="src-line" id="plWorkSrc"></p>
    </div>

    <div class="card">
      <div class="card-head">
        <h2>トラブル・一斉メール・NUCIA事案一覧（行クリックで詳細全文表示）</h2>
        <div class="ctrl-group">
          <select id="plTrbSource">
            <option value="all">すべて（NUCIA＋一斉メール）</option>
            <option value="nucia_all">NUCIAのみ（全区分 T/M/S）</option>
            <option value="nucia_T">NUCIA: T トラブル情報（法令報告）</option>
            <option value="nucia_M">NUCIA: M 保全品質情報</option>
            <option value="nucia_S">NUCIA: S その他情報</option>
            <option value="mail">東電一斉メールのみ</option>
          </select>
          <select id="plTrbUnit">
            <option value="">全対象（共通＋1〜6号機）</option>
            <option value="common">発電所共通（号機なし）のみ</option>
            <option value="1">1号機を含む</option>
            <option value="2">2号機を含む</option>
            <option value="3">3号機を含む</option>
            <option value="4">4号機を含む</option>
            <option value="5">5号機を含む</option>
            <option value="6">6号機を含む</option>
          </select>
          <select id="plTrbCat">
            <option value="">すべてのカテゴリ</option>
            <option value="設備・漏えい等">設備・漏えい等</option>
            <option value="地震・津波">地震・津波</option>
            <option value="火災報知器">火災報知器</option>
            <option value="傷病・安全">傷病・安全</option>
            <option value="その他">その他</option>
          </select>
          <input type="text" id="plTrbSearch" placeholder="件名・報告書番号・原因・対策を検索" style="width:220px">
          <button class="btn primary" id="plTrbCsvBtn">一覧CSV（詳細付）</button>
        </div>
      </div>
      <div class="ext-kpi-row" id="plTrbKpis"></div>
      <p class="note-line" id="plTrbNote" style="margin-bottom:8px"></p>
      <div class="tbl-wrap" style="max-height:380px"><table id="plTrbTable"></table></div>
      <div id="nuciaDetailBox" class="nucia-detail" style="display:none"></div>
      <p class="src-line">出典: <a href="https://www.nucia.jp/nucia/kn/KnTroubleSearch.do?reSearchFlg=1" target="_blank" rel="noopener">JANSI 原子力施設情報公開ライブラリー「NUCIA」（福島第一 2011/3/11〜）</a> ＋ <a href="https://www.tepco.co.jp/press/mail/" target="_blank" rel="noopener">東京電力「報道関係各位一斉メール」</a></p>
    </div>
  </section>

  <!-- TAB 4: BIOTA (魚介類・海藻 5サブタブ統合) -->
  <section id="tab-biota" class="panel">
    <div class="subtab-bar" id="biotaSubTabs" role="tablist" aria-label="魚介類・海藻の区分">
      <button class="subtab-btn active" data-sub="overview">総合比較（港内 vs 港外）</button>
      <button class="subtab-btn" data-sub="port_in">港湾内 魚介類</button>
      <button class="subtab-btn" data-sub="port_out">港湾外 20km圏内</button>
      <button class="subtab-btn" data-sub="seaweed">海藻類</button>
      <button class="subtab-btn" data-sub="h3_sr">H-3 / Sr-90 詳細</button>
    </div>
__FISH_SECTIONS__
  </section>

  <!-- TAB 8: DATA SOURCES & ACQUISITION STATUS -->
  <section id="tab-sources" class="panel">
    <div class="kpi-grid" id="srcKpis"></div>
    <div class="card">
      <div class="card-head">
        <h2>データソース別 取得状況・収録期間一覧</h2>
        <div class="ctrl-group">
          <button class="btn primary" id="srcStatusCsvBtn">データソース台帳CSV</button>
        </div>
      </div>
      <p class="note-line" style="margin-bottom:10px">※ すべての収録期間・件数・鮮度ステータスは、このHTMLファイルに埋め込まれた実データから自動集計しています。</p>
      <div class="tbl-wrap"><table id="srcStatusTable"></table></div>
    </div>
    <div class="card">
      <div class="card-head">
        <h2>集計定義・データ品質管理・更新手順メモ</h2>
      </div>
      <div style="font-size:0.84rem;line-height:1.7;color:#334155">
        <ul style="margin:0;padding-left:20px">
          <li><b>検出限界未満（ND / ＜値）の扱い</b>：過小評価を防ぐため、平均値・サマリー表では <b>下限（ND=0）</b> と <b>上限（ND=検出限界値 DL）</b> の両側を併記しています。</li>
          <li><b>ALPS処理水放出開始線（2023/8/24）の表示ルール</b>：ALPS処理水の主要放出核種はトリチウム（H-3）と炭素14であるため、放出開始の垂直参照線は <b>H-3 関連グラフのみ</b> に表示し、Cs・全β・Sr-90・線量率・プラント温度グラフには混同防止のため表示しません。</li>
          <li><b>NUCIAの取得範囲</b>：NUCIAで号機（1〜6号機）を指定すると「号機なし（発電所共通：ALPS・タンク・陸側遮水壁・構内警報等）」が検索から除外されるため、<b>発電所コード <code>tyo1f</code>（号機未指定）</b>で事故後（2011/03/11〜最新）の全件および詳細全文・添付PDFリンクを取得しています。</li>
          <li><b>過去欠損の補完・補正済み箇所</b>：2013〜2019年護岸観測孔・遮水壁前（<code>2tb-east</code> 過去PDF）、2018〜2019年構内排水路（排水路PDF）、小高区沖合3km <code>T-14→T-S2</code> 統合、およびマスターブック既知5行（汚染水）＋2014/10/31ニベ誤記を補正済みです。</li>
          <li><b>最新化コマンド</b>：<code>.\run_integrated_dashboard.ps1</code>（海側CSV → 廃炉拡張データ → NUCIA差分 → 魚介類PDF → 統合HTMLを一括更新。<code>-Offline</code> でキャッシュ再生成）。</li>
        </ul>
      </div>
    </div>
  </section>
</main>

<div class="tooltip" id="tooltip"></div>

<script>
__FISH_JS__

// ====================================================================
// PART A: SEA-SIDE SAMPLING MAP & TIME-SERIES INSPECTOR
// ====================================================================
const STATIONS = DATA.seaside || {};
const ACC = DATA.accident || {};
const PEXT = DATA.plant_ext || {};
const NUCIA = DATA.nucia || {};
const PLEAK = DATA.port_leakage || {};
const SMETA = DATA.source_meta || {};
const MAP_IMAGES = DATA.map_images || {};

const MEDIA_META = {
  seawater:     {label: "海水(表層)", unit: "Bq/L", nucs: [{k:"Cs-137",i:2},{k:"Cs-134",i:1},{k:"全β",i:3},{k:"H-3",i:4},{k:"Sr-90",i:5}]},
  seawater_btm: {label: "海水(底層)", unit: "Bq/L", nucs: [{k:"Cs-137",i:2},{k:"Cs-134",i:1},{k:"全β",i:3},{k:"H-3",i:4},{k:"Sr-90",i:5}]},
  drain:        {label: "構内排水路", unit: "Bq/L", nucs: [{k:"Cs-137",i:2},{k:"Cs-134",i:1},{k:"全β",i:3},{k:"H-3",i:4}]},
  well:         {label: "護岸地下水観測孔", unit: "Bq/L", nucs: [{k:"H-3",i:4},{k:"全β",i:3},{k:"Cs-137",i:2},{k:"Cs-134",i:1},{k:"Sr-90",i:5}]},
  seabed:       {label: "海底土", unit: "Bq/kg(乾)", nucs: [{k:"Cs-137",i:2},{k:"Cs-134",i:1},{k:"全β",i:3},{k:"Sr-90",i:5}]},
  fish_cs:      {label: "魚介類 (Cs)", unit: "Bq/kg(生)", nucs: [{k:"Cs合計",i:3},{k:"Cs-137",i:2},{k:"Cs-134",i:1}]},
  fish_h3:      {label: "魚介類 (H-3)", unit: "Bq/L", nucs: [{k:"H-3",i:4}]},
  fish_sr:      {label: "魚介類 (Sr-90)", unit: "Bq/kg(生)", nucs: [{k:"Sr-90",i:4}]},
  seaweed:      {label: "海藻類", unit: "Bq/kg・L", nucs: [{k:"Cs合計",i:3},{k:"Cs-137",i:2},{k:"H-3",i:4}]},
};

const NO_RECENT = "直近1年データなし";

function parseLim(v) {
  if (typeof v === "number") return null;
  if (typeof v !== "string") return null;
  const m = v.match(/[<＜]\s*([\d.]+(?:E[+-]?\d+)?)|ND\(([\d.]+(?:E[+-]?\d+)?)\)/i);
  if (!m) return null;
  const x = parseFloat(m[1] || m[2]);
  return Number.isFinite(x) ? x : null;
}

function colorForLogVal(v, nuc) {
  if (v === null || v === undefined || v === NO_RECENT) return "#cbd5e1";
  if (v === "ND") return "#94a3b8";
  // Reference log ranges per nuclide
  const ranges = {
    "Cs-137": [-2, 3], "Cs合計": [-1, 3], "Cs-134": [-2, 2.5],
    "H-3": [-1.2, 5], "全β": [0, 5], "Sr-90": [-2.5, 2],
  };
  const [lo, hi] = ranges[nuc] || [-2, 3];
  const t = Math.max(0, Math.min(1, (Math.log10(Math.max(1e-4, v)) - lo) / (hi - lo)));
  // Blue -> Green -> Amber -> Red
  const stops = [[37,99,235],[16,185,129],[245,158,11],[220,38,38]];
  const seg = Math.min(2, Math.floor(t * 3));
  const f = t * 3 - seg;
  const c0 = stops[seg], c1 = stops[seg + 1];
  const r = Math.round(c0[0] + (c1[0] - c0[0]) * f);
  const g = Math.round(c0[1] + (c1[1] - c0[1]) * f);
  const b = Math.round(c0[2] + (c1[2] - c0[2]) * f);
  return `rgb(${r},${g},${b})`;
}

let mapMode = "port"; // "port" | "wells" | "site" | "near" | "wide"
let selectedSid = "port_mouth";
let selectedMedia = null;
let selectedNuc = null;

const MAP_META = {
  port: {
    title: "港湾・防波堤先端・遮水壁前マップ（東電公式位置図：上=沖合・左=北）",
    coordKey: "p_xy",
    labelSids: new Set(["T-K1", "port_shikiritei"]),
  },
  wells: {
    title: "護岸地下水観測孔 拡大マップ（東電公式 2tb-east 位置図：上=海・左=北）",
    coordKey: "wl_xy",
    labelSids: new Set(["port_14_north", "port_u1_wall", "port_u2_wall", "port_u34_between", "port_14_south"]),
  },
  site: {
    title: "構内排水路・護岸マップ（東電公式位置図：上=海・左=北）",
    coordKey: "s_xy",
    labelSids: new Set(["port_mouth", "port_center", "T-1", "T-2", "T-K1"]),
  },
  near: {
    title: "発電所近傍 2〜3km 海域マップ（東電公式・地理院地図）",
    coordKey: "n_xy",
    labelSids: new Set(["port_mouth", "T-K1", "T-K2", "T-K3"]),
  },
  wide: {
    title: "沿岸20km圏内 広域海域マップ（東電公式・地理院地図）",
    coordKey: "w_xy",
    labelSids: new Set(["T-4"]),
  },
};

// Compute dynamic recency cutoffs from the latest observation date in STATIONS
const LATEST_OBS_DATE = (() => {
  let mx = "";
  for (const st of Object.values(STATIONS)) {
    for (const rows of Object.values(st.media || {})) {
      if (rows && rows.length && rows[rows.length - 1][0] > mx) mx = rows[rows.length - 1][0];
    }
  }
  return mx || new Date().toISOString().slice(0, 10);
})();
function shiftIsoDays(iso, deltaDays) {
  const t = Date.parse(iso);
  return isNaN(t) ? iso : new Date(t + deltaDays * 86400000).toISOString().slice(0, 10);
}
const RECENT_1Y_CUT = shiftIsoDays(LATEST_OBS_DATE, -365);
const RECENT_90D_CUT = shiftIsoDays(LATEST_OBS_DATE, -90);

function stationCoverageTag(st, firstDate, latestDate) {
  if (!firstDate || !latestDate) return { text: "データなし", cls: "old" };
  if (st.legacy || latestDate < "2020-01-01") return { text: "廃止・旧地点", cls: "old" };
  if (firstDate >= "2022-01-01") return { text: "2022年〜 新設/付替", cls: "new" };
  if (st.group === "coastal" && firstDate >= "2019-11-01") return { text: "2019/11〜 CSV公開以降", cls: "csv" };
  return { text: "長期観測", cls: "" };
}

function stationStatForMap(st, layer, nuc, statMode) {
  const mediaOrder = layer === "all" ? ["seawater","drain","well","seabed","fish_cs","fish_h3","seaweed","fish_sr"]
    : layer === "biota" ? ["fish_cs","fish_h3","seaweed","fish_sr"] : [layer];
  const nowCut = RECENT_1Y_CUT;
  const cut90 = RECENT_90D_CUT;
  for (const m of mediaOrder) {
    const rows = st.media[m];
    if (!rows || !rows.length) continue;
    const meta = MEDIA_META[m];
    let nDef = meta.nucs.find(x => x.k === nuc);
    if (!nDef && nuc === "Cs-137") nDef = meta.nucs.find(x => x.k === "Cs合計");
    if (!nDef) continue;
    const idx = nDef.i;
    let latest = null, firstDate = "", latestDate = "", allMax = null, recMax = null, earlyMax = null, max90 = null;
    let recSum = 0, recN = 0, anyObs = false;
    for (const r of rows) {
      const v = r[idx];
      if (v === null || v === undefined || v === "-") continue;
      anyObs = true;
      if (!firstDate) firstDate = r[0];
      latestDate = r[0];
      latest = typeof v === "number" ? v : "ND";
      if (r[0] >= nowCut) {
        recN++;
        if (typeof v === "number") recSum += v;
      }
      if (typeof v === "number") {
        if (allMax === null || v > allMax) allMax = v;
        if (r[0] <= "2014-12-31" && (earlyMax === null || v > earlyMax)) earlyMax = v;
        if (r[0] >= nowCut && (recMax === null || v > recMax)) recMax = v;
        if (r[0] >= cut90 && (max90 === null || v > max90)) max90 = v;
      }
    }
    if (!anyObs) continue;
    const val = statMode === "latest" ? latest : statMode === "all_max" ? (allMax ?? "ND") : (recMax ?? (recN ? "ND" : NO_RECENT));
    const recMean = recN ? recSum / recN : 0;
    const alert = (max90 !== null && recMean > 0 && max90 >= recMean * 3 && max90 >= 10);
    return {media: m, unit: meta.unit, val, firstDate, latestDate, allMax, recMax, earlyMax, max90, alert, count: rows.length};
  }
  return null;
}

function renderMapSvg() {
  const svg = $("mapSvg");
  const layer = $("mapLayer").value;
  const nuc = $("mapNuc").value;
  const statMode = $("mapStat").value;
  const showLegacy = $("mapShowLegacy").checked;
  const mMeta = MAP_META[mapMode] || MAP_META.port;
  const img = MAP_IMAGES[mapMode];

  $("mapTitle").textContent = mMeta.title;
  const vbW = img ? img.w : 900;
  const vbH = img ? img.h : 623;
  svg.setAttribute("viewBox", `0 0 ${vbW} ${vbH}`);

  let bg = img
    ? `<image href="${img.uri}" x="0" y="0" width="${vbW}" height="${vbH}" preserveAspectRatio="xMidYMid meet"/>`
    : `<rect x="0" y="0" width="${vbW}" height="${vbH}" fill="#e8f2fb"/>`;

  let pinsHtml = "";
  const coordKey = mMeta.coordKey;
  for (const [sid, st] of Object.entries(STATIONS)) {
    const xy = st[coordKey];
    if (!xy) continue;
    if (st.legacy && st.group === "well" && !showLegacy) continue;
    if (layer !== "all") {
      if (layer === "biota") {
        if (!st.media.fish_cs && !st.media.fish_h3 && !st.media.seaweed && !st.media.fish_sr) continue;
      } else if (!st.media[layer]) {
        continue;
      }
    }
    const stat = stationStatForMap(st, layer, nuc, statMode);
    const fill = stat ? colorForLogVal(stat.val, nuc) : "#cbd5e1";
    const isSel = sid === selectedSid;
    const isWell = st.group === "well";
    const isDrain = st.group === "drain";
    const isLegacy = !!st.legacy;
    const r = isSel ? 9.0 : (isWell ? (mapMode === "wells" ? 6.8 : 4.2) : isDrain ? 7.2 : (mapMode === "site" ? 6.5 : 7.4));
    const showLbl = isSel || mMeta.labelSids.has(sid);
    const shortLbl = showLbl
      ? (st.id.startsWith("T-") ? st.id : st.label.replace(/（.*?）|\(.*?\)|排水口|港湾内\s*|護岸観測孔\s*/g, "").slice(0, 9))
      : "";
    const valStr = stat ? (typeof stat.val === "number" ? `${fmtNum(stat.val, 2)} ${stat.unit}` : stat.val) : "データなし";
    const legNote = isLegacy ? " [廃止・過去地点]" : "";
    const tip = `${st.label}${legNote}\n${stat ? `[${MEDIA_META[stat.media].label}] ${nuc}: ${valStr}\n最新日: ${stat.latestDate} (${stat.count}件)` : "選択核種のデータなし"}`;

    let shape = "";
    const strokeCol = isLegacy ? "#7c3aed" : "#0f172a";
    const dashAttr = isLegacy ? ' stroke-dasharray="3,2"' : "";
    if (isDrain) {
      shape = `<rect x="${xy[0]-r-1.8}" y="${xy[1]-r-1.8}" width="${(r+1.8)*2}" height="${(r+1.8)*2}" rx="3" fill="rgba(255,255,255,0.92)"/>`
            + `<rect class="pin-dot" x="${xy[0]-r}" y="${xy[1]-r}" width="${r*2}" height="${r*2}" rx="2" fill="${fill}" stroke="${strokeCol}" stroke-width="1.5"${dashAttr}/>`;
    } else if (st.media.seaweed && !st.media.seawater) {
      shape = `<polygon points="${xy[0]},${xy[1]-r-3} ${xy[0]+r+3},${xy[1]+r+2} ${xy[0]-r-3},${xy[1]+r+2}" fill="rgba(255,255,255,0.92)"/>`
            + `<polygon class="pin-dot" points="${xy[0]},${xy[1]-r-1} ${xy[0]+r+1},${xy[1]+r} ${xy[0]-r-1},${xy[1]+r}" fill="${fill}" stroke="#14532d" stroke-width="1.5"/>`;
    } else {
      shape = `<circle cx="${xy[0]}" cy="${xy[1]}" r="${r + (isWell && mapMode !== 'wells' ? 1.2 : 2.0)}" fill="rgba(255,255,255,0.92)"/>`
            + `<circle class="pin-dot" cx="${xy[0]}" cy="${xy[1]}" r="${r}" fill="${fill}" stroke="${strokeCol}" stroke-width="${isWell && mapMode !== 'wells' ? 1.0 : 1.6}"${dashAttr}/>`;
    }
    const lblX = xy[0] > vbW - 95 ? xy[0] - r - 5 : xy[0] + r + 5;
    const lblAnchor = xy[0] > vbW - 95 ? "end" : "start";
    pinsHtml += `<g class="pin-g ${isSel?'selected':''}" data-sid="${esc(sid)}" data-tip="${esc(tip)}">
      ${shape}
      ${shortLbl ? `<text class="pin-label" x="${lblX}" y="${xy[1] + 3.5}" text-anchor="${lblAnchor}">${esc(shortLbl)}</text>` : ""}
    </g>`;
  }

  svg.innerHTML = bg + pinsHtml;
  svg.querySelectorAll(".pin-g").forEach(el => {
    el.addEventListener("click", () => selectStation(el.dataset.sid));
    el.addEventListener("mousemove", e => {
      tooltipEl.textContent = el.dataset.tip;
      tooltipEl.style.display = "block";
      tooltipEl.style.left = Math.min(window.innerWidth - 340, e.clientX + 14) + "px";
      tooltipEl.style.top = Math.min(window.innerHeight - 110, e.clientY + 14) + "px";
    });
    el.addEventListener("mouseleave", () => { tooltipEl.style.display = "none"; });
  });
}

function selectStation(sid, preferMedia=null) {
  const st = STATIONS[sid];
  if (!st) return;
  selectedSid = sid;
  // Auto-switch map view if clicked from table and point is only in another view
  const ck = (MAP_META[mapMode] || MAP_META.port).coordKey;
  if (!st[ck]) {
    if (st.group === "well" && st.wl_xy) mapMode = "wells";
    else if (st.p_xy) mapMode = "port";
    else if (st.wl_xy) mapMode = "wells";
    else if (st.s_xy) mapMode = "site";
    else if (st.n_xy) mapMode = "near";
    else if (st.w_xy) mapMode = "wide";
    updateMapViewBtns();
  }

  const medias = Object.keys(st.media).filter(m => st.media[m] && st.media[m].length);
  if (preferMedia && medias.includes(preferMedia)) selectedMedia = preferMedia;
  else if (!selectedMedia || !medias.includes(selectedMedia)) selectedMedia = medias[0];

  $("stTitle").textContent = st.label;
  $("stMediaPills").innerHTML = medias.map(m =>
    `<button class="pill ${m===selectedMedia?'active':''}" data-m="${m}">${MEDIA_META[m].label} (${st.media[m].length})</button>`
  ).join("");
  $("stMediaPills").querySelectorAll(".pill").forEach(b => {
    b.onclick = () => { selectedMedia = b.dataset.m; selectStation(sid, selectedMedia); };
  });

  // Populate nuclide dropdown for selected media
  const meta = MEDIA_META[selectedMedia];
  const rows = st.media[selectedMedia] || [];
  const availNucs = meta.nucs.filter(n => rows.some(r => r[n.i] !== null && r[n.i] !== undefined && r[n.i] !== "-"));
  const nucList = availNucs.length ? availNucs : meta.nucs;
  const mapNucVal = $("mapNuc").value;
  if (!selectedNuc || !nucList.some(n => n.k === selectedNuc)) {
    selectedNuc = (nucList.find(n => n.k === mapNucVal) || nucList[0]).k;
  }
  $("stNucSel").innerHTML = nucList.map(n => `<option value="${n.k}" ${n.k===selectedNuc?'selected':''}>${n.k} (${meta.unit})</option>`).join("");

  // Populate compare dropdown (other stations having the same media)
  const prevCmp = $("stCompareSel").value;
  const cmpOpts = Object.values(STATIONS).filter(o => o.id !== sid && o.media[selectedMedia] && o.media[selectedMedia].length)
    .sort((a,b) => a.label.localeCompare(b.label, "ja"));
  $("stCompareSel").innerHTML = `<option value="">比較なし</option>` +
    cmpOpts.map(o => `<option value="${esc(o.id)}" ${o.id===prevCmp?'selected':''}>${esc(o.label)}</option>`).join("");

  // Show surface vs bottom overlay toggle when station has both seawater & seawater_btm
  const hasBothDepths = !!(st.media.seawater?.length && st.media.seawater_btm?.length);
  const canOverlay = hasBothDepths && (selectedMedia === "seawater" || selectedMedia === "seawater_btm");
  $("stBtmOverlayWrap").style.display = canOverlay ? "" : "none";
  if (!canOverlay) $("stBtmOverlayChk").checked = false;

  renderMapSvg();
  renderStationChart();
}

function renderStationChart() {
  const st = STATIONS[selectedSid];
  if (!st || !selectedMedia) return;
  const meta = MEDIA_META[selectedMedia];
  const nucKey = $("stNucSel").value || selectedNuc;
  selectedNuc = nucKey;
  const nDef = meta.nucs.find(n => n.k === nucKey) || meta.nucs[0];
  const idx = nDef.i;
  const rows = st.media[selectedMedia] || [];
  const useLog = $("stScaleBtn").dataset.log === "1";

  const detVals = [], recVals = [];
  let recCnt = 0;
  let latestStr = "-", firstDate = "-", latestDate = "-";
  let sumLo = 0, sumHi = 0, nValid = 0;
  const ptsDet = [], ptsLim = [];
  for (const r of rows) {
    const v = r[idx];
    if (v === null || v === undefined || v === "-") continue;
    const ts = Date.parse(r[0]);
    const extra = r[5] && typeof r[5] === "string" ? `\n試料: ${r[5]}` : "";
    if (firstDate === "-") firstDate = r[0];
    latestDate = r[0];
    nValid++;
    if (r[0] >= RECENT_1Y_CUT) recCnt++;
    if (typeof v === "number") {
      detVals.push(v);
      sumLo += v;
      sumHi += v;
      if (r[0] >= RECENT_1Y_CUT) recVals.push(v);
      latestStr = fmtNum(v, 3);
      ptsDet.push({x: ts, y: v, tip: `${r[0]} | ${st.label}\n${meta.label} ${nucKey}: ${fmtNum(v, 4)} ${meta.unit}${extra}`});
    } else {
      latestStr = String(v);
      const lim = parseLim(v);
      if (lim !== null) {
        sumHi += lim;
        ptsLim.push({x: ts, y: lim, hollow: true, color: "#94a3b8", tip: `${r[0]} | ${st.label}\n${meta.label} ${nucKey}: ${v} ${meta.unit} (検出限界未満)${extra}`});
      }
    }
  }
  const spanTag = stationCoverageTag(st, firstDate === "-" ? "" : firstDate, latestDate === "-" ? "" : latestDate);
  const yrsSpan = (firstDate !== "-" && latestDate !== "-") ? (Number(latestDate.slice(0,4)) - Number(firstDate.slice(0,4)) + 1) : 0;
  $("stSpanBar").innerHTML = `<span class="st-span-tag ${spanTag.cls}">${esc(spanTag.text)}</span><span>収録期間: <b>${esc(firstDate)}</b> 〜 <b>${esc(latestDate)}</b>${yrsSpan ? `（${yrsSpan}年・${fmtInt(nValid)}件）` : ""}</span>`;
  const nObs = nValid;
  const meanLo = nValid ? sumLo / nValid : null;
  const meanHi = nValid ? sumHi / nValid : null;
  $("stKpis").innerHTML = `
    <div class="mini-kpi"><div class="lbl">最新値 (${latestDate})</div><div class="val">${esc(latestStr)} <span style="font-size:0.72rem;color:var(--muted)">${meta.unit}</span></div></div>
    <div class="mini-kpi"><div class="lbl">平均（下限0〜上限DL）</div><div class="val" style="font-size:0.94rem">${meanLo !== null ? `${fmtNum(meanLo, 2)}〜${fmtNum(meanHi, 2)}` : "-"}</div></div>
    <div class="mini-kpi"><div class="lbl">直近1年最大</div><div class="val">${recVals.length ? fmtNum(Math.max(...recVals), 3) : recCnt ? "ND" : "データなし"}</div></div>
    <div class="mini-kpi"><div class="lbl">全期間最大 (検出率)</div><div class="val">${detVals.length ? fmtNum(Math.max(...detVals), 3) : "ND"} <span style="font-size:0.75rem;color:var(--muted)">(${nObs?fmtPct(detVals.length/nObs):"-"})</span></div></div>`;

  const series = [
    {name: "検出限界未満", color: "#94a3b8", radius: 2.8, points: ptsLim},
    {name: `${st.label} ${meta.label}`, color: "#1d6fd6", radius: rows.length > 800 ? 2.5 : 3.8, connect: selectedMedia === "seabed" || selectedMedia === "seaweed", points: ptsDet},
  ];
  let legHtml = `<span class="legend-item"><span class="swatch circle" style="background:#1d6fd6"></span>${esc(st.label)} ${esc(meta.label)}（検出値 ●）</span>
                 <span class="legend-item"><span class="swatch circle" style="background:#fff;border:2px solid #94a3b8"></span>検出限界未満（○）</span>`;

  // Optional Surface vs Bottom seawater overlay on the same station
  const otherDepth = selectedMedia === "seawater" ? "seawater_btm" : selectedMedia === "seawater_btm" ? "seawater" : null;
  if ($("stBtmOverlayChk").checked && otherDepth && st.media[otherDepth]?.length) {
    const oMeta = MEDIA_META[otherDepth];
    const oPts = [], oLim = [];
    for (const r of st.media[otherDepth]) {
      const v = r[idx];
      if (v === null || v === undefined || v === "-") continue;
      const ts = Date.parse(r[0]);
      if (typeof v === "number") {
        oPts.push({x: ts, y: v, tip: `${r[0]} | ${st.label}\n${oMeta.label} ${nucKey}: ${fmtNum(v, 4)} ${oMeta.unit}`});
      } else {
        const lim = parseLim(v);
        if (lim !== null) oLim.push({x: ts, y: lim, hollow: true, color: "#0f766e", tip: `${r[0]} | ${st.label}\n${oMeta.label} ${nucKey}: ${v} ${oMeta.unit} (検出限界未満)`});
      }
    }
    series.push({name: oMeta.label + "(限界未満)", color: "#0f766e", radius: 2.3, points: oLim});
    series.push({name: oMeta.label, color: "#0f766e", radius: 3.3, points: oPts});
    legHtml += `<span class="legend-item"><span class="swatch circle" style="background:#0f766e"></span>${esc(oMeta.label)}（検出値 ● / ○）</span>`;
  }

  // Optional 2nd station comparison
  const cmpId = $("stCompareSel").value;
  if (cmpId && STATIONS[cmpId] && STATIONS[cmpId].media[selectedMedia]) {
    const cst = STATIONS[cmpId];
    const cPts = [];
    for (const r of cst.media[selectedMedia]) {
      const v = r[idx];
      if (typeof v === "number") {
        cPts.push({x: Date.parse(r[0]), y: v, tip: `${r[0]} | ${cst.label}\n${meta.label} ${nucKey}: ${fmtNum(v, 4)} ${meta.unit}`});
      }
    }
    series.push({name: cst.label, color: "#d9483b", radius: 3.0, points: cPts});
    legHtml += `<span class="legend-item"><span class="swatch circle" style="background:#d9483b"></span>比較: ${esc(cst.label)}</span>`;
  }

  // ALPS line strictly ONLY for H-3!
  const isH3 = nucKey === "H-3";
  if (isH3) legHtml += `<span class="legend-item"><span class="swatch dashed" style="border-top-color:#0284c7"></span>ALPS処理水放出開始 (2023/8/24)</span>`;
  // 規制基準・告示濃度限度・WHOガイドライン・ALPS停止基準の参照線
  const refLines = [];
  if ($("stRefChk").checked) {
    const isWater = selectedMedia === "seawater" || selectedMedia === "seawater_btm" || selectedMedia === "drain" || selectedMedia === "well";
    if (selectedMedia === "fish_cs" && (nucKey === "Cs合計" || nucKey === "Cs-137")) {
      refLines.push({y: 100, label: "食品基準値 100 Bq/kg", color: "#dc2626"});
    } else if (isWater) {
      if (nucKey === "H-3") {
        refLines.push({y: 60000, label: "告示濃度限度 60,000", color: "#dc2626"});
        refLines.push({y: 10000, label: "WHO飲料水GL 10,000", color: "#d97706"});
        if (selectedMedia === "seawater" || selectedMedia === "seawater_btm") refLines.push({y: 700, label: "ALPS放出停止基準(3km) 700", color: "#0284c7"});
      } else if (nucKey === "Cs-137") {
        refLines.push({y: 90, label: "告示濃度限度 90", color: "#dc2626"});
        refLines.push({y: 10, label: "WHO飲料水GL 10", color: "#d97706"});
      } else if (nucKey === "Cs-134") {
        refLines.push({y: 60, label: "告示濃度限度 60", color: "#dc2626"});
        refLines.push({y: 10, label: "WHO飲料水GL 10", color: "#d97706"});
      } else if (nucKey === "Sr-90") {
        refLines.push({y: 30, label: "告示濃度限度 30", color: "#dc2626"});
        refLines.push({y: 10, label: "WHO飲料水GL 10", color: "#d97706"});
      }
    }
  }
  const hasBtmOverlay = $("stBtmOverlayChk").checked && otherDepth && st.media[otherDepth]?.length;
  const cmpSt = cmpId && STATIONS[cmpId] ? STATIONS[cmpId] : null;
  const stExpTitle = `${st.label}（${meta.label}）｜${nucKey} 推移（${meta.unit}）`
    + (hasBtmOverlay ? "［表層 vs 底層］" : "")
    + (cmpSt ? ` vs ${cmpSt.label}` : "");
  drawTimeScatter("stChart", series, {log: useLog, logFloor: 0.01, showAlps: isH3, refLines, title: stExpTitle});
  $("stLegend").innerHTML = legHtml;
  $("stNote").textContent = `${meta.label} / 全 ${rows.length} 件（検出 ${detVals.length}件・限界未満 ${ptsLim.length}件） ※平均の下限はND=0、上限はND=検出限界値(DL)で算出`;
  const stSrcMap = {
    seawater: `出典: <a href="https://www.tepco.co.jp/decommission/data/daily_analysis/off-site/index-j.html" target="_blank" rel="noopener">東京電力「日々の放射性物質の分析結果（発電所構外・一般）」CSV</a> ＋ 2tb-east過去PDF（2013〜2019年）`,
    seawater_btm: `出典: <a href="https://www.tepco.co.jp/decommission/data/daily_analysis/off-site/index-j.html" target="_blank" rel="noopener">東京電力「日々の放射性物質の分析結果（底層・下層海水）」CSV</a>`,
    well: `出典: <a href="https://www.tepco.co.jp/decommission/data/daily_analysis/unit1_4/index-j.html" target="_blank" rel="noopener">東京電力「日々の放射性物質の分析結果（1〜4号機 護岸地下水観測孔）」CSV</a> ＋ 2tb-east過去PDF（2013〜2019年）`,
    drain: `出典: <a href="https://www.tepco.co.jp/decommission/data/daily_analysis/drainage_channel/index-j.html" target="_blank" rel="noopener">東京電力「日々の放射性物質の分析結果（構内排水路）」CSV</a> ＋ 構内排水路PDF（2018〜2019年補完）`,
    seabed: `出典: <a href="https://www.tepco.co.jp/decommission/data/daily_analysis/off-site/index-j.html" target="_blank" rel="noopener">東京電力「日々の放射性物質の分析結果（海底土）」CSV</a>`,
    fish_cs: `出典: <a href="https://www.tepco.co.jp/decommission/data/analysis/index-j.html" target="_blank" rel="noopener">東京電力「魚介類の核種分析結果（港湾内／20km圏内）」公表PDF</a>`,
    fish_h3: `出典: <a href="https://www.tepco.co.jp/decommission/data/analysis/index-j.html" target="_blank" rel="noopener">東京電力「魚介類のトリチウム分析結果」公表PDF</a>`,
    fish_sr: `出典: <a href="https://www.tepco.co.jp/decommission/data/analysis/index-j.html" target="_blank" rel="noopener">東京電力「魚介類のストロンチウム90分析結果」公表PDF</a>`,
    seaweed: `出典: <a href="https://www.tepco.co.jp/decommission/data/analysis/index-j.html" target="_blank" rel="noopener">東京電力「海藻類の核種分析結果」公表PDF</a>`,
  };
  $("stSrcLine").innerHTML = stSrcMap[selectedMedia] || "";
}

let mapTableCache = [];
function renderMapStationTable() {
  const layer = $("mapLayer").value;
  const nuc = $("mapNuc").value;
  const statMode = $("mapStat").value;
  const q = $("mapTblSearch").value.trim().toLowerCase();
  const grpLbl = {port:"港湾内・放水口", coastal:"20km圏内海域", drain:"構内排水路", well:"護岸地下水観測孔"};

  const list = [];
  const alerts = [];
  for (const st of Object.values(STATIONS)) {
    const s = stationStatForMap(st, layer, nuc, statMode);
    if (s && s.alert) alerts.push({sid: st.id, label: st.label, max90: s.max90, unit: s.unit});
    if (q && !(st.label.toLowerCase().includes(q) || st.id.toLowerCase().includes(q) || (grpLbl[st.group]||"").includes(q))) continue;
    if (!s && layer !== "all") continue;
    const mNames = Object.keys(st.media).map(m => MEDIA_META[m]?.label || m).join(" / ");
    let ratioStr = "-";
    if (s && s.earlyMax && s.earlyMax > 0) {
      if (s.recMax && s.recMax > 0) {
        const ratio = s.recMax / s.earlyMax;
        ratioStr = ratio < 0.5 ? `1/${Math.max(2, Math.round(1 / ratio))} (↓${((1 - ratio) * 100).toFixed(0)}%)`
                 : ratio > 1.2 ? `×${ratio.toFixed(1)} (上昇)` : `ほぼ横ばい`;
      } else if (s.latestDate >= RECENT_1Y_CUT) {
        ratioStr = "直近ND (大幅低下)";
      }
    }
    if (s && s.alert) ratioStr = (ratioStr === "-" ? "" : ratioStr + " ") + "⚠変動注視";
    const spanTag = stationCoverageTag(st, s ? s.firstDate : "", s ? s.latestDate : "");
    list.push({
      sid: st.id, grp: grpLbl[st.group] || st.group, label: st.label, mediaNames: mNames,
      firstDate: s ? s.firstDate : "-",
      latestDate: s ? s.latestDate : "-",
      spanTag,
      valNum: s && typeof s.val === "number" ? s.val : -1,
      valStr: s ? (typeof s.val === "number" ? fmtNum(s.val, 3) : s.val) : "-",
      earlyStr: s && s.earlyMax !== null ? fmtNum(s.earlyMax, 2) : "-",
      ratioStr,
      alert: !!(s && s.alert),
      allMax: s && s.allMax !== null ? s.allMax : -1,
      allMaxStr: s && s.allMax !== null ? fmtNum(s.allMax, 3) : "-",
      unit: s ? s.unit : "",
      cnt: s ? s.count : 0,
    });
  }
  // 変動注視地点のクイックジャンプバー（直近90日最大が直近1年平均の3倍超かつ10以上）
  const bar = $("mapAlertBar");
  if (alerts.length) {
    alerts.sort((a,b) => b.max90 - a.max90);
    bar.innerHTML = `<span style="font-size:0.8rem;font-weight:700;color:#b45309;align-self:center">⚠ 直近90日 変動注視 (${esc(nuc)}): <span style="font-weight:400">直近90日の最大が1年平均の3倍を超え、10以上の地点</span></span>` +
      alerts.slice(0, 10).map(a => `<button class="pill" style="border-color:#f59e0b;color:#92400e;background:#fffbeb" data-sid="${esc(a.sid)}">${esc(a.label.replace(/護岸観測孔\s*|（.*?）/g,""))} (${fmtNum(a.max90,1)})</button>`).join("");
    bar.querySelectorAll(".pill").forEach(b => { b.onclick = () => selectStation(b.dataset.sid); });
  } else {
    bar.innerHTML = `<span style="font-size:0.78rem;color:var(--muted)">💡 護岸地下水観測孔は「護岸観測孔（拡大図）」で全孔を重なりなく確認できます。遮水壁前（廃止地点含む）は港湾図の紫破線ピンをクリックしてください。</span>`;
  }

  list.sort((a,b) => b.valNum - a.valNum || b.allMax - a.allMax);
  mapTableCache = list;
  const tbl = $("mapStationTable");
  tbl.innerHTML = `<thead><tr><th>区分</th><th>地点名</th><th>収録媒体</th><th>収録期間（開始〜最新）</th><th class="num">${esc(nuc)} 表示値</th><th class="num">初期最大(〜2014)</th><th>長期変化 / 変動</th><th class="num">全期間最大</th><th>単位</th><th class="num">件数</th></tr></thead><tbody>` +
    list.map(x => `<tr class="clickable" data-sid="${esc(x.sid)}">
      <td>${esc(x.grp)}</td><td><b>${esc(x.label)}</b></td><td style="color:var(--muted)">${esc(x.mediaNames)}</td>
      <td style="white-space:nowrap">${x.firstDate !== "-" ? `${x.firstDate.slice(0,7)}〜${x.latestDate.slice(0,7)}` : "-"} <span class="st-span-tag ${x.spanTag.cls}">${esc(x.spanTag.text)}</span></td>
      <td class="num"><b>${esc(x.valStr)}</b></td><td class="num">${esc(x.earlyStr)}</td>
      <td style="${x.alert?'color:#b45309;font-weight:700':'color:var(--muted)'}">${esc(x.ratioStr)}</td>
      <td class="num">${esc(x.allMaxStr)}</td><td>${esc(x.unit)}</td><td class="num">${fmtInt(x.cnt)}</td>
    </tr>`).join("") + "</tbody>";
  tbl.querySelectorAll("tbody tr").forEach(tr => {
    tr.onclick = () => {
      selectStation(tr.dataset.sid);
      window.scrollTo({top: 0, behavior: "smooth"});
    };
  });
}

function updateMapViewBtns() {
  $("mapViewPort").classList.toggle("active-toggle", mapMode === "port");
  $("mapViewWells").classList.toggle("active-toggle", mapMode === "wells");
  $("mapViewSite").classList.toggle("active-toggle", mapMode === "site");
  $("mapViewNear").classList.toggle("active-toggle", mapMode === "near");
  $("mapViewWide").classList.toggle("active-toggle", mapMode === "wide");
}
$("mapViewPort").onclick = () => { mapMode = "port"; updateMapViewBtns(); renderMapSvg(); };
$("mapViewWells").onclick = () => { mapMode = "wells"; updateMapViewBtns(); renderMapSvg(); };
$("mapViewSite").onclick = () => { mapMode = "site"; updateMapViewBtns(); renderMapSvg(); };
$("mapViewNear").onclick = () => { mapMode = "near"; updateMapViewBtns(); renderMapSvg(); };
$("mapViewWide").onclick = () => { mapMode = "wide"; updateMapViewBtns(); renderMapSvg(); };
$("mapShowLegacy").addEventListener("change", renderMapSvg);
$("stRefChk").addEventListener("change", renderStationChart);
$("stBtmOverlayChk").addEventListener("change", renderStationChart);
["mapLayer","mapNuc","mapStat"].forEach(id => $(id).addEventListener("change", () => {
  if (id === "mapLayer") {
    const lv = $("mapLayer").value;
    if (lv === "well" && mapMode !== "wells") { mapMode = "wells"; updateMapViewBtns(); }
    else if (lv === "drain" && mapMode !== "site") { mapMode = "site"; updateMapViewBtns(); }
  }
  renderMapSvg();
  renderMapStationTable();
  if (id === "mapNuc") selectStation(selectedSid, selectedMedia);
}));
$("mapTblSearch").addEventListener("input", renderMapStationTable);
$("mapTblCsvBtn").onclick = () => {
  downloadCsv("fukushima_seaside_stations.csv", ["区分","地点名","収録媒体","収録開始日","最新日","状態","表示値","初期最大(~2014)","長期変化","全期間最大","単位","件数"],
    mapTableCache.map(x => [x.grp,x.label,x.mediaNames,x.firstDate,x.latestDate,x.spanTag.text,x.valStr,x.earlyStr,x.ratioStr,x.allMaxStr,x.unit,x.cnt]));
};
$("stNucSel").addEventListener("change", renderStationChart);
$("stCompareSel").addEventListener("change", renderStationChart);
$("stScaleBtn").onclick = e => {
  const b = e.currentTarget;
  b.dataset.log = b.dataset.log === "1" ? "0" : "1";
  b.textContent = b.dataset.log === "1" ? "対数軸 (Log)" : "線形軸 (0〜)";
  b.classList.toggle("active-toggle", b.dataset.log === "1");
  renderStationChart();
};
$("stCsvBtn").onclick = () => {
  const st = STATIONS[selectedSid];
  if (!st || !selectedMedia) return;
  const rows = st.media[selectedMedia] || [];
  downloadCsv(`station_${selectedSid}_${selectedMedia}.csv`, ["採取日","Cs-134","Cs-137","全β/Cs合計","H-3/Sr-90","備考/Sr-90"], rows);
};

// ====================================================================
// PART B: PLANT / ACCIDENT DATA TAB (福一事故各種データ集)
// ====================================================================
function renderWaterAlpsTab() {
  const wLast = ACC.water?.length ? ACC.water[ACC.water.length - 1] : null;
  const disCnt = ACC.discharge?.length || 0;
  const disVol = (ACC.discharge || []).reduce((a,r) => a + (r[5] || 0), 0);
  const disTbq = (ACC.discharge || []).reduce((a,r) => a + (r[3] || 0), 0);
  const subCum = ACC.subdrain_m?.length ? ACC.subdrain_m[ACC.subdrain_m.length - 1][2] : null;
  const bypCum = ACC.bypass_m?.length ? ACC.bypass_m[ACC.bypass_m.length - 1][2] : null;

  $("waterAlpsKpis").innerHTML = `
    <div class="kpi out"><div class="kpi-label">ALPS等処理水 貯蔵量</div><div class="kpi-val">${wLast ? fmtInt(wLast[1]) : "-"} <span style="font-size:0.8rem">m³</span></div><div class="kpi-sub">${wLast ? wLast[0] : "-"}時点 ／ 総貯蔵量 ${wLast ? fmtInt(wLast[5]) : "-"} m³</div></div>
    <div class="kpi in"><div class="kpi-label">建屋滞留水 残量合計</div><div class="kpi-val">${wLast ? fmtInt(wLast[3]) : "-"} <span style="font-size:0.8rem">m³</span></div><div class="kpi-sub">1〜4号機・PMB・HTI 建屋合計</div></div>
    <div class="kpi h3"><div class="kpi-label">ALPS処理水 海洋放出累計</div><div class="kpi-val">${disCnt} <span style="font-size:0.8rem">回 / ${fmtNum(disTbq,1)} 兆Bq</span></div><div class="kpi-sub">累計放出量: ${fmtInt(disVol)} m³</div></div>
    <div class="kpi sw"><div class="kpi-label">サブドレン / バイパス累計</div><div class="kpi-val">${subCum ? fmtInt(subCum/10000) : "-"} <span style="font-size:0.8rem">万m³</span></div><div class="kpi-sub">バイパス累計: ${bypCum ? fmtInt(bypCum/10000) : "-"} 万m³</div></div>`;

  // 1. Water storage chart
  const wSeries = [
    {name:"総貯蔵量", color:"#0f294a", connect:true, radius:1.5, points: (ACC.water||[]).filter(r=>r[5]!=null).map(r=>({x:Date.parse(r[0]), y:r[5], tip:`${r[0]}\n総貯蔵量: ${fmtInt(r[5])} m³\nALPS処理水: ${fmtInt(r[1])} m³\n建屋滞留水: ${fmtInt(r[3])} m³`}))},
    {name:"処理水容量", color:"#94a3b8", connect:true, radius:1.2, points: (ACC.water||[]).filter(r=>r[6]!=null).map(r=>({x:Date.parse(r[0]), y:r[6], tip:`${r[0]}\n処理水タンク容量: ${fmtInt(r[6])} m³`}))},
    {name:"ALPS処理水", color:"#1d6fd6", connect:true, radius:1.5, points: (ACC.water||[]).filter(r=>r[1]!=null).map(r=>({x:Date.parse(r[0]), y:r[1], tip:`${r[0]}\nALPS等処理水: ${fmtInt(r[1])} m³`}))},
    {name:"建屋滞留水", color:"#d9483b", connect:true, radius:1.5, points: (ACC.water||[]).filter(r=>r[3]!=null).map(r=>({x:Date.parse(r[0]), y:r[3], tip:`${r[0]}\n建屋滞留水合計: ${fmtInt(r[3])} m³`}))},
  ];
  drawTimeScatter("plWaterChart", wSeries, {log:false});

  renderPlantGw();
  renderPlantWaterDetail();
  renderPlantWaste();
  renderPlantRoH3();
  renderPlantAlpsRatio();
  renderPlantDischarge();
  renderPlantAlpsNuclides();
}

function renderPlantOpsTab() {
  const airLast = ACC.air?.length ? ACC.air[ACC.air.length - 1] : null;
  const wrkLast = ACC.workers?.length ? ACC.workers[ACC.workers.length - 1] : null;
  const expLast = ACC.exposure?.length ? ACC.exposure[ACC.exposure.length - 1] : null;
  const mpRows = PEXT.mp_dose?.dates || [];
  const mpLastDate = mpRows.length ? mpRows[mpRows.length - 1] : "-";
  const nucCnt = (NUCIA.records || []).length;
  const mailCnt = (ACC.trouble || []).length;

  $("plantOpsKpis").innerHTML = `
    <div class="kpi out"><div class="kpi-label">建屋大気放出（1〜4号計）</div><div class="kpi-val">${airLast && airLast[5]!=null ? fmtInt(airLast[5]) : "-"} <span style="font-size:0.8rem">Bq/時</span></div><div class="kpi-sub">${airLast ? airLast[0] : "-"}時点（管理目標 1,000万 Bq/時）</div></div>
    <div class="kpi sw"><div class="kpi-label">敷地境界 MP-1〜8 観測</div><div class="kpi-val">${mpRows.length} <span style="font-size:0.8rem">時点</span></div><div class="kpi-sub">最新代表日: ${mpLastDate}</div></div>
    <div class="kpi sr"><div class="kpi-label">平日平均作業員数 / 線量</div><div class="kpi-val">${wrkLast ? fmtInt(wrkLast[1]) : "-"} <span style="font-size:0.8rem">人/日</span></div><div class="kpi-sub">${wrkLast?wrkLast[0]:"-"} ／ ${expLast?`${expLast[0]}年度 協力平均 ${expLast[4]}mSv`:""}</div></div>
    <div class="kpi in"><div class="kpi-label">NUCIA / 一斉メール事案</div><div class="kpi-val">${fmtInt(nucCnt)} <span style="font-size:0.8rem">件</span></div><div class="kpi-sub">東電一斉メール: ${fmtInt(mailCnt)} 件</div></div>`;

  renderPlantReactor();
  renderPlantMp();
  renderPlantAir();
  renderPlantDrain();
  renderPlantWorkers();
  renderPlantTrouble();
}

function renderPlantTab() {
  renderWaterAlpsTab();
  renderPlantOpsTab();
}

function renderPlantAir() {
  const rows = ACC.air || [];
  if (!rows.length) return;
  const mode = $("plAirMode").value;
  const useLog = $("plAirScaleBtn").dataset.log === "1";

  const last = rows[rows.length - 1];
  const lastTot = last[5];
  const ratioTarget = lastTot ? (lastTot / 1e7 * 100) : 0;
  $("plAirKpis").innerHTML = `
    <div class="mini-kpi"><div class="lbl">最新 1〜4号機合計 (${last[0]})</div><div class="val" style="color:#0f172a">${fmtInt(lastTot)} <span style="font-size:0.72rem;color:var(--muted)">Bq/時</span></div></div>
    <div class="mini-kpi"><div class="lbl">放出管理目標比 (1,000万Bq/時)</div><div class="val" style="color:#15803d">${ratioTarget < 0.01 ? "<0.01" : ratioTarget.toFixed(2)}% <span style="font-size:0.72rem;color:var(--muted)">(約1/${lastTot ? fmtInt(1e7/lastTot) : "-"})</span></div></div>
    <div class="mini-kpi"><div class="lbl">1号 / 2号 (最新 Bq/時)</div><div class="val" style="font-size:0.9rem">${last[1]!=null?fmtInt(last[1]):"-"} / ${last[2]!=null?fmtInt(last[2]):"-"}</div></div>
    <div class="mini-kpi"><div class="lbl">3号 / 4号 (最新 Bq/時)</div><div class="val" style="font-size:0.9rem">${last[3]!=null?fmtInt(last[3]):"-"} / ${last[4]!=null?fmtInt(last[4]):"-"}</div></div>`;

  const unitDefs = [
    {idx: 1, name: "1号機", color: "#2563eb", dashed: true,  radius: 1.8, width: 1.4},
    {idx: 2, name: "2号機", color: "#dc2626", dashed: false, radius: 2.2, width: 1.5},
    {idx: 3, name: "3号機", color: "#65a30d", dashed: true,  radius: 2.2, width: 1.5},
    {idx: 4, name: "4号機", color: "#ea580c", dashed: false, radius: 2.2, width: 1.5},
  ];
  const series = [];
  if (mode === "all" || mode === "units") {
    for (const u of unitDefs) {
      const pts = [];
      for (const r of rows) {
        const v = r[u.idx];
        if (v === null || v === undefined || (useLog && v <= 0)) continue;
        pts.push({x: Date.parse(r[0] + "-15"), y: v, tip: `${r[0]} | ${u.name}: ${fmtInt(v)} Bq/時\n(1〜4号合計: ${fmtInt(r[5])} Bq/時)`});
      }
      series.push({name: u.name, color: u.color, connect: true, dashed: u.dashed, radius: u.radius, width: u.width, points: pts});
    }
  }
  if (mode === "all" || mode === "total") {
    const tPts = rows.filter(r => r[5] != null && (!useLog || r[5] > 0)).map(r => ({
      x: Date.parse(r[0] + "-15"), y: r[5],
      tip: `${r[0]} | 1〜4号機合計: ${fmtInt(r[5])} Bq/時\n(1号:${r[1]!=null?fmtInt(r[1]):"-"} / 2号:${r[2]!=null?fmtInt(r[2]):"-"} / 3号:${r[3]!=null?fmtInt(r[3]):"-"} / 4号:${r[4]!=null?fmtInt(r[4]):"-"})`,
    }));
    series.push({name: "1〜4号機合計", color: "#0f172a", connect: true, radius: 1.8, width: 2.6, points: tPts});
  }
  const refLines = [{y: 1e7, label: "放出管理目標 (1,000万 Bq/時 = 10⁷)", color: "#e11d48", dash: [], width: 2.0}];
  const SUP = {"0":"⁰","1":"¹","2":"²","3":"³","4":"⁴","5":"⁵","6":"⁶","7":"⁷","8":"⁸","9":"⁹"};
  const airYFmt = v => {
    if (useLog) {
      if (v === 1) return "1";
      const e = Math.round(Math.log10(v));
      if (e >= 1 && e <= 9 && Math.abs(Math.pow(10, e) - v) < v * 1e-6) return "10" + SUP[String(e)];
    }
    if (v >= 1e8) return (v / 1e8).toFixed(v % 1e8 === 0 ? 0 : 1) + "億";
    if (v >= 1e4) return (v / 1e4).toLocaleString("ja-JP") + "万";
    return v >= 1000 ? v.toLocaleString("ja-JP") : String(v);
  };
  const airTitle = mode === "total" ? "1〜4号機合計 原子炉建屋からの大気への放射性物質放出量（Bq/時）"
    : mode === "units" ? "1〜4号機別 原子炉建屋からの大気への放射性物質放出量（Bq/時）"
    : "1〜4号機 原子炉建屋からの大気への放射性物質放出量（Bq/時）";
  drawTimeScatter("plAirChart", series, {log: useLog, logMin: 1, logMax: 1e8, refLines, yFmt: airYFmt, title: airTitle});

  let legHtml = "";
  if (mode === "all" || mode === "units") {
    legHtml += `<span class="legend-item"><span class="swatch dashed" style="border-top-color:#2563eb"></span>1号機</span>`
             + `<span class="legend-item"><span class="swatch" style="background:#dc2626"></span>2号機</span>`
             + `<span class="legend-item"><span class="swatch dashed" style="border-top-color:#65a30d"></span>3号機</span>`
             + `<span class="legend-item"><span class="swatch" style="background:#ea580c"></span>4号機</span>`;
  }
  if (mode === "all" || mode === "total") {
    legHtml += `<span class="legend-item"><span class="swatch" style="background:#0f172a;height:4px"></span><b>1〜4号機合計</b></span>`;
  }
  legHtml += `<span class="legend-item"><span class="swatch" style="background:#e11d48;height:3px"></span>放出管理目標 (1,000万 Bq/時)</span>`;
  $("plAirLegend").innerHTML = legHtml;
  $("plAirNote").textContent = `※ 2011年10月〜${last[0]}（計${rows.length}ヶ月、単位: Bq/時）。2015年3月以降は管理目標（1,000万 Bq/時）を大幅に下回る水準（直近約1万 Bq/時＝目標の約1/1,000）で推移。`;
}

function renderPlantDischarge() {
  const m = $("plDisMetric").value;
  const rows = ACC.discharge || [];
  const labels = rows.map(r => `#${r[0]}`);
  const vals = rows.map(r => m === "tritium" ? r[3] : m === "vol" ? r[5] : (typeof r[4] === "number" ? r[4] : 0));
  const col = m === "tritium" ? "#0284c7" : m === "vol" ? "#1d6fd6" : "#f59e0b";
  const unit = m === "tritium" ? "兆Bq" : m === "vol" ? "m³" : "Bq/L (N.D.=0)";
  const disTitle = `ALPS処理水 海洋放出実績（回次別）｜${$("plDisMetric").selectedOptions[0]?.textContent?.trim() || unit}`;
  drawYearlyCompare("plDisChart", labels, [{name: unit, color: col, values: vals}], {
    bar: true, log: false,
    yFmt: fmtAxisJp,
    tipFmt: v => `${fmtNum(v, 2)} ${unit}`,
    title: disTitle,
  });
  $("plDisLegend").innerHTML = `<span class="legend-item"><span class="swatch" style="background:${col}"></span>ALPS処理水放出 回次別 ${unit}（計${rows.length}回）</span>`;
}

const ALPS_NUC_LABELS = {
  "C-14": "C-14（炭素14）", "Tc-99": "Tc-99（テクネチウム99）", "I-129": "I-129（ヨウ素129）",
  "Sr-90": "Sr-90（ストロンチウム90）", "Y-90": "Y-90（イットリウム90）", "Co-60": "Co-60（コバルト60）",
  "Cs-137": "Cs-137（セシウム137）", "Sb-125": "Sb-125（アンチモン125）", "Te-125m": "Te-125m（テルル125m）",
  "ratio_sum": "告示濃度比総和",
};
const ALPS_NUC_COLORS = {
  "C-14": "#0f294a", "Tc-99": "#7c3aed", "I-129": "#dc2626", "Sr-90": "#ea580c",
  "Y-90": "#d97706", "Co-60": "#0284c7", "Cs-137": "#15803d", "Sb-125": "#0d9488",
  "Te-125m": "#64748b", "ratio_sum": "#be123c",
};

function renderPlantAlpsNuclides() {
  const an = PEXT.alps_nuclides || {};
  const batches = an.batches || [];
  const totals = an.totals || [];
  if (!batches.length) {
    $("plAlpsNucNote").textContent = "ALPS処理水 核種別データがありません（fetch_plant_ext.py を実行してください）";
    return;
  }
  const nuc = $("plAlpsNucSel").value;
  const metric = $("plAlpsNucMetric").value;
  const isRatio = nuc === "ratio_sum";
  $("plAlpsNucMetric").style.display = isRatio ? "none" : "";

  const lbl = ALPS_NUC_LABELS[nuc] || nuc;
  const col = ALPS_NUC_COLORS[nuc] || "#1d6fd6";
  const labels = batches.map(b => `#${b.batch}`);
  const totObj = totals.find(t => t.nuc === nuc);

  if (isRatio) {
    const vals = batches.map(b => b.ratio_sum ?? null);
    const valid = vals.filter(v => v != null);
    const maxR = valid.length ? Math.max(...valid) : null;
    const lastR = valid.length ? valid[valid.length - 1] : null;
    const avgR = valid.length ? valid.reduce((a, b) => a + b, 0) / valid.length : null;
    $("plAlpsNucKpis").innerHTML = `
      <div class="mini-kpi"><div class="lbl">最新回 (第${batches[batches.length-1].batch}回)</div><div class="val" style="color:#be123c">${lastR != null ? lastR.toFixed(2) : "-"} <span style="font-size:0.72rem;color:var(--muted)">(&lt; 1.0)</span></div></div>
      <div class="mini-kpi"><div class="lbl">全${batches.length}回 最大値</div><div class="val">${maxR != null ? maxR.toFixed(2) : "-"}</div></div>
      <div class="mini-kpi"><div class="lbl">全${batches.length}回 平均値</div><div class="val">${avgR != null ? avgR.toFixed(2) : "-"}</div></div>`;
    drawYearlyCompare("plAlpsNucChart", labels, [{name: "告示濃度比総和", color: col, values: vals}], {
      bar: true, log: false,
      yFmt: v => v.toFixed(2),
      tipFmt: v => `${v.toFixed(2)}（規制基準 1.00 未満）`,
      title: `ALPS処理水 海洋放出 回次別 告示濃度比総和（第1〜${batches.length}回・規制基準<1）`,
    });
    $("plAlpsNucLegend").innerHTML = `<span class="legend-item"><span class="swatch" style="background:${col}"></span>トリチウム以外の測定・評価対象29核種 告示濃度比総和（規制基準: 1未満）</span>`;
    $("plAlpsNucNote").textContent = `※ 全${batches.length}回すべて規制基準（1未満）を満足（範囲: ${valid.length ? Math.min(...valid).toFixed(3).replace(/0+$/,"").replace(/\.$/,"") : "-"}〜${maxR != null ? maxR.toFixed(2) : "-"}、最新第${batches[batches.length-1].batch}回は${lastR != null ? lastR.toFixed(2) : "-"}）。`;
  } else {
    let vals = [], unit = "", tipFmt = v => String(v), yFmtFn = fmtAxisJp, chartTitle = "", isBar = true;
    if (metric === "bq") {
      vals = batches.map(b => b.bq?.[nuc] != null ? +(b.bq[nuc] / 1e4).toFixed(2) : 0);
      unit = "万Bq";
      tipFmt = v => `${fmtNum(v, 1)} 万Bq (${(v / 1e4).toFixed(4)} 億Bq)`;
      yFmtFn = v => v >= 10000 ? `${fmtNum(v / 10000, 1)}億` : `${fmtNum(v, 0)}万`;
      chartTitle = `ALPS処理水 海洋放出 回次別 放出量｜${lbl}（万Bq）`;
    } else if (metric === "cum") {
      let accBq = 0;
      vals = batches.map(b => {
        accBq += (b.bq?.[nuc] || 0);
        return +(accBq / 1e8).toFixed(4);
      });
      unit = "億Bq";
      isBar = false;
      tipFmt = v => `累計 ${fmtNum(v, 3)} 億Bq`;
      yFmtFn = v => `${fmtNum(v, v >= 10 ? 0 : 2)}億`;
      chartTitle = `ALPS処理水 海洋放出 累計放出量の推移｜${lbl}（億Bq）`;
    } else {
      vals = batches.map(b => b.conc?.[nuc] != null ? b.conc[nuc] : 0);
      unit = "Bq/L";
      tipFmt = v => v > 0 ? `${fmtNum(v, 3)} Bq/L` : "ND (検出限界未満)";
      yFmtFn = v => fmtNum(v, v >= 10 ? 0 : 2);
      chartTitle = `ALPS処理水 排水前 核種濃度｜${lbl}（Bq/L）`;
    }
    const maxBql = totObj?.max_bql;
    const limBql = totObj?.limit_bql;
    $("plAlpsNucKpis").innerHTML = `
      <div class="mini-kpi"><div class="lbl">全${batches.length}回 累計放出量</div><div class="val" style="color:${col}">${totObj ? fmtNum(totObj.total_oku_bq, 2) : "-"} <span style="font-size:0.72rem;color:var(--muted)">億Bq</span></div></div>
      <div class="mini-kpi"><div class="lbl">検出回数 / 最新濃度</div><div class="val" style="font-size:0.9rem">${totObj ? `${totObj.det_cnt}/${batches.length}回` : "-"} / ${totObj?.last_bql != null ? fmtNum(totObj.last_bql, 2) + " Bq/L" : "ND"}</div></div>
      <div class="mini-kpi"><div class="lbl">全回最大 / 告示限度</div><div class="val" style="font-size:0.88rem">${maxBql != null ? fmtNum(maxBql, 2) : "-"} / ${limBql != null ? fmtInt(limBql) : "-"} <span style="font-size:0.7rem;color:var(--muted)">Bq/L</span></div></div>`;
    drawYearlyCompare("plAlpsNucChart", labels, [{name: `${lbl} (${unit})`, color: col, values: vals}], {
      bar: isBar, log: false,
      yFmt: yFmtFn,
      tipFmt,
      title: chartTitle,
    });
    $("plAlpsNucLegend").innerHTML = `<span class="legend-item"><span class="swatch" style="background:${col}"></span>${esc(lbl)} ${metric === "cum" ? "累計放出量" : metric === "bql" ? "排水前濃度 (ND=0)" : "回次別 放出量"}（${unit}、第1〜${batches.length}回）</span>`;
    $("plAlpsNucNote").textContent = `※ 第1回（2023/8/24）〜第${batches.length}回（${an.as_of}）の実績。各回の排水前分析値（東電分析値 Bq/L）× 放出量（m³）× 1,000 で放出量（Bq）を算出。`;
  }

  // 右側：全検出核種 累計表（クリックで即切替）
  $("plAlpsNucTable").innerHTML = `<thead><tr>
    <th>核種</th><th class="num">検出回数</th><th class="num">累計放出量<br>(億Bq)</th>
    <th class="num">最大濃度<br>(Bq/L)</th><th class="num">最新濃度<br>(Bq/L)</th><th class="num">告示限度<br>(Bq/L)</th>
  </tr></thead><tbody>` + totals.map(t => {
    const selCls = t.nuc === nuc ? ' style="background:#eff6ff;font-weight:700"' : "";
    const c = ALPS_NUC_COLORS[t.nuc] || "#475569";
    return `<tr class="clickable" data-anuc="${esc(t.nuc)}"${selCls}>
      <td><span class="swatch" style="background:${c};vertical-align:middle;margin-right:6px"></span>${esc(ALPS_NUC_LABELS[t.nuc] || t.nuc)}</td>
      <td class="num">${t.det_cnt}/${batches.length}</td>
      <td class="num"><b>${fmtNum(t.total_oku_bq, 2)}</b></td>
      <td class="num">${t.max_bql != null ? fmtNum(t.max_bql, 2) : "-"}</td>
      <td class="num">${t.last_bql != null ? fmtNum(t.last_bql, 2) : "ND"}</td>
      <td class="num">${t.limit_bql != null ? fmtInt(t.limit_bql) : "-"}</td>
    </tr>`;
  }).join("") + `</tbody>`;
  $("plAlpsNucTable").querySelectorAll("tbody tr.clickable").forEach(tr => {
    tr.onclick = () => {
      $("plAlpsNucSel").value = tr.dataset.anuc;
      renderPlantAlpsNuclides();
    };
  });
}

function renderPlantWaterDetail() {
  const wd = ACC.water_detail || [];
  const w = ACC.water || [];
  if (!wd.length) {
    $("plWaterDetNote").textContent = "週次たまり水詳細データがありません（export_cloud_baselines.py を実行してください）";
    return;
  }
  const mode = $("plWaterDetMode").value;
  const lastWd = wd[wd.length - 1];
  const lastW = w.length ? w[w.length - 1] : null;
  const lastDate = lastWd[0];
  const capRo = lastWd[6] || 12000;
  const capConc = lastWd[7] || 10300;
  const roPct = lastWd[1] != null ? (lastWd[1] / capRo * 100).toFixed(0) : "-";

  $("plWaterDetKpis").innerHTML = `
    <div class="mini-kpi"><div class="lbl">RO処理水(淡水) (${lastDate})</div><div class="val" style="color:#0284c7">${fmtInt(lastWd[1])} <span style="font-size:0.72rem;color:var(--muted)">m³ (${roPct}%)</span></div></div>
    <div class="mini-kpi"><div class="lbl">Sr処理水等</div><div class="val" style="color:#d97706">${lastW ? fmtInt(lastW[2]) : "-"} <span style="font-size:0.72rem;color:var(--muted)">m³</span></div></div>
    <div class="mini-kpi"><div class="lbl">濃縮廃液 (容量${fmtInt(capConc)})</div><div class="val" style="color:#dc2626">${fmtInt(lastWd[2])} <span style="font-size:0.72rem;color:var(--muted)">m³</span></div></div>
    <div class="mini-kpi"><div class="lbl">建屋 PMB / HTI</div><div class="val" style="font-size:0.88rem">${fmtInt(lastWd[4])} / ${fmtInt(lastWd[5])} <span style="font-size:0.72rem;color:var(--muted)">m³</span></div></div>`;

  const wByDate = new Map(w.map(r => [r[0], r]));
  let series = [], refLines = [], legHtml = "", note = "";

  if (mode === "ro_sr_conc") {
    series = [
      {name: "Sr処理水等", color: "#d97706", connect: true, radius: 1.4, points: w.filter(r => r[2] != null).map(r => ({x: Date.parse(r[0]), y: r[2], tip: `${r[0]} | Sr処理水等: ${fmtInt(r[2])} m³`}))},
      {name: "RO処理水(淡水)", color: "#0284c7", connect: true, radius: 1.5, points: wd.filter(r => r[1] != null).map(r => ({x: Date.parse(r[0]), y: r[1], tip: `${r[0]} | RO処理水(淡水): ${fmtInt(r[1])} m³ (容量 ${fmtInt(r[6]||12000)} m³)`}))},
      {name: "濃縮廃液", color: "#dc2626", connect: true, radius: 1.4, points: wd.filter(r => r[2] != null).map(r => ({x: Date.parse(r[0]), y: r[2], tip: `${r[0]} | 濃縮廃液: ${fmtInt(r[2])} m³ (容量 ${fmtInt(r[7]||10300)} m³)`}))},
    ];
    refLines = [{y: capRo, label: `RO淡水タンク容量 (${fmtInt(capRo)} m³)`, color: "#0284c7", dash: [5, 4]}];
    legHtml = `<span class="legend-item"><span class="swatch" style="background:#d97706"></span>Sr処理水等（ALPS処理前水）</span>`
            + `<span class="legend-item"><span class="swatch" style="background:#0284c7"></span>RO処理水（淡水）</span>`
            + `<span class="legend-item"><span class="swatch" style="background:#dc2626"></span>濃縮廃液</span>`;
    note = `※ 水位計0%以上のタンク貯蔵量（${wd[0][0]}〜${lastDate}・${wd.length}週）。RO処理水(淡水)は2026年秋に一時10,930 m³（容量の91%）まで増加後、直近${fmtInt(lastWd[1])} m³。`;
  } else if (mode === "ro_only") {
    series = [
      {name: "RO淡水タンク容量", color: "#94a3b8", connect: true, dashed: true, radius: 1.0, points: wd.filter(r => r[6] != null).map(r => ({x: Date.parse(r[0]), y: r[6], tip: `${r[0]} | RO淡水タンク容量: ${fmtInt(r[6])} m³`}))},
      {name: "RO処理水(淡水)", color: "#0284c7", connect: true, radius: 1.7, width: 2.0, points: wd.filter(r => r[1] != null).map(r => ({x: Date.parse(r[0]), y: r[1], tip: `${r[0]} | RO処理水(淡水): ${fmtInt(r[1])} m³\n余力: ${fmtInt((r[6]||12000) - r[1])} m³`}))},
    ];
    legHtml = `<span class="legend-item"><span class="swatch" style="background:#0284c7"></span>RO処理水（淡水）貯蔵量</span>`
            + `<span class="legend-item"><span class="swatch dashed" style="border-top-color:#94a3b8"></span>RO淡水タンク容量（現在 ${fmtInt(capRo)} m³）</span>`;
    note = `※ 2026年4月に4,079 m³まで低下した後、夏〜秋の降雨流入増等に伴い11/5に10,930 m³（余力1,070 m³）まで増加。最新 ${lastDate}: ${fmtInt(lastWd[1])} m³（余力 ${fmtInt(capRo - (lastWd[1]||0))} m³）。`;
  } else if (mode === "bldg_all") {
    const defs = [
      ["1号機", "#2563eb", r => wByDate.get(r[0])?.[7]],
      ["2号機", "#dc2626", r => wByDate.get(r[0])?.[8]],
      ["3号機", "#16a34a", r => wByDate.get(r[0])?.[9]],
      ["4号機", "#ea580c", r => wByDate.get(r[0])?.[10]],
      ["プロセス主建屋(PMB)", "#7c3aed", r => r[4]],
      ["高温焼却炉建屋(HTI)", "#0d9488", r => r[5]],
    ];
    series = defs.map(([nm, col, fn]) => ({
      name: nm, color: col, connect: true, radius: 1.3,
      points: wd.map(r => ({x: Date.parse(r[0]), y: fn(r), d: r[0]})).filter(p => p.y != null)
        .map(p => ({x: p.x, y: p.y, tip: `${p.d} | ${nm}: ${fmtInt(p.y)} m³`})),
    }));
    legHtml = defs.map(([nm, col]) => `<span class="legend-item"><span class="swatch" style="background:${col}"></span>${nm}</span>`).join("");
    note = `※ 1〜4号機建屋に加え、水処理の要であるプロセス主建屋（PMB: 最新${fmtInt(lastWd[4])}m³）および高温焼却炉建屋（HTI: 最新${fmtInt(lastWd[5])}m³）を含む全建屋内滞留水の週次推移。`;
  } else if (mode === "bldg_lv") {
    const ldefs = [
      ["2号機建屋水位", "#dc2626", 11],
      ["3号機建屋水位", "#2563eb", 12],
      ["プロセス主建屋(PMB)水位", "#7c3aed", 13],
      ["高温焼却炉建屋(HTI)水位", "#ea580c", 14],
    ];
    series = ldefs.map(([nm, col, idx]) => ({
      name: nm, color: col, connect: true, radius: 1.5, maxGapDays: 90,
      points: wd.filter(r => r[idx] != null).map(r => ({x: Date.parse(r[0]), y: r[idx], tip: `${r[0]} | ${nm}: T.P.${r[idx] >= 0 ? "+" : ""}${fmtInt(r[idx])} mm`})),
    }));
    legHtml = ldefs.map(([nm, col]) => `<span class="legend-item"><span class="swatch" style="background:${col}"></span>${nm}（T.P. mm）</span>`).join("");
    note = `※ 2015年11月以降の建屋滞留水の水位推移（東京湾平均海面基準 T.P. mm、マイナスは海面下）。未公表・欠測区間は線で結ばず表示。`;
  } else if (mode === "brine") {
    series = [
      {name: "濃縮塩水", color: "#7c3aed", connect: true, radius: 1.5, points: wd.filter(r => r[3] != null).map(r => ({x: Date.parse(r[0]), y: r[3], tip: `${r[0]} | 濃縮塩水: ${fmtInt(r[3])} m³`}))},
    ];
    legHtml = `<span class="legend-item"><span class="swatch" style="background:#7c3aed"></span>濃縮塩水 貯蔵量（m³）</span>`;
    note = `※ 震災直後に発生した高濃度濃縮塩水は最大約37万m³に達したが、ALPS・モバイルRO等による処理を進め2015年5月に全量処理完了（以降 0 m³）。`;
  } else if (mode === "inj_day") {
    series = [
      {name: "原子炉注水量(m³/日)", color: "#ea580c", connect: true, radius: 1.5, width: 2.0, points: wd.filter(r => r[9] != null).map(r => ({x: Date.parse(r[0]), y: r[9], tip: `${r[0]} | 1〜3号機合計注水量: ${fmtNum(r[9], 1)} m³/日`}))},
    ];
    legHtml = `<span class="legend-item"><span class="swatch" style="background:#ea580c"></span>1〜3号機 合計原子炉注水量（m³/日）</span>`;
    note = `※ 週次「たまり水」公表値。2011〜2012年の最大約750 m³/日から崩壊熱低下に伴い段階的に削減され、最新 ${lastDate} は ${fmtNum(lastWd[9], 1)} m³/日。`;
  } else {
    series = [
      {name: "ALPS等処理水 週間増減量(m³/週)", color: "#1d6fd6", connect: true, radius: 1.5, width: 1.8, maxGapDays: 45, points: wd.filter(r => r[10] != null).map(r => ({x: Date.parse(r[0]), y: r[10], tip: `${r[0]} | ALPS等処理水 週間増減: ${r[10] >= 0 ? "+" : ""}${fmtInt(r[10])} m³/週`}))},
    ];
    legHtml = `<span class="legend-item"><span class="swatch" style="background:#1d6fd6"></span>ALPS等処理水 週間増減量（m³/週、マイナスは海洋放出等による減少）</span>`;
    note = `※ 週次「たまり水」貯蔵量の前週差（2024/7の訂正PDF異常スパイク除外済）。2023年8月の海洋放出開始後は放出期間中にマイナス（純減）となる。`;
  }
  const wdTitles = {
    ro_sr_conc: "RO処理水（淡水）・Sr処理水・濃縮廃液の貯蔵量推移（m³）",
    ro_only: "RO処理水（淡水）貯蔵量とタンク容量の推移（m³）",
    bldg_all: "建屋内滞留水 内訳推移（1〜4号機・PMB・HTI、m³）",
    bldg_lv: "建屋内滞留水 水位推移（2・3号機・PMB・HTI、T.P. mm）",
    brine: "濃縮塩水 貯蔵量の推移（m³）",
    inj_day: "1〜3号機 合計原子炉注水量の推移（m³/日）",
    alps_wk: "ALPS等処理水 週間増減量の推移（m³/週）",
  };
  drawTimeScatter("plWaterDetChart", series, {log: false, refLines, title: wdTitles[mode] || ""});
  $("plWaterDetLegend").innerHTML = legHtml;
  $("plWaterDetNote").textContent = note;
}

function renderPlantWaste() {
  const sw = PEXT.solid_waste || {};
  const sec = ACC.sec_waste || [];
  const wd = ACC.water_detail || [];
  const mode = $("plWasteMode").value;
  const lt = sw.latest || {};
  const lastSec = sec.length ? sec[sec.length - 1] : null;
  const lastWd = wd.length ? wd[wd.length - 1] : null;

  if (mode.startsWith("sec_")) {
    $("plWasteKpis").innerHTML = `
      <div class="mini-kpi"><div class="lbl">使用済ベッセル・HIC計 (${lastSec ? lastSec[0] : "-"})</div><div class="val" style="color:#0f172a">${lastSec ? fmtInt(lastSec[9]) : "-"} <span style="font-size:0.72rem;color:var(--muted)">本・体</span></div></div>
      <div class="mini-kpi"><div class="lbl">ALPS保管容器 (HIC)</div><div class="val" style="color:#d97706">${lastSec ? fmtInt(lastSec[4]) : "-"} <span style="font-size:0.72rem;color:var(--muted)">基</span></div></div>
      <div class="mini-kpi"><div class="lbl">AREVA廃スラッジ (容量700)</div><div class="val" style="color:#7c3aed">${lastSec ? fmtInt(lastSec[1]) : "-"} <span style="font-size:0.72rem;color:var(--muted)">m³ (${lastSec && lastSec[1] ? (lastSec[1]/7).toFixed(0) : "-"}%)</span></div></div>
      <div class="mini-kpi"><div class="lbl">濃縮廃液 (容量10,300)</div><div class="val" style="color:#dc2626">${lastWd ? fmtInt(lastWd[2]) : "-"} <span style="font-size:0.72rem;color:var(--muted)">m³</span></div></div>`;
  } else {
    $("plWasteKpis").innerHTML = `
      <div class="mini-kpi"><div class="lbl">瓦礫類 (${lt.as_of || "-"})</div><div class="val" style="color:#2563eb">${lt.rubble ? fmtInt(lt.rubble.vol_m3) : "-"} <span style="font-size:0.72rem;color:var(--muted)">m³ (${lt.rubble?.occ_pct ?? "-"}%)</span></div></div>
      <div class="mini-kpi"><div class="lbl">伐採木</div><div class="val" style="color:#b45309">${lt.trees ? fmtInt(lt.trees.vol_m3) : "-"} <span style="font-size:0.72rem;color:var(--muted)">m³ (${lt.trees?.occ_pct ?? "-"}%)</span></div></div>
      <div class="mini-kpi"><div class="lbl">使用済保護衣等</div><div class="val" style="color:#dc2626">${lt.suits ? fmtInt(lt.suits.vol_m3) : "-"} <span style="font-size:0.72rem;color:var(--muted)">m³ (${lt.suits?.occ_pct ?? "-"}%)</span></div></div>
      <div class="mini-kpi"><div class="lbl">放射性固体廃棄物(焼却灰等)</div><div class="val" style="color:#475569">${lt.ash?.vol_m3 != null ? fmtInt(lt.ash.vol_m3) : "-"} <span style="font-size:0.72rem;color:var(--muted)">m³ (${lt.ash?.occ_pct ?? "-"}%)</span></div></div>`;
  }

  let series = [], refLines = [], legHtml = "", note = "";
  const yms = sw.yms || [];
  if (mode === "solid_all") {
    if (!yms.length) {
      $("plWasteNote").textContent = "固体廃棄物推移データがありません（fetch_plant_ext.py を実行してください）";
      return;
    }
    const mkPts = (arr, lbl) => yms.map((ym, i) => arr?.[i] != null ? {x: Date.parse(ym + "-15"), y: arr[i], tip: `${ym} | ${lbl}: ${fmtInt(arr[i])} m³`} : null).filter(Boolean);
    series = [
      {name: "瓦礫類 合計", color: "#2563eb", connect: true, radius: 1.5, width: 2.2, points: mkPts(sw.rubble_total, "瓦礫類 合計")},
      {name: "伐採木 合計", color: "#b45309", connect: true, radius: 1.5, width: 1.9, points: mkPts(sw.trees_total, "伐採木 合計")},
      {name: "使用済保護衣等", color: "#dc2626", connect: true, radius: 1.4, width: 1.8, points: mkPts(sw.suits_total, "使用済保護衣等")},
    ];
    if (lt.rubble?.cap_m3) refLines = [{y: lt.rubble.cap_m3, label: `瓦礫類 保管容量 (${fmtInt(lt.rubble.cap_m3)} m³)`, color: "#64748b", dash: [5, 4]}];
    legHtml = `<span class="legend-item"><span class="swatch" style="background:#2563eb"></span>瓦礫類 合計（m³）</span>`
            + `<span class="legend-item"><span class="swatch" style="background:#b45309"></span>伐採木 合計（m³）</span>`
            + `<span class="legend-item"><span class="swatch" style="background:#dc2626"></span>使用済保護衣等（m³）</span>`
            + (lt.rubble?.cap_m3 ? `<span class="legend-item"><span class="swatch dashed" style="border-top-color:#64748b"></span>瓦礫類 保管容量 (${fmtInt(lt.rubble.cap_m3)} m³)</span>` : "");
    note = `※ ${yms[0]}〜${lt.as_of}（${yms.length}ヶ月）。瓦礫類はタンク解体・工事に伴い増加傾向だが、伐採木・使用済保護衣は焼却設備の稼働で大幅減少。別途、焼却灰等の放射性固体廃棄物が${fmtInt(lt.ash?.vol_m3)} m³（占有率${lt.ash?.occ_pct}%）。`;
  } else if (mode === "rubble_brk") {
    const defs = [
      ["屋外集積(0.1mSv/h以下)", "#2563eb", sw.rubble_outdoor],
      ["固体廃棄物貯蔵庫", "#991b1b", sw.rubble_storage],
      ["シート養生(0.1〜1mSv/h)", "#16a34a", sw.rubble_sheet],
      ["覆土式・容器(1〜30mSv/h)", "#ea580c", sw.rubble_soil],
    ];
    series = defs.map(([nm, col, arr]) => ({
      name: nm, color: col, connect: true, radius: 1.4,
      points: yms.map((ym, i) => arr?.[i] != null ? {x: Date.parse(ym + "-15"), y: arr[i], tip: `${ym} | ${nm}: ${fmtInt(arr[i])} m³`} : null).filter(Boolean),
    }));
    legHtml = defs.map(([nm, col]) => `<span class="legend-item"><span class="swatch" style="background:${col}"></span>${nm}</span>`).join("");
    note = `※ 2028年度内までに水処理二次廃棄物・再利用対象を除く固体廃棄物の屋外一時保管を解消する目標の下、固体廃棄物貯蔵庫（赤線）への集約が進行中。`;
  } else if (mode === "trees_brk") {
    const defs = [
      ["伐採木 合計", "#0f172a", sw.trees_total],
      ["一時保管槽(枝・葉)", "#92400e", sw.trees_tank],
      ["屋外集積(幹・根・枝・葉)", "#f59e0b", sw.trees_outdoor],
    ];
    series = defs.map(([nm, col, arr]) => ({
      name: nm, color: col, connect: true, radius: 1.5, width: nm.includes("合計") ? 2.2 : 1.7,
      points: yms.map((ym, i) => arr?.[i] != null ? {x: Date.parse(ym + "-15"), y: arr[i], tip: `${ym} | ${nm}: ${fmtInt(arr[i])} m³`} : null).filter(Boolean),
    }));
    if (lt.trees?.cap_m3) refLines = [{y: lt.trees.cap_m3, label: `伐採木 保管容量 (${fmtInt(lt.trees.cap_m3)} m³)`, color: "#64748b", dash: [5, 4]}];
    legHtml = defs.map(([nm, col]) => `<span class="legend-item"><span class="swatch" style="background:${col}"></span>${nm}</span>`).join("");
    const trMax = Math.max(...(sw.trees_total || []).filter(v => v != null));
    const trYm = yms[(sw.trees_total || []).indexOf(trMax)] || "-";
    note = `※ 最大は${trYm}の ${fmtInt(trMax)} m³。その後は焼却等で減り、${lt.as_of}時点で ${fmtInt(lt.trees?.vol_m3)} m³（最大時の${lt.trees ? (lt.trees.vol_m3 / trMax * 100).toFixed(0) : "-"}%、保管容量の占有率 ${lt.trees?.occ_pct}%）。`;
  } else if (mode === "sec_vessels") {
    const defs = [
      ["使用済ベッセル・HIC計", "#0f172a", 9, 2.3],
      ["ALPS保管容器 (HIC)", "#d97706", 4, 1.8],
      ["キュリオン使用済ベッセル", "#2563eb", 2, 1.6],
      ["サリー使用済ベッセル", "#16a34a", 3, 1.6],
      ["ALPS使用済ベッセル", "#9333ea", 6, 1.6],
    ];
    series = defs.map(([nm, col, idx, wth]) => ({
      name: nm, color: col, connect: true, radius: 1.3, width: wth,
      points: sec.filter(r => r[idx] != null).map(r => ({x: Date.parse(r[0]), y: r[idx], tip: `${r[0]} | ${nm}: ${fmtInt(r[idx])} 本・体`})),
    }));
    refLines = [{y: 6884, label: "使用済吸着塔 保管容量 (6,884体)", color: "#dc2626", dash: [5, 4]}];
    legHtml = defs.map(([nm, col]) => `<span class="legend-item"><span class="swatch" style="background:${col}"></span>${nm}</span>`).join("")
            + `<span class="legend-item"><span class="swatch dashed" style="border-top-color:#dc2626"></span>保管容量 (6,884体)</span>`;
    note = `※ 2011年6月〜${lastSec ? lastSec[0] : "-"}（${sec.length}週）。水処理に伴い使用済吸着塔・HICが継続的に蓄積（最新 ${lastSec ? fmtInt(lastSec[9]) : "-"} 体／容量 6,884 体＝占有率約 ${lastSec ? (lastSec[9] / 6884 * 100).toFixed(0) : "-"}%）。`;
  } else {
    series = [
      {name: "濃縮廃液 (m³)", color: "#dc2626", connect: true, radius: 1.4, width: 2.0, points: wd.filter(r => r[2] != null).map(r => ({x: Date.parse(r[0]), y: r[2], tip: `${r[0]} | 濃縮廃液: ${fmtInt(r[2])} m³ (容量 ${fmtInt(r[7]||10300)} m³)`}))},
      {name: "AREVA廃スラッジ (m³)", color: "#7c3aed", connect: true, radius: 1.4, width: 2.0, points: sec.filter(r => r[1] != null).map(r => ({x: Date.parse(r[0]), y: r[1], tip: `${r[0]} | AREVA廃スラッジ: ${fmtInt(r[1])} m³ (容量 700 m³)`}))},
    ];
    refLines = [
      {y: 10300, label: "濃縮廃液タンク容量 (10,300 m³)", color: "#dc2626", dash: [5, 4]},
      {y: 700, label: "廃スラッジ保管容量 (700 m³)", color: "#7c3aed", dash: [5, 4]},
    ];
    legHtml = `<span class="legend-item"><span class="swatch" style="background:#dc2626"></span>濃縮廃液（m³・水位計0%以上）</span>`
            + `<span class="legend-item"><span class="swatch" style="background:#7c3aed"></span>AREVA 廃スラッジ（m³）</span>`;
    note = `※ 濃縮廃液（最新 ${lastWd ? fmtInt(lastWd[2]) : "-"} m³、DS約100m³含め占有率${lastWd ? ((lastWd[2] + 100) / 10300 * 100).toFixed(0) : "-"}%）とAREVA廃スラッジ（最新 ${lastSec ? fmtInt(lastSec[1]) : "-"} m³、占有率${lastSec ? (lastSec[1] / 700 * 100).toFixed(0) : "-"}%）の長期保管推移。`;
  }
  const wasteTitles = {
    solid_all: "固体廃棄物 保管量の推移（瓦礫類・伐採木・使用済保護衣等、m³）",
    rubble_brk: "瓦礫類 保管区分別内訳の推移（m³）",
    trees_brk: "伐採木 保管区分別内訳の推移（m³）",
    sec_vessels: "水処理二次廃棄物 使用済ベッセル・HIC等 累計本数の推移",
    sec_sludge: "水処理二次廃棄物 廃スラッジ・濃縮廃液 保管量の推移（m³）",
  };
  drawTimeScatter("plWasteChart", series, {log: false, refLines, title: wasteTitles[mode] || ""});
  $("plWasteLegend").innerHTML = legHtml;
  $("plWasteNote").textContent = note;
}

function renderPlantRoH3() {
  const ro = PEXT.ro_h3;
  if (!ro || !ro.dates || !ro.dates.length) {
    $("plRoNote").textContent = "RO装置入口データがありません（fetch_plant_ext.py を実行してください）";
    return;
  }
  const useLog = $("plRoScaleBtn").dataset.log === "1";
  const showConn = $("plRoConnChk").checked;
  const showAnnot = $("plRoAnnotChk").checked;
  const pts = [];
  for (let i = 0; i < ro.dates.length; i++) {
    const d = ro.dates[i], v = ro.values[i], src = ro.sources?.[i] || "";
    if (v == null) continue;
    pts.push({
      x: Date.parse(d), y: v,
      color: src === "water_pdf" ? "#991b1b" : "#dc2626",
      tip: `${d} | RO装置入口 トリチウム(H-3)\n濃度: ${fmtInt(v)} Bq/L (${(v / 60000).toFixed(1)}×告示濃度限度)\n出典: ${src === "water_pdf" ? "月次 水処理設備分析結果PDF" : "東電 exit.pdf 参考図"}`,
    });
  }
  const latestV = ro.values[ro.values.length - 1];
  const latestD = ro.dates[ro.dates.length - 1];
  const maxV = Math.max(...ro.values);
  const minV = Math.min(...ro.values);
  $("plRoKpis").innerHTML = `
    <div class="mini-kpi"><div class="lbl">最新濃度 (${latestD})</div><div class="val" style="color:#dc2626">${fmtInt(latestV)} <span style="font-size:0.72rem;color:var(--muted)">Bq/L</span></div></div>
    <div class="mini-kpi"><div class="lbl">告示濃度限度比 (6万Bq/L)</div><div class="val">${(latestV / 60000).toFixed(1)} <span style="font-size:0.72rem;color:var(--muted)">倍</span></div></div>
    <div class="mini-kpi"><div class="lbl">全期間最大 → 最小</div><div class="val" style="font-size:0.9rem">${fmtInt(maxV)} → ${fmtInt(minV)}</div></div>
    <div class="mini-kpi"><div class="lbl">収録点数 (2011〜)</div><div class="val">${fmtInt(ro.dates.length)} <span style="font-size:0.72rem;color:var(--muted)">点</span></div></div>`;

  const annotations = [];
  if (showAnnot) {
    // 3つの主要変動ピークに矢印付き注記を配置（ユーザー提示の公式図と一致）
    const findPeakNear = (startIso, endIso) => {
      let best = null;
      for (let i = 0; i < ro.dates.length; i++) {
        if (ro.dates[i] >= startIso && ro.dates[i] <= endIso) {
          if (!best || ro.values[i] > best.y) best = {x: Date.parse(ro.dates[i]), y: ro.values[i]};
        }
      }
      return best;
    };
    const p18 = findPeakNear("2018-01-01", "2018-08-01");
    const p22 = findPeakNear("2022-05-01", "2023-01-01");
    const p25 = findPeakNear("2025-05-01", "2026-03-01");
    if (p18) annotations.push({x: p18.x, y: p18.y, dx: 22, dy: 52, label: "建屋水位の\n低下操作等による影響"});
    if (p22) annotations.push({x: p22.x, y: p22.y, dx: 0, dy: 58, label: "地震に伴う\nPCV水位低下による影響"});
    if (p25) annotations.push({x: p25.x, y: p25.y, dx: -24, dy: 56, label: "1号S/C水位低下\nによる影響"});
  }
  const refLines = [{y: 60000, label: "告示濃度限度 (60,000 Bq/L)", color: "#2563eb", dash: [8, 5], width: 2.0}];
  drawTimeScatter("plRoChart", [
    {name: "トリチウム(RO装置入口)", color: "#dc2626", connect: showConn, radius: 2.8, points: pts},
  ], {
    log: useLog,
    logMin: 10000,
    logMax: 10000000,
    showAlps: true,
    refLines,
    annotations,
  });
  $("plRoLegend").innerHTML = `
    <span class="legend-item"><span class="swatch circle" style="background:#dc2626"></span>トリチウム（RO装置入口）</span>
    <span class="legend-item"><span class="swatch dashed" style="border-top-color:#2563eb"></span>告示濃度限度 (60,000 Bq/L)</span>
    <span class="legend-item"><span class="swatch dashed" style="border-top-color:#0284c7"></span>ALPS処理水放出開始 (2023/8/24)</span>`;
  $("plRoNote").textContent = `出典: ${ro.source}（2011/9〜${latestD}・計${ro.dates.length}点。ALPS処理してもトリチウム濃度は変わらないため、RO装置入口濃度が新規発生処理水のトリチウム水準を示す）`;
}

function renderPlantAlpsRatio() {
  const al = PEXT.alps_ratio;
  if (!al || !al.bands || !al.bands.length) {
    $("plAlpsRatioNote").textContent = "ALPS処理水・処理途上水比率データがありません（fetch_plant_ext.py を実行してください）";
    return;
  }
  const mode = $("plAlpsRatioMode").value;
  const lv = al.live || {};
  const tk = al.tanks || {};
  $("plAlpsRatioKpis").innerHTML = `
    <div class="mini-kpi"><div class="lbl">ALPS処理水 (&lt;1倍)</div><div class="val" style="color:#2563eb">${al.lt1_pct}% <span style="font-size:0.72rem;color:var(--muted)">(${fmtInt(al.lt1_m3)} m³)</span></div></div>
    <div class="mini-kpi"><div class="lbl">処理途上水 (≧1倍)</div><div class="val" style="color:#ea580c">${al.ge1_pct}% <span style="font-size:0.72rem;color:var(--muted)">(${fmtInt(al.ge1_m3)} m³)</span></div></div>
    <div class="mini-kpi"><div class="lbl">放出前比 貯蔵減少</div><div class="val" style="color:#15803d">-${fmtInt(lv.net_decrease_m3)} <span style="font-size:0.72rem;color:var(--muted)">m³ (-${lv.net_decrease_pct ?? "-"}%)</span></div></div>
    <div class="mini-kpi"><div class="lbl">ALPSタンク基数</div><div class="val">${tk.alps_tanks_now ? fmtInt(tk.alps_tanks_now) : "-"} <span style="font-size:0.72rem;color:var(--muted)">基 (${esc(tk.alps_tanks_delta || "")})</span></div></div>`;

  // Stacked 100% bar of the 5 bands
  const tot = al.total_filled_m3 || 1;
  $("plAlpsStackWrap").innerHTML = `<div class="alps-stack-bar" title="満水タンク内訳 (${al.snapshot_date}現在)">` +
    al.bands.map(b => {
      const w = (b.m3 / tot * 100).toFixed(1);
      return `<div class="alps-stack-seg" style="width:${w}%;background:${b.color}" title="${esc(b.label)}: ${fmtInt(b.m3)} m³ (${b.pct}%)">${b.pct >= 9 ? `${b.pct}%` : ""}</div>`;
    }).join("") + `</div>`;

  if (mode === "bands") {
    const labels = al.bands.map(b => b.label.replace(/（.*?）/g, ""));
    drawYearlyCompare("plAlpsRatioChart", labels, [
      {name: "満水タンク貯留量 (m³)", color: "#2563eb", values: al.bands.map(b => b.m3)},
    ], {
      bar: true, log: false,
      yFmt: fmtAxisJp,
      tipFmt: v => `${fmtInt(v)} m³ (${(v / tot * 100).toFixed(1)}%)`,
      title: `ALPS処理水（告示比<1）vs 処理途上水（≧1）5区分内訳（${al.snapshot_date}現在、m³）`,
    });
    $("plAlpsRatioLegend").innerHTML = al.bands.map(b =>
      `<span class="legend-item"><span class="swatch" style="background:${b.color}"></span>${esc(b.label)}: ${fmtInt(b.m3)}m³ (${b.pct}%)</span>`
    ).join("");
    $("plAlpsRatioNote").textContent = `※ ${al.snapshot_date}時点の満水タンク推定値（計${fmtInt(tot)}m³）。処理途上水（告示比≧1）は2026年度第4四半期より既設ALPSで二次処理を開始予定。最新全体貯蔵量: ${fmtInt(lv.storage_m3)}m³ (${lv.as_of || "-"}時点、累計放出 ${fmtInt(lv.cum_discharged_m3)}m³ / 新規発生 ${fmtInt(lv.new_generated_m3)}m³)`;
  } else {
    // Post-discharge weekly trajectory (2023/08 -> latest)
    const wPost = (ACC.water || []).filter(r => r[0] >= "2023-06-01" && r[1] != null);
    const sWater = wPost.map(r => ({x: Date.parse(r[0]), y: r[1], tip: `${r[0]}\nALPS処理水等 貯蔵量: ${fmtInt(r[1])} m³\n(2023/8放出前比: ${fmtInt(r[1] - (lv.pre_discharge_m3 || 1336502))} m³)`}));
    // Cumulative discharge volume at each batch end
    const disPts = [];
    let cumV = 0;
    for (const d of (ACC.discharge || [])) {
      cumV += (d[5] || 0);
      const m = String(d[2] || "").match(/(\d{4})[./年](\d{1,2})[./月](\d{1,2})/g);
      const ds = m && m.length ? m[m.length - 1].replace(/[年./]/g, "-").replace(/月/g, "-").replace(/日/g, "") : null;
      if (ds) {
        const parts = ds.split("-").filter(Boolean);
        if (parts.length === 3) {
          const iso = `${parts[0]}-${parts[1].padStart(2,"0")}-${parts[2].padStart(2,"0")}`;
          disPts.push({x: Date.parse(iso), y: cumV, tip: `第${d[0]}回放出終了 (${iso})\n累計放出量: ${fmtInt(cumV)} m³ (今回 ${fmtInt(d[5])} m³)`});
        }
      }
    }
    const refLines = [{y: lv.pre_discharge_m3 || 1336502, label: "放出前貯蔵量 (1,336,502 m³)", color: "#64748b"}];
    drawTimeScatter("plAlpsRatioChart", [
      {name: "ALPS処理水等 貯蔵量(m³)", color: "#1d6fd6", connect: true, radius: 1.8, points: sWater},
      {name: "累計海洋放出量(m³)", color: "#0d9488", connect: true, radius: 2.6, points: disPts},
    ], {log: false, showAlps: true, refLines, title: "ALPS処理水 海洋放出開始以降（2023/8〜）のタンク貯蔵・放出収支（m³）"});
    $("plAlpsRatioLegend").innerHTML = `
      <span class="legend-item"><span class="swatch" style="background:#1d6fd6"></span>ALPS処理水等 貯蔵量（m³）</span>
      <span class="legend-item"><span class="swatch" style="background:#0d9488"></span>海洋放出 累計放出量（m³）</span>
      <span class="legend-item"><span class="swatch dashed" style="border-top-color:#0284c7"></span>ALPS処理水放出開始 (2023/8/24)</span>`;
    $("plAlpsRatioNote").textContent = `放出開始(2023/8)以降、累計 ${fmtInt(lv.cum_discharged_m3)} m³ を放出し、新規発生 ${fmtInt(lv.new_generated_m3)} m³ を差し引いた純減は ${fmtInt(lv.net_decrease_m3)} m³（-${lv.net_decrease_pct ?? "-"}%）。`;
  }
}

function renderPlantReactor() {
  const pp = PEXT.plant_params;
  if (!pp || !pp.weeks || !pp.weeks.length) {
    $("plReactorNote").textContent = "プラント関連パラメータデータがありません（fetch_plant_ext.py を実行してください）";
    return;
  }
  const mode = $("plReactorMode").value;
  const unitMeta = [
    ["1", "1号機", "#1d6fd6"],
    ["2", "2号機", "#dc2626"],
    ["3", "3号機", "#15803d"],
  ];
  const uStr = mode === "inj" ? "m³/h" : "℃";
  const mLbl = mode === "pcv" ? "PCV温度" : mode === "rpv" ? "RPV底部温度" : "合計炉注水流量";
  const series = [];
  const kpis = [];
  for (const [u, lbl, col] of unitMeta) {
    const arr = pp.units?.[u]?.[mode] || [];
    const pts = [];
    let lastV = null, lastW = "-";
    for (let i = 0; i < pp.weeks.length; i++) {
      const v = arr[i];
      if (v === null || v === undefined) continue;
      lastV = v; lastW = pp.weeks[i];
      pts.push({x: Date.parse(pp.weeks[i]), y: v, tip: `${pp.weeks[i]}週 | ${lbl} ${mLbl}: ${fmtNum(v, 2)} ${uStr}`});
    }
    series.push({name: lbl, color: col, connect: true, radius: 1.4, maxGapDays: 35, points: pts});
    kpis.push(`<div class="mini-kpi"><div class="lbl">${lbl} 最新 (${lastW})</div><div class="val" style="color:${col}">${lastV !== null ? fmtNum(lastV, 1) : "-"} <span style="font-size:0.72rem;color:var(--muted)">${uStr}</span></div></div>`);
  }
  $("plReactorKpis").innerHTML = kpis.join("");
  const refLines = mode !== "inj" ? [{y: 100, label: "冷温停止目安 100℃", color: "#dc2626"}] : [];
  const reaTitle = `1〜3号機 ${mLbl}の推移（${uStr}、2012〜最新）`;
  drawTimeScatter("plReactorChart", series, {log: false, refLines, title: reaTitle});
  $("plReactorLegend").innerHTML = unitMeta.map(([,l,c]) => `<span class="legend-item"><span class="swatch" style="background:${c}"></span>${l} ${mLbl} (${uStr})</span>`).join("");
  $("plReactorNote").textContent = `出典: ${pp.source}（2012〜${pp.as_of}・計${pp.weeks.length}週）。1〜3号機ともに20℃〜30℃台で安定推移し、注水量も段階的に低減（6〜9 → 1.4〜2.5 m³/h）。`;
}

const MP_COLORS = ["#1d6fd6","#0284c7","#dc2626","#ea580c","#d97706","#15803d","#0d9488","#7c3aed"];
function renderPlantMp() {
  const mp = PEXT.mp_dose;
  if (!mp || !mp.dates || !mp.dates.length) {
    $("plMpNote").textContent = "モニタリングポストデータがありません（fetch_plant_ext.py を実行してください）";
    return;
  }
  const grp = $("plMpGroup").value;
  const useLog = $("plMpScaleBtn").dataset.log === "1";
  const keys = grp === "high" ? ["MP-3","MP-4","MP-5","MP-8"]
             : grp === "low" ? ["MP-1","MP-2","MP-6","MP-7"]
             : ["MP-1","MP-2","MP-3","MP-4","MP-5","MP-6","MP-7","MP-8"];

  const series = [];
  let latestVals = [], firstVals = [];
  for (const k of keys) {
    const idx = parseInt(k.split("-")[1], 10) - 1;
    const col = MP_COLORS[idx % MP_COLORS.length];
    const arr = mp.mps?.[k] || [];
    const pts = [];
    let fv = null, lv = null;
    for (let i = 0; i < mp.dates.length; i++) {
      const v = arr[i];
      if (v === null || v === undefined || (useLog && v <= 0)) continue;
      if (fv === null) fv = v;
      lv = v;
      pts.push({x: Date.parse(mp.dates[i]), y: v, tip: `${mp.dates[i]} | ${k}: ${fmtNum(v, 3)} μSv/h`});
    }
    if (fv !== null) firstVals.push(fv);
    if (lv !== null) latestVals.push({k, v: lv});
    series.push({name: k, color: col, connect: true, radius: 1.4, points: pts});
  }
  const maxNow = latestVals.length ? latestVals.reduce((a,b) => b.v > a.v ? b : a) : null;
  const minNow = latestVals.length ? latestVals.reduce((a,b) => b.v < a.v ? b : a) : null;
  const maxStart = firstVals.length ? Math.max(...firstVals) : null;
  const redPct = (maxStart && maxNow) ? ((1 - maxNow.v / maxStart) * 100).toFixed(0) : "-";
  $("plMpKpis").innerHTML = `
    <div class="mini-kpi"><div class="lbl">最新最大 (${mp.as_of})</div><div class="val">${maxNow ? `${fmtNum(maxNow.v, 3)}` : "-"} <span style="font-size:0.72rem;color:var(--muted)">μSv/h (${maxNow?.k||""})</span></div></div>
    <div class="mini-kpi"><div class="lbl">最新最小</div><div class="val">${minNow ? `${fmtNum(minNow.v, 3)}` : "-"} <span style="font-size:0.72rem;color:var(--muted)">μSv/h (${minNow?.k||""})</span></div></div>
    <div class="mini-kpi"><div class="lbl">2012年比 低減率</div><div class="val" style="color:#15803d">-${redPct}% <span style="font-size:0.72rem;color:var(--muted)">(${maxStart ? fmtNum(maxStart,2) : "-"}→)</span></div></div>`;

  const mpTitle = grp === "high" ? "敷地境界モニタリングポスト（MP-3・4・5・8）空間線量率の推移（μSv/h）"
    : grp === "low" ? "敷地境界モニタリングポスト（MP-1・2・6・7）空間線量率の推移（μSv/h）"
    : "敷地境界モニタリングポスト（MP-1〜8）空間線量率の推移（μSv/h）";
  drawTimeScatter("plMpChart", series, {log: useLog, logFloor: 0.1, title: mpTitle});
  $("plMpLegend").innerHTML = keys.map(k => {
    const col = MP_COLORS[(parseInt(k.split("-")[1], 10) - 1) % MP_COLORS.length];
    return `<span class="legend-item"><span class="swatch" style="background:${col}"></span>${k}</span>`;
  }).join("");
  $("plMpNote").textContent = `出典: ${mp.source}（2012/10〜${mp.as_of}・${mp.dates.length}点）。敷地境界8ポスト全てで空間線量率は2012年比約9割低減。`;
}

function renderPlantGw() {
  const mode = $("plGwMode").value;
  if (mode === "gwd") {
    const gwd = ACC.gwd || [];
    drawTimeScatter("plGwChart", [
      {name:"③合計(①+②)", color:"#0f294a", connect:true, radius:1.8, points: gwd.filter(r=>r[5]!=null).map(r=>({x:Date.parse(r[0]), y:r[5], tip:`${r[0]}〜${r[1]}\n③合計: ${r[5]} m³/日 (①流入:${r[3]} / ②移送:${r[4]})`}))},
      {name:"①建屋流入量", color:"#1d6fd6", connect:true, radius:1.8, points: gwd.filter(r=>r[3]!=null).map(r=>({x:Date.parse(r[0]), y:r[3], tip:`${r[0]}〜${r[1]}\n①建屋流入量: ${r[3]} m³/日`}))},
      {name:"②ドレン移送量", color:"#ea580c", connect:true, radius:1.8, points: gwd.filter(r=>r[2]!=null).map(r=>({x:Date.parse(r[0]), y:r[2], tip:`${r[0]}〜${r[1]} (${r[7]})\n②タービン建屋移送量: ${r[2]} m³/日`}))},
    ], {log:false, title:"建屋への地下水・雨水流入量 ＆ 地下水ドレン移送量（m³/日）"});
    $("plGwLegend").innerHTML = `<span class="legend-item"><span class="swatch" style="background:#0f294a"></span>③合計(①+②)</span><span class="legend-item"><span class="swatch" style="background:#1d6fd6"></span>①建屋地下水・雨水流入</span><span class="legend-item"><span class="swatch" style="background:#ea580c"></span>②地下水ドレン建屋移送</span>`;
    $("plGwSrc").innerHTML = `出典: <a href="https://www.tepco.co.jp/decommission/information/committee/roadmap_progress/index-j.html" target="_blank" rel="noopener">廃炉・汚染水・処理水対策チーム「滞留水の貯蔵状況／建屋流入量・地下水ドレン移送量」</a>`;
  } else if (mode === "vol") {
    drawTimeScatter("plGwChart", [
      {name:"サブドレン", color:"#15803d", connect:true, radius:2.4, points: (ACC.subdrain_m||[]).map(r=>({x:Date.parse(r[0]+"-15"), y:r[1], tip:`${r[0]} サブドレン: ${fmtInt(r[1])} m³ (${r[4]}回)`}))},
      {name:"バイパス", color:"#0284c7", connect:true, radius:2.4, points: (ACC.bypass_m||[]).map(r=>({x:Date.parse(r[0]+"-15"), y:r[1], tip:`${r[0]} バイパス: ${fmtInt(r[1])} m³ (${r[4]}回)`}))},
    ], {log:false, title:"サブドレン・地下水バイパス 月間排水量の推移（m³）"});
    $("plGwLegend").innerHTML = `<span class="legend-item"><span class="swatch" style="background:#15803d"></span>サブドレン月間排水量(m³)</span><span class="legend-item"><span class="swatch" style="background:#0284c7"></span>地下水バイパス月間排水量(m³)</span>`;
    $("plGwSrc").innerHTML = `出典: <a href="https://www.tepco.co.jp/decommission/progress/watermanagement/groundwater_drain/index-j.html" target="_blank" rel="noopener">東京電力「サブドレン・地下水ドレン排水実績」「地下水バイパス排水実績」</a>`;
  } else if (mode === "rain") {
    drawTimeScatter("plGwChart", [
      {name:"浪江降水量", color:"#0284c7", connect:true, radius:2.4, points: (ACC.rain_m||[]).map(r=>({x:Date.parse(r[0]+"-15"), y:r[1], tip:`${r[0]} 浪江月間降水量: ${fmtNum(r[1],1)} mm`}))},
    ], {log:false, title:"気象庁 浪江 月間降水量の推移（mm/月）"});
    $("plGwLegend").innerHTML = `<span class="legend-item"><span class="swatch" style="background:#0284c7"></span>気象庁 浪江 月間降水量（mm/月）— 建屋流入量・排水路スパイクの降雨影響確認用</span>`;
    $("plGwSrc").innerHTML = `出典: <a href="https://www.data.jma.go.jp/stats/etrn/" target="_blank" rel="noopener">気象庁 アメダス観測所「浪江」過去の気象データ（月間降水量）</a>`;
  } else {
    drawTimeScatter("plGwChart", [
      {name:"サブドレンH-3", color:"#15803d", connect:true, radius:2.4, points: (ACC.subdrain_m||[]).map(r=>({x:Date.parse(r[0]+"-15"), y:r[3], tip:`${r[0]} サブドレン H-3排出: ${fmtNum(r[3],2)} GBq`}))},
      {name:"バイパスH-3", color:"#0284c7", connect:true, radius:2.4, points: (ACC.bypass_m||[]).map(r=>({x:Date.parse(r[0]+"-15"), y:r[3], tip:`${r[0]} バイパス H-3排出: ${fmtNum(r[3],2)} GBq`}))},
    ], {log:false, title:"サブドレン・地下水バイパス 月間トリチウム（H-3）排出量の推移（GBq）"});
    $("plGwLegend").innerHTML = `<span class="legend-item"><span class="swatch" style="background:#15803d"></span>サブドレン月間H-3排出量(GBq)</span><span class="legend-item"><span class="swatch" style="background:#0284c7"></span>地下水バイパス月間H-3排出量(GBq)</span>`;
    $("plGwSrc").innerHTML = `出典: <a href="https://www.tepco.co.jp/decommission/progress/watermanagement/groundwater_drain/index-j.html" target="_blank" rel="noopener">東京電力「サブドレン・地下水ドレン／地下水バイパス排水実績」</a>`;
  }
}

const DRAIN_META = [
  ["drain_K","K排水路","#d9483b"],["drain_A","A排水路","#ea580c"],["drain_mono","物揚場","#d97706"],
  ["drain_BC","BC排水路","#15803d"],["drain_C","C排水路","#0d9488"],["drain_D","D排水路","#2563eb"],["drain_56","5・6号機","#7c3aed"],
];
function renderPlantDrain() {
  const target = $("plDrainTarget").value;
  const nuc = $("plDrainNuc").value;
  const agg = $("plDrainAgg").value;
  const nucIdx = nuc === "Cs-137" ? 2 : nuc === "全β" ? 3 : 4;
  const isRate = agg === "det_rate";
  $("plDrainScaleBtn").style.display = isRate ? "none" : "";
  const useLog = !isRate && $("plDrainScaleBtn").dataset.log === "1";

  const activeMeta = target === "all" ? DRAIN_META : DRAIN_META.filter(([sid]) => sid === target);
  const series = [];
  for (const [sid, lbl, col] of activeMeta) {
    const rows = STATIONS[sid]?.media?.drain || [];
    const byYm = new Map();
    for (const r of rows) {
      const v = r[nucIdx];
      if (v === null || v === undefined || v === "-") continue;
      const ym = r[0].slice(0, 7);
      if (!byYm.has(ym)) byYm.set(ym, []);
      byYm.get(ym).push(v);
    }
    const ptsMain = [], ptsHi = [];
    for (const [ym, arr] of [...byYm.entries()].sort()) {
      const dets = arr.filter(x => typeof x === "number");
      const loMean = dets.reduce((a, b) => a + b, 0) / arr.length;
      const hiMean = arr.reduce((a, x) => a + (typeof x === "number" ? x : (parseLim(x) ?? 0)), 0) / arr.length;
      const ts = Date.parse(ym + "-15");
      const detInfo = `検出 ${dets.length}/${arr.length}日 (${(dets.length/arr.length*100).toFixed(0)}%)`;

      if (agg === "both") {
        const tipBoth = `${ym} | ${lbl} (${nuc})\n下限平均 (ND=0): ${fmtNum(loMean, 2)} Bq/L\n上限平均 (ND=DL): ${fmtNum(hiMean, 2)} Bq/L\n${detInfo}`;
        if (!useLog || loMean > 0) ptsMain.push({x: ts, y: loMean, tip: tipBoth});
        if (!useLog || hiMean > 0) ptsHi.push({x: ts, y: hiMean, hollow: true, tip: tipBoth});
      } else {
        let y = null;
        if (agg === "det_rate") y = (dets.length / arr.length) * 100;
        else if (agg === "det_mean") y = dets.length ? dets.reduce((a,b)=>a+b,0)/dets.length : null;
        else if (agg === "nd0_mean") y = loMean;
        else if (agg === "dl_mean") y = hiMean;
        else if (agg === "max") y = dets.length ? Math.max(...dets) : 0;
        if (y === null || (useLog && y <= 0)) continue;
        const extraBounds = (agg === "nd0_mean" || agg === "dl_mean")
          ? `\n(下限0: ${fmtNum(loMean, 2)} 〜 上限DL: ${fmtNum(hiMean, 2)} Bq/L)` : "";
        ptsMain.push({
          x: ts, y,
          tip: `${ym} | ${lbl} (${nuc})\n表示値: ${isRate ? y.toFixed(1)+"%" : fmtNum(y,2)+" Bq/L"}${extraBounds}\n${detInfo}`,
        });
      }
    }
    series.push({name: lbl, color: col, connect: true, radius: 2.2, points: ptsMain});
    if (agg === "both") {
      series.push({name: lbl + "(上限DL)", color: col, connect: true, dashed: true, radius: 1.8, points: ptsHi});
    }
  }
  const isH3 = nuc === "H-3";
  const drnTargetLbl = target === "all" ? "構内排水路（全7地点）" : (activeMeta[0]?.[1] || target);
  const drnAggLbl = $("plDrainAgg").selectedOptions[0]?.textContent?.trim() || "";
  drawTimeScatter("plDrainChart", series, {log: useLog, logFloor: 0.1, showAlps: isH3, title: `${drnTargetLbl}｜${nuc} 月次推移（${drnAggLbl}）`});
  let legHtml = activeMeta.map(([,l,c]) => `<span class="legend-item"><span class="swatch" style="background:${c}"></span>${l}</span>`).join("");
  if (agg === "both") {
    legHtml += `<span class="legend-item" style="margin-left:8px"><span class="swatch" style="background:#475569"></span>実線: 下限(ND=0)</span>`
             + `<span class="legend-item"><span class="swatch dashed" style="border-top-color:#475569"></span>破線: 上限(ND=検出限界)</span>`;
  }
  if (isH3) {
    legHtml += `<span class="legend-item"><span class="swatch dashed" style="border-top-color:#0284c7"></span>ALPS処理水放出開始 (2023/8/24)</span>`;
  }
  $("plDrainLegend").innerHTML = legHtml;
}

function renderPlantWorkers() {
  const mode = $("plWorkMode").value;
  if (mode === "workers") {
    const pts = (ACC.workers||[]).map(r => ({x:Date.parse(r[0]+"-15"), y:r[1], tip:`${r[0]}: ${fmtInt(r[1])} 人/日`}));
    drawTimeScatter("plWorkChart", [{name:"作業員数", color:"#0f294a", connect:true, radius:2.4, points:pts}], {log:false, title:"平日1日あたりの平均作業員数の推移（人/日）"});
    $("plWorkLegend").innerHTML = `<span class="legend-item"><span class="swatch" style="background:#0f294a"></span>平日1日あたり平均作業員数（人/日）</span>`;
    $("plWorkSrc").innerHTML = `出典: <a href="https://www.tepco.co.jp/decommission/information/committee/roadmap_progress/index-j.html" target="_blank" rel="noopener">廃炉・汚染水・処理水対策チーム「廃炉・汚染水・処理水対策の概要」</a>（PDF図6グラフから自動読取・自己較正済）`;
  } else if (mode === "exp_avg" || mode === "exp_max") {
    const ex = ACC.exposure || [];
    const yrs = ex.map(r => r[0]);
    const iT = mode === "exp_avg" ? 3 : 5, iC = mode === "exp_avg" ? 4 : 6;
    drawYearlyCompare("plWorkChart", yrs, [
      {name:"東電社員", color:"#1d6fd6", values: ex.map(r => r[iT])},
      {name:"協力企業", color:"#d9483b", values: ex.map(r => r[iC])},
    ], {bar:true, log:false, yFmt:v=>String(v), tipFmt:v=>fmtNum(v,2)+" mSv", title: mode === "exp_avg" ? "作業者 年度別平均被ばく線量の推移（mSv）" : "作業者 年度別最大被ばく線量の推移（mSv）"});
    $("plWorkLegend").innerHTML = `<span class="legend-item"><span class="swatch" style="background:#1d6fd6"></span>東電社員</span><span class="legend-item"><span class="swatch" style="background:#d9483b"></span>協力企業</span>`;
    $("plWorkSrc").innerHTML = `出典: <a href="https://www.tepco.co.jp/decommission/data/exposure/index-j.html" target="_blank" rel="noopener">東京電力「福島第一原子力発電所作業者の被ばく線量の評価状況」月次PDF（表3 年度累積線量）</a>`;
  } else if (mode === "nucia_yr") {
    const recs = NUCIA.records || [];
    const byYr = new Map();
    for (const r of recs) {
      const yr = (r.date || "").slice(0, 4);
      if (!yr) continue;
      if (!byYr.has(yr)) byYr.set(yr, {T: 0, M: 0, S: 0});
      const b = byYr.get(yr);
      b[r.kubun] = (b[r.kubun] || 0) + 1;
    }
    const yrs = [...byYr.keys()].sort();
    drawYearlyCompare("plWorkChart", yrs, [
      {name: "T:トラブル(法令報告)", color: "#dc2626", values: yrs.map(y => byYr.get(y).T)},
      {name: "M:保全品質情報", color: "#d97706", values: yrs.map(y => byYr.get(y).M)},
      {name: "S:その他情報", color: "#2563eb", values: yrs.map(y => byYr.get(y).S)},
    ], {bar: true, log: false, yFmt: v => String(v), tipFmt: v => fmtInt(v) + " 件", title: "NUCIA 福島第一 年別登録件数の推移（件）"});
    $("plWorkLegend").innerHTML = `
      <span class="legend-item"><span class="swatch" style="background:#dc2626"></span>T:トラブル情報（法令報告）</span>
      <span class="legend-item"><span class="swatch" style="background:#d97706"></span>M:保全品質情報</span>
      <span class="legend-item"><span class="swatch" style="background:#2563eb"></span>S:その他情報（号機なし共通含む全${fmtInt(recs.length)}件）</span>`;
    $("plWorkSrc").innerHTML = `出典: <a href="https://www.nucia.jp/nucia/kn/KnTroubleSearch.do?reSearchFlg=1" target="_blank" rel="noopener">JANSI 原子力施設情報公開ライブラリー「NUCIA」（福島第一 2011/3/11〜）</a>`;
  } else {
    const ft = ACC.futeki || [];
    const lbs = ft.map(r => r[0].replace("20","'"));
    drawYearlyCompare("plWorkChart", lbs, [
      {name:"総件数", color:"#475569", values: ft.map(r => r[1])},
      {name:"G1+G2 / CAQ高+中", color:"#dc2626", values: ft.map(r => (r[2]||0)+(r[3]||0)+(r[6]||0)+(r[7]||0))},
    ], {bar:true, log:false, yFmt:v=>String(v), tipFmt:v=>fmtInt(v)+" 件", title:"不適合件数の四半期推移（件）"});
    $("plWorkLegend").innerHTML = `<span class="legend-item"><span class="swatch" style="background:#475569"></span>四半期総件数（旧G区分＋新CAQ区分統合）</span><span class="legend-item"><span class="swatch" style="background:#dc2626"></span>上位区分（G1+G2 / CAQ高+中）</span>`;
    $("plWorkSrc").innerHTML = `出典: <a href="https://www.tepco.co.jp/decommission/data/deviation/index-j.html" target="_blank" rel="noopener">東京電力「不適合の発生・処理状況」四半期公表PDF</a>`;
  }
}

let trbFiltered = [];
let selectedTrbKey = null;
const TRB_BY_KEY = new Map();

function showTroubleDetail(key) {
  const item = TRB_BY_KEY.get(key);
  const box = $("nuciaDetailBox");
  if (!item) { box.style.display = "none"; selectedTrbKey = null; return; }
  selectedTrbKey = key;
  document.querySelectorAll("#plTrbTable tbody tr").forEach(tr => {
    tr.classList.toggle("trb-selected", tr.dataset.tkey === key);
  });
  const sec = (title, body) => body ? `<div class="nucia-sec"><h4>${esc(title)}</h4><pre>${esc(body)}</pre></div>` : "";

  if (item.rec) {
    const rec = item.rec;
    const atts = (rec.attachments || []).length
      ? `<div class="nucia-sec"><h4>添付資料・プレスリリース（${rec.attachments.length}件・NUCIA公式PDF）</h4><div class="nucia-att-list">` +
        rec.attachments.map(a => `<a href="${esc(a.url)}" target="_blank" rel="noopener">📄 ${esc(a.name)}</a>`).join("") +
        `</div></div>` : "";
    const impactParts = [
      rec.plant_impact ? `発電所への影響: ${rec.plant_impact}` : "",
      rec.env_impact ? `外部への放射能影響: ${rec.env_impact}` : "",
      rec.safety_violation ? `保安規定違反: ${rec.safety_violation}` : "",
    ].filter(Boolean).join("\n");

    box.innerHTML = `
      <div class="nucia-detail-head">
        <div>
          <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
            <span class="nucia-badge nb-${esc(rec.kubun)}">NUCIA-${esc(rec.kubun)} ${esc(rec.kubun_label)}</span>
            <b style="font-size:1rem;color:#0f294a">${esc(rec.title)}</b>
          </div>
          <div class="nucia-detail-meta">
            <span>報告書番号: <b>${esc(rec.report_no)}</b> (通番 ${esc(rec.id)})</span>
            <span>発生日時: <b>${esc(rec.occurred_at || rec.date)}</b></span>
            <span>対象: <b>${esc(rec.plant)}</b></span>
            <span>状態: <b>${esc(rec.status)}</b></span>
            ${rec.suihei ? `<span>水平展開: <b>${esc(rec.suihei)}</b></span>` : ""}
            ${rec.law_basis ? `<span>法令根拠: <b>${esc(rec.law_basis)}</b></span>` : ""}
            ${rec.ines ? `<span>INES: <b>${esc(rec.ines)}</b></span>` : ""}
            <span>登録日: ${esc(rec.reg_date || "-")}${rec.upd_date ? ` / 更新日: ${esc(rec.upd_date)}` : ""}</span>
          </div>
        </div>
        <div class="ctrl-group" style="flex-shrink:0">
          <a class="btn primary" href="${esc(rec.url)}" target="_blank" rel="noopener" style="text-decoration:none">NUCIA原文を開く ↗</a>
          <button class="btn js-trb-close">閉じる</button>
        </div>
      </div>
      ${sec("発生箇所（設備・系統・機器・部品）", rec.location)}
      ${sec(rec.kubun === "S" ? "事象の概要" : "事象発生時の状況", rec.summary)}
      ${sec("原因調査の概要", rec.investigation)}
      ${sec("事象の原因" + (rec.cause_cat ? `（${rec.cause_cat.replace(/\n/g, " / ")}）` : ""), rec.cause)}
      ${sec("再発防止対策", rec.countermeasure)}
      ${sec("影響評価・保安規定等", impactParts)}
      ${atts}`;
  } else {
    const yr = (item.date || "").slice(0, 4);
    const mailArcUrl = yr >= "2011" ? `https://www.tepco.co.jp/press/mail/${yr}/` : "https://www.tepco.co.jp/press/mail/";
    box.innerHTML = `
      <div class="nucia-detail-head">
        <div>
          <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
            <span class="nucia-badge nb-mail">${esc(item.ref || "一斉メール")}</span>
            <b style="font-size:1rem;color:#0f294a">${esc(item.title)}</b>
          </div>
          <div class="nucia-detail-meta">
            <span>発生日: <b>${esc(item.date)}</b></span>
            <span>分類: <b>${esc(item.cat)}</b></span>
            <span>出典: <b>${esc(item.ref || "福一事故各種データ集 トラブルシート")}</b></span>
          </div>
        </div>
        <div class="ctrl-group" style="flex-shrink:0">
          <a class="btn primary" href="${esc(mailArcUrl)}" target="_blank" rel="noopener" style="text-decoration:none">東電一斉メール一覧(${esc(yr)}年) ↗</a>
          <button class="btn js-trb-close">閉じる</button>
        </div>
      </div>
      ${sec("本文・内容詳細（続報含む）", item.body || "（詳細本文の記載なし）")}`;
  }
  box.style.display = "block";
  const closeBtn = box.querySelector(".js-trb-close");
  if (closeBtn) closeBtn.onclick = () => {
    box.style.display = "none";
    selectedTrbKey = null;
    document.querySelectorAll("#plTrbTable tbody tr").forEach(tr => tr.classList.remove("trb-selected"));
  };
}

function renderPlantTrouble() {
  const srcFilter = $("plTrbSource").value;
  const unitFilter = $("plTrbUnit").value;
  const cat = $("plTrbCat").value;
  const q = $("plTrbSearch").value.trim().toLowerCase();

  TRB_BY_KEY.clear();
  const mailRows = (ACC.trouble || []).map((r, idx) => {
    const body = r[4] || "";
    const obj = {
      key: `mail_${idx}`,
      date: r[0] || "",
      source: "mail",
      kubun: "mail",
      badge: "一斉メール",
      plant: "福島第一（メール）",
      cat: r[2] || "その他",
      title: r[1] || "",
      ref: r[3] || "一斉メール",
      body,
      searchBlob: `${r[0]} ${r[1]} ${r[2]} ${r[3]} ${body}`.toLowerCase(),
      rec: null,
    };
    TRB_BY_KEY.set(obj.key, obj);
    return obj;
  });
  const nuciaRows = (NUCIA.records || []).map(r => {
    const obj = {
      key: `nucia_${r.id}`,
      date: r.date || "",
      source: "nucia_" + r.kubun,
      kubun: r.kubun,
      badge: `NUCIA-${r.kubun}`,
      plant: r.plant || "福島第一",
      cat: r.category || "その他",
      title: r.title || "",
      ref: `${r.report_no} (${r.status})`,
      body: r.summary || "",
      searchBlob: `${r.date} ${r.report_no} ${r.plant} ${r.title} ${r.location||""} ${r.summary||""} ${r.cause||""} ${r.countermeasure||""}`.toLowerCase(),
      rec: r,
    };
    TRB_BY_KEY.set(obj.key, obj);
    return obj;
  });

  const byK = NUCIA.by_kubun || {};
  const mailWithBody = mailRows.filter(m => m.body).length;
  $("plTrbKpis").innerHTML = `
    <div class="mini-kpi"><div class="lbl">NUCIA 合計 (2011/3/11〜)</div><div class="val">${fmtInt(nuciaRows.length)} <span style="font-size:0.72rem;color:var(--muted)">件 (共通 ${fmtInt(NUCIA.unitless_count||0)})</span></div></div>
    <div class="mini-kpi"><div class="lbl">NUCIA-T (法令報告)</div><div class="val" style="color:#dc2626">${fmtInt(byK.T || 0)} <span style="font-size:0.72rem;color:var(--muted)">件</span></div></div>
    <div class="mini-kpi"><div class="lbl">NUCIA-M (保全品質)</div><div class="val" style="color:#d97706">${fmtInt(byK.M || 0)} <span style="font-size:0.72rem;color:var(--muted)">件</span></div></div>
    <div class="mini-kpi"><div class="lbl">NUCIA-S (その他)</div><div class="val" style="color:#2563eb">${fmtInt(byK.S || 0)} <span style="font-size:0.72rem;color:var(--muted)">件</span></div></div>
    <div class="mini-kpi"><div class="lbl">東電 一斉メール等</div><div class="val">${fmtInt(mailRows.length)} <span style="font-size:0.72rem;color:var(--muted)">件 (詳細付 ${fmtInt(mailWithBody)})</span></div></div>`;

  const combined = [...nuciaRows, ...mailRows];
  trbFiltered = combined.filter(x => {
    if (srcFilter === "mail" && x.source !== "mail") return false;
    if (srcFilter === "nucia_all" && !x.source.startsWith("nucia_")) return false;
    if (srcFilter.startsWith("nucia_") && srcFilter !== "nucia_all" && x.source !== srcFilter) return false;
    if (unitFilter === "common") {
      if (x.source === "mail" || x.plant !== "福島第一") return false;
    } else if (unitFilter) {
      const m = x.plant.match(/\d/g);
      if (!m || !m.includes(unitFilter)) return false;
    }
    if (cat && x.cat !== cat) return false;
    if (q && !x.searchBlob.includes(q)) return false;
    return true;
  }).sort((a, b) => (b.date || "").localeCompare(a.date || "") || (b.rec ? 1 : 0) - (a.rec ? 1 : 0));

  $("plTrbNote").textContent = `表示対象: ${fmtInt(trbFiltered.length)} 件（最新300件を表示・CSV出力は全抽出件数対応）。※NUCIA・東電一斉メールのいずれの行もクリックすると下に詳細本文（続報・原因・対策・添付PDF）を表示します。`;

  const cls = c => c==="地震・津波"?"eq":c==="火災報知器"?"fire":c==="設備・漏えい等"?"dev":c==="傷病・安全"?"inj":"";
  $("plTrbTable").innerHTML = `<thead><tr><th>発生日</th><th>出典/区分</th><th>対象/号機</th><th>分類</th><th>件名・事案内容</th><th>報告書番号/出典</th></tr></thead><tbody>` +
    trbFiltered.slice(0, 300).map(x => `<tr class="clickable ${x.key === selectedTrbKey ? 'trb-selected' : ''}" data-tkey="${esc(x.key)}">
      <td>${esc(x.date)}</td>
      <td><span class="nucia-badge nb-${esc(x.kubun)}">${esc(x.badge)}</span></td>
      <td style="font-size:0.8rem;color:var(--muted)">${esc(x.plant)}</td>
      <td><span class="cat-tag ${cls(x.cat)}">${esc(x.cat)}</span></td>
      <td style="white-space:normal;min-width:320px"><b>${esc(x.title)}</b></td>
      <td style="color:var(--muted);font-size:0.8rem">${esc(x.ref)}</td>
    </tr>`).join("") + "</tbody>";

  $("plTrbTable").querySelectorAll("tbody tr[data-tkey]").forEach(tr => {
    tr.onclick = () => {
      showTroubleDetail(tr.dataset.tkey);
      $("nuciaDetailBox").scrollIntoView({behavior: "smooth", block: "nearest"});
    };
  });
}

$("plDisMetric").addEventListener("change", renderPlantDischarge);
$("plWaterCsvBtn").onclick = () => downloadCsv(
  "fukushima_water_storage.csv",
  ["基準日","ALPS等処理水(m3)","Sr処理水等(m3)","建屋滞留水合計(m3)","タンク合計(m3)","総貯蔵量(m3)","処理水タンク容量(m3)","1号建屋","2号建屋","3号建屋","4号建屋"],
  ACC.water || []
);
$("plDisCsvBtn").onclick = () => downloadCsv(
  "fukushima_alps_discharge.csv",
  ["回次","年度","放出期間","トリチウム総量(兆Bq)","3km以内最大濃度(Bq/L)","放出量(m3)"],
  ACC.discharge || []
);
$("plAlpsRatioCsvBtn").onclick = () => {
  const al = PEXT.alps_ratio || {};
  downloadCsv(
    "fukushima_alps_ratio_bands.csv",
    ["時点","区分","種別","満水タンク貯留量(m3)","割合(%)"],
    (al.bands || []).map(b => [al.snapshot_date || "", b.label, b.kind === "alps_lt1" ? "ALPS処理水(<1)" : "処理途上水(>=1)", b.m3, b.pct])
  );
};
$("plGwCsvBtn").onclick = () => {
  const mode = $("plGwMode").value;
  if (mode === "gwd") {
    downloadCsv("fukushima_gwd_inflow.csv", ["開始日","終了日","地下水ドレン移送量(m3/日)","①建屋流入量(m3/日)","②ドレン移送(m3/日)","③合計(m3/日)","降水量(mm)","出典"], ACC.gwd || []);
  } else if (mode === "rain") {
    downloadCsv("namie_monthly_rain.csv", ["年月","浪江月間降水量(mm)"], ACC.rain_m || []);
  } else {
    const byYm = new Map();
    for (const r of (ACC.subdrain_m || [])) byYm.set(r[0], {ym:r[0], sv:r[1], sc:r[2], sh:r[3], sn:r[4]});
    for (const r of (ACC.bypass_m || [])) {
      const o = byYm.get(r[0]) || {ym:r[0]};
      o.bv = r[1]; o.bc = r[2]; o.bh = r[3]; o.bn = r[4];
      byYm.set(r[0], o);
    }
    const rows = [...byYm.values()].sort((a,b) => a.ym.localeCompare(b.ym))
      .map(o => [o.ym, o.sv??"", o.sc??"", o.sh??"", o.sn??"", o.bv??"", o.bc??"", o.bh??"", o.bn??""]);
    downloadCsv("fukushima_subdrain_bypass_monthly.csv",
      ["年月","サブドレン排水量(m3)","サブドレン累計(m3)","サブドレンH-3(GBq)","サブ回数","バイパス排水量(m3)","バイパス累計(m3)","バイパスH-3(GBq)","バイパス回数"], rows);
  }
};
$("plDrainCsvBtn").onclick = () => {
  const target = $("plDrainTarget").value;
  const nuc = $("plDrainNuc").value;
  const nucIdx = nuc === "Cs-137" ? 2 : nuc === "全β" ? 3 : 4;
  const activeMeta = target === "all" ? DRAIN_META : DRAIN_META.filter(([sid]) => sid === target);
  const outRows = [];
  for (const [sid, lbl] of activeMeta) {
    const rows = STATIONS[sid]?.media?.drain || [];
    const byYm = new Map();
    for (const r of rows) {
      const v = r[nucIdx];
      if (v === null || v === undefined || v === "-") continue;
      const ym = r[0].slice(0, 7);
      if (!byYm.has(ym)) byYm.set(ym, []);
      byYm.get(ym).push(v);
    }
    for (const [ym, arr] of [...byYm.entries()].sort()) {
      const dets = arr.filter(x => typeof x === "number");
      const loMean = dets.reduce((a,b) => a+b, 0) / arr.length;
      const hiMean = arr.reduce((a,x) => a + (typeof x === "number" ? x : (parseLim(x) ?? 0)), 0) / arr.length;
      const mx = dets.length ? Math.max(...dets) : 0;
      outRows.push([ym, lbl, nuc, arr.length, dets.length, (dets.length/arr.length*100).toFixed(1), loMean.toFixed(3), hiMean.toFixed(3), mx]);
    }
  }
  downloadCsv(`fukushima_drainage_${nuc}.csv`, ["年月","排水路","核種","測定日数","検出日数","検出率(%)","下限平均ND=0(Bq/L)","上限平均ND=DL(Bq/L)","月最大値(Bq/L)"], outRows);
};
$("plAirMode").addEventListener("change", renderPlantAir);
$("plAirScaleBtn").onclick = e => {
  const b = e.currentTarget;
  b.dataset.log = b.dataset.log === "1" ? "0" : "1";
  b.textContent = b.dataset.log === "1" ? "対数軸 (Log)" : "線形軸 (0〜)";
  b.classList.toggle("active-toggle", b.dataset.log === "1");
  renderPlantAir();
};
$("plAirCsvBtn").onclick = () => downloadCsv(
  "fukushima_air_release_bq_per_h.csv",
  ["年月","1号機(Bq/時)","2号機(Bq/時)","3号機(Bq/時)","4号機(Bq/時)","1〜4号機合計(Bq/時)"],
  ACC.air || []
);
$("plWorkCsvBtn").onclick = () => {
  const mode = $("plWorkMode").value;
  if (mode === "workers") {
    downloadCsv("fukushima_workers_monthly.csv", ["年月","平日1日あたり平均作業員数(人/日)"], ACC.workers || []);
  } else if (mode === "exp_avg" || mode === "exp_max") {
    downloadCsv("fukushima_worker_exposure.csv", ["年度","東電人数","協力人数","東電平均(mSv)","協力平均(mSv)","東電最大(mSv)","協力最大(mSv)","備考"], ACC.exposure || []);
  } else if (mode === "nucia_yr") {
    const byYr = new Map();
    for (const r of (NUCIA.records || [])) {
      const yr = (r.date || "").slice(0, 4);
      if (!yr) continue;
      if (!byYr.has(yr)) byYr.set(yr, {T:0, M:0, S:0});
      byYr.get(yr)[r.kubun] = (byYr.get(yr)[r.kubun] || 0) + 1;
    }
    const rows = [...byYr.keys()].sort().map(y => [y, byYr.get(y).T, byYr.get(y).M, byYr.get(y).S, byYr.get(y).T + byYr.get(y).M + byYr.get(y).S]);
    downloadCsv("fukushima_nucia_yearly.csv", ["年","T:トラブル(法令報告)","M:保全品質情報","S:その他情報","合計"], rows);
  } else {
    downloadCsv("fukushima_futeki_quarterly.csv", ["四半期","総件数","G1","G2","G3","G対象外","CAQ高","CAQ中","CAQ低","非CAQ"], ACC.futeki || []);
  }
};
$("plAlpsNucSel").addEventListener("change", renderPlantAlpsNuclides);
$("plAlpsNucMetric").addEventListener("change", renderPlantAlpsNuclides);
$("plAlpsNucCsvBtn").onclick = () => {
  const an = PEXT.alps_nuclides || {};
  const nucs = an.detected_nuclides || [];
  const hdr = ["回次","放出期間","放出量(m3)","告示濃度比総和", ...nucs.flatMap(n => [`${n}_濃度(Bq/L)`, `${n}_放出量(Bq)`])];
  const rows = (an.batches || []).map(b => [
    b.batch, b.period, b.vol_m3, b.ratio_sum ?? "",
    ...nucs.flatMap(n => [b.conc?.[n] ?? "ND", b.bq?.[n] ?? 0]),
  ]);
  downloadCsv("alps_discharge_non_tritium_by_batch.csv", hdr, rows);
};
$("plAlpsNucTotCsvBtn").onclick = () => {
  const an = PEXT.alps_nuclides || {};
  downloadCsv(
    "alps_discharge_non_tritium_totals.csv",
    ["核種","検出回数","総回数","累計放出量(Bq)","累計放出量(億Bq)","最大濃度(Bq/L)","最新濃度(Bq/L)","告示濃度限度(Bq/L)"],
    (an.totals || []).map(t => [t.nuc, t.det_cnt, an.batch_count || "", t.total_bq, t.total_oku_bq, t.max_bql ?? "", t.last_bql ?? "ND", t.limit_bql ?? ""])
  );
};
$("plWaterDetMode").addEventListener("change", renderPlantWaterDetail);
$("plWaterDetCsvBtn").onclick = () => downloadCsv(
  "fukushima_weekly_water_detail.csv",
  ["日付","RO処理水_淡水(m3)","濃縮廃液(m3)","濃縮塩水(m3)","PMB滞留水(m3)","HTI滞留水(m3)","RO容量(m3)","濃縮廃液容量(m3)","Sr容量(m3)","原子炉注水日量(m3/日)","ALPS週処理量(m3/週)","2号水位(TP+mm)","3号水位(TP+mm)","PMB水位(TP+mm)","HTI水位(TP+mm)"],
  ACC.water_detail || []
);
$("plWasteMode").addEventListener("change", renderPlantWaste);
$("plWasteCsvBtn").onclick = () => {
  const mode = $("plWasteMode").value;
  if (mode.startsWith("sec_")) {
    downloadCsv(
      "fukushima_secondary_waste_weekly.csv",
      ["日付","AREVA廃スラッジ(m3)","キュリオン(本)","サリー(本)","ALPS_HIC(基)","ALPSカラム(塔)","ALPSベッセル(本)","モバイル(本)","フィルター(本)","使用済ベッセル等計"],
      ACC.sec_waste || []
    );
  } else {
    const sw = PEXT.solid_waste || {};
    const yms = sw.yms || [];
    downloadCsv(
      "fukushima_solid_waste_monthly.csv",
      ["年月","瓦礫類合計(m3)","瓦礫_屋外集積(m3)","瓦礫_シート養生(m3)","瓦礫_覆土式容器(m3)","瓦礫_貯蔵庫(m3)","伐採木合計(m3)","伐採木_屋外(m3)","伐採木_一時保管槽(m3)","使用済保護衣等(m3)"],
      yms.map((ym, i) => [
        ym, sw.rubble_total?.[i]??"", sw.rubble_outdoor?.[i]??"", sw.rubble_sheet?.[i]??"",
        sw.rubble_soil?.[i]??"", sw.rubble_storage?.[i]??"", sw.trees_total?.[i]??"",
        sw.trees_outdoor?.[i]??"", sw.trees_tank?.[i]??"", sw.suits_total?.[i]??"",
      ])
    );
  }
};
$("plRoAnnotChk").addEventListener("change", renderPlantRoH3);
$("plRoConnChk").addEventListener("change", renderPlantRoH3);
$("plRoScaleBtn").onclick = e => {
  const b = e.currentTarget;
  b.dataset.log = b.dataset.log === "1" ? "0" : "1";
  b.textContent = b.dataset.log === "1" ? "対数軸 (Log)" : "線形軸 (0〜)";
  b.classList.toggle("active-toggle", b.dataset.log === "1");
  renderPlantRoH3();
};
$("plRoCsvBtn").onclick = () => {
  const ro = PEXT.ro_h3;
  if (!ro || !ro.dates) return;
  downloadCsv("ro_inlet_tritium.csv", ["採取日","H-3濃度(Bq/L)","出典"],
    ro.dates.map((d,i) => [d, ro.values[i], ro.sources?.[i] || ""]));
};
$("plAlpsRatioMode").addEventListener("change", renderPlantAlpsRatio);
$("plReactorMode").addEventListener("change", renderPlantReactor);
$("plReaCsvBtn").onclick = () => {
  const pp = PEXT.plant_params;
  if (!pp || !pp.weeks) return;
  downloadCsv("fukushima_reactor_pcv_inj.csv",
    ["週代表日","1号PCV(℃)","2号PCV(℃)","3号PCV(℃)","1号RPV(℃)","2号RPV(℃)","3号RPV(℃)","1号注水(m3/h)","2号注水(m3/h)","3号注水(m3/h)"],
    pp.weeks.map((w,i) => [w, pp.units["1"].pcv[i], pp.units["2"].pcv[i], pp.units["3"].pcv[i],
      pp.units["1"].rpv[i], pp.units["2"].rpv[i], pp.units["3"].rpv[i],
      pp.units["1"].inj[i], pp.units["2"].inj[i], pp.units["3"].inj[i]]));
};
$("plMpGroup").addEventListener("change", renderPlantMp);
$("plMpScaleBtn").onclick = e => {
  const b = e.currentTarget;
  b.dataset.log = b.dataset.log === "1" ? "0" : "1";
  b.textContent = b.dataset.log === "1" ? "対数軸 (Log)" : "線形軸 (0〜)";
  b.classList.toggle("active-toggle", b.dataset.log === "1");
  renderPlantMp();
};
$("plMpCsvBtn").onclick = () => {
  const mp = PEXT.mp_dose;
  if (!mp || !mp.dates) return;
  const cols = ["MP-1","MP-2","MP-3","MP-4","MP-5","MP-6","MP-7","MP-8"];
  downloadCsv("fukushima_monitoring_posts.csv", ["日付", ...cols.map(c => c + "(μSv/h)")],
    mp.dates.map((d,i) => [d, ...cols.map(c => mp.mps[c][i])]));
};
$("plGwMode").addEventListener("change", renderPlantGw);
$("plDrainTarget").addEventListener("change", renderPlantDrain);
$("plDrainNuc").addEventListener("change", renderPlantDrain);
$("plDrainAgg").addEventListener("change", renderPlantDrain);
$("plDrainScaleBtn").onclick = e => {
  const b = e.currentTarget;
  b.dataset.log = b.dataset.log === "1" ? "0" : "1";
  b.textContent = b.dataset.log === "1" ? "対数軸 (Log)" : "線形軸 (0〜)";
  b.classList.toggle("active-toggle", b.dataset.log === "1");
  renderPlantDrain();
};
$("plWorkMode").addEventListener("change", renderPlantWorkers);
$("plTrbSource").addEventListener("change", renderPlantTrouble);
$("plTrbUnit").addEventListener("change", renderPlantTrouble);
$("plTrbCat").addEventListener("change", renderPlantTrouble);
$("plTrbSearch").addEventListener("input", renderPlantTrouble);
$("plTrbCsvBtn").onclick = () => downloadCsv(
  "fukushima_troubles_nucia.csv",
  ["発生日","出典/区分","対象/号機","分類","件名","報告書番号/出典","法令根拠","INES","発生箇所","本文・概要・発生状況","原因調査","原因","再発防止対策","NUCIA URL"],
  trbFiltered.map(x => [
    x.date, x.badge, x.plant, x.cat, x.title, x.ref,
    x.rec?.law_basis || "", x.rec?.ines || "", x.rec?.location || "",
    x.rec ? (x.rec.summary || "") : (x.body || ""), x.rec?.investigation || "", x.rec?.cause || "",
    x.rec?.countermeasure || "", x.rec?.url || "",
  ])
);

// ====================================================================
// PART C2: PORT LEAKAGE ESTIMATION & REVERSE PATHWAY ATTRIBUTION
// ====================================================================
let leakInitialized = false;
let leakState = {
  nuc: "H-3",
  baseModel: "vor",
  scope: "avg12",
  period: "post_wall",
  scale: "lin",
  method: "both",
  decomp: "balance",
  drainBound: "max",
};
let leakMainCsvRows = [], leakDecompCsvRows = [], leakDrainChCsvRows = [], leakSummaryCsvRows = [];

function leakFmtOku(v, digits=1) {
  if (v === null || v === undefined || !Number.isFinite(v)) return "-";
  if (Math.abs(v) >= 10000) return `${(v / 10000).toFixed(2)}兆`;
  if (Math.abs(v) >= 100) return `${v.toFixed(0)}億`;
  if (Math.abs(v) >= 10) return `${v.toFixed(1)}億`;
  if (Math.abs(v) >= 0.1) return `${v.toFixed(digits)}億`;
  if (Math.abs(v) > 0) return `${(v * 10000).toFixed(0)}万`;
  return "0";
}

function leakFmtRange(lo, hi, isCnic=false) {
  if (lo === null && hi === null) return "-";
  if (lo !== null && hi === null) return isCnic ? `≈0 〜 ${leakFmtOku(lo)}（全件ND・DL上限）` : `${leakFmtOku(lo)}（上限なし）`;
  if (lo === null && hi !== null) return `${leakFmtOku(hi)}`;
  return `${leakFmtOku(lo)} 〜 ${leakFmtOku(hi)}`;
}

function leakYmTs(ym) {
  return Date.parse(ym + "-15T00:00:00Z");
}

function syncLeakPills(containerId, activeVal) {
  const box = $(containerId);
  if (!box) return;
  box.querySelectorAll(".leak-pill").forEach(b => b.classList.toggle("active", b.dataset.val === activeVal));
}

function filterLeakMonths(allM) {
  const per = leakState.period;
  if (!allM.length) return [];
  const lastYm = allM[allM.length - 1].ym;
  const lastY = parseInt(lastYm.slice(0, 4), 10);
  const lastMo = parseInt(lastYm.slice(5, 7), 10);
  if (per === "post_wall") return allM.filter(r => r.ym >= "2015-11");
  if (per === "last5y") {
    const cut = `${lastY - 5}-${String(lastMo).padStart(2, "0")}`;
    return allM.filter(r => r.ym >= cut);
  }
  if (per === "last2y") {
    const cut = `${lastY - 2}-${String(lastMo).padStart(2, "0")}`;
    return allM.filter(r => r.ym >= cut);
  }
  return allM;
}

function initLeakageControls() {
  if (leakInitialized) return;
  const M = PLEAK.monthly || [];
  const flowM = M.filter(r => r.drain && Object.keys(r.drain).length > 0);
  const latestFlowYm = PLEAK.meta?.latest_flow_ym || (flowM.length ? flowM[flowM.length - 1].ym : (M.length ? M[M.length - 1].ym : ""));

  const cSel = $("leakCustomYmSel");
  const revFlow = flowM.slice().reverse();
  cSel.innerHTML =
    `<option value="">他の月を指定…</option>` +
    revFlow.map(r => `<option value="${r.ym}">${r.ym}${r.ym === latestFlowYm ? " (最新確定)" : (r.ym === "2023-05" ? " (CNIC検証)" : "")}</option>`).join("");

  // 最新確定月ピルのラベルに年月を明示
  const latestBtn = $("leakScopePills")?.querySelector('[data-val="latest"]');
  if (latestBtn && latestFlowYm) latestBtn.textContent = `最新確定月 (${latestFlowYm})`;

  const bindPills = (cid, key, onPick) => {
    const box = $(cid);
    if (!box) return;
    box.querySelectorAll(".leak-pill").forEach(btn => {
      btn.addEventListener("click", () => {
        leakState[key] = btn.dataset.val;
        if (onPick) onPick(btn.dataset.val);
        syncLeakPills(cid, leakState[key]);
        renderLeakageTab();
      });
    });
  };
  bindPills("leakNucPills", "nuc");
  bindPills("leakBaseModelPills", "baseModel", val => {
    syncLeakPills("leakDecompModelPills", val);
  });
  bindPills("leakDecompModelPills", "baseModel", val => {
    syncLeakPills("leakBaseModelPills", val);
  });
  bindPills("leakScopePills", "scope", () => { cSel.value = ""; });
  bindPills("leakPeriodPills", "period", val => {
    // 全期間(2013〜)は桁が2〜3桁変わるため自動で対数、それ以降は直感的な線形へ自動調整（手動上書き可）
    leakState.scale = (val === "all") ? "log" : "lin";
    syncLeakPills("leakScalePills", leakState.scale);
  });
  bindPills("leakScalePills", "scale");
  bindPills("leakMethodPills", "method");
  bindPills("leakDecompPills", "decomp");
  bindPills("leakDrainBoundPills", "drainBound");

  cSel.addEventListener("change", () => {
    if (cSel.value) {
      leakState.scope = cSel.value;
      syncLeakPills("leakScopePills", "__none__");
      renderLeakageTab();
    }
  });

  // Populate Voronoi cell calibration table once
  const cells = PLEAK.meta?.voronoi_cells || [];
  const totV = PLEAK.meta?.voronoi_total_m3 || 0;
  $("leakVorCellsTable").innerHTML =
    `<thead><tr><th>ボロノイ地点</th><th>セル海水容積 (m³)</th><th>構成比</th><th>備考</th></tr></thead><tbody>` +
    cells.map(c => `<tr>
      <td><b>${esc(c.label)}</b></td>
      <td style="text-align:right;font-variant-numeric:tabular-nums">${fmtInt(c.vol_m3)}</td>
      <td style="text-align:right">${c.pct.toFixed(1)}%</td>
      <td style="font-size:0.78rem;color:var(--muted)">${c.id === "port_6_in" ? "2023/7以降 5号機取水口前へ継承" : (c.id === "port_in_west" ? "CNIC簡易法の代表地点" : "")}</td>
    </tr>`).join("") +
    `<tr style="background:#f1f5f9;font-weight:700"><td>Target Area 合計（1〜4号開渠除く）</td><td style="text-align:right">${fmtInt(totV)}</td><td style="text-align:right">100.0%</td><td style="font-size:0.78rem">交換率 0.44/日（Kanda 2013）</td></tr></tbody>`;

  $("leakMainCsvBtn").onclick = () => downloadCsv(
    `port_leakage_${leakState.nuc}.csv`,
    ["年月","核種","ボロノイ下限_ND0(億Bq/月)","ボロノイ上限_NDDL(億Bq/月)","CNIC下限参考_ND0(億Bq/月)","CNIC下位_NDDL(億Bq/月)","CNIC高位_検出値(億Bq/月)","観測地点数"],
    leakMainCsvRows
  );
  $("leakDecompCsvBtn").onclick = () => downloadCsv(
    `port_leakage_pathways_${leakState.nuc}.csv`,
    ["期間","核種","ボロノイ下限(億Bq)","ボロノイ上限(億Bq)","排水路港湾内下限(億Bq)","排水路港湾内上限(億Bq)","サブドレンH3(億Bq)","その他経路逆算下限(億Bq)","その他経路逆算上限(億Bq)","CNIC下位逆算(億Bq)","CNIC高位逆算(億Bq)"],
    leakDecompCsvRows
  );
  $("leakDrainChCsvBtn").onclick = () => downloadCsv(
    `drainage_channels_release_${leakState.nuc}.csv`,
    ["年月","核種","K排水路(億Bq/月)","A排水路_港内(億Bq/月)","物揚場排水路(億Bq/月)","C/BC排水路(億Bq/月)","D排水路(億Bq/月)","港湾内排水路計(億Bq/月)","港湾外排水路参考(億Bq/月)","地下水バイパスH3参考(億Bq/月)"],
    leakDrainChCsvRows
  );
  $("leakSummaryCsvBtn").onclick = () => downloadCsv(
    `fukushima_release_comparison_${leakState.scope}.csv`,
    ["放出経路","放出先","対象時期","Cs-137(億Bq/月)","H-3(億Bq/月)","全β(億Bq/月)","備考"],
    leakSummaryCsvRows
  );
  $("leakAllCsvBtn").onclick = () => {
    const rows = [];
    for (const r of (PLEAK.monthly || [])) {
      for (const nuc of ["Cs-137", "H-3", "全β", "Cs-134"]) {
        const v = r.vor?.[nuc] || {}, c = r.cnic?.[nuc] || {}, d = r.drain?.[nuc] || {}, o = r.other?.[nuc] || {};
        rows.push([
          r.ym, nuc, v.min ?? "", v.max ?? "", c.z ?? "", c.lo ?? "", c.hi ?? "",
          d.in_min ?? "", d.in_max ?? "", nuc === "H-3" ? (r.sub_h3 ?? "") : "",
          o.vor_min ?? "", o.vor_max ?? "", o.cnic_lo ?? "", o.cnic_hi ?? "",
          d.out_max ?? "", nuc === "H-3" ? (r.byp_h3 ?? "") : "", nuc === "Cs-137" ? (r.air_cs ?? "") : ""
        ]);
      }
    }
    downloadCsv(
      "fukushima_port_leakage_monthly_all.csv",
      ["年月","核種","ボロノイ下限(億Bq/月)","ボロノイ上限(億Bq/月)","CNIC下限参考ND0(億Bq/月)","CNIC下位(億Bq/月)","CNIC高位(億Bq/月)","排水路港内下限(億Bq/月)","排水路港内上限(億Bq/月)","サブドレンH3(億Bq/月)","その他逆算_Vor下限(億Bq/月)","その他逆算_Vor上限(億Bq/月)","その他逆算_CNIC下位(億Bq/月)","その他逆算_CNIC高位(億Bq/月)","排水路港外参考上限(億Bq/月)","地下水バイパスH3参考(億Bq/月)","建屋大気放出Cs(億Bq/月)"],
      rows
    );
  };
  leakInitialized = true;
}

function avgRecordsForPeriod(M, selVal) {
  const flowM = M.filter(r => r.drain && Object.keys(r.drain).length > 0);
  if (selVal === "latest") {
    const rec = flowM[flowM.length - 1] || M[M.length - 1];
    return {label: rec ? `${rec.ym}（最新確定月）` : "-", recs: rec ? [rec] : []};
  }
  if (selVal !== "avg12") {
    const rec = M.find(r => r.ym === selVal) || flowM[flowM.length - 1] || M[M.length - 1];
    return {label: rec ? rec.ym : "-", recs: rec ? [rec] : []};
  }
  const last12 = flowM.slice(-12);
  const lbl = last12.length ? `${last12[0].ym}〜${last12[last12.length - 1].ym}（12か月平均）` : "-";
  return {label: lbl, recs: last12};
}

function meanOf(recs, fn) {
  const vals = recs.map(fn).filter(v => v !== null && v !== undefined && Number.isFinite(v));
  return vals.length ? vals.reduce((a, b) => a + b, 0) / vals.length : null;
}

function renderLeakageTab() {
  initLeakageControls();
  const M = PLEAK.monthly || [];
  if (!M.length) {
    $("leakEqFlow").innerHTML = `<div class="leak-eq-box"><div class="leak-eq-title">データ未生成</div><div class="leak-eq-val">-</div><div class="leak-eq-sub">compute_port_leakage.py を実行してください</div></div>`;
    return;
  }

  const nuc = leakState.nuc;
  const useLog = leakState.scale === "log";
  const method = leakState.method;
  const decompMode = leakState.decomp;
  const drainBound = leakState.drainBound;
  const nucLblMap = {"H-3":"H-3（トリチウム）", "Cs-137":"Cs-137", "全β":"全β", "Cs-134":"Cs-134"};
  const nucLbl = nucLblMap[nuc] || nuc;
  const filtered = filterLeakMonths(M);
  const fullMinX = filtered.length ? leakYmTs(filtered[0].ym) : undefined;
  const fullMaxX = filtered.length ? leakYmTs(filtered[filtered.length - 1].ym) : undefined;
  const showAlps = (nuc === "H-3");
  const wallVLine = [{x: Date.parse("2015-10-26T00:00:00Z"), label: "海側遮水壁閉合", color: "#dc2626", dash: [4, 4]}];
  const yOkuFmt = v => {
    if (v === 0) return "0";
    if (Math.abs(v) >= 10000) return `${(v/10000).toFixed(v >= 100000 ? 0 : 1)}兆`;
    if (Math.abs(v) >= 10) return `${fmtInt(Math.round(v))}億`;
    if (Math.abs(v) >= 1) return `${v.toFixed(1)}億`;
    return `${v.toFixed(2)}億`;
  };

  // --- 0) Visual Equation Card & Share Bar & Plain-Japanese Callout ---
  const scopeObj = avgRecordsForPeriod(M, leakState.scope);
  const kr = scopeObj.recs;
  const isCnicBase = (leakState.baseModel === "cnic");
  const modelName = isCnicBase ? "CNIC簡易法（港湾内西側）" : "町田らボロノイ法（8地点）";
  const vorMin = meanOf(kr, r => r.vor?.[nuc]?.min);
  const vorMax = meanOf(kr, r => r.vor?.[nuc]?.max);
  const cnicLo = meanOf(kr, r => r.cnic?.[nuc]?.lo);
  const cnicHi = meanOf(kr, r => r.cnic?.[nuc]?.hi);
  const cnicZ  = meanOf(kr, r => r.cnic?.[nuc]?.z);
  const drMin  = meanOf(kr, r => r.drain?.[nuc]?.in_min);
  const drMax  = meanOf(kr, r => r.drain?.[nuc]?.in_max);
  const kChMax = meanOf(kr, r => r.drain?.[nuc]?.ch_max?.["K排水路"]);
  const subH3  = meanOf(kr, r => r.sub_h3);
  const othVorMin = meanOf(kr, r => r.other?.[nuc]?.vor_min);
  const othVorMax = meanOf(kr, r => r.other?.[nuc]?.vor_max);
  const othCnicLo = meanOf(kr, r => r.other?.[nuc]?.cnic_lo);
  const othCnicHi = meanOf(kr, r => r.other?.[nuc]?.cnic_hi);
  const kShare = (kChMax !== null && drMax && drMax > 0) ? Math.round(kChMax / drMax * 100) : null;
  const alpsAct = PLEAK.meta?.alps_bench?.actual_monthly || {};

  const fmtOthSigned = (lo, hi, cnicFlag=false) => {
    if (lo === null && hi === null) return "-";
    if (cnicFlag && hi === null) {
      return lo <= 0 ? "≈0（既知経路で説明可）" : `≈0 〜 ${leakFmtOku(lo)}（DL上限）`;
    }
    if (lo !== null && lo <= 0) return `≈0 〜 ${leakFmtOku(Math.max(0, hi || 0))}`;
    return leakFmtRange(lo, hi, cnicFlag);
  };
  const vorTotTxt = leakFmtRange(vorMin, vorMax, false);
  const cnicTotTxt = leakFmtRange(cnicLo, cnicHi, true);
  const othVorTxt = fmtOthSigned(othVorMin, othVorMax, false);
  const othCnicTxt = fmtOthSigned(othCnicLo, othCnicHi, true);

  const actTotTxt = isCnicBase ? cnicTotTxt : vorTotTxt;
  const altTotTxt = isCnicBase ? `町田らボロノイ法: ${vorTotTxt} /月` : `CNIC簡易法（港湾内西側）: ${cnicTotTxt} /月`;
  const actOthTxt = isCnicBase ? othCnicTxt : othVorTxt;
  const altOthTxt = isCnicBase ? `ボロノイ基準: ${othVorTxt} /月` : `CNIC基準: ${othCnicTxt} /月`;
  const actTotLo = isCnicBase ? (cnicHi !== null ? cnicLo : (cnicZ ?? 0)) : vorMin;
  const actTotHi = isCnicBase ? (cnicHi !== null ? cnicHi : cnicLo) : vorMax;

  $("leakEqHeading").innerHTML = `<span class="leak-step-badge">全体像</span>${esc(nucLbl)} の専用港漏洩量と経路別逆算【${esc(modelName)}】（${esc(scopeObj.label)}・月次）`;

  $("leakEqFlow").innerHTML = `
    <div class="leak-eq-box c-total" style="border-top-color:${isCnicBase ? "#dc2626" : "#1d4ed8"};background:${isCnicBase ? "#fef2f2" : "#eff6ff"}">
      <div class="leak-eq-title">① 専用港からの漏洩量（${isCnicBase ? "CNIC簡易法" : "町田らボロノイ法"}）</div>
      <div class="leak-eq-val">${actTotTxt} <span style="font-size:0.78rem;font-weight:600;color:#475569">Bq/月</span></div>
      <div class="leak-eq-sub">${isCnicBase ? "港湾内西側・水深5.5m(ND=DL)〜6.0m(検出値)" : "港湾8地点・下限(ND=0)〜上限(ND=DL)"}<br><b>比較</b>：${esc(altTotTxt)}</div>
    </div>
    <div class="leak-eq-op">＝</div>
    <div class="leak-eq-box c-drain">
      <div class="leak-eq-title">② 構内排水路（港湾内流入計）</div>
      <div class="leak-eq-val">${leakFmtRange(drMin, drMax)} <span style="font-size:0.78rem;font-weight:600;color:#475569">Bq/月</span></div>
      <div class="leak-eq-sub">確定流量×濃度（K・A・物揚場・C/BC・D）<br>${kShare !== null ? `うち最大源 <b>K排水路が約 ${kShare}%</b>` : "港湾内流入5系統の合算"}</div>
    </div>
    ${nuc === "H-3" ? `
    <div class="leak-eq-op">＋</div>
    <div class="leak-eq-box c-sub">
      <div class="leak-eq-title">②' サブドレン等浄化水</div>
      <div class="leak-eq-val">${leakFmtOku(subH3)} <span style="font-size:0.78rem;font-weight:600;color:#475569">Bq/月</span></div>
      <div class="leak-eq-sub">専用港内へ計画排水される既知のH-3<br>（ALPS処理水は港湾外1km沖のため別枠）</div>
    </div>` : ""}
    <div class="leak-eq-op">＋</div>
    <div class="leak-eq-box c-other">
      <div class="leak-eq-title">③ その他経路 逆算（${isCnicBase ? "CNIC基準" : "ボロノイ基準"}）</div>
      <div class="leak-eq-val" style="color:#b45309">${actOthTxt} <span style="font-size:0.78rem;font-weight:600;color:#78350f">Bq/月</span></div>
      <div class="leak-eq-sub">護岸地下水浸透・海底土再懸濁・未確認経路等<br><b>比較</b>：${esc(altOthTxt)}</div>
    </div>`;

  // Dual Stacked Proportion Bars (Both Voronoi Upper AND CNIC High/DL side-by-side!)
  const makeShareRow = (label, totRef, accent) => {
    const den = Math.max(1e-6, totRef || 0);
    const pD = Math.min(100, Math.max(0, (drMax || 0) / den * 100));
    const pS = nuc === "H-3" ? Math.min(100 - pD, Math.max(0, (subH3 || 0) / den * 100)) : 0;
    const pO = Math.max(0, 100 - pD - pS);
    return `<div style="margin-bottom:6px">
      <div style="display:flex;justify-content:space-between;align-items:center;font-size:0.77rem;color:#475569">
        <span><b style="color:${accent}">${esc(label)}</b>（合計 ${leakFmtOku(totRef)} Bq/月 基準）</span>
        <span>排水路 <b>${pD.toFixed(1)}%</b>${nuc === "H-3" ? ` ／ サブドレン <b>${pS.toFixed(1)}%</b>` : ""} ／ その他経路 <b>${pO.toFixed(1)}%</b></span>
      </div>
      <div class="leak-share-bar">
        ${pD > 0.5 ? `<div class="leak-share-seg" style="width:${pD}%;background:#16a34a">${pD >= 9 ? `排水路 ${pD.toFixed(0)}%` : ""}</div>` : ""}
        ${pS > 0.5 ? `<div class="leak-share-seg" style="width:${pS}%;background:#7c3aed">${pS >= 9 ? `サブドレン ${pS.toFixed(0)}%` : ""}</div>` : ""}
        ${pO > 0.5 ? `<div class="leak-share-seg" style="width:${pO}%;background:#d97706">${pO >= 12 ? `その他経路 ${pO.toFixed(0)}%` : ""}</div>` : ""}
      </div>
    </div>`;
  };
  const cnicRefHi = cnicHi !== null ? cnicHi : cnicLo;
  const pDrAct = actTotHi > 0 ? Math.min(100, (drMax || 0) / actTotHi * 100) : 0;
  $("leakShareWrap").innerHTML =
    (isCnicBase
      ? makeShareRow("CNIC簡易法（高位/DL上限）", cnicRefHi, "#dc2626") + makeShareRow("町田らボロノイ法（上限）", vorMax, "#1d4ed8")
      : makeShareRow("町田らボロノイ法（上限）", vorMax, "#1d4ed8") + makeShareRow("CNIC簡易法（高位/DL上限）", cnicRefHi, "#dc2626"));

  // Plain-Japanese Takeaway Callout (Reflects Active Model + Other Model!)
  const calloutEl = $("leakCallout");
  calloutEl.className = "leak-callout" + ((nuc === "全β" || nuc === "Cs-134") ? " warn" : "");
  if (nuc === "H-3") {
    const alpsH3 = alpsAct["H-3"];
    calloutEl.innerHTML = `<b>読み解き（H-3・${esc(modelName)}）</b>：${esc(scopeObj.label)}の専用港漏洩量は <b>${actTotTxt} Bq/月</b>（比較：${esc(altTotTxt)}）。うち既知の港湾内流入（排水路 ${leakFmtRange(drMin, drMax)} ＋ サブドレン ${leakFmtOku(subH3)}）は計 <b>${leakFmtRange((drMin||0)+(subH3||0), (drMax||0)+(subH3||0))} Bq/月</b> で、その他経路は <b>${actOthTxt} Bq/月</b> と逆算されます。ALPS処理水実績（月平均 <b>${leakFmtOku(alpsH3)} Bq/月</b>）に対して専用港漏洩は <b>${alpsH3 && actTotHi ? `${((actTotLo||0)/alpsH3*100).toFixed(1)}〜${(actTotHi/alpsH3*100).toFixed(1)}%` : "-"}</b> 規模です。`;
  } else if (nuc === "Cs-137") {
    const alpsCs = alpsAct["Cs-137"];
    calloutEl.innerHTML = `<b>読み解き（Cs-137・${esc(modelName)}）</b>：${esc(scopeObj.label)}の専用港漏洩量は <b>${actTotTxt} Bq/月</b>（比較：${esc(altTotTxt)}）。構内排水路からの流入は <b>${leakFmtRange(drMin, drMax)} Bq/月</b>（約${pDrAct.toFixed(0)}%）にとどまり、残る <b>${actOthTxt} Bq/月</b> が護岸地下水・海底土再懸濁等の「その他経路」と逆算されます。ALPS処理水のCs-137実績（月平均 <b>${leakFmtOku(alpsCs, 4)} Bq/月</b>）の約 <b>${alpsCs && actTotHi ? `${fmtInt(Math.round((actTotLo||0)/alpsCs))}〜${fmtInt(Math.round(actTotHi/alpsCs))}倍` : "-"}</b> に上ります。`;
  } else if (nuc === "全β") {
    calloutEl.innerHTML = `<b>読み解きと注意点（全β・${esc(modelName)}）</b>：海水には天然放射性核種 <b>カリウム40（K-40）が約12 Bq/L</b>（専用港換算で月約2,200〜2,500億 Bq相当）含まれるため、海水全β推計（<b>${actTotTxt} Bq/月</b>）および「その他経路（<b>${actOthTxt} Bq/月</b>）」の大部分は天然由来バックグラウンドを含みます。人工核種の変動を純粋に追うには <b>Cs-137</b> または <b>H-3</b> をご覧ください。`;
  } else {
    calloutEl.innerHTML = `<b>読み解きと注意点（Cs-134・${esc(modelName)}）</b>：Cs-134は半減期約2.06年のため物理的減衰が進み、港湾内西側では <b>2018年9月以降すべての月で検出限界未満（ND）</b> です。CNIC簡易法のオレンジ破線（約55〜65億 Bq/月）はNDに検出限界値を代入した「理論上限」であり、実際の漏洩量は <b>0（下限参考）〜検出限界値の間</b> にあります。`;
  }

  // --- 1) STEP 1 Chart: Main Port Leakage Estimation (2 Methods + Shaded Bands) ---
  const mSeries = [];
  const mBands = [];
  const mainTitle = `専用港への放射性物質漏洩量 推計推移（${nucLbl}・${method === "both" ? "2手法比較" : (method === "vor" ? "町田らボロノイ法" : "CNIC簡易法")}・月次）`;
  $("leakMainTitle").innerHTML = `<span class="leak-step-badge">STEP 1</span>${esc(mainTitle)}`;
  leakMainCsvRows = [];
  const pVorMax = [], pVorMin = [], pCnicHi = [], pCnicLo = [], pCnicZ = [];
  const vorBandPairs = [], cnicBandPairs = [];
  let cnicZeroDetMonths = 0;

  for (const r of filtered) {
    const ts = leakYmTs(r.ym);
    const v = r.vor?.[nuc], c = r.cnic?.[nuc];
    leakMainCsvRows.push([r.ym, nuc, v?.min ?? "", v?.max ?? "", c?.z ?? "", c?.lo ?? "", c?.hi ?? "", v?.st ?? ""]);
    if (v) {
      if (v.max > 0 || !useLog) pVorMax.push({x: ts, y: v.max, tip: `${r.ym} ボロノイ上限(ND=DL): ${leakFmtOku(v.max)} Bq/月 (${v.st}地点)`});
      if (v.min > 0 || !useLog) pVorMin.push({x: ts, y: v.min, tip: `${r.ym} ボロノイ下限(ND=0): ${leakFmtOku(v.min)} Bq/月 (${v.st}地点)`});
      if ((!useLog) || (v.max > 0 && v.min > 0)) vorBandPairs.push({x: ts, lo: v.min, hi: v.max});
    }
    if (c) {
      if (c.hi === null) cnicZeroDetMonths++;
      if (c.hi !== null && (c.hi > 0 || !useLog)) pCnicHi.push({x: ts, y: c.hi, tip: `${r.ym} CNIC高位(検出値×6.0m): ${leakFmtOku(c.hi)} Bq/月 (検出${c.det}/${c.n})`});
      if (c.lo !== null && (c.lo > 0 || !useLog)) pCnicLo.push({x: ts, y: c.lo, tip: `${r.ym} CNIC下位(ND=DL×5.5m): ${leakFmtOku(c.lo)} Bq/月 (検出${c.det}/${c.n})`});
      if (c.z !== null && c.z !== undefined && (c.z > 0 || !useLog)) pCnicZ.push({x: ts, y: c.z, tip: `${r.ym} CNIC下限参考(ND=0×5.5m): ${leakFmtOku(c.z)} Bq/月 (検出${c.det}/${c.n})`});
      if (c.hi !== null && c.lo !== null && ((!useLog) || (c.hi > 0 && c.lo > 0))) {
        cnicBandPairs.push({x: ts, lo: Math.min(c.lo, c.hi), hi: Math.max(c.lo, c.hi)});
      } else if (c.hi === null && c.lo !== null && !useLog) {
        // 全件NDの月は 0〜検出限界値(c.lo) を薄く塗り、上限線であることを視覚化
        cnicBandPairs.push({x: ts, lo: 0, hi: c.lo});
      }
    }
  }
  if (method === "both" || method === "vor") {
    if (vorBandPairs.length >= 2) mBands.push({pairs: vorBandPairs, fill: "rgba(37, 99, 235, 0.14)", maxGapDays: 70});
    mSeries.push({name: "町田らボロノイ上限 (ND=DL)", color: "#1d4ed8", points: pVorMax, connect: true, width: 2.2, radius: 2.4, maxGapDays: 70});
    mSeries.push({name: "町田らボロノイ下限 (ND=0)", color: "#0ea5e9", points: pVorMin, connect: true, dashed: true, width: 1.7, radius: 2.0, maxGapDays: 70});
  }
  if (method === "both" || method === "cnic") {
    if (cnicBandPairs.length >= 2) mBands.push({pairs: cnicBandPairs, fill: "rgba(220, 38, 38, 0.11)", maxGapDays: 70});
    if (pCnicHi.length) mSeries.push({name: "CNIC高位推計 (検出値×6.0m)", color: "#dc2626", points: pCnicHi, connect: true, width: 2.0, radius: 2.4, maxGapDays: 70});
    mSeries.push({name: "CNIC下位推計 (ND=DL×5.5m)", color: "#f97316", points: pCnicLo, connect: true, dashed: true, width: 1.8, radius: 2.1, maxGapDays: 70});
    // CNIC単独表示で全件ND月がある場合は ND=0 参考下限も併記し、検出限界値の幅を正しく表示
    if (method === "cnic" && cnicZeroDetMonths > 0 && pCnicZ.length) {
      mSeries.push({name: "CNIC下限参考 (ND=0×5.5m)", color: "#94a3b8", points: pCnicZ, connect: true, dashed: true, width: 1.4, radius: 1.8, maxGapDays: 70});
    }
  }
  drawTimeScatter("leakMainChart", mSeries, {
    log: useLog,
    yFmt: yOkuFmt,
    minX: fullMinX,
    maxX: fullMaxX,
    showAlps: showAlps,
    vLines: wallVLine,
    bands: mBands,
    title: mainTitle,
  });
  $("leakMainLegend").innerHTML = mSeries.map(s =>
    `<span><i class="dot" style="background:${s.color}${s.dashed ? ";border-radius:0;height:3px;width:14px" : ""}"></i>${esc(s.name)}</span>`
  ).join("") + `<span><i class="dot" style="background:#dc2626;border-radius:0;height:2px;width:14px"></i>海側遮水壁閉合 (2015/10)</span>`
    + (showAlps ? `<span><i class="dot" style="background:#0284c7;border-radius:0;height:2px;width:14px"></i>ALPS放出開始 (2023/8)</span>` : "");
  $("leakMainNote").textContent = nuc === "Cs-134"
    ? "※ 青帯＝ボロノイ法（ND=0〜DL）、赤橙帯＝CNIC法の推定幅。Cs-134は2018年9月以降すべてNDのため、CNIC下位（約55〜65億Bq/月）は検出限界値による上限線を示します。"
    : (nuc === "全β"
        ? "※ 青帯＝ボロノイ法、赤橙帯＝CNIC法の推定幅。海水中の天然K-40（約12 Bq/L → 月約2,200〜2,500億Bq相当）が含まれます。"
        : "※ 青帯＝町田らボロノイ法（8地点・ND=0〜DLの推定幅）、赤橙帯＝CNIC簡易法（港湾内西側単地点・5.5〜6.0m）。帯の中に真値があると考えられます。");

  // --- 2) STEP 2 Chart: Pathway Decomposition & Reverse-Calculated Other Pathways (Full-Width, Voronoi & CNIC) ---
  const flowFiltered = filtered.filter(r => r.drain && r.drain[nuc]);
  const flowMinX = flowFiltered.length ? leakYmTs(flowFiltered[0].ym) : fullMinX;
  const flowMaxX = flowFiltered.length ? leakYmTs(flowFiltered[flowFiltered.length - 1].ym) : fullMaxX;
  leakDecompCsvRows = [];
  if (decompMode === "yearly") {
    const byYr = new Map();
    for (const r of flowFiltered) {
      const yr = r.ym.slice(0, 4);
      if (!byYr.has(yr)) byYr.set(yr, {dr: 0, sub: 0, othVorMx: 0, othVorMn: 0, othCnicHi: 0, othCnicLo: 0, vorMx: 0, vorMn: 0, n: 0});
      const b = byYr.get(yr);
      const dr = r.drain[nuc]?.in_max || 0;
      const drMn = r.drain[nuc]?.in_min || 0;
      const sub = (nuc === "H-3" ? (r.sub_h3 || 0) : 0);
      const vMx = r.vor?.[nuc]?.max || 0, vMn = r.vor?.[nuc]?.min || 0;
      const cLo = r.cnic?.[nuc]?.lo || 0;
      const cHi = (r.cnic?.[nuc]?.hi !== null && r.cnic?.[nuc]?.hi !== undefined) ? r.cnic[nuc].hi : cLo;
      b.dr += dr; b.sub += sub;
      b.vorMx += vMx; b.vorMn += vMn;
      b.othVorMx += Math.max(0, vMx - dr - sub);
      b.othVorMn += Math.max(0, vMn - drMn - sub);
      b.othCnicHi += Math.max(0, cHi - dr - sub);
      b.othCnicLo += Math.max(0, cLo - dr - sub);
      b.n += 1;
    }
    const yrs = [...byYr.keys()].sort();
    const dTitle = `年次合計 経路別放出量（${nucLbl}・億Bq/年・${isCnicBase ? "CNIC簡易法基準" : "町田らボロノイ基準"}）`;
    $("leakDecompTitle").innerHTML = `<span class="leak-step-badge">STEP 2</span>${esc(dTitle)}`;
    const ySeries = [
      {name: "排水路（港湾内流入計）", color: "#16a34a", values: yrs.map(y => Math.round(byYr.get(y).dr * 10) / 10)},
    ];
    if (nuc === "H-3") {
      ySeries.push({name: "サブドレン等浄化水", color: "#7c3aed", values: yrs.map(y => Math.round(byYr.get(y).sub * 10) / 10)});
    }
    if (isCnicBase) {
      ySeries.push({name: "その他経路 逆算（CNIC下位基準）", color: "#f97316", values: yrs.map(y => Math.round(byYr.get(y).othCnicLo * 10) / 10)});
      ySeries.push({name: "その他経路 逆算（CNIC高位基準）", color: "#dc2626", values: yrs.map(y => Math.round(byYr.get(y).othCnicHi * 10) / 10)});
    } else {
      ySeries.push({name: "その他経路 逆算（ボロノイ下限）", color: "#f59e0b", values: yrs.map(y => Math.round(byYr.get(y).othVorMn * 10) / 10)});
      ySeries.push({name: "その他経路 逆算（ボロノイ上限）", color: "#dc2626", values: yrs.map(y => Math.round(byYr.get(y).othVorMx * 10) / 10)});
    }
    for (const y of yrs) {
      const b = byYr.get(y);
      leakDecompCsvRows.push([`${y}年(${b.n}か月)`, nuc, b.vorMn.toFixed(1), b.vorMx.toFixed(1), "", b.dr.toFixed(1), nuc === "H-3" ? b.sub.toFixed(1) : "", b.othVorMn.toFixed(1), b.othVorMx.toFixed(1), b.othCnicLo.toFixed(1), b.othCnicHi.toFixed(1)]);
    }
    drawYearlyCompare("leakDecompChart", yrs, ySeries, {log: false, yFmt: yOkuFmt, tipFmt: v => `${leakFmtOku(v)} Bq/年`, title: dTitle});
    $("leakDecompLegend").innerHTML = ySeries.map(s => `<span><i class="dot" style="background:${s.color}"></i>${esc(s.name)}</span>`).join("");
    $("leakDecompNote").textContent = isCnicBase
      ? "※ 各年の確定流量対象月の合計値（CNIC簡易法基準。全件NDの月は高位＝下位［検出限界値］として年間集計、負値は0扱い）。"
      : "※ 各年の確定流量対象月の合計値（ボロノイ基準。2015年は5〜12月、最新年は確定月までの累計。負値は0扱い）。";
  } else {
    const dSeries = [];
    const dBands = [];
    const dTitle = decompMode === "balance"
      ? (isCnicBase
          ? `全体収支【CNIC簡易法】：専用港漏洩（赤橙帯）vs 排水路${nuc === "H-3" ? "＋サブドレン" : ""}（紫）vs その他逆算（橙）（${nucLbl}・月次）`
          : `全体収支【ボロノイ法】：専用港漏洩（青帯）vs 排水路${nuc === "H-3" ? "＋サブドレン" : ""}（紫）vs その他逆算（橙）（${nucLbl}・月次）`)
      : `逆算「その他経路（護岸地下水・海底土再懸濁等）」推移（${nucLbl}・2手法比較・月次）`;
    $("leakDecompTitle").innerHTML = `<span class="leak-step-badge">STEP 2</span>${esc(dTitle)}`;
    const pVMax = [], pVMin = [], pCHi = [], pCLo = [], pKnown = [], pDrain = [], pOthMax = [], pOthMin = [], pCnicOthHi = [], pCnicOthLo = [];
    const balVorBand = [], balCnicBand = [];
    for (const r of flowFiltered) {
      const ts = leakYmTs(r.ym);
      const v = r.vor?.[nuc], c = r.cnic?.[nuc], d = r.drain?.[nuc], o = r.other?.[nuc];
      leakDecompCsvRows.push([r.ym, nuc, v?.min ?? "", v?.max ?? "", d?.in_min ?? "", d?.in_max ?? "", nuc === "H-3" ? (r.sub_h3 ?? "") : "", o?.vor_min ?? "", o?.vor_max ?? "", o?.cnic_lo ?? "", o?.cnic_hi ?? ""]);
      if (v) {
        if (v.max > 0 || !useLog) pVMax.push({x: ts, y: v.max, tip: `${r.ym} 専用港漏洩(ボロノイ上限): ${leakFmtOku(v.max)}`});
        if (v.min > 0 || !useLog) pVMin.push({x: ts, y: v.min, tip: `${r.ym} 専用港漏洩(ボロノイ下限): ${leakFmtOku(v.min)}`});
        if ((!useLog) || (v.max > 0 && v.min > 0)) balVorBand.push({x: ts, lo: v.min, hi: v.max});
      }
      if (c) {
        if (c.hi !== null && (c.hi > 0 || !useLog)) pCHi.push({x: ts, y: c.hi, tip: `${r.ym} 専用港漏洩(CNIC高位): ${leakFmtOku(c.hi)}`});
        if (c.lo !== null && (c.lo > 0 || !useLog)) pCLo.push({x: ts, y: c.lo, tip: `${r.ym} 専用港漏洩(CNIC下位): ${leakFmtOku(c.lo)}`});
        if (c.hi !== null && c.lo !== null && ((!useLog) || (c.hi > 0 && c.lo > 0))) {
          balCnicBand.push({x: ts, lo: Math.min(c.lo, c.hi), hi: Math.max(c.lo, c.hi)});
        } else if (c.hi === null && c.lo !== null && !useLog) {
          balCnicBand.push({x: ts, lo: 0, hi: c.lo});
        }
      }
      if (o) {
        if (o.known_max > 0 || !useLog) pKnown.push({x: ts, y: o.known_max, tip: `${r.ym} 既知流入計(${nuc === "H-3" ? "排水路+サブドレン" : "排水路"}): ${leakFmtOku(o.known_max)}`});
        const omx = o.vor_max, omn = o.vor_min;
        if (omx !== null && omx !== undefined && (omx > 0 || !useLog)) pOthMax.push({x: ts, y: omx, tip: `${r.ym} その他経路逆算(ボロノイ上限): ${leakFmtOku(omx)}`});
        if (omn !== null && omn !== undefined && (omn > 0 || !useLog)) pOthMin.push({x: ts, y: omn, tip: `${r.ym} その他経路逆算(ボロノイ下限): ${omn <= 0 ? `負値(${omn.toFixed(1)}億≒0)` : leakFmtOku(omn)}`});
        if (o.cnic_hi !== null && o.cnic_hi !== undefined && (o.cnic_hi > 0 || !useLog)) pCnicOthHi.push({x: ts, y: o.cnic_hi, tip: `${r.ym} その他経路逆算(CNIC高位): ${leakFmtOku(o.cnic_hi)}`});
        if (o.cnic_lo !== null && o.cnic_lo !== undefined && (o.cnic_lo > 0 || !useLog)) pCnicOthLo.push({x: ts, y: o.cnic_lo, tip: `${r.ym} その他経路逆算(CNIC下位): ${o.cnic_lo <= 0 ? `負値(${o.cnic_lo.toFixed(1)}億≒0)` : leakFmtOku(o.cnic_lo)}`});
      }
      if (d && (d.in_max > 0 || !useLog)) pDrain.push({x: ts, y: d.in_max, tip: `${r.ym} 排水路(港内計): ${leakFmtOku(d.in_max)}`});
    }
    if (decompMode === "balance") {
      if (isCnicBase) {
        if (balCnicBand.length >= 2) dBands.push({pairs: balCnicBand, fill: "rgba(220, 38, 38, 0.12)", maxGapDays: 70});
        if (pCHi.length) dSeries.push({name: "専用港漏洩（CNIC高位）", color: "#dc2626", points: pCHi, connect: true, width: 2.0, radius: 2.1, maxGapDays: 70});
        dSeries.push({name: "専用港漏洩（CNIC下位）", color: "#f97316", points: pCLo, connect: true, dashed: true, width: 1.6, radius: 1.9, maxGapDays: 70});
        dSeries.push({name: nuc === "H-3" ? "既知流入計（排水路＋サブドレン）" : "排水路放出量（港湾内計）", color: "#7c3aed", points: pKnown, connect: true, width: 2.4, radius: 2.5, maxGapDays: 70});
        if (nuc === "H-3") {
          dSeries.push({name: "うち 排水路（港湾内計）", color: "#16a34a", points: pDrain, connect: true, dashed: true, width: 1.5, radius: 1.9, maxGapDays: 70});
        }
        dSeries.push({name: pCnicOthHi.length ? "その他経路 逆算（CNIC高位）" : "その他経路 逆算（CNIC下位・DL上限）", color: "#b45309", points: pCnicOthHi.length ? pCnicOthHi : pCnicOthLo, connect: true, width: 1.9, radius: 2.1, maxGapDays: 70});
      } else {
        if (balVorBand.length >= 2) dBands.push({pairs: balVorBand, fill: "rgba(37, 99, 235, 0.13)", maxGapDays: 70});
        dSeries.push({name: "専用港漏洩（ボロノイ上限）", color: "#1d4ed8", points: pVMax, connect: true, width: 2.0, radius: 2.1, maxGapDays: 70});
        dSeries.push({name: "専用港漏洩（ボロノイ下限）", color: "#0ea5e9", points: pVMin, connect: true, dashed: true, width: 1.6, radius: 1.9, maxGapDays: 70});
        dSeries.push({name: nuc === "H-3" ? "既知流入計（排水路＋サブドレン）" : "排水路放出量（港湾内計）", color: "#7c3aed", points: pKnown, connect: true, width: 2.4, radius: 2.5, maxGapDays: 70});
        if (nuc === "H-3") {
          dSeries.push({name: "うち 排水路（港湾内計）", color: "#16a34a", points: pDrain, connect: true, dashed: true, width: 1.5, radius: 1.9, maxGapDays: 70});
        }
        dSeries.push({name: "その他経路 逆算（ボロノイ上限）", color: "#d97706", points: pOthMax, connect: true, width: 1.9, radius: 2.1, maxGapDays: 70});
      }
    } else {
      dSeries.push({name: "その他経路（ボロノイ上限基準）", color: "#1d4ed8", points: pOthMax, connect: true, width: 2.0, radius: 2.3, maxGapDays: 70});
      dSeries.push({name: "その他経路（ボロノイ下限基準）", color: "#0ea5e9", points: pOthMin, connect: true, dashed: true, width: 1.7, radius: 2.0, maxGapDays: 70});
      if (pCnicOthHi.length) dSeries.push({name: "その他経路（CNIC高位基準）", color: "#dc2626", points: pCnicOthHi, connect: true, width: 1.8, radius: 2.1, maxGapDays: 70});
      dSeries.push({name: "その他経路（CNIC下位基準）", color: "#f97316", points: pCnicOthLo, connect: true, dashed: true, width: 1.6, radius: 1.9, maxGapDays: 70});
    }
    drawTimeScatter("leakDecompChart", dSeries, {
      log: useLog,
      yFmt: yOkuFmt,
      minX: flowMinX,
      maxX: flowMaxX,
      showAlps: showAlps,
      vLines: wallVLine,
      bands: dBands,
      title: dTitle,
    });
    $("leakDecompLegend").innerHTML = dSeries.map(s =>
      `<span><i class="dot" style="background:${s.color}${s.dashed ? ";border-radius:0;height:3px;width:14px" : ""}"></i>${esc(s.name)}</span>`
    ).join("");
    $("leakDecompNote").textContent = decompMode === "balance"
      ? `※ 見方：紫線（排水路${nuc === "H-3" ? "＋サブドレン" : ""}の既知流入）が${isCnicBase ? "赤橙帯（CNIC簡易法）" : "青帯（ボロノイ法）"}の近くにあれば既知経路で説明可能、大きく下回れば「その他経路（橙線）」の寄与が大きいことを意味します。`
      : (useLog
          ? "※ 対数軸では0以下の逆算値は描画対象外です。負値（既知経路≧推計下限の月）を含めて見る場合は「線形（0基準）」へ切替えてください。"
          : "※ 逆算値が0以下の月は、排水路" + (nuc === "H-3" ? "＋サブドレン" : "") + "の既知流入量で推計下限をほぼ説明できていることを示します。");
  }

  // --- 3) STEP 3: Drainage Channel Breakdown Chart + Live Breakdown Table ---
  const chKey = drainBound === "max" ? "ch_max" : "ch_min";
  const inKey = drainBound === "max" ? "in_max" : "in_min";
  const outKey = drainBound === "max" ? "out_max" : "out_min";
  const cTitle = `構内排水路 チャンネル別放出量（${nucLbl}・${drainBound === "max" ? "上限ND=DL" : "下限ND=0"}・月次）`;
  $("leakDrainChTitle").innerHTML = `<span class="leak-step-badge">STEP 3</span>${esc(cTitle)}`;
  const pK = [], pA = [], pMono = [], pCBC = [], pD = [], pOutRef = [], pByp = [];
  leakDrainChCsvRows = [];
  for (const r of flowFiltered) {
    const ts = leakYmTs(r.ym);
    const d = r.drain[nuc];
    const cm = d?.[chKey] || {};
    const vK = cm["K排水路"] || 0;
    const vA = cm["A排水路"] || 0;
    const vM = cm["物揚場排水路"] || 0;
    const vD = cm["D排水路"];
    const vCB = (cm["C排水路"] || 0) + (cm["BC排水路"] || 0);
    const vIn = d?.[inKey] || 0;
    const vOut = d?.[outKey] || 0;
    const vByp = nuc === "H-3" ? (r.byp_h3 || 0) : 0;
    leakDrainChCsvRows.push([r.ym, nuc, vK || "", vA || "", vM || "", vCB || "", vD ?? "", vIn || "", vOut || "", nuc === "H-3" ? (r.byp_h3 ?? "") : ""]);
    if (vK > 0 || !useLog) pK.push({x: ts, y: vK, tip: `${r.ym} K排水路(港内): ${leakFmtOku(vK)}`});
    if (vA > 0) pA.push({x: ts, y: vA, tip: `${r.ym} A排水路(港内・2018/3〜): ${leakFmtOku(vA)}`});
    if (vM > 0 || !useLog) pMono.push({x: ts, y: vM, tip: `${r.ym} 物揚場排水路(港内): ${leakFmtOku(vM)}`});
    if (vD != null && (vD>0 || !useLog)) pD.push({x:ts,y:vD,tip:r.ym+" D排水路（港内） "+leakFmtOku(vD)});
    if (vCB > 0) pCBC.push({x: ts, y: vCB, tip: `${r.ym} C/BC排水路(港内): ${leakFmtOku(vCB)}`});
    if (vOut > 0) pOutRef.push({x: ts, y: vOut, tip: `${r.ym} 港湾外排水路参考(5/6号・旧A): ${leakFmtOku(vOut)}`});
    if (nuc === "H-3" && vByp > 0) pByp.push({x: ts, y: vByp, tip: `${r.ym} 地下水バイパス(港外参考・H-3): ${leakFmtOku(vByp)}`});
  }
  const chSeries = [
    {name: "K排水路（港内）", color: "#dc2626", points: pK, connect: true, width: 2.2, radius: 2.3, maxGapDays: 70},
    {name: "A排水路（港内・2018/3〜）", color: "#2563eb", points: pA, connect: true, width: 1.7, radius: 2.0, maxGapDays: 70},
    {name: "物揚場排水路（港内）", color: "#16a34a", points: pMono, connect: true, width: 1.6, radius: 1.9, maxGapDays: 70},
    {name:"D排水路（港内・2022/8末〜）",color:"#9333ea",points:pD,connect:true,width:1.7,radius:2,maxGapDays:70},
    {name: "C/BC排水路（港内）", color: "#d97706", points: pCBC, connect: true, width: 1.5, radius: 1.8, maxGapDays: 70},
    {name: "港湾外排水路参考（5/6号・旧A）", color: "#94a3b8", points: pOutRef, connect: true, dashed: true, width: 1.3, radius: 1.7, maxGapDays: 70},
  ];
  if (nuc === "H-3" && pByp.length) {
    chSeries.push({name: "地下水バイパス参考（港外・H-3）", color: "#64748b", points: pByp, connect: true, dashed: true, width: 1.4, radius: 1.7, maxGapDays: 70});
  }
  drawTimeScatter("leakDrainChChart", chSeries, {
    log: useLog,
    yFmt: yOkuFmt,
    minX: flowMinX,
    maxX: flowMaxX,
    showAlps: showAlps,
    vLines: [{x: Date.parse("2018-03-26T00:00:00Z"), label: "A排水路港内付替", color: "#2563eb", dash: [4, 4]}],
    title: cTitle,
  });
  $("leakDrainChLegend").innerHTML = chSeries.map(s =>
    `<span><i class="dot" style="background:${s.color}${s.dashed ? ";border-radius:0;height:3px;width:14px" : ""}"></i>${esc(s.name)}</span>`
  ).join("");
  $("leakDrainChNote").textContent = "※ 港湾内流入分（K・A・物揚場・C/BC・D）は付替日以降を集計。台風・豪雨月（2015/9、2016/8-9、2019/10、2026/9等）に顕著なピークが見られます。";

  // Right-side Drainage Channel Summary Table synced with scopeObj
  $("leakDrainTblTitle").textContent = `排水路別内訳（${scopeObj.label}・${nuc}）`;
  const chVal = chNm => meanOf(kr, r => (r.drain?.[nuc]?.[chKey]?.[chNm] ?? 0));
  const mK = chVal("K排水路") || 0;
  const mA = chVal("A排水路") || 0;
  const mM = chVal("物揚場排水路") || 0;
  const mCB = (chVal("C排水路") || 0) + (chVal("BC排水路") || 0);
  const mInTot = meanOf(kr, r => r.drain?.[nuc]?.[inKey]) || 0;
  const mOutTot = meanOf(kr, r => r.drain?.[nuc]?.[outKey]) || 0;
  const pctOf = v => mInTot > 0 ? `${(v / mInTot * 100).toFixed(1)}%` : "-";
  $("leakDrainChTable").innerHTML =
    `<thead><tr><th>排水路</th><th>放出先</th><th>月平均 (/月)</th><th>港内比率</th></tr></thead><tbody>` +
    [
      {nm: "K排水路", dst: "港内", v: mK, col: "#dc2626"},
      {nm: "A排水路", dst: "港内", v: mA, col: "#2563eb"},
      {nm: "物揚場排水路", dst: "港内", v: mM, col: "#16a34a"},
      {nm: "D排水路", dst:"港内",v:chVal("D排水路") || 0,col:"#9333ea"},
      {nm: "C / BC排水路", dst: "港内", v: mCB, col: "#d97706"},
    ].map(x => `<tr>
      <td><i class="dot" style="background:${x.col};margin-right:6px"></i><b>${x.nm}</b></td>
      <td>${x.dst}</td>
      <td style="text-align:right;font-variant-numeric:tabular-nums">${leakFmtOku(x.v, 2)} Bq</td>
      <td style="text-align:right;font-variant-numeric:tabular-nums">${pctOf(x.v)}</td>
    </tr>`).join("") +
    `<tr style="background:#f0fdf4;font-weight:700"><td>港湾内排水路 合計</td><td>港内</td><td style="text-align:right">${leakFmtOku(mInTot, 2)} Bq</td><td style="text-align:right">100%</td></tr>` +
    `<tr style="color:#64748b"><td>参考：港湾外排水路(5/6号)</td><td>港外</td><td style="text-align:right">${leakFmtOku(mOutTot, 2)} Bq</td><td style="text-align:right">対象外</td></tr></tbody>`;

  // --- 4) STEP 4: CNIC Table 1 Style Multi-Pathway Comparison (Synced to top scopeObj) ---
  const alpsBench = PLEAK.meta?.alps_bench || {};
  const rea = alpsBench.rea_monthly || {};
  const act = alpsBench.actual_monthly || {};
  $("leakSummaryTitle").innerHTML = `<span class="leak-step-badge">STEP 4</span>福島第一原発 経路別 放射性物質放出量 総合比較表（${esc(scopeObj.label)}・月次）`;

  const mVal = fn => meanOf(kr, fn);
  const airCs = mVal(r => r.air_cs);
  const subH = mVal(r => r.sub_h3);
  const bypH = mVal(r => r.byp_h3);
  const drIn = n => leakFmtRange(mVal(r => r.drain?.[n]?.in_min), mVal(r => r.drain?.[n]?.in_max));
  const drOut = n => leakFmtRange(mVal(r => r.drain?.[n]?.out_min), mVal(r => r.drain?.[n]?.out_max));
  const vorRng = n => leakFmtRange(mVal(r => r.vor?.[n]?.min), mVal(r => r.vor?.[n]?.max), false);
  const cnicRng = n => leakFmtRange(mVal(r => r.cnic?.[n]?.lo), mVal(r => r.cnic?.[n]?.hi), true);
  const othVorRng = n => fmtOthSigned(mVal(r => r.other?.[n]?.vor_min), mVal(r => r.other?.[n]?.vor_max), false);
  const othCnicRng = n => fmtOthSigned(mVal(r => r.other?.[n]?.cnic_lo), mVal(r => r.other?.[n]?.cnic_hi), true);

  const tRows = [
    {path: "建屋からの追加的放出量（1〜4号機）", dest: "大気", span: scopeObj.label,
      cs: airCs !== null ? `${leakFmtOku(airCs, 3)} Bq` : "-", h3: "-", beta: "-", note: "東電月次評価値（Bq/時×月実時間）"},
    {path: "構内排水路（港湾内流入計：K・A・物揚場・C/BC・D）", dest: "専用港内", span: scopeObj.label,
      cs: drIn("Cs-137"), h3: drIn("H-3"), beta: drIn("全β"), note: "確定流量(m³/秒)×分析濃度の日次積算"},
    {path: "サブドレン・地下水ドレン浄化水", dest: "専用港内", span: scopeObj.label,
      cs: "運用目標未満(ND主体)", h3: subH !== null ? `${leakFmtOku(subH)} Bq` : "-", beta: "運用目標未満(ND主体)", note: "東電 排水実績（H-3は港湾内主要既知源）"},
    {path: "その他経路 逆算推計【町田らボロノイ法基準】", dest: "専用港内", span: scopeObj.label,
      cs: othVorRng("Cs-137"), h3: othVorRng("H-3"), beta: othVorRng("全β"), note: "ボロノイ推計 − 排水路(港内) − サブドレン(H-3)", hl: true},
    {path: "その他経路 逆算推計【CNIC簡易法基準】", dest: "専用港内", span: scopeObj.label,
      cs: othCnicRng("Cs-137"), h3: othCnicRng("H-3"), beta: othCnicRng("全β"), note: "CNIC推計 − 排水路(港内) − サブドレン(H-3)", hl: true},
    {path: "専用港漏洩量 推計合計【町田らボロノイ法（8地点）】", dest: "専用港→外洋", span: scopeObj.label,
      cs: vorRng("Cs-137"), h3: vorRng("H-3"), beta: vorRng("全β"), note: "下限(ND=0) 〜 上限(ND=DL)、交換率0.44/日", hl: true},
    {path: "専用港漏洩量 推計合計【CNIC簡易法（港湾内西側）】", dest: "専用港→外洋", span: scopeObj.label,
      cs: cnicRng("Cs-137"), h3: cnicRng("H-3"), beta: cnicRng("全β"), note: "下位(ND=DL×5.5m) 〜 高位(検出値×6.0m)", hl: true},
    {path: "参考：地下水バイパス（H-3）／港湾外排水路（5/6号）", dest: "専用港外", span: scopeObj.label,
      cs: drOut("Cs-137"), h3: bypH !== null ? `バイパス ${leakFmtOku(bypH)} / 排水路 ${drOut("H-3")}` : drOut("H-3"), beta: drOut("全β"), note: "専用港収支の算定対象外（直接外洋放出）"},
    {path: `参考：ALPS処理水 海洋放出【実績月平均（第1〜${alpsBench.alps_batches || 25}回）】`, dest: "専用港外(1km沖)", span: `2023/8〜${PLEAK.meta?.latest_ym || ""} (${alpsBench.alps_months || "-"}か月)`,
      cs: act["Cs-137"] !== undefined ? `${leakFmtOku(act["Cs-137"], 4)} Bq` : "-",
      h3: act["H-3"] !== undefined ? `${leakFmtOku(act["H-3"], 1)} Bq` : "-",
      beta: act["全β_近似"] !== undefined ? `約${leakFmtOku(act["全β_近似"], 3)} Bq ※C-14除く` : "-",
      note: `実測累計: H-3 ${alpsBench.alps_total_h3_tbq || "-"} TBq、C-14月平均 ${leakFmtOku(act["C-14"], 2)} Bq`},
    {path: "参考：ALPS処理水 放出目標（放射線影響評価報告書ソースターム÷12）", dest: "専用港外(1km沖)", span: "年次想定÷12",
      cs: `${leakFmtOku(rea["Cs-137"], 3)} Bq`, h3: `${leakFmtOku(rea["H-3"], 1)} Bq`, beta: `${leakFmtOku(rea["全β"], 1)} Bq ※C-14除く`,
      note: "CNIC BRIEF(2023)表1の比較基準値（C-14想定 約92億Bq/月）"},
  ];
  leakSummaryCsvRows = tRows.map(x => [x.path, x.dest, x.span, x.cs, x.h3, x.beta, x.note]);
  $("leakSummaryTable").innerHTML =
    `<thead><tr><th>放出経路</th><th>放出先</th><th>対象時期</th><th>Cs-137（/月）</th><th>H-3（/月）</th><th>全β（/月）</th><th>備考</th></tr></thead><tbody>` +
    tRows.map(x => `<tr${x.hl ? ' style="background:#f8fafc;font-weight:600"' : ""}>
      <td style="white-space:normal;min-width:230px">${esc(x.path)}</td>
      <td>${esc(x.dest)}</td>
      <td style="font-size:0.8rem">${esc(x.span)}</td>
      <td style="font-variant-numeric:tabular-nums">${esc(x.cs)}</td>
      <td style="font-variant-numeric:tabular-nums">${esc(x.h3)}</td>
      <td style="font-variant-numeric:tabular-nums">${esc(x.beta)}</td>
      <td style="white-space:normal;font-size:0.78rem;color:var(--muted)">${esc(x.note)}</td>
    </tr>`).join("") + "</tbody>";

  const vorCsHi = mVal(r => r.vor?.["Cs-137"]?.max), vorCsLo = mVal(r => r.vor?.["Cs-137"]?.min);
  const actCs = act["Cs-137"];
  $("leakSummaryNote").textContent = (vorCsHi && actCs > 0)
    ? `※ ${scopeObj.label} において、専用港からのCs-137漏洩推計（ボロノイ法 ${leakFmtRange(vorCsLo, vorCsHi)}/月）はALPS処理水の実績月平均Cs-137（${leakFmtOku(actCs, 4)}/月）の約 ${fmtInt(Math.round((vorCsLo||0)/actCs))}〜${fmtInt(Math.round(vorCsHi/actCs))} 倍。一方、H-3はALPS処理水（実績月平均 ${leakFmtOku(act["H-3"], 1)}/月）が専用港漏洩量を大きく上回ります。全βの専用港推計には海水中の天然K-40（約12 Bq/L相当）が含まれます。`
    : "※ 数値はすべて月次換算（Bq/月）。全βの専用港推計には海水中の天然K-40（約12 Bq/L相当）が含まれます。";
}

// ====================================================================
// PART C: DATA SOURCES & ACQUISITION STATUS TAB
// ====================================================================
let srcRowsCache = [];
function renderSourcesTab() {
  const spanOf = arr => (arr && arr.length) ? `${arr[0]} 〜 ${arr[arr.length - 1]}` : "-";
  const mediaStats = mKey => {
    let n = 0, stCnt = 0, dMin = "9999", dMax = "";
    for (const st of Object.values(STATIONS)) {
      const rs = st.media?.[mKey];
      if (!rs || !rs.length) continue;
      stCnt++; n += rs.length;
      if (rs[0][0] < dMin) dMin = rs[0][0];
      if (rs[rs.length - 1][0] > dMax) dMax = rs[rs.length - 1][0];
    }
    return {stCnt, n, span: n ? `${dMin} 〜 ${dMax}` : "-", maxD: dMax};
  };
  const swM = mediaStats("seawater"), btmM = mediaStats("seawater_btm"), bedM = mediaStats("seabed");
  const wellM = mediaStats("well"), drnM = mediaStats("drain");
  const ro = PEXT.ro_h3 || {}, al = PEXT.alps_ratio || {}, pp = PEXT.plant_params || {}, mp = PEXT.mp_dose || {};
  const nucRecs = NUCIA.records || [];
  const nucDates = nucRecs.map(r => r.date).filter(Boolean).sort();
  const mailDates = (ACC.trouble || []).map(r => r[0]).filter(Boolean).sort();
  const inDates = IN_ROWS.map(r => r[0]).filter(Boolean).sort();
  const outDates = OUT_ROWS.map(r => r[0]).filter(Boolean).sort();
  const swDates = SW_ROWS.map(r => r[0]).filter(Boolean).sort();

  const rows = [
    {cat:"海側モニタリング", name:"海水（表層）・海底土", src:"東京電力「日々の放射性物質の分析結果」CSV", url:"https://www.tepco.co.jp/decommission/data/daily_analysis/seawater/index-j.html",
      method:`自動CSV (${SMETA.seaside_csv_cnt||0}件)`, span:swM.span, cnt:`表層${swM.stCnt}地点(${fmtInt(swM.n)}件) / 海底土${bedM.stCnt}地点(${fmtInt(bedM.n)}件)`,
      fetched:SMETA.seaside_updated||"-", status:"自動・最新", stCls:"st-ok", note:"T-14(小高区沖合3km)をT-S2へ統合済"},
    {cat:"海側モニタリング", name:"海水（底層・下層）", src:"東京電力「日々の放射性物質の分析結果」CSV", url:"https://www.tepco.co.jp/decommission/data/daily_analysis/seawater/index-j.html",
      method:"自動CSV (底層分離)", span:btmM.span, cnt:`${btmM.stCnt}地点 (${fmtInt(btmM.n)}件)`,
      fetched:SMETA.seaside_updated||"-", status:"自動・最新", stCls:"st-ok", note:"表層 vs 底層の同時重ね比較に対応"},
    {cat:"海側モニタリング", name:"護岸地下水観測孔・遮水壁前", src:"東京電力 護岸地下水CSV ＋ 2tb-east過去PDF", url:"https://www.tepco.co.jp/decommission/data/daily_analysis/groundwater/index-j.html",
      method:`自動CSV＋過去PDF(${fmtInt(SMETA.hist_2tb_pdf_cnt||0)}件)`, span:wellM.span, cnt:`${wellM.stCnt}孔 (${fmtInt(wellM.n)}件)`,
      fetched:SMETA.seaside_updated||"-", status:"自動・最新", stCls:"st-ok", note:"2013〜2019年2tb-east PDFを全件補完済"},
    {cat:"海側モニタリング", name:"構内排水路（7地点）", src:"東京電力 構内排水路CSV ＋ 2018-19 PDF", url:"https://www.tepco.co.jp/decommission/data/daily_analysis/drainage_channel/index-j.html",
      method:"自動CSV＋過去PDF補完", span:drnM.span, cnt:`${drnM.stCnt}排水路 (${fmtInt(drnM.n)}件)`,
      fetched:SMETA.seaside_updated||"-", status:"自動・最新", stCls:"st-ok", note:"BC排水路含む2018/9〜2019/11欠落を補完済"},
    {cat:"港湾漏洩量推計", name:"構内排水路 確定流量（m³/秒）", src:"東京電力「構内排水路のサンプリングデータ」週次火曜PDF", url:"https://www.tepco.co.jp/decommission/data/analysis/index-j.html#drainage",
      method:"自動PDF解析（週次差分キャッシュ）", span:(PLEAK.meta?.flow_date_range||[]).join(" 〜 ") || "-",
      cnt:`${fmtInt(PLEAK.meta?.flow_months||0)}か月 (${fmtInt(PLEAK.meta?.flow_days_total||0)}日)`,
      fetched:SMETA.drain_flow_updated||"-", status:"自動・最新", stCls:"st-ok", note:"A/K/物揚場/C/BC/D/5・6号機の確定流量を2015/5〜最新まで抽出"},
    {cat:"港湾漏洩量推計", name:"専用港漏洩量推計＆経路別逆算モデル", src:"CNIC BRIEF(2023) ＆ 町田ら(2022)日本原子力学会和文論文誌 Vol.21 No.1", url:"https://doi.org/10.3327/taesj.J20.036",
      method:"自動月次算出（CNIC法＋ボロノイ8地点＋逆算）", span:`${(PLEAK.monthly||[])[0]?.ym||"-"} 〜 ${PLEAK.meta?.latest_ym||"-"}`,
      cnt:`${fmtInt((PLEAK.monthly||[]).length)}か月（逆算${fmtInt(PLEAK.meta?.flow_months||0)}か月）`,
      fetched:SMETA.port_leakage_updated||"-", status:"自動・最新", stCls:"st-ok", note:"ボロノイ8セル容積は町田論文Table 1(122点)に対し中央誤差1.5%で較正"},
    {cat:"魚介類・海藻", name:"港湾内・港湾外(20km) 魚介類・海藻類", src:"東京電力「魚介類・海藻類の核種分析結果」PDF", url:"https://www.tepco.co.jp/decommission/data/analysis/index-j.html",
      method:`自動PDF (${fmtInt(SMETA.fish_pdf_cnt||0)}件)`, span:`${inDates[0]||"-"} 〜 ${outDates[outDates.length-1]||inDates[inDates.length-1]||"-"}`,
      cnt:`港湾内${fmtInt(IN_ROWS.length)} / 港湾外${fmtInt(OUT_ROWS.length)} / 海藻${fmtInt(SW_ROWS.length)}`,
      fetched:SMETA.fish_wb_updated||"-", status:"自動・最新", stCls:"st-ok", note:"H-3/Sr-90含む。2014/10/31ニベ誤記補正済"},
    {cat:"汚染水・処理水", name:"汚染水・ALPS処理水・建屋滞留水（週次全内訳）", src:"東京電力 週次「たまり水の貯蔵及び処理の状況」PDF", url:"https://www.tepco.co.jp/decommission/information/newsrelease/watermanagement/index-j.html",
      method:"自動PDF→マスターExcel", span:spanOf((ACC.water||[]).map(r=>r[0])), cnt:`${fmtInt((ACC.water||[]).length)} 週 (RO/Sr/濃縮廃液/建屋PMB・HTI/水位含)`,
      fetched:SMETA.acc_wb_updated||"-", status:"自動・最新", stCls:"st-ok", note:"2017/18/24年の既知5行欠損をCOM補正済。水処理二次廃棄物(747週)含む"},
    {cat:"廃棄物管理", name:"固体廃棄物（ガレキ・伐採木・使用済保護衣・焼却灰等）", src:"東京電力 廃炉対策チーム「ガレキ・伐採木・水処理二次廃棄物の管理状況」PDF", url:"https://www.tepco.co.jp/decommission/information/committee/roadmap_progress/index-j.html",
      method:"自動PDF(p1表+p4ベクター15年推移)", span:spanOf(PEXT.solid_waste?.yms), cnt:`${fmtInt((PEXT.solid_waste?.yms||[]).length)} ヶ月 (最新 ${PEXT.solid_waste?.as_of||"-"})`,
      fetched:SMETA.plant_ext_updated||"-", status:"自動・最新", stCls:"st-ok", note:"最新PDF1本から2011/6〜最新の月次保管量・保管区分内訳・容量占有率を自動抽出"},
    {cat:"汚染水・処理水", name:"ALPS処理水 海洋放出実績（回次別）", src:"東京電力 処理水ポータル「放出実績」", url:"https://www.tepco.co.jp/decommission/progress/watertreatment/performance_of_discharges/index-j.html",
      method:"自動HTML→マスターExcel", span:`第1回 〜 第${(ACC.discharge||[]).length}回`, cnt:`${(ACC.discharge||[]).length} 回`,
      fetched:SMETA.acc_wb_updated||"-", status:"自動・最新", stCls:"st-ok", note:"回次別トリチウム総量・3km最大値・放出量"},
    {cat:"汚染水・処理水", name:"ALPS処理水 放出回次別 トリチウム以外核種（29核種）", src:"東京電力 処理水ポータル 各回「排水前分析結果」PDF", url:"https://www.tepco.co.jp/decommission/progress/watertreatment/performance_of_discharges/index-j.html",
      method:"自動PDF解析 (全回次差分キャッシュ)", span:`第1回 〜 第${PEXT.alps_nuclides?.batch_count||0}回 (${PEXT.alps_nuclides?.as_of||"-"})`,
      cnt:`${PEXT.alps_nuclides?.batch_count||0} 回 / 検出 ${(PEXT.alps_nuclides?.detected_nuclides||[]).length} 核種`,
      fetched:SMETA.plant_ext_updated||"-", status:"自動・最新", stCls:"st-ok", note:"C-14/Tc-99/I-129/Sr-90等の回次別濃度・放出量・累計・告示濃度比総和を自動算出"},
    {cat:"汚染水・処理水", name:"RO装置入口 トリチウム（H-3）濃度", src:"東電 exit.pdf 参考図 ＋ 月次 water_*.pdf", url:"https://www.tepco.co.jp/decommission/progress/watertreatment/images/exit.pdf",
      method:"自動PDF(ベクター+月次表)", span:spanOf(ro.dates), cnt:`${fmtInt((ro.dates||[]).length)} 点`,
      fetched:SMETA.plant_ext_updated||"-", status:"自動・最新", stCls:"st-ok", note:`60,000Bq/L較正=${ro.calib_60k_bq_l||"-"}Bq/L。四半期以降を月次PDFで自動補完`},
    {cat:"汚染水・処理水", name:"ALPS処理水(<1) vs 処理途上水(≧1) 比率", src:"東電 alpsstate / alps_tanks.js / purification", url:"https://www.tepco.co.jp/decommission/progress/watertreatment/alpsstate/index-j.html",
      method:"自動HTML/JS", span:`内訳 ${al.snapshot_date||"-"} / 貯蔵 ${al.live?.as_of||"-"}`, cnt:`5区分 (${fmtInt(al.total_filled_m3)} m³)`,
      fetched:SMETA.plant_ext_updated||"-", status:"定期（四半期・週次）", stCls:"st-per", note:"取得スナップショットをcacheに自動蓄積"},
    {cat:"プラント・放射線", name:"1〜3号機 PCV温度・RPV温度・注水量", src:"東京電力「プラント関連パラメータ」1h/6h CSV", url:"https://www.tepco.co.jp/decommission/data/plant_data/archive/index-j.html",
      method:"自動CSV (年次アーカイブ)", span:spanOf(pp.weeks), cnt:`${fmtInt((pp.weeks||[]).length)} 週 (1〜3号機)`,
      fetched:SMETA.plant_ext_updated||"-", status:"自動・最新", stCls:"st-ok", note:"監視計器除外や欠測を除外し週次中央値を算出"},
    {cat:"プラント・放射線", name:"敷地境界モニタリングポスト MP-1〜8", src:"東京電力「モニタリングポスト計測結果」CSV", url:"https://www.tepco.co.jp/decommission/data/monitoring/monitoring_post/index-j.html",
      method:"自動CSV (月2回日平均)", span:spanOf(mp.dates), cnt:`${fmtInt((mp.dates||[]).length)} 点 × 8ポスト`,
      fetched:SMETA.plant_ext_updated||"-", status:"自動・最新", stCls:"st-ok", note:"2012/10以降を月2回代表日平均で取得"},
    {cat:"地下水・気象", name:"建屋地下水流入量・地下水ドレン移送量", src:"廃炉対策チーム「滞留水の貯蔵状況」PDF", url:"https://www.tepco.co.jp/decommission/information/committee/roadmap_progress/index-j.html",
      method:"自動PDFキャッシュ", span:spanOf((ACC.gwd||[]).map(r=>r[0])), cnt:`${fmtInt((ACC.gwd||[]).length)} 期間`,
      fetched:SMETA.acc_wb_updated||"-", status:"自動・最新", stCls:"st-ok", note:"月例平均＋週次報告を統合"},
    {cat:"地下水・気象", name:"サブドレン・地下水バイパス排水実績", src:"東京電力 地下水対策 排水実績公表データ", url:"https://www.tepco.co.jp/decommission/progress/watermanagement/groundwater_drain/index-j.html",
      method:"自動取得→マスターExcel", span:spanOf((ACC.subdrain_m||[]).map(r=>r[0])), cnt:`サブ${(ACC.subdrain_m||[]).length}月 / バイパス${(ACC.bypass_m||[]).length}月`,
      fetched:SMETA.acc_wb_updated||"-", status:"自動・最新", stCls:"st-ok", note:"月別排水量・累計排水量・H-3排出量"},
    {cat:"地下水・気象", name:"浪江 月間降水量", src:"気象庁 アメダス「浪江」過去の気象データ", url:"https://www.data.jma.go.jp/stats/etrn/",
      method:"自動HTML→マスターExcel", span:spanOf((ACC.rain_m||[]).map(r=>r[0])), cnt:`${fmtInt((ACC.rain_m||[]).length)} ヶ月`,
      fetched:SMETA.acc_wb_updated||"-", status:"自動・最新", stCls:"st-ok", note:"排水路・建屋流入量の降雨影響比較用"},
    {cat:"大気・安全・労働", name:"1〜4号機 原子炉建屋 追加的放出量", src:"東京電力 月次「追加的放出量の評価結果」", url:"https://www.tepco.co.jp/decommission/information/committee/roadmap_progress/index-j.html",
      method:"自動PDF→マスターExcel", span:spanOf((ACC.air||[]).map(r=>r[0])), cnt:`${fmtInt((ACC.air||[]).length)} ヶ月`,
      fetched:SMETA.acc_wb_updated||"-", status:"自動・最新", stCls:"st-ok", note:"月次公表（1〜4号機個別＋合計 Bq/時・2011/10〜）"},
    {cat:"大気・安全・労働", name:"平日1日あたり平均作業員数", src:"廃炉対策チーム「対策の概要」PDF図6グラフ", url:"https://www.tepco.co.jp/decommission/information/committee/roadmap_progress/index-j.html",
      method:"自動PDF画像読取(自己較正二重照合)", span:spanOf((ACC.workers||[]).map(r=>r[0])), cnt:`${fmtInt((ACC.workers||[]).length)} ヶ月`,
      fetched:SMETA.acc_wb_updated||"-", status:"自動・最新", stCls:"st-ok", note:"既知23ヶ月で毎回自動較正＋Y座標二重照合(照合失敗時は安全フォールバック)"},
    {cat:"大気・安全・労働", name:"作業者 被ばく線量・不適合件数", src:"東京電力 月次被ばくPDF / 四半期不適合PDF", url:"https://www.tepco.co.jp/decommission/data/deviation/index-j.html",
      method:"自動PDF→マスターExcel", span:`被ばく ${(ACC.exposure||[])[0]?.[0]||"-"}〜${(ACC.exposure||[]).slice(-1)[0]?.[0]||"-"}年度 / 不適合 ${(ACC.futeki||[]).length}四半期`,
      cnt:`被ばく${(ACC.exposure||[]).length}年度 / 不適合${(ACC.futeki||[]).length}四半期`,
      fetched:SMETA.acc_wb_updated||"-", status:"定期（四半期・年度）", stCls:"st-per", note:"旧G区分と新CAQ区分を統合表示"},
    {cat:"トラブル・事案", name:"NUCIA（福島第一全件＋詳細）＆ 東電一斉メール", src:"JANSI NUCIA ＋ 東京電力「報道関係各位一斉メール」", url:"https://www.nucia.jp/nucia/kn/KnTroubleSearch.do?reSearchFlg=1",
      method:"自動差分HTMLスクレイピング", span:`NUCIA ${spanOf(nucDates)} / メール ${spanOf(mailDates)}`,
      cnt:`NUCIA ${fmtInt(nucRecs.length)}件(詳細100%) / メール ${fmtInt((ACC.trouble||[]).length)}件`,
      fetched:SMETA.nucia_updated||"-", status:"自動・最新", stCls:"st-ok", note:"NUCIAは号機未指定で共通388件含む全件取得。メールは続報本文込み"},
  ];
  srcRowsCache = rows;

  const nAuto = rows.filter(r => r.stCls === "st-ok").length;
  const nPer = rows.filter(r => r.stCls === "st-per").length;
  const nMan = rows.filter(r => r.stCls === "st-man").length;
  $("srcKpis").innerHTML = `
    <div class="kpi out"><div class="kpi-label">管理データ系統数</div><div class="kpi-val">${rows.length} <span style="font-size:0.8rem">系統</span></div><div class="kpi-sub">すべて東電・NUCIA・気象庁の公式一次資料</div></div>
    <div class="kpi sw"><div class="kpi-label">自動取得・最新化</div><div class="kpi-val" style="color:#166534">${nAuto} <span style="font-size:0.8rem">系統</span></div><div class="kpi-sub">CSV / PDF / HTML 差分キャッシュ対応</div></div>
    <div class="kpi h3"><div class="kpi-label">定期更新（四半期・年度）</div><div class="kpi-val">${nPer} <span style="font-size:0.8rem">系統</span></div><div class="kpi-sub">ALPS 5区分・被ばく・不適合</div></div>
    <div class="kpi in"><div class="kpi-label">要手動確認</div><div class="kpi-val" style="color:${nMan ? "#b45309" : "#166534"}">${nMan} <span style="font-size:0.8rem">系統</span></div><div class="kpi-sub">${nMan ? "手動更新対象の系統あり" : "手動対応不要（全系統自動・定期取得）"}</div></div>
    <div class="kpi sr"><div class="kpi-label">HTML生成日時</div><div class="kpi-val" style="font-size:1.1rem">${esc(DATA.generated_at)}</div><div class="kpi-sub">完全オフライン単一HTML出力</div></div>`;

  $("srcStatusTable").innerHTML = `<thead><tr><th>区分</th><th>データ項目</th><th>公式出典（外部リンク）</th><th>取得方式</th><th>収録期間</th><th>収録件数</th><th>最終取得/更新</th><th>状況</th><th>特記事項・制約</th></tr></thead><tbody>` +
    rows.map(r => `<tr>
      <td>${esc(r.cat)}</td>
      <td><b>${esc(r.name)}</b></td>
      <td style="white-space:normal;min-width:210px"><a href="${esc(r.url)}" target="_blank" rel="noopener" style="color:#1d4ed8;text-decoration:none">${esc(r.src)} ↗</a></td>
      <td style="font-size:0.8rem">${esc(r.method)}</td>
      <td style="font-size:0.8rem">${esc(r.span)}</td>
      <td style="font-size:0.8rem">${esc(r.cnt)}</td>
      <td style="font-size:0.8rem;color:var(--muted)">${esc(r.fetched)}</td>
      <td><span class="st-badge ${r.stCls}">${esc(r.status)}</span></td>
      <td style="white-space:normal;min-width:220px;font-size:0.79rem;color:var(--muted)">${esc(r.note)}</td>
    </tr>`).join("") + "</tbody>";
}
$("srcStatusCsvBtn").onclick = () => downloadCsv(
  "fukushima_data_sources_status.csv",
  ["区分","データ項目","公式出典","URL","取得方式","収録期間","収録件数","最終取得日時","状況","特記事項"],
  srcRowsCache.map(r => [r.cat, r.name, r.src, r.url, r.method, r.span, r.cnt, r.fetched, r.status, r.note])
);

// ====================================================================
// PART D: UNIFIED HEADER & TAB ROUTER
// ====================================================================
$("headMeta").textContent =
  `更新: ${DATA.generated_at} ｜ 海側 ${Object.keys(STATIONS).length}地点 ・ 汚染水 ${ACC.water?.length||0}週 ・ 港湾内魚 ${fmtInt(IN_ROWS.length)}件 ・ 港湾外魚 ${fmtInt(OUT_ROWS.length)}件 ・ 海藻 ${fmtInt(SW_ROWS.length)}件`;

const renderedTabs = new Set();
const BIOTA_SUBS = new Set(["overview", "port_in", "port_out", "seaweed", "h3_sr"]);
let activeBiotaSub = "overview";

function activateBiotaSub(sub) {
  if (!BIOTA_SUBS.has(sub)) sub = "overview";
  activeBiotaSub = sub;
  document.querySelectorAll("#biotaSubTabs .subtab-btn").forEach(b => b.classList.toggle("active", b.dataset.sub === sub));
  document.querySelectorAll("#tab-biota > .panel").forEach(p => p.classList.toggle("active", p.id === "tab-" + sub));
  if (sub === "overview") {
    if (!renderedTabs.has(sub)) { renderOverview(); renderedTabs.add(sub); }
    else drawOverviewChart();
  }
  if (sub === "port_in") { if (!renderedTabs.has(sub)) { inExplorer.refresh(); renderedTabs.add(sub); } else inExplorer.redraw(); }
  if (sub === "port_out") { if (!renderedTabs.has(sub)) { outExplorer.refresh(); renderedTabs.add(sub); } else outExplorer.redraw(); }
  if (sub === "seaweed") { renderSeaweed(); renderedTabs.add(sub); }
  if (sub === "h3_sr") { renderH3Distance(); renderH3(); renderSr(); renderedTabs.add(sub); }
}

function activateTab(rawTab) {
  let tab = rawTab || "seaside_map";
  if (tab === "plant") tab = "water_alps";
  if (BIOTA_SUBS.has(tab)) {
    activeBiotaSub = tab;
    tab = "biota";
  }
  document.querySelectorAll(".tab-btn").forEach(b => b.classList.toggle("active", b.dataset.tab === tab));
  document.querySelectorAll("main > .panel").forEach(p => p.classList.toggle("active", p.id === "tab-" + tab));
  if (tab === "seaside_map") {
    if (!renderedTabs.has(tab)) {
      selectStation(selectedSid);
      renderMapStationTable();
      renderedTabs.add(tab);
    } else {
      renderMapSvg();
      renderStationChart();
    }
  }
  if (tab === "port_leakage") { renderLeakageTab(); renderedTabs.add(tab); }
  if (tab === "water_alps") { renderWaterAlpsTab(); renderedTabs.add(tab); }
  if (tab === "plant_ops") { renderPlantOpsTab(); renderedTabs.add(tab); }
  if (tab === "biota") { activateBiotaSub(activeBiotaSub); renderedTabs.add("biota"); }
  if (tab === "sources") { renderSourcesTab(); renderedTabs.add(tab); }
}
window.activateTab = activateTab;
document.querySelectorAll(".tab-btn").forEach(b => b.addEventListener("click", () => activateTab(b.dataset.tab)));
document.querySelectorAll("#biotaSubTabs .subtab-btn").forEach(b => b.addEventListener("click", () => activateBiotaSub(b.dataset.sub)));
window.addEventListener("resize", () => {
  const active = document.querySelector(".tab-btn.active")?.dataset.tab || "seaside_map";
  activateTab(active);
});

activateTab("seaside_map");
</script>
</body>
</html>
"""


def main():
    ap = argparse.ArgumentParser(description="福島第一 統合HTMLダッシュボード生成")
    ap.add_argument("--out", default=str(TOOL_DIR / "output" / "fukushima_integrated_dashboard.html"))
    ap.add_argument("--accident-workbook", default="", help="福一事故各種データ集ブックのパス（省略時はconfig.jsonまたは最新backup）")
    ap.add_argument("--fish-workbook", default="", help="魚類ブックのパス（省略時はconfig.json）")
    args = ap.parse_args()
    out = build_integrated_html(Path(args.out), args.accident_workbook, args.fish_workbook)
    print(f"統合HTMLダッシュボード生成完了: {out} ({out.stat().st_size / 1024:.0f} KB)")


if __name__ == "__main__":
    main()
