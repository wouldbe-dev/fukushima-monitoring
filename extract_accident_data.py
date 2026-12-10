# -*- coding: utf-8 -*-
"""
統合HTMLダッシュボード用 データ抽出・正規化モジュール

以下3系統のデータを統合し、単一JSONペイロードにまとめる：
  1. 福一事故各種データ集（汚染水・処理水放出量・バイパス・サブドレン・地下水ドレン移送量・
     浪江降水量・大気放出状況2・作業員・被ばく線量・不適合・トラブル）
  2. 海側サンプリングポイント（cache/parsed_seaside.json：港湾内15・20km海域21・排水路7・護岸観測孔27）
     ＋公式位置図準拠のマップ座標（構内/港湾拡大図 & 20km広域海域図）
  3. 魚介類・海藻類データ（20231102_福島港湾魚類.xlsx 統合シート + cache/parsed_fish.json）
     ※ 魚介類・海藻類データも対応するマップ地点に紐付けて海側マップから直接推移を見られるようにする
"""
import datetime as dt
import json
import re
import unicodedata
from collections import defaultdict
from pathlib import Path

import openpyxl

TOOL_DIR = Path(__file__).resolve().parent
CACHE_DIR = TOOL_DIR / "cache"
DATA_DIR = TOOL_DIR / "data"


def nfkc(s) -> str:
    return unicodedata.normalize("NFKC", str(s or "")).strip()


def _iso(v) -> str | None:
    if isinstance(v, dt.datetime):
        return v.date().isoformat()
    if isinstance(v, dt.date):
        return v.isoformat()
    if isinstance(v, str):
        m = re.search(r"(\d{4})\s*[年/\-]\s*(\d{1,2})\s*[月/\-]\s*(\d{1,2})", nfkc(v))
        if m:
            try:
                return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
            except ValueError:
                return None
    return None


def _num(v, ndigits=2):
    if isinstance(v, (int, float)):
        return round(float(v), ndigits)
    return None


def _categorize_trouble(title: str) -> str:
    t = nfkc(title)
    if any(k in t for k in ("地震", "津波", "震度")):
        return "地震・津波"
    if any(k in t for k in ("火災報知", "自動火災", "煙感知", "非火災")):
        return "火災報知器"
    if any(k in t for k in ("傷病", "救急", "熱中症", "体調不良", "けが", "転倒", "負傷")):
        return "傷病・安全"
    if any(k in t for k in ("漏えい", "漏水", "停止", "警報", "異常", "破損", "故障", "電源", "汚染")):
        return "設備・漏えい等"
    return "その他"


def find_accident_workbook(explicit: str = "") -> Path | None:
    if explicit:
        p = Path(explicit)
        if p.exists():
            return p
    cfg_p = TOOL_DIR / "config.json"
    if cfg_p.exists():
        cfg = json.loads(cfg_p.read_text(encoding="utf-8"))
        wb = Path(cfg.get("workbook", ""))
        try:
            if wb.exists():
                return wb
        except OSError:
            pass
    # フォールバック：backup内の最新「福一事故各種データ集」バックアップを使用
    bks = sorted((TOOL_DIR / "backup").glob("福一事故各種データ集*.xlsx"))
    return bks[-1] if bks else None


