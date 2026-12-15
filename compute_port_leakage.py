# -*- coding: utf-8 -*-
"""
福島第一 専用港 放射性物質漏洩量推計 ＆ 経路別逆算モジュール

2つの既存手法により専用港から外洋へ漏洩する放射性物質量（月次・億Bq/月）を算出し、
構内排水路の確定流量×濃度から算出した排水路放出量およびサブドレン等浄化水放出量と
差し引くことで「その他の経路（護岸地下水浸透・海底土再懸濁・未確認経路等）」の推計を行う。

手法1（CNIC簡易法）:
  原子力資料情報室 CNIC BRIEF（2023年8月）「福島第一原発は今も放射性物質を放出している」
  - 港湾内西側の月平均濃度 × 面積 254,000 m² × 水深（高位6.0m / 下位5.5m）× 交換率 0.44/日 × 1,000 × 30日
  - 高位推計: 検出値のみ平均 × 水深6.0m、下位推計: ND=検出限界値置換平均 × 水深5.5m

手法2（町田ら ボロノイ分割法）:
  町田昌彦ほか（2022）「福島第一原発港湾から流出したトリチウム量の経時変化の推定」
  日本原子力学会和文論文誌 Vol.21, No.1, pp.33-49 (doi:10.3327/taesj.J20.036)
  - 1〜4号機取水口開渠部（シルトフェンス内側）を除く1F専用港Target Areaを8地点でボロノイ分割
  - 各セル海水容積（論文Table 1の2015〜2020年122点に対して較正、総容積 1,469,692 m³、中央誤差1.5%）
  - 2023年7月の6号機取水口前→5号機取水口前への移設を自動継承
  - 上限（ND=検出限界値）および下限（ND=0）× 外洋交換率 0.44/日 × 月実日数

経路別逆算（排水路＋サブドレン vs その他経路）:
  - 港湾内流入排水路（町田Table 2の付替日に準拠: 物揚場・BC・C[2014/6〜]・K[2015/4〜]・A[2018/3〜]・D[2022/8/30〜]）
  - 確定流量（m³/秒）× 濃度（Bq/L）× 86,400 × 1,000 で日次算出→月次集計
  - サブドレン等浄化水（H-3、港湾内排水）を加算し、専用港漏洩量推計との差を「その他経路」として逆算

出力: cache/parsed_port_leakage.json（data/parsed_port_leakage.json と同期）
"""
import calendar
import datetime as dt
import json
from collections import defaultdict
from pathlib import Path

TOOL_DIR = Path(__file__).resolve().parent
CACHE_DIR = TOOL_DIR / "cache"
DATA_DIR = TOOL_DIR / "data"
OUT_JSON = CACHE_DIR / "parsed_port_leakage.json"

EXCHANGE_RATE = 0.44  # Kanda (2013) /日
CNIC_AREA_M2 = 254000.0
CNIC_DEPTH_HI = 6.0
CNIC_DEPTH_LO = 5.5
CNIC_DAYS = 30.0

NUCS = ("Cs-137", "全β", "H-3", "Cs-134")
NUC_COL_SEASIDE = {"Cs-134": 1, "Cs-137": 2, "全β": 3, "H-3": 4}
NUC_COL_FLOW = {"Cs-134": 1, "Cs-137": 2, "全β": 3, "H-3": 4}

# 町田ら(2022) Fig.3(d) 8地点ボロノイ各セル海水容積 (m³)
# Table 1 (2015-03〜2020-03, 61か月×Max/Min=122式) に対する較正値（合計 1,469,692 m³）
VORONOI_CELLS = [
    ("port_in_south", "港湾内 南側", 444462.0),
    ("port_in_east",  "港湾内 東側", 295109.0),
    ("port_in_north", "港湾内 北側", 167613.0),
    ("port_in_west",  "港湾内 西側", 147219.0),
    ("port_mouth",    "港湾口",      143727.0),
    ("port_center",   "港湾中央",    115472.0),
    ("port_mono",     "物揚場前",     95059.0),
    ("port_6_in",     "6号機/5号機取水口前", 61031.0),
]

