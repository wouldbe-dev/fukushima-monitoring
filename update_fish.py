# -*- coding: utf-8 -*-
"""
福島第一原子力発電所 魚介類・海藻類データ 自動更新ツール

東京電力の公開PDF（現行アーカイブ 2018年8月〜最新 ＋ 旧アーカイブ 2012年〜2018年7月）から
取得可能なすべての魚介類・海藻類データを自動取得・解析し、
Excelブックとの差分を「更新計画（plan.json）」と「レポート（report.md）」として出力する。
実際のExcelへの書き込みは apply_plan.ps1（Excel本体をCOM経由で操作）が行う。

対象シート:
  2018～       … 港湾内 魚介類（Cs）の追記・異体字正規化・グラフ延長
  統合         … 港湾内 全期間統合の追記・異体字正規化・ピボット4件＆グラフ更新
  分析１       … 港湾内 採取日＆Cs合計の追記・年別統計表更新・ピボット更新
  件数         … 基準値超過件数データ同期・年別割合表更新・ピボット4件＆グラフ更新
  港湾外       … 【新設/自動同期】20km圏内海域（港湾内を除く）魚介類 γ線(Cs) 全期間データ
  海藻類       … 【新設/自動同期】海藻類（H-3 / I-129 / Cs）全期間データ
  魚介類(H-3)  … 【新設/自動同期】魚介類 トリチウム(H-3) 全期間データ
  魚介類(Sr-90)… 【新設/自動同期】魚介類 ストロンチウム(Sr-90) 全期間データ
"""
import argparse
import datetime as dt
import json
import re
import statistics
import time
import unicodedata
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import urljoin

import openpyxl
import pdfplumber
import requests
from bs4 import BeautifulSoup

import build_dashboard

BASE = "https://www.tepco.co.jp"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) fukushima-fish-updater/1.0"}
TOOL_DIR = Path(__file__).resolve().parent
CACHE_DIR = TOOL_DIR / "cache"
HTML_CACHE = CACHE_DIR / "fish_html"
PDF_CACHE = CACHE_DIR / "fish_pdf"
PARSED_CACHE = CACHE_DIR / "parsed_fish.json"

# 東京電力PDFフォント由来の康熙部首・異体字の正規化マップ
VARIANT_MAP = str.maketrans({
    "戶": "戸", "⼾": "戸", "⿂": "魚", "⾁": "肉", "⼝": "口", "⽔": "水", "⽇": "日",
    "⺟": "母", "⻭": "歯", "⻘": "青", "⾚": "赤", "⿊": "黒", "⽩": "白", "⾙": "貝",
    "⾍": "虫", "⾻": "骨", "⿃": "鳥", "⻲": "亀", "⿓": "竜", "⿇": "麻", "⾅": "臼",
    "⾆": "舌", "⾈": "舟", "⾋": "色", "⾎": "血", "⾏": "行", "⾐": "衣", "⾒": "見",
    "⾓": "角", "⾔": "言", "⾕": "谷", "⾖": "豆", "⾜": "足", "⾝": "身", "⾞": "車",
    "⾟": "辛", "⾠": "辰", "⾣": "酉", "⾥": "里", "⾦": "金", "⻑": "長", "⾨": "門",
    "⾬": "雨", "⾯": "面", "⾰": "革", "⾳": "音", "⾵": "風", "⾶": "飛", "⾷": "食",
    "⾸": "首", "⾹": "香", "⾺": "馬", "⾼": "高",
    "−": "-", "－": "-", "―": "-", "—": "-", "‐": "-",
    "～": "〜", "~": "〜",
})


def norm_text(s: str) -> str:
    if not s:
        return ""
    s = unicodedata.normalize("NFKC", str(s))
    s = s.translate(VARIANT_MAP)
    return re.sub(r"\s+", " ", s).strip()


def norm_cell(s: str) -> str:
    if not s:
        return ""
    parts = [norm_text(p) for p in str(s).splitlines() if norm_text(p)]
    if not parts:
        return ""
    out = parts[0]
    for p in parts[1:]:
        if re.search(r"[\u3000-\u9fff\uff00-\uffef]$", out) or p.startswith("("):
            out += p
        else:
            out += " " + p
    return out.strip()


def clean_place(raw: str) -> str:
    s = norm_cell(raw)
    s = re.sub(r"(?:\s*[※*＊]\d*)+$", "", s).strip()
    s = re.sub(r"\s+", "", s)
    return s


def split_species_no(raw: str) -> tuple[str, str]:
    s = norm_cell(raw)
    s = re.sub(r"(?:\s*[※*＊]\d*)+$", "", s).strip()
    m = re.search(r"\s*(No\.?\s*\d+(?:[-〜~]\d+)?)\s*$", s, re.I)
    if m:
        no_str = re.sub(r"\s+", "", m.group(1))
        no_str = re.sub(r"^no\.?", "No.", no_str, flags=re.I)
        sp = s[:m.start()].strip()
        return sp, no_str
    return s, ""


def parse_jp_date(s: str) -> str | None:
    s = norm_text(s).replace(" ", "")
    if not s or s in ("-", "―"):
        return None
    s = re.sub(r"[※*＊]\d*$", "", s)
    m = re.search(r"(\d{4})[/年.\-](\d{1,2})[/月.\-](\d{1,2})", s)
    if m:
        try:
            return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3))).strftime("%Y-%m-%d")
        except ValueError:
            return None
    m = re.search(r"平成(\d{1,2}|元)年(\d{1,2})月(\d{1,2})日?", s)
    if m:
        y = 1988 + (1 if m.group(1) == "元" else int(m.group(1)))
        try:
            return dt.date(y, int(m.group(2)), int(m.group(3))).strftime("%Y-%m-%d")
        except ValueError:
            return None
    m = re.search(r"令和(\d{1,2}|元)年(\d{1,2})月(\d{1,2})日?", s)
    if m:
        y = 2018 + (1 if m.group(1) == "元" else int(m.group(1)))
        try:
            return dt.date(y, int(m.group(2)), int(m.group(3))).strftime("%Y-%m-%d")
        except ValueError:
            return None
    return None


def parse_val(raw: str):
    """検出値は float、ND/検出限界未満は正規化文字列、空は None を返す。"""
    s = norm_cell(raw)
    if not s:
        return None
    # 先頭・末尾の注釈記号（※1, * など）を除去
    s_clean = re.sub(r"^(?:[※*＊]\d*\s*)+", "", s)
    s_clean = re.sub(r"(?:\s*[※*＊]\d*)+$", "", s_clean).strip()
    if s_clean in ("-", "―", "—", ""):
        return "-"
    if s_clean.upper() == "ND":
        return "ND"
    m = re.match(r"^ND\s*\(([^)]+)\)$", s_clean, re.I)
    if m:
        return f"ND({m.group(1).strip()})"
    m = re.match(r"^[<＜]\s*([0-9]+(?:\.[0-9]+)?(?:[Ee][+-]?\d+)?)$", s_clean)
    if m:
        return f"＜{m.group(1).upper()}"
    # 小数点タイポ "0,067" 対応（先頭が0,の場合は小数点）
    if re.match(r"^0,\d+$", s_clean):
        s_num = s_clean.replace(",", ".")
    else:
        s_num = s_clean.replace(",", "")
    if re.match(r"^[0-9]+(?:\.[0-9]+)?(?:[Ee][+-]?\d+)?$", s_num):
        try:
            return float(f"{float(s_num):.6g}")
        except ValueError:
            pass
    return s_clean


def to_nd0(val) -> float | None:
    if isinstance(val, (int, float)):
        return float(val)
    if isinstance(val, str) and (val.upper() == "ND" or val.startswith("ND(") or val.startswith("＜") or val.startswith("<")):
        return 0.0
    return None


def pdf_sort_key(fname: str) -> tuple[str, str]:
    """PDFファイル名から公開日YYMMDDを取り出し、古い→新しい順に並べるキーを返す。"""
    m = re.search(r"_(\d{6})", fname)
    if m:
        return (m.group(1), fname)
    return ("999999", fname)


# ---------------------------------------------------------------- Web取得・キャッシュ
def make_session() -> requests.Session:
    s = requests.Session()
    s.headers.update(UA)
    return s


def html_cache_path(url: str) -> Path:
    s = re.sub(r"^https?://[^/]+/", "", url)
    s = re.sub(r"[^A-Za-z0-9._-]+", "_", s)
    return HTML_CACHE / s


FETCH_FAILED = set()   # 接続に失敗したURL（控えがあれば控えを返す）


def fetch_html(session: requests.Session, url: str, force: bool = False, offline: bool = False) -> bytes | None:
    HTML_CACHE.mkdir(parents=True, exist_ok=True)
    p = html_cache_path(url)
    if p.exists() and p.stat().st_size > 0 and (offline or not force):
        return p.read_bytes()
    if offline:
        return None
    for attempt in range(4):
        try:
            time.sleep(0.15)
            r = session.get(url, timeout=30)
            if r.status_code == 404:
                return None
            r.raise_for_status()
            p.write_bytes(r.content)
            return r.content
        except requests.RequestException:
            if attempt == 3:
                FETCH_FAILED.add(url)
                return p.read_bytes() if p.exists() else None
            time.sleep(2.0 * (attempt + 1))
    return None


