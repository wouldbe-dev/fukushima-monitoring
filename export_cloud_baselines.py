# -*- coding: utf-8 -*-
"""
GitHub Actions クラウド自動更新用のベースラインデータ (data/) を書き出すスクリプト。
ローカルのExcelブック（開かれている場合は最新backup/を自動参照）および
不変の過去補完キャッシュ（2tb-east 2013-2019・排水路PDF 2018-2019・公式位置図JPG5枚）を
data/ に格納する（ローカルフルパスや個人情報は一切含めない）。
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

    # 1) 事故データ集ベースライン（開かれていてPermissionErrorの場合はbackup最新を自動使用）
    wb_acc = ead.find_accident_workbook()
    acc = ead.extract_accident_workbook(wb_acc)
    if not acc.get("water"):
        bks = sorted((TOOL_DIR / "backup").glob("福一事故各種データ集*.xlsx"))
        if bks:
            acc = ead.extract_accident_workbook(bks[-1])
    acc["source_workbook"] = "accident_base.json"
    (DATA_DIR / "accident_base.json").write_text(
        json.dumps(acc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
    )
    print(f"wrote data/accident_base.json ({(DATA_DIR / 'accident_base.json').stat().st_size/1024:.0f} KB, water={len(acc['water'])}, workers={len(acc['workers'])}, trouble={len(acc['trouble'])})")

    # 2) 港湾内魚類ベースライン（2012-2018過去分含む統合シート全行）
    cfg_p = TOOL_DIR / "config.json"
    cfg = json.loads(cfg_p.read_text(encoding="utf-8")) if cfg_p.exists() else {}
    fish_wb = Path(cfg.get("fish_workbook", TOOL_DIR / "output" / "20231102_福島港湾魚類.xlsx"))
    pdfs = uf.discover_and_download_pdfs(offline=True)
    fish_data = uf.load_and_parse_all(pdfs)
    port_in = bid.load_port_in_from_fish_wb(fish_wb, fish_data["port_in"])
    (DATA_DIR / "fish_port_in_base.json").write_text(
        json.dumps(port_in, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
    )
    print(f"wrote data/fish_port_in_base.json ({(DATA_DIR / 'fish_port_in_base.json').stat().st_size/1024:.0f} KB, rows={len(port_in)})")

    # 3) 不変の過去PDF解析キャッシュと公式マップ5枚
    for fn in ("parsed_2tb_history.json", "drain_pdf_all.json"):
        src = CACHE_DIR / fn
        if src.exists():
            shutil.copy2(src, DATA_DIR / fn)
            print(f"copied data/{fn} ({src.stat().st_size/1024:.0f} KB)")
    for jpg in sorted((CACHE_DIR / "seaside").glob("map_*.jpg")):
        shutil.copy2(jpg, DATA_DIR / "maps" / jpg.name)
        print(f"copied data/maps/{jpg.name} ({jpg.stat().st_size/1024:.0f} KB)")


if __name__ == "__main__":
    main()