def extract_accident_workbook(wb_path: Path | None) -> dict:
    out = {
        "source_workbook": wb_path.name if wb_path else "",
        "water": [],        # [date, alps, sr, bldg_total, tank_total, all_total, cap_alps, u1, u2, u3, u4]
        "water_detail": [], # [date, ro_fresh, conc_waste, conc_brine, pmb, hti, cap_ro, cap_conc, cap_sr, inj_day, alps_wk, lv2, lv3, lv_pmb, lv_hti]
        "sec_waste": [],    # [date, sludge_m3, kurion, sarry, alps_hic, alps_col, alps_ves, mobile, filt, ves_tot]
        "discharge": [],    # [idx, year, period, tritium_tbq, max3km, vol_m3]
        "bypass_m": [],     # [ym, vol_m3, cum_m3, h3_gbq, count]
        "subdrain_m": [],   # [ym, vol_m3, cum_m3, h3_gbq, count]
        "gwd": [],          # [start, end, total_tr, bldg_in, tr_val, sum_in_tr, rain_mm, src]
        "rain_m": [],       # [ym, mm]
        "air": [],          # [ym, u1, u2, u3, u4, total_oku]
        "workers": [],      # [ym, avg_workers]
        "exposure": [],     # [fy, tep_n, con_n, tep_avg, con_avg, tep_max, con_max, note]
        "futeki": [],       # [label, total, g1, g2, g3, g_ex, caq_h, caq_m, caq_l, non_caq]
        "trouble": [],      # [date, title, category, src]
    }
    wb = None
    if wb_path and wb_path.exists():
        try:
            wb = openpyxl.load_workbook(wb_path, data_only=True)
        except OSError:
            wb = None
    if wb is None:
        state_p = CACHE_DIR / "accident_cloud_state.json"
        base_p = DATA_DIR / "accident_base.json"
        if state_p.exists() and (not base_p.exists() or state_p.stat().st_mtime >= base_p.stat().st_mtime):
            return json.loads(state_p.read_text(encoding="utf-8"))
        if base_p.exists():
            return json.loads(base_p.read_text(encoding="utf-8"))
        return out
    if wb is not None:

        # 1. 汚染水（Excel側に訂正版PDF誤読による 0 がある場合は parsed_water.json の補正値で自動補完）
        pw_by_date = {}
        pw_p = CACHE_DIR / "parsed_water.json"
        if pw_p.exists():
            for lst in json.loads(pw_p.read_text(encoding="utf-8")).values():
                if not lst:
                    continue
                for rec in lst:
                    dd = rec.get("date")
                    ds = dd.get("__d") if isinstance(dd, dict) else (str(dd) if dd else "")
                    if ds and rec.get("処理水"):
                        pw_by_date[ds] = rec

        if "汚染水" in wb.sheetnames:
            ws = wb["汚染水"]
            for r in range(6, ws.max_row + 1):
                d = _iso(ws.cell(r, 2).value)
                if not d:
                    continue
                alps = _num(ws[f"G{r}"].value, 0)
                sr = _num(ws[f"H{r}"].value, 0)
                bldg = _num(ws[f"AE{r}"].value, 0)
                tank = _num(ws[f"AG{r}"].value, 0)
                tot = _num(ws[f"AJ{r}"].value, 0)
                cap_alps = _num(ws[f"M{r}"].value, 0)
                u1, u2, u3, u4, pmb, hti = (_num(ws[f"{c}{r}"].value, 0) for c in ("Y", "Z", "AA", "AB", "AC", "AD"))
                # 2015年以降にALPS処理水=0 や建屋滞留水列に欠落(None)がある場合、補正済みキャッシュから自動補完
                if d >= "2015-01-01" and d in pw_by_date:
                    rec = pw_by_date[d]
                    recalc = False
                    if alps == 0:
                        alps = float(rec.get("処理水") or 0)
                        sr = float(rec.get("Sr") or 0)
                        cap_alps = float(rec.get("cap処理水") or 0)
                        tank = float(sum(
                            (rec.get(k) or 0) for k in ("濃縮塩水", "淡水", "濃縮廃液", "処理水", "Sr", "残水", "廃液供給T", "SPTB")
                        ))
                        recalc = True
                    bvals = [u1, u2, u3, u4, pmb, hti]
                    bkeys = ("1号機", "2号機", "3号機", "4号機", "プロセス主建屋", "高温焼却炉建屋")
                    if any(v is None for v in bvals) and all(rec.get(k) is not None for k in bkeys):
                        u1, u2, u3, u4, pmb, hti = (float(rec[k]) for k in bkeys)
                        bldg = u1 + u2 + u3 + u4 + pmb + hti
                        recalc = True
                    if recalc and tank is not None:
                        tot = (tank + bldg) if bldg is not None else tank
                if any(x is not None for x in (alps, tank, tot, bldg)):
                    out["water"].append([d, alps, sr, bldg, tank, tot, cap_alps, u1, u2, u3, u4])

                # 1b. 週次たまり水 詳細内訳・建屋水位・水処理稼働量
                ro_f = _num(ws[f"E{r}"].value, 0)
                conc_w = _num(ws[f"F{r}"].value, 0)
                conc_b = _num(ws[f"C{r}"].value, 0)
                cap_ro = _num(ws[f"K{r}"].value, 0)
                cap_conc = _num(ws[f"L{r}"].value, 0)
                cap_sr = _num(ws[f"N{r}"].value, 0)
                inj_day = _num(ws[f"BF{r}"].value, 1)
                alps_wk = _num(ws[f"BQ{r}"].value, 0)
                lv2, lv3, lv_pmb, lv_hti = (_num(ws[f"{c}{r}"].value, 0) for c in ("AW", "AX", "AZ", "BA"))
                # 既知の訂正PDF破損行(2024-07-11等)や数式異常スパイクを除外
                if cap_ro is not None and cap_ro < 1000:
                    cap_ro = None
                if cap_sr is not None and cap_sr < 1000:
                    cap_sr = None
                if inj_day is not None and (inj_day <= 0 or inj_day > 2000):
                    inj_day = None
                if alps_wk is not None and abs(alps_wk) > 30000:
                    alps_wk = None
                if any(x is not None for x in (ro_f, conc_w, conc_b, pmb, hti, inj_day, alps_wk, lv2, lv_pmb)):
                    out["water_detail"].append([
                        d, ro_f, conc_w, conc_b, pmb, hti, cap_ro, cap_conc, cap_sr,
                        inj_day, alps_wk, lv2, lv3, lv_pmb, lv_hti,
                    ])

                # 1c. 水処理二次廃棄物（AREVA廃スラッジ m3・使用済ベッセル/HIC等 本・体）
                sludge = _num(ws[f"CF{r}"].value, 0)
                v_kur = _num(ws[f"CH{r}"].value, 0)
                v_sar = _num(ws[f"CI{r}"].value, 0)
                v_hic = _num(ws[f"CJ{r}"].value, 0)
                v_col = _num(ws[f"CK{r}"].value, 0)
                v_ves = _num(ws[f"CL{r}"].value, 0)
                v_mob = _num(ws[f"CM{r}"].value, 0)
                v_flt = _num(ws[f"CN{r}"].value, 0)
                v_tot = _num(ws[f"CO{r}"].value, 0)
                if any(x is not None for x in (sludge, v_kur, v_sar, v_hic, v_tot)):
                    out["sec_waste"].append([
                        d, sludge, v_kur, v_sar, v_hic, v_col, v_ves, v_mob, v_flt, v_tot,
                    ])

            # 累計本数系列の単発0落ち誤記(例: 2019-11-07 キュリオン=0)を前後比較で安全に除外
            sw_rows = out["sec_waste"]
            for ci in (1, 2, 3, 4, 6, 9):
                for i in range(1, len(sw_rows) - 1):
                    cur_v, prev_v, next_v = sw_rows[i][ci], sw_rows[i - 1][ci], sw_rows[i + 1][ci]
                    if cur_v == 0 and (prev_v or 0) > 50 and (next_v or 0) > 50:
                        sw_rows[i][ci] = None

        # 2. 処理水放出量
        if "処理水放出量" in wb.sheetnames:
            ws = wb["処理水放出量"]
            yr_ctx = None
            idx = 0
            for r in range(20, ws.max_row + 1):
                if isinstance(ws.cell(r, 4).value, (int, float)):
                    yr_ctx = int(ws.cell(r, 4).value)
                per = ws.cell(r, 5).value
                if not per or not yr_ctx:
                    continue
                idx += 1
                tr = _num(ws.cell(r, 6).value, 2)
                m3k = ws.cell(r, 7).value
                m3k_v = _num(m3k, 2) if isinstance(m3k, (int, float)) else (nfkc(m3k) if m3k is not None else "")
                vol = _num(ws.cell(r, 8).value, 0)
                out["discharge"].append([idx, yr_ctx, nfkc(per), tr, m3k_v, vol])

        # 3. 地下水バイパス & サブドレン（月別集計）
        for sname, key in (("地下水バイパス", "bypass_m"), ("サブドレン・地下水ドレン", "subdrain_m")):
            if sname not in wb.sheetnames:
                continue
            ws = wb[sname]
            by_ym = defaultdict(lambda: [0.0, 0.0, 0.0, 0])  # vol, max_cum, h3_gbq, cnt
            for r in range(6, ws.max_row + 1):
                d = _iso(ws.cell(r, 2).value)
                if not d:
                    continue
                ym = d[:7]
                vol = _num(ws.cell(r, 3).value, 1) or 0.0
                cum = _num(ws.cell(r, 4).value, 0) or 0.0
                h3_g = _num(ws.cell(r, 25).value, 4) or 0.0  # Y列: トリチウム排出量(GBq)
                agg = by_ym[ym]
                agg[0] += vol
                agg[1] = max(agg[1], cum)
                agg[2] += h3_g
                agg[3] += 1
            for ym in sorted(by_ym):
                a = by_ym[ym]
                out[key].append([ym, round(a[0], 1), round(a[1], 0), round(a[2], 3), a[3]])

        # 4. 浪江降水量（月別集計）
        if "浪江降水量" in wb.sheetnames:
            ws = wb["浪江降水量"]
            by_ym = defaultdict(float)
            for r in range(4, ws.max_row + 1):
                d = _iso(ws.cell(r, 2).value)
                mm = _num(ws.cell(r, 3).value, 1)
                if d and mm is not None:
                    by_ym[d[:7]] += mm
            out["rain_m"] = [[ym, round(by_ym[ym], 1)] for ym in sorted(by_ym)]

        # 5. 放出状況２（1〜4号機追加的放出量 Bq/時 — I〜L列の厳密値、無ければE〜H列×1e8）
        if "放出状況２" in wb.sheetnames:
            ws = wb["放出状況２"]
            yr = 2011
            for r in range(14, ws.max_row + 1):
                a, b = ws.cell(r, 1).value, ws.cell(r, 2).value
                if isinstance(a, (int, float)) and 2010 <= a <= 2100:
                    yr = int(a)
                m = re.match(r"^(\d{1,2})月$", nfkc(b))
                if m and yr:
                    vals_bq = []
                    for ci, ce in ((9, 5), (10, 6), (11, 7), (12, 8)):
                        vi = ws.cell(r, ci).value
                        ve = ws.cell(r, ce).value
                        if isinstance(vi, (int, float)) and (vi > 0 or isinstance(ve, (int, float))):
                            vals_bq.append(round(float(vi), 1))
                        elif isinstance(ve, (int, float)):
                            vals_bq.append(round(float(ve) * 1e8, 1))
                        else:
                            vals_bq.append(None)
                    if any(x is not None and x > 0 for x in vals_bq):
                        vm = ws.cell(r, 13).value
                        tot_bq = round(float(vm), 1) if isinstance(vm, (int, float)) and vm > 0 else round(sum(x or 0.0 for x in vals_bq), 1)
                        out["air"].append([f"{yr}-{int(m.group(1)):02d}", vals_bq[0], vals_bq[1], vals_bq[2], vals_bq[3], tot_bq])

        # 6. 作業員
        if "作業員" in wb.sheetnames:
            ws = wb["作業員"]
            yr = None
            mo = 0
            for r in range(3, ws.max_row + 1):
                a = ws.cell(r, 1).value
                if isinstance(a, (int, float)) and 2011 <= a <= 2100:
                    yr = int(a)
                    mo = 1 if yr > 2012 else 7  # 2012年は7月開始（B3=7）
                    b_v = ws.cell(r, 2).value
                    if isinstance(b_v, (int, float)):
                        mo = int(b_v)
                else:
                    mo += 1
                    if mo > 12:
                        yr = (yr + 1) if yr else None
                        mo = 1
                c_v = _num(ws.cell(r, 3).value, 0)
                if yr and c_v is not None:
                    out["workers"].append([f"{yr}-{mo:02d}", c_v])

        # 7. 被ばく線量
        if "被ばく線量" in wb.sheetnames:
            ws = wb["被ばく線量"]
            for r in range(3, ws.max_row + 1):
                fy = ws.cell(r, 2).value
                if not isinstance(fy, (int, float)):
                    continue
                out["exposure"].append([
                    int(fy),
                    _num(ws.cell(r, 3).value, 0), _num(ws.cell(r, 4).value, 0),
                    _num(ws.cell(r, 7).value, 2), _num(ws.cell(r, 8).value, 2),
                    _num(ws.cell(r, 11).value, 2), _num(ws.cell(r, 12).value, 2),
                    nfkc(ws.cell(r, 13).value),
                ])

        # 8. 不適合状況
        if "不適合状況" in wb.sheetnames:
            ws = wb["不適合状況"]
            fy = None
            for r in range(3, 46):
                a, b = nfkc(ws.cell(r, 1).value), nfkc(ws.cell(r, 2).value)
                ma = re.match(r"(\d{4})年度", a)
                if ma:
                    fy = int(ma.group(1))
                mb = re.match(r"(\d)Q", b)
                if fy and mb:
                    g1, g2, g3, gex = (_num(ws.cell(r, c).value, 0) for c in (4, 5, 6, 7))
                    ch, cm, cl, cnon = (_num(ws.cell(r, c).value, 0) for c in (10, 11, 12, 13))
                    tot = _num(ws.cell(r, 8).value, 0)
                    if tot is None:
                        c_s = nfkc(ws.cell(r, 3).value)
                        mc = re.search(r"(\d+)", c_s)
                        tot = int(mc.group(1)) if mc else None
                    if tot is not None:
                        out["futeki"].append([f"{fy} {mb.group(1)}Q", tot, g1 or 0, g2 or 0, g3 or 0, gex or 0, ch or 0, cm or 0, cl or 0, cnon or 0])

        # 9. トラブル（D列のメール本文・続報・内容詳細も保持）
        if "トラブル" in wb.sheetnames:
            ws = wb["トラブル"]
            for r in range(4, ws.max_row + 1):
                d = _iso(ws.cell(r, 2).value)
                title = nfkc(ws.cell(r, 3).value)
                if not d or not title:
                    continue
                raw_body = ws.cell(r, 4).value
                body = unicodedata.normalize("NFKC", str(raw_body)).strip() if raw_body is not None else ""
                src = nfkc(ws.cell(r, 5).value)
                out["trouble"].append([d, title, _categorize_trouble(title), src, body])

    # 10. 地下水ドレン移送量（キャッシュ parsed_gwd.json + parsed_gwd_month.json から確実に全期間取得）
    gwd_rows = {}
    gwd_m_p = CACHE_DIR / "parsed_gwd_month.json"
    if gwd_m_p.exists():
        raw_m = json.loads(gwd_m_p.read_text(encoding="utf-8"))
        for g in raw_m.values():
            if not g:
                continue
            v, less, y1, m1, d1, y2, m2, d2 = g
            y2 = int(y2) if y2 else int(y1)
            end = dt.date(y2, int(m2), int(d2))
            st = dt.date(int(y1), int(m1), int(d1))
            if st > end or (end - st).days > 60:
                st = dt.date(end.year if int(m1) <= end.month else end.year - 1, int(m1), int(d1))
            if st < dt.date(2018, 8, 1):
                val = float(v) if not less else float(v)
                gwd_rows[st.isoformat()] = [st.isoformat(), end.isoformat(), val, None, None, None, None, "月例平均"]

    gwd_p = CACHE_DIR / "parsed_gwd.json"
    if gwd_p.exists():
        raw_w = json.loads(gwd_p.read_text(encoding="utf-8"))
        for w in raw_w.values():
            if not w or not isinstance(w, dict) or not w.get("start"):
                continue
            st = w["start"]["__d"] if isinstance(w["start"], dict) else str(w["start"])
            en = w["end"]["__d"] if isinstance(w["end"], dict) else str(w["end"])
            vals = w.get("vals") or []
            tot_tr = vals[8] if len(vals) >= 9 else w.get("tr")
            gwd_rows[st] = [st, en, tot_tr, w.get("in"), w.get("tr"), w.get("sum"), w.get("rain"), "週報"]

    out["gwd"] = [gwd_rows[k] for k in sorted(gwd_rows)]
    return out