# Fig.3(b-c) 欠測地点の最近接再分配ルール（2023/7以降の6号機→5号機取水口前継承を含む）
VORONOI_FALLBACK = {
    "port_center":   ["port_mono", "port_in_west", "port_in_east"],
    "port_in_south": ["port_in_east", "port_center", "port_mouth"],
    "port_in_north": ["port_in_west", "port_6_in", "port_5_in", "port_mono"],
    "port_6_in":     ["port_5_in", "port_in_north"],
    "port_mono":     ["port_center", "port_in_west"],
    "port_in_west":  ["port_mono", "port_in_north"],
    "port_in_east":  ["port_mouth", "port_in_south"],
    "port_mouth":    ["port_in_east", "port_in_south"],
}

# 町田ら(2022) Table 2 に基づく港湾内流入開始日（この日以降は港湾内排水、以前は港湾外排水）
DRAIN_PORT_IN_START = {
    "物揚場排水路": "2011-03-11",
    "BC排水路":     "2011-03-11",
    "C排水路":      "2014-06-14",
    "K排水路":      "2015-04-17",
    "A排水路":      "2018-03-26",
    "D排水路":      "2022-08-30",  # 東電 d221124_06-j p71、福島県 628784 p33
    "5・6号機排水路": None,  # 港湾外
}
DRAIN_SID_MAP = {
    "K排水路": "drain_K",
    "A排水路": "drain_A",
    "物揚場排水路": "drain_mono",
    "C排水路": "drain_C",
    "BC排水路": "drain_BC",
    "D排水路": "drain_D",
    "5・6号機排水路": "drain_56",
}


def load_json_first(*paths: Path) -> dict | None:
    for p in paths:
        if p.exists() and p.stat().st_size > 20:
            try:
                return json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                pass
    return None


def parse_val(v) -> tuple[bool, float | None]:
    """(is_detected, numeric_or_DL) を返す。"""
    if v is None or v == "ND":
        return (False, None)
    if isinstance(v, (int, float)):
        return (True, float(v))
    if isinstance(v, str):
        s = v.strip()
        if s.startswith("<"):
            try:
                return (False, float(s[1:].strip()))
            except ValueError:
                return (False, None)
        try:
            return (True, float(s))
        except ValueError:
            return (False, None)
    return (False, None)


def r3(x: float | None) -> float | None:
    if x is None:
        return None
    if abs(x) >= 100:
        return round(x, 1)
    if abs(x) >= 10:
        return round(x, 2)
    return round(x, 3)


def supplement(records):
    """Weekly reports supplement absent dates only. Never replace refreshed data."""
    out = []
    extra = json.loads((TOOL_DIR / 'mono-extra.json').read_bytes())
    extra['D排水路'] = json.loads((TOOL_DIR / 'd-extra.json').read_bytes())
    for name, samples in extra.items():
        dest = records.setdefault(name, {})
        for date, flow in samples.items():
            if date not in dest:
                dest[date] = [flow, None, None, None, None]
                out.append((name, date, flow))
    return out


