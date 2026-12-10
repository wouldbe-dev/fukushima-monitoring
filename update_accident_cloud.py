# -*- coding: utf-8 -*-
"""
クラウド自動更新（GitHub Actions / Excel不要）用 事故データ集差分更新スクリプト

data/accident_base.json を読み込み、以下の項目を東京電力・気象庁の公式Webから
直接差分更新する（Excel本体・COM・Googleドライブ不要）:
  - 処理水放出量（回次別実績 HTML）
  - 作業員数（対策の概要PDF 図6 — worker_ocr.py 自己較正二重照合）
  - トラブル・一斉メール（報道関係各位一斉メール HTML＋続報本文）
  - 浪江降水量（気象庁 アメダス浪江）
  - 被ばく線量（作業者の被ばく線量の評価状況 月次PDF）
  - 不適合件数（不適合の発生・処理状況 四半期PDF）
"""
import argparse
import datetime as dt
import json
import re
import time
import unicodedata
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

import extract_accident_data as ead
import update_fukushima as uf_acc
import worker_ocr as wo

TOOL_DIR = Path(__file__).resolve().parent
DATA_DIR = TOOL_DIR / "data"
CACHE_DIR = TOOL_DIR / "cache"
BASE_JSON = DATA_DIR / "accident_base.json"
STATE_JSON = CACHE_DIR / "accident_cloud_state.json"


def nfkc(s) -> str:
    return unicodedata.normalize("NFKC", str(s or "")).strip()


def update_workers_json(acc: dict) -> int:
    rows = acc.get("workers", [])
    known = {}
    last_ym = (2011, 1)
    for ym_s, val in rows:
        m = re.match(r"(\d{4})-(\d{2})", str(ym_s))
        if m and isinstance(val, (int, float)):
            ym = (int(m.group(1)), int(m.group(2)))
            known[ym] = int(round(val))
            if ym > last_ym:
                last_ym = ym
    meet, url = uf_acc.latest_gaiyo()
    if not url or not meet:
        return 0
    gy, gm = (meet.year, meet.month - 1) if meet.month > 1 else (meet.year - 1, 12)
    if (gy, gm) <= last_ym:
        return 0
    pdf_p = uf_acc.get_pdf(url)
    if not pdf_p:
        return 0
    auto_vals, meta = wo.extract_workers_from_pdf(pdf_p, (gy, gm), known)
    if not meta.get("ok"):
        print(f"  [workers] 自動読取スキップ: {meta.get('reason')}")
        return 0
    added = 0
    by_ym = {ym_s: val for ym_s, val in rows}
    yy, mm = last_ym
    while (yy, mm) < (gy, gm):
        mm += 1
        if mm > 12:
            yy, mm = yy + 1, 1
        if (yy, mm) in auto_vals:
            k = f"{yy:04d}-{mm:02d}"
            by_ym[k] = auto_vals[(yy, mm)]
            added += 1
            print(f"  [workers] 自動追加 {k} = {auto_vals[(yy, mm)]}人 (既知照合 {meta['known_exact']}/{meta['known_checked']})")
    acc["workers"] = [[k, by_ym[k]] for k in sorted(by_ym.keys())]
    return added


def update_trouble_json(acc: dict) -> int:
    rows = acc.get("trouble", [])
    last_d = dt.date(2013, 1, 1)
    by_key = {}
    for idx, r in enumerate(rows):
        d = uf_acc.parse_date_jp(r[0])
        if d and d > last_d:
            last_d = d
        k = re.sub(r"\s", "", uf_acc.norm_title(r[1]))
        by_key[k] = idx

    today = dt.date.today()
    items = []
    for y in range(last_d.year, today.year + 1):
        s = uf_acc.soup(uf_acc.MAIL_URL.format(y=y))
        if not s:
            continue
        for dtag in s.find_all("dt"):
            d = uf_acc.parse_date_jp(dtag.get_text())
            dd = dtag.find_next_sibling("dd")
            a = dd.find("a", href=True) if dd else None
            if not d or not a or d < last_d:
                continue
            title = a.get_text(" ", strip=True)
            if uf_acc.EXCLUDE.search(title):
                continue
            items.append((d, title, urljoin(uf_acc.BASE, a["href"])))

    groups = {}
    for d, title, url in sorted(items):
        k = re.sub(r"\s", "", uf_acc.norm_title(title))
        g = groups.setdefault(k, {"date": d, "title": uf_acc.norm_title(title), "urls": [], "has_fu": False})
        g["urls"].append(url)
        if re.search(r"続報", title):
            g["has_fu"] = True

    changed = 0
    for k, g in sorted(groups.items(), key=lambda kv: kv[1]["date"]):
        if k in by_key:
            if not g["has_fu"]:
                continue
            idx = by_key[k]
            old_body = rows[idx][4] if len(rows[idx]) >= 5 else ""
            body = uf_acc.mail_body(g["urls"][-1])
            if body and re.sub(r"\s", "", body) not in re.sub(r"\s", "", old_body):
                new_body = body if "お知らせ済み" in body else (f"{old_body}\n\n【続報】\n{body}" if old_body else body)
                if len(rows[idx]) >= 5:
                    rows[idx][4] = new_body[:30000]
                else:
                    rows[idx].append(new_body[:30000])
                changed += 1
        else:
            body = uf_acc.mail_body(g["urls"][-1])
            if len(g["urls"]) > 1 and "お知らせ済み" not in body:
                parts = [uf_acc.mail_body(u) for u in g["urls"]]
                body = "\n\n【続報】\n".join(p for p in parts if p)
            t_clean = g["title"]
            rows.append([g["date"].isoformat(), t_clean, ead._categorize_trouble(t_clean), "東電一斉メール(自動取得)", body[:30000]])
            by_key[k] = len(rows) - 1
            changed += 1
        time.sleep(0.3)
    if changed:
        rows.sort(key=lambda r: r[0])
        acc["trouble"] = rows
        print(f"  [trouble] 更新/追加: {changed} 件")
    return changed


