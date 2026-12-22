# -*- coding: utf-8 -*-
"""
福島第一 構内排水路 流量（m³/秒）＋確定分析結果 週次PDF取得・解析モジュール

東京電力「福島第一原子力発電所構内排水路のサンプリングデータ」の毎週火曜公表PDF
（2015年5月〜最新。火曜欠番・祝日振替時は前後日も自動探索）から、
各排水路（A・物揚場・K・C・BC・D・5・6号機）の日次確定流量（m³/秒）および
併記された分析値（全β・H-3・Cs-134・Cs-137）を抽出・キャッシュする。

出力: cache/parsed_drain_flow.json（data/parsed_drain_flow.json と同期）
"""
import argparse
import datetime as dt
import io
import json
import re
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import pdfplumber
import requests

BASE = "https://www.tepco.co.jp"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) fukushima-drain-flow/1.0"}
TOOL_DIR = Path(__file__).resolve().parent
CACHE_DIR = TOOL_DIR / "cache"
OUT_JSON = CACHE_DIR / "parsed_drain_flow.json"
BASELINE_JSON = TOOL_DIR / "data" / "parsed_drain_flow.json"

OLD_FOLDERS = ["images", "images1", "images2", "images3", "images4", "images5", "images6"]


def nfkc(s: str) -> str:
    return unicodedata.normalize("NFKC", s or "").strip()


def norm_channel(raw: str) -> str | None:
    s = re.sub(r"\s+", "", nfkc(raw))
    if not s:
        return None
    if re.search(r"5[,・、]?6号機排水路", s):
        return "5・6号機排水路"
    if "BC排水路" in s:
        return "BC排水路"
    if "物揚場" in s:
        return "物揚場排水路"
    for ch in ("K", "A", "C", "D"):
        if re.search(rf"(?<![A-Z]){ch}排水路", s):
            return f"{ch}排水路"
    return None


def parse_flow_val(raw: str) -> float | None:
    s = nfkc(raw).replace(",", "")
    s = re.sub(r"[※*†‡\(\)（）].*$", "", s).strip()
    if not s or any(k in s for k in ("解析中", "欠測", "採取中止", "未実施", "測定対象外")):
        return None
    if s in ("-", "－", "―", "‐", "—"):
        return None
    m = re.match(r"^([0-9]+(?:\.[0-9]+)?(?:[Ee][+\-]?\d+)?)$", s)
    if not m:
        return None
    v = float(m.group(1))
    # 異常値ガード（排水路流量は通常 0〜5 m³/s 程度、豪雨でも 20 m³/s 未満）
    if v < 0 or v > 50:
        return None
    return float(f"{v:.5g}")


def parse_nuc_val(raw: str):
    s = nfkc(raw).replace(",", "")
    s = re.sub(r"[※*†‡].*$", "", s).strip()
    if not s or s in ("-", "－", "―", "‐", "—", "分析中", "解析中", "欠測", "採取中止", "未実施"):
        return None
    if s.upper() == "ND":
        return "ND"
    m = re.match(r"^(?:<|＜|ND\()\s*([0-9]+(?:\.[0-9]+)?(?:[Ee][+\-]?\d+)?)\)?$", s, re.I)
    if m:
        v = float(m.group(1))
        return f"<{float(f'{v:.3g}')}"
    m2 = re.match(r"^([0-9]+(?:\.[0-9]+)?(?:[Ee][+\-]?\d+)?)$", s)
    if m2:
        v = float(m2.group(1))
        return float(f"{v:.4g}")
    return None


def parse_rain_val(raw: str) -> float | None:
    m = re.match(r"^(\d+(?:\.\d+)?)$", nfkc(raw))
    return float(m.group(1)) if m and float(m.group(1)) < 1000 else None


def resolve_md_date(mo: int, da: int, pub_date: dt.date) -> str | None:
    # 1月公表のPDFに前年12月の採取日が載るケースを正しく年補正
    y = pub_date.year
    if mo > pub_date.month + 1:
        y -= 1
    try:
        return dt.date(y, mo, da).isoformat()
    except ValueError:
        return None


