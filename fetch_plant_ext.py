# -*- coding: utf-8 -*-
"""
福島第一原子力発電所 拡張データ取得スクリプト（RO装置入口トリチウム / ALPS処理水・処理途上水比率 /
1〜3号機 PCV温度・RPV温度・注水量 / 敷地境界モニタリングポスト MP-1〜MP-8 線量率）

取得先（すべて東京電力公式公開ページ・PDF・CSV）:
  1. RO装置入口トリチウム濃度（2011〜最新）:
       - 多核種除去設備出口の放射能濃度 (exit.pdf) 参考図（ベクター座標抽出, 2011/09〜四半期最新）
       - 水処理設備の放射能濃度測定結果 (water_YYMMDD-j.pdf, 月次最新分の自動追記)
  2. ALPS処理水（告示濃度比総和<1） vs 処理途上水（>=1）残量・比率＆タンク解体状況:
       - 処理水ポータル (alpsstate/index-j.html, alps_tanks.js, purification/index-j.html)
       - 過去の取得スナップショットを cache/alps_ratio_history.json に自動蓄積
  3. 1〜3号機 プラント関連パラメータ（2012〜最新, 週次代表値）:
       - csv_1h_data_{1u,2u,3u}-j.csv（合計炉注水流量 m3/h・RPV底部温度 ℃）
       - csv_6h_data_{1u,2u,34u}-j.csv（PCV温度 ℃）
  4. 敷地境界モニタリングポスト MP-1〜MP-8 空間線量率（2012/10〜最新, 月2回代表値）:
       - f1-rt/csv-j/f1-mp-YYYYMMDD23-j.csv (μSv/h)

出力:
  cache/parsed_plant_ext.json
"""
import argparse
import csv
import datetime as dt
import io
import json
import math
import re
import statistics
import unicodedata
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import urljoin

import pymupdf
import requests
from bs4 import BeautifulSoup

BASE = "https://www.tepco.co.jp"
TOOL_DIR = Path(__file__).resolve().parent
CACHE_DIR = TOOL_DIR / "cache"
EXT_DIR = CACHE_DIR / "plant_ext"
OUT_JSON = CACHE_DIR / "parsed_plant_ext.json"
ALPS_HIST_JSON = CACHE_DIR / "alps_ratio_history.json"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) fukushima-plant-ext"}


def nfkc(s: str) -> str:
    return unicodedata.normalize("NFKC", s or "")


def make_session() -> requests.Session:
    s = requests.Session()
    s.headers.update(UA)
    return s


NET = []   # 通信の結果。True=返事あり（404を含む） / False=失敗


def fetch_bytes(s: requests.Session, url: str, dest: Path | None = None,
                force: bool = False, offline: bool = False, timeout: int = 25) -> bytes | None:
    if dest and dest.exists() and dest.stat().st_size > 20 and (offline or not force):
        return dest.read_bytes()
    if offline:
        return None
    for _ in range(2):
        try:
            r = s.get(url, timeout=timeout)
            if r.status_code == 404:
                NET.append(True)
                return None
            r.raise_for_status()
            NET.append(True)
            if dest:
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(r.content)
            return r.content
        except Exception:
            pass
    NET.append(False)
    return dest.read_bytes() if (dest and dest.exists() and dest.stat().st_size > 20) else None