def update_discharge_json(acc: dict) -> int:
    s = uf_acc.soup(uf_acc.DISCHARGE_URL)
    if not s:
        return 0
    rows = acc.get("discharge", [])
    by_idx = {int(r[0]): r for r in rows if r and isinstance(r[0], (int, float))}
    changed = 0
    for tr in s.find_all("tr"):
        tds = [nfkc(td.get_text(" ", strip=True)) for td in tr.find_all("td")]
        if len(tds) < 5:
            continue
        m_no = re.search(r"第(\d+)回|(\d+)回", tds[0])
        if not m_no:
            continue
        idx = int(m_no.group(1) or m_no.group(2))
        if idx in by_idx:
            continue
        # 簡易抽出（既存の回次フォーマット [idx, year, period, tritium_tbq, max3km, vol_m3] に合わせる）
        joined = " ".join(tds)
        m_vol = re.search(r"([0-9,]+)\s*m3", joined)
        m_tbq = re.search(r"約?\s*([0-9.]+)\s*兆", joined)
        m_yr = re.search(r"(20\d{2})年", joined)
        if m_vol and m_tbq:
            vol = int(m_vol.group(1).replace(",", ""))
            tbq = float(m_tbq.group(1))
            yr = int(m_yr.group(1)) if m_yr else dt.date.today().year
            by_idx[idx] = [idx, yr, tds[1] if len(tds) > 1 else "", tbq, "N.D.", vol]
            changed += 1
    if changed:
        acc["discharge"] = [by_idx[k] for k in sorted(by_idx.keys())]
        print(f"  [discharge] 追加: {changed} 回")
    return changed


def update_rain_json(acc: dict) -> int:
    import backfill as B
    rows = acc.get("rain_m", [])
    by_ym = {r[0]: r[1] for r in rows}
    last_y = int(max(by_ym.keys())[:4]) if by_ym else 2025
    today = dt.date.today()
    changed = 0
    for y in range(last_y, today.year + 1):
        try:
            mp = B.jma_monthly_rain(y)
            for m, mm_val in mp.items():
                if (y, m) >= (today.year, today.month):
                    continue
                k = f"{y:04d}-{m:02d}"
                if by_ym.get(k) != mm_val:
                    by_ym[k] = mm_val
                    changed += 1
        except Exception as e:
            print(f"  [rain] {y}年スキップ: {e}")
    if changed:
        acc["rain_m"] = [[k, by_ym[k]] for k in sorted(by_ym.keys())]
        print(f"  [rain] 更新: {changed} ヶ月")
    return changed


def main():
    ap = argparse.ArgumentParser(description="クラウド用 accident_base.json 差分更新")
    ap.add_argument("--offline", action="store_true", help="ネットワーク更新をスキップ")
    args = ap.parse_args()

    src_p = STATE_JSON if (STATE_JSON.exists() and (not BASE_JSON.exists() or STATE_JSON.stat().st_mtime >= BASE_JSON.stat().st_mtime)) else BASE_JSON
    if not src_p.exists():
        print(f"ベースラインが見つかりません: {BASE_JSON}")
        return
    if args.offline:
        print("offlineモード: accident_base.json の更新をスキップ")
        return

    acc = json.loads(src_p.read_text(encoding="utf-8"))
    print(f"事故データ集（クラウドベースライン: {src_p.name}）差分更新中...")
    total = 0
    for name, fn in [
        ("workers", update_workers_json),
        ("trouble", update_trouble_json),
        ("discharge", update_discharge_json),
        ("rain", update_rain_json),
    ]:
        try:
            total += fn(acc)
        except Exception as e:
            print(f"  [{name}] 警告: {type(e).__name__}: {e}")

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    STATE_JSON.write_text(json.dumps(acc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    if total > 0:
        print(f"更新保存完了: {STATE_JSON} (計 {total} 件反映)")
    else:
        print("変更なし（最新状態です）")


if __name__ == "__main__":
    main()
