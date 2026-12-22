# -*- coding: utf-8 -*-
"""
福島第一 海側サンプリングポイント データ取得・集計モジュール

東京電力「日々の分析結果」CSVポータルから、海側の重要モニタリングデータを一括取得・キャッシュする：
  1. 海水（港湾内・放水口付近 T-1/T-2・3km圏内 T-A1〜A3/T-0-1〜3A・20km圏内 T-S1〜S8/T-B1〜B4等）
     出典: daily_analysis/off-site (海水) + daily_analysis/general (海水)
  2. 海底土（港湾内・20km圏内）
     出典: daily_analysis/off-site (海底土)
  3. 護岸エリア海側地下水観測孔（No.1-x / No.2-x / No.3-x 等）
     出典: daily_analysis/unit1_4 (地下水観測孔)
  4. 構内排水路（K / A / 物揚場 / C / BC / D / 5・6号機）
     出典: 既存 cache/*.csv + cache/drain_pdf_all.json（未取得時のみ取得）

出力: cache/parsed_seaside.json（統合HTMLダッシュボードおよびマップ可視化で利用）
"""
import argparse
import csv
import datetime as dt
import io
import json
import re
import time
import unicodedata
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

BASE = "https://www.tepco.co.jp"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) fukushima-seaside-updater/1.0"}
TOOL_DIR = Path(__file__).resolve().parent
CACHE_DIR = TOOL_DIR / "cache"
SEASIDE_HTML = CACHE_DIR / "seaside_html"
SEASIDE_CSV = CACHE_DIR / "seaside_csv"
OUT_JSON = CACHE_DIR / "parsed_seaside.json"

TARGETS = [
    ("off-site", {}),
    ("general", {}),
    ("unit1_4", {}),
]


def classify_section(slug: str, sec_name: str, plan_name: str = "") -> str | None:
    """年度ごとに変化する東電CSVページ見出し・分析計画名称から対象カテゴリを判定する。"""
    s = nfkc(sec_name)
    p = nfkc(plan_name)
    text = f"{s} {p}".strip()
    if not text or any(ng in text for ng in (
        "魚介", "ダスト", "浮遊じん", "焼却", "浄化槽", "絶縁油",
        "瓦礫", "がれき", "陸土", "松葉", "ほんだわら", "海藻",
        "保温材", "砂礫", "生コン", "コンクリート", "被覆工事", "浄化材",
    )):
        return None
    if slug == "off-site":
        if "海底土" in text or "海底沈積物" in text:
            return "seabed"
        if any(k in text for k in ("海水", "港湾", "放水口", "サブドレン")):
            return "seawater"
        return None
    if slug == "general":
        if "海底土" in text or "海底沈積物" in text:
            return "seabed"
        if s == "海水" or any(k in text for k in ("海水", "港湾", "取水口", "防波堤", "放水路")):
            return "seawater"
        return None
    if slug == "unit1_4":
        if "地下水観測孔" in text or "護岸地下水" in text:
            return "well"
        return None
    return None

NUC_MAP = {
    "Cs-134": ["Cs-134"],
    "Cs-137": ["Cs-137"],
    "全β": ["全β放射能", "全β", "total-β(全β線)", "全β線"],
    "H-3": ["H-3", "3H（トリチウム）", "3H(トリチウム)", "H-3(トリチウム）", "H-3（トリチウム）", "3H(トリチウム）"],
    "Sr-90": ["Sr-90"],
}


def nfkc(s: str) -> str:
    return unicodedata.normalize("NFKC", s or "").strip()


def make_session() -> requests.Session:
    s = requests.Session()
    s.headers.update(UA)
    return s


def parse_csv_val(raw: str):
    """検出値は float、検出限界未満は ('<', limit_float) ではなく dict/文字列('<1.2') を返す。"""
    s = nfkc(raw)
    if not s or s in ("-", "－", "―", "分析中", "解析中", "欠測", "採取中止", "未実施"):
        return None
    if s.upper() == "ND":
        return "ND"
    m = re.match(r"^(?:<|＜|ND\()\s*([\d.]+(?:[Ee][+-]?\d+)?)\)?$", s, re.I)
    if m:
        try:
            v = float(m.group(1))
            return f"<{float(f'{v:.3g}')}"
        except ValueError:
            return None
    try:
        v = float(s.replace(",", ""))
        return float(f"{v:.4g}")
    except ValueError:
        return None


def parse_csv_date(s: str) -> str | None:
    m = re.match(r"(\d{4})[/\-](\d{1,2})[/\-](\d{1,2})", nfkc(s))
    if not m:
        return None
    try:
        return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3))).strftime("%Y-%m-%d")
    except ValueError:
        return None


NET = []   # 通信の結果。True=返事あり（404を含む） / False=失敗