# 文字コード表が欠けたPDF（2025-12-30公表分）は、文字が書体内の番号 (cid:N) のまま出てくる。
# 見出し「採取地点」の番号が一致する同じ書体のときだけ、英数字は番号+29、和文は下の表で戻す。
CID_MARK = "(cid:3132)(cid:2564)(cid:2505)(cid:2593)"
CID_CHARS = {3132: "採", 2564: "取", 2505: "地", 2593: "点", 2473: "日", 2510: "時", 3083: "降", 3458: "雨", 2916: "量",
             2804: "流", 2855: "秒", 2552: "全", 803: "β", 3454: "排", 2615: "水", 2908: "路", 2655: "物", 3664: "揚",
             2499: "場", 3200: "号", 2563: "機", 1589: "―", 1602: "（", 1603: "）", 1627: "＜"}


def decode_cid(s: str | None) -> str | None:
    def one(m):
        n = int(m.group(1))
        return chr(n + 29) if 3 <= n <= 97 else CID_CHARS.get(n, m.group(0))
    return re.sub(r"\(cid:(\d+)\)", one, s) if s else s


def parse_flow_pdf_bytes(pdf_bytes: bytes, pub_date: dt.date) -> list[tuple[str, str, dict]]:
    """
    PDFバイト列から確定流量を含む日次レコードを抽出する。
    PDFとして開けないときは例外を出す（「流量の表が無い」と区別するため）。
    返り値: [(date_iso, channel_name, {'flow': float, 'Cs-134': ..., 'Cs-137': ..., '全β': ..., 'H-3': ...})]
    """
    out = []
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        for pg in pdf.pages:
            txt = pg.extract_text() or ""
            garbled = CID_MARK in txt
            if "流量" not in nfkc(decode_cid(txt) if garbled else txt):
                continue
            tables = pg.extract_tables() or []
            if garbled:
                tables = [[[decode_cid(c) for c in r] for r in tb] for tb in tables]
            for tb in tables:
                if not tb or len(tb) < 3:
                    continue
                # Format B (2020年後半〜現在): 縦持ちテーブル（先頭行に「採取地点」「採取日時」「流量」）
                hdr0 = " ".join(nfkc(c or "") for c in tb[0])
                hdr1 = " ".join(nfkc(c or "") for c in tb[1]) if len(tb) > 1 else ""
                if ("採取地点" in hdr0 or "採取日時" in hdr0) and "流量" in (hdr0 + " " + hdr1):
                    # 列位置を特定
                    col_ch, col_dt, col_fl = 0, 1, None
                    col_beta = col_h3 = col_cs134 = col_cs137 = col_rain = None
                    ncols = max(len(r) for r in tb[:2])
                    for ci in range(ncols):
                        h_top = nfkc(tb[0][ci] if ci < len(tb[0]) else "")
                        h_sub = nfkc(tb[1][ci] if (len(tb) > 1 and ci < len(tb[1])) else "")
                        h_all = (h_top + " " + h_sub).replace("\n", "")
                        if "採取地点" in h_all:
                            col_ch = ci
                        elif "採取日時" in h_all:
                            col_dt = ci
                        elif "流量" in h_all:
                            col_fl = ci
                        elif "降水量" in h_all or "降雨量" in h_all:
                            col_rain = ci
                        elif "全β" in h_all:
                            col_beta = ci
                        elif "H-3" in h_all or "3H" in h_all or "トリチウム" in h_all:
                            col_h3 = ci
                        elif "Cs-134" in h_all:
                            col_cs134 = ci
                        elif "Cs-137" in h_all:
                            col_cs137 = ci
                    if col_fl is None:
                        continue
                    cur_ch = None
                    for row in tb[2:]:
                        if len(row) <= col_fl:
                            continue
                        ch_raw = nfkc(row[col_ch] if col_ch < len(row) else "")
                        if ch_raw:
                            ch_norm = norm_channel(ch_raw)
                            if ch_norm:
                                cur_ch = ch_norm
                        if not cur_ch:
                            continue
                        dt_raw = nfkc(row[col_dt] if col_dt < len(row) else "")
                        m_d = re.search(r"(\d{4})[/\-](\d{1,2})[/\-](\d{1,2})", dt_raw)
                        if not m_d:
                            continue
                        try:
                            d_iso = dt.date(int(m_d.group(1)), int(m_d.group(2)), int(m_d.group(3))).isoformat()
                        except ValueError:
                            continue
                        fl = parse_flow_val(row[col_fl] if col_fl < len(row) else "")
                        if fl is None:
                            continue
                        rec = {"flow": fl}
                        for key, ci in (("全β", col_beta), ("H-3", col_h3), ("Cs-134", col_cs134), ("Cs-137", col_cs137)):
                            if ci is not None and ci < len(row):
                                v = parse_nuc_val(row[ci])
                                if v is not None:
                                    rec[key] = v
                        mm = parse_rain_val(row[col_rain]) if col_rain is not None else None
                        if mm is not None:
                            rec["rain"] = [mm, f"{pub_date:%y%m%d}"]
                        out.append((d_iso, cur_ch, rec))
                    continue

                # Format A (2015〜2020年頃): 横持ちテーブル（行に「流量(m3/秒)」「採取日」等）
                row_labels = [nfkc(r[0] if r else "").replace("\n", "") for r in tb]
                i_flow = next((i for i, l in enumerate(row_labels) if "流量" in l), None)
                if i_flow is None:
                    continue
                # 排水路名が入っている行（通常 row 0）と 採取日行（row 0 or 1）を特定
                i_date = next((i for i, r in enumerate(tb[:3]) if any(re.search(r"\d{1,2}月\d{1,2}日", nfkc(c or "")) for c in r[1:])), None)
                if i_date is None:
                    continue
                # 各列に対応する排水路名を直前（row 0）から前方補完
                ch_row_idx = 0 if i_date > 0 else 0
                col_ch_map = {}
                cur_ch = None
                for ci in range(1, len(tb[ch_row_idx])):
                    c_txt = nfkc(tb[ch_row_idx][ci] or "")
                    if c_txt:
                        cn = norm_channel(c_txt)
                        if cn:
                            cur_ch = cn
                    if cur_ch:
                        col_ch_map[ci] = cur_ch
                if not col_ch_map:
                    continue

                i_cs134 = next((i for i, l in enumerate(row_labels) if "Cs-134" in l), None)
                i_cs137 = next((i for i, l in enumerate(row_labels) if "Cs-137" in l), None)
                i_beta = next((i for i, l in enumerate(row_labels) if "全β" in l), None)
                i_h3 = next((i for i, l in enumerate(row_labels) if "H-3" in l or "3H" in l or "トリチウム" in l), None)

                for ci, ch_name in col_ch_map.items():
                    if ci >= len(tb[i_date]) or ci >= len(tb[i_flow]):
                        continue
                    dm = re.search(r"(\d{1,2})月(\d{1,2})日", nfkc(tb[i_date][ci] or ""))
                    if not dm:
                        continue
                    d_iso = resolve_md_date(int(dm.group(1)), int(dm.group(2)), pub_date)
                    if not d_iso:
                        continue
                    fl = parse_flow_val(tb[i_flow][ci] or "")
                    if fl is None:
                        continue
                    rec = {"flow": fl}
                    for key, ri in (("Cs-134", i_cs134), ("Cs-137", i_cs137), ("全β", i_beta), ("H-3", i_h3)):
                        if ri is not None and ci < len(tb[ri]):
                            v = parse_nuc_val(tb[ri][ci] or "")
                            if v is not None:
                                rec[key] = v
                    out.append((d_iso, ch_name, rec))
    return out