def extract_biota_links(page_url: str, html: bytes) -> list[dict]:
    soup = BeautifulSoup(html, "lxml")
    results = []
    seen = set()
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if not href.lower().endswith(".pdf"):
            continue
        abs_url = urljoin(page_url, href)
        fname = abs_url.rsplit("/", 1)[-1].lower()
        link_text = a.get_text(" ", strip=True)
        ctx_el = a.find_parent(["tr", "li", "dd", "p", "div"])
        ctx_text = ctx_el.get_text(" ", strip=True) if ctx_el else link_text
        if "fish_map" in fname or "map" in fname:
            continue
        # 対象PDFフィルタ
        is_target = False
        if re.match(r"^(fish(0[1-3])?|seaweed)_", fname):
            is_target = True
        elif fname.startswith("handouts_") and "核種分析結果" in link_text and ("魚介類" in link_text or "20km" in link_text or "２０ｋｍ" in link_text):
            is_target = True
        if not is_target or abs_url in seen:
            continue
        seen.add(abs_url)
        results.append({"url": abs_url, "fname": fname, "link_text": link_text, "context": ctx_text[:120]})
    return results


def discover_and_download_pdfs(offline: bool = False) -> list[Path]:
    """東電の現行＆旧アーカイブから対象PDF一覧を収集し、未取得分のみダウンロードする。"""
    session = make_session()
    PDF_CACHE.mkdir(parents=True, exist_ok=True)

    top_url = f"{BASE}/decommission/data/analysis/index-j.html"
    arch_url = f"{BASE}/decommission/data/analysis/archive/index-j.html"
    old_url = f"{BASE}/nu/fukushima-np/f1/smp/indexold-j.html"
    h2012_url = f"{BASE}/nu/fukushima-np/handouts/2012/index-j.html"

    top_html = fetch_html(session, top_url, force=True, offline=offline)
    arch_html = fetch_html(session, arch_url, force=True, offline=offline)
    if not offline and FETCH_FAILED >= {top_url, arch_url}:
        raise RuntimeError("東電の分析結果ページに接続できないため、魚類PDFの新着を確認できません（保存済みのデータは保持）")
    old_html = fetch_html(session, old_url, force=False, offline=offline)
    h2012_html = fetch_html(session, h2012_url, force=False, offline=offline)

    modern_urls = []
    if arch_html:
        soup = BeautifulSoup(arch_html, "lxml")
        for a in soup.find_all("a", href=True):
            h = a["href"]
            if re.search(r"/decommission/data/analysis/archive/\d{4}/\d{6}-j\.html", h):
                u = urljoin(arch_url, h)
                if u not in modern_urls:
                    modern_urls.append(u)
    # 降順ソートして最新2ヶ月だけ毎回再取得
    modern_urls_sorted = sorted(modern_urls, reverse=True)
    force_urls = set(modern_urls_sorted[:2])

    legacy_urls = []
    if old_html:
        soup = BeautifulSoup(old_html, "lxml")
        for a in soup.find_all("a", href=True):
            h = a["href"]
            if re.search(r"/nu/fukushima-np/f1/smp/\d{4}/index\d{2}-j\.html", h):
                u = urljoin(old_url, h)
                if u not in legacy_urls:
                    legacy_urls.append(u)

    pages = [(top_url, top_html)]
    if h2012_html:
        pages.append((h2012_url, h2012_html))

    all_month_urls = modern_urls_sorted + legacy_urls
    if offline:
        for u in all_month_urls:
            c = fetch_html(session, u, force=False, offline=True)
            if c:
                pages.append((u, c))
    else:
        with ThreadPoolExecutor(max_workers=6) as ex:
            futs = {ex.submit(fetch_html, session, u, u in force_urls, False): u for u in all_month_urls}
            for fut in as_completed(futs):
                u = futs[fut]
                c = fut.result()
                if c:
                    pages.append((u, c))

    catalog = {}
    for page_url, html in pages:
        if not html:
            continue
        for item in extract_biota_links(page_url, html):
            catalog.setdefault(item["fname"], item)

    # 未ダウンロードPDFを並列取得
    to_download = []
    for fname, item in sorted(catalog.items(), key=lambda kv: pdf_sort_key(kv[0])):
        dest = PDF_CACHE / fname
        if not (dest.exists() and dest.stat().st_size > 100 and dest.read_bytes()[:5] == b"%PDF-"):
            if not offline:
                to_download.append((item["url"], dest))

    if to_download:
        print(f"新規PDFをダウンロード中: {len(to_download)} 件 ...")
        def dl_one(url_dest):
            url, dest = url_dest
            s = make_session()
            for attempt in range(4):
                try:
                    time.sleep(0.15)
                    r = s.get(url, timeout=30)
                    if r.status_code == 404:
                        return False
                    r.raise_for_status()
                    if r.content[:5] != b"%PDF-":
                        time.sleep(2.0 * (attempt + 1))
                        continue
                    dest.write_bytes(r.content)
                    return True
                except requests.RequestException:
                    time.sleep(2.0 * (attempt + 1))
            return False

        ok = 0
        with ThreadPoolExecutor(max_workers=4) as ex:
            for r in ex.map(dl_one, to_download):
                if r:
                    ok += 1
        print(f"ダウンロード完了: {ok}/{len(to_download)} 件")

    # ローカルに存在する全対象PDFを時系列順で返す
    valid_pdfs = []
    for fname in sorted(catalog.keys(), key=pdf_sort_key):
        dest = PDF_CACHE / fname
        if dest.exists() and dest.stat().st_size > 100 and dest.read_bytes()[:5] == b"%PDF-":
            valid_pdfs.append(dest)
    return valid_pdfs


# ---------------------------------------------------------------- PDF解析
def is_errata_wrong_page(raw_txt: str) -> bool:
    lines = [norm_text(ln) for ln in raw_txt.splitlines() if norm_text(ln)]
    head = lines[:10]
    has_wrong = any(ln == "誤" or ln.startswith("誤 ") or ln.startswith("誤　") for ln in head)
    has_right = any(ln == "正" or ln.startswith("正 ") or ln.startswith("正　") for ln in head)
    return has_wrong and not has_right


def extract_title_place(raw_txt: str) -> str:
    """2015〜2019年のH-3ページのように採取場所が表外タイトル行に書かれている場合に抽出する。"""
    for line in raw_txt.splitlines():
        ln = norm_text(line)
        m = re.search(r"採取場所\s*(?:\(地点番号\))?\s*[:：]\s*(.+)", ln)
        if m:
            val = m.group(1)
            # "(データ集約:...)" 以降を落とす
            val = re.split(r"\(データ集約|データ集約", val)[0]
            return clean_place(val)
    return ""


