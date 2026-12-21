# -*- coding: utf-8 -*-
"""
福一事故各種データ集 自動更新ツール（データ取得・更新計画の作成）

東京電力の公開資料から最新データを取得し、Excelブックとの差分を
「更新計画（plan.json）」と「レポート（report.md）」として出力する。
実際のExcelへの書き込みは apply_plan.ps1（Excel本体をCOM経由で操作）が行う。
（openpyxlで保存するとグラフが消えるため、書き込みはExcel本体に任せる）

対象シート:
  処理水放出量 … 東電「放出実績」ページ（HTML）
  不適合状況   … 東電「不適合の発生・処理状況」四半期PDF
  被ばく線量   … 東電「作業者の被ばく線量の評価状況」月次PDF（表３ 年度累積線量）
  トラブル     … 東電「報道関係各位一斉メール」一覧と本文
  作業員       … 「廃炉・汚染水・処理水対策の概要」PDFのグラフ（画像のため手入力）
"""
import argparse
import datetime as dt
import io
import json
import os
import re
import sys
import time
import unicodedata
from pathlib import Path

import openpyxl
import pdfplumber
import pymupdf
import requests
from bs4 import BeautifulSoup

BASE = "https://www.tepco.co.jp"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) fukushima-data-updater"}
TOOL_DIR = Path(__file__).resolve().parent
CACHE = TOOL_DIR / "cache"

session = requests.Session()
session.headers.update(UA)


# ---------------------------------------------------------------- 共通
def nfkc(s):
    return unicodedata.normalize("NFKC", s or "")


def get(url, binary=False, retries=5):
    last = None
    for i in range(retries):
        try:
            time.sleep(0.3)  # 連続アクセスで遮断（Access Denied）されないよう少し間を空ける
            r = session.get(url, timeout=60)
            if r.status_code == 404:
                return None
            r.raise_for_status()
            if binary:
                return r.content
            if r.encoding in (None, "ISO-8859-1"):
                r.encoding = r.apparent_encoding
            return r.text
        except requests.RequestException as e:
            last = e
            time.sleep(5 * (i + 1))
    raise RuntimeError(f"取得失敗: {url} ({last})")


def soup(url):
    html = get(url)
    return BeautifulSoup(html, "lxml") if html else None


def get_pdf(url):
    """PDFを取得（cacheフォルダに保存し、2回目以降は再利用）"""
    CACHE.mkdir(exist_ok=True)
    name = re.sub(r"[^\w.\-]", "_", url.split("://", 1)[-1])
    p = CACHE / name
    if not p.exists():
        for i in range(3):  # 混雑時にPDFでない応答（HTMLのエラーページなど）が返ることがある
            data = get(url, binary=True)
            if data is None:
                return None
            if data[:5] == b"%PDF-":
                break
            time.sleep(3 * (i + 1))
        else:
            return None
        p.write_bytes(data)
    return p


def pdf_text(path):
    with pdfplumber.open(path) as pdf:
        return "\n".join((pg.extract_text() or "") for pg in pdf.pages)


def col_row(cell):
    m = re.match(r"([A-Z]+)(\d+)$", cell)
    return m.group(1), int(m.group(2))


class Plan:
    def __init__(self, wb):
        self.wb = wb
        self.ops = []
        self.charts = {}  # sheet -> (old_end, new_end)
        self.report = {}  # section -> list of lines

    def note(self, section, line):
        self.report.setdefault(section, []).append(line)

    def set(self, sheet, cell, value, typ=None):
        old = self.wb[sheet][cell].value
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
        self.ops.append({"sheet": sheet, "cell": cell, "type": typ, "value": value,
                         "old": None if old is None else str(old)})
        return True

    def insert_rows(self, sheet, row, count):
        """row行目の上に count 行を挿入（下の行・グラフ範囲・数式はExcelが自動でずらす）"""
        if count > 0:
            self.ops.append({"sheet": sheet, "type": "insert_rows", "row": row, "count": count})

    def row(self, sheet, row, start_col, values):
        """挿入した新しい行に、start_col から右へ値をまとめて書く（None は空欄）"""
        out = []
        for v in values:
            if isinstance(v, (dt.date, dt.datetime)):
                v = {"date": v.strftime("%Y-%m-%d")}
            out.append(v)
        self.ops.append({"sheet": sheet, "type": "row", "cell": f"{start_col}{row}", "values": out})

    def add_sheet(self, sheet):
        """ブックの末尾に新しいシートを追加"""
        self.ops.append({"sheet": sheet, "type": "add_sheet"})

    def block(self, sheet, cell, rows):
        """cell を左上に、2次元の値をまとめて書く（行ごとの長さが違ってよい）"""
        width = max(len(r) for r in rows)
        out = []
        for r in rows:
            line = []
            for v in list(r) + [None] * (width - len(r)):
                if isinstance(v, (dt.date, dt.datetime)):
                    v = {"date": v.strftime("%Y-%m-%d")}
                line.append(v)
            out.append(line)
        self.ops.append({"sheet": sheet, "type": "block", "cell": cell, "values": out})

    def fmt(self, sheet, rng, numfmt):
        self.ops.append({"sheet": sheet, "type": "numfmt", "cell": rng, "value": numfmt})

    def extend_chart(self, sheet, old_end, new_end):
        if new_end <= old_end:
            return
        prev = self.charts.get(sheet)
        if prev:
            old_end = min(prev[0], old_end)
            new_end = max(prev[1], new_end)
        self.charts[sheet] = (old_end, new_end)