def fetch_url_cached(session: requests.Session, url: str, dest: Path, force: bool = False, offline: bool = False) -> bytes | None:
    if dest.exists() and dest.stat().st_size > 20 and (offline or not force):
        return dest.read_bytes()
    if offline:
        return None
    dest.parent.mkdir(parents=True, exist_ok=True)
    if len(NET) >= 5 and not any(NET):   # 一度も返事が無い＝接続を拒否されている。待って繰り返さない
        NET.append(False)
        return dest.read_bytes() if dest.exists() else None
    for attempt in range(4):
        try:
            time.sleep(0.12)
            r = session.get(url, timeout=30)
            if r.status_code == 404:
                NET.append(True)
                return None
            r.raise_for_status()
            if b"Access Denied" in r.content[:500]:
                time.sleep(2.5 * (attempt + 1))
                continue
            dest.write_bytes(r.content)
            NET.append(True)
            return r.content
        except requests.RequestException as exc:
            if attempt == 3 or "getaddrinfo" in str(exc) or "NameResolutionError" in str(exc):
                NET.append(False)
                return dest.read_bytes() if dest.exists() else None
            time.sleep(2.0 * (attempt + 1))
    NET.append(False)
    return None


def fy_closed(fy: int) -> dt.date:
    """fy年度のデータが出そろったとみなす日。年度末の採取分は年度が替わってから公表される。"""
    return dt.date(fy + 1, 10, 1)


def is_final(url: str, dest: Path) -> bool:
    """過年度CSVの手元の写しが、年度末分の公表が終わった後に取得したものか。"""
    m = re.search(r"/csv/(\d{4})/", url)
    if not m:
        return True
    return dt.date.fromtimestamp(dest.stat().st_mtime) >= fy_closed(int(m.group(1)))


def discover_csv_urls(offline: bool = False, start_year: int = 2015) -> list[tuple[str, str, bool]]:
    """[(csv_url, category, is_past_fy)] を返す。"""
    SEASIDE_HTML.mkdir(parents=True, exist_ok=True)
    s = make_session()
    today = dt.date.today()
    fy_now = today.year if today.month >= 4 else today.year - 1

    found = {}  # url -> (cat, past)
    for slug, sec_map in TARGETS:
        # 現行年度 index-j.html + 過去年度 YYYY-j.html
        pages = [(f"{BASE}/decommission/data/daily_analysis/{slug}/index-j.html", f"{slug}_index.html", False)]
        for fy in range(start_year, fy_now):
            pages.append((f"{BASE}/decommission/data/daily_analysis/{slug}/{fy}-j.html", f"{slug}_{fy}.html",
                          today >= fy_closed(fy)))

        for url, fname, past in pages:
            raw = fetch_url_cached(s, url, SEASIDE_HTML / fname, force=not past, offline=offline)
            if not raw:
                continue
            txt_html = raw.decode("utf-8", errors="ignore")
            cur_sec = ""
            for m_blk in re.finditer(r"<(h[234])\b[^>]*>(.*?)</\1>|<table\b.*?</table>", txt_html, flags=re.S | re.I):
                if m_blk.group(1):
                    cur_sec = nfkc(re.sub(r"<[^>]+>", " ", m_blk.group(2)))
                    continue
                tbl_html = m_blk.group(0)
                if ".csv" not in tbl_html:
                    continue
                m_plan = re.search(r"分析計画名称\s*</t[hd]>\s*<t[hd][^>]*>(.*?)</t[hd]>", tbl_html, flags=re.S | re.I)
                plan_name = nfkc(re.sub(r"<[^>]+>", " ", m_plan.group(1))) if m_plan else ""
                cat = classify_section(slug, cur_sec, plan_name)
                if not cat:
                    continue
                for h in re.findall(r'href="([^"]+\.csv)"', tbl_html):
                    abs_u = urljoin(url, h)
                    if abs_u not in found:
                        found[abs_u] = (cat, past)
                    elif not past:
                        found[abs_u] = (cat, False)

    return [(u, cat, past) for u, (cat, past) in sorted(found.items())]


def download_csvs(items: list[tuple[str, str, bool]], offline: bool = False) -> list[tuple[Path, str]]:
    SEASIDE_CSV.mkdir(parents=True, exist_ok=True)
    to_dl = []
    ready = []
    for url, cat, past in items:
        fn = re.sub(r"[^A-Za-z0-9._-]+", "_", url.split("://", 1)[-1])
        dest = SEASIDE_CSV / fn
        reuse = dest.exists() and dest.stat().st_size > 20 and (offline or (past and is_final(url, dest)))
        if reuse:
            ready.append((dest, cat))
        elif not offline:
            to_dl.append((url, dest, cat, True))

    if to_dl:
        print(f"海側サンプリングCSVをダウンロード中: {len(to_dl)} 件 ...")
        def worker(args):
            url, dest, cat, force = args
            s = make_session()
            data = fetch_url_cached(s, url, dest, force=force, offline=False)
            return (dest, cat) if data else None

        ok = 0
        with ThreadPoolExecutor(max_workers=5) as ex:
            futs = [ex.submit(worker, t) for t in to_dl]
            for i, fut in enumerate(as_completed(futs), 1):
                r = fut.result()
                if r:
                    ready.append(r)
                    ok += 1
                if i % 80 == 0 or i == len(to_dl):
                    print(f"  CSV進捗: {i}/{len(to_dl)} (成功 {ok})")
    return ready


