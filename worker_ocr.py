# -*- coding: utf-8 -*-
"""
東電「廃炉・汚染水・処理水対策の概要」PDF（図6：至近2年間の各月の平日1日あたりの平均作業員数）
自動読取モジュール（外部OCR・API不要、Pillow＋PyMuPDFのみで動作）

仕組み:
  1. 図6は直近24ヶ月（うち既知23ヶ月＋新規1ヶ月前後）を同一フォント・同一座標軸で描画した鮮明画像。
  2. 既知の過去月の実績値から、その画像自身の「0〜9 グレースケール数字テンプレート」と
     「青ひし形マーカーY座標 ↔ 人数 の線形換算式」を毎回自己較正する。
  3. 新規月について「4桁数字読取値」と「ひし形Y座標換算値」を二重照合し、
     両者が±15人以内で一致（または較正済み既知月の再現率>=90%）した場合のみ自動採用する。
  4. 既知月照合が崩れた場合（東電がグラフ仕様を大きく変更した場合等）は None を返し、
     誤値を書き込まず安全に手動確認へフォールバックする。
"""
import datetime as dt
import io
from collections import defaultdict
from pathlib import Path

import pymupdf
from PIL import Image


def _prev_ym(y: int, m: int, steps: int = 1) -> tuple[int, int]:
    idx = y * 12 + (m - 1) - steps
    return idx // 12, idx % 12 + 1


def _extract_worker_graph_image(pdf_path: Path) -> Image.Image | None:
    """PDF内の「平均作業員数（実績値）の推移」図6の元画像を抽出する。"""
    doc = pymupdf.open(pdf_path)
    try:
        for pg in doc:
            hits = pg.search_for("平均作業員数（実績値）の推移")
            if not hits:
                continue
            cap = hits[0]
            best_xref = None
            best_y1 = -1.0
            for info in pg.get_images(full=True):
                xref = info[0]
                for rect in pg.get_image_rects(xref):
                    if rect.y1 <= cap.y0 + 10 and rect.width > 250 and rect.y1 > best_y1:
                        best_y1 = rect.y1
                        best_xref = xref
            if best_xref is not None:
                base = doc.extract_image(best_xref)
                return Image.open(io.BytesIO(base["image"])).convert("RGB")
    finally:
        doc.close()
    return None


def _locate_plot_box(im: Image.Image) -> tuple[float, float, float, float] | None:
    W, H = im.size
    px = im.load()
    h_dark = [
        y for y in range(H)
        if sum(1 for x in range(int(W * 0.08), int(W * 0.95)) if max(px[x, y]) < 120) > W * 0.75
    ]
    h_grp = []
    for y in h_dark:
        if not h_grp or y > h_grp[-1][-1] + 2:
            h_grp.append([y])
        else:
            h_grp[-1].append(y)
    if len(h_grp) < 2:
        return None
    y_top = sum(h_grp[0]) / len(h_grp[0])
    y_bot = sum(h_grp[-1]) / len(h_grp[-1])
    if y_bot - y_top < 120:
        return None

    v_dark = [
        x for x in range(W)
        if sum(1 for y in range(int(y_top), int(y_bot) + 1) if max(px[x, y]) < 190) > (y_bot - y_top) * 0.85
    ]
    v_grp = []
    for x in v_dark:
        if not v_grp or x > v_grp[-1][-1] + 2:
            v_grp.append([x])
        else:
            v_grp[-1].append(x)
    if len(v_grp) < 2:
        return None
    x_left = sum(v_grp[0]) / len(v_grp[0])
    x_right = sum(v_grp[-1]) / len(v_grp[-1])
    if x_right - x_left < 400:
        return None
    return x_left, x_right, y_top, y_bot


def _extract_slot(im: Image.Image, box: tuple[float, float, float, float], i: int, n_slots: int = 24):
    """スロット i (0..23) の青ひし形Y重心と、直上ラベルのグレースケール数字ベクトル列を抽出。"""
    x_left, x_right, y_top, y_bot = box
    px = im.load()
    xc = x_left + (i + 0.5) * (x_right - x_left) / float(n_slots)

    ws_y, w_sum = 0.0, 0.0
    for dx in (-1, 0, 1):
        xx = int(round(xc)) + dx
        for y in range(int(y_top) + 2, int(y_bot) - 2):
            r, g, b = px[xx, y]
            if b > r + 40 and b > g + 40:
                w = float(b - r)
                ws_y += y * w
                w_sum += w
    if w_sum <= 0:
        return None, []
    yc = ws_y / w_sum

    # ひし形直上の数値ラベル領域（薄い水平グリッド線<220を無視するため閾値145を使用）
    x0 = max(int(x_left) + 1, int(xc - 24))
    x1 = min(int(x_right) - 1, int(xc + 24))
    y0 = max(int(y_top) + 2, int(yc - 42))
    y1 = max(int(y_top) + 4, int(yc - 11))

    col_has = []
    for x in range(x0, x1):
        cnt = sum(1 for y in range(y0, y1) if max(px[x, y]) < 145 and abs(px[x, y][2] - px[x, y][0]) < 25)
        col_has.append(cnt > 0)

    segs = []
    in_s, st = False, 0
    for k, v in enumerate(col_has):
        if v and not in_s:
            st, in_s = k, True
        elif not v and in_s:
            segs.append((x0 + st, x0 + k))
            in_s = False
    if in_s:
        segs.append((x0 + st, x0 + len(col_has)))

    split_segs = []
    for sx0, sx1 in segs:
        if sx1 - sx0 >= 15:
            mid = (sx0 + sx1) // 2
            split_segs.extend([(sx0, mid), (mid, sx1)])
        else:
            split_segs.append((sx0, sx1))

    digits = []
    for sx0, sx1 in split_segs:
        ys_d = [
            y for x in range(sx0, sx1) for y in range(y0, y1)
            if max(px[x, y]) < 145 and abs(px[x, y][2] - px[x, y][0]) < 25
        ]
        if not ys_d:
            continue
        sy0, sy1 = min(ys_d), max(ys_d) + 1
        if sy1 - sy0 < 9 or sx1 - sx0 < 3:
            continue  # カンマや微小ノイズを除外
        sub = im.crop((sx0, sy0, sx1, sy1)).convert("L").resize((12, 18), Image.Resampling.BILINEAR)
        vec = [(255.0 - sub.getpixel((gx, gy))) / 255.0 for gy in range(18) for gx in range(12)]
        digits.append(vec)
    return yc, digits