def _same(old, new):
    if old is None:
        return new in (None, "")
    if isinstance(old, (int, float)) and isinstance(new, (int, float)):
        return abs(float(old) - float(new)) < 1e-9
    if isinstance(old, (dt.date, dt.datetime)):
        return old.strftime("%Y-%m-%d") == str(new)
    return str(old).strip() == str(new).strip()


def chart_end(wb, sheet, col):
    """そのシートを参照するグラフ系列の最終行（openpyxlで読める範囲）"""
    ends = []
    for ws in wb.worksheets:
        for ch in ws._charts:
            for s in ch.series:
                ref = s.val.numRef.f if s.val is not None and s.val.numRef is not None else ""
                m = re.search(r"'?(.+?)'?!\$([A-Z]+)\$\d+:\$[A-Z]+\$(\d+)", ref or "")
                if m and m.group(1) == sheet and m.group(2) == col:
                    ends.append(int(m.group(3)))
    return max(ends) if ends else None


# ---------------------------------------------------------------- 処理水放出量
DIS_URL = BASE + "/decommission/progress/watertreatment/performance_of_discharges/"
SEC_DIS = "処理水放出量"


def parse_discharge_page(url):
    s = soup(url)
    if s is None:
        return []
    mon = {}
    t = s.find("table", class_="table_results_of_marine_monitoring")
    if t:
        for tr in t.find_all("tr"):
            c = [nfkc(x.get_text(" ", strip=True)) for x in tr.find_all(["th", "td"])]
            m = re.match(r"(\d+)回目", c[0]) if c else None
            if m and len(c) >= 2:
                v = c[1]
                mm = re.search(r"最大\s*([\d.]+)", v)
                mon[int(m.group(1))] = float(mm.group(1)) if mm else ("N.D." if "検出せず" in v else None)
    recs = []
    for t in s.find_all("table"):
        if "放出期間" not in t.get_text():
            continue
        for tr in t.find_all("tr"):
            c = [nfkc(x.get_text(" ", strip=True)) for x in tr.find_all(["th", "td"])]
            m = re.match(r"(\d+)回目", c[0]) if c else None
            if not m or len(c) < 8:
                continue
            p = re.findall(r"(\d{4})年(\d+)月(\d+)日", c[4])
            if len(p) < 2:
                continue
            vol = re.search(r"([\d,]+)", c[6])
            tot = re.search(r"([\d.]+)\s*兆", c[7])
            n = int(m.group(1))
            recs.append({
                "n": n,
                "start": dt.date(*map(int, p[0])),
                "end": dt.date(*map(int, p[1])),
                "vol": int(vol.group(1).replace(",", "")) if vol else None,
                "tritium": float(tot.group(1)) if tot else None,
                "max3km": mon.get(n),
                "url": url,
            })
    return recs