def parse_single_pdf(pdf_path_str: str) -> dict:
    p = Path(pdf_path_str)
    fname = p.name
    res = {
        "fname": fname,
        "size": p.stat().st_size,
        "port_in": [],
        "port_out": [],
        "seaweed": [],
        "fish_h3": [],
        "fish_sr": [],
    }
    try:
        with pdfplumber.open(p) as pdf:
            for pg in pdf.pages:
                raw_txt = pg.extract_text() or ""
                txt = norm_text(raw_txt)
                if len(txt) < 30:
                    continue
                if is_errata_wrong_page(raw_txt):
                    continue
                if any(k in txt for k in ["サンプリング調査位置", "概略工程", "調査風景", "位置図"]):
                    if not any(k in txt for k in ["Cs-134", "Sr-90", "H-3", "トリチウム"]):
                        continue

                tables = pg.extract_tables() or []
                if not tables:
                    continue

                is_seaweed = ("海藻" in txt) or fname.startswith("seaweed_")
                is_sr = ("(Sr)" in txt or "Sr-90" in txt or "Sr−90" in raw_txt) and not is_seaweed
                is_h3 = ("(H-3)" in txt or "トリチウム" in txt or "組織自由水" in txt) and not is_seaweed and not is_sr
                title_port_in = "港湾内>" in txt or "港湾内＞" in raw_txt
                title_port_out = "20km圏内" in txt or "港湾内を除く" in txt

                # 2015〜2019年H-3ページの参考海水テーブル(2つ目の表)を先に回収しておく
                ref_sw_by_date = {}
                if is_h3 and len(tables) >= 2:
                    for t2 in tables[1:]:
                        for r2 in t2:
                            d2 = None
                            h3_v = None
                            for c2 in r2:
                                if not c2:
                                    continue
                                pd = parse_jp_date(c2)
                                if pd:
                                    d2 = pd
                                else:
                                    pv = parse_val(c2)
                                    if isinstance(pv, (int, float)) or (isinstance(pv, str) and (pv.startswith("ND") or pv.startswith("＜"))):
                                        h3_v = pv
                            if d2 and h3_v is not None:
                                ref_sw_by_date[d2] = h3_v

                for tbl in tables:
                    if not tbl or len(tbl) < 2:
                        continue
                    data_start = None
                    for r_i, row in enumerate(tbl):
                        if any(parse_jp_date(c) for c in row if c):
                            data_start = r_i
                            break
                    if data_start is None:
                        continue

                    hdr_rows = tbl[:data_start]
                    ncols = len(tbl[0])
                    col_hdrs = [
                        " ".join(norm_cell(r[ci]) for r in hdr_rows if ci < len(r) and norm_cell(r[ci]))
                        for ci in range(ncols)
                    ]
                    all_hdr = " ".join(col_hdrs)
                    if "採取日" not in all_hdr:
                        continue

                    def find_col(*patterns):
                        for ci, h in enumerate(col_hdrs):
                            if any(re.search(pat, h, re.I) for pat in patterns):
                                return ci
                        return None

                    if is_seaweed:
                        c_place = find_col(r"採取地点|採取場所")
                        c_sp = find_col(r"試料名")
                        c_date = find_col(r"採取日")
                        c_i129 = find_col(r"I-?129")
                        c_cs134 = find_col(r"Cs-?134")
                        c_cs137 = find_col(r"Cs-?137")
                        c_cstot = find_col(r"Cs合計")
                        c_lab = find_col(r"分析機関")
                        h3_free = [ci for ci, h in enumerate(col_hdrs) if "組織自由水" in h]
                        h3_org = [ci for ci, h in enumerate(col_hdrs) if "有機結合" in h]
                        c_h3l_f = h3_free[0] if len(h3_free) >= 1 else None
                        c_h3l_o = h3_org[0] if len(h3_org) >= 1 else None
                        c_h3k_f = h3_free[1] if len(h3_free) >= 2 else None
                        c_h3k_o = h3_org[1] if len(h3_org) >= 2 else None

                        for row in tbl[data_start:]:
                            d = parse_jp_date(row[c_date]) if c_date is not None and c_date < len(row) else None
                            if not d:
                                continue
                            place = clean_place(row[c_place]) if c_place is not None else ""
                            sp = norm_cell(row[c_sp]) if c_sp is not None else ""
                            sp = re.sub(r"(?:\s*[※*＊]\d*)+$", "", sp).strip()
                            if not sp or sp == "-":
                                continue
                            def g(ci):
                                return parse_val(row[ci]) if ci is not None and ci < len(row) else None
                            res["seaweed"].append({
                                "place": place, "species": sp, "date": d,
                                "h3_l_free": g(c_h3l_f), "h3_l_org": g(c_h3l_o),
                                "h3_kg_free": g(c_h3k_f), "h3_kg_org": g(c_h3k_o),
                                "i129": g(c_i129), "cs134": g(c_cs134), "cs137": g(c_cs137),
                                "cs_total": g(c_cstot),
                                "lab": norm_cell(row[c_lab]) if c_lab is not None and c_lab < len(row) else "",
                                "pdf": fname,
                            })

                    elif is_sr:
                        c_place = find_col(r"採取地点|採取場所")
                        c_sp = find_col(r"試料名")
                        c_date = find_col(r"採取日")
                        c_sr = find_col(r"Sr-?90")
                        c_cs = find_col(r"Cs合計|合計|参考")
                        c_lab = find_col(r"分析機関")
                        for row in tbl[data_start:]:
                            d = parse_jp_date(row[c_date]) if c_date is not None and c_date < len(row) else None
                            if not d:
                                continue
                            place = clean_place(row[c_place]) if c_place is not None else ""
                            sp, no = split_species_no(row[c_sp]) if c_sp is not None else ("", "")
                            if not sp or sp == "-":
                                continue
                            res["fish_sr"].append({
                                "place": place, "species": sp, "no": no, "date": d,
                                "sr90": parse_val(row[c_sr]) if c_sr is not None and c_sr < len(row) else None,
                                "ref_cs": parse_val(row[c_cs]) if c_cs is not None and c_cs < len(row) else None,
                                "lab": norm_cell(row[c_lab]) if c_lab is not None and c_lab < len(row) else "",
                                "pdf": fname,
                            })

                    elif is_h3:
                        if "組織自由水" not in all_hdr:
                            continue
                        c_place = find_col(r"採取地点|採取場所")
                        sp_cols = [ci for ci, h in enumerate(col_hdrs) if "試料名" in h]
                        dt_cols = [ci for ci, h in enumerate(col_hdrs) if "採取日" in h]
                        c_sp = sp_cols[0] if sp_cols else None
                        # ヘッダ誤植（例: fish02_250528-j.pdf で採取地点ヘッダが "d"）へのフォールバック
                        if c_place is None and c_sp == 1 and any(
                            r and r[0] and any(k in norm_cell(r[0]) for k in ("沖合", "港湾", "T-S", "T-B"))
                            for r in tbl[data_start:]
                        ):
                            c_place = 0
                        c_date = dt_cols[0] if dt_cols else None
                        c_sw_date = dt_cols[1] if len(dt_cols) >= 2 else None
                        h3_free = [ci for ci, h in enumerate(col_hdrs) if "組織自由水" in h]
                        h3_org = [ci for ci, h in enumerate(col_hdrs) if "有機結合" in h]
                        c_h3l_f = h3_free[0] if len(h3_free) >= 1 else None
                        c_h3l_o = h3_org[0] if len(h3_org) >= 1 else None
                        c_h3k_f = h3_free[1] if len(h3_free) >= 2 else None
                        c_h3k_o = h3_org[1] if len(h3_org) >= 2 else None
                        c_cs = find_col(r"Cs合計|Cs-?134|合計")
                        c_lab = find_col(r"分析機関")
                        c_sw_h3 = None
                        if c_sw_date is not None:
                            for ci in range(c_sw_date + 1, ncols):
                                if any(k in col_hdrs[ci] for k in ["H-3", "トリチウム", "Bq/L"]):
                                    c_sw_h3 = ci
                                    break
                        title_place = extract_title_place(raw_txt) if c_place is None else ""
                        # 2015〜2019年ページの注釈に書かれた分析機関を拾う
                        note_lab = ""
                        if c_lab is None:
                            ml = re.search(r"トリチウム分析は([^にて。]+)にて実施", txt)
                            if ml:
                                note_lab = ml.group(1).strip()

                        for row in tbl[data_start:]:
                            d = parse_jp_date(row[c_date]) if c_date is not None and c_date < len(row) else None
                            if not d:
                                continue
                            place = clean_place(row[c_place]) if c_place is not None else title_place
                            sp, no = split_species_no(row[c_sp]) if c_sp is not None else ("", "")
                            if not sp or sp == "-":
                                continue
                            def g(ci):
                                return parse_val(row[ci]) if ci is not None and ci < len(row) else None
                            sw_d = parse_jp_date(row[c_sw_date]) if c_sw_date is not None and c_sw_date < len(row) else None
                            sw_v = g(c_sw_h3)
                            # 2015〜2019年ページ：別表の参考海水（±2日以内）を紐付け
                            if sw_d is None and ref_sw_by_date:
                                d_obj = dt.date.fromisoformat(d)
                                best = None
                                for sd_s, sv in ref_sw_by_date.items():
                                    diff = abs((d_obj - dt.date.fromisoformat(sd_s)).days)
                                    if diff <= 3 and (best is None or diff < best[0]):
                                        best = (diff, sd_s, sv)
                                if best:
                                    sw_d, sw_v = best[1], best[2]
                            res["fish_h3"].append({
                                "place": place, "species": sp, "no": no, "date": d,
                                "h3_l_free": g(c_h3l_f), "h3_l_org": g(c_h3l_o),
                                "h3_kg_free": g(c_h3k_f), "h3_kg_org": g(c_h3k_o),
                                "ref_cs": g(c_cs),
                                "lab": (norm_cell(row[c_lab]) if c_lab is not None and c_lab < len(row) else note_lab),
                                "sw_date": sw_d, "sw_h3": sw_v, "pdf": fname,
                            })

                    else:
                        c_place = find_col(r"採取地点|採取場所")
                        c_sp = find_col(r"試料名")
                        c_date = find_col(r"採取日")
                        c_cs134 = find_col(r"Cs-?134")
                        c_cs137 = find_col(r"Cs-?137")
                        c_cstot = find_col(r"Cs合計")
                        c_lab = find_col(r"分析機関")
                        if c_sp is None or c_date is None or c_cs134 is None or c_cs137 is None:
                            continue

                        for row in tbl[data_start:]:
                            d = parse_jp_date(row[c_date]) if c_date < len(row) else None
                            if not d:
                                continue
                            place = clean_place(row[c_place]) if c_place is not None and c_place < len(row) else ""
                            sp, no = split_species_no(row[c_sp]) if c_sp < len(row) else ("", "")
                            if not sp or sp == "-":
                                continue
                            v134 = parse_val(row[c_cs134]) if c_cs134 < len(row) else None
                            v137 = parse_val(row[c_cs137]) if c_cs137 < len(row) else None
                            if c_cstot is not None and c_cstot < len(row):
                                vtot = parse_val(row[c_cstot])
                            else:
                                n134 = v134 if isinstance(v134, (int, float)) else None
                                n137 = v137 if isinstance(v137, (int, float)) else None
                                vtot = "ND" if (n134 is None and n137 is None) else float(f"{(n134 or 0.0) + (n137 or 0.0):.6g}")
                            lab = norm_cell(row[c_lab]) if c_lab is not None and c_lab < len(row) else ""

                            rec = {
                                "species": sp, "no": no, "place": place, "date": d,
                                "cs134": v134, "cs137": v137, "cs_total": vtot,
                                "lab": lab, "pdf": fname,
                            }
                            if "港湾内" in place and "除く" not in place:
                                res["port_in"].append(rec)
                            elif place and any(k in place for k in ["沖合", "T-S", "T-B", "20km", "港湾外"]):
                                res["port_out"].append(rec)
                            elif title_port_in and not title_port_out:
                                res["port_in"].append(rec)
                            else:
                                res["port_out"].append(rec)
    except Exception as e:
        print(f"⚠ PDF解析エラー ({fname}): {e}")
        res["error"] = str(e) or type(e).__name__
    return res


