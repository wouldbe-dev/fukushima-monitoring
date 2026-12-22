# -*- coding: utf-8 -*-
"""
NUCIA（原子力施設情報公開ライブラリー：https://www.nucia.jp/）
福島第一原子力発電所 トラブル等情報（リスト＋詳細全文）取得スクリプト

ポイント:
  - NUCIAでは号機（1〜6号機）を指定すると「号機なし（発電所共通：ALPS・タンク・陸側遮水壁・
    構内火災報知器・作業員体調不良等）」の388件（全体の約7割）が検索結果から抜け落ちるため、
    必ず `selectPlantCode=tyo1f`（号機未指定・福島第一全体）で全件を取得する。
    （※ selectCompanyCode=tyo の東京電力全体と照合し取りこぼし0件を検証済み）
  - 既定では事故後（2011-03-11〜最新）を対象とする。
  - 詳細ページ（KnTroubleView.do?troubleId=...）は cache/parsed_nucia.json に永続キャッシュし、
    2回目以降は新規通番または「中間報告→最終報告」・更新日変更分のみを差分取得する。
"""
import argparse
import datetime as dt
import json
import re
import unicodedata
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

BASE = "https://www.nucia.jp"
SEARCH_URL = f"{BASE}/nucia/kn/KnTroubleSearch.do"
DETAIL_URL = f"{BASE}/nucia/kn/KnTroubleView.do"
TOOL_DIR = Path(__file__).resolve().parent
CACHE_DIR = TOOL_DIR / "cache"
OUT_JSON = CACHE_DIR / "parsed_nucia.json"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) fukushima-nucia-fetcher"}


def nfkc(s: str) -> str:
    return unicodedata.normalize("NFKC", s or "")


def clean_block(el) -> str:
    """<br>等を改行として保持しつつ余分な空白を整理する。"""
    if el is None:
        return ""
    for br in el.find_all("br"):
        br.replace_with("\n")
    lines = []
    for ln in el.get_text("\n").splitlines():
        t = re.sub(r"[ \t\u3000]+", " ", ln).strip()
        if t:
            lines.append(t)
    return "\n".join(lines)


def clean_inline(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "")).strip()


def norm_date(s: str) -> str:
    m = re.search(r"(\d{4})[/-](\d{1,2})[/-](\d{1,2})", nfkc(s))
    if not m:
        return ""
    return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"


def categorize_nucia(title: str, kubun: str) -> str:
    t = nfkc(title)
    if any(k in t for k in ("地震", "津波", "震度")):
        return "地震・津波"
    if any(k in t for k in ("火災報知", "自動火災", "煙感知", "非火災", "発煙", "火災", "焦げ")):
        return "火災報知器"
    if any(k in t for k in ("傷病", "救急", "熱中症", "体調不良", "けが", "転倒", "負傷", "汚染", "被ばく", "不携帯")):
        if any(k in t for k in ("傷病", "救急", "熱中症", "体調不良", "けが", "転倒", "負傷", "不携帯")):
            return "傷病・安全"
    if any(k in t for k in ("漏えい", "漏水", "停止", "警報", "異常", "破損", "故障", "電源", "低下", "上昇", "逸脱", "誤操作", "脱落")):
        return "設備・漏えい等"
    return "その他"


def make_session() -> requests.Session:
    s = requests.Session()
    s.headers.update(UA)
    return s