def update_discharge(plan):
    ws = plan.wb["処理水放出量"]
    last_row, year_ctx, last_start = None, None, None
    missing_rows = []  # (row, start_date) where F/G/H has any blank cell
    for r in range(20, ws.max_row + 1):
        if isinstance(ws.cell(r, 4).value, int):
            year_ctx = ws.cell(r, 4).value
        e = ws.cell(r, 5).value
        m = re.match(r"(\d+)/(\d+)", str(e or ""))
        if m and year_ctx:
            st_d = dt.date(year_ctx, int(m.group(1)), int(m.group(2)))
            last_row = r
            last_start = st_d
            if any(ws.cell(r, c).value in (None, "") for c in (6, 7, 8)):
                missing_rows.append((r, st_d))
    if not last_row:
        plan.note(SEC_DIS, "⚠ シートの表（20行目以降）を認識できませんでした。")
        return
    last_fy = last_start.year if last_start.month >= 4 else last_start.year - 1
    min_fy = min([last_fy] + [d.year if d.month >= 4 else d.year - 1 for _, d in missing_rows])
    recs = parse_discharge_page(DIS_URL)
    if not recs:
        plan.note(SEC_DIS, "⚠ 放出実績ページの表を読み取れませんでした（ページ構成が変わった可能性）。")
        return
    cur_fy = recs[0]["start"].year if recs[0]["start"].month >= 4 else recs[0]["start"].year - 1
    for fy in range(min_fy, cur_fy):
        recs += parse_discharge_page(f"{DIS_URL}{fy}/")
    by_start = {x["start"]: x for x in recs}

    # 既存行の未公表項目（3km以内最大濃度G列など）を自動補完
    filled = 0
    for mr, st_d in missing_rows:
        x = by_start.get(st_d)
        if not x:
            continue
        ch = False
        if ws.cell(mr, 6).value in (None, "") and x["tritium"] is not None:
            ch |= plan.set("処理水放出量", f"F{mr}", x["tritium"])
        if ws.cell(mr, 7).value in (None, "") and x["max3km"] is not None:
            ch |= plan.set("処理水放出量", f"G{mr}", x["max3km"], "text" if x["max3km"] == "N.D." else None)
        if ws.cell(mr, 8).value in (None, "") and x["vol"] is not None:
            ch |= plan.set("処理水放出量", f"H{mr}", x["vol"])
        if ch:
            filled += 1
            plan.note(SEC_DIS, f"補完 {mr}行 ({st_d:%Y/%m/%d}開始): トリチウム{x['tritium']}兆Bq "
                               f"3km最大{x['max3km']} 放出量{x['vol']}m3")

    new = sorted([x for x in by_start.values() if x["start"] > last_start], key=lambda x: x["start"])
    if not new:
        if not filled:
            plan.note(SEC_DIS, f"新しい放出はありません（シート最終: {last_start:%Y/%m/%d}開始の回）。")
        else:
            plan.note(SEC_DIS, f"出典: {DIS_URL}")
        return
    row = last_row
    for x in new:
        row += 1
        if x["start"].year != year_ctx:
            plan.set("処理水放出量", f"D{row}", x["start"].year)
            year_ctx = x["start"].year
        s, e = x["start"], x["end"]
        plan.set("処理水放出量", f"E{row}", f"{s.month}/{s.day}～{e.month}/{e.day}", "text")
        if x["tritium"] is not None:
            plan.set("処理水放出量", f"F{row}", x["tritium"])
        if x["max3km"] is not None:
            plan.set("処理水放出量", f"G{row}", x["max3km"], "text" if x["max3km"] == "N.D." else None)
        if x["vol"] is not None:
            plan.set("処理水放出量", f"H{row}", x["vol"])
        plan.note(SEC_DIS, f"追加 {row}行: {s:%Y/%m/%d}～{e:%m/%d} トリチウム{x['tritium']}兆Bq "
                           f"3km最大{x['max3km']} 放出量{x['vol']}m3")
        if x["max3km"] is None:
            plan.note(SEC_DIS, f"  ⚠ {row}行の3km以内最大濃度はまだ公表されていません（公表され次第、次回実行時に自動補完されます）。")
    end = chart_end(plan.wb, "処理水放出量", "F")
    if end:
        plan.extend_chart("処理水放出量", end, row)
    plan.note(SEC_DIS, f"出典: {DIS_URL}")


# ---------------------------------------------------------------- 不適合状況
DEV_URL = BASE + "/decommission/data/deviation/"
SEC_DEV = "不適合状況"


def parse_futeki_pdf(path):
    """{(年度, 四半期): {"G": {...}, "CAQ": {...}, "total": n, "periods": [...]}}"""
    text = nfkc(pdf_text(path))
    out = {}
    for chunk in re.split(r"添付資料\s*-\s*\d", text)[1:]:
        h = re.search(r"(\d{4})年度第(\d)四半期分\s*\((\d{4})年(\d+)月(\d+)日\s*~\s*(\d{4})年(\d+)月(\d+)日\)", chunk)
        if not h:
            continue  # 過去年度分（添付資料-3）など
        key = (int(h.group(1)), int(h.group(2)))
        d = out.setdefault(key, {"G": {}, "CAQ": {}, "total": 0, "periods": []})
        d["periods"].append(tuple(int(h.group(i)) for i in range(3, 9)))
        for g in ("GIII", "GII", "GI"):
            m = re.search(rf"^{g}\s+(\d+)", chunk, re.M)
            if m:
                d["G"][g] = d["G"].get(g, 0) + int(m.group(1))
        m = re.search(r"^対象外\s+(\d+)", chunk, re.M)
        if m:
            d["G"]["対象外"] = d["G"].get("対象外", 0) + int(m.group(1))
        for k, pat in (("CAQ高", r"^CAQ高\s+(\d+)"), ("CAQ中", r"^CAQ中\s+(\d+)"),
                       ("CAQ低", r"^CAQ低\s+(\d+)"), ("Non-CAQ", r"^Non\W?CAQ\s+(\d+)")):
            m = re.search(pat, chunk, re.M)
            if m:
                d["CAQ"][k] = d["CAQ"].get(k, 0) + int(m.group(1))
        m = re.search(r"^総計\s+(\d+)", chunk, re.M)
        if m:
            d["total"] += int(m.group(1))
    return out


