# -*- coding: utf-8 -*-
"""
福島第一 タービン建屋東側 護岸地下水観測孔・港湾内外海水 過去データ（2013年7月〜2019年11月）取得スクリプト

東電アーカイブの毎日公表PDF `2tb-east_YYMMDDxx-j.pdf`（全約2,150日分）を
PyMuPDF のセル座標＋文字X座標ソートで高速・高精度に解析し、
`cache/parsed_2tb_history.json` へ保存する。
"""
import argparse
import datetime as dt
import json
import re
import tempfile
import time
import unicodedata
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import urljoin

import pymupdf
import requests

TOOL_DIR = Path(__file__).resolve().parent
CACHE_DIR = TOOL_DIR / "cache"
OUT_JSON = CACHE_DIR / "parsed_2tb_history.json"
URL_CACHE = CACHE_DIR / "2tb_urls.json"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) fukushima-2tb-history/1.0"}


def nfkc(s: str) -> str:
    return unicodedata.normalize("NFKC", s or "").strip()


def _cluster_coords(vals: list[float], tol: float = 2.5) -> list[float]:
    if not vals:
        return []
    vals = sorted(vals)
    out = [vals[0]]
    for v in vals[1:]:
        if v - out[-1] > tol:
            out.append(v)
    return out


def extract_table_xsorted(pg) -> list[list[list[str]]]:
    """
    pg.get_drawings() の罫線座標 + bisect だけで表セルを O(chars log N) で高速再構成する。
    pg.find_tables() (15〜45秒/PDF) を使わないため ~0.03秒/PDF（約1,000倍高速）で動作し、
    文字X座標ソートにより小数点ズレも完全に防ぐ。
    """
    from bisect import bisect_right

    mat = pg.rotation_matrix
    h_segs = []  # (y, x0, x1)
    v_segs = []  # (x, y0, y1)
    for dr in pg.get_drawings():
        for it in dr.get("items", ()):
            op = it[0]
            if op == "l":
                p1, p2 = it[1] * mat, it[2] * mat
                if abs(p1.y - p2.y) <= 1.5 and abs(p1.x - p2.x) >= 15:
                    h_segs.append(((p1.y + p2.y) * 0.5, min(p1.x, p2.x), max(p1.x, p2.x)))
                elif abs(p1.x - p2.x) <= 1.5 and abs(p1.y - p2.y) >= 8:
                    v_segs.append(((p1.x + p2.x) * 0.5, min(p1.y, p2.y), max(p1.y, p2.y)))
            elif op == "re":
                rr = pymupdf.Rect(it[1]) * mat
                if rr.width >= 15 and rr.height <= 2.5:
                    h_segs.append(((rr.y0 + rr.y1) * 0.5, rr.x0, rr.x1))
                elif rr.height >= 8 and rr.width <= 2.5:
                    v_segs.append(((rr.x0 + rr.x1) * 0.5, rr.y0, rr.y1))
                elif rr.width >= 15 and rr.height >= 8:
                    h_segs.append((rr.y0, rr.x0, rr.x1))
                    h_segs.append((rr.y1, rr.x0, rr.x1))
                    v_segs.append((rr.x0, rr.y0, rr.y1))
                    v_segs.append((rr.x1, rr.y0, rr.y1))

    if len(h_segs) < 4 or len(v_segs) < 3:
        return []

    # 垂直線分の y 範囲を結合して上下に並んだ表ブロックを分離
    v_intervals = sorted((y0, y1) for _, y0, y1 in v_segs if (y1 - y0) >= 8)
    blocks = []
    for y0, y1 in v_intervals:
        if blocks and y0 <= blocks[-1][1] + 6.0:
            blocks[-1] = (blocks[-1][0], max(blocks[-1][1], y1))
        else:
            blocks.append((y0, y1))
    blocks = [(by0, by1) for by0, by1 in blocks if (by1 - by0) >= 40]
    if not blocks:
        return []

    raw = pg.get_text("rawdict")
    chars = []  # (cx, cy, ch)
    for blk in raw.get("blocks", []):
        if blk.get("type") != 0:
            continue
        for ln in blk.get("lines", []):
            for sp in ln.get("spans", []):
                for c in sp.get("chars", []):
                    ch = c.get("c", "")
                    if not ch or ch.isspace():
                        continue
                    r0 = pymupdf.Rect(c["bbox"]) * mat
                    chars.append(((r0.x0 + r0.x1) * 0.5, (r0.y0 + r0.y1) * 0.5, ch))

    out_tables = []
    for by0, by1 in blocks:
        # この表ブロック内の水平・垂直罫線座標をクラスタリング
        xs = _cluster_coords([x for x, y0, y1 in v_segs if y0 >= by0 - 3 and y1 <= by1 + 3], tol=3.0)
        ys = _cluster_coords([y for y, x0, x1 in h_segs if by0 - 3 <= y <= by1 + 3 and (x1 - x0) >= 25], tol=3.0)
        if len(xs) < 3 or len(ys) < 4:
            continue
        nrows = len(ys) - 1
        ncols = len(xs) - 1
        grid = [[[] for _ in range(ncols)] for _ in range(nrows)]
        for cx, cy, ch in chars:
            if cy < ys[0] - 1 or cy > ys[-1] + 1 or cx < xs[0] - 1 or cx > xs[-1] + 1:
                continue
            ri = bisect_right(ys, cy) - 1
            ci = bisect_right(xs, cx) - 1
            if 0 <= ri < nrows and 0 <= ci < ncols:
                grid[ri][ci].append((cx, cy, ch))

        rows_out = []
        for ri in range(nrows):
            r_texts = []
            for ci in range(ncols):
                in_c = grid[ri][ci]
                if not in_c:
                    r_texts.append("")
                    continue
                in_c.sort(key=lambda t: t[1])
                lines = []
                cur_line = [in_c[0]]
                for item in in_c[1:]:
                    if abs(item[1] - cur_line[-1][1]) <= 4.5:
                        cur_line.append(item)
                    else:
                        lines.append(cur_line)
                        cur_line = [item]
                lines.append(cur_line)
                txt = "".join("".join(ch for _, _, ch in sorted(ln, key=lambda t: t[0])) for ln in lines)
                r_texts.append(nfkc(txt))
            rows_out.append(r_texts)
        out_tables.append(rows_out)
    return out_tables