# ---------------------------------------------------------------- マップ座標定義（東電公式位置図・地理院地図 実図準拠）
# 0) 港湾・防波堤先端・遮水壁前図 (d261126_34-j.pdf p2 / METI 3-6-2.pdf 切り抜き 900x623; 上=沖合・左=北・右=南)
# ※護岸地下水観測孔(39孔)は密集を避けるため専用拡大図 WELLS_COORDS (2tb-east_map_form-j.pdf) へ分離配置
PORT_COORDS = {
    # 港湾外（防波堤先端・沖合）
    "port_mouth_ne":    (206, 20),
    "port_mouth_e":     (494, 20),
    "port_mouth_se":    (814, 20),
    "port_mouth":       (519, 152),
    "port_north_bw":    (208, 190),
    "port_south_bw":    (814, 197),
    "T-1":              (216, 380),
    "T-2":              (824, 385),
    # 港湾内
    "port_in_east":     (518, 226),
    "port_in_south":    (560, 226),
    "port_in_west":     (441, 305),
    "port_center":      (471, 305),
    "port_in_north":    (403, 345),
    "port_shikiritei":  (342, 323),
    "port_6_in":        (274, 358),
    "port_5_in":        (322, 358),
    "port_mono":        (450, 360),
    "T-K1":             (496, 270),
    # 1〜4号機取水路開渠内・遮水壁前（下段拡大枠の赤丸・ピンク丸すべてをクリック可能に配置）
    "port_14_north":    (444, 450),  # 東波除堤北側 (*4)
    "port_u1_wall":     (475, 472),  # 1号機取水口遮水壁前 (*3: 2019/4廃止)
    "port_u2_wall":     (531, 472),  # 2号機取水口遮水壁前 (*1: 2018/12廃止)
    "port_u34_between": (612, 472),  # 3・4号機取水口間 / 旧南側遮水壁前 (*2)
    "port_14_south":    (657, 450),  # 南側遮水壁前 (*2移動後)
}