def load_and_parse_all(pdf_paths: list[Path]) -> dict[str, list[dict]]:
    """キャッシュを利用し、未解析またはサイズ変化したPDFのみ解析して全データセットを統合・重複排除する。"""
    cache = {}
    if PARSED_CACHE.exists():
        try:
            cache = json.loads(PARSED_CACHE.read_text(encoding="utf-8"))
        except Exception:
            cache = {}

    to_parse = []
    for p in pdf_paths:
        entry = cache.get(p.name)
        if not entry or entry.get("size") != p.stat().st_size:
            to_parse.append(str(p))

    failed = {}   # 解析に失敗したPDFは保存せず、次回また解析する
    def keep(r):
        if r.get("error"):
            failed[r["fname"]] = cache.get(r["fname"]) or r
        else:
            cache[r["fname"]] = r

    if to_parse:
        print(f"新規/未解析PDFを解析中: {len(to_parse)} 件 ...")
        if len(to_parse) >= 8:
            with ProcessPoolExecutor(max_workers=6) as ex:
                for r in ex.map(parse_single_pdf, to_parse):
                    keep(r)
        else:
            for ps in to_parse:
                keep(parse_single_pdf(ps))
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        PARSED_CACHE.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
        print(f"解析キャッシュを更新しました: {PARSED_CACHE}")

    # 時系列順（公開日昇順）にマージし、別PDF間の再掲・訂正は後発PDFで上書き
    datasets = {k: {} for k in ["port_in", "port_out", "seaweed", "fish_h3", "fish_sr"]}
    for p in sorted(pdf_paths, key=lambda x: pdf_sort_key(x.name)):
        entry = failed.get(p.name) or cache.get(p.name)
        if not entry:
            continue
        for cat in datasets:
            occ_counter = Counter()
            for rec in entry.get(cat, []):
                base_key = (rec["date"], rec["place"], rec["species"], rec.get("no", ""))
                occ = occ_counter[base_key]
                occ_counter[base_key] += 1
                full_key = base_key + (occ,)
                prev = datasets[cat].get(full_key)
                if prev is None:
                    datasets[cat][full_key] = dict(rec)
                else:
                    # 後発PDFで上書き（ただし後発が空/-で先発に実値がある項目は先発を保持）
                    merged = dict(prev)
                    for fk, fv in rec.items():
                        if fv not in (None, "", "-"):
                            merged[fk] = fv
                        elif fk == "pdf":
                            merged[fk] = fv
                    datasets[cat][full_key] = merged

    result = {}
    for cat, mapping in datasets.items():
        rows = list(mapping.values())
        rows.sort(key=lambda r: (r["date"], r["place"], r["species"], r.get("no", ""), r["pdf"]))
        result[cat] = rows
    return result


# ---------------------------------------------------------------- Planビルダー
class Plan:
    def __init__(self, wb):
        self.wb = wb
        self.ops = []
        self.charts = []   # list of {"sheet", "old_end", "new_end"}
        self.pivots = []   # list of {"sheet", "name", "source"}
        self.report = {}

    def note(self, section: str, line: str):
        self.report.setdefault(section, []).append(line)

    def set(self, sheet: str, cell: str, value, typ=None):
        ws = self.wb[sheet]
        old = ws[cell].value
        if typ is None:
            if isinstance(value, (int, float)):
                typ = "number"
            elif isinstance(value, (dt.date, dt.datetime)):
                typ = "date"
            elif isinstance(value, str) and value.startswith("="):
                typ = "formula"
            else:
                typ = "text"
        if isinstance(value, (dt.date, dt.datetime)):
            value = value.strftime("%Y-%m-%d")
        if _same(old, value):
            return False
        self.ops.append({"sheet": sheet, "cell": cell, "type": typ, "value": value})
        return True

    def add_sheet(self, sheet: str, position: str = "last"):
        op = {"sheet": sheet, "type": "add_sheet"}
        if position == "first":
            op["position"] = "first"
        self.ops.append(op)

    def clear_range(self, sheet: str, rng: str):
        self.ops.append({"sheet": sheet, "type": "clear_range", "cell": rng})

    def clear_all(self, sheet: str, rng: str):
        self.ops.append({"sheet": sheet, "type": "clear_all", "cell": rng})

    def style(self, sheet: str, rng: str, **kwargs):
        op = {"sheet": sheet, "type": "style", "cell": rng}
        op.update(kwargs)
        self.ops.append(op)

    def add_chart(self, sheet: str, name: str, chart_type: str, title: str,
                  left: float, top: float, width: float, height: float,
                  x_range: str, series: list[dict], log_y: bool = False):
        self.ops.append({
            "sheet": sheet, "type": "add_chart", "name": name, "chart_type": chart_type,
            "title": title, "left": left, "top": top, "width": width, "height": height,
            "x_range": x_range, "series": series, "log_y": log_y,
        })

    def autofit(self, sheet: str, cols: str):
        self.ops.append({"sheet": sheet, "type": "autofit", "cell": cols})

    def fmt(self, sheet: str, rng: str, numfmt: str):
        self.ops.append({"sheet": sheet, "type": "numfmt", "cell": rng, "value": numfmt})

    def block(self, sheet: str, start_cell: str, rows: list[list], chunk_size: int = 4000):
        if not rows:
            return
        m = re.match(r"([A-Z]+)(\d+)$", start_cell)
        col_str, start_row = m.group(1), int(m.group(2))
        width = max(len(r) for r in rows)
        for offset in range(0, len(rows), chunk_size):
            chunk = rows[offset:offset + chunk_size]
            out = []
            for r in chunk:
                line = []
                for v in list(r) + [None] * (width - len(r)):
                    if isinstance(v, (dt.date, dt.datetime)):
                        v = {"date": v.strftime("%Y-%m-%d")}
                    line.append(v)
                out.append(line)
            self.ops.append({
                "sheet": sheet, "type": "block",
                "cell": f"{col_str}{start_row + offset}",
                "values": out,
            })

    def extend_chart(self, sheet: str, old_end: int, new_end: int):
        if new_end > old_end:
            entry = {"sheet": sheet, "old_end": old_end, "new_end": new_end}
            if entry not in self.charts:
                self.charts.append(entry)

    def update_pivot(self, sheet: str, name: str, source_r1c1: str):
        self.pivots.append({"sheet": sheet, "name": name, "source": source_r1c1})


def _same(old, new) -> bool:
    if old is None:
        return new in (None, "")
    if isinstance(old, (int, float)) and isinstance(new, (int, float)):
        return abs(float(old) - float(new)) < 1e-9
    if isinstance(old, (dt.date, dt.datetime)):
        return old.strftime("%Y-%m-%d") == str(new)
    return str(old).strip() == str(new).strip()


def cell_to_date(v) -> dt.date | None:
    if isinstance(v, dt.datetime):
        return v.date()
    if isinstance(v, dt.date):
        return v
    if isinstance(v, (int, float)) and 35000 <= v <= 60000:
        return dt.date(1899, 12, 30) + dt.timedelta(days=int(v))
    if isinstance(v, str):
        ds = parse_jp_date(v)
        if ds:
            return dt.date.fromisoformat(ds)
    return None


def find_chart_ends(wb, sheet: str) -> list[int]:
    ends = set()
    for ws in wb.worksheets:
        for ch in ws._charts:
            for s in ch.series:
                for attr in ("val", "yVal", "cat", "xVal"):
                    obj = getattr(s, attr, None)
                    ref_obj = getattr(obj, "numRef", None) or getattr(obj, "strRef", None)
                    ref = getattr(ref_obj, "f", "") if ref_obj else ""
                    m = re.search(r"'?(.+?)'?!\$[A-Z]+\$\d+:\$[A-Z]+\$(\d+)", ref or "")
                    if m and m.group(1) == sheet:
                        ends.add(int(m.group(2)))
    return sorted(ends)