def update_futeki(plan):
    ws = plan.wb["不適合状況"]
    s = soup(DEV_URL)
    links = []
    for a in s.find_all("a", href=True):
        if re.search(r"第\s*\d\s*四半期", a.get_text()) and a["href"].endswith(".pdf"):
            links.append(requests.compat.urljoin(DEV_URL, a["href"]))
    if not links:
        plan.note(SEC_DEV, "⚠ 四半期報告PDFへのリンクが見つかりませんでした。")
        return
    data = {}
    for u in links:
        p = get_pdf(u)
        if p:
            for k, v in parse_futeki_pdf(p).items():
                v["url"] = u
                data[k] = v
    # シートの行（年度・四半期）を把握
    rows, fy, last_b = {}, None, 2
    for r in range(3, 46):
        a, b = ws.cell(r, 1).value, ws.cell(r, 2).value
        m = re.match(r"(\d{4})年度", str(a or ""))
        if m:
            fy = int(m.group(1))
        mq = re.match(r"(\d)Q", str(b or ""))
        if mq and fy:
            rows[(fy, int(mq.group(1)))] = r
            last_b = r
    caq_cols = {"CAQ高": "J", "CAQ中": "K", "CAQ低": "L", "Non-CAQ": "M"}
    g_cols = {"GI": "D", "GII": "E", "GIII": "F", "対象外": "G"}
    max_row = 0
    for key in sorted(data):
        d = data[key]
        r = rows.get(key)
        if r is None:
            r = last_b + 1
            if r > 45:
                plan.note(SEC_DEV, f"⚠ {key[0]}年度{key[1]}Q を書く行がありません（46行目以降は別の表）。")
                continue
            if key[1] == 1 or all(k[0] != key[0] for k in rows):
                plan.set("不適合状況", f"A{r}", f"{key[0]}年度")
            plan.set("不適合状況", f"B{r}", f"{key[1]}Q")
            rows[key] = last_b = r
        changed = plan.set("不適合状況", f"C{r}", f"{d['total']}件")
        for g, c in g_cols.items():
            if g in d["G"]:
                changed |= plan.set("不適合状況", f"{c}{r}", d["G"][g])
        for k, c in caq_cols.items():
            if k in d["CAQ"]:
                changed |= plan.set("不適合状況", f"{c}{r}", d["CAQ"][k])
                for kk, cc in caq_cols.items():
                    if ws[f"{cc}2"].value is None:
                        plan.set("不適合状況", f"{cc}2", kk)
        if d["CAQ"]:
            plan.set("不適合状況", f"H{r}", f"=SUM(D{r}:G{r})+SUM(J{r}:M{r})")
        else:
            plan.set("不適合状況", f"H{r}", f"=SUM(D{r}:G{r})")
        p0, p1 = d["periods"][0], d["periods"][-1]
        if ws.cell(r, 9).value is None:
            plan.set("不適合状況", f"I{r}", f"{p0[0]}年{p0[1]}月{p0[2]}日～{p1[4]}月{p1[5]}日")
        if changed:
            old = ws.cell(r, 3).value
            plan.note(SEC_DEV, f"{key[0]}年度{key[1]}Q（{r}行）: 計{d['total']}件 "
                               f"G区分{d['G'] or '-'} CAQ区分{d['CAQ'] or '-'}"
                               + (f"（従来の値: {old}）" if old else "（新規）"))
            max_row = max(max_row, r)
    if max_row:
        end = chart_end(plan.wb, "不適合状況", "D")
        if end:
            plan.extend_chart("不適合状況", end, max_row)
        if any(d["CAQ"] for d in data.values()):
            plan.note(SEC_DEV, "※ 2026年8月以降は東電の区分が「グレード(GⅠ〜GⅢ)」から「CAQ影響度」に変わったため、"
                               "CAQ区分の件数はJ〜M列に記入しています（既存グラフはD〜G列のみ）。")
    else:
        plan.note(SEC_DEV, "新しいデータはありません。")
    for u in links:
        plan.note(SEC_DEV, f"出典: {u}")


# ---------------------------------------------------------------- 被ばく線量
EXP_URL = BASE + "/decommission/information/newsrelease/exposure/"
SEC_EXP = "被ばく線量"


def parse_exposure_table3(path):
    """表３ 年度累積線量 の最新月列（5月単月1列・6月以降2列比較の両方に対応）の 東電/協力企業 人数・最大・平均"""
    text = nfkc(pdf_text(path))
    i = text.find("表3 年度累積線量")
    if i < 0:
        return None
    t = text[i:i + 2500]
    end_i = t.find("※")
    if end_i > 0:
        t = t[:end_i]
    # 「R8.4~R8.5月」と単月「R8.4月」の両方にマッチ
    rng = re.findall(r"R(\d+)\.(\d+)(?:~R(\d+)\.(\d+))?月", t)
    if not rng:
        return None
    idx_col = 1 if len(rng) >= 2 else 0
    r = rng[idx_col]
    y1, m1 = int(r[0]) + 2018, int(r[1])
    y2, m2 = (int(r[2]) + 2018, int(r[3])) if r[2] else (y1, m1)
    lbl = f"R{r[0]}.{r[1]}～R{r[2]}.{r[3]}月" if r[2] else f"R{r[0]}.{r[1]}月"
    res = {"from": (y1, m1), "to": (y2, m2), "label": lbl}
    off = 3 if idx_col == 1 else 0
    num = r"(\d[\d.]*(?:\s+(?:-?[\d.]+|-)){2,}.*)$"  # 見出し行「計 計 計」を避け、数値の並ぶ行だけ拾う
    totals = {}
    for key, pat in (("count", r"^計\s+" + num), ("max", r"^最大\(mSv\)\s+" + num), ("avg", r"^平均\(mSv\)\s+" + num)):
        m = re.search(pat, t, re.M)
        if not m:
            return None
        v = m.group(1).split()
        if len(v) < off + 3:
            return None
        conv = int if key == "count" else float
        try:
            a, b, c = conv(v[off]), conv(v[off + 1]), conv(v[off + 2])
        except ValueError:
            return None
        res[key] = (a, b)
        totals[key] = c
    # 様式変更による列ズレ検知（人数合計・最大値整合・最大≧平均）
    c_t, c_c = res["count"]
    m_t, m_c = res["max"]
    a_t, a_c = res["avg"]
    if c_t <= 0 or c_c <= 0 or abs((c_t + c_c) - totals["count"]) > 1:
        return None
    if m_t < 0 or m_c < 0 or abs(max(m_t, m_c) - totals["max"]) > 0.1:
        return None
    if a_t < 0 or a_c < 0 or m_t < a_t or m_c < a_c:
        return None
    return res