def fetch_list_f1(s: requests.Session, cutoff_iso: str = "2011-03-11") -> list[dict]:
    """福島第一（号機未指定＝1〜6号機＋号機なし共通すべて）の一覧を発生日降順で取得。"""
    s.get(f"{SEARCH_URL}?reSearchFlg=1", timeout=20)
    cutoff_slash = cutoff_iso.replace("-", "/")
    items = []
    seen = set()
    for pg in range(1, 30):
        r = s.get(SEARCH_URL, params={
            "reSearchFlg": "0",
            "selectPlantCode": "tyo1f",
            "pageRows": "100",
            "pageNum": str(pg),
            "sortKind": "hasseiNj",
            "sortOrder": "desc",
        }, timeout=25)
        r.raise_for_status()
        r.encoding = "cp932"
        soup = BeautifulSoup(r.text, "lxml")
        got = 0
        stop = False
        for tr in soup.find_all("tr"):
            tds = tr.find_all("td", recursive=False)
            if len(tds) < 8:
                continue
            txts = [clean_inline(td.get_text(" ", strip=True)) for td in tds]
            if not re.match(r"^\d{4,6}$", txts[0]):
                continue
            got += 1
            tid = txts[0]
            if tid in seen:
                continue
            rep_no = txts[1]
            plant = txts[3]
            title = txts[4]
            status = txts[5]
            suihei = txts[6]
            d_occ_raw = txts[7]
            d_reg = norm_date(txts[8]) if len(txts) > 8 else ""
            d_upd = norm_date(txts[9]) if len(txts) > 9 else ""
            if d_occ_raw and d_occ_raw < cutoff_slash:
                stop = True
                continue
            seen.add(tid)
            m_k = re.search(r"-([TMS])\d+", rep_no)
            kubun = m_k.group(1) if m_k else "S"
            items.append({
                "id": tid,
                "report_no": rep_no,
                "kubun": kubun,
                "kubun_label": {"T": "トラブル情報", "M": "保全品質情報", "S": "その他情報"}.get(kubun, "その他情報"),
                "plant": plant,
                "title": title,
                "status": status,
                "suihei": suihei,
                "date": norm_date(d_occ_raw),
                "reg_date": d_reg,
                "upd_date": d_upd,
                "category": categorize_nucia(title, kubun),
                "url": f"{DETAIL_URL}?troubleId={tid}",
            })
        if got == 0 or stop:
            break
    return items


def parse_detail_html(html: str, page_url: str) -> dict:
    soup = BeautifulSoup(html, "lxml")
    fields = {}
    attachments = []
    for tbl in soup.find_all("table"):
        rows = tbl.find_all("tr", recursive=False)
        if not rows:
            tb = tbl.find("tbody", recursive=False)
            if tb:
                rows = tb.find_all("tr", recursive=False)
        for tr in rows:
            cells = tr.find_all(["th", "td"], recursive=False)
            i = 0
            while i < len(cells) - 1:
                if cells[i].name == "th" and cells[i + 1].name == "td":
                    key = clean_inline(nfkc(cells[i].get_text(" ", strip=True)))
                    td = cells[i + 1]
                    if key in ("添付資料", "プレスリリース"):
                        for a in td.find_all("a", href=True):
                            name = clean_inline(a.get_text(" ", strip=True))
                            href = urljoin(page_url, a["href"])
                            if name and href:
                                attachments.append({"name": name, "url": href, "kind": key})
                    elif key and key not in fields:
                        fields[key] = clean_block(td)
                    i += 2
                else:
                    i += 1

    # 発生箇所の整形（事象発生箇所 または 【設備】〜【部品1】）
    loc = fields.get("事象発生箇所", "")
    if not loc:
        parts = [f"{k}{fields[k]}" for k in ("【設備】", "【系統】", "【機器1】", "【部品1】") if fields.get(k)]
        loc = " / ".join(parts)

    return {
        "occurred_at": fields.get("事象発生日時", ""),
        "law_basis": fields.get("国への法令報告根拠", ""),
        "ines": fields.get("国際原子力 事象評価尺度(INES)", "") or fields.get("国際原子力 事象評価尺度（INES）", ""),
        "location": loc,
        "summary": fields.get("事象発生時の状況", "") or fields.get("事象の概要", ""),
        "investigation": fields.get("原因調査の概要", ""),
        "cause": fields.get("事象の原因", ""),
        "cause_cat": fields.get("原因分類", ""),
        "countermeasure": fields.get("再発防止対策", ""),
        "plant_impact": fields.get("発電所への影響", ""),
        "env_impact": fields.get("外部への放射能の影響", ""),
        "safety_violation": fields.get("保安規定違反", ""),
        "attachments": attachments,
    }


def lost_records(existing: dict, items: list[dict], since: str) -> list[str]:
    """保存済みなのに今回の一覧に無い事案。一覧の取得が途中で切れたとみなせる場合だけ返す。"""
    ids = {it["id"] for it in items}
    lost = [r for r in existing.values() if r["id"] not in ids and (r.get("date") or "") >= since]
    if not lost:
        return []
    oldest = min((it["date"] for it in items if it["date"]), default="")
    cut = all((r.get("date") or "") <= oldest for r in lost)   # 古い側がまとめて無い＝途中で切れた
    return [r["id"] for r in lost] if cut or len(lost) > max(5, len(existing) * 0.02) else []