def candidate_urls_for_date(d: dt.date) -> list[str]:
    if d >= dt.date(2018, 9, 1):
        q = (d.month - 1) // 3 + 1
        return [f"{BASE}/decommission/data/analysis/pdf_csv/{d.year}/{q}q/drainage_{d:%y%m%d}-j.pdf"]
    # 旧URL: 四半期に応じて可能性が高い images{k} を優先順で試す
    q = (d.month - 1) // 3 + 1
    preferred = []
    if d.year == 2015:
        preferred = ["images", "images1", "images2", "images3", "images4", "images5", "images6"]
    else:
        q_map = {1: "images1", 2: "images2", 3: "images3", 4: "images4"}
        p0 = q_map.get(q, "images")
        preferred = [p0] + [f for f in OLD_FOLDERS if f != p0]
    return [f"{BASE}/nu/fukushima-np/f1/smp/{d.year}/{fo}/drainage_{d:%y%m%d}-j.pdf" for fo in preferred]


NET = []   # 通信の結果。True=返事あり（404を含む） / False=失敗


def blocked() -> bool:
    """一度も返事が無いまま失敗が続く＝接続を拒否されている。残りの週は試さない。"""
    return len(NET) >= 12 and not any(NET)


def fetch_week_flow(tue: dt.date) -> tuple[str, list[tuple[str, str, dict]], bool]:
    """
    指定火曜（祝日等による振替時は水・月・木・金）の排水路PDFを取得し、確定流量を抽出する。
    返り値: (tue_iso, extracted_records, 確定)
    確定 = 候補日のすべてで「404」か「読めたPDF」の返事を得た。一つでも取得に失敗したら False（次回取り直す）
    """
    sess = requests.Session()
    sess.headers.update(UA)
    offsets = (0, 1, -1, 2, -2)
    answered = failed = False
    for off in offsets:
        d = tue + dt.timedelta(days=off)
        if d > dt.date.today():
            continue
        for url in candidate_urls_for_date(d):
            for attempt in range(3):
                if blocked():
                    return (tue.isoformat(), [], False)
                try:
                    time.sleep(0.08)
                    r = sess.get(url, timeout=20)
                    if r.status_code == 404:
                        NET.append(True)
                        answered = True
                        break
                    r.raise_for_status()
                    if r.content[:5] != b"%PDF-":
                        # Akamai ブロック等の可能性
                        NET.append(False)
                        time.sleep(2.0 * (attempt + 1))
                        continue
                    NET.append(True)
                    recs = parse_flow_pdf_bytes(r.content, d)
                    answered = True
                    if recs:
                        return (tue.isoformat(), recs, True)
                    # この日は速報のみで確定流量テーブル無し → 次の候補日へ
                    break
                except requests.RequestException:
                    NET.append(False)
                    if attempt < 2:
                        time.sleep(1.5 * (attempt + 1))
                except Exception:   # 壊れたPDF
                    if attempt < 2:
                        time.sleep(1.5 * (attempt + 1))
            else:
                failed = True
    return (tue.isoformat(), [], answered and not failed)