# ---------------------------------------------------------------- 既存シート更新（港湾内）
def plan_port_in_updates(wb, plan: Plan, port_in_rows: list[dict]):
    ws2018 = wb["2018～"]
    ws_togo = wb["統合"]

    # 1) 2018～ の既存最終行・最新日付・既存キー・異体字チェック
    last_2018 = 7
    existing_keys = Counter()
    max_existing_date = dt.date(2018, 7, 1)
    fixed_2018 = 0
    for r in range(8, ws2018.max_row + 1):
        d = cell_to_date(ws2018.cell(r, 4).value)
        sp_raw = ws2018.cell(r, 1).value
        if d is None and sp_raw is None:
            continue
        last_2018 = r
        sp_norm = norm_text(sp_raw) if isinstance(sp_raw, str) else ""
        no_raw = ws2018.cell(r, 2).value
        no_norm = norm_text(no_raw) if isinstance(no_raw, str) else ""
        pl_raw = ws2018.cell(r, 3).value
        pl_norm = clean_place(pl_raw) if isinstance(pl_raw, str) else ""
        if isinstance(sp_raw, str) and sp_norm != sp_raw:
            if plan.set("2018～", f"A{r}", sp_norm, "text"):
                fixed_2018 += 1
        if isinstance(pl_raw, str) and pl_norm != pl_raw:
            if plan.set("2018～", f"C{r}", pl_norm, "text"):
                fixed_2018 += 1
        if d:
            if d > max_existing_date:
                max_existing_date = d
            existing_keys[(d.strftime("%Y-%m-%d"), sp_norm, no_norm)] += 1

    # 2) 新規追加すべき港湾内レコードを抽出（最新日付より後、または直近60日以内で未登録のもの）
    cutoff_date = (max_existing_date - dt.timedelta(days=60)).strftime("%Y-%m-%d")
    new_rows = []
    seen_new = Counter(existing_keys)
    for rec in port_in_rows:
        if rec["date"] < cutoff_date:
            continue
        key = (rec["date"], rec["species"], rec["no"])
        if seen_new[key] > 0:
            seen_new[key] -= 1
            continue
        new_rows.append(rec)

    new_rows.sort(key=lambda r: (r["date"], r["place"], r["species"], r["no"]))

    # 3) 2018～ へ追記
    new_end_2018 = last_2018 + len(new_rows)
    if new_rows:
        blk_ag = []
        blk_ij = []
        blk_p = []
        for rec in new_rows:
            d_obj = dt.date.fromisoformat(rec["date"])
            d_slash = f"{d_obj.year}/{d_obj.month}/{d_obj.day}"
            cs_tot = rec["cs_total"]
            cs_j = cs_tot if isinstance(cs_tot, (int, float)) else None
            blk_ag.append([
                rec["species"],
                rec["no"] or None,
                rec["place"],
                d_obj,
                rec["cs134"],
                rec["cs137"],
                cs_tot,
            ])
            blk_ij.append([d_obj, cs_j])
            raw_line = f"{rec['place']} {rec['species']}{rec['no']} {d_slash} {rec['cs134']} {rec['cs137']} {cs_tot}"
            blk_p.append([raw_line])

        start_r = last_2018 + 1
        plan.block("2018～", f"A{start_r}", blk_ag)
        plan.block("2018～", f"I{start_r}", blk_ij)
        plan.block("2018～", f"P{start_r}", blk_p)
        plan.fmt("2018～", f"D{start_r}:D{new_end_2018}", "yyyy/m/d")
        plan.fmt("2018～", f"I{start_r}:I{new_end_2018}", "yyyy/m/d")

    for old_end in find_chart_ends(wb, "2018～"):
        if new_end_2018 > old_end:
            plan.extend_chart("2018～", old_end, new_end_2018)

    plan.note("港湾内（2018～）", f"既存最終: {max_existing_date}（{last_2018}行目） / 新規追記: {len(new_rows)}件 / 異体字正規化: {fixed_2018}セル")
    if new_rows:
        plan.note("港湾内（2018～）", f"追記期間: {new_rows[0]['date']} 〜 {new_rows[-1]['date']}")

    # 4) 統合シートの既存データ読み取り＋異体字正規化＋新規追記
    last_togo = 1
    fixed_togo = 0
    togo_dates_vals = []  # list of (dt.date, float_nd0)
    togo_full_records = []
    for r in range(2, ws_togo.max_row + 1):
        d = cell_to_date(ws_togo.cell(r, 4).value)
        sp_raw = ws_togo.cell(r, 1).value
        if d is None and sp_raw is None:
            continue
        last_togo = r
        sp_norm = norm_text(sp_raw) if isinstance(sp_raw, str) else ""
        no_raw = ws_togo.cell(r, 2).value
        no_norm = norm_text(no_raw) if isinstance(no_raw, str) else ""
        pl_raw = ws_togo.cell(r, 3).value
        pl_norm = clean_place(pl_raw) if isinstance(pl_raw, str) else ""
        if isinstance(sp_raw, str) and sp_norm != sp_raw:
            if plan.set("統合", f"A{r}", sp_norm, "text"):
                fixed_togo += 1
        if isinstance(pl_raw, str) and pl_norm != pl_raw:
            if plan.set("統合", f"C{r}", pl_norm, "text"):
                fixed_togo += 1
        c134 = ws_togo.cell(r, 5).value
        c137 = ws_togo.cell(r, 6).value
        ctot = ws_togo.cell(r, 7).value
        h_val = ws_togo.cell(r, 8).value
        if h_val is None:
            h_val = to_nd0(ctot) or 0.0
        nd0_f = float(h_val) if isinstance(h_val, (int, float)) else 0.0
        togo_dates_vals.append((d, nd0_f))
        if d:
            togo_full_records.append({
                "species": sp_norm, "no": no_norm, "place": pl_norm,
                "date": d.strftime("%Y-%m-%d"),
                "cs134": c134, "cs137": c137, "cs_total": ctot, "lab": "", "pdf": "",
            })

    new_end_togo = last_togo + len(new_rows)
    if new_rows:
        blk_togo = []
        for rec in new_rows:
            d_obj = dt.date.fromisoformat(rec["date"])
            nd0 = to_nd0(rec["cs_total"])
            nd0 = 0.0 if nd0 is None else nd0
            blk_togo.append([
                rec["species"],
                rec["no"] or None,
                rec["place"],
                d_obj,
                rec["cs134"],
                rec["cs137"],
                rec["cs_total"],
                nd0,
            ])
            togo_dates_vals.append((d_obj, nd0))
            togo_full_records.append(dict(rec))
        start_t = last_togo + 1
        plan.block("統合", f"A{start_t}", blk_togo)
        plan.fmt("統合", f"D{start_t}:D{new_end_togo}", "yyyy/m/d")

    for old_end in find_chart_ends(wb, "統合"):
        if new_end_togo > old_end:
            plan.extend_chart("統合", old_end, new_end_togo)

    # 統合のピボット4件を更新（新規行・異体字修正・ソース不一致がある場合のみ）
    togo_changed = bool(new_rows or fixed_togo)
    for pv in ws_togo._pivots:
        cur_src = getattr(getattr(pv.cache.cacheSource, "worksheetSource", None), "ref", "")
        if togo_changed or cur_src != f"A1:H{new_end_togo}":
            plan.update_pivot("統合", pv.name, f"'統合'!R1C1:R{new_end_togo}C8")
    plan.note("統合", f"総件数: {len(togo_dates_vals)}件（{new_end_togo}行目まで） / 異体字正規化: {fixed_togo}セル")

    # 5) 分析１ シート更新（A:B 同期 + L:Q 年別統計表 + ピボット更新）
    ws_a1 = wb["分析１"]
    last_a1 = max((r for r in range(1, ws_a1.max_row + 1) if ws_a1.cell(r, 1).value is not None), default=1)
    a1_changed = bool(len(togo_dates_vals) + 1 != last_a1 or new_rows)
    if a1_changed:
        if len(togo_dates_vals) + 1 > last_a1:
            # 差分追記
            add_ab = [[d, v] for d, v in togo_dates_vals[last_a1 - 1:]]
            plan.block("分析１", f"A{last_a1 + 1}", add_ab)
            plan.fmt("分析１", f"A{last_a1 + 1}:A{len(togo_dates_vals) + 1}", "yyyy/m/d")
        else:
            plan.block("分析１", "A2", [[d, v] for d, v in togo_dates_vals])
            plan.fmt("分析１", f"A2:A{len(togo_dates_vals) + 1}", "yyyy/m/d")

    by_year = defaultdict(list)
    for d, v in togo_dates_vals:
        if d:
            by_year[d.year].append(v)

    years_sorted = sorted(by_year.keys())
    max_yr = years_sorted[-1] if years_sorted else 2025
    # 2025年以降の年別統計行をL:Qに更新・追記（既存2012〜2024はそのまま保持）
    for yr in years_sorted:
        if yr < 2025:
            continue
        vals = by_year[yr]
        r_idx = 3 + (yr - 2012)
        plan.set("分析１", f"L{r_idx}", f"{yr}年", "text")
        plan.set("分析１", f"M{r_idx}", len(vals), "number")
        plan.set("分析１", f"N{r_idx}", max(vals), "number")
        plan.set("分析１", f"O{r_idx}", min(vals), "number")
        plan.set("分析１", f"P{r_idx}", sum(vals) / len(vals), "number")
        plan.set("分析１", f"Q{r_idx}", statistics.median(vals), "number")

    for pv in ws_a1._pivots:
        cur_src = getattr(getattr(pv.cache.cacheSource, "worksheetSource", None), "ref", "")
        if a1_changed or cur_src != f"A1:B{len(togo_dates_vals) + 1}":
            plan.update_pivot("分析１", pv.name, f"'分析１'!R1C1:R{len(togo_dates_vals) + 1}C2")
    plan.note("分析１", f"A:Bを{len(togo_dates_vals) + 1}行目まで同期、年別統計表を{max_yr}年まで更新")

    # 6) 件数 シート更新（A:B全件, J:K>=100, AA:AB>=500, AG:AH>=200, Q:T年別表, ピボット4件, グラフ延長）
    ws_cnt = wb["件数"]
    all_ab = [[d, v] for d, v in togo_dates_vals]
    ge100 = [[d, v] for d, v in togo_dates_vals if v >= 100.0]
    ge500 = [[d, v] for d, v in togo_dates_vals if v >= 500.0]
    ge200 = [[d, v] for d, v in togo_dates_vals if v >= 200.0]

    cnt_changed = False
    def sync_two_cols(col1: str, col2: str, c1_idx: int, rows_2col: list[list]):
        nonlocal cnt_changed
        old_last = max((r for r in range(1, ws_cnt.max_row + 1) if ws_cnt.cell(r, c1_idx).value is not None), default=1)
        new_last = len(rows_2col) + 1
        if new_last != old_last or new_rows:
            cnt_changed = True
            if old_last > new_last:
                plan.clear_range("件数", f"{col1}{new_last + 1}:{col2}{old_last}")
            plan.block("件数", f"{col1}2", rows_2col)
            plan.fmt("件数", f"{col1}2:{col1}{new_last}", "yyyy/m/d")
        return new_last

    end_ab = sync_two_cols("A", "B", 1, all_ab)
    end_100 = sync_two_cols("J", "K", 10, ge100)
    end_500 = sync_two_cols("AA", "AB", 27, ge500)
    end_200 = sync_two_cols("AG", "AH", 33, ge200)

    for yr in years_sorted:
        if yr < 2025:
            continue
        vals = by_year[yr]
        r_idx = 3 + (yr - 2012)
        c_ge100 = sum(1 for v in vals if v >= 100.0)
        plan.set("件数", f"Q{r_idx}", f"{yr}年", "text")
        plan.set("件数", f"R{r_idx}", len(vals), "number")
        plan.set("件数", f"S{r_idx}", c_ge100, "number")
        if plan.set("件数", f"T{r_idx}", f"=S{r_idx}/R{r_idx}", "formula"):
            plan.fmt("件数", f"T{r_idx}", "0.0%")

    yr_end_row = 3 + (max_yr - 2012)
    for old_end in find_chart_ends(wb, "件数"):
        if yr_end_row > old_end:
            plan.extend_chart("件数", old_end, yr_end_row)

    pv_src_map = {
        "ピボットテーブル2": (f"A1:B{end_ab}", f"'件数'!R1C1:R{end_ab}C2"),
        "ピボットテーブル4": (f"J1:K{end_100}", f"'件数'!R1C10:R{end_100}C11"),
        "ピボットテーブル1": (f"AA1:AB{end_500}", f"'件数'!R1C27:R{end_500}C28"),
        "ピボットテーブル3": (f"AG1:AH{end_200}", f"'件数'!R1C33:R{end_200}C34"),
    }
    for pv in ws_cnt._pivots:
        if pv.name in pv_src_map:
            exp_a1, exp_r1c1 = pv_src_map[pv.name]
            cur_src = getattr(getattr(pv.cache.cacheSource, "worksheetSource", None), "ref", "")
            if cnt_changed or cur_src != exp_a1:
                plan.update_pivot("件数", pv.name, exp_r1c1)

    plan.note("件数", f"全件:{len(all_ab)}件 / 100Bq以上:{len(ge100)}件 / 200Bq以上:{len(ge200)}件 / 500Bq以上:{len(ge500)}件（{max_yr}年まで更新）")
    togo_full_records.sort(key=lambda x: (x["date"], x["place"], x["species"], x["no"]))
    return togo_full_records