def decode_jp(raw: bytes) -> str:
    for enc in ("utf-8-sig", "cp932", "utf-8"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("cp932", errors="replace")


def decode_csv_jp(raw: bytes) -> str:
    for enc in ("cp932", "utf-8-sig", "utf-8"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("cp932", errors="replace")


# =====================================================================
# 1. RO装置入口 トリチウム濃度 (2011/09〜最新)
# =====================================================================
def parse_exit_pdf_ro_h3(pdf_bytes: bytes) -> dict | None:
    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    target_pg = None
    for pg in reversed(doc):
        txt = nfkc(pg.get_text())
        if ("RO" in txt or "淡水化" in txt) and ("トリチウム" in txt or "H-3" in txt) and "60,000" in txt:
            target_pg = pg
            break
    if target_pg is None:
        return None

    # 日付軸の開始・終了をテキストから動的取得（例: 2011/3/1 〜 2026/9/30）
    axis_dates = []
    for w in target_pg.get_text("words"):
        m = re.match(r"^(\d{4})/(\d{1,2})/(\d{1,2})$", nfkc(w[4]))
        if m:
            y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
            if 2010 <= y <= 2035:
                axis_dates.append(dt.date(y, mo, d))
    if len(axis_dates) < 2:
        return None
    d_start, d_end = min(axis_dates), max(axis_dates)
    span_days = (d_end - d_start).days

    drw = target_pg.get_drawings()
    # グリッド線を取得（90度回転ページ: 定数Xが対数濃度軸, 定数Yが日付軸）
    v_xs, h_ys = [], []
    blue_x = None
    for d in drw:
        rc = d["rect"]
        col = d.get("color")
        if rc.width < 1.0 and rc.height > 300:
            if col and col[2] > 0.7 and col[0] < 0.3 and col[1] < 0.3:
                blue_x = rc.x0
            elif col and abs(col[0] - col[1]) < 0.1 and abs(col[1] - col[2]) < 0.1 and col[0] > 0.5:
                v_xs.append(round(rc.x0, 3))
        elif rc.height < 1.0 and rc.width > 300:
            if col and abs(col[0] - col[1]) < 0.1 and abs(col[1] - col[2]) < 0.1 and col[0] > 0.5:
                h_ys.append(round(rc.y0, 3))

    v_xs = sorted(set(v_xs))
    h_ys = sorted(set(h_ys))
    if len(v_xs) < 4 or len(h_ys) < 2:
        return None

    x_top, x_bot = v_xs[0], v_xs[-1]  # 10^7, 10^4
    y_end, y_start = h_ys[0], h_ys[-1]  # d_end, d_start

    # 較正チェック（告示濃度限度 60,000 Bq/L の青破線）
    calib_60k = None
    if blue_x is not None and x_top <= blue_x <= x_bot:
        logv_60 = 7.0 - 3.0 * (blue_x - x_top) / (x_bot - x_top)
        calib_60k = round(10 ** logv_60)

    # プロット領域内の赤マーカー（円/点）を抽出
    seen = set()
    pts = []
    for d in drw:
        rc = d["rect"]
        fill = d.get("fill")
        col = d.get("color")
        is_red = (
            (fill and fill[0] > 0.7 and fill[1] < 0.3 and fill[2] < 0.3)
            or (col and col[0] > 0.7 and col[1] < 0.3 and col[2] < 0.3)
        )
        if not is_red:
            continue
        if not (1.0 < rc.width < 12.0 and 1.0 < rc.height < 12.0):
            continue
        cx = (rc.x0 + rc.x1) / 2.0
        cy = (rc.y0 + rc.y1) / 2.0
        if not (x_top - 2 <= cx <= x_bot + 2 and y_end - 2 <= cy <= y_start + 2):
            continue
        key = (round(cx, 1), round(cy, 1))
        if key in seen:
            continue
        seen.add(key)
        logv = 7.0 - 3.0 * (cx - x_top) / (x_bot - x_top)
        val = round(10 ** logv)
        days = span_days * (y_start - cy) / (y_start - y_end)
        date_iso = (d_start + dt.timedelta(days=round(days))).isoformat()
        pts.append((date_iso, val))

    pts.sort(key=lambda t: t[0])
    # 同一日付が複数ある場合は平均ではなく個別点（または最大）として保持（散布図なので同日複数点もそのまま残せるが、0.1pt未満の完全重複は除去済み）
    return {
        "axis_start": d_start.isoformat(),
        "axis_end": d_end.isoformat(),
        "calib_60k_bq_l": calib_60k,
        "points": pts,
    }


def parse_water_pdf_ro_h3(pdf_bytes: bytes) -> tuple[str, float] | None:
    """月次「水処理設備の放射能濃度測定結果」(water_YYMMDD-j.pdf) から
    ⑥ 淡水化装置 入口水 の採取日と H-3 濃度 (Bq/L = Bq/cm3 × 1000) を抽出する。"""
    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    if len(doc) == 0:
        return None
    pg = doc[0]
    mat = pg.rotation_matrix
    words = []
    for w in pg.get_text("words"):
        rc = pymupdf.Rect(w[:4]) * mat
        words.append((rc.x0, rc.y0, rc.x1, rc.y1, w[4]))
    # ページテキスト全体から単位確認
    full = nfkc(pg.get_text())
    mult = 1000.0 if ("Bq/cm3" in full or "Bq/cm³" in full) else 1.0

    # ⑥（淡水化装置 入口水）の列のX座標を特定
    # 表は ①..⑩ の10列。まず「入口水」かつ上にある「淡水化装置」のX中心を探す
    ro_x = None
    for w in words:
        t = nfkc(w[4])
        if "⑥" in t:
            ro_x = (w[0] + w[2]) / 2.0
            break
    if ro_x is None:
        for w in words:
            t = nfkc(w[4])
            if "入口水" in t:
                ro_x = (w[0] + w[2]) / 2.0
                break
    if ro_x is None:
        return None

    # H-3 行のY座標を特定
    h3_y = None
    for w in words:
        t = nfkc(w[4])
        if t.startswith("H-3") or "トリチウム" in t:
            h3_y = (w[1] + w[3]) / 2.0
            break
    if h3_y is None:
        return None

    # ro_x に近い列から採取日（YYYY年M月D日）と H-3 数値（科学表記 e.g. 7.2E+02）を探す
    date_str = None
    h3_val = None
    col_words = [w for w in words if abs(((w[0] + w[2]) / 2.0) - ro_x) < 38]
    # 日付
    col_text = " ".join(nfkc(w[4]) for w in sorted(col_words, key=lambda x: (round(x[1], 1), x[0])))
    m_d = re.search(r"(\d{4})年\s*(\d{1,2})月\s*(\d{1,2})日", col_text)
    if m_d:
        date_str = f"{int(m_d.group(1)):04d}-{int(m_d.group(2)):02d}-{int(m_d.group(3)):02d}"
    # H-3 値（h3_y から ±18pt 以内）
    for w in col_words:
        wy = (w[1] + w[3]) / 2.0
        if abs(wy - h3_y) < 18:
            t = nfkc(w[4]).strip()
            m_v = re.match(r"^(\d+(?:\.\d+)?[Ee][+-]?\d+|\d+(?:\.\d+)?)$", t)
            if m_v:
                h3_val = round(float(m_v.group(1)) * mult)
                break
    if date_str and h3_val and h3_val > 1000:
        return (date_str, h3_val)
    return None


def fetch_ro_h3(s: requests.Session, offline: bool = False) -> dict:
    print("  [1/4] RO装置入口 トリチウム濃度 (exit.pdf + 最新 water_*.pdf) を取得中...")
    exit_url = f"{BASE}/decommission/progress/watertreatment/images/exit.pdf"
    raw = fetch_bytes(s, exit_url, EXT_DIR / "exit.pdf", force=not offline, offline=offline)
    pts_map = {}
    src_map = {}
    calib = None
    axis_end = None
    if raw:
        res = parse_exit_pdf_ro_h3(raw)
        if res:
            calib = res["calib_60k_bq_l"]
            axis_end = res["axis_end"]
            for d_s, val in res["points"]:
                pts_map[d_s] = val
                src_map[d_s] = "exit_pdf"
            print(f"    exit.pdf p29 抽出: {len(pts_map)} 点 ({res['axis_start']}〜{axis_end}, 60,000Bq/L較正={calib})")

    # 最新月の water_YYMMDD-j.pdf を取得して exit.pdf の最終日以降を自動補完
    max_exit_date = max(pts_map.keys()) if pts_map else "2026-09-30"
    water_urls = []
    idx_raw = fetch_bytes(s, f"{BASE}/decommission/data/analysis/index-j.html",
                          EXT_DIR / "analysis_index.html", force=not offline, offline=offline)
    if idx_raw:
        html = decode_jp(idx_raw)
        for m in re.findall(r'href="([^"]*/water_\d+[^"]*\.pdf)"', html, re.I):
            water_urls.append(urljoin(f"{BASE}/decommission/data/analysis/index-j.html", m))

    # exit.pdf の最終月から今月までのアーカイブページもチェック
    try:
        cur = dt.date.fromisoformat(max_exit_date).replace(day=1)
        today = dt.date.today()
        while cur <= today:
            ym = cur.strftime("%Y%m")
            au = f"{BASE}/decommission/data/analysis/archive/{cur.year}/{ym}-j.html"
            araw = fetch_bytes(s, au, EXT_DIR / f"analysis_arch_{ym}.html",
                               force=(cur.year == today.year and cur.month >= today.month - 1 and not offline),
                               offline=offline)
            if araw:
                ahtml = decode_jp(araw)
                for m in re.findall(r'href="([^"]*/water_\d+[^"]*\.pdf)"', ahtml, re.I):
                    water_urls.append(urljoin(au, m))
            # next month
            cur = (cur.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
    except Exception:
        pass

    added_tail = 0
    for wu in sorted(set(water_urls)):
        fn = re.sub(r"[^A-Za-z0-9._-]+", "_", wu.split("/")[-1])
        wraw = fetch_bytes(s, wu, EXT_DIR / fn, force=False, offline=offline)
        if not wraw:
            continue
        parsed = parse_water_pdf_ro_h3(wraw)
        if parsed:
            d_s, val = parsed
            if d_s > max_exit_date:
                pts_map[d_s] = val
                src_map[d_s] = "water_pdf"
                added_tail += 1
    if added_tail:
        print(f"    最新 water_*.pdf から追記: +{added_tail} 点")

    sorted_dates = sorted(pts_map.keys())
    return {
        "source": "東京電力「多核種除去設備出口の放射能濃度」参考図(exit.pdf) ＋ 月次「水処理設備の放射能濃度測定結果」(water_*.pdf)",
        "limit_bq_l": 60000,
        "calib_60k_bq_l": calib,
        "as_of": sorted_dates[-1] if sorted_dates else None,
        "dates": sorted_dates,
        "values": [pts_map[d] for d in sorted_dates],
        "sources": [src_map[d] for d in sorted_dates],
        "annotations": [
            {"date": "2018-04-11", "label": "建屋水位の低下操作等による影響"},
            {"date": "2022-09-15", "label": "地震に伴うPCV水位低下による影響"},
            {"date": "2025-09-15", "label": "1号S/C水位低下による影響"},
        ],
    }


# =====================================================================
# 2. ALPS処理水（告示比<1） vs 処理途上水（>=1）残量比率＆タンク収支
# =====================================================================
def fetch_alps_ratio(s: requests.Session, offline: bool = False) -> dict:
    print("  [2/4] ALPS処理水 (<1) vs 処理途上水 (>=1) 比率・タンク状況を取得中...")
    alps_raw = fetch_bytes(s, f"{BASE}/decommission/progress/watertreatment/alpsstate/index-j.html",
                           EXT_DIR / "alpsstate.html", force=not offline, offline=offline)
    js_raw = fetch_bytes(s, f"{BASE}/decommission/progress/watertreatment/_assets/js/alps_tanks.js",
                         EXT_DIR / "alps_tanks.js", force=not offline, offline=offline)
    pur_raw = fetch_bytes(s, f"{BASE}/decommission/progress/watermanagement/purification/index-j.html",
                          EXT_DIR / "purification.html", force=not offline, offline=offline)

    bands = []
    snap_date = None
    if alps_raw:
        html = decode_jp(alps_raw)
        m_dt = re.search(r'class="tank-graph_date"[^>]*>\s*\(?(\d{4})年(\d{1,2})月(\d{1,2})日', html)
        if m_dt:
            snap_date = f"{int(m_dt.group(1)):04d}-{int(m_dt.group(2)):02d}-{int(m_dt.group(3)):02d}"
        band_meta = [
            ("value01", "〜1倍（ALPS処理水）", "alps_lt1", "#2563eb"),
            ("value02", "1〜5倍（処理途上水）", "in_progress", "#f59e0b"),
            ("value03", "5〜10倍（処理途上水）", "in_progress", "#f97316"),
            ("value04", "10〜100倍（処理途上水）", "in_progress", "#ef4444"),
            ("value05", "100倍〜（処理途上水）", "in_progress", "#991b1b"),
        ]
        for cls, label, kind, color in band_meta:
            m = re.search(
                rf'tank-graph_value-inner\s+{cls}[^>]*>.*?'
                rf'<span[^>]*>(\d+(?:\.\d+)?)</span>%.*?\(([0-9,]+)m',
                html, re.S
            )
            if m:
                bands.append({
                    "key": cls,
                    "label": label,
                    "kind": kind,
                    "color": color,
                    "pct": float(m.group(1)),
                    "m3": int(m.group(2).replace(",", "")),
                })

    lt1_m3 = sum(b["m3"] for b in bands if b["kind"] == "alps_lt1")
    ge1_m3 = sum(b["m3"] for b in bands if b["kind"] != "alps_lt1")
    tot_filled = lt1_m3 + ge1_m3
    lt1_pct = round(lt1_m3 / tot_filled * 100, 1) if tot_filled else None
    ge1_pct = round(ge1_m3 / tot_filled * 100, 1) if tot_filled else None

    live = {}
    if js_raw:
        jst = decode_jp(js_raw)
        def _jv(pat):
            m = re.search(pat, jst)
            return int(m.group(1).replace(",", "")) if m else None
        yy = _jv(r"var\s+yyyy\s*=\s*(\d+)")
        mm = _jv(r"var\s+m\s*=\s*(\d+)")
        dd = _jv(r"var\s+d\s*=\s*(\d+)")
        if yy and mm and dd:
            live["as_of"] = f"{yy:04d}-{mm:02d}-{dd:02d}"
        live["storage_m3"] = _jv(r"meter1-val[^>]*>([0-9,]+)")
        live["pre_discharge_m3"] = 1336502  # 海洋放出前(2023年8月)公式基準値
        live["new_generated_m3"] = _jv(r"tankTable_amountVal01\.innerHTML\s*=\s*'([0-9,]+)'")
        live["cum_discharged_m3"] = _jv(r"tankTable_amountVal02\.innerHTML\s*=\s*'([0-9,]+)'")
        live["net_decrease_m3"] = _jv(r"tankTable_decreaseVal01\.innerHTML\s*=\s*'([0-9,]+)'")
        live["net_decrease_pct"] = _jv(r"tankTable_decreaseVal02\.innerHTML\s*=\s*'([0-9,]+)'")
        live["sr_water_m3"] = _jv(r"str\.innerHTML\s*=\s*'([0-9,]+)")

    tanks = {}
    if pur_raw:
        pt = nfkc(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", decode_jp(pur_raw))))
        m_as = re.search(r"(\d{4})年\s*(\d{1,2})月\s*(\d{1,2})日\s*時点", pt)
        if m_as:
            tanks["as_of"] = f"{int(m_as.group(1)):04d}-{int(m_as.group(2)):02d}-{int(m_as.group(3)):02d}"
        m_cnt = re.search(r"ALPS処理水等\s*([0-9,]+)基\s*([0-9,]+)基\s*\(([^)]+)\)", pt)
        if m_cnt:
            tanks["alps_tanks_start"] = int(m_cnt.group(1).replace(",", ""))
            tanks["alps_tanks_now"] = int(m_cnt.group(2).replace(",", ""))
            tanks["alps_tanks_delta"] = m_cnt.group(3)
        m_pre = re.search(r"ALPS処理前水\s*([0-9,]+)基\s*([0-9,]+)基", pt)
        if m_pre:
            tanks["pre_alps_tanks"] = int(m_pre.group(2).replace(",", ""))

    # 過去の取得スナップショットを自動蓄積（四半期ごとの公式公表値の履歴を保持）
    history = []
    if ALPS_HIST_JSON.exists():
        try:
            history = json.loads(ALPS_HIST_JSON.read_text(encoding="utf-8"))
        except Exception:
            history = []
    if snap_date and bands:
        rec = {
            "date": snap_date,
            "lt1_m3": lt1_m3,
            "ge1_m3": ge1_m3,
            "lt1_pct": lt1_pct,
            "ge1_pct": ge1_pct,
            "bands": {b["key"]: b["m3"] for b in bands},
        }
        history = [h for h in history if h.get("date") != snap_date]
        history.append(rec)
        history.sort(key=lambda x: x["date"])
        ALPS_HIST_JSON.parent.mkdir(parents=True, exist_ok=True)
        ALPS_HIST_JSON.write_text(json.dumps(history, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"    ALPS比率 ({snap_date}): ALPS処理水(<1)={lt1_m3:,}m3 ({lt1_pct}%) / 処理途上水(>=1)={ge1_m3:,}m3 ({ge1_pct}%) / 最新貯蔵量={live.get('storage_m3')}")
    return {
        "source": "東京電力 処理水ポータル「ALPS処理水等の低減状況」(alpsstate / alps_tanks.js) ＆ タンク保管状況",
        "snapshot_date": snap_date,
        "bands": bands,
        "lt1_m3": lt1_m3,
        "ge1_m3": ge1_m3,
        "lt1_pct": lt1_pct,
        "ge1_pct": ge1_pct,
        "total_filled_m3": tot_filled,
        "live": live,
        "tanks": tanks,
        "history": history,
    }


# =====================================================================
# 3. 1〜3号機 プラント関連パラメータ（PCV温度・RPV底部温度・注水量）
# =====================================================================
def _parse_float(v: str, lo: float, hi: float) -> float | None:
    t = nfkc(v).strip()
    if not t or t in ("-", "―", "−", "ND", "N/A", "確認中", "調査中"):
        return None
    # 末尾の注記記号(*1等)を除去
    m = re.match(r"^([+-]?\d+(?:\.\d+)?)", t)
    if not m:
        return None
    x = float(m.group(1))
    return x if lo <= x <= hi else None


def _parse_ts_date(s: str) -> dt.date | None:
    m = re.match(r"(\d{4})[/-](\d{1,2})[/-](\d{1,2})", nfkc(s).strip())
    if not m:
        return None
    try:
        return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def _week_key(d: dt.date) -> str:
    # 各ISO週の月曜日を週代表日とする
    return (d - dt.timedelta(days=d.weekday())).isoformat()


# 故障した温度計: (号機, 計器番号, 開始日, 終了日)。最後は氷点下まで下がり、隣の計器（45〜48℃）と合わない
BAD_THERMOMETERS = [(2, "TE-2-3-69H2", dt.date(2012, 9, 15), dt.date(2012, 10, 12))]


def _parse_plant_1h_csv(raw: bytes, unit: int) -> tuple[dict, dict]:
    """1h CSV から週次の (合計炉注水流量 m3/h, RPV底部温度 ℃) リストを集計。"""
    txt = decode_csv_jp(raw)
    rows = list(csv.reader(io.StringIO(txt)))
    if len(rows) < 4:
        return {}, {}
    hdr = [nfkc(x).upper() for x in rows[0]]   # 2012年前半は計器名が小文字
    units_row = [nfkc(x) for x in rows[1]] if len(rows) > 1 else []
    status_row = [nfkc(x) for x in rows[2]] if len(rows) > 2 else []

    # 合計注水流量 or FDW + CS
    tot_idx = next((i for i, h in enumerate(hdr) if "合計炉注水流量" in h or "合計注水流量" in h), None)
    fdw_idx = next((i for i, h in enumerate(hdr) if ("FDW" in h or "給水系" in h) and ("注水" in h or "流量" in h) and "温度" not in h), None)
    cs_idx = next((i for i, h in enumerate(hdr) if ("CS" in h or "炉心スプレイ" in h) and ("注水" in h or "流量" in h) and "温度" not in h), None)

    # RPV温度列（℃列のうち注水温度を除く。除外計器は欠測'-'になるため数値フィルタで自然除外）
    rpv_idxs = []
    for i, h in enumerate(hdr):
        if i == 0:
            continue
        u_txt = units_row[i] if i < len(units_row) else ""
        if "℃" not in u_txt and "温度" not in h and "HEAD" not in h and "SKIRT" not in h and "DOWNCOM" not in h:
            continue
        if "注水" in h or "ライン" in h or "プール" in h:
            continue
        if any(k in h for k in ("RPV", "底部", "スカート", "SKIRT", "VESSEL", "TE-263-69", "TE-2-3-69", "フランジ", "ノズル")):
            rpv_idxs.append(i)

    inj_wk = defaultdict(list)
    rpv_wk = defaultdict(list)
    for r in rows[2:]:
        if not r:
            continue
        d = _parse_ts_date(r[0])
        if not d:
            continue
        wk = _week_key(d)
        # 注水流量
        iv = None
        if tot_idx is not None and tot_idx < len(r):
            iv = _parse_float(r[tot_idx], 0.0, 40.0)
        if iv is None and (fdw_idx is not None or cs_idx is not None):
            vf = _parse_float(r[fdw_idx], 0.0, 30.0) if (fdw_idx is not None and fdw_idx < len(r)) else None
            vc = _parse_float(r[cs_idx], 0.0, 30.0) if (cs_idx is not None and cs_idx < len(r)) else None
            if vf is not None or vc is not None:
                iv = (vf or 0.0) + (vc or 0.0)
        if iv is not None:
            inj_wk[wk].append(iv)
        # RPV温度
        if rpv_idxs:
            tvs = [_parse_float(r[i], 5.0, 220.0) for i in rpv_idxs if i < len(r)
                   and not any(unit == u and tag in hdr[i] and a <= d <= b for u, tag, a, b in BAD_THERMOMETERS)]
            tvs = [x for x in tvs if x is not None]
            if tvs:
                rpv_wk[wk].append(statistics.median(tvs))
    return inj_wk, rpv_wk


def _parse_plant_6h_csv(raw: bytes, unit: int) -> dict:
    """6h CSV から週次の PCV温度 (℃) リストを集計。"""
    txt = decode_csv_jp(raw)
    rows = list(csv.reader(io.StringIO(txt)))
    if len(rows) < 4:
        return {}
    hdr = [nfkc(x).upper() for x in rows[0]]   # 2012年前半は計器名が小文字
    units_row = [nfkc(x) for x in rows[1]] if len(rows) > 1 else []
    status_row = [nfkc(x) for x in rows[2]] if len(rows) > 2 else []

    pcv_idxs = []
    for i, h in enumerate(hdr):
        if i == 0:
            continue
        u_txt = units_row[i] if i < len(units_row) else ""
        if "℃" not in u_txt and "温度" not in h and "AIR" not in h and "PCV" not in h:
            continue
        if "プール" in h or "隔離弁" in h or "BELLOWS" in h or "圧力抑制室" in h or "サプレッション" in h:
            continue
        if unit == 1 and any(k in h for k in ("PCV温度", "TE-1625T", "格納容器温度", "RETURN AIR", "SUPPLY AIR", "TE-1625")):
            pcv_idxs.append(i)
        elif unit == 2 and any(k in h for k in ("PCV温度", "TE-16-007", "TE-16-008", "TE-16-114W", "RETURN AIR DRYWELL", "SUPPLY AIR D/W", "格納容器温度")):
            pcv_idxs.append(i)
        elif unit == 3 and any(k in h for k in ("格納容器空調機", "TE-16-114", "PCV温度", "RETURN AIR", "SUPPLY AIR")):
            pcv_idxs.append(i)
    # フォールバック（古い2012-2013 CSVで列名が変わっている場合）
    if not pcv_idxs:
        for i, h in enumerate(hdr):
            u_txt = units_row[i] if i < len(units_row) else ""
            if "℃" in u_txt and any(k in h for k in ("PCV", "格納容器", "TE-16")):
                if "プール" not in h and "隔離弁" not in h:
                    pcv_idxs.append(i)

    pcv_wk = defaultdict(list)
    for r in rows[2:]:
        if not r:
            continue
        d = _parse_ts_date(r[0])
        if not d:
            continue
        wk = _week_key(d)
        tvs = [_parse_float(r[i], 5.0, 200.0) for i in pcv_idxs if i < len(r)]
        tvs = [x for x in tvs if x is not None]
        if tvs:
            pcv_wk[wk].append(statistics.median(tvs))
    return pcv_wk


# 読み取りを直した年。保存済みの年別キャッシュがこれより古ければ取り直す
PLANT_YEAR_REV = {2012: 3, 2022: 2}


def _plant_year_final(yr: int, rec: dict) -> bool:
    """年別キャッシュをそのまま使ってよいか（読み取りの版が新しく、年末まで取得済み）"""
    if rec.get("_rev", 1) < PLANT_YEAR_REV.get(yr, 1):
        return False
    return yr <= 2025 or rec.get("_fetched", "") >= f"{yr + 1}-01-08"


def _discover_plant_year_csvs(s: requests.Session, year: int, offline: bool) -> list[tuple[str, str, int]]:
    """指定年の (kind='1h'|'6h', url, unit=1|2|3) リストを返す。"""
    cur_yr = dt.date.today().year
    is_cur = (year >= cur_yr)
    if year <= 2017:
        idx_url = f"{BASE}/nu/fukushima-np/f1/pla/{year}/index-j.html"
    else:
        idx_url = f"{BASE}/decommission/data/plant_data/archive/{year}-j.html"
    raw = fetch_bytes(s, idx_url, EXT_DIR / f"pla_idx_{year}.html", force=not offline, offline=offline)
    urls = []
    if raw:
        html = decode_jp(raw)
        for href in re.findall(r'href="([^"]+\.csv)"', html, re.I):
            urls.append(urljoin(idx_url, href))
    # 当年の最新半期分 (pdf_csv/{year}/2h/ や 1h/) も確認
    if is_cur or not urls:
        for half in ("1h", "2h"):
            for fn in (
                "csv_1h_data_1u-j.csv", "csv_1h_data_2u-j.csv", "csv_1h_data_3u-j.csv",
                "csv_6h_data_1u-j.csv", "csv_6h_data_2u-j.csv", "csv_6h_data_34u-j.csv",
            ):
                urls.append(f"{BASE}/decommission/data/plant_data/pdf_csv/{year}/{half}/{fn}")

    out = []
    seen = set()
    for u in urls:
        if u in seen:
            continue
        seen.add(u)
        # 2022年1〜5月分は csv_1h_0531data_1u のように日付が入る
        low = re.sub(r"_\d{4}data_", "_data_", u.lower())
        if "csv_1h_data_1u" in low:
            out.append(("1h", u, 1))
        elif "csv_1h_data_2u" in low:
            out.append(("1h", u, 2))
        elif "csv_1h_data_3u" in low:
            out.append(("1h", u, 3))
        elif "csv_6h_data_1u" in low:
            out.append(("6h", u, 1))
        elif "csv_6h_data_2u" in low:
            out.append(("6h", u, 2))
        elif "csv_6h_data_34u" in low or "csv_6h_data_3u" in low:
            out.append(("6h", u, 3))
    return out


def fetch_plant_params(s: requests.Session, offline: bool = False) -> dict:
    print("  [3/4] 1〜3号機 PCV温度・RPV温度・合計炉注水流量 (2012〜最新) を取得中...")
    cur_yr = dt.date.today().year
    # 年ごとの週次集約結果をキャッシュ
    merged = {u: {"pcv": {}, "rpv": {}, "inj": {}} for u in (1, 2, 3)}

    def process_year(yr: int):
        cache_p = EXT_DIR / f"plant_yr_{yr}.json"
        old = {}
        if cache_p.exists():
            try:
                old = json.loads(cache_p.read_text(encoding="utf-8"))
            except Exception:
                old = {}
        if old and (offline or (yr < cur_yr and _plant_year_final(yr, old))):
            return yr, old
        ls = make_session()
        items = _discover_plant_year_csvs(ls, yr, offline=offline)
        yr_acc = {str(u): {"pcv": defaultdict(list), "rpv": defaultdict(list), "inj": defaultdict(list)} for u in (1, 2, 3)}
        failed = not items
        for kind, url, u in items:
            raw = fetch_bytes(ls, url, dest=None, force=True, offline=offline, timeout=30)
            if not raw:
                if yr >= cur_yr and re.search(r"/[12]h/", url):   # 半期ファイルは、まだ無い時期がある
                    continue
                failed = True
                break
            if kind == "1h":
                inj_w, rpv_w = _parse_plant_1h_csv(raw, u)
                for wk, vs in inj_w.items():
                    yr_acc[str(u)]["inj"][wk].extend(vs)
                for wk, vs in rpv_w.items():
                    yr_acc[str(u)]["rpv"][wk].extend(vs)
            else:
                pcv_w = _parse_plant_6h_csv(raw, u)
                for wk, vs in pcv_w.items():
                    yr_acc[str(u)]["pcv"][wk].extend(vs)
        out = {}
        for u_s, dmap in yr_acc.items():
            out[u_s] = {
                k: {wk: round(statistics.median(vs), 2) for wk, vs in sorted(wmap.items()) if vs}
                for k, wmap in dmap.items()
            }
        got = [bool(out[u_s][k]) for u_s in out for k in out[u_s]]
        if failed or not all(got):
            # 一部しか取れなかった年は保存せず、前回の値で補って次回取り直す
            print(f"    ⚠ {yr}年のプラントデータを一部取得できませんでした（前回の値で補完）")
            for u_s in out:
                for k in out[u_s]:
                    out[u_s][k] = {**old.get(u_s, {}).get(k, {}), **out[u_s][k]}
        else:
            out["_rev"] = PLANT_YEAR_REV.get(yr, 1)
            out["_fetched"] = dt.date.today().isoformat()
            cache_p.parent.mkdir(parents=True, exist_ok=True)
            cache_p.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
        return yr, out

    years = list(range(2012, cur_yr + 1))
    with ThreadPoolExecutor(max_workers=6) as ex:
        futs = [ex.submit(process_year, yr) for yr in years]
        for fut in futs:   # 年をまたぐ週の値が実行ごとに変わらないよう、年の順に重ねる
            yr, out = fut.result()
            for u in (1, 2, 3):
                ud = out.get(str(u), {})
                for k in ("pcv", "rpv", "inj"):
                    merged[u][k].update(ud.get(k, {}))

    all_weeks = sorted({wk for u in (1, 2, 3) for k in ("pcv", "rpv", "inj") for wk in merged[u][k].keys()})
    result = {
        "source": "東京電力「プラント関連パラメータ」(1h/6hアーカイブCSV, 週次中央値)",
        "as_of": all_weeks[-1] if all_weeks else None,
        "weeks": all_weeks,
        "units": {
            str(u): {
                "pcv": [merged[u]["pcv"].get(wk) for wk in all_weeks],
                "rpv": [merged[u]["rpv"].get(wk) for wk in all_weeks],
                "inj": [merged[u]["inj"].get(wk) for wk in all_weeks],
            }
            for u in (1, 2, 3)
        },
    }
    print(f"    プラント関連パラメータ完了: {len(all_weeks)} 週 ({all_weeks[0] if all_weeks else '?'}〜{all_weeks[-1] if all_weeks else '?'})")
    return result


# =====================================================================
# 4. 敷地境界モニタリングポスト (MP-1〜MP-8) 空間線量率 (2012/10〜最新)
# =====================================================================
def fill_plant_params(new: dict, prev: dict) -> dict:
    """新しい結果に無い週・欠測を、前回の値で補う（取得失敗で過去の週が消えるのを防ぐ）"""
    if not new.get("weeks"):
        return prev or new
    if not prev.get("weeks"):
        return new
    weeks = sorted(set(new["weeks"]) | set(prev["weeks"]))
    units = {}
    for u, cols in new["units"].items():
        units[u] = {}
        for k, vals in cols.items():
            by = {w: v for w, v in zip(prev["weeks"], prev["units"].get(u, {}).get(k, [])) if v is not None}
            by.update({w: v for w, v in zip(new["weeks"], vals) if v is not None})
            units[u][k] = [by.get(w) for w in weeks]
    return {**new, "as_of": weeks[-1], "weeks": weeks, "units": units}


def _parse_mp_csv(raw: bytes) -> dict | None:
    txt = decode_csv_jp(raw)
    rows = list(csv.reader(io.StringIO(txt)))
    hdr_idx = None
    for i, r in enumerate(rows[:5]):
        if any("MP-1" in nfkc(c) for c in r):
            hdr_idx = i
            break
    if hdr_idx is None:
        return None
    hdr = [nfkc(c) for c in rows[hdr_idx]]
    mp_cols = {}
    for mp_i in range(1, 9):
        tag = f"MP-{mp_i}"
        idx = next((j for j, h in enumerate(hdr) if tag in h), None)
        if idx is not None:
            mp_cols[tag] = idx
    vals = defaultdict(list)
    for r in rows[hdr_idx + 1:]:
        for tag, j in mp_cols.items():
            if j < len(r):
                v = _parse_float(r[j], 0.01, 500.0)
                if v is not None:
                    vals[tag].append(v)
    if not vals:
        return None
    return {tag: round(statistics.mean(vs), 3) for tag, vs in vals.items() if vs}


def fetch_mp_dose(s: requests.Session, offline: bool = False) -> dict:
    print("  [4/4] 敷地境界モニタリングポスト (MP-1〜MP-8) 空間線量率 (2012/10〜最新) を取得中...")
    cache_p = EXT_DIR / "mp_samples.json"
    cached = {}
    if cache_p.exists():
        try:
            cached = json.loads(cache_p.read_text(encoding="utf-8"))
        except Exception:
            cached = {}

    today = dt.date.today()
    targets = []
    cur = dt.date(2012, 10, 1)
    while cur <= today:
        days_try = [21, 28] if (cur.year == 2012 and cur.month == 10) else [1, 15]
        for day in days_try:
            d = cur.replace(day=day)
            if d > today - dt.timedelta(days=1):
                continue
            ds = d.isoformat()
            if ds not in cached:
                targets.append(d)
        cur = (cur.replace(day=28) + dt.timedelta(days=4)).replace(day=1)

    if targets and not offline:
        def worker(d: dt.date):
            ls = make_session()
            # 対象日が欠測/404なら翌日・翌々日にフォールバック
            for off in (0, 1, 2):
                dd = d + dt.timedelta(days=off)
                u = f"{BASE}/nu/fukushima-np/f1-rt/csv-j/f1-mp-{dd.strftime('%Y%m%d')}23-j.csv"
                raw = fetch_bytes(ls, u, dest=None, force=True, offline=False, timeout=15)
                if raw:
                    parsed = _parse_mp_csv(raw)
                    if parsed:
                        return dd.isoformat(), parsed
            return None

        added = 0
        with ThreadPoolExecutor(max_workers=12) as ex:
            futs = [ex.submit(worker, d) for d in targets]
            for fut in as_completed(futs):
                res = fut.result()
                if res:
                    ds, vals = res
                    cached[ds] = vals
                    added += 1
        if added:
            cache_p.parent.mkdir(parents=True, exist_ok=True)
            cache_p.write_text(json.dumps(cached, ensure_ascii=False), encoding="utf-8")
            print(f"    MP新規取得: +{added} 日分（累計 {len(cached)} 点）")

    dates = sorted(cached.keys())
    mps = {f"MP-{i}": [cached[d].get(f"MP-{i}") for d in dates] for i in range(1, 9)}
    print(f"    MP空間線量率完了: {len(dates)} 点 ({dates[0] if dates else '?'}〜{dates[-1] if dates else '?'})")
    return {
        "source": "東京電力「福島第一原子力発電所モニタリングポスト計測結果」(月2回日平均値, μSv/h)",
        "as_of": dates[-1] if dates else None,
        "dates": dates,
        "mps": mps,
    }


def _ym_list(start_ym: str, end_ym: str) -> list[str]:
    sy, sm = map(int, start_ym.split("-"))
    ey, em = map(int, end_ym.split("-"))
    out = []
    y, m = sy, sm
    while (y, m) <= (ey, em):
        out.append(f"{y:04d}-{m:02d}")
        m += 1
        if m > 12:
            y += 1
            m = 1
    return out


def _sample_poly_top(drawing: dict, x0: float, x1: float, n_mo: int, y_bot: float, y_top: float, y_max: float) -> list[int]:
    """閉じた積み上げ面ポリゴンの上辺を等間隔月次グリッド (n_mo点) で線形補間サンプリング"""
    pts = []
    for it in drawing.get("items", []):
        if it[0] == "l":
            if not pts:
                pts.append((it[1].x, it[1].y))
            pts.append((it[2].x, it[2].y))
    if not pts:
        return [0] * n_mo
    by_x = {}
    for x, y in pts:
        k = round(x, 2)
        if k not in by_x or y < by_x[k]:
            by_x[k] = y
    xs = sorted(by_x.keys())
    ys = [by_x[x] for x in xs]
    span_y = max(1e-6, y_bot - y_top)
    res = []
    j = 0
    for i in range(n_mo):
        tx = x0 + (x1 - x0) * i / max(1, n_mo - 1)
        while j + 1 < len(xs) and xs[j + 1] < tx:
            j += 1
        if tx <= xs[0]:
            ty = ys[0]
        elif tx >= xs[-1]:
            ty = ys[-1]
        elif j + 1 < len(xs) and xs[j + 1] > xs[j]:
            f = (tx - xs[j]) / (xs[j + 1] - xs[j])
            ty = ys[j] + f * (ys[j + 1] - ys[j])
        else:
            ty = ys[j]
        val = max(0.0, (y_bot - ty) / span_y * y_max)
        res.append(int(round(val, -2)))
    return res


def _sample_band_mid(drawing: dict, x0: float, x1: float, n_mo: int, y_bot: float, y_top: float, y_max: float) -> list[int]:
    """太線ポリゴン（帯）の中心Y座標を等間隔月次グリッドでサンプリング"""
    pts = []
    for it in drawing.get("items", []):
        if it[0] == "l":
            pts.append((it[1].x, it[1].y))
            pts.append((it[2].x, it[2].y))
    span_y = max(1e-6, y_bot - y_top)
    step = (x1 - x0) / max(1, n_mo - 1)
    tol = max(0.9, step * 0.65)
    res = []
    prev = 0
    for i in range(n_mo):
        tx = x0 + step * i
        near = [y for x, y in pts if abs(x - tx) <= tol]
        if near:
            cy = (min(near) + max(near)) / 2.0
            val = max(0.0, (y_bot - cy) / span_y * y_max)
            prev = int(round(val, -2))
        res.append(prev)
    return res


def _parse_solid_waste_pdf(pdf_path: Path) -> dict:
    """東電『ガレキ・伐採木・水処理二次廃棄物の管理状況』PDF（p1厳密表 + p4ベクター15年推移）を解析"""
    doc = pymupdf.open(pdf_path)
    if len(doc) < 4:
        return {}
    p1_txt = doc[0].get_text()
    p4 = doc[3]
    p4_txt = p4.get_text()

    # 基準日 (例: 2026.10.31時点)
    m_dt = re.search(r"管理状況\((\d{4})\.(\d{1,2})\.(\d{1,2})時点\)", p4_txt) or re.search(
        r"管理状況\((\d{4})\.(\d{1,2})\.(\d{1,2})時点\)", p1_txt
    )
    if not m_dt:
        return {}
    ey, em, ed = int(m_dt.group(1)), int(m_dt.group(2)), int(m_dt.group(3))
    as_of = f"{ey:04d}-{em:02d}-{ed:02d}"
    end_ym = f"{ey:04d}-{em:02d}"

    # P4 左列の3つのプロット枠を自動検出 (瓦礫類・伐採木・使用済保護衣等)
    drs = p4.get_drawings()
    frames = []
    for d in drs:
        col = tuple(round(c, 2) for c in d["fill"]) if d.get("fill") else None
        r = d["rect"]
        if col == (0.0, 0.0, 0.0) and len(d["items"]) == 16 and r.x0 < 150 and 280 <= r.width <= 360 and 90 <= r.height <= 125:
            frames.append(r)
    frames.sort(key=lambda r: r.y0)
    if len(frames) < 3:
        return {}
    fr_rub, fr_tree, fr_suit = frames[0], frames[1], frames[2]

    # 各枠のY軸最大値・開始年月をテキストから検出
    spans = []
    for b in p4.get_text("dict")["blocks"]:
        for ln in b.get("lines", []):
            for sp in ln.get("spans", []):
                spans.append((sp["bbox"], sp["text"].strip()))

    def find_ymax(fr, default_v):
        mx = 0
        for bb, txt in spans:
            if bb[2] <= fr.x0 + 4 and fr.y0 - 8 <= (bb[1] + bb[3]) / 2 <= fr.y1 + 8:
                t = txt.replace(",", "")
                if t.isdigit():
                    mx = max(mx, int(t))
        return mx or default_v

    def find_start_ym(fr, default_ym):
        cands = []
        for bb, txt in spans:
            if fr.y1 - 2 <= bb[1] <= fr.y1 + 16 and bb[0] <= fr.x0 + 40:
                m = re.search(r"(20\d{2})年(\d{1,2})月", txt)
                if m:
                    cands.append((bb[0], f"{int(m.group(1)):04d}-{int(m.group(2)):02d}"))
        cands.sort()
        return cands[0][1] if cands else default_ym

    def in_frame(d, fr):
        r = d["rect"]
        return r.x0 >= fr.x0 - 3 and r.x1 <= fr.x1 + 3 and r.y0 >= fr.y0 - 3 and r.y1 <= fr.y1 + 3

    def color_dist(c1, c2):
        return sum(abs(a - b) for a, b in zip(c1, c2))

    # 1) 瓦礫類 (4層積み上げ)
    rub_ymax = find_ymax(fr_rub, 700000)
    rub_start = find_start_ym(fr_rub, "2012-02")
    rub_yms = _ym_list(rub_start, end_ym)
    rub_layers = {}
    rub_targets = {
        "storage": (0.6, 0.0, 0.0),
        "soil_box": (1.0, 0.4, 0.0),
        "sheet": (0.0, 1.0, 0.0),
        "outdoor": (0.0, 0.0, 1.0),
    }
    for d in drs:
        if len(d["items"]) >= 80 and d.get("fill") and in_frame(d, fr_rub):
            fc = d["fill"]
            for k, tc in rub_targets.items():
                if color_dist(fc, tc) < 0.25:
                    rub_layers[k] = _sample_poly_top(d, fr_rub.x0, fr_rub.x1, len(rub_yms), fr_rub.y1, fr_rub.y0, rub_ymax)
    if "outdoor" not in rub_layers:
        return {}
    # 積み上げ上辺から各層単体値を算出
    c_sto = rub_layers.get("storage", [0] * len(rub_yms))
    c_sb = rub_layers.get("soil_box", c_sto)
    c_sh = rub_layers.get("sheet", c_sb)
    c_tot = rub_layers["outdoor"]
    rub_storage = c_sto
    rub_soil = [max(0, b - a) for a, b in zip(c_sto, c_sb)]
    rub_sheet = [max(0, b - a) for a, b in zip(c_sb, c_sh)]
    rub_outdoor = [max(0, b - a) for a, b in zip(c_sh, c_tot)]

    # 2) 伐採木 (2層積み上げ)
    tree_ymax = find_ymax(fr_tree, 200000)
    tree_start = find_start_ym(fr_tree, "2012-02")
    tree_yms = _ym_list(tree_start, end_ym)
    tree_layers = {}
    for d in drs:
        if len(d["items"]) >= 80 and d.get("fill") and in_frame(d, fr_tree):
            fc = d["fill"]
            if color_dist(fc, (0.52, 0.24, 0.05)) < 0.3:
                tree_layers["tank"] = _sample_poly_top(d, fr_tree.x0, fr_tree.x1, len(tree_yms), fr_tree.y1, fr_tree.y0, tree_ymax)
            elif color_dist(fc, (0.96, 0.69, 0.51)) < 0.3:
                tree_layers["total"] = _sample_poly_top(d, fr_tree.x0, fr_tree.x1, len(tree_yms), fr_tree.y1, fr_tree.y0, tree_ymax)
    t_tank = tree_layers.get("tank", [0] * len(tree_yms))
    t_tot = tree_layers.get("total", t_tank)
    t_out = [max(0, b - a) for a, b in zip(t_tank, t_tot)]

    # 3) 使用済保護衣等 (赤帯ポリゴン)
    suit_ymax = find_ymax(fr_suit, 80000)
    suit_start = find_start_ym(fr_suit, "2011-06")
    suit_yms = _ym_list(suit_start, end_ym)
    s_tot = [0] * len(suit_yms)
    for d in drs:
        if len(d["items"]) >= 80 and d.get("fill") and in_frame(d, fr_suit):
            if color_dist(d["fill"], (1.0, 0.0, 0.0)) < 0.25:
                s_tot = _sample_band_mid(d, fr_suit.x0, fr_suit.x1, len(suit_yms), fr_suit.y1, fr_suit.y0, suit_ymax)

    # ピンク容量マーカー (p4) から各最新保管容量を取得 + P1 厳密最新表（焼却灰含む）を抽出
    def find_cap_marker(fr, ymax):
        for d in drs:
            if d.get("fill") and color_dist(d["fill"], (1.0, 0.6, 1.0)) < 0.15:
                r = d["rect"]
                if abs(r.x0 - fr.x1) < 12 and fr.y0 - 6 <= r.y0 <= fr.y1 + 6:
                    cy = (r.y0 + r.y1) / 2.0
                    return int(round((fr.y1 - cy) / max(1e-6, fr.y1 - fr.y0) * ymax, -2))
        return None

    cap_rub = find_cap_marker(fr_rub, rub_ymax)
    cap_tree = find_cap_marker(fr_tree, tree_ymax)
    cap_suit = find_cap_marker(fr_suit, suit_ymax)

    # P1 から厳密な最新数値（ガレキ・伐採木・保護衣・放射性固体廃棄物/焼却灰等）を取得
    def parse_p1_pair(after_pat: str):
        m = re.search(after_pat, p1_txt, re.S)
        if not m:
            return None, None
        return int(m.group(1).replace(",", "")), int(m.group(2).replace(",", ""))

    p1_rub_cap, p1_rub_vol = parse_p1_pair(r"75,000\s*/\s*133,500\s*([\d,]+)\s*[mｍ]3\s*([\d,]+)\s*[mｍ]3")
    if not p1_rub_vol:
        # 汎用パターン: 600,000台容量 + 400,000台保管量
        m = re.search(r"\n([5-9]\d{2},\d{3})\n[mｍ]3\n([3-6]\d{2},\d{3})\n[mｍ]3", p1_txt)
        if m:
            p1_rub_cap, p1_rub_vol = int(m.group(1).replace(",", "")), int(m.group(2).replace(",", ""))
    m_tr = re.search(r"\n(1\d{2},\d{3})\n[mｍ]3\n(\d{2},\d{3})\n[mｍ]3\n-\n[mｍ]3", p1_txt)
    p1_tree_cap, p1_tree_vol = (int(m_tr.group(1).replace(",", "")), int(m_tr.group(2).replace(",", ""))) if m_tr else (None, None)
    m_su = re.search(r"屋外集積\n([\d,]+)\n[mｍ]3\n([\d,]+)\n[mｍ]3\n覆土式", p1_txt)
    p1_suit_cap, p1_suit_vol = (int(m_su.group(1).replace(",", "")), int(m_su.group(2).replace(",", ""))) if m_su else (None, None)
    m_ash = re.search(r"放射性固体廃棄物（焼却灰等）.*?貯蔵庫\n([\d,]+)\n[mｍ]3\n([\d,]+)", p1_txt, re.S)
    p1_ash_cap, p1_ash_vol = (int(m_ash.group(1).replace(",", "")), int(m_ash.group(2).replace(",", ""))) if m_ash else (None, None)

    cap_rub = p1_rub_cap or cap_rub
    cap_tree = p1_tree_cap or cap_tree
    cap_suit = p1_suit_cap or cap_suit
    if p1_rub_vol and c_tot:
        c_tot[-1] = p1_rub_vol
    if p1_tree_vol and t_tot:
        t_tot[-1] = p1_tree_vol
    if p1_suit_vol and s_tot:
        s_tot[-1] = p1_suit_vol

    latest = {
        "as_of": as_of,
        "rubble": {"vol_m3": c_tot[-1], "cap_m3": cap_rub, "occ_pct": round(c_tot[-1] / cap_rub * 100, 1) if cap_rub else None},
        "trees": {"vol_m3": t_tot[-1], "cap_m3": cap_tree, "occ_pct": round(t_tot[-1] / cap_tree * 100, 1) if cap_tree else None},
        "suits": {"vol_m3": s_tot[-1], "cap_m3": cap_suit, "occ_pct": round(s_tot[-1] / cap_suit * 100, 1) if cap_suit else None},
        "ash": {"vol_m3": p1_ash_vol, "cap_m3": p1_ash_cap, "occ_pct": round(p1_ash_vol / p1_ash_cap * 100, 1) if (p1_ash_vol and p1_ash_cap) else None},
    }

    # 共通の月次軸 (2011-06..end_ym) に揃えて出力
    all_yms = _ym_list(min(rub_start, tree_start, suit_start), end_ym)
    rm = {ym: i for i, ym in enumerate(rub_yms)}
    tm = {ym: i for i, ym in enumerate(tree_yms)}
    sm = {ym: i for i, ym in enumerate(suit_yms)}

    return {
        "source": f"東京電力「ガレキ・伐採木・水処理二次廃棄物の管理状況」PDF ({pdf_path.name}, p1/p4)",
        "as_of": as_of,
        "yms": all_yms,
        "rubble_total": [c_tot[rm[ym]] if ym in rm else None for ym in all_yms],
        "rubble_outdoor": [rub_outdoor[rm[ym]] if ym in rm else None for ym in all_yms],
        "rubble_sheet": [rub_sheet[rm[ym]] if ym in rm else None for ym in all_yms],
        "rubble_soil": [rub_soil[rm[ym]] if ym in rm else None for ym in all_yms],
        "rubble_storage": [rub_storage[rm[ym]] if ym in rm else None for ym in all_yms],
        "trees_total": [t_tot[tm[ym]] if ym in tm else None for ym in all_yms],
        "trees_outdoor": [t_out[tm[ym]] if ym in tm else None for ym in all_yms],
        "trees_tank": [t_tank[tm[ym]] if ym in tm else None for ym in all_yms],
        "suits_total": [s_tot[sm[ym]] if ym in sm else None for ym in all_yms],
        "latest": latest,
    }


def fetch_solid_waste(s: requests.Session, offline: bool = False) -> dict:
    """東電 ロードマップ進捗「ガレキ・伐採木・水処理二次廃棄物の管理状況」最新PDFから固体廃棄物15年推移を自動取得"""
    print("  [5/5] 固体廃棄物（ガレキ・伐採木・使用済保護衣・焼却灰等）推移を取得中...")
    pdf_path = None
    if not offline:
        today = dt.date.today()
        found = []
        for yr in (today.year, today.year - 1):
            u = f"{BASE}/decommission/information/committee/roadmap_progress/{yr}-j.html"
            raw = fetch_bytes(s, u, dest=None, force=True, offline=False, timeout=20)
            if not raw:
                continue
            soup = BeautifulSoup(raw, "html.parser")
            for a in soup.find_all("a", href=True):
                txt = a.get_text(" ", strip=True)
                href = a["href"]
                if ("ガレキ" in txt or "瓦礫" in txt) and "管理状況" in txt and href.endswith(".pdf"):
                    m = re.search(r"d(\d{6})_", href)
                    key = m.group(1) if m else "000000"
                    full_u = href if href.startswith("http") else (BASE + (href if href.startswith("/") else "/" + href))
                    found.append((key, full_u))
            if found:
                break
        if found:
            found.sort(reverse=True)
            latest_u = found[0][1]
            fname = latest_u.rsplit("/", 1)[-1]
            dest = EXT_DIR / fname
            if fetch_bytes(s, latest_u, dest=dest, force=False, offline=False, timeout=40):
                pdf_path = dest

    if pdf_path is None:
        cands = sorted(EXT_DIR.glob("d*_*-j.pdf"), reverse=True)
        for c in cands:
            try:
                if "ガレキ" in pymupdf.open(c)[0].get_text() or "瓦礫" in pymupdf.open(c)[0].get_text():
                    pdf_path = c
                    break
            except Exception:
                continue

    if not pdf_path or not pdf_path.exists():
        print("    固体廃棄物管理状況PDFが見つかりません")
        return {}

    parsed = _parse_solid_waste_pdf(pdf_path)
    if parsed:
        lt = parsed["latest"]
        print(
            f"    固体廃棄物完了 ({parsed['as_of']}, {len(parsed['yms'])}ヶ月): "
            f"ガレキ={lt['rubble']['vol_m3']:,}m3({lt['rubble']['occ_pct']}%) / "
            f"伐採木={lt['trees']['vol_m3']:,}m3({lt['trees']['occ_pct']}%) / "
            f"保護衣={lt['suits']['vol_m3']:,}m3({lt['suits']['occ_pct']}%) / "
            f"焼却灰等={lt['ash']['vol_m3']:,}m3({lt['ash']['occ_pct']}%)"
        )
    return parsed


ALPS_NUC_LIMITS = {
    "C-14": 2000, "Tc-99": 1000, "I-129": 9, "Sr-90": 30, "Y-90": 300,
    "Co-60": 200, "Cs-137": 90, "Sb-125": 800, "Te-125m": 900,
    "Cs-134": 60, "Mn-54": 1000, "Fe-55": 2000, "Ni-63": 6000,
    "Se-79": 200, "Ru-106": 100, "Cd-113m": 40, "Pm-147": 3000,
    "Sm-151": 8000, "Eu-154": 400, "Eu-155": 3000, "Pu-241": 200,
}


def _parse_mc_pdf(pdf_path: Path) -> tuple[float | None, dict[str, tuple[float | None, float | None]]]:
    """東電 ALPS処理水 測定・確認用タンク水 排水前分析結果PDF (p1) から告示濃度比総和と29核種濃度を抽出"""
    doc = pymupdf.open(pdf_path)
    txt = unicodedata.normalize("NFKC", doc[0].get_text())
    m_rs = re.search(r"告示濃度比総和\s*\n?\s*([\d.]+)", txt) or re.search(r"([\d.]+)\s*\(1未満を確認\)", txt)
    ratio_sum = float(m_rs.group(1)) if m_rs else None

    lines = [l.strip() for l in txt.splitlines() if l.strip()]
    nucs: dict[str, tuple[float | None, float | None]] = {}
    i = 0
    while i < len(lines) - 4:
        if re.fullmatch(r"\d{1,2}", lines[i]) and re.fullmatch(r"[A-Z][a-z]?-\d+[a-z]?", lines[i + 1]):
            if lines[i + 3] == "全α":
                i += 4
                continue
            nuc = lines[i + 1]
            v_str = lines[i + 2]
            if v_str == "ND":
                val = None
            else:
                try:
                    val = float(v_str)
                except ValueError:
                    val = None
            try:
                dl_v = float(lines[i + 4])
            except Exception:
                dl_v = None
            nucs[nuc] = (val, dl_v)
            i += 5
        else:
            i += 1
    return ratio_sum, nucs


def fetch_alps_nuclides(s: requests.Session, offline: bool = False) -> dict:
    """ALPS処理水 海洋放出 各回の排水前分析PDFからトリチウム以外の全検出核種（濃度・放出量・累計）を取得"""
    print("  [6/6] ALPS処理水 放出回次別 トリチウム以外核種（C-14 / Tc-99 / I-129 / Sr-90 等）を取得中...")
    mc_dir = EXT_DIR / "alps_mc"
    mc_dir.mkdir(parents=True, exist_ok=True)
    meta_cache_p = mc_dir / "batches_meta.json"

    # accident_base.json の discharge テーブル（[idx, yr, period, tbq, max3km, vol_m3]）を基準放出量として参照
    dis_vols: dict[int, float] = {}
    dis_pers: dict[int, str] = {}
    for cand in (CACHE_DIR / "accident_cloud_state.json", TOOL_DIR / "data" / "accident_base.json"):
        if cand.exists():
            try:
                d_rows = json.loads(cand.read_text(encoding="utf-8")).get("discharge") or []
                for dr in d_rows:
                    if isinstance(dr[0], int):
                        dis_vols[dr[0]] = float(dr[5] or 0)
                        dis_pers[dr[0]] = str(dr[2] or "")
                if dis_vols:
                    break
            except Exception:
                pass

    meta_rows = []
    if not offline:
        u = f"{BASE}/decommission/progress/watertreatment/performance_of_discharges/index-j.html"
        raw = fetch_bytes(s, u, dest=None, force=True, offline=False, timeout=25)
        if raw:
            soup = BeautifulSoup(raw, "html.parser")
            for tr in soup.find_all("tr"):
                a = tr.find("a", href=re.compile(r"measurement_confirmation|analysis", re.I))
                if not a or not a["href"].endswith(".pdf"):
                    continue
                tds = [re.sub(r"\s+", " ", td.get_text()).strip() for td in tr.find_all(["th", "td"])]
                joined = " ".join(tds)
                m_per = re.search(
                    r"(20\d{2})年(\d{1,2})月(\d{1,2})日\s*[～~]\s*(20\d{2})年(\d{1,2})月(\d{1,2})日", joined
                )
                start_iso = f"{int(m_per.group(1)):04d}-{int(m_per.group(2)):02d}-{int(m_per.group(3)):02d}" if m_per else ""
                end_iso = f"{int(m_per.group(4)):04d}-{int(m_per.group(5)):02d}-{int(m_per.group(6)):02d}" if m_per else ""
                m_vol = re.search(r"([\d,]+)\s*(?:m3|m³|立方メートル)", joined)
                vol_m3 = float(m_vol.group(1).replace(",", "")) if m_vol else 0.0
                m_rs = re.search(r"告示濃度比総和\s*([\d.]+)", joined)
                rs_html = float(m_rs.group(1)) if m_rs else None
                href = a["href"]
                full_u = href if href.startswith("http") else (BASE + (href if href.startswith("/") else "/" + href))
                meta_rows.append({
                    "start": start_iso,
                    "end": end_iso,
                    "period": f"{start_iso}〜{end_iso}" if start_iso else "",
                    "vol_m3": vol_m3,
                    "ratio_sum": rs_html,
                    "url": full_u,
                    "fname": full_u.rsplit("/", 1)[-1],
                })
            if meta_rows:
                meta_rows.sort(key=lambda x: x["start"] or x["fname"])
                for idx, mr in enumerate(meta_rows, 1):
                    mr["batch"] = idx
                    if not mr["vol_m3"] and idx in dis_vols:
                        mr["vol_m3"] = dis_vols[idx]
                meta_cache_p.write_text(json.dumps(meta_rows, ensure_ascii=False, indent=1), encoding="utf-8")

                # 未取得PDFのみ並列ダウンロード
                def _dl_one(mr):
                    dest = mc_dir / mr["fname"]
                    if not dest.exists():
                        ls = make_session()
                        fetch_bytes(ls, mr["url"], dest=dest, force=False, offline=False, timeout=30)

                with ThreadPoolExecutor(max_workers=6) as ex:
                    list(ex.map(_dl_one, meta_rows))

    if not meta_rows and meta_cache_p.exists():
        try:
            meta_rows = json.loads(meta_cache_p.read_text(encoding="utf-8"))
        except Exception:
            meta_rows = []

    if not meta_rows:
        # キャッシュPDF直接列挙フォールバック
        pdfs = sorted(mc_dir.glob("measurement_confirmation_*.pdf"))
        for idx, p in enumerate(pdfs, 1):
            meta_rows.append({
                "batch": idx,
                "start": "",
                "end": "",
                "period": dis_pers.get(idx, f"第{idx}回"),
                "vol_m3": dis_vols.get(idx, 0.0),
                "ratio_sum": None,
                "url": "",
                "fname": p.name,
            })

    if not meta_rows:
        print("    ALPS核種分析PDFが見つかりません")
        return {}

    parsed_batches = []
    det_cnt: dict[str, int] = defaultdict(int)
    cum_bq: dict[str, float] = defaultdict(float)
    max_bql: dict[str, float] = {}
    last_bql: dict[str, float | None] = {}

    for mr in meta_rows:
        idx = mr["batch"]
        vol = mr.get("vol_m3") or dis_vols.get(idx, 0.0)
        p = mc_dir / mr["fname"]
        if not p.exists():
            continue
        rs_pdf, nucs = _parse_mc_pdf(p)
        rs = rs_pdf if rs_pdf is not None else mr.get("ratio_sum")
        conc_map = {}
        dl_map = {}
        bq_map = {}
        for nuc, (val, dlv) in nucs.items():
            if val is not None:
                conc_map[nuc] = val
                det_cnt[nuc] += 1
                bq = round(val * vol * 1000.0, 1)
                bq_map[nuc] = bq
                cum_bq[nuc] += bq
                if nuc not in max_bql or val > max_bql[nuc]:
                    max_bql[nuc] = val
                last_bql[nuc] = val
            else:
                if dlv is not None:
                    dl_map[nuc] = dlv
                if nuc not in last_bql:
                    last_bql[nuc] = None
        parsed_batches.append({
            "batch": idx,
            "period": mr.get("period") or dis_pers.get(idx, f"第{idx}回"),
            "start": mr.get("start", ""),
            "end": mr.get("end", ""),
            "vol_m3": round(vol, 0),
            "ratio_sum": rs,
            "conc": conc_map,
            "dl": dl_map,
            "bq": bq_map,
            "pdf_url": mr.get("url", ""),
        })

    if not parsed_batches:
        return {}

    detected_nuclides = sorted(det_cnt.keys(), key=lambda k: -cum_bq[k])
    # 検出された核種のみに dl_map を絞ってJSON軽量化
    det_set = set(detected_nuclides)
    for b in parsed_batches:
        b["dl"] = {k: v for k, v in b["dl"].items() if k in det_set}

    totals = []
    for nuc in detected_nuclides:
        # 最新回の濃度
        lv = parsed_batches[-1]["conc"].get(nuc)
        totals.append({
            "nuc": nuc,
            "det_cnt": det_cnt[nuc],
            "total_bq": round(cum_bq[nuc], 0),
            "total_oku_bq": round(cum_bq[nuc] / 1e8, 3),
            "max_bql": max_bql.get(nuc),
            "last_bql": lv,
            "limit_bql": ALPS_NUC_LIMITS.get(nuc),
        })

    as_of = parsed_batches[-1].get("end") or parsed_batches[-1].get("period", "")
    print(
        f"    ALPS非H-3核種完了 ({len(parsed_batches)}回, 検出{len(detected_nuclides)}核種): "
        + " / ".join(f"{t['nuc']}={t['total_oku_bq']:.2f}億Bq" for t in totals[:4])
    )
    return {
        "source": "東京電力 処理水ポータル「ALPS処理水 放出実績」＋ 各回 排水前分析結果PDF (29核種)",
        "as_of": as_of,
        "batch_count": len(parsed_batches),
        "detected_nuclides": detected_nuclides,
        "totals": totals,
        "batches": parsed_batches,
    }


def main():
    ap = argparse.ArgumentParser(description="福島第一 拡張データ（RO H-3 / ALPS比率 / PCV・注水量 / MP線量率）取得")
    ap.add_argument("--offline", action="store_true", help="キャッシュのみで実行")
    args = ap.parse_args()

    EXT_DIR.mkdir(parents=True, exist_ok=True)
    s = make_session()

    # 既存キャッシュまたは data/ ベースラインをロードし、ネットワーク遮断(Akamai 403等)時に空データで上書きしない
    prev = {}
    for cand in (OUT_JSON, TOOL_DIR / "data" / "parsed_plant_ext.json"):
        if cand.exists():
            try:
                prev = json.loads(cand.read_text(encoding="utf-8"))
                if prev:
                    break
            except Exception:
                pass

    blocked, new = [], []
    parts = (("RO入口H-3", fetch_ro_h3), ("ALPS比率", fetch_alps_ratio), ("温度・注水量", fetch_plant_params),
             ("敷地境界線量", fetch_mp_dose), ("固体廃棄物", fetch_solid_waste), ("ALPS核種", fetch_alps_nuclides))
    for label, fetch in parts:
        n = len(NET)
        new.append(fetch(s, offline=args.offline))
        if False in NET[n:] and True not in NET[n:]:
            blocked.append(label)
    ro_new, al_new, pp_new, mp_new, sw_new, an_new = new

    ro_fin = ro_new if len(ro_new.get("dates") or []) >= max(10, len(prev.get("ro_h3", {}).get("dates") or []) // 2) else prev.get("ro_h3", ro_new)
    al_fin = al_new if (al_new.get("bands") and len(al_new["bands"]) >= 5) else prev.get("alps_ratio", al_new)
    pp_fin = fill_plant_params(pp_new, prev.get("plant_params", {}))
    mp_fin = mp_new if len(mp_new.get("dates") or []) >= max(50, len(prev.get("mp_dose", {}).get("dates") or []) // 2) else prev.get("mp_dose", mp_new)
    sw_fin = sw_new if len(sw_new.get("yms") or []) >= max(50, len(prev.get("solid_waste", {}).get("yms") or []) // 2) else prev.get("solid_waste", sw_new)
    an_fin = an_new if len(an_new.get("batches") or []) >= max(10, len(prev.get("alps_nuclides", {}).get("batches") or []) // 2) else prev.get("alps_nuclides", an_new)

    payload = {
        "updated_at": dt.datetime.now().isoformat(timespec="seconds"),
        "ro_h3": ro_fin,
        "alps_ratio": al_fin,
        "plant_params": pp_fin,
        "mp_dose": mp_fin,
        "solid_waste": sw_fin,
        "alps_nuclides": an_fin,
    }
    if NET and not any(NET) and prev:
        payload = prev   # 何も取れていないので、更新日時も含めて前回のまま
    OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    print(f"完了: {OUT_JSON} ({OUT_JSON.stat().st_size / 1024:.0f} KB)")
    if blocked:
        print(f"⚠ 東電サイトから取得できず、前回の値を使いました: {'、'.join(blocked)}")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