def fetch_detail_one(tid: str) -> tuple[str, dict | None]:
    url = f"{DETAIL_URL}?troubleId={tid}"
    s = make_session()
    for _ in range(2):
        try:
            r = s.get(url, timeout=20)
            r.raise_for_status()
            r.encoding = "cp932"
            return tid, parse_detail_html(r.text, url)
        except Exception:
            pass
    return tid, None


def main():
    ap = argparse.ArgumentParser(description="NUCIA 福島第一 トラブル等情報（リスト＋詳細）取得")
    ap.add_argument("--offline", action="store_true", help="キャッシュのみを使用")
    ap.add_argument("--since", default="2011-03-11", help="取得開始日 YYYY-MM-DD（既定: 2011-03-11）")
    args = ap.parse_args()

    existing = {}
    for cand in (OUT_JSON, TOOL_DIR / "data" / "parsed_nucia.json"):
        if cand.exists():
            try:
                old = json.loads(cand.read_text(encoding="utf-8"))
                for rec in old.get("records", []):
                    existing[rec["id"]] = rec
                if existing:
                    break
            except Exception:
                existing = {}

    if args.offline:
        print(f"NUCIA オフラインモード: キャッシュ {len(existing)} 件を使用 ({OUT_JSON})")
        return

    print(f"NUCIA 福島第一（全号機＋共通）一覧を取得中（{args.since}以降）...")
    s = make_session()
    try:
        items = fetch_list_f1(s, cutoff_iso=args.since)
    except Exception as e:
        print(f"  一覧取得失敗 ({e}): 既存キャッシュ {len(existing)} 件を保持します")
        items = []
    if not items and existing:
        if not OUT_JSON.exists() and (TOOL_DIR / "data" / "parsed_nucia.json").exists():
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            OUT_JSON.write_bytes((TOOL_DIR / "data" / "parsed_nucia.json").read_bytes())
        print("⚠ NUCIA の一覧を取得できなかったため、保存版を保持します")
        raise SystemExit(1)
    print(f"  一覧取得完了: {len(items)} 件")
    lost = lost_records(existing, items, args.since)
    if lost:
        print(f"⚠ 保存済みの {len(lost)} 件が一覧にありません（取得が途中で切れた可能性）。更新を中止し、保存版を保持します")
        raise SystemExit(1)

    to_fetch = []
    merged = {}
    for it in items:
        tid = it["id"]
        prev = existing.get(tid)
        need = (
            prev is None
            or not prev.get("detail_loaded")
            or prev.get("status") != it["status"]
            or prev.get("upd_date") != it["upd_date"]
            or prev.get("report_no") != it["report_no"]
        )
        if need:
            to_fetch.append(tid)
            # 詳細を取れなかったときのため前回の内容を残し、次回また取りに行く
            merged[tid] = {**(prev or {}), **it, "detail_loaded": False}
        else:
            # 既存詳細を引き継ぎつつ一覧メタを更新
            rec = dict(prev)
            rec.update(it)
            merged[tid] = rec

    if to_fetch:
        print(f"  詳細ページを差分取得中: {len(to_fetch)} 件 ...")
        ok = 0
        with ThreadPoolExecutor(max_workers=6) as ex:
            futs = [ex.submit(fetch_detail_one, tid) for tid in to_fetch]
            for i, fut in enumerate(as_completed(futs), 1):
                tid, det = fut.result()
                if det is not None:
                    merged[tid].update(det)
                    merged[tid]["detail_loaded"] = True
                    ok += 1
                if i % 100 == 0 or i == len(to_fetch):
                    print(f"    詳細進捗: {i}/{len(to_fetch)} (成功 {ok})")
    else:
        print("  詳細ページ: 変更なし（全件キャッシュ再利用）")

    records = sorted(merged.values(), key=lambda r: (r.get("date") or "", int(r["id"])), reverse=True)
    by_k = {"T": 0, "M": 0, "S": 0}
    unitless = 0
    for r in records:
        by_k[r.get("kubun", "S")] = by_k.get(r.get("kubun", "S"), 0) + 1
        if r.get("plant") == "福島第一":
            unitless += 1

    payload = {
        "updated_at": dt.datetime.now().isoformat(timespec="seconds"),
        "since": args.since,
        "count": len(records),
        "by_kubun": by_k,
        "unitless_count": unitless,
        "records": records,
    }
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    print(f"完了: {OUT_JSON} ({OUT_JSON.stat().st_size / 1024:.0f} KB, 計 {len(records)} 件: T={by_k['T']}, M={by_k['M']}, S={by_k['S']}, 号機なし共通={unitless})")


if __name__ == "__main__":
    main()