# 0b) 護岸地下水観測孔 拡大図 (2tb-east_map_form-j.pdf p1 切り抜き 900x529; 上=海・左=北・右=南)
WELLS_COORDS = {
    # 1号機北側 (No.0系)
    "well_No.0-1-1": (159, 270), "well_No.0-1":   (166, 270), "well_No.0-1-2": (177, 270),
    "well_No.0-2":   (166, 331), "well_No.0-3-1": (211, 270), "well_No.0-3-2": (219, 270),
    "well_No.0-4":   (211, 336),
    # 1・2号機間 (No.1系)
    "well_No.1-11":  (311, 276), "well_No.1-15":  (322, 343), "well_No.1-12":  (349, 345),
    "well_No.1-17":  (368, 303), "well_No.1":     (372, 303), "well_No.1-9":   (368, 276),
    "well_No.1-8":   (368, 261), "well_No.1-16":  (375, 322), "well_No.1-14":  (375, 361),
    "well_No.1-13":  (396, 356), "well_No.1-6":   (418, 351),
    # 2・3号機間 (No.2系)
    "well_No.2-9":   (506, 273), "well_No.2-3":   (521, 321), "well_No.2-5":   (521, 346),
    "well_No.2-7":   (578, 261), "well_No.2-6":   (578, 273), "well_No.2":     (583, 298),
    "well_No.2-8":   (618, 273), "well_No.2-2":   (625, 323),
    # 3・4号機間 (No.3系)
    "well_No.3-4":   (733, 272), "well_No.3-5":   (733, 260), "well_No.3":     (729, 296),
    "well_No.3-3":   (720, 318), "well_No.3-2":   (747, 318),
    # 遮水壁のすぐ海側（取水路開渠内・遮水壁前ポイントも併設）
    "port_14_north":    (270, 215),
    "port_u1_wall":     (372, 215),
    "port_u2_wall":     (555, 215),
    "port_u34_between": (682, 202),
    "port_14_south":    (815, 215),
}