def update_exposure(plan):
    ws = plan.wb["被ばく線量"]
    s = soup(EXP_URL)
    pdfs = []
    for a in s.find_all("a", href=True):
        m = re.search(r"exposure_(\d{8})-j\.pdf$", a["href"])
        if m:
            pdfs.append((dt.datetime.strptime(m.group(1), "%Y%m%d").date(), requests.compat.urljoin(EXP_URL, a["href"])))
    pdfs = sorted(set(pdfs))
    if not pdfs:
        plan.note(SEC_EXP, "⚠ 月次PDFのリンクが見つかりませんでした。")
        return
    year_rows = {}
    last_row = 2
    for r in range(3, ws.max_row + 1):
        if isinstance(ws.cell(r, 2).value, int):
            year_rows[ws.cell(r, 2).value] = r
            last_row = r
    last_fy = max(year_rows)
    latest_date = pdfs[-1][0]
    cur_fy = latest_date.year if latest_date.month >= 5 else latest_date.year - 1
    any_change = False
    for fy in range(last_fy, cur_fy + 1):
        # 確定値: 翌年4〜5月公表分（〜3月末のデータ）
        res = None
        for d, u in pdfs:
            if d.year == fy + 1 and d.month in (4, 5):
                cand = parse_exposure_table3(get_pdf(u))
                if cand and cand["to"] == (fy + 1, 3):
                    res, src, status = cand, u, "確定"
                    break
        if res is None:
            for d, u in reversed(pdfs):
                cand = parse_exposure_table3(get_pdf(u))
                if cand and cand["from"] == (fy, 4):
                    res, src, status = cand, u, "暫定"
                    break
        if res is None:
            plan.note(SEC_EXP, f"⚠ {fy}年度の表３を取得できませんでした。")
            continue
        r = year_rows.get(fy)
        if r is None:
            r = last_row = last_row + 1
            for c in ("B", "F", "J"):
                plan.set("被ばく線量", f"{c}{r}", fy)
        ch = False
        ch |= plan.set("被ばく線量", f"C{r}", res["count"][0])
        ch |= plan.set("被ばく線量", f"D{r}", res["count"][1])
        ch |= plan.set("被ばく線量", f"G{r}", res["avg"][0])
        ch |= plan.set("被ばく線量", f"H{r}", res["avg"][1])
        ch |= plan.set("被ばく線量", f"K{r}", res["max"][0])
        ch |= plan.set("被ばく線量", f"L{r}", res["max"][1])
        plan.set("被ばく線量", f"M{r}", f"{res['label']} {status}")
        if ch:
            any_change = True
            plan.note(SEC_EXP, f"{fy}年度（{r}行, {res['label']} {status}）: 人数 東電{res['count'][0]}/協力{res['count'][1]}"
                               f" 平均{res['avg'][0]}/{res['avg'][1]}mSv 最大{res['max'][0]}/{res['max'][1]}mSv  出典: {src}")
    if not any_change:
        plan.note(SEC_EXP, "変更はありません。")
    plan.note(SEC_EXP, "※ 年度途中の値は「暫定」としてM列に注記します。年度が確定すると次回実行時に上書きされます。")


# ---------------------------------------------------------------- トラブル
MAIL_URL = BASE + "/press/mail/{y}/"
SEC_TRB = "トラブル"
EXCLUDE = re.compile(r"会見|ご案内|非開催|開催日|柏崎|福島第二|東通|取材")


def parse_date_jp(v):
    if isinstance(v, (dt.date, dt.datetime)):
        return v.date() if isinstance(v, dt.datetime) else v
    m = re.search(r"(\d{4})年\s*(\d+)月\s*(\d+)", nfkc(str(v or "")))
    return dt.date(*map(int, m.groups())) if m else None


def norm_title(t):
    t = nfkc(t)
    t = re.sub(r"[(【\[]続報\d*[)】\]]\s*$", "", t.strip())
    t = re.sub(r"^(?:\W*福島第一原子力発電所\s+)+", "", t)  # 東電側で接頭辞が重複している件名もある
    return t.strip()


def mail_body(url):
    s = soup(url)
    if s is None:
        return ""
    lines = [l.strip() for l in s.get_text("\n").split("\n")]
    lines = [l for l in lines if l]
    try:
        i = lines.index("東京電力ホールディングス株式会社")
    except ValueError:
        return ""
    body = []
    for l in lines[i + 1:]:
        if re.sub(r"\s", "", l) in ("以上", "関連プレスリリース"):
            break
        body.append(l)
    return "\n".join(body)


def title_key(title):
    return re.sub(r"\s", "", norm_title(title))


