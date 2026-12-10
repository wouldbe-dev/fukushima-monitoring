# -*- coding: utf-8 -*-
"""
Excelマスターブック手動5行＋魚類1行 補正計画生成スクリプト（冪等・安全）

対象:
  1. 福一事故各種データ集 (config.json -> workbook) シート「汚染水」の既知5行欠損・誤読箇所:
     - 307行 (2017/4/6) : Z307=14610, AW307=1120
     - 314行 (2017/6/1) : AC314=9890, AZ314=1051
     - 351行 (2018/2/22): Z351=9600, AA351=11560, AB351=10680, AW351=397, AX351=226, AY351=403
     - 669行 (2024/4/11): AC669=7910, AZ669=456
     - 682行 (2024/7/11): E682=5508, G682=1210292, H682=11002, K682=12000, M682=1262400, N682=24400
     （※ 合計列 AE, AG は既存数式のまま保持し、Excel再計算に任せる）
  2. 20231102_福島港湾魚類.xlsx (config.json -> fish_workbook) シート「統合」:
     - 2014/10/31 ニベ(筋肉) 1F港湾内 (Cs-137=31 に対し Cs合計が 3 になっていた誤記): G行=31（および H列がリテラル 3 の場合のみ H行=31）

※ 直接 openpyxl で保存せず、apply_plan.ps1 (Excel COM＋自動バックアップ) 用の plan JSON を出力します。
"""
import argparse
import json
from pathlib import Path

import openpyxl

TOOL_DIR = Path(__file__).resolve().parent

WATER_FIXES = [
    # (row, expected_iso_date, {col: target_number})
    (307, "2017-04-06", {"Z": 14610, "AW": 1120}),
    (314, "2017-06-01", {"AC": 9890, "AZ": 1051}),
    (351, "2018-02-22", {"Z": 9600, "AA": 11560, "AB": 10680, "AW": 397, "AX": 226, "AY": 403}),
    (669, "2024-04-11", {"AC": 7910, "AZ": 456}),
    (682, "2024-07-11", {"E": 5508, "G": 1210292, "H": 11002, "K": 12000, "M": 1262400, "N": 24400}),
]


def build_water_plan(wb_path: Path) -> dict:
    wb = openpyxl.load_workbook(wb_path, data_only=False)
    ws = wb["汚染水"]
    ops = []
    for r, exp_date, cmap in WATER_FIXES:
        dt_val = ws.cell(r, 2).value
        got_date = dt_val.strftime("%Y-%m-%d") if hasattr(dt_val, "strftime") else str(dt_val)
        if got_date != exp_date:
            raise RuntimeError(f"汚染水 {r}行の日付不一致: 期待 {exp_date} != 実際 {got_date}")
        for col, target in cmap.items():
            cell = f"{col}{r}"
            cur = ws[cell].value
            if isinstance(cur, (int, float)) and abs(float(cur) - float(target)) < 1e-6:
                continue
            ops.append({
                "sheet": "汚染水",
                "cell": cell,
                "type": "number",
                "value": target,
                "old": None if cur is None else str(cur),
            })
    wb.close()
    return {"workbook": str(wb_path), "ops": ops, "charts": {}}


def build_fish_plan(wb_path: Path) -> dict:
    wb = openpyxl.load_workbook(wb_path, data_only=False)
    ws = wb["統合"]
    ops = []
    for r in range(2, ws.max_row + 1):
        sp = str(ws.cell(r, 1).value or "")
        d = ws.cell(r, 4).value
        ds = d.strftime("%Y-%m-%d") if hasattr(d, "strftime") else str(d or "")
        cs137 = ws.cell(r, 6).value
        if "ニベ" in sp and ds == "2014-10-31" and cs137 == 31:
            g_val = ws.cell(r, 7).value
            h_val = ws.cell(r, 8).value
            if g_val != 31:
                ops.append({"sheet": "統合", "cell": f"G{r}", "type": "number", "value": 31, "old": str(g_val)})
            # H列が数式ではなくリテラル 3 の場合のみ補正
            if h_val == 3 and not (isinstance(h_val, str) and h_val.startswith("=")):
                ops.append({"sheet": "統合", "cell": f"H{r}", "type": "number", "value": 31, "old": str(h_val)})
            break
    wb.close()
    return {"workbook": str(wb_path), "ops": ops, "charts": {}}


def main():
    ap = argparse.ArgumentParser(description="Excelマスターブック既知5+1行の補正plan.json生成")
    ap.add_argument("--out-dir", default=str(TOOL_DIR / "out_fix_master"))
    args = ap.parse_args()

    cfg = json.loads((TOOL_DIR / "config.json").read_text(encoding="utf-8"))
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    wb_acc = Path(cfg["workbook"])
    wb_fish = Path(cfg["fish_workbook"])

    p_acc = build_water_plan(wb_acc)
    acc_json = out_dir / "plan_fix_water.json"
    acc_json.write_text(json.dumps(p_acc, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"汚染水補正計画: {acc_json} ({len(p_acc['ops'])} セル)")
    for op in p_acc["ops"]:
        print(f"  {op['sheet']}!{op['cell']}: {op['old']} -> {op['value']}")

    p_fish = build_fish_plan(wb_fish)
    fish_json = out_dir / "plan_fix_fish.json"
    fish_json.write_text(json.dumps(p_fish, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"魚類補正計画: {fish_json} ({len(p_fish['ops'])} セル)")
    for op in p_fish["ops"]:
        print(f"  {op['sheet']}!{op['cell']}: {op['old']} -> {op['value']}")


if __name__ == "__main__":
    main()