# 1) 構内排水路・護岸図 (drainage_map_form-j.pdf p1 切り抜き 841x537; 上=海, 左=北, 右=南)
SITE_COORDS = {
    # 7排水路（公式マップ上の赤丸サンプリング箇所に厳密一致）
    "drain_56":   (128, 84),
    "drain_mono": (276, 75),
    "drain_A":    (284, 79),
    "drain_D":    (295, 76),
    "drain_K":    (570, 134),
    "drain_BC":   (602, 159),
    "drain_C":    (538, 224),
    # 港湾内・放水口
    "T-1":             (108, 64),
    "port_6_in":       (156, 54),
    "port_5_in":       (184, 54),
    "port_mono":       (284, 56),
    "port_in_north":   (316, 22),
    "port_14_north":   (344, 68),
    "port_in_west":    (380, 62),
    "port_center":     (412, 30),
    "T-K1":            (436, 20),
    "port_shikiritei": (442, 52),
    "port_14_south":   (466, 68),
    "port_in_east":    (468, 26),
    "port_mouth":      (494, 34),
    "port_in_south":   (510, 74),
    "T-2":             (626, 86),
    # 護岸エリア海側地下水観測孔（1〜4号機前面の護岸沿い y=92..114, 北→南 = 左→右）
    "well_No.0-1":   (310, 96),  "well_No.0-1-2": (318, 108), "well_No.0-2": (326, 96),
    "well_No.0-3-1": (334, 108), "well_No.0-3-2": (342, 96),  "well_No.0-4": (350, 108),
    "well_No.1":     (360, 94),  "well_No.1-6":   (368, 106), "well_No.1-8": (376, 94),
    "well_No.1-9":   (384, 106), "well_No.1-11":  (392, 94),  "well_No.1-12": (400, 106),
    "well_No.1-14":  (408, 94),  "well_No.1-16":  (416, 106), "well_No.1-17": (424, 94),
    "well_No.2":     (434, 106), "well_No.2-2":   (442, 94),  "well_No.2-3": (450, 106),
    "well_No.2-5":   (458, 94),  "well_No.2-6":   (466, 106), "well_No.2-7": (474, 94),
    "well_No.2-8":   (482, 106),
    "well_No.3":     (492, 94),  "well_No.3-2":   (500, 106), "well_No.3-3": (508, 94),
    "well_No.3-4":   (516, 106), "well_No.3-5":   (524, 94),
}