# ---------------------------------------------------------------- 新設/同期シート（港湾外・海藻類・H-3・Sr-90・サマリー）
def _header_styled(ws) -> bool:
    fill = ws["A1"].fill
    rgb = getattr(getattr(fill, "start_color", None), "rgb", None)
    return bool(rgb and rgb not in ("00000000", "FFFFFFFF"))


def sync_table_sheet(wb, plan: Plan, sheet_name: str, headers: list[str], rows: list[list], date_cols: list[str]):
    """指定シートをヘッダ＋全データ行で同期する（すでに内容・書式が一致していれば操作を出さない）。"""
    exists = sheet_name in wb.sheetnames
    end_col = openpyxl.utils.get_column_letter(len(headers))
    data_unchanged = False
    if exists:
        ws = wb[sheet_name]
        cur_rows = ws.max_row - 1 if ws.cell(1, 1).value is not None else 0
        if cur_rows == len(rows) and len(rows) > 0:
            hdr_ok = all(_same(ws.cell(1, c + 1).value, headers[c]) for c in range(len(headers)))
            last_ok = all(
                _same(ws.cell(len(rows) + 1, c + 1).value,
                      rows[-1][c].strftime("%Y-%m-%d") if isinstance(rows[-1][c], dt.date) else rows[-1][c])
                for c in range(min(5, len(headers)))
            )
            if hdr_ok and last_ok:
                data_unchanged = True
                if _header_styled(ws):
                    plan.note(sheet_name, f"変更なし（{len(rows)}件）")
                    return
                # データは一致しているがヘッダ書式・フィルタ未設定の場合のみ書式を適用
                plan.style(sheet_name, f"A1:{end_col}1", bg="#1B4378", fg="#FFFFFF", bold=True, autofilter=True, freeze="A2")
                plan.autofit(sheet_name, f"A:{end_col}")
                plan.note(sheet_name, f"書式整形（ヘッダ・オートフィルタ・先頭行固定 / {len(rows)}件）")
                return
    else:
        plan.add_sheet(sheet_name)

    if exists:
        ws = wb[sheet_name]
        if ws.max_row > len(rows) + 1:
            plan.clear_range(sheet_name, f"A{len(rows) + 2}:{end_col}{ws.max_row}")

    plan.block(sheet_name, "A1", [headers] + rows)
    end_row = len(rows) + 1
    for dc in date_cols:
        if end_row >= 2:
            plan.fmt(sheet_name, f"{dc}2:{dc}{end_row}", "yyyy/m/d")
    plan.style(sheet_name, f"A1:{end_col}1", bg="#1B4378", fg="#FFFFFF", bold=True, autofilter=True, freeze="A2")
    plan.autofit(sheet_name, f"A:{end_col}")

    d_first = min((r[c] for r in rows for c in range(len(r)) if isinstance(r[c], dt.date)), default=None)
    d_last = max((r[c] for r in rows for c in range(len(r)) if isinstance(r[c], dt.date)), default=None)
    status = "新規作成" if not exists else "更新"
    plan.note(sheet_name, f"{status}: {len(rows)}件（{d_first} 〜 {d_last}）")