def normalize_station(cat: str, raw_name: str) -> tuple[str, str, str] | None:
    """
    試料名称からマップ上の代表サンプリング地点 (station_id, display_name, map_group) へ正規化。
    map_group: 'port' (構内・港湾拡大図) | 'coastal' (2〜20km広域海域図) | 'well' (護岸地下水観測孔)
    """
    n = re.sub(r"\s+", "", nfkc(raw_name))
    # 中層・鉛直・ブランク等は除外。底層・下層海水は呼び出し元で row_cat='seawater_btm' として分離済み
    if any(k in n for k in ("中層", "鉛直", "ブランク", "二重", "確認用")):
        return None
    if cat == "well" and any(k in n for k in ("下層", "底層")):
        return None

    if cat == "well":
        # 護岸エリア海側地下水観測孔 No.0-x / No.1-x / No.2-x / No.3-x / No.1〜3
        m = re.search(r"No\.?([0-3](?:-\d+[A-Z]?){0,2})(?!\d)", n, re.I)
        if m:
            code = f"No.{m.group(1).upper()}"
            return (f"well_{code}", f"護岸観測孔 {code}", "well")
        return None

    # ---- 1) 港湾内・防波堤先端・取水口周辺の海水/海底土ポイント ----
    port_patterns = [
        ("port_mouth_ne",   "港湾口北東側 (T-0-1A)", r"港湾口北東側|T-0-1A"),
        ("port_mouth_se",   "港湾口南東側 (T-0-3A)", r"港湾口南東側|T-0-3A"),
        ("port_mouth_e",    "港湾口東側 (T-0-2)", r"港湾口東側|T-0-2"),
        ("port_mouth",      "港湾口（1F港湾口）", r"港湾口"),
        ("port_north_bw",   "北防波堤北側 (T-0-1)", r"北防波堤北側|北防波堤|T-0-1(?!A)"),
        ("port_south_bw",   "南防波堤南側 (T-0-3)", r"南防波堤南側|南防波堤|T-0-3(?!A)"),
        ("port_14_north",   "1〜4号機取水口内北側（東波除堤北側）", r"1.?4号機?取水口内北側|東波除堤北側"),
        ("port_14_south",   "1〜4号機取水口内南側（南側遮水壁前）", r"1.?4号機?取水口内南側|東波除堤南側|南側遮水壁前"),
        ("port_u1_wall",    "1号機取水口遮水壁前（2019/4廃止）", r"1号機?取水口.*遮水壁"),
        ("port_u2_wall",    "2号機取水口遮水壁前（2018/12廃止）", r"2号機?取水口.*遮水壁"),
        ("port_u34_between","3・4号機取水口間（旧地点）", r"3[・,、]?4号機?取水口間"),
        ("port_mono",       "物揚場前（港湾内）", r"物揚場"),
        ("port_center",     "港湾中央", r"港湾中央"),
        ("port_in_north",   "港湾内 北側", r"港湾内北側"),
        ("port_in_south",   "港湾内 南側", r"港湾内南側"),
        ("port_in_west",    "港湾内 西側", r"港湾内西側"),
        ("port_in_east",    "港湾内 東側", r"港湾内東側"),
        ("port_shikiritei", "港湾内 仕切堤南", r"仕切堤南"),
        ("port_5_in",       "5号機取水口前", r"(?<![6・,、])5号機?取水口"),
        ("port_6_in",       "6号機取水口前", r"6号機?取水口"),
    ]
    for sid, label, pat in port_patterns:
        if re.search(pat, n):
            return (sid, label, "port")

    # ---- 2) T-コード付き海域ポイント（T-1, T-2, T-A1〜A3, T-0-1〜3A, T-S1〜S8, T-B1〜B4, T-D1/D5/D9, T-3〜T-6, T-14→T-S2） ----
    m_code = re.search(r"(?:[\(（]|^|\b)(T-(?:0-[1-3]A?|A[1-3]|S[1-8]|B[1-4]|D[159]|2-1|14|[1-6]))(?:[\)）]|\b|[^0-9A-Z]|$)", n, re.I)
    code = m_code.group(1).upper() if m_code else None
    if code == "T-14":
        code = "T-S2"  # 小高区沖合3km(T-14)は2021年以降のT-S2と同一地点のため統合
    if not code:
        if "2F" in n or "福島第二" in n:
            if "北放水口" in n:
                code = "T-3"
            elif "岩沢海岸" in n and "沖合" not in n:
                code = "T-4"
            elif "沖合15km" in n:
                code = "T-6"
            else:
                return None
        elif "5,6号機放水口北側" in n or "5・6号機放水口北側" in n or "5,6放水口北側" in n or "1F北放水口" in n or re.search(r"(?:--|発電所構外)北放水口", n):
            code = "T-1"
        elif "南放水口付近" in n or "1F南放水口" in n or re.search(r"(?:--|発電所構外)南放水口", n):
            code = "T-2"
        elif "岩沢海岸" in n and "沖合" not in n:
            code = "T-4"

    coastal_labels = {
        "T-1": ("5・6号機放水口北側 (T-1)", "port"),
        "T-2": ("南放水口付近 (T-2)", "port"),
        "T-2-1": ("南放水口南側 (T-2-1)", "port"),
        "T-A1": ("放水口近傍 北 (T-A1)", "coastal"),
        "T-A2": ("放水口近傍 東 (T-A2)", "coastal"),
        "T-A3": ("放水口近傍 南 (T-A3)", "coastal"),
        "T-0-1": ("1F 3km圏内 北 (T-0-1)", "coastal"),
        "T-0-1A": ("1F 3km圏内 北東 (T-0-1A)", "coastal"),
        "T-0-2": ("1F 3km圏内 東 (T-0-2)", "coastal"),
        "T-0-3": ("1F 3km圏内 南 (T-0-3)", "coastal"),
        "T-0-3A": ("1F 3km圏内 南東 (T-0-3A)", "coastal"),
        "T-S1": ("太田川沖合1km (T-S1)", "coastal"),
        "T-S2": ("小高区沖合3km (T-S2)", "coastal"),
        "T-S3": ("請戸川沖合3km (T-S3)", "coastal"),
        "T-S4": ("1F敷地沖合3km (T-S4)", "coastal"),
        "T-S5": ("木戸川沖合2km (T-S5)", "coastal"),
        "T-S7": ("2F敷地沖合2km (T-S7)", "coastal"),
        "T-S8": ("熊川沖合4km (T-S8)", "coastal"),
        "T-B1": ("小高区沖合15km (T-B1)", "coastal"),
        "T-B2": ("請戸川沖合18km (T-B2)", "coastal"),
        "T-B3": ("1F敷地沖合10km (T-B3)", "coastal"),
        "T-B4": ("2F敷地沖合10km (T-B4)", "coastal"),
        "T-D1": ("1F 10km圏内 北 (T-D1)", "coastal"),
        "T-D5": ("1F 10km圏内 東 (T-D5)", "coastal"),
        "T-D9": ("1F 10km圏内 南 (T-D9)", "coastal"),
        "T-3": ("2F北放水口付近 (T-3)", "coastal"),
        "T-4": ("2F岩沢海岸付近 (T-4)", "coastal"),
        "T-5": ("1F沖合15km (T-5)", "coastal"),
        "T-6": ("2F沖合15km (T-6)", "coastal"),
    }
    if code in coastal_labels:
        lbl, grp = coastal_labels[code]
        return (code, lbl, grp)

    return None