def parse_val(raw: str):
    """'ND(0.67)' -> '<0.67', '4.5' -> 4.5, '1.2×10^3' / '1,200' -> float"""
    s = nfkc(raw)
    if not s or s in ("-", "－", "―", "ー") or any(k in s for k in ("分析中", "解析中", "欠測", "採取中止", "未実施", "廃止", "採取せず")):
        return None
    # 注記番号（※1, ＊1, *1, (注) 等）を確実に除去（*1の「1」が残って10倍+1になる誤読を防止）
    s = re.sub(r"[※＊*]+[\d,]*|\(注\)|（注）", "", s).strip()
    if s.upper() == "ND":
        return "ND"
    m = re.match(r"^(?:ND\(|<)\s*([\d.,]+(?:[Ee][+-]?\d+)?)\)?$", s, re.I)
    if m:
        try:
            v = float(m.group(1).replace(",", ""))
            return f"<{float(f'{v:.3g}')}"
        except ValueError:
            return None
    # 科学表記 '1.2×103' 等にも対応
    m_sci = re.match(r"^([\d.]+)\s*[×x]\s*10\^?([+-]?\d+)$", s, re.I)
    if m_sci:
        try:
            v = float(m_sci.group(1)) * (10 ** int(m_sci.group(2)))
            return float(f"{v:.4g}")
        except ValueError:
            return None
    m_num = re.match(r"^([\d,]+(?:\.\d+)?(?:[Ee][+-]?\d+)?)$", s)
    if m_num:
        try:
            v = float(m_num.group(1).replace(",", ""))
            return float(f"{v:.4g}")
        except ValueError:
            return None
    return None


def parse_md(raw: str, pub_date: dt.date) -> str | None:
    s = nfkc(raw)
    # 「9月30日」が列の境目で切れた「9月3」を 9/3 と読まないよう、月日の表記は「日」まで求める
    m = re.search(r"(?:(\d{4})[年/])?(\d{1,2})(?:/|月(?=\d{1,2}日))(\d{1,2})", s)
    if not m:
        return None
    mo, da = int(m.group(2)), int(m.group(3))
    if m.group(1):
        yr = int(m.group(1))
    else:
        yr = pub_date.year
        if mo > pub_date.month + 1:
            yr -= 1
    try:
        d = dt.date(yr, mo, da)
        if d > pub_date + dt.timedelta(days=2):
            d = dt.date(yr - 1, mo, da)
        return d.isoformat()
    except ValueError:
        return None