def build_summary_sheet(wb, plan: Plan, port_in_rows: list[dict], data: dict[str, list[dict]], pdf_count: int):
    """ブック先頭に『サマリー』シート（年別/地点別集計表4つ＋グラフ4件）を構築・最新化する。"""
    sheet = "サマリー"
    out_rows = data["port_out"]
    sw_rows = data["seaweed"]
    h3_rows = data["fish_h3"]
    sr_rows = data["fish_sr"]

    def max_d(lst):
        return max((r["date"] for r in lst if r.get("date")), default="-")

    sig = (
        f"港湾内:{len(port_in_rows)}件({max_d(port_in_rows)}) / "
        f"港湾外:{len(out_rows)}件({max_d(out_rows)}) / "
        f"海藻類:{len(sw_rows)}件({max_d(sw_rows)}) / "
        f"H-3:{len(h3_rows)}件({max_d(h3_rows)}) / "
        f"Sr-90:{len(sr_rows)}件({max_d(sr_rows)})"
    )
    exists = sheet in wb.sheetnames
    if exists:
        ws = wb[sheet]
        cur_sig = str(ws["A2"].value or "")
        if sig in cur_sig and len(ws._charts) >= 4:
            plan.note(sheet, f"変更なし（{sig}）")
            return
        plan.clear_all(sheet, "A1:N120")
    else:
        plan.add_sheet(sheet, position="first")

    # タイトル
    plan.block(sheet, "A1", [
        ["福島第一原子力発電所 魚介類・海藻類 統合サマリー"],
        [f"最終更新: {dt.datetime.now().strftime('%Y-%m-%d %H:%M')} ｜ {sig} ｜ 対象PDF:{pdf_count}件"],
    ])
    plan.style(sheet, "A1:M1", bg="#0F294A", fg="#FFFFFF", bold=True, size=13)
    plan.style(sheet, "A2:M2", bg="#EDF2F8", fg="#334155", size=9)

    # 表1: 年別 港湾内 vs 港湾外（Cs合計）比較
    in_yr = defaultdict(list)
    for r in port_in_rows:
        v = to_nd0(r["cs_total"])
        in_yr[int(r["date"][:4])].append(0.0 if v is None else v)
    out_yr = defaultdict(list)
    for r in out_rows:
        v = to_nd0(r["cs_total"])
        out_yr[int(r["date"][:4])].append(0.0 if v is None else v)
    years = sorted(set(in_yr.keys()) | set(out_yr.keys()))

    t1_title_r = 4
    t1_hdr_r = 5
    t1_data_start = 6
    t1_rows = [
        ["■ 表1：年別 港湾内 vs 港湾外（20km圏内）Cs合計 比較（ND=0として集計、単位：Bq/kg生）"],
        [
            "年",
            "港湾内 件数", "港湾内 最大", "港湾内 平均", "港湾内 中央値", "港湾内 100Bq以上", "港湾内 超過率",
            "港湾外 件数", "港湾外 最大", "港湾外 平均", "港湾外 中央値", "港湾外 100Bq以上", "港湾外 超過率",
        ],
    ]
    for y in years:
        a = in_yr.get(y, [])
        b = out_yr.get(y, [])
        def stats_cols(vs):
            if not vs:
                return [0, None, None, None, 0, 0.0]
            ov = sum(1 for x in vs if x >= 100.0)
            return [len(vs), max(vs), round(sum(vs) / len(vs), 2), round(statistics.median(vs), 2), ov, ov / len(vs)]
        t1_rows.append([f"{y}年"] + stats_cols(a) + stats_cols(b))
    t1_end = t1_data_start + len(years) - 1
    plan.block(sheet, f"A{t1_title_r}", t1_rows)
    plan.style(sheet, f"A{t1_title_r}:M{t1_title_r}", bold=True, size=10, fg="#0F294A")
    plan.style(sheet, f"A{t1_hdr_r}:M{t1_hdr_r}", bg="#1B4378", fg="#FFFFFF", bold=True, border=True)
    plan.style(sheet, f"A{t1_data_start}:M{t1_end}", border=True)
    plan.fmt(sheet, f"B{t1_data_start}:B{t1_end}", "#,##0")
    plan.fmt(sheet, f"C{t1_data_start}:E{t1_end}", "#,##0.0")
    plan.fmt(sheet, f"F{t1_data_start}:F{t1_end}", "#,##0")
    plan.fmt(sheet, f"G{t1_data_start}:G{t1_end}", "0.0%")
    plan.fmt(sheet, f"H{t1_data_start}:H{t1_end}", "#,##0")
    plan.fmt(sheet, f"I{t1_data_start}:K{t1_end}", "#,##0.0")
    plan.fmt(sheet, f"L{t1_data_start}:L{t1_end}", "#,##0")
    plan.fmt(sheet, f"M{t1_data_start}:M{t1_end}", "0.0%")

    # 表2: 海藻類 採取地点別サマリー
    t2_title_r = t1_end + 2
    t2_hdr_r = t2_title_r + 1
    t2_data_start = t2_hdr_r + 1
    sw_by_pl = defaultdict(list)
    for r in sw_rows:
        sw_by_pl[r["place"]].append(r)
    t2_rows = [
        ["■ 表2：海藻類 採取地点別サマリー（H-3 / I-129 / Cs）"],
        ["採取地点", "件数", "最新採取日", "Cs合計 最大(Bq/kg)", "Cs合計 平均(Bq/kg)", "H-3自由水 最大検出(Bq/L)", "H-3有機 最大検出(Bq/L)", "主な試料名"],
    ]
    for pl in sorted(sw_by_pl.keys()):
        lst = sw_by_pl[pl]
        cs_vs = [to_nd0(x["cs_total"]) for x in lst if to_nd0(x["cs_total"]) is not None]
        h3f = [x["h3_l_free"] for x in lst if isinstance(x["h3_l_free"], (int, float))]
        h3o = [x["h3_l_org"] for x in lst if isinstance(x["h3_l_org"], (int, float))]
        sps = "・".join(sorted({x["species"] for x in lst}))
        t2_rows.append([
            pl, len(lst), dt.date.fromisoformat(max(x["date"] for x in lst)),
            round(max(cs_vs), 2) if cs_vs else None,
            round(sum(cs_vs) / len(cs_vs), 2) if cs_vs else None,
            round(max(h3f), 4) if h3f else "全件ND/-",
            round(max(h3o), 4) if h3o else "全件ND/-",
            sps,
        ])
    t2_end = t2_data_start + len(sw_by_pl) - 1
    plan.block(sheet, f"A{t2_title_r}", t2_rows)
    plan.style(sheet, f"A{t2_title_r}:H{t2_title_r}", bold=True, size=10, fg="#15803D")
    plan.style(sheet, f"A{t2_hdr_r}:H{t2_hdr_r}", bg="#15803D", fg="#FFFFFF", bold=True, border=True)
    plan.style(sheet, f"A{t2_data_start}:H{t2_end}", border=True)
    plan.fmt(sheet, f"C{t2_data_start}:C{t2_end}", "yyyy/m/d")
    plan.fmt(sheet, f"D{t2_data_start}:E{t2_end}", "0.00")

    # 表3: 魚介類 H-3 年別サマリー
    t3_title_r = t2_end + 2
    t3_hdr_r = t3_title_r + 1
    t3_data_start = t3_hdr_r + 1
    h3_yr = defaultdict(list)
    for r in h3_rows:
        h3_yr[int(r["date"][:4])].append(r)
    h3_years = sorted(h3_yr.keys())
    t3_rows = [
        ["■ 表3：魚介類 トリチウム（H-3 組織自由水型）vs 参考海水 H-3 年別サマリー（単位：Bq/L）"],
        ["年", "件数", "魚 検出件数", "魚 H-3 平均(検出)", "魚 H-3 最大(検出)", "海水 H-3 平均(検出)", "海水 H-3 最大(検出)"],
    ]
    for y in h3_years:
        lst = h3_yr[y]
        fv = [x["h3_l_free"] for x in lst if isinstance(x["h3_l_free"], (int, float))]
        sv = [x["sw_h3"] for x in lst if isinstance(x.get("sw_h3"), (int, float))]
        t3_rows.append([
            f"{y}年", len(lst), len(fv),
            round(sum(fv) / len(fv), 4) if fv else None,
            round(max(fv), 4) if fv else None,
            round(sum(sv) / len(sv), 4) if sv else None,
            round(max(sv), 4) if sv else None,
        ])
    t3_end = t3_data_start + len(h3_years) - 1
    plan.block(sheet, f"A{t3_title_r}", t3_rows)
    plan.style(sheet, f"A{t3_title_r}:G{t3_title_r}", bold=True, size=10, fg="#0369A1")
    plan.style(sheet, f"A{t3_hdr_r}:G{t3_hdr_r}", bg="#0369A1", fg="#FFFFFF", bold=True, border=True)
    plan.style(sheet, f"A{t3_data_start}:G{t3_end}", border=True)
    plan.fmt(sheet, f"D{t3_data_start}:G{t3_end}", "0.000")

    # 表4: 魚介類 Sr-90 年別サマリー
    t4_title_r = t3_end + 2
    t4_hdr_r = t4_title_r + 1
    t4_data_start = t4_hdr_r + 1
    sr_yr = defaultdict(list)
    for r in sr_rows:
        sr_yr[int(r["date"][:4])].append(r)
    sr_years = sorted(sr_yr.keys())
    t4_rows = [
        ["■ 表4：魚介類 ストロンチウム90（Sr-90）年別サマリー（単位：Bq/kg生）"],
        ["年", "件数", "検出件数", "Sr-90 平均(検出)", "Sr-90 最大(検出)", "参考Cs合計 最大"],
    ]
    for y in sr_years:
        lst = sr_yr[y]
        sv = [x["sr90"] for x in lst if isinstance(x["sr90"], (int, float))]
        cv = [to_nd0(x["ref_cs"]) for x in lst if to_nd0(x["ref_cs"]) is not None]
        t4_rows.append([
            f"{y}年", len(lst), len(sv),
            round(sum(sv) / len(sv), 4) if sv else None,
            round(max(sv), 4) if sv else None,
            round(max(cv), 1) if cv else None,
        ])
    t4_end = t4_data_start + len(sr_years) - 1
    plan.block(sheet, f"A{t4_title_r}", t4_rows)
    plan.style(sheet, f"A{t4_title_r}:F{t4_title_r}", bold=True, size=10, fg="#6D28D9")
    plan.style(sheet, f"A{t4_hdr_r}:F{t4_hdr_r}", bg="#6D28D9", fg="#FFFFFF", bold=True, border=True)
    plan.style(sheet, f"A{t4_data_start}:F{t4_end}", border=True)
    plan.fmt(sheet, f"D{t4_data_start}:E{t4_end}", "0.000")
    plan.fmt(sheet, f"F{t4_data_start}:F{t4_end}", "#,##0.0")

    plan.autofit(sheet, "A:M")

    # ネイティブExcelグラフ4件（右側O列以降に整列配置）
    plan.add_chart(
        sheet, "Chart_CsMean", "line", "港湾内 vs 港湾外：Cs合計 年別平均推移（対数軸, Bq/kg生）",
        left=860, top=42, width=480, height=235,
        x_range=f"A{t1_data_start}:A{t1_end}",
        series=[
            {"name": "港湾内 平均", "y_range": f"D{t1_data_start}:D{t1_end}", "color": "#D9483B"},
            {"name": "港湾外 平均", "y_range": f"J{t1_data_start}:J{t1_end}", "color": "#1D6FD6"},
        ],
        log_y=True,
    )
    plan.add_chart(
        sheet, "Chart_CsRate100", "col", "港湾内 vs 港湾外：100 Bq/kg以上の割合推移",
        left=860, top=290, width=480, height=235,
        x_range=f"A{t1_data_start}:A{t1_end}",
        series=[
            {"name": "港湾内 超過率", "y_range": f"G{t1_data_start}:G{t1_end}", "color": "#D9483B"},
            {"name": "港湾外 超過率", "y_range": f"M{t1_data_start}:M{t1_end}", "color": "#1D6FD6"},
        ],
    )
    plan.add_chart(
        sheet, "Chart_H3", "line", "魚介類 H-3（組織自由水型）vs 参考海水 H-3 年別平均（Bq/L）",
        left=860, top=538, width=480, height=235,
        x_range=f"A{t3_data_start}:A{t3_end}",
        series=[
            {"name": "魚介類 H-3平均", "y_range": f"D{t3_data_start}:D{t3_end}", "color": "#0284C7"},
            {"name": "参考海水 H-3平均", "y_range": f"F{t3_data_start}:F{t3_end}", "color": "#F59E0B"},
        ],
    )
    plan.add_chart(
        sheet, "Chart_Sr90", "line", "魚介類 Sr-90 年別推移（検出最大・平均, Bq/kg生）",
        left=860, top=786, width=480, height=235,
        x_range=f"A{t4_data_start}:A{t4_end}",
        series=[
            {"name": "Sr-90 最大", "y_range": f"E{t4_data_start}:E{t4_end}", "color": "#7C3AED"},
            {"name": "Sr-90 平均", "y_range": f"D{t4_data_start}:D{t4_end}", "color": "#A78BFA"},
        ],
    )
    plan.note(sheet, f"{'更新' if exists else '新規作成（先頭配置）'}: 年別比較表・海藻類/H-3/Sr-90集計表＋グラフ4件")