def parse_all_csvs(files: list[tuple[Path, str]]) -> dict:
    """全CSVを読み込み、地点×媒体(seawater/seabed/well)×日付で集約する。"""
    # station_id -> {"id", "label", "group", "media": {media: {date: {nuc: val}}}}
    stations = {}
    unmatched = Counter()
    total_rows = 0

    for p, cat in files:
        raw = p.read_bytes()
        for enc in ("cp932", "utf-8-sig"):
            try:
                txt = raw.decode(enc)
                break
            except UnicodeDecodeError:
                txt = raw.decode("cp932", errors="replace")
        rows = list(csv.reader(io.StringIO(txt)))
        if not rows or "試料名称" not in rows[0]:
            continue
        hdr = [nfkc(x) for x in rows[0]]
        try:
            i_name = hdr.index("試料名称")
            i_date = hdr.index("試料採取日")
        except ValueError:
            continue
        i_state = hdr.index("試料性状") if "試料性状" in hdr else None
        i_plan = hdr.index("分析計画名称") if "分析計画名称" in hdr else None
        nuc_cols = {}
        unit_cols = []
        for nuc, aliases in NUC_MAP.items():
            idxs = [i for i, h in enumerate(hdr) if any(h == nfkc(a) + "_結果" for a in aliases)]
            if idxs:
                nuc_cols[nuc] = idxs
                for i in idxs:
                    if i + 1 < len(hdr) and hdr[i + 1].endswith("_単位"):
                        unit_cols.append(i + 1)

        for r in rows[1:]:
            if len(r) <= max(i_name, i_date):
                continue
            d = parse_csv_date(r[i_date])
            if not d:
                continue
            # 場所別見出しCSVに混在する非海水（ダスト・海底土・海藻・魚介類等）を確実に除外
            state = nfkc(r[i_state]) if (i_state is not None and i_state < len(r)) else ""
            plan_name = nfkc(r[i_plan]) if (i_plan is not None and i_plan < len(r)) else ""
            raw_name = nfkc(r[i_name])
            row_cat = cat
            if any(ng in (plan_name + raw_name) for ng in (
                "生コン", "コンクリート", "被覆工事", "浄化材", "土嚢",
                "魚介", "海藻", "ほんだわら", "わかめ", "ダスト", "空気中", "松葉", "陸土",
            )):
                continue
            units = {nfkc(r[u]) for u in unit_cols if u < len(r) and r[u].strip()}
            if cat == "seabed":
                # 見出しが海底土でも、実体が液体・Bq/Lの海水分析（例: 2023年3km以内トリチウム迅速測定）は海水へ正しく振り分ける
                # 性状が「液体」でも、名称が海底土で単位がBq/kgだけなら海底土のまま（例: 2016年のT-2）
                soil = "海底土" in raw_name and units and all("bq/kg" in u.lower() for u in units)
                if not soil and (state and ("液" in state or "水" in state)) or (units and any("Bq/L" in u or "Bq/l" in u for u in units) and not any("Bq/kg" in u or "Bq/Kg" in u for u in units)):
                    row_cat = "seawater_btm" if ("底層" in raw_name or "下層" in raw_name) else "seawater"
                else:
                    if units and not any("Bq/kg" in u or "Bq/Kg" in u for u in units):
                        continue
            elif cat in ("seawater", "well"):
                if state and ("液" not in state and "水" not in state):
                    if cat == "seawater" and ("海底土" in plan_name or "海底土" in raw_name or "海底沈積物" in plan_name or "海底沈積物" in raw_name or "底土" in raw_name):
                        row_cat = "seabed"
                    else:
                        continue
                if row_cat == "seawater":
                    if units and not any("Bq/L" in u or "Bq/l" in u for u in units):
                        continue
                    # 底層・下層海水は表層海水と分離して seawater_btm として保持
                    if "底層" in raw_name or "下層" in raw_name:
                        row_cat = "seawater_btm"
            st = normalize_station(row_cat, r[i_name])
            if not st:
                unmatched[(row_cat, r[i_name][:35])] += 1
                continue
            sid, label, grp = st
            vals = {}
            for nuc, idxs in nuc_cols.items():
                for idx in idxs:
                    if idx < len(r):
                        v = parse_csv_val(r[idx])
                        if v is not None:
                            vals[nuc] = v
                            break
            if not vals:
                continue
            total_rows += 1
            s_obj = stations.setdefault(sid, {"id": sid, "label": label, "group": grp, "media": {}})
            m_map = s_obj["media"].setdefault(row_cat, {})
            day_map = m_map.setdefault(d, {})
            for nk, nv in vals.items():
                prev = day_map.get(nk)
                # 数値検出値を優先、両方数値なら最大値を残す
                if prev is None:
                    day_map[nk] = nv
                elif isinstance(nv, (int, float)) and not isinstance(prev, (int, float)):
                    day_map[nk] = nv
                elif isinstance(nv, (int, float)) and isinstance(prev, (int, float)):
                    day_map[nk] = max(prev, nv)

    print(f"CSV解析完了: 該当 {total_rows:,} 行 / 地点数 {len(stations)} 地点")
    if unmatched:
        print("  (参考) 未マッピング上位5件:", unmatched.most_common(5))
    return stations