def week_days(tue_iso: str) -> list[str]:
    """その週のPDFに載る採取日（公表火曜の18〜12日前）"""
    t = dt.date.fromisoformat(tue_iso)
    return [(t - dt.timedelta(days=k)).isoformat() for k in range(18, 11, -1)]


def empty_weeks(fetched, records: dict, rain: dict) -> set[str]:
    """取得済みとされているのに中身が無い週。以前の取得失敗が「取得済み」と記録されたもの。"""
    have = {d for m in records.values() for d in m}
    ref = TOOL_DIR / "mono-rain.json"
    wet = set(rain) | set(json.loads(ref.read_text(encoding="utf-8")) if ref.exists() else {})
    return {w for w in fetched
            if not have.intersection(week_days(w)) or (w >= "2021-04-20" and not wet.intersection(week_days(w)))}


def load_existing() -> dict:
    for p in (OUT_JSON, BASELINE_JSON):
        if p.exists() and p.stat().st_size > 100:
            try:
                return json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                pass
    return {"updated_at": "", "fetched_weeks": [], "records": {}}


def main():
    ap = argparse.ArgumentParser(description="福島第一 構内排水路 確定流量PDF取得・解析")
    ap.add_argument("--offline", action="store_true", help="ネットワーク取得せず既存キャッシュのみ確認")
    ap.add_argument("--start", default="2015-05-05", help="開始火曜（YYYY-MM-DD）")
    ap.add_argument("--workers", type=int, default=6, help="並列ワーカー数")
    args = ap.parse_args()

    state = load_existing()
    fetched_weeks = set(state.get("fetched_weeks", []))
    rain = state.get("rain", {})        # date_iso -> [構内雨量mm, 週報YYMMDD]
    records = state.get("records", {})  # channel -> {date_iso: [flow, cs134, cs137, beta, h3]}

    if args.offline:
        if not OUT_JSON.exists() and BASELINE_JSON.exists():
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            OUT_JSON.write_bytes(BASELINE_JSON.read_bytes())
        tot = sum(len(v) for v in records.values())
        print(f"[offline] 排水路流量キャッシュ: {len(fetched_weeks)} 週 / {tot:,} 件")
        return

    today = dt.date.today()
    d = dt.date.fromisoformat(args.start)
    # 火曜日に揃える
    while d.weekday() != 1:
        d += dt.timedelta(days=1)

    all_tuesdays = []
    while d <= today:
        all_tuesdays.append(d)
        d += dt.timedelta(days=7)

    # 未取得週＋直近2週（遅延反映対策）を対象にする
    recent_cutoff = (today - dt.timedelta(days=21)).isoformat()
    checked = set(state.get("checked_empty", []))   # 取り直しても流量の表が無いと確かめた週
    redo = empty_weeks(fetched_weeks, records, rain) - checked
    if redo:
        print(f"中身の無い {len(redo)} 週を取り直します")
    todo = [t for t in all_tuesdays
            if t.isoformat() not in fetched_weeks or t.isoformat() >= recent_cutoff or t.isoformat() in redo]

    if not todo:
        tot = sum(len(v) for v in records.values())
        print(f"排水路流量: 新規週なし（既存 {len(fetched_weeks)} 週 / {tot:,} 件）")
        return

    print(f"排水路確定流量PDFを取得中: 対象 {len(todo)} 週（既存 {len(fetched_weeks)} 週）...")
    ok_weeks = 0
    net_ok_cnt = 0
    bad_weeks = []
    new_rows = 0

    def merge_recs(recs):
        nonlocal new_rows
        for d_iso, ch, rec in recs:
            if rec.get("rain"):
                rain[d_iso] = rec["rain"]
            ch_map = records.setdefault(ch, {})
            prev = ch_map.get(d_iso, [None, None, None, None, None])
            # [flow, cs134, cs137, beta, h3]
            if rec.get("flow") is not None:
                prev[0] = rec["flow"]
            for idx, k in ((1, "Cs-134"), (2, "Cs-137"), (3, "全β"), (4, "H-3")):
                if rec.get(k) is not None and prev[idx] is None:
                    prev[idx] = rec[k]
            if d_iso not in ch_map:
                new_rows += 1
            ch_map[d_iso] = prev

    def save_state():
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        # 日付順で整列
        sorted_recs = {ch: dict(sorted(m.items())) for ch, m in sorted(records.items())}
        payload = {
            "updated_at": dt.datetime.now().isoformat(timespec="seconds"),
            "fetched_weeks": sorted(fetched_weeks),
            "checked_empty": sorted(checked),
            "rain": dict(sorted(rain.items())),
            "records": sorted_recs,
        }
        OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = {ex.submit(fetch_week_flow, t): t for t in todo}
        done_cnt = 0
        for fut in as_completed(futs):
            done_cnt += 1
            tue_iso, recs, net_ok = fut.result()
            if net_ok:
                net_ok_cnt += 1
            else:
                bad_weeks.append(tue_iso)
            if recs:
                ok_weeks += 1
                merge_recs(recs)
                fetched_weeks.add(tue_iso)
                if tue_iso in redo:
                    checked.add(tue_iso)
            elif net_ok and tue_iso < recent_cutoff:
                # 過去週で確定取得したが流量テーブルが無かった場合も記録（再試行ループ防止）
                fetched_weeks.add(tue_iso)
                checked.add(tue_iso)
            if done_cnt % 50 == 0 or done_cnt == len(todo):
                print(f"  進捗: {done_cnt}/{len(todo)} 週 (流量抽出成功 {ok_weeks} 週, 新規 {new_rows:,} 日・地点)")
                if net_ok_cnt > 0:
                    save_state()

    if net_ok_cnt == 0 and BASELINE_JSON.exists():
        print("東電排水路PDFへ到達不可のため既存ベースラインを保持します。")
        if not OUT_JSON.exists():
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            OUT_JSON.write_bytes(BASELINE_JSON.read_bytes())
        raise SystemExit(1)

    save_state()
    tot = sum(len(v) for v in records.values())
    print(f"完了: {OUT_JSON} ({OUT_JSON.stat().st_size / 1024:.0f} KB, 計 {len(fetched_weeks)} 週 / {tot:,} 日・地点)")
    for ch, m in sorted(records.items()):
        ds = sorted(m.keys())
        print(f"  {ch:10s}: {len(ds):4d} 日 ({ds[0]}〜{ds[-1]})")
    if bad_weeks:
        print(f"⚠ {len(bad_weeks)} 週を取得できませんでした（次回取り直します）: {', '.join(sorted(bad_weeks)[:5])}")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