def extract_workers_from_pdf(
    pdf_path: Path,
    end_ym: tuple[int, int],
    known_map: dict[tuple[int, int], int],
    n_slots: int = 24,
) -> tuple[dict[tuple[int, int], int], dict]:
    """
    対策の概要PDF（図6）から直近24ヶ月分の作業員数を自動抽出する。

    Args:
        pdf_path: 対策の概要PDFパス
        end_ym: グラフ右端の年月 (year, month)（通常は会議月の前月）
        known_map: {(year, month): int} 既知の過去実績マップ（自己較正に使用）
    Returns:
        (results_dict, meta_info)
        results_dict: {(year, month): int} 抽出成功した月のみ（照合失敗時は空dict）
    """
    im = _extract_worker_graph_image(pdf_path)
    if im is None:
        return {}, {"ok": False, "reason": "図6の画像が見つかりません"}
    box = _locate_plot_box(im)
    if box is None:
        return {}, {"ok": False, "reason": "グラフ外枠を検出できません"}

    months = [_prev_ym(end_ym[0], end_ym[1], n_slots - 1 - i) for i in range(n_slots)]
    slots = [_extract_slot(im, box, i, n_slots) for i in range(n_slots)]
    if any(yc is None for yc, _ in slots):
        return {}, {"ok": False, "reason": "マーカー位置の検出に失敗した月があります"}

    # 既知月を使って自己較正（線形回帰 + 0〜9数字テンプレート）
    cal_xs, cal_ys = [], []
    tmpls = defaultdict(list)
    known_indices = []
    for i, ym in enumerate(months):
        if ym in known_map and isinstance(known_map[ym], (int, float)) and known_map[ym] >= 1000:
            v = int(round(known_map[ym]))
            yc, digs = slots[i]
            cal_xs.append(yc)
            cal_ys.append(v)
            known_indices.append(i)
            s = str(v)
            if len(digs) == len(s):
                for ch, vec in zip(s, digs):
                    tmpls[ch].append(vec)

    if len(cal_xs) < 6:
        return {}, {"ok": False, "reason": f"較正用の既知月が不足しています ({len(cal_xs)}件)"}

    mx = sum(cal_xs) / len(cal_xs)
    my = sum(cal_ys) / len(cal_ys)
    denom = sum((x - mx) ** 2 for x in cal_xs)
    if denom <= 1e-6:
        return {}, {"ok": False, "reason": "Y座標分散が小さすぎます"}
    a = sum((x - mx) * (y - my) for x, y in zip(cal_xs, cal_ys)) / denom
    b = my - a * mx

    # 既知月の線形フィット最大誤差チェック（グラフ軸や月ズレがないことを保証）
    fit_errs = [abs((a * slots[i][0] + b) - known_map[months[i]]) for i in known_indices]
    max_fit_err = max(fit_errs)
    if max_fit_err > 45:
        return {}, {"ok": False, "reason": f"既知月とのY座標整合エラー (max_err={max_fit_err:.1f}人)"}

    avg_tmpl = {
        ch: [sum(v[k] for v in vs) / len(vs) for k in range(216)]
        for ch, vs in tmpls.items()
    }

    # 全スロット（特に未知の新規月）を二重照合で推定
    out = {}
    methods = {}
    for i, ym in enumerate(months):
        yc, digs = slots[i]
        yc_val = a * yc + b
        yc_r10 = int(round(yc_val / 10.0) * 10)

        ocr_v = None
        if len(digs) == 4 and len(avg_tmpl) >= 8:
            pred_s = "".join(
                min(avg_tmpl.keys(), key=lambda ch: sum((vec[k] - avg_tmpl[ch][k]) ** 2 for k in range(216)))
                for vec in digs
            )
            if pred_s.isdigit():
                cand = int(pred_s)
                if cand % 10 == 0 and abs(cand - yc_val) <= 20:
                    ocr_v = cand

        if ocr_v is not None:
            out[ym] = ocr_v
            methods[ym] = "dual_verified"
        else:
            out[ym] = yc_r10
            methods[ym] = "y_calibrated"

    # 既知月に対する再現率チェック（フェイルセーフ）
    exact_known = sum(1 for i in known_indices if out[months[i]] == int(round(known_map[months[i]])))
    acc = exact_known / len(known_indices)
    if acc < 0.90:
        return {}, {"ok": False, "reason": f"既知月再現率が基準未満 ({exact_known}/{len(known_indices)})"}

    return out, {
        "ok": True,
        "known_checked": len(known_indices),
        "known_exact": exact_known,
        "max_fit_err": round(max_fit_err, 1),
        "methods": {f"{y}-{m:02d}": meth for (y, m), meth in methods.items()},
    }