def map_header_to_station(hdr: str) -> tuple[str, str] | None:
    """列ヘッダ文字列 -> (media, station_id)"""
    h = re.sub(r"\s+", "", nfkc(hdr))
    if not h or any(k in h for k in ("告示濃度", "WHO", "ガイドライン", "ウェルポイント", "改修ウェル", "汲み上げ")):
        return None
    # 1. 護岸地下水観測孔
    m_w = re.search(r"No\.?([0-3](?:-\d+[A-Z]?){0,2})(?!\d)", h, re.I)
    if m_w and ("観測孔" in h or "No." in h or "No" in h):
        return ("well", f"well_No.{m_w.group(1).upper()}")
    # 2. 海水（港湾内外・防波堤先端・遮水壁前・放水口）
    rules = [
        ("port_mouth_ne",   r"港湾口北東"),
        ("port_mouth_se",   r"港湾口南東"),
        ("port_mouth_e",    r"港湾口東"),
        ("port_mouth",      r"港湾口"),
        ("port_north_bw",   r"北防波堤北"),
        ("port_south_bw",   r"南防波堤南"),
        ("port_in_east",    r"港湾内東"),
        ("port_in_west",    r"港湾内西"),
        ("port_in_north",   r"港湾内北"),
        ("port_in_south",   r"港湾内南"),
        ("port_center",     r"港湾中央"),
        ("port_mono",       r"物揚場"),
        ("port_14_north",   r"1.?4号機?取水口内?北|東波除堤北"),
        ("port_14_south",   r"1.?4号機?取水口内?南|南側遮水壁前"),
        ("port_u1_wall",    r"1号機?取水口.*遮水壁|1号機?取水口$"),
        ("port_u2_wall",    r"2号機?取水口.*遮水壁|2号機?取水口$"),
        ("port_u34_between", r"3,?4号機?取水口間"),
        ("port_6_in",       r"6号機?取水口"),
        ("port_5_in",       r"5号機?取水口"),
        ("T-1",             r"5,?6号機?放水口北|T-1"),
        ("T-2",             r"南放水口|T-2"),
    ]
    for sid, pat in rules:
        if re.search(pat, h):
            return ("seawater", sid)
    return None


def parse_2tb_pdf(pdf_bytes: bytes, pub_date: dt.date) -> list[tuple[str, str, str, dict]]:
    """
    2tb-east PDF 1本を解析し、[(media, sid, date_iso, {nuc: val}), ...] を返す。
    過去最高値一覧ページ（「採取日」行が存在しないページ）は自動でスキップ。
    """
    out = []
    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    try:
        for pg in doc:
            txt = nfkc(pg.get_text())
            if "採取日" not in txt or "Cs-134" not in txt:
                continue
            tables = extract_table_xsorted(pg)
            for rows in tables:
                if len(rows) < 4:
                    continue
                # 1つの表の中に上下2段（No.0-1..1-17 と No.2..3-5）が入っている場合があるため、
                # 「採取日」行をすべて見つけて各ブロックを個別に解析する
                date_row_idxs = []
                for ri, row in enumerate(rows):
                    if any("採取日" in c for c in row[:3]):
                        date_row_idxs.append(ri)
                if not date_row_idxs:
                    continue

                for bi, dr_i in enumerate(date_row_idxs):
                    end_i = date_row_idxs[bi + 1] if bi + 1 < len(date_row_idxs) else len(rows)
                    # ヘッダは dr_i の直前 1〜3 行を結合して取得
                    hdr_start = max(0 if bi == 0 else date_row_idxs[bi - 1] + 5, dr_i - 3)
                    ncols = len(rows[dr_i])
                    col_st = {}
                    for ci in range(ncols):
                        hdr_txt = "".join(rows[r][ci] for r in range(hdr_start, dr_i) if ci < len(rows[r]))
                        st = map_header_to_station(hdr_txt)
                        if st:
                            col_st[ci] = st
                    if not col_st:
                        continue

                    # 採取日行
                    col_date = {}
                    for ci in col_st:
                        d_iso = parse_md(rows[dr_i][ci], pub_date)
                        if d_iso:
                            col_date[ci] = d_iso
                    if not col_date:
                        continue

                    # 核種行（dr_i+1 .. end_i-1）
                    nuc_rows = {}
                    for ri in range(dr_i + 1, end_i):
                        lbl = "".join(rows[ri][:2])
                        if "Cs-134" in lbl:
                            nuc_rows["Cs-134"] = ri
                        elif "Cs-137" in lbl:
                            nuc_rows["Cs-137"] = ri
                        elif "全β" in lbl:
                            nuc_rows["全β"] = ri
                        elif "H-3" in lbl:
                            nuc_rows["H-3"] = ri
                        elif "Sr-90" in lbl:
                            nuc_rows["Sr-90"] = ri

                    for ci, d_iso in col_date.items():
                        med, sid = col_st[ci]
                        vals = {}
                        for nk, ri in nuc_rows.items():
                            if ci < len(rows[ri]):
                                v = parse_val(rows[ri][ci])
                                if v is not None:
                                    vals[nk] = v
                        if vals:
                            out.append((med, sid, d_iso, vals))
    finally:
        doc.close()
    return out