def trouble_mails(since):
    """since 以降の福島第一の一斉メールを古い順に [(日付, 件名, URL)]（一覧ページは新しい順に並んでいる）"""
    out = []
    for y in range(since.year, dt.date.today().year + 1):
        s = soup(MAIL_URL.format(y=y))
        if s is None:
            continue
        page = []
        for dtag in s.find_all("dt"):
            d = parse_date_jp(dtag.get_text())
            dd = dtag.find_next_sibling("dd")
            a = dd.find("a", href=True) if dd else None
            # 同日の後続事案・続報を取りこぼさないよう d < since のみスキップ
            if not d or not a or d < since:
                continue
            title = a.get_text(" ", strip=True)
            if not EXCLUDE.search(title):
                page.append((d, title, requests.compat.urljoin(BASE, a["href"])))
        out += sorted(reversed(page), key=lambda x: x[0])  # 安定ソートなので同日内は公表順のまま
    return out


def group_incidents(mails):
    """メールを事案ごとにまとめる。「続報」の付かないメールは、同じ件名でも新しい事案の第1報とみなす"""
    out, current = [], {}
    for d, title, url in mails:
        k = title_key(title)
        followup = "続報" in title
        if followup and k in current:
            current[k]["urls"].append(url)
            continue
        g = {"key": k, "date": d, "title": norm_title(title), "urls": [url], "orphan": followup}
        out.append(g)
        current[k] = g
    return out


def match_incidents(incidents, rows):
    """事案を既存行と突き合わせる。rows: [(件名キー, 日付, 行の識別子, 自動取得の行か)]
    → (既存行への続報 [(識別子, 事案)], 新しい事案 [事案])"""
    followups, new, used = [], [], set()
    for g in incidents:
        best = None
        for k, d, ref, auto in rows:
            if k != g["key"] or d is None:
                continue
            gap = (g["date"] - d).days
            if g["orphan"]:            # 第1報が取得範囲より前にある続報 → 直近の同名事案へ
                ok = 0 <= gap <= 60
            else:                      # 手入力の行は公表日と発生日が1日ずれることがある
                ok = ref not in used and abs(gap) <= (0 if auto else 1)
            if ok and (best is None or abs(gap) < best[0]):
                best = (abs(gap), ref)
        if best is None:
            new.append(g)
            continue
        used.add(best[1])
        if g["orphan"] or len(g["urls"]) > 1:
            followups.append((best[1], g))
    return followups, new


def incident_body(urls):
    """事案の本文。最新の続報がそれまでの内容を含まない場合は全報をつなげる"""
    body = mail_body(urls[-1])
    if len(urls) > 1 and "お知らせ済み" not in body:
        body = "\n\n【続報】\n".join(p for p in (mail_body(u) for u in urls) if p)
    return body


def followup_body(old_body, url):
    """既存の本文に続報を反映した本文（変更がなければ None）"""
    body = mail_body(url)
    if not body or re.sub(r"\s", "", nfkc(body)) in re.sub(r"\s", "", nfkc(old_body)):
        return None
    return body if "お知らせ済み" in body else (f"{old_body}\n\n【続報】\n{body}" if old_body else body)


def update_trouble(plan, max_items=200):
    ws = plan.wb["トラブル"]
    last_date, last_row, rows = None, 3, []
    for r in range(4, ws.max_row + 1):
        d = parse_date_jp(ws.cell(r, 2).value)
        if d:
            last_date = max(last_date, d) if last_date else d
        if ws.cell(r, 2).value is not None or ws.cell(r, 3).value is not None:
            last_row = r
        if ws.cell(r, 3).value:
            rows.append((title_key(str(ws.cell(r, 3).value)), d, r, "自動取得" in str(ws.cell(r, 5).value or "")))
    followups, new = match_incidents(group_incidents(trouble_mails(last_date)), rows)

    # 既存事案への続報反映
    updated_fu = 0
    for r, g in followups:
        body = followup_body(str(ws.cell(r, 4).value or ""), g["urls"][-1])
        if body and plan.set("トラブル", f"D{r}", body[:30000], "text"):
            updated_fu += 1
            plan.note(SEC_TRB, f"続報更新 {r}行: {g['date']:%Y/%m/%d} {g['title']}")
        time.sleep(0.5)

    if not new:
        if not updated_fu:
            plan.note(SEC_TRB, f"新しい事案はありません（シート最終: {last_date:%Y/%m/%d}）。")
        return
    row = last_row
    for g in new[:max_items]:
        row += 1
        plan.set("トラブル", f"B{row}", f"{g['date']:%Y年 %m月 %d日}", "text")
        plan.set("トラブル", f"C{row}", g["title"], "text")
        plan.set("トラブル", f"D{row}", incident_body(g["urls"])[:30000], "text")
        plan.set("トラブル", f"E{row}", "東電一斉メール(自動取得)", "text")
        plan.note(SEC_TRB, f"追加 {row}行: {g['date']:%Y/%m/%d} {g['title']}")
        time.sleep(0.5)
    plan.note(SEC_TRB, "※ 東電「報道関係各位一斉メール」から、会見案内などを除いた福島第一の事案を追加しています。"
                       "掲載不要なものは行ごと削除してください（E列に「自動取得」と記入）。")


# ---------------------------------------------------------------- 作業員
ROAD_URL = BASE + "/decommission/information/committee/roadmap_progress/{y}-j.html"
SEC_WRK = "作業員"