# 2) 発電所近傍 2〜3km図 (seawater_map_form-j.pdf 図2 地理院地図 切り抜き 561x794)
NEAR_COORDS = {
    "T-A1":          (335, 152),
    "T-1":           (156, 290),
    "port_north_bw": (223, 293),   # T-0-1 (北防波堤北側)
    "port_mouth_ne": (293, 293),   # T-0-1A (港湾口北東側)
    "T-A2":          (335, 359),
    "port_mouth_e":  (293, 392),   # T-0-2 (港湾口東側)
    "T-2":           (158, 495),
    "port_south_bw": (227, 490),   # T-0-3 (南防波堤南側)
    "port_mouth_se": (291, 490),   # T-0-3A (港湾口南東側)
    "T-A3":          (335, 567),
    # 港湾口・近傍海藻を実海岸線・港湾形状に合わせて配置
    "T-K2":          (178, 316),
    "T-K1":          (174, 378),
    "port_mouth":    (224, 384),
    "T-K3":          (178, 450),
}

# 3) 沿岸20km圏内 広域図 (seawater_map_form-j.pdf 図3 地理院地図 切り抜き 621x765)
WIDE_COORDS = {
    "T-S1": (228, 96),
    "T-S2": (254, 158),
    "T-B1": (474, 190),
    "T-B2": (498, 221),
    "T-D1": (268, 251),
    "T-6":  (222, 291),
    "T-S3": (280, 326),
    "T-S4": (287, 378),
    "T-D5": (267, 401),
    "T-5":  (450, 401),
    "T-B3": (388, 419),
    "T-S8": (276, 460),
    "T-B4": (377, 526),
    "T-D9": (272, 550),
    "T-3":  (204, 571),
    "T-S7": (236, 590),
    "T-4":  (198, 610),
    "T-S5": (222, 675),
}