def discover_2tb_urls(start_ym=(2013, 7), end_ym=(2019, 11)) -> list[tuple[dt.date, str]]:
    """2013/7〜2019/11 の全 2tb-east PDF を収集し、同日の最新リビジョンを日付順で返す。"""
    if URL_CACHE.exists():
        raw = json.loads(URL_CACHE.read_text(encoding="utf-8"))
        return [(dt.date.fromisoformat(d), u) for d, u in raw]

    months = []
    for y in range(start_ym[0], end_ym[0] + 1):
        for m in range(1, 13):
            if (y, m) < start_ym or (y, m) > end_ym:
                continue
            if (y, m) <= (2018, 7):
                u = f"https://www.tepco.co.jp/nu/fukushima-np/f1/smp/{y}/index{m:02d}-j.html"
            else:
                u = f"https://www.tepco.co.jp/decommission/data/analysis/archive/{y}/{y}{m:02d}-j.html"
            months.append(u)

    def fetch_m(u):
        try:
            r = requests.get(u, headers=UA, timeout=20)
            if r.status_code != 200:
                return []
            return [urljoin(u, h) for h in re.findall(r'href="([^"]*2tb-east_\d{6,8}[^"]*\.pdf)"', r.text, re.I)]
        except Exception:
            return []

    with ThreadPoolExecutor(max_workers=6) as ex:
        found = [u for sub in ex.map(fetch_m, months) for u in sub]

    # 同日に複数リビジョン(01,02,...)がある場合はすべて保持し、公表日・ファイル名昇順で適用（後が上書き）
    items = []
    for u in sorted(set(found)):
        m = re.search(r"2tb-east_(\d{2})(\d{2})(\d{2})", u)
        if not m:
            continue
        try:
            pub = dt.date(2000 + int(m.group(1)), int(m.group(2)), int(m.group(3)))
            items.append((pub, u))
        except ValueError:
            continue
    items.sort()
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    URL_CACHE.write_text(json.dumps([[d.isoformat(), u] for d, u in items], ensure_ascii=False), encoding="utf-8")
    return items


_PROC_SESS = None


def _proc_worker(arg):
    """マルチプロセス用ワーカー（GILを回避し、HTTP取得＋PyMuPDF解析を全CPUコアで並列化）"""
    global _PROC_SESS
    pub, u = arg
    if _PROC_SESS is None:
        _PROC_SESS = requests.Session()
        _PROC_SESS.headers.update(UA)
    for attempt in range(3):
        try:
            time.sleep(0.04)
            r = _PROC_SESS.get(u, timeout=25)
            if r.status_code == 404:
                return (pub, u, [])
            r.raise_for_status()
            if r.content[:5] != b"%PDF-":
                time.sleep(2 * (attempt + 1))
                continue
            return (pub, u, parse_2tb_pdf(r.content, pub))
        except Exception:
            time.sleep(2 * (attempt + 1))
    return (pub, u, None)