def compute_all(*, flow_override=None) -> dict:
    seaside = load_json_first(CACHE_DIR / "parsed_seaside.json", DATA_DIR / "parsed_seaside.json")
    drain_flow = load_json_first(CACHE_DIR / "parsed_drain_flow.json", DATA_DIR / "parsed_drain_flow.json") or {}
    acc = load_json_first(DATA_DIR / "accident_base.json", CACHE_DIR / "accident_base.json") or {}
    plant_ext = load_json_first(CACHE_DIR / "parsed_plant_ext.json", DATA_DIR / "parsed_plant_ext.json") or {}

    if not seaside or not seaside.get("stations"):
        raise RuntimeError("parsed_seaside.json が見つかりません")
    stations = seaside["stations"]

    # ------------------------------------------------------------------
    # 1) 港湾内9地点の月別統計を事前集計（2013-06〜最新）
    # ------------------------------------------------------------------
    port_sids = [c[0] for c in VORONOI_CELLS] + ["port_5_in"]
    # port_monthly[ym][sid][nuc] = {"n": int, "det": int, "mean_det": float|None, "mean_dl": float, "mean_zero": float}
    port_monthly = defaultdict(lambda: defaultdict(dict))
    all_yms = set()

    for sid in port_sids:
        st = stations.get(sid)
        if not st:
            continue
        rows = st.get("media", {}).get("seawater", [])
        for nuc, col in NUC_COL_SEASIDE.items():
            by_ym = defaultdict(list)
            for r in rows:
                d_iso = r[0]
                if d_iso < "2013-06-01":
                    continue
                is_det, val = parse_val(r[col])
                if val is not None:
                    by_ym[d_iso[:7]].append((is_det, val))
            for ym, items in by_ym.items():
                all_yms.add(ym)
                det_vals = [v for det, v in items if det]
                dl_vals = [v for _, v in items]
                z_vals = [v if det else 0.0 for det, v in items]
                port_monthly[ym][sid][nuc] = {
                    "n": len(items),
                    "det": len(det_vals),
                    "mean_det": (sum(det_vals) / len(det_vals)) if det_vals else None,
                    "mean_dl": sum(dl_vals) / len(dl_vals),
                    "mean_zero": sum(z_vals) / len(z_vals),
                }

    # ------------------------------------------------------------------
    # 2) 排水路 日次流量 × 濃度 → 月次放出量（億Bq/月）
    # ------------------------------------------------------------------
    flow_recs = drain_flow.get("records", {}) if flow_override is None else flow_override
    if flow_override is None:
        supplement(flow_recs)
    # 排水路ごとの日次濃度マップを parsed_seaside.json + parsed_drain_flow.json から統合
    # drain_conc[ch][date_iso][nuc] = (is_det, val)
    drain_conc = defaultdict(lambda: defaultdict(dict))
    for ch, sid in DRAIN_SID_MAP.items():
        st = stations.get(sid)
        if st:
            for r in st.get("media", {}).get("drain", []):
                d_iso = r[0]
                for nuc, col in NUC_COL_SEASIDE.items():
                    is_det, val = parse_val(r[col])
                    if val is not None:
                        drain_conc[ch][d_iso][nuc] = (is_det, val)
    # 確定流量PDF内の分析値で補完（同日のCSV欠損を埋める）
    for ch, dmap in flow_recs.items():
        for d_iso, arr in dmap.items():
            for nuc, col in NUC_COL_FLOW.items():
                if nuc not in drain_conc[ch][d_iso] and col < len(arr):
                    is_det, val = parse_val(arr[col])
                    if val is not None:
                        drain_conc[ch][d_iso][nuc] = (is_det, val)

    # 月次・排水路別に集計
    # drain_monthly[ym][nuc] = {"in_max": float, "in_min": float, "out_max": float, "out_min": float,
    #                           "by_ch_max": {ch: float}, "by_ch_min": {ch: float}, "flow_days": int}
    drain_monthly = defaultdict(lambda: defaultdict(lambda: {
        "in_max": 0.0, "in_min": 0.0, "out_max": 0.0, "out_min": 0.0,
        "by_ch_max": {}, "by_ch_min": {}, "flow_days": 0
    }))

    flow_dates_all = []
    # 月ごとの流量日リストを排水路別に整理
    flow_by_ch_ym = defaultdict(lambda: defaultdict(list))  # ch -> ym -> [(d_iso, flow_m3s)]
    for ch, dmap in flow_recs.items():
        for d_iso, arr in dmap.items():
            fl = arr[0] if arr else None
            if fl is not None:
                flow_by_ch_ym[ch][d_iso[:7]].append((d_iso, float(fl)))
                flow_dates_all.append(d_iso)

    for ch, ym_map in flow_by_ch_ym.items():
        pin_start = DRAIN_PORT_IN_START.get(ch)
        for ym, day_flows in ym_map.items():
            # The first D month covers only 30-31 August, not 31 days.
            startup = ch == 'D排水路' and ym == '2022-08'
            required = 2 if startup else 7
            if len(day_flows) < required:
                # 月の確定流量日数が7日未満（公表待ちの最新月など）は不完全月として除外
                continue
            y, m = map(int, ym.split("-"))
            ndays = 2 if startup else calendar.monthrange(y, m)[1]
            day_flows.sort()

            # 港湾内流入判定（月途中で付替がある場合は日別に判定）
            for nuc in NUCS:
                if nuc == "H-3":
                    # H-3は週1回採取（月4〜5回）＋流量は毎日。
                    # 月内の全H-3測定日と全流量日を使い、各流量日に最も近いH-3値（±7日以内、なければ月平均）を割当てて日次積算
                    h3_pts = []
                    for d_s, nmap in drain_conc[ch].items():
                        if d_s[:7] == ym and "H-3" in nmap:
                            h3_pts.append((dt.date.fromisoformat(d_s), nmap["H-3"]))
                    if not h3_pts:
                        continue
                    h3_pts.sort(key=lambda x: x[0])
                    sum_in_max = sum_in_min = sum_out_max = sum_out_min = 0.0
                    cnt_days = 0
                    for d_iso, fl in day_flows:
                        dd = dt.date.fromisoformat(d_iso)
                        # 最近接のH-3測定点
                        nearest = min(h3_pts, key=lambda x: abs((x[0] - dd).days))[1]
                        is_det, val = nearest
                        c_max = val
                        c_min = val if is_det else 0.0
                        # 日次放出量 (億Bq/日) = C(Bq/L) * Q(m³/s) * 86400 * 1000 / 1e8 = C * Q * 0.864
                        r_max = c_max * fl * 0.864
                        r_min = c_min * fl * 0.864
                        is_in = (pin_start is not None and d_iso >= pin_start)
                        if is_in:
                            sum_in_max += r_max
                            sum_in_min += r_min
                        else:
                            sum_out_max += r_max
                            sum_out_min += r_min
                        cnt_days += 1
                    if cnt_days > 0:
                        scale = ndays / cnt_days
                        dm = drain_monthly[ym][nuc]
                        in_mx, in_mn = sum_in_max * scale, sum_in_min * scale
                        out_mx, out_mn = sum_out_max * scale, sum_out_min * scale
                        dm["in_max"] += in_mx
                        dm["in_min"] += in_mn
                        dm["out_max"] += out_mx
                        dm["out_min"] += out_mn
                        if in_mx > 0 or in_mn > 0:
                            dm["by_ch_max"][ch] = r3(in_mx)
                            dm["by_ch_min"][ch] = r3(in_mn)
                        dm["flow_days"] = max(dm["flow_days"], cnt_days)
                else:
                    # Cs-137, 全β, Cs-134 は毎日測定＋毎日流量 → 同日ペアで日次積算
                    sum_in_max = sum_in_min = sum_out_max = sum_out_min = 0.0
                    cnt_days = 0
                    for d_iso, fl in day_flows:
                        val_pair = drain_conc[ch].get(d_iso, {}).get(nuc)
                        if not val_pair:
                            continue
                        is_det, val = val_pair
                        r_max = val * fl * 0.864
                        r_min = (val if is_det else 0.0) * fl * 0.864
                        is_in = (pin_start is not None and d_iso >= pin_start)
                        if is_in:
                            sum_in_max += r_max
                            sum_in_min += r_min
                        else:
                            sum_out_max += r_max
                            sum_out_min += r_min
                        cnt_days += 1
                    if cnt_days >= required:
                        scale = ndays / cnt_days
                        dm = drain_monthly[ym][nuc]
                        in_mx, in_mn = sum_in_max * scale, sum_in_min * scale
                        out_mx, out_mn = sum_out_max * scale, sum_out_min * scale
                        dm["in_max"] += in_mx
                        dm["in_min"] += in_mn
                        dm["out_max"] += out_mx
                        dm["out_min"] += out_mn
                        if in_mx > 0 or in_mn > 0:
                            dm["by_ch_max"][ch] = r3(in_mx)
                            dm["by_ch_min"][ch] = r3(in_mn)
                        dm["flow_days"] = max(dm["flow_days"], cnt_days)

    # ------------------------------------------------------------------
    # 3) サブドレン・地下水バイパス・大気放出（億Bq/月）マップ
    # ------------------------------------------------------------------
    # subdrain_m / bypass_m の列3は MBq (10^6 Bq) → 億Bq = / 100.0
    subdrain_h3 = {r[0]: round(float(r[3]) / 100.0, 3) for r in acc.get("subdrain_m", []) if r[3] is not None}
    bypass_h3 = {r[0]: round(float(r[3]) / 100.0, 3) for r in acc.get("bypass_m", []) if r[3] is not None}
    air_cs = {}
    for r in acc.get("air", []):
        if r[5] is not None:
            y, m = map(int, r[0].split("-"))
            nd = calendar.monthrange(y, m)[1]
            # Bq/時 × 24 × 日数 / 1e8 (億Bq/月)
            air_cs[r[0]] = round(float(r[5]) * 24.0 * nd / 1e8, 4)

    # ------------------------------------------------------------------
    # 4) 月次統合レコード生成（2013-06〜最新）
    # ------------------------------------------------------------------
    monthly_out = []
    for ym in sorted(all_yms):
        y, m = map(int, ym.split("-"))
        ndays = calendar.monthrange(y, m)[1]
        pm = port_monthly[ym]

        rec = {
            "ym": ym,
            "nd": ndays,
            "cnic": {},
            "vor": {},
            "drain": {},
            "sub_h3": subdrain_h3.get(ym),
            "byp_h3": bypass_h3.get(ym),
            "air_cs": air_cs.get(ym),
            "other": {},
        }

        for nuc in NUCS:
            # --- 手法1: CNIC (港湾内西側) ---
            w = pm.get("port_in_west", {}).get(nuc)
            if w:
                c_hi = (w["mean_det"] * CNIC_AREA_M2 * CNIC_DEPTH_HI * EXCHANGE_RATE * 1000.0 * CNIC_DAYS / 1e8) if w["mean_det"] is not None else None
                c_lo = w["mean_dl"] * CNIC_AREA_M2 * CNIC_DEPTH_LO * EXCHANGE_RATE * 1000.0 * CNIC_DAYS / 1e8
                c_z = w["mean_zero"] * CNIC_AREA_M2 * CNIC_DEPTH_LO * EXCHANGE_RATE * 1000.0 * CNIC_DAYS / 1e8
                rec["cnic"][nuc] = {
                    "hi": r3(c_hi), "lo": r3(c_lo), "z": r3(c_z),
                    "n": w["n"], "det": w["det"],
                }

            # --- 手法2: 町田ら ボロノイ8地点 ---
            avail_sids = {sid for sid, nmap in pm.items() if nuc in nmap}
            if len(avail_sids) >= 4:
                inv_max = inv_min = 0.0
                used_vol = 0.0
                for cell_sid, _, vol in VORONOI_CELLS:
                    src = cell_sid if cell_sid in avail_sids else next((fb for fb in VORONOI_FALLBACK[cell_sid] if fb in avail_sids), None)
                    if src:
                        inv_max += pm[src][nuc]["mean_dl"] * vol * 1000.0
                        inv_min += pm[src][nuc]["mean_zero"] * vol * 1000.0
                        used_vol += vol
                if used_vol > 0:
                    # 万一欠損セルが残った場合は全体容積比で正規化
                    tot_v = sum(c[2] for c in VORONOI_CELLS)
                    norm = tot_v / used_vol
                    v_max = inv_max * norm * EXCHANGE_RATE * ndays / 1e8
                    v_min = inv_min * norm * EXCHANGE_RATE * ndays / 1e8
                    rec["vor"][nuc] = {
                        "max": r3(v_max), "min": r3(v_min),
                        "st": len([c[0] for c in VORONOI_CELLS if c[0] in avail_sids or (c[0] == "port_6_in" and "port_5_in" in avail_sids)]),
                    }

            # --- 排水路（港湾内流入分・港湾外参考分） ---
            dm = drain_monthly.get(ym, {}).get(nuc)
            if dm and dm["flow_days"] >= 7:
                rec["drain"][nuc] = {
                    "in_max": r3(dm["in_max"]),
                    "in_min": r3(dm["in_min"]),
                    "out_max": r3(dm["out_max"]),
                    "out_min": r3(dm["out_min"]),
                    "ch_max": dm["by_ch_max"],
                    "ch_min": dm["by_ch_min"],
                    "days": dm["flow_days"],
                }

                # --- 逆算：その他経路（護岸地下水浸透・海底土再懸濁・未確認経路等） ---
                if nuc == "H-3" and ym not in subdrain_h3:
                    continue  # missing treated-water load is unknown
                sub_val = subdrain_h3[ym] if nuc == "H-3" else 0.0
                known_max = dm["in_max"] + sub_val
                known_min = dm["in_min"] + sub_val
                oth = {"known_max": r3(known_max), "known_min": r3(known_min)}
                if nuc in rec["vor"]:
                    vmx, vmn = rec["vor"][nuc]["max"], rec["vor"][nuc]["min"]
                    oth["vor_max"] = r3(vmx - known_max)
                    oth["vor_min"] = r3(vmn - known_min)
                    oth["vor_known_pct_max"] = round(min(999.0, known_max / vmx * 100.0), 1) if vmx > 0 else None
                    oth["vor_known_pct_min"] = round(min(999.0, known_min / vmn * 100.0), 1) if vmn > 0 else None
                if nuc in rec["cnic"]:
                    chi, clo = rec["cnic"][nuc]["hi"], rec["cnic"][nuc]["lo"]
                    oth["cnic_hi"] = r3(chi - known_max) if chi is not None else None
                    oth["cnic_lo"] = r3(clo - known_max) if clo is not None else None
                rec["other"][nuc] = oth

        monthly_out.append(rec)

    # ------------------------------------------------------------------
    # 5) ALPS処理水 放出実績（月平均比較用ベンチマーク）
    # ------------------------------------------------------------------
    alps_bench = {
        # CNIC 表1 (放射線影響評価報告書ソースターム年次÷12)
        "rea_monthly": {"Cs-137": 0.04, "H-3": 18333.3, "全β": 28.0, "C-14": 92.0},
        "actual_monthly": {},
    }
    dis = acc.get("discharge", [])
    if dis:
        # 放出期間（2023-08〜最新）の月数で月平均を算出
        tot_h3_tbq = sum(float(r[3] or 0) for r in dis)
        # 2023年8月〜最新月（直近の月次比較用）
        latest_ym = monthly_out[-1]["ym"] if monthly_out else "2026-11"
        y0, m0 = 2023, 8
        y1, m1 = map(int, latest_ym.split("-"))
        n_months_alps = max(1, (y1 - y0) * 12 + (m1 - m0) + 1)
        # 1 TBq = 10,000 億Bq
        alps_bench["actual_monthly"]["H-3"] = round(tot_h3_tbq * 10000.0 / n_months_alps, 1)
        alps_bench["alps_months"] = n_months_alps
        alps_bench["alps_batches"] = len(dis)
        alps_bench["alps_total_h3_tbq"] = round(tot_h3_tbq, 2)

    an = plant_ext.get("alps_nuclides", {})
    if an and an.get("totals"):
        n_m = alps_bench.get("alps_months", 1)
        tmap = {t["nuc"]: float(t["total_oku_bq"] or 0) for t in an["totals"]}
        alps_bench["actual_monthly"]["Cs-137"] = round(tmap.get("Cs-137", 0.0) / n_m, 4)
        alps_bench["actual_monthly"]["C-14"] = round(tmap.get("C-14", 0.0) / n_m, 3)
        # GM計数管で検出される主要β核種（H-3, C-14除く: Tc-99, Sr-90, Y-90, I-129, Co-60, Cs-137, Sb-125, Te-125m）の合計
        beta_ex = sum(v for k, v in tmap.items() if k not in ("C-14", "H-3"))
        alps_bench["actual_monthly"]["全β_近似"] = round(beta_ex / n_m, 3)

    flow_yms = sorted({r["ym"] for r in monthly_out if r["drain"]})
    payload = {
        "updated_at": dt.datetime.now().isoformat(timespec="seconds"),
        "meta": {
            "exchange_rate": EXCHANGE_RATE,
            "cnic": {"area_m2": CNIC_AREA_M2, "depth_hi": CNIC_DEPTH_HI, "depth_lo": CNIC_DEPTH_LO, "days": CNIC_DAYS, "station": "港湾内 西側"},
            "voronoi_cells": [
                {"id": cid, "label": lbl, "vol_m3": round(vol), "pct": round(vol / sum(c[2] for c in VORONOI_CELLS) * 100, 1)}
                for cid, lbl, vol in VORONOI_CELLS
            ],
            "voronoi_total_m3": round(sum(c[2] for c in VORONOI_CELLS)),
            "latest_ym": monthly_out[-1]["ym"] if monthly_out else "",
            "latest_flow_ym": flow_yms[-1] if flow_yms else "",
            "flow_months": len(flow_yms),
            "flow_days_total": len(set(flow_dates_all)),
            "flow_date_range": [min(flow_dates_all), max(flow_dates_all)] if flow_dates_all else [],
            "alps_bench": alps_bench,
        },
        "monthly": monthly_out,
    }
    return payload