def get_official_map_images_b64() -> dict[str, dict]:
    """公式位置図PDFから3枚の背景マップ画像を切り出し、Base64データURIとして返す。"""
    import base64
    import io
    import pymupdf
    from PIL import Image

    seaside_dir = CACHE_DIR / "seaside"
    specs = {
        "port":  ("d261126_34-j.pdf", 1, pymupdf.Rect(0, 42, 720, 540), 900),
        "wells": ("2tb-east_map_form-j.pdf", 0, pymupdf.Rect(55, 72, 800, 510), 900),
        "site":  ("drainage_map_form-j.pdf", 0, pymupdf.Rect(92, 103, 749, 522), 840),
        "near":  ("seawater_map_form-j.pdf", 1, pymupdf.Rect(204, 198, 418, 501), 560),
        "wide":  ("seawater_map_form-j.pdf", 2, pymupdf.Rect(174, 177, 432, 495), 620),
    }
    out = {}
    for tag, (pdf_name, pno, clip_rect, target_w) in specs.items():
        pdf_p = seaside_dir / pdf_name
        jpg_p = seaside_dir / f"map_{tag}.jpg"
        if not jpg_p.exists() and pdf_p.exists():
            doc = pymupdf.open(pdf_p)
            pg = doc[pno]
            scale = target_w / clip_rect.width
            pix = pg.get_pixmap(matrix=pymupdf.Matrix(scale, scale), clip=clip_rect)
            img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
            img.save(jpg_p, "JPEG", quality=85, optimize=True)
            doc.close()
        if jpg_p.exists():
            src_jpg = jpg_p
        elif (DATA_DIR / "maps" / f"map_{tag}.jpg").exists():
            src_jpg = DATA_DIR / "maps" / f"map_{tag}.jpg"
        else:
            src_jpg = None
        if src_jpg:
            with Image.open(src_jpg) as im:
                w, h = im.size
            b64 = base64.b64encode(src_jpg.read_bytes()).decode("ascii")
            out[tag] = {"w": w, "h": h, "uri": f"data:image/jpeg;base64,{b64}"}
    return out