def latest_gaiyo():
    today = dt.date.today()
    for y in (today.year, today.year - 1):
        s = soup(ROAD_URL.format(y=y))
        if s is None:
            continue
        for a in s.find_all("a", href=True):
            if "対策の概要" in a.get_text() and a["href"].endswith(".pdf"):
                m = re.search(r"d(\d{6})_", a["href"])
                if m:
                    d = dt.datetime.strptime(m.group(1), "%y%m%d").date()
                    return d, requests.compat.urljoin(BASE, a["href"])
    return None, None


def worker_last_month(ws):
    """作業員シートで最後に値が入っている行とその年月"""
    last_c = None
    for r in range(3, ws.max_row + 1):
        if isinstance(ws.cell(r, 3).value, (int, float)):
            last_c = r
    year_row = None
    for r in range(last_c, 2, -1):
        if isinstance(ws.cell(r, 1).value, int):
            year_row = r
            break
    y = ws.cell(year_row, 1).value
    return last_c, y, 1 + (last_c - year_row)  # A列の年 = 1月の行


def update_workers(plan, outdir, interactive):
    ws = plan.wb["作業員"]
    last_row, y, m = worker_last_month(ws)
    while m > 12:
        y, m = y + 1, m - 12
    meet, url = latest_gaiyo()
    if not url:
        plan.note(SEC_WRK, "⚠ 「廃炉・汚染水・処理水対策の概要」PDFが見つかりませんでした。")
        return
    # グラフの最新月 = 会議月の前月
    gy, gm = (meet.year, meet.month - 1) if meet.month > 1 else (meet.year - 1, 12)
    missing = []
    yy, mm = y, m
    while (yy, mm) < (gy, gm):
        mm += 1
        if mm > 12:
            yy, mm = yy + 1, 1
        missing.append((yy, mm))
    if not missing:
        plan.note(SEC_WRK, f"新しいデータはありません（シート最終: {y}年{m}月, 最新資料: {meet:%Y/%m/%d}会議）。")
        return
    img = outdir / "作業員数グラフ.png"
    p = get_pdf(url)
    doc = pymupdf.open(p)
    found = False
    for page in doc:
        hits = page.search_for("平均作業員数（実績値）の推移")
        if not hits:
            continue
        cap = hits[0]
        best = None
        for info in page.get_images(full=True):
            for rect in page.get_image_rects(info[0]):
                if rect.y1 <= cap.y0 + 5 and (best is None or rect.y1 > best.y1):
                    best = rect
        clip = pymupdf.Rect(best.x0 - 5, best.y0 - 5, best.x1 + 5, cap.y1 + 5) if best else \
            pymupdf.Rect(cap.x0 - 100, cap.y0 - 180, cap.x1 + 300, cap.y1 + 5)
        page.get_pixmap(dpi=200, clip=clip).save(str(img))
        found = True
        break
    if not found:
        plan.note(SEC_WRK, f"⚠ PDF内に作業員数のグラフが見つかりませんでした: {url}")
        return
    months = "、".join(f"{a}年{b}月" for a, b in missing)
    values = {}
    auto_note = {}
    # まず画像グラフからの自己較正・二重照合による自動読取を試みる（既知過去月で自動較正）
    try:
        sys.path.insert(0, str(TOOL_DIR))
        import worker_ocr as wo
        known_map = {}
        yr_cur, mo_cur = None, 0
        for rr in range(3, ws.max_row + 1):
            a_v = ws.cell(rr, 1).value
            if isinstance(a_v, (int, float)) and 2010 <= int(a_v) <= 2040:
                yr_cur, mo_cur = int(a_v), 1
            elif yr_cur is not None:
                mo_cur += 1
                if mo_cur > 12:
                    yr_cur, mo_cur = yr_cur + 1, 1
            c_v = ws.cell(rr, 3).value
            if yr_cur and isinstance(c_v, (int, float)):
                known_map[(yr_cur, mo_cur)] = int(round(c_v))
        auto_vals, auto_meta = wo.extract_workers_from_pdf(p, (gy, gm), known_map)
        if auto_meta.get("ok"):
            for a, b in missing:
                if (a, b) in auto_vals:
                    values[(a, b)] = auto_vals[(a, b)]
                    auto_note[(a, b)] = f"自動読取/{auto_meta['methods'].get(f'{a}-{b:02d}','auto')}, 既知照合{auto_meta['known_exact']}/{auto_meta['known_checked']}"
    except Exception as e:
        plan.note(SEC_WRK, f"（参考）作業員グラフ自動読取スキップ: {e}")

    if interactive and len(values) < len(missing):
        try:
            os.startfile(str(img))
        except Exception:
            pass
        print(f"\n[作業員] グラフ画像を開きました: {img}")
        for a, b in missing:
            if (a, b) in values:
                continue
            v = input(f"  {a}年{b}月 の平日1日あたり平均作業員数（空欄でスキップ）: ").strip().replace(",", "")
            if v.isdigit():
                values[(a, b)] = int(v)
    row = last_row
    for a, b in missing:
        row += 1
        if (a, b) not in values:
            break
        if b == 1:
            plan.set("作業員", f"A{row}", a)
        if b in (6, 10, 12) and ws.cell(row, 2).value is None:
            plan.set("作業員", f"B{row}", b)
        plan.set("作業員", f"C{row}", values[(a, b)])
        tag = auto_note.get((a, b), "手入力")
        plan.note(SEC_WRK, f"追加 {row}行: {a}年{b}月 = {values[(a, b)]}人（{tag}）")
        end = chart_end(plan.wb, "作業員", "C")
        if end:
            plan.extend_chart("作業員", end, row)
    if len(values) < len(missing):
        plan.note(SEC_WRK, f"⚠ 手入力が必要: {months} の値（グラフ自動読取の照合条件を満たさなかったため手動確認してください）。"
                           f"グラフ画像: {img}  出典PDF: {url}")


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description="福一事故各種データ集の更新計画を作成")
    ap.add_argument("--workbook", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--interactive", action="store_true", help="作業員数を手入力で受け付ける")
    ap.add_argument("--only", nargs="*", help="対象を限定: discharge futeki exposure trouble workers "
                                              "rain bypass subdrain water air fuel gwd drain")
    args = ap.parse_args()

    outdir = Path(args.out)
    outdir.mkdir(parents=True, exist_ok=True)
    print("ブックを読み込み中…")
    wb = openpyxl.load_workbook(args.workbook)
    plan = Plan(wb)
    sys.path.insert(0, str(TOOL_DIR))  # python -I でも同じフォルダの backfill.py を読めるように
    import backfill as B
    steps = [
        ("discharge", SEC_DIS, lambda: update_discharge(plan)),
        ("futeki", SEC_DEV, lambda: update_futeki(plan)),
        ("exposure", SEC_EXP, lambda: update_exposure(plan)),
        ("trouble", SEC_TRB, lambda: update_trouble(plan)),
        ("workers", SEC_WRK, lambda: update_workers(plan, outdir, args.interactive)),
        ("rain", B.SEC_RAIN, lambda: B.update_rain(plan)),
        ("bypass", "地下水バイパス", lambda: B.update_bypass(plan)),
        ("subdrain", "サブドレン・地下水ドレン", lambda: B.update_subdrain(plan)),
        ("water", B.SEC_WATER, lambda: B.update_cs(plan, B.update_water(plan))),
        ("air", B.SEC_AIR, lambda: B.update_air(plan)),
        ("fuel", B.SEC_FUEL, lambda: B.update_fuel(plan)),
        ("gwd", B.SEC_GWD, lambda: B.update_gwd(plan)),
        ("drain", B.SEC_DRAIN, lambda: B.update_drain(plan)),
    ]
    for key, sec, fn in steps:
        if args.only and key not in args.only:
            continue
        print(f"取得中: {sec}")
        n_ops, charts = len(plan.ops), dict(plan.charts)
        try:
            fn()
        except Exception as e:  # 1つ失敗しても他は続ける（途中まで作った書き込みは取り消す）
            del plan.ops[n_ops:]
            plan.charts = charts
            plan.note(sec, f"⚠ エラー: {type(e).__name__}: {e}")

    warnings = [f"{sec}: {l.strip()}" for sec, ls in plan.report.items() for l in ls if "⚠" in l]
    plan_json = {
        "warnings": warnings,
        "workbook": str(Path(args.workbook).resolve()),
        "created": dt.datetime.now().isoformat(timespec="seconds"),
        "ops": plan.ops,
        "charts": [{"sheet": k, "old_end": v[0], "new_end": v[1]} for k, v in plan.charts.items()],
    }
    (outdir / "plan.json").write_text(json.dumps(plan_json, ensure_ascii=False, indent=1), encoding="utf-8")

    def _cnt(o):
        if o["type"] == "row":
            return len([v for v in o["values"] if v is not None])
        if o["type"] == "block":
            return sum(len([v for v in r if v is not None]) for r in o["values"])
        return 0 if o["type"] in ("insert_rows", "add_sheet", "numfmt", "copy_rows") else 1
    n_cells = sum(_cnt(o) for o in plan.ops)
    lines = [f"# 福一データ集 更新レポート（{dt.datetime.now():%Y-%m-%d %H:%M}）", "",
             f"- 対象ブック: {args.workbook}", f"- 書き込み予定セル数: {n_cells}", ""]
    shown = set()
    for _, sec, _ in steps:
        if sec in plan.report and sec not in shown:
            shown.add(sec)
            lines += [f"## {sec}", ""] + [f"- {l}" for l in plan.report[sec]] + [""]
    if plan.charts:
        lines += ["## グラフ範囲の延長", ""] + [f"- {k}: {v[0]}行 → {v[1]}行" for k, v in plan.charts.items()] + [""]
    if B.SEC_CS in plan.report:
        lines += [f"## {B.SEC_CS}", ""] + [f"- {l}" for l in plan.report[B.SEC_CS]] + [""]
    lines += ["## 更新しないシート", "",
              "- リスコミよさん（復興庁の令和2～3年度予算一覧）は"
              "一回限りの資料のため対象外です。", ""]
    report = "\n".join(lines)
    (outdir / "report.md").write_text(report, encoding="utf-8")
    print()
    print(report)
    print(f"\n更新計画: {outdir / 'plan.json'}")


if __name__ == "__main__":
    main()