DRAIN_CUR_DIR = CACHE_DIR / "drain_cur_csv"


def fetch_current_drain_csvs(offline: bool = False) -> list[Path]:
    """当年度（index-j.html）の構内排水路CSVを取得・キャッシュする。"""
    DRAIN_CUR_DIR.mkdir(parents=True, exist_ok=True)
    SEASIDE_HTML.mkdir(parents=True, exist_ok=True)
    s = make_session()
    idx_url = f"{BASE}/decommission/data/daily_analysis/drainage_channel/index-j.html"
    raw = fetch_url_cached(s, idx_url, SEASIDE_HTML / "drainage_index.html", force=not offline, offline=offline)
    if not raw:
        return sorted(DRAIN_CUR_DIR.glob("*.csv"))
    soup = BeautifulSoup(raw, "lxml")
    urls = sorted({urljoin(idx_url, a["href"]) for a in soup.find_all("a", href=True) if a["href"].endswith(".csv")})
    out = []
    for u in urls:
        fn = re.sub(r"[^A-Za-z0-9._-]+", "_", u.split("://", 1)[-1])
        dest = DRAIN_CUR_DIR / fn
        if fetch_url_cached(s, u, dest, force=not offline, offline=offline):
            out.append(dest)
    return out


def fetch_past_drain_csvs(offline: bool = False, start_year: int = 2015) -> list[Path]:
    """過年度の構内排水路CSV。ローカルでは backfill.py が cache/ に保存済みのものは取り直さない。"""
    today = dt.date.today()
    fy_now = today.year if today.month >= 4 else today.year - 1
    s = make_session()
    out = {}
    for fy in range(fy_now - 1, start_year - 1, -1):
        page = f"{BASE}/decommission/data/daily_analysis/drainage_channel/{fy}-j.html"
        raw = fetch_url_cached(s, page, SEASIDE_HTML / f"drainage_{fy}.html", force=today < fy_closed(fy), offline=offline)
        if not raw:
            if not offline:
                break  # 遮断中に全年度を試して時間を使い切らない
            continue
        for h in re.findall(r'href="([^"]+\.csv)"', raw.decode("utf-8", errors="ignore")):
            u = urljoin(page, h)
            fn = re.sub(r"[^A-Za-z0-9._-]+", "_", u.split("://", 1)[-1])
            root_p, dest = CACHE_DIR / fn, DRAIN_CUR_DIR / fn
            if fn in out or (root_p.exists() and is_final(u, root_p)):
                continue
            if fetch_url_cached(s, u, dest, force=dest.exists() and not is_final(u, dest), offline=offline):
                out[fn] = dest
    return list(out.values())