def attach_biota_to_seaside(seaside: dict, port_in_rows: list[dict], fish_data: dict) -> dict:
    """魚介類（港湾内・港湾外・H-3・Sr-90）と海藻類を、対応するマップ地点に紐付ける。"""
    stations = {sid: dict(v, media=dict(v["media"])) for sid, v in seaside["stations"].items()}

    def ensure_st(sid, label, group):
        if sid not in stations:
            stations[sid] = {"id": sid, "label": label, "group": group, "media": {}}
        return stations[sid]

    # 1. 海藻類 T-K1 / T-K2 / T-K3
    sw_map = {
        "T-K1": ("T-K1", "海藻 1F港湾内 (T-K1)", "port"),
        "T-K2": ("T-K2", "海藻 1F港湾外北側 (T-K2)", "port"),
        "T-K3": ("T-K3", "海藻 1F港湾外南側 (T-K3)", "port"),
    }
    for r in fish_data.get("seaweed", []):
        pl = r.get("place", "")
        for code, (sid, lbl, grp) in sw_map.items():
            if code in pl:
                st = ensure_st(sid, lbl, grp)
                st["media"].setdefault("seaweed", []).append([
                    r["date"], r.get("cs134"), r.get("cs137"), r.get("cs_total"), r.get("h3_l_free"), r.get("species", "")
                ])
                break

    # 2. 港湾内 魚介類 → port_* 地点へ紐付け
    port_fish_rules = [
        ("port_mouth",    ("港湾口",)),
        ("port_mono",     ("物揚場",)),
        ("port_north_bw", ("北防波堤",)),
        ("port_south_bw", ("南防波堤",)),
        ("port_14_north", ("東波除堤北", "1〜4号取水路", "1~4号取水路", "1-4号取水路", "取水路開渠")),
        ("port_14_south", ("東波除堤南", "東波除堤付近", "南側遮水壁")),
        ("port_5_in",     ("5号",)),
        ("port_6_in",     ("6号", "5、6号", "5,6号", "5・6号")),
        ("port_center",   ("港湾中央", "港湾内")),
    ]
    for r in port_in_rows:
        pl = r.get("place", "")
        target = "port_center"
        for sid, kws in port_fish_rules:
            if any(k in pl for k in kws):
                target = sid
                break
        st = ensure_st(target, target, "port")
        st["media"].setdefault("fish_cs", []).append([
            r["date"], r.get("cs134"), r.get("cs137"), r.get("cs_total"), None, r.get("species", "")
        ])

    # 3. 港湾外 魚介類 (Cs / H-3 / Sr-90) → T-S1〜S8 / T-B1〜B4 へ紐付け
    def match_t_code(pl: str) -> str | None:
        m = re.search(r"(T-[SB]\d)", pl or "", re.I)
        return m.group(1).upper() if m else None

    for r in fish_data.get("port_out", []):
        code = match_t_code(r.get("place", ""))
        if code and code in stations:
            stations[code]["media"].setdefault("fish_cs", []).append([
                r["date"], r.get("cs134"), r.get("cs137"), r.get("cs_total"), None, r.get("species", "")
            ])
    for r in fish_data.get("fish_h3", []):
        code = match_t_code(r.get("place", ""))
        if code and code in stations:
            stations[code]["media"].setdefault("fish_h3", []).append([
                r["date"], None, None, r.get("ref_cs"), r.get("h3_l_free"), r.get("species", "")
            ])
    for r in fish_data.get("fish_sr", []):
        code = match_t_code(r.get("place", ""))
        if code and code in stations:
            stations[code]["media"].setdefault("fish_sr", []).append([
                r["date"], None, None, r.get("ref_cs"), r.get("sr90"), r.get("species", "")
            ])

    # 座標メタデータを付与（port=港湾防波堤先端・遮水壁前, wells=護岸観測孔拡大図, site=構内排水路, near=近傍2-3km, wide=20km広域）
    extra_well_idx = {0: 0, 1: 0, 2: 0, 3: 0}
    wells_extra_zones = {0: (145, 235), 1: (305, 430), 2: (495, 640), 3: (700, 770)}
    for sid, st in sorted(stations.items()):
        if sid in PORT_COORDS:
            st["p_xy"] = list(PORT_COORDS[sid])
        if sid in WELLS_COORDS:
            st["wl_xy"] = list(WELLS_COORDS[sid])
        if sid in SITE_COORDS:
            st["s_xy"] = list(SITE_COORDS[sid])
        if sid in NEAR_COORDS:
            st["n_xy"] = list(NEAR_COORDS[sid])
        if sid in WIDE_COORDS:
            st["w_xy"] = list(WIDE_COORDS[sid])
        # 2013〜2014年の廃止済み観測孔（well_No.1-1〜1-5, 2-1, 3-1 等）を護岸拡大図の該当号機エリアに整列配置
        if sid.startswith("well_No.") and "wl_xy" not in st:
            m_u = re.match(r"well_No\.([0-3])", sid)
            u_num = int(m_u.group(1)) if m_u else 1
            k = extra_well_idx[u_num]
            extra_well_idx[u_num] += 1
            wx0, wx1 = wells_extra_zones[u_num]
            st["wl_xy"] = [wx0 + (k * 20) % max(20, wx1 - wx0), 392 + (k % 2) * 18]
            st["legacy"] = True
        # 廃止済み観測孔/遮水壁前フラグ（最新日が2020年以前なら legacy=True）
        all_dates = [rows[-1][0] for rows in st["media"].values() if rows]
        if all_dates and max(all_dates) < "2020-01-01":
            st["legacy"] = True
        # 各媒体を日付順にソート
        for m in st["media"]:
            st["media"][m].sort(key=lambda x: x[0])

    return stations


if __name__ == "__main__":
    wb = find_accident_workbook()
    print("Accident workbook:", wb)
    acc = extract_accident_workbook(wb)
    for k, v in acc.items():
        if isinstance(v, list):
            print(f"  {k:12s}: {len(v):5d} rows | last={v[-1] if v else None}")