def main():
    payload = compute_all()
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    m = payload["meta"]
    print(f"完了: {OUT_JSON} ({OUT_JSON.stat().st_size / 1024:.1f} KB)")
    print(f"  推計月数: {len(payload['monthly'])} か月 ({payload['monthly'][0]['ym']}〜{m['latest_ym']})")
    print(f"  排水路流量・逆算対象: {m['flow_months']} か月 (〜{m['latest_flow_ym']}, 延べ {m['flow_days_total']} 日)")
    # 直近確定月（流量あり）と2023-05のサマリーを表示
    for target in ("2015-05", "2016-06", "2019-07", "2023-05", m["latest_flow_ym"]):
        rec = next((r for r in payload["monthly"] if r["ym"] == target), None)
        if not rec:
            continue
        print(f"\n  [{target}] sub_h3={rec['sub_h3']}億, byp_h3={rec['byp_h3']}億, air_cs={rec['air_cs']}億")
        for nuc in ("Cs-137", "全β", "H-3"):
            c = rec["cnic"].get(nuc, {})
            v = rec["vor"].get(nuc, {})
            d = rec["drain"].get(nuc, {})
            o = rec["other"].get(nuc, {})
            print(
                f"    {nuc:6s}: CNIC={c.get('lo')}~{c.get('hi')}億 | Vor={v.get('min')}~{v.get('max')}億 | "
                f"排水路(港内)={d.get('in_min')}~{d.get('in_max')}億 | その他逆算(Vor)={o.get('vor_min')}~{o.get('vor_max')}億"
            )


if __name__ == "__main__":
    main()