def load_baseline() -> dict:
    """これまでに保存した版のうち新しい方の stations"""
    best = {}
    for p in (OUT_JSON, TOOL_DIR / "data" / "parsed_seaside.json"):
        try:
            obj = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if obj.get("stations") and obj.get("updated_at", "") > best.get("updated_at", ""):
            best = obj
    return best.get("stations", {})


def fill_drain_from_baseline(compact: dict, base: dict) -> int:
    """今回の原表に無い排水路の採取日を保存版から補う（過年度CSVを取得できない環境で履歴が欠けるのを防ぐ）"""
    import backfill as B
    added = 0
    for sid, old in base.items():
        rows = old.get("media", {}).get("drain")
        if not rows:
            continue
        obj = compact.setdefault(sid, {k: old[k] for k in ("id", "label", "group")} | {"media": {}})
        cur = obj["media"].setdefault("drain", [])
        have = {r[0] for r in cur}
        extra = [r for r in rows if r[0] not in have
                 and not B._footnote_only({i: v for i, v in enumerate(r[1:5]) if v is not None})]  # 誤読の行は戻さない
        if extra:
            cur.extend(extra)
            cur.sort(key=lambda r: r[0])
            added += len(extra)
    return added


def shrunken_series(compact: dict, base: dict) -> list[str]:
    """保存版より採取日が目立って減った系列（取得の一部が失敗したときの検出）"""
    out = []
    for sid, old in base.items():
        for med, rows in old.get("media", {}).items():
            n = len(compact.get(sid, {}).get("media", {}).get(med, []))
            if len(rows) >= 20 and n < len(rows) * 0.95:
                out.append(f"{sid}/{med} {len(rows)}→{n}日")
    return out


def add_drainage_stations(stations: dict, cur_drain_csvs: list[Path] | None = None):
    """既存の排水路キャッシュ（cache/*.csv + 当年度CSV + cache/drain_pdf_all.json）から7排水路を統合する。"""
    import sys
    sys.path.insert(0, str(TOOL_DIR))
    import backfill as B

    drain_id_map = {
        "K排水路": ("drain_K", "K排水路 排水口"),
        "A排水路": ("drain_A", "A排水路 排水口"),
        "物揚場排水路": ("drain_mono", "物揚場排水路 排水口"),
        "C排水路": ("drain_C", "C排水路 排水口"),
        "BC排水路": ("drain_BC", "BC排水路 排水口"),
        "D排水路": ("drain_D", "D排水路 排水口"),
        "5・6号機排水路": ("drain_56", "5・6号機排水路 排水口"),
    }
    recs = {}
    pdf_cache = CACHE_DIR / "drain_pdf_all.json"
    if not pdf_cache.exists():
        pdf_cache = TOOL_DIR / "data" / "drain_pdf_all.json"
    if pdf_cache.exists():
        for d_s, dr, vmap in json.loads(pdf_cache.read_text(encoding="utf-8")):
            if not B._footnote_only(vmap):
                recs[(d_s, dr)] = dict(vmap)
    pdf_days = {d for d, _ in recs}
    samples = defaultdict(list)

    drain_csv_files = list(sorted(CACHE_DIR.glob("*daily_analysis*.csv"))) + list(cur_drain_csvs or sorted(DRAIN_CUR_DIR.glob("*.csv")))
    for p in drain_csv_files:
        raw = p.read_bytes()
        for enc in ("cp932", "utf-8-sig"):
            try:
                txt = raw.decode(enc)
                break
            except UnicodeDecodeError:
                txt = raw.decode("cp932", errors="replace")
        rows = list(csv.reader(io.StringIO(txt)))
        if not rows or "試料名称" not in rows[0]:
            continue
        h = rows[0]
        iname, idate = h.index("試料名称"), h.index("試料採取日")
        itime = h.index("試料採取時間") if "試料採取時間" in h else None
        iplan = h.index("分析計画名称") if "分析計画名称" in h else None
        cols = {nuc: [h.index(a + "_結果") for a in al if a + "_結果" in h] for nuc, al in B.NUC_ALIAS.items()}
        for r in rows[1:]:
            if len(r) <= idate:
                continue
            dr = B.drain_of(r[iname])
            d = parse_csv_date(r[idate])
            plan_name = r[iplan] if iplan is not None else ""
            kind = B.drain_sample_kind(plan_name, r[iname]) if dr else None
            if not dr or not d or not kind:
                continue
            vals = {}
            for nuc, idxs in cols.items():
                for idx in idxs:
                    if idx < len(r):
                        v = parse_csv_val(r[idx])
                        if v is not None:
                            vals[nuc] = B.fix_drain_value(d, dr, nuc, v)
                            break
            if vals:
                tm = r[itime] if itime is not None and itime < len(r) else ""
                samples[(d, dr)].append((kind, plan_name, tm, vals))

    # 定例の採水 ＞ 日次PDF ＞ 週次の確定値（日次PDFの期間だけ） ＞ 調査目的の採水
    weekly = {(d.isoformat(), dr): v for (d, dr), v in B.drain_weekly().items()}
    for key, ss in samples.items():
        routine, survey = B.pick_drain(ss, weekly.get(key))
        recs[key] = {**survey, **recs.get(key, {}), **routine}
    if pdf_days:
        lo, hi = min(pdf_days), max(pdf_days)
        for key, v in weekly.items():
            if lo <= key[0] <= hi and key[1] in drain_id_map:
                recs[key] = {**v, **recs.get(key, {})}

    for (d_s, dr), vmap in recs.items():
        if dr not in drain_id_map:
            continue
        sid, label = drain_id_map[dr]
        s_obj = stations.setdefault(sid, {"id": sid, "label": label, "group": "drain", "media": {}})
        m_map = s_obj["media"].setdefault("drain", {})
        # 正規化（'< 0.64' -> '<0.64'）
        norm_v = {}
        for nk, nv in vmap.items():
            if isinstance(nv, str):
                norm_v[nk] = nv.replace("< ", "<")
            elif isinstance(nv, (int, float)):
                norm_v[nk] = nv
        m_map[d_s] = norm_v


