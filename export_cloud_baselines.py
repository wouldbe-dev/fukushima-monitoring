# -*- coding: utf-8 -*-
"""
GitHub Pages / GitHub Actions クラウド自動更新用の完全ベースライン (data/) 書き出しスクリプト。
東電サイトが海外クラウドIP（GitHub Actions）をAkamai遮断した場合でも、
全18系統・全92地点・魚介類全17,000件・RO H-3・PCV/注水量・MP・NUCIAが
1件も欠落せず表示されるよう、解析済みJSONベースラインと公式地図5枚を data/ へ保存する。
（※ ローカルフルパス・Excel原本・個人情報は一切含めない）
"""
import json
import shutil
from pathlib import Path

import build_integrated_dashboard as bid
import extract_accident_data as ead
import update_fish as uf

TOOL_DIR = Path(__file__).resolve().parent
DATA_DIR = TOOL_DIR / "data"
CACHE_DIR = TOOL_DIR / "cache"


def main():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    (DATA_DIR / "maps").mkdir(parents=True, exist_ok=True)

    # 1) 事故データ集ベースライン（ローカルExcelまたは最新backupから厳密抽出）
    wb_acc = ead.find_accident_workbook()
    acc = None
    if wb_acc and wb_acc.exists():
        try:
            acc = ead.extract_accident_workbook(wb_acc)
        except Exception:
            acc = None
    if not acc or not acc.get("water") or (acc.get("air") and max((r[5] or 0) for r in acc["air"]) < 1000):
        # 開かれていてPermissionError等の場合は最新backupから抽出
        bks = sorted((TOOL_DIR / "backup").glob("福一事故各種データ集*.xlsx"))
        if bks:
            acc = ead.extract_accident_workbook(bks[-1])
    if not acc:
        raise RuntimeError("事故データ集ブックが見つかりません")

    # Excelが開かれてスキップされた場合でも update_accident_cloud.py の最新差分を統合
    # （ブックの方が新しければ、ブックに反映済みなので使わない）
    st_p = CACHE_DIR / "accident_cloud_state.json"
    if st_p.exists() and wb_acc and st_p.stat().st_mtime > wb_acc.stat().st_mtime:
        try:
            st = json.loads(st_p.read_text(encoding="utf-8"))
            # workers: 年月キーでマージ
            if st.get("workers"):
                wm = {r[0]: r[1] for r in acc.get("workers", [])}
                for r in st["workers"]:
                    if r[0] not in wm:
                        wm[r[0]] = r[1]
                acc["workers"] = [[k, wm[k]] for k in sorted(wm.keys())]
            # rain_m: 年月キーでマージ
            if st.get("rain_m"):
                rm = {r[0]: r[1] for r in acc.get("rain_m", [])}
                for r in st["rain_m"]:
                    if r[1] > rm.get(r[0], -1):  # 最新月は週が進むと増える
                        rm[r[0]] = r[1]
                acc["rain_m"] = [[k, rm[k]] for k in sorted(rm.keys())]
            # discharge: 回次キーでマージ
            if st.get("discharge"):
                dm = {r[0]: r for r in acc.get("discharge", [])}
                for r in st["discharge"]:
                    if r[0] not in dm:
                        dm[r[0]] = r
                acc["discharge"] = [dm[k] for k in sorted(dm.keys())]
            # trouble: (日付, 件名) で未収録を追加
            if st.get("trouble"):
                seen = {(r[0], r[1]) for r in acc.get("trouble", [])}
                newest = max((r[0] for r in acc.get("trouble", [])), default="")
                # ブックで直した・消した過去の行を復活させないよう、ブックの最終日以降だけを足す
                extra = [r for r in st["trouble"] if r[0] >= newest and (r[0], r[1]) not in seen]
                if extra:
                    acc["trouble"] = sorted(acc.get("trouble", []) + extra, key=lambda x: x[0])
        except Exception as e:
            print(f"  [warn] accident_cloud_state.json マージスキップ: {e}")

    acc["source_workbook"] = "accident_base.json"
    (DATA_DIR / "accident_base.json").write_text(
        json.dumps(acc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
    )
    print(f"wrote data/accident_base.json ({(DATA_DIR / 'accident_base.json').stat().st_size/1024:.0f} KB, water={len(acc['water'])}, air={len(acc['air'])}, workers={len(acc['workers'])}, trouble={len(acc['trouble'])})")

    # 2) 魚介類・海藻類 全データベースライン（港湾内・港湾外14,326件・海藻・H-3・Sr-90）
    cfg_p = TOOL_DIR / "config.json"
    cfg = json.loads(cfg_p.read_text(encoding="utf-8")) if cfg_p.exists() else {}
    fish_wb = Path(cfg.get("fish_workbook", TOOL_DIR / "output" / "20231102_福島港湾魚類.xlsx"))
    pdfs = uf.discover_and_download_pdfs(offline=True)
    fish_data = uf.load_and_parse_all(pdfs)
    port_in = bid.load_port_in_from_fish_wb(fish_wb, fish_data["port_in"])
    (DATA_DIR / "fish_port_in_base.json").write_text(
        json.dumps(port_in, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
    )
    fish_all = {
        "port_out": fish_data.get("port_out", []),
        "seaweed": fish_data.get("seaweed", []),
        "fish_h3": fish_data.get("fish_h3", []),
        "fish_sr": fish_data.get("fish_sr", []),
    }
    (DATA_DIR / "parsed_fish_all.json").write_text(
        json.dumps(fish_all, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
    )
    print(f"wrote data/fish_port_in_base.json ({len(port_in)} rows) & data/parsed_fish_all.json ({(DATA_DIR / 'parsed_fish_all.json').stat().st_size/1024:.0f} KB, port_out={len(fish_all['port_out'])}, sw={len(fish_all['seaweed'])}, h3={len(fish_all['fish_h3'])}, sr={len(fish_all['fish_sr'])})")

    # 3) 海側サンプリング全92地点・廃炉拡張データ・NUCIA全543件・排水路確定流量・港湾漏洩量推計の完全ベースライン
    for fn in ("parsed_seaside.json", "parsed_plant_ext.json", "parsed_nucia.json", "parsed_drain_flow.json", "parsed_port_leakage.json"):
        src = CACHE_DIR / fn
        if src.exists():
            shutil.copy2(src, DATA_DIR / fn)
            print(f"copied data/{fn} ({src.stat().st_size/1024:.0f} KB)")

    # 冗長な過去単体キャッシュは parsed_seaside.json に内包済みなので不要なら整理（drain_pdf_all のみ残す）
    for fn in ("drain_pdf_all.json",):
        src = CACHE_DIR / fn
        if src.exists():
            shutil.copy2(src, DATA_DIR / fn)
            print(f"copied data/{fn} ({src.stat().st_size/1024:.0f} KB)")

    # 4) 公式位置図JPG 5枚
    for jpg in sorted((CACHE_DIR / "seaside").glob("map_*.jpg")):
        shutil.copy2(jpg, DATA_DIR / "maps" / jpg.name)
        print(f"copied data/maps/{jpg.name} ({jpg.stat().st_size/1024:.0f} KB)")


if __name__ == "__main__":
    main()
