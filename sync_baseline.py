# -*- coding: utf-8 -*-
"""GitHub Actions 用: 復元した cache/ より公開済みの data/ が新しければ、cache/ を data/ の版に置き換える。

各取得スクリプトは cache/ を優先して読む。前回の実行から復元した cache/ は、その後に
ローカルPCが push した data/ より古いことがあるため、取得を始める前に新しい方へそろえる。
"""
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FILES = ("parsed_seaside.json", "parsed_drain_flow.json", "parsed_plant_ext.json", "parsed_nucia.json")


def updated_at(path):
    try:
        return str(json.loads(path.read_text(encoding="utf-8")).get("updated_at") or "")
    except (OSError, ValueError, AttributeError):
        return ""


def sync(root=ROOT):
    cache, data = root / "cache", root / "data"
    cache.mkdir(exist_ok=True)
    for name in FILES:
        c, d = updated_at(cache / name), updated_at(data / name)
        if d and d > c:
            shutil.copyfile(data / name, cache / name)
            print(f"{name}: data/ の版を使用 ({c or 'cache なし'} -> {d})")
        else:
            print(f"{name}: cache/ の版を使用 ({c})")
    # 事故データの差分も、ベースラインの方が新しければ使わない
    state, base = cache / "accident_cloud_state.json", data / "accident_base.json"
    if state.exists() and base.exists() and state.stat().st_mtime < base.stat().st_mtime:
        state.unlink()
        print("accident_cloud_state.json: 古いため破棄")


if __name__ == "__main__":
    sync()