def add_2tb_history(stations: dict):
    """2013年7月〜2019年11月の 2tb-east PDF 過去データ（護岸地下水観測孔＋港湾内外海水）を統合する。"""
    hist_p = CACHE_DIR / "parsed_2tb_history.json"
    if not hist_p.exists():
        hist_p = TOOL_DIR / "data" / "parsed_2tb_history.json"
    if not hist_p.exists():
        return
    meta_labels = {
        "port_mouth_ne":    ("港湾口北東側 (T-0-1A)", "port"),
        "port_mouth_se":    ("港湾口南東側 (T-0-3A)", "port"),
        "port_mouth_e":     ("港湾口東側 (T-0-2)", "port"),
        "port_mouth":       ("港湾口（1F港湾口）", "port"),
        "port_north_bw":    ("北防波堤北側 (T-0-1)", "port"),
        "port_south_bw":    ("南防波堤南側 (T-0-3)", "port"),
        "port_14_north":    ("1〜4号機取水口内北側（東波除堤北側）", "port"),
        "port_14_south":    ("1〜4号機取水口内南側（南側遮水壁前）", "port"),
        "port_u1_wall":     ("1号機取水口遮水壁前（2019/4廃止）", "port"),
        "port_u2_wall":     ("2号機取水口遮水壁前（2018/12廃止）", "port"),
        "port_u34_between": ("3・4号機取水口間（旧地点）", "port"),
        "port_mono":        ("物揚場前（港湾内）", "port"),
        "port_center":      ("港湾中央", "port"),
        "port_in_north":    ("港湾内 北側", "port"),
        "port_in_south":    ("港湾内 南側", "port"),
        "port_in_west":     ("港湾内 西側", "port"),
        "port_in_east":     ("港湾内 東側", "port"),
        "port_5_in":        ("5号機取水口前", "port"),
        "port_6_in":        ("6号機取水口前", "port"),
        "T-1":              ("5・6号機放水口北側 (T-1)", "port"),
        "T-2":              ("南放水口付近 (T-2)", "port"),
    }
    raw = json.loads(hist_p.read_text(encoding="utf-8"))
    added = 0
    for med, sid, d_iso, vals in raw.get("records", []):
        if sid.startswith("well_"):
            lbl, grp = f"護岸観測孔 {sid[5:]}", "well"
        elif sid in meta_labels:
            lbl, grp = meta_labels[sid]
        else:
            continue
        s_obj = stations.setdefault(sid, {"id": sid, "label": lbl, "group": grp, "media": {}})
        m_map = s_obj["media"].setdefault(med, {})
        day_map = m_map.setdefault(d_iso, {})
        for nk, nv in vals.items():
            # CSVに既に値がある場合はCSV優先。未収録核種・過去日のみ補完
            if nk not in day_map:
                day_map[nk] = nv
                added += 1
    print(f"2tb-east 過去データ(2013〜2019) 統合完了: 補完値 {added:,} 件")


def compact_station_series(stations: dict) -> dict:
    """日次データを日付順リストへ整形して保存用に軽量化する。"""
    out = {}
    for sid, obj in sorted(stations.items()):
        media_out = {}
        for med, day_map in obj["media"].items():
            # [[date, Cs134, Cs137, 全β, H3, Sr90], ...]
            rows = []
            for d in sorted(day_map.keys()):
                vm = day_map[d]
                rows.append([
                    d,
                    vm.get("Cs-134"),
                    vm.get("Cs-137"),
                    vm.get("全β"),
                    vm.get("H-3"),
                    vm.get("Sr-90"),
                ])
            media_out[med] = rows
        out[sid] = {
            "id": sid,
            "label": obj["label"],
            "group": obj["group"],
            "media": media_out,
        }
    return out


