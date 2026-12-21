# -*- coding: utf-8 -*-
"""
クラウド自動更新（GitHub Actions / Excel不要）用 事故データ集差分更新スクリプト

data/accident_base.json を読み込み、以下の項目を東京電力・気象庁の公式Webから
直接差分更新する（Excel本体・COM・Googleドライブ不要）:
  - 処理水放出量（回次別実績 HTML）
  - 作業員数（対策の概要PDF 図6 — worker_ocr.py 自己較正二重照合）
  - トラブル・一斉メール（報道関係各位一斉メール HTML＋続報本文）
  - 浪江降水量（気象庁 アメダス浪江）
被ばく線量・不適合件数・汚染水などは対象外（Excel側の更新で data/ に反映される）。
"""
import argparse
import datetime as dt
import json
import re
import time
import unicodedata
from pathlib import Path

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
    dated = [(uf_acc.parse_date_jp(r[0]) or dt.date.fromisoformat(r[0]), r) for r in rows]
    last_d = max((d for d, _ in dated), default=dt.date(2013, 1, 1))
    known = [(uf_acc.title_key(r[1]), d, i, "自動取得" in str(r[3])) for i, (d, r) in enumerate(dated)]
    # 事案の区切り方・既存行との突き合わせは Excel 側（update_trouble）と同じ規則を使う
    followups, new = uf_acc.match_incidents(uf_acc.group_incidents(uf_acc.trouble_mails(last_d)), known)
    changed = 0
    for i, g in followups:
        row = rows[i]
        body = uf_acc.followup_body(row[4] if len(row) >= 5 else "", g["urls"][-1])
        if body:
            row[4:] = [body[:30000]]
            changed += 1
        time.sleep(0.3)
    for g in new:
        rows.append([g["date"].isoformat(), nfkc(g["title"]), ead._categorize_trouble(nfkc(g["title"])),
                     "東電一斉メール(自動取得)", nfkc(uf_acc.incident_body(g["urls"]))[:30000]])
        changed += 1
        time.sleep(0.3)
    if changed:
        rows.sort(key=lambda r: r[0])
        acc["trouble"] = rows
        print(f"  [trouble] 更新/追加: {changed} 件")
    return changed


def update_discharge_json(acc: dict) -> int:
    """acc["discharge"]: [通算回, 開始年, 期間, トリチウム兆Bq, 3km以内最大, 放出量m3]"""
    rows = acc.get("discharge", [])
    if not rows:
        return 0
    by_start = {}
    for r in rows:
        m = re.match(r"(\d+)/(\d+)", str(r[2]))
        if m:
            by_start[dt.date(int(r[1]), int(m.group(1)), int(m.group(2)))] = r
    last = max(by_start)
    fy = lambda d: d.year if d.month >= 4 else d.year - 1
    recs = uf_acc.parse_discharge_page(uf_acc.DIS_URL)
    if not recs:
        raise RuntimeError("放出実績ページの表を読み取れません")
    for y in range(fy(last), fy(recs[0]["start"])):
        recs += uf_acc.parse_discharge_page(f"{uf_acc.DIS_URL}{y}/")
    changed = 0
    for x in sorted(recs, key=lambda x: x["start"]):
        s, e = x["start"], x["end"]
        vals = [x["tritium"], x["max3km"], x["vol"]]
        row = by_start.get(s)
        if row is None:
            if s <= last:
                continue
            row = [rows[-1][0] + 1, s.year, f"{s.month}/{s.day}~{e.month}/{e.day}", None, "", None]
            rows.append(row)
            by_start[s] = row
            changed += 1
        for i, v in zip((3, 4, 5), vals):  # 空欄（未公表だった項目）だけ埋める
            if row[i] in (None, "") and v is not None:
                row[i] = v
                changed += 1
    if changed:
        acc["discharge"] = rows
        print(f"  [discharge] 更新: {changed} 項目")
    return changed


def update_rain_json(acc: dict) -> int:
    """浪江の月別降水量。Excel側と同じく、金〜木の週合計を週の終わりの月に計上する。"""
    import backfill as B
    by_ym = {r[0]: r[1] for r in acc.get("rain_m", [])}
    if not by_ym:
        return 0
    first = dt.date.fromisoformat(max(by_ym) + "-01")   # 最新月は途中のことがあるので計算し直す
    yesterday = dt.date.today() - dt.timedelta(days=1)
    daily = {}
    for y, m in B.months(first - dt.timedelta(days=6), yesterday):
        daily.update(B.jma_daily(y, m))
    end = first + dt.timedelta(days=(3 - first.weekday()) % 7)  # 最初の木曜
    totals = {}
    while end <= yesterday:
        week = [daily.get(end - dt.timedelta(days=i)) for i in range(7)]
        if None in week:
            print(f"  [rain] {end} までの週に欠測があるため、ここで打ち切り")
            break
        k = f"{end:%Y-%m}"
        totals[k] = totals.get(k, 0.0) + sum(week)
        end += dt.timedelta(days=7)
    changed = 0
    for k, v in totals.items():
        v = round(v, 1)
        if v > by_ym.get(k, -1):   # 欠測で途中までしか足せなかった月で、既存の値を減らさない
            by_ym[k] = v
            changed += 1
    if changed:
        acc["rain_m"] = [[k, by_ym[k]] for k in sorted(by_ym)]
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
    total, failed = 0, []
    for name, fn in [
        ("workers", update_workers_json),
        ("trouble", update_trouble_json),
        ("discharge", update_discharge_json),
        ("rain", update_rain_json),
    ]:
        try:
            total += fn(acc)
        except Exception as e:
            print(f"  [{name}] ⚠ 失敗: {type(e).__name__}: {e}")
            failed.append(name)

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    STATE_JSON.write_text(json.dumps(acc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    if total > 0:
        print(f"更新保存完了: {STATE_JSON} (計 {total} 件反映)")
    else:
        print("変更なし（失敗した項目を除く）" if failed else "変更なし（最新状態です）")
    if failed:
        raise SystemExit(1)  # 取得できた項目は保存済み。呼び出し元の警告に残す


if __name__ == "__main__":
    main()