def build_new_sheets(wb, plan: Plan, data: dict[str, list[dict]]):
    # 1) 港湾外（20km圏内海域・港湾内を除く γ線 Cs）
    out_headers = ["魚種(部位)", "No.", "場所", "採取日", "Cs-134", "Cs-137", "Cs合計", "Cs合計(ND:0)", "分析機関", "出典PDF"]
    out_rows = []
    for r in data["port_out"]:
        nd0 = to_nd0(r["cs_total"])
        out_rows.append([
            r["species"],
            r["no"] or None,
            r["place"],
            dt.date.fromisoformat(r["date"]),
            r["cs134"],
            r["cs137"],
            r["cs_total"],
            0.0 if nd0 is None else nd0,
            r["lab"] or None,
            r["pdf"],
        ])
    sync_table_sheet(wb, plan, "港湾外", out_headers, out_rows, date_cols=["D"])

    # 2) 海藻類（H-3 / I-129 / Cs 全項目）
    sw_headers = [
        "採取地点", "試料名", "採取日",
        "H-3 組織自由水型(Bq/L)", "H-3 有機結合型(Bq/L)",
        "H-3 組織自由水型(Bq/kg生)", "H-3 有機結合型(Bq/kg生)",
        "I-129(Bq/kg生)", "Cs-134(Bq/kg生)", "Cs-137(Bq/kg生)", "Cs合計(Bq/kg生)", "Cs合計(ND:0)",
        "分析機関", "出典PDF",
    ]
    sw_rows = []
    for r in data["seaweed"]:
        nd0 = to_nd0(r["cs_total"])
        sw_rows.append([
            r["place"], r["species"], dt.date.fromisoformat(r["date"]),
            r["h3_l_free"], r["h3_l_org"], r["h3_kg_free"], r["h3_kg_org"],
            r["i129"], r["cs134"], r["cs137"], r["cs_total"], nd0,
            r["lab"] or None, r["pdf"],
        ])
    sync_table_sheet(wb, plan, "海藻類", sw_headers, sw_rows, date_cols=["C"])

    # 3) 魚介類(H-3)
    h3_headers = [
        "採取地点", "魚種(部位)", "No.", "採取日",
        "H-3 組織自由水型(Bq/L)", "H-3 有機結合型(Bq/L)",
        "H-3 組織自由水型(Bq/kg生)", "H-3 有機結合型(Bq/kg生)",
        "参考Cs合計(Bq/kg生)", "分析機関", "参考海水採取日", "参考海水H-3(Bq/L)", "出典PDF",
    ]
    h3_rows = []
    for r in data["fish_h3"]:
        h3_rows.append([
            r["place"], r["species"], r["no"] or None, dt.date.fromisoformat(r["date"]),
            r["h3_l_free"], r["h3_l_org"], r["h3_kg_free"], r["h3_kg_org"],
            r["ref_cs"], r["lab"] or None,
            dt.date.fromisoformat(r["sw_date"]) if r.get("sw_date") else None,
            r.get("sw_h3"), r["pdf"],
        ])
    sync_table_sheet(wb, plan, "魚介類(H-3)", h3_headers, h3_rows, date_cols=["D", "K"])

    # 4) 魚介類(Sr-90)
    sr_headers = ["採取地点", "魚種(部位)", "No.", "採取日", "Sr-90(Bq/kg生)", "参考Cs合計(Bq/kg生)", "分析機関", "出典PDF"]
    sr_rows = []
    for r in data["fish_sr"]:
        sr_rows.append([
            r["place"], r["species"], r["no"] or None, dt.date.fromisoformat(r["date"]),
            r["sr90"], r["ref_cs"], r["lab"] or None, r["pdf"],
        ])
    sync_table_sheet(wb, plan, "魚介類(Sr-90)", sr_headers, sr_rows, date_cols=["D"])


def main():
    ap = argparse.ArgumentParser(description="福島第一 魚介類・海藻類データ自動更新（plan.json生成）")
    ap.add_argument("--workbook", required=True, help="対象Excelブックのパス")
    ap.add_argument("--out", required=True, help="plan.json と report.md の出力フォルダ")
    ap.add_argument("--dashboard", default="", help="インタラクティブHTMLダッシュボードの出力パス（既定: output/fish_dashboard.html）")
    ap.add_argument("--offline", action="store_true", help="ネットワーク取得をスキップしローカルキャッシュのみで実行")
    args = ap.parse_args()

    wb_path = Path(args.workbook).resolve()
    if not wb_path.exists():
        raise FileNotFoundError(f"ブックが見つかりません: {wb_path}")

    out_dir = Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    dash_path = Path(args.dashboard).resolve() if args.dashboard else (TOOL_DIR / "output" / "fish_dashboard.html")

    print("1/3 東京電力アーカイブからPDF一覧を取得・確認中 ...")
    pdf_paths = discover_and_download_pdfs(offline=args.offline)
    print(f"    対象PDF総数: {len(pdf_paths)} 件")

    print("2/3 PDFを解析・統合中（キャッシュ利用） ...")
    data = load_and_parse_all(pdf_paths)
    for k, v in data.items():
        print(f"    {k:10s}: {len(v):6d} 件")

    print(f"3/3 ブックとの差分を計算＆ダッシュボード生成中: {wb_path.name} ...")
    wb = openpyxl.load_workbook(wb_path, data_only=False)
    plan = Plan(wb)
    togo_full_records = plan_port_in_updates(wb, plan, data["port_in"])
    build_new_sheets(wb, plan, data)
    build_summary_sheet(wb, plan, togo_full_records, data, len(pdf_paths))

    # インタラクティブHTMLダッシュボードを自動生成
    build_dashboard.generate_dashboard(togo_full_records, data, dash_path)
    plan.note("HTMLダッシュボード", f"出力完了: {dash_path}（{dash_path.stat().st_size / 1024:.0f} KB）")

    plan_json = {
        "workbook": str(wb_path),
        "generated_at": dt.datetime.now().isoformat(timespec="seconds"),
        "ops": plan.ops,
        "charts": plan.charts,
        "pivots": plan.pivots,
    }
    plan_file = out_dir / "plan.json"
    plan_file.write_text(json.dumps(plan_json, ensure_ascii=False, indent=2), encoding="utf-8")

    # レポート作成
    rep = [
        f"# 福島第一 魚介類・海藻類データ 更新レポート",
        f"- 生成日時: {plan_json['generated_at']}",
        f"- 対象ブック: `{wb_path}`",
        f"- 対象PDF総数: {len(pdf_paths)} 件",
        f"- 書き込み操作数: {len(plan.ops)} 件 / グラフ延長: {len(plan.charts)} 件 / ピボット更新: {len(plan.pivots)} 件",
        "",
    ]
    for sec, lines in plan.report.items():
        rep.append(f"## {sec}")
        for ln in lines:
            rep.append(f"- {ln}")
        rep.append("")
    report_text = "\n".join(rep)
    (out_dir / "report.md").write_text(report_text, encoding="utf-8")
    print("\n" + report_text)


if __name__ == "__main__":
    main()