def main():
    ap = argparse.ArgumentParser(description="福島第一 海側サンプリングポイントデータ取得")
    ap.add_argument("--offline", action="store_true", help="キャッシュのみで実行")
    ap.add_argument("--start-year", type=int, default=2015, help="取得開始年度（既定: 2015）")
    ap.add_argument("--accept-shrink", action="store_true", help="採取日が保存版より減っていても更新する（分類の見直しなど意図した減少のとき）")
    args = ap.parse_args()

    print(f"1/3 東電CSVポータルを巡回中（{args.start_year}年度〜最新）...")
    items = discover_csv_urls(offline=args.offline, start_year=args.start_year)
    print(f"    対象CSV数: {len(items)} 件")

    print("2/3 未取得CSVをダウンロード中 ...")
    files = download_csvs(items, offline=args.offline)
    cur_drain_csvs = fetch_past_drain_csvs(offline=args.offline) + fetch_current_drain_csvs(offline=args.offline)
    print(f"    解析対象CSV: {len(files)} 件（＋排水路 {len(cur_drain_csvs)} 件）")

    # 海外クラウドIP等で東電CSV取得が遮断された場合（0〜数件）は、既存の完全ベースラインを破壊しない
    if len(files) < 10:
        for cand in (OUT_JSON, TOOL_DIR / "data" / "parsed_seaside.json"):
            if cand.exists() and cand.stat().st_size > 100_000:
                if cand != OUT_JSON:
                    CACHE_DIR.mkdir(parents=True, exist_ok=True)
                    OUT_JSON.write_bytes(cand.read_bytes())
                print(f"3/3 東電CSV取得数が少ないため既存ベースラインを保持: {cand.name}")
                return

    # CSVファイル数・総バイト数・排水路キャッシュ（CSV＋当年度CSV＋PDF）・2tb過去キャッシュが変化していなければ再解析をスキップ
    drain_sig = sum(p.stat().st_size for p in CACHE_DIR.glob("*daily_analysis*.csv"))
    drain_cur_sig = sum(p.stat().st_size for p in cur_drain_csvs if p.exists())
    drain_pdf_p = CACHE_DIR / "drain_pdf_all.json"
    if not drain_pdf_p.exists():
        drain_pdf_p = TOOL_DIR / "data" / "drain_pdf_all.json"
    drain_pdf_sig = drain_pdf_p.stat().st_size if drain_pdf_p.exists() else 0
    hist_2tb_p = CACHE_DIR / "parsed_2tb_history.json"
    if not hist_2tb_p.exists():
        hist_2tb_p = TOOL_DIR / "data" / "parsed_2tb_history.json"
    hist_2tb_sig = hist_2tb_p.stat().st_size if hist_2tb_p.exists() else 0
    csv_sig = f"{len(files)}:{sum(p.stat().st_size for p, _ in files)}:{drain_sig}:{drain_cur_sig}:{drain_pdf_sig}:{hist_2tb_sig}:v8"
    if OUT_JSON.exists():
        try:
            old_meta = json.loads(OUT_JSON.read_text(encoding="utf-8"))
            if old_meta.get("csv_sig") == csv_sig and old_meta.get("stations"):
                print(f"3/3 変更なし（キャッシュ再利用）: {OUT_JSON}（計 {len(old_meta['stations'])} 地点）")
                return
        except Exception:
            pass

    print("3/3 CSVおよび排水路・過去PDFキャッシュを解析・地点統合中 ...")
    stations = parse_all_csvs(files)
    add_2tb_history(stations)
    add_drainage_stations(stations, cur_drain_csvs=cur_drain_csvs)
    compact = compact_station_series(stations)
    base = load_baseline()
    filled = fill_drain_from_baseline(compact, base)
    if filled:
        print(f"  排水路: 原表に無い {filled:,} 日分を保存版から補完")
    lost = shrunken_series(compact, base)
    if lost and not args.accept_shrink:
        # 取得の一部失敗とみなし、保存版を残す（上書きしない）
        print(f"⚠ 採取日が保存版より減った系列が {len(lost)} 件あるため更新を中止し、保存版を保持します: {', '.join(lost[:5])}")
        if not OUT_JSON.exists():
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            OUT_JSON.write_bytes((TOOL_DIR / "data" / "parsed_seaside.json").read_bytes())
        raise SystemExit(1)

    payload = {
        "updated_at": dt.datetime.now().isoformat(timespec="seconds"),
        "csv_sig": csv_sig,
        "stations": compact,
    }
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    print(f"完了: {OUT_JSON} ({OUT_JSON.stat().st_size / 1024:.0f} KB, 計 {len(compact)} 地点)")
    by_grp = Counter(v["group"] for v in compact.values())
    print("  グループ別地点数:", dict(by_grp))


if __name__ == "__main__":
    main()
    ng = NET.count(False)
    if ng > len(NET) * 0.1:   # 控えで続行できても、新しい値を確認できていないことを呼び出し元へ知らせる
        print(f"⚠ 東電サイトへの接続 {len(NET)} 件中 {ng} 件が失敗しました（保存済みのデータを使用）")
        raise SystemExit(1)