def _merge_batch(merged, done_urls, batch):
    for pub, u, recs in sorted(batch, key=lambda x: (x[0], x[1])):
        done_urls.add(u)
        for med, sid, d_iso, vals in recs:
            cur = merged[(med, sid, d_iso)]
            for nk, nv in vals.items():
                prev = cur.get(nk)
                if prev is None:
                    cur[nk] = nv
                elif isinstance(nv, (int, float)):
                    cur[nk] = nv
                elif not isinstance(prev, (int, float)):
                    cur[nk] = nv


def run_backfill(sample_only: bool = False):
    items = discover_2tb_urls()
    print(f"発見した 2tb-east PDF: {len(items)} 件 ({items[0][0]} 〜 {items[-1][0]})", flush=True)
    if sample_only:
        picks = []
        seen_y = set()
        for pub, u in items:
            if pub.month == 6 and pub.day >= 25 and pub.year not in seen_y:
                picks.append((pub, u))
                seen_y.add(pub.year)
        for pub, u in items:
            if pub.year == 2013 and pub.month == 8 and pub.day >= 25:
                picks.insert(0, (pub, u))
                break
        for pub, u in picks:
            r = requests.get(u, headers=UA, timeout=25)
            recs = parse_2tb_pdf(r.content, pub)
            wells = [x for x in recs if x[0] == "well"]
            seas = [x for x in recs if x[0] == "seawater"]
            print(f"  {pub} ({u.split('/')[-1]}): well={len(wells)}, sea={len(seas)}", flush=True)
        return

    merged = defaultdict(dict)
    done_urls = set()
    prog_p = CACHE_DIR / "parsed_2tb_progress.json"
    if prog_p.exists():
        saved = json.loads(prog_p.read_text(encoding="utf-8"))
        done_urls = set(saved.get("done_urls", []))
        for med, sid, d_iso, vals in saved.get("records", []):
            merged[(med, sid, d_iso)].update(vals)
        print(f"途中キャッシュから再開: 完了済 {len(done_urls)}/{len(items)} PDF, 蓄積 {len(merged):,} 件", flush=True)

    todo = [(pub, u) for pub, u in items if u not in done_urls]
    print(f"今回ダウンロード・解析対象: {len(todo)} PDF (8プロセス並列) ...", flush=True)

    batch = []
    ok_cnt = fail_cnt = 0
    t0 = time.time()
    with ProcessPoolExecutor(max_workers=8) as ex:
        futs = [ex.submit(_proc_worker, it) for it in todo]
        for i, fut in enumerate(as_completed(futs), 1):
            pub, u, recs = fut.result()
            if recs is None:
                fail_cnt += 1
            else:
                ok_cnt += 1
                batch.append((pub, u, recs))
            if i % 100 == 0 or i == len(todo):
                print(f"  進捗: {i}/{len(todo)} (成功 {ok_cnt}, 失敗 {fail_cnt}, {time.time()-t0:.0f}秒)", flush=True)
            if i % 400 == 0:
                _merge_batch(merged, done_urls, batch)
                batch.clear()
                out_records = [[med, sid, d_iso, vals] for (med, sid, d_iso), vals in sorted(merged.items())]
                prog_p.write_text(json.dumps({"done_urls": sorted(done_urls), "records": out_records}, ensure_ascii=False), encoding="utf-8")

    _merge_batch(merged, done_urls, batch)
    out_records = [[med, sid, d_iso, vals] for (med, sid, d_iso), vals in sorted(merged.items())]
    prog_p.write_text(json.dumps({"done_urls": sorted(done_urls), "records": out_records}, ensure_ascii=False), encoding="utf-8")
    OUT_JSON.write_text(json.dumps({
        "updated_at": dt.datetime.now().isoformat(timespec="seconds"),
        "pdf_count": len(done_urls),
        "records": out_records,
    }, ensure_ascii=False), encoding="utf-8")

    by_m = Counter(r[0] for r in out_records)
    by_y = Counter(r[2][:4] for r in out_records)
    print(f"完了: {OUT_JSON} ({OUT_JSON.stat().st_size / 1024:.0f} KB, 計 {len(out_records):,} 件)", flush=True)
    print("  媒体別:", dict(by_m), flush=True)
    print("  年別:", dict(sorted(by_y.items())), flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--sample", action="store_true", help="各年1本のサンプル解析テストのみ実行")
    args = ap.parse_args()
    run_backfill(sample_only=args.sample)
